"""
Second-quantized electronic structure solvers built from scratch:
- RHF (with Pulay DIIS)
- UHF (with HOMO-LUMO symmetry breaking and exact <S^2>)
- MP2 (second-order Moller-Plesset perturbation theory)
- Exact Full CI (FCI) in Fock space via the Knowles-Handy second-quantized
  E_pq = a^dag_{p,a} a_{q,a} + a^dag_{p,b} a_{q,b} operator formalism,
  supporting both all-electron and frozen-core subspaces, exact 1-RDM,
  and exact <T>, <V> for Virial Theorem verification.
"""

from __future__ import annotations

import itertools
from typing import Dict, List, Optional, Tuple

import numpy as np
from scipy.linalg import eigh
from scipy.sparse.linalg import LinearOperator, eigsh


def _orthogonalizer(S: np.ndarray, tol: float = 1e-10) -> np.ndarray:
    """Symmetric (Lowdin) orthogonalization matrix X = S^{-1/2}."""
    eigvals, eigvecs = eigh(S)
    keep = eigvals > tol
    return eigvecs[:, keep] @ np.diag(eigvals[keep] ** -0.5) @ eigvecs[:, keep].T


def run_rhf(
    ints: Dict[str, np.ndarray | float],
    n_elec: int,
    max_iter: int = 120,
    tol: float = 1e-11,
) -> Dict[str, np.ndarray | float]:
    """Closed-shell Restricted Hartree-Fock with Pulay DIIS."""
    assert n_elec % 2 == 0, "RHF requires an even number of electrons."
    n_occ = n_elec // 2
    S = ints["S"]
    T = ints["T"]
    H = ints["H_core"]
    eri = ints["eri"]
    e_nuc = float(ints["E_nuc"])

    X = _orthogonalizer(S)
    F_p = X.T @ H @ X
    eps, C_p = eigh(F_p)
    C = X @ C_p
    D = C[:, :n_occ] @ C[:, :n_occ].T  # alpha=beta density (total P = 2D)

    fock_list: List[np.ndarray] = []
    err_list: List[np.ndarray] = []
    F_prev: Optional[np.ndarray] = None
    e_old = 0.0
    err_norm = 1.0

    for it in range(max_iter):
        J = np.einsum("ijkl,kl->ij", eri, D, optimize=True)
        K = np.einsum("ikjl,kl->ij", eri, D, optimize=True)
        F = H + 2.0 * J - K

        e_elec = float(np.sum(D * (H + F)))
        e_tot = e_elec + e_nuc

        # Pulay DIIS error vector: FPS - SPF in orthogonal basis
        err = X.T @ (F @ D @ S - S @ D @ F) @ X
        err_norm = float(np.linalg.norm(err))

        if it > 0 and abs(e_tot - e_old) < tol and err_norm < tol * 10:
            break
        e_old = e_tot

        if it < 4 and F_prev is not None:
            F_diis = 0.5 * F + 0.5 * F_prev
            F_prev = F_diis
        else:
            F_prev = F
            fock_list.append(F)
            err_list.append(err.ravel())
            if len(fock_list) > 8:
                fock_list.pop(0)
                err_list.pop(0)

            if len(fock_list) >= 2 and err_norm < 1.0:
                m = len(fock_list)
                B = np.empty((m + 1, m + 1), dtype=np.float64)
                B[-1, :] = -1.0
                B[:, -1] = -1.0
                B[-1, -1] = 0.0
                for a in range(m):
                    for b in range(a, m):
                        B[a, b] = B[b, a] = float(np.dot(err_list[a], err_list[b]))
                rhs = np.zeros(m + 1, dtype=np.float64)
                rhs[-1] = -1.0
                try:
                    coeffs = np.linalg.solve(B, rhs)[:-1]
                    F_diis = sum(c * f for c, f in zip(coeffs, fock_list))
                except np.linalg.LinAlgError:
                    F_diis = F
            else:
                F_diis = F

        eps, C_p = eigh(X.T @ F_diis @ X)
        C = X @ C_p
        D = C[:, :n_occ] @ C[:, :n_occ].T

    # Recompute exact canonical orbitals & expectations at convergence
    J = np.einsum("ijkl,kl->ij", eri, D, optimize=True)
    K = np.einsum("ikjl,kl->ij", eri, D, optimize=True)
    F = H + 2.0 * J - K
    eps, C_p = eigh(X.T @ F @ X)
    C = X @ C_p
    D = C[:, :n_occ] @ C[:, :n_occ].T
    J = np.einsum("ijkl,kl->ij", eri, D, optimize=True)
    K = np.einsum("ikjl,kl->ij", eri, D, optimize=True)
    F = H + 2.0 * J - K

    e_elec = float(np.sum(D * (H + F)))
    e_tot = e_elec + e_nuc
    kin = float(2.0 * np.sum(D * T))
    pot = e_tot - kin

    return {
        "E_tot": e_tot,
        "E_elec": e_elec,
        "T_exp": kin,
        "V_exp": pot,
        "C": C,
        "eps": eps,
        "D": D,
        "converged": err_norm < 1e-7,
    }


def run_uhf(
    ints: Dict[str, np.ndarray | float],
    n_alpha: int,
    n_beta: int,
    mix_homo_lumo: float = 0.0,
    C_init: Optional[np.ndarray] = None,
    staggered_field: float = 0.0,
    sad_occ: Optional[Tuple[Tuple[int, int], Tuple[int, int]]] = None,
    max_iter: int = 250,
    tol: float = 1e-11,
) -> Dict[str, np.ndarray | float]:
    """Unrestricted Hartree-Fock with HOMO-LUMO rotation, staggered Zeeman, or SAD initial guess."""
    S = ints["S"]
    T = ints["T"]
    H = ints["H_core"]
    eri = ints["eri"]
    e_nuc = float(ints["E_nuc"])

    X = _orthogonalizer(S)
    Da_sad = Db_sad = None
    if sad_occ is not None and "basis_atom_idx" in ints:
        # Superposition of Atomic Densities (SAD) with antiferromagnetic radical alignment
        a_idx = ints["basis_atom_idx"]
        Da_sad = np.zeros_like(S)
        Db_sad = np.zeros_like(S)
        for atom_id, (na_at, nb_at) in enumerate(sad_occ):
            mask = np.where(a_idx == atom_id)[0]
            S_sub = S[np.ix_(mask, mask)]
            H_sub = H[np.ix_(mask, mask)]
            X_sub = _orthogonalizer(S_sub)
            _, C_sub_p = eigh(X_sub.T @ H_sub @ X_sub)
            C_sub = X_sub @ C_sub_p
            if na_at > 0:
                Da_sad[np.ix_(mask, mask)] = C_sub[:, :na_at] @ C_sub[:, :na_at].T
            if nb_at > 0:
                Db_sad[np.ix_(mask, mask)] = C_sub[:, :nb_at] @ C_sub[:, :nb_at].T
        C_a = X.copy()
        C_b = X.copy()
    elif staggered_field != 0.0 and "basis_atom_idx" in ints:
        a_idx = ints["basis_atom_idx"]
        signs = np.where(a_idx == 0, -1.0, 1.0)
        V_z = staggered_field * (S * (0.5 * (signs[:, None] + signs[None, :])))
        _, Ca_p = eigh(X.T @ (H + V_z) @ X)
        _, Cb_p = eigh(X.T @ (H - V_z) @ X)
        C_a = X @ Ca_p
        C_b = X @ Cb_p
    elif C_init is not None:
        C_a = C_init.copy()
        C_b = C_init.copy()
    else:
        _, C_p = eigh(X.T @ H @ X)
        C_a = X @ C_p
        C_b = C_a.copy()

    if Da_sad is not None:
        Da, Db = Da_sad, Db_sad
    else:
        if staggered_field == 0.0 and mix_homo_lumo > 0.0 and n_alpha == n_beta and n_alpha > 0 and C_a.shape[1] > n_alpha:
            theta = mix_homo_lumo
            h_idx = n_alpha - 1
            l_idx = n_alpha
            c_h = C_a[:, h_idx].copy()
            c_l = C_a[:, l_idx].copy()
            C_a[:, h_idx] = np.cos(theta) * c_h + np.sin(theta) * c_l
            C_b[:, h_idx] = np.cos(theta) * c_h - np.sin(theta) * c_l
        Da = C_a[:, :n_alpha] @ C_a[:, :n_alpha].T if n_alpha > 0 else np.zeros_like(S)
        Db = C_b[:, :n_beta] @ C_b[:, :n_beta].T if n_beta > 0 else np.zeros_like(S)

    fa_hist, fb_hist, err_hist = [], [], []
    Fa_prev, Fb_prev = None, None
    e_old = 0.0
    err_norm = 1.0

    for it in range(max_iter):
        Dt = Da + Db
        Jt = np.einsum("ijkl,kl->ij", eri, Dt, optimize=True)
        Ka = np.einsum("ikjl,kl->ij", eri, Da, optimize=True)
        Kb = np.einsum("ikjl,kl->ij", eri, Db, optimize=True)
        Fa = H + Jt - Ka
        Fb = H + Jt - Kb

        e_elec = 0.5 * float(np.sum(Dt * H) + np.sum(Da * Fa) + np.sum(Db * Fb))
        e_tot = e_elec + e_nuc

        ea = X.T @ (Fa @ Da @ S - S @ Da @ Fa) @ X
        eb = X.T @ (Fb @ Db @ S - S @ Db @ Fb) @ X
        err = np.concatenate([ea.ravel(), eb.ravel()])
        err_norm = float(np.linalg.norm(err))

        if it > 0 and abs(e_tot - e_old) < tol and err_norm < tol * 20:
            break
        e_old = e_tot

        # Use gentle Fock damping for early iterations to prevent DIIS jumping to excited states
        if it < 4 and Fa_prev is not None:
            Fa_use = 0.5 * Fa + 0.5 * Fa_prev
            Fb_use = 0.5 * Fb + 0.5 * Fb_prev
            Fa_prev, Fb_prev = Fa_use, Fb_use
        else:
            Fa_prev, Fb_prev = Fa, Fb
            fa_hist.append(Fa)
            fb_hist.append(Fb)
            err_hist.append(err)
            if len(fa_hist) > 8:
                fa_hist.pop(0)
                fb_hist.pop(0)
                err_hist.pop(0)

            if len(fa_hist) >= 2 and err_norm < 1.0:
                m = len(fa_hist)
                B = np.empty((m + 1, m + 1), dtype=np.float64)
                B[-1, :] = -1.0
                B[:, -1] = -1.0
                B[-1, -1] = 0.0
                for a in range(m):
                    for b in range(a, m):
                        B[a, b] = B[b, a] = float(np.dot(err_hist[a], err_hist[b]))
                rhs = np.zeros(m + 1, dtype=np.float64)
                rhs[-1] = -1.0
                try:
                    coeffs = np.linalg.solve(B, rhs)[:-1]
                    Fa_use = sum(c * f for c, f in zip(coeffs, fa_hist))
                    Fb_use = sum(c * f for c, f in zip(coeffs, fb_hist))
                except np.linalg.LinAlgError:
                    Fa_use, Fb_use = Fa, Fb
            else:
                Fa_use, Fb_use = Fa, Fb

        eps_a, Ca_p = eigh(X.T @ Fa_use @ X)
        eps_b, Cb_p = eigh(X.T @ Fb_use @ X)
        C_a = X @ Ca_p
        C_b = X @ Cb_p
        Da = C_a[:, :n_alpha] @ C_a[:, :n_alpha].T if n_alpha > 0 else np.zeros_like(S)
        Db = C_b[:, :n_beta] @ C_b[:, :n_beta].T if n_beta > 0 else np.zeros_like(S)

    # Exact <S^2> = S_exact(S_exact+1) + N_beta - Tr(S_ab S_ab^T)
    s_exact = 0.5 * abs(n_alpha - n_beta)
    if n_alpha > 0 and n_beta > 0:
        S_ab = C_a[:, :n_alpha].T @ S @ C_b[:, :n_beta]
        s2 = s_exact * (s_exact + 1.0) + min(n_alpha, n_beta) - float(np.sum(S_ab * S_ab))
    else:
        s2 = s_exact * (s_exact + 1.0)

    kin = float(np.sum((Da + Db) * T))
    pot = e_tot - kin
    return {
        "E_tot": e_tot,
        "E_elec": e_elec,
        "T_exp": kin,
        "V_exp": pot,
        "S2": s2,
        "C_a": C_a,
        "C_b": C_b,
        "Da": Da,
        "Db": Db,
        "converged": err_norm < 1e-6,
    }


def ao_to_mo(ints: Dict[str, np.ndarray | float], C: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Transform H_core, T, and ERI from AO to orthonormal MO basis."""
    h_mo = C.T @ ints["H_core"] @ C
    t_mo = C.T @ ints["T"] @ C
    eri_mo = np.einsum("pi,qj,rk,sl,pqrs->ijkl", C, C, C, C, ints["eri"], optimize=True)
    return h_mo, t_mo, eri_mo


def run_mp2(
    ints: Dict[str, np.ndarray | float],
    rhf_res: Dict[str, np.ndarray | float],
    n_elec: int,
    n_frozen: int = 0,
) -> Dict[str, float]:
    """Restricted MP2 correlation energy on top of RHF reference."""
    n_occ = n_elec // 2
    C = rhf_res["C"]
    eps = rhf_res["eps"]
    _, _, g = ao_to_mo(ints, C)

    # Occupied active: n_frozen .. n_occ-1; Virtual: n_occ .. n_mo-1
    o = slice(n_frozen, n_occ)
    v = slice(n_occ, C.shape[1])
    g_ovov = g[o, v, o, v]  # (ia|jb)
    denom = (
        eps[o, None, None, None]
        + eps[None, None, o, None]
        - eps[None, v, None, None]
        - eps[None, None, None, v]
    )
    e_corr = float(np.sum(g_ovov * (2.0 * g_ovov - g_ovov.transpose(0, 3, 2, 1)) / denom))
    return {
        "E_corr": e_corr,
        "E_tot": float(rhf_res["E_tot"]) + e_corr,
    }


def _build_string_transitions(n_orb: int, n_elec: int) -> Tuple[List[int], List[List[Tuple[int, int, float]]]]:
    """
    Build all Slater-determinant bitstrings for (n_orb, n_elec) and the
    single-excitation table: trans[p*n_orb + q] = list of (src_idx, dst_idx, phase)
    corresponding to a^dag_p a_q |src> = phase |dst>.
    """
    strings = []
    str_to_idx: Dict[int, int] = {}
    for idx, occs in enumerate(itertools.combinations(range(n_orb), n_elec)):
        bits = 0
        for o in occs:
            bits |= 1 << o
        strings.append(bits)
        str_to_idx[bits] = idx

    trans: List[List[Tuple[int, int, float]]] = [[] for _ in range(n_orb * n_orb)]
    for src_idx, bits in enumerate(strings):
        for q in range(n_orb):
            if not (bits & (1 << q)):
                continue
            # Count occupied orbitals strictly below q for annihilation sign
            mask_q = (1 << q) - 1
            sign_q = -1.0 if ((bits & mask_q).bit_count() & 1) else 1.0
            bits_ann = bits ^ (1 << q)
            for p in range(n_orb):
                if bits_ann & (1 << p):
                    continue
                mask_p = (1 << p) - 1
                sign_p = -1.0 if ((bits_ann & mask_p).bit_count() & 1) else 1.0
                dst_bits = bits_ann | (1 << p)
                dst_idx = str_to_idx[dst_bits]
                trans[p * n_orb + q].append((src_idx, dst_idx, sign_q * sign_p))
    return strings, trans


def run_fci(
    ints: Dict[str, np.ndarray | float],
    C_mo: np.ndarray,
    n_alpha: int,
    n_beta: int,
    n_frozen: int = 0,
    n_roots: int = 1,
) -> Dict[str, np.ndarray | float]:
    """
    Exact Second-Quantized Full Configuration Interaction (FCI) in the active
    space (or full all-electron space when n_frozen=0).

    Uses the exact identity:
      H = E_core + sum_{pq} h_eff_{pq} E_{pq} + 0.5 * sum_{pqrs} g_{pqrs} E_{pq} E_{rs}
    where h_eff_{pq} = h_{pq} - 0.5 * sum_r g_{prrq} (plus frozen-core Fock potential).
    """
    h_full, t_full, g_full = ao_to_mo(ints, C_mo)
    e_nuc = float(ints["E_nuc"])
    n_mo = C_mo.shape[1]

    # Frozen-core reduction
    core = slice(0, n_frozen)
    act = slice(n_frozen, n_mo)
    e_core = e_nuc
    if n_frozen > 0:
        h_c = h_full[core, core]
        g_cc = g_full[core, core, core, core]
        e_core += 2.0 * float(np.trace(h_c))
        e_core += float(2.0 * np.einsum("iijj->", g_cc) - np.einsum("ijji->", g_cc))
        # Effective 1e active integrals with frozen core Coulomb + Exchange
        j_core = np.einsum("pqcc->pq", g_full[act, act, core, core])
        k_core = np.einsum("pccq->pq", g_full[act, core, core, act])
        h_act = h_full[act, act] + 2.0 * j_core - k_core
        t_core_exp = 2.0 * float(np.trace(t_full[core, core]))
    else:
        h_act = h_full
        t_core_exp = 0.0

    t_act = t_full[act, act]
    g_act = g_full[act, act, act, act]
    M = n_mo - n_frozen
    na = n_alpha - n_frozen
    nb = n_beta - n_frozen

    # Fast exact path for 2 active electrons (na=1, nb=1) -> exact dense diagonalization
    if na == 1 and nb == 1:
        dim = M * M
        # H[(i,j), (k,l)] = h_act[i,k]*delta_{jl} + h_act[j,l]*delta_{ik} + g_act[i,k,j,l]
        eye = np.eye(M, dtype=np.float64)
        H_mat = (
            np.einsum("ik,jl->ijkl", h_act, eye)
            + np.einsum("jl,ik->ijkl", h_act, eye)
            + g_act.transpose(0, 2, 1, 3)
        ).reshape(dim, dim)
        eigvals, eigvecs = eigh(H_mat)
        c0 = eigvecs[:, 0].reshape(M, M)
        # Exact 1-RDM in active MO basis: gamma_{pq} = (C C^T + C^T C)_{pq}
        rdm1_act = c0 @ c0.T + c0.T @ c0
        e_tot = float(eigvals[0]) + e_core
        t_exp = t_core_exp + float(np.sum(rdm1_act * t_act))
        return {
            "E_tot": e_tot,
            "E_elec": e_tot - e_nuc,
            "T_exp": t_exp,
            "V_exp": e_tot - t_exp,
            "rdm1_act": rdm1_act,
            "ci_vec": c0,
            "n_det": dim,
            "roots": eigvals[:n_roots] + e_core,
        }

    # General Knowles-Handy second-quantized FCI for arbitrary (na, nb)
    str_a, trans_a = _build_string_transitions(M, na)
    str_b, trans_b = _build_string_transitions(M, nb)
    n_a_det = len(str_a)
    n_b_det = len(str_b)
    dim = n_a_det * n_b_det

    # Pre-convert transition lists into numpy arrays for vectorized matvec
    ta_arr = []
    for lst in trans_a:
        if lst:
            s, d, ph = zip(*lst)
            ta_arr.append((np.array(s, dtype=np.intp), np.array(d, dtype=np.intp), np.array(ph, dtype=np.float64)))
        else:
            ta_arr.append(None)

    tb_arr = []
    for lst in trans_b:
        if lst:
            s, d, ph = zip(*lst)
            tb_arr.append((np.array(s, dtype=np.intp), np.array(d, dtype=np.intp), np.array(ph, dtype=np.float64)))
        else:
            tb_arr.append(None)

    h_tilde = h_act - 0.5 * np.einsum("prrq->pq", g_act)

    def apply_E(pq_idx: int, C_mat: np.ndarray) -> np.ndarray:
        """Apply spin-summed E_{pq} to determinant matrix C_mat[Ia, Ib]."""
        out = np.zeros_like(C_mat)
        ta = ta_arr[pq_idx]
        if ta is not None:
            s, d, ph = ta
            out[d, :] += ph[:, None] * C_mat[s, :]
        tb = tb_arr[pq_idx]
        if tb is not None:
            s, d, ph = tb
            out[:, d] += C_mat[:, s] * ph[None, :]
        return out

    # Pre-flatten g_act into (M^2, M^2) matrix
    g_mat = g_act.reshape(M * M, M * M)
    h_vec = h_tilde.reshape(M * M)

    def matvec(v: np.ndarray) -> np.ndarray:
        C_mat = v.reshape(n_a_det, n_b_det)
        # Step 1: D[pq, Ia, Ib] = E_{pq} |C>
        D = np.empty((M * M, n_a_det, n_b_det), dtype=np.float64)
        for pq in range(M * M):
            D[pq] = apply_E(pq, C_mat)
        # Step 2: 1-body term + 2-body contraction
        # sigma = sum_{pq} h_tilde[pq] D[pq] + 0.5 * sum_{pq} E_{pq} (sum_{rs} g[pq, rs] D[rs])
        sigma = np.tensordot(h_vec, D, axes=([0], [0]))
        F_mat = 0.5 * np.tensordot(g_mat, D, axes=([1], [0]))  # shape (M*M, n_a_det, n_b_det)
        for pq in range(M * M):
            F_pq = F_mat[pq]
            ta = ta_arr[pq]
            if ta is not None:
                s, d, ph = ta
                sigma[d, :] += ph[:, None] * F_pq[s, :]
            tb = tb_arr[pq]
            if tb is not None:
                s, d, ph = tb
                sigma[:, d] += F_pq[:, s] * ph[None, :]
        return sigma.ravel()

    # Exact diagonal preconditioner / initial guess = HF determinant (index 0,0)
    H_op = LinearOperator((dim, dim), matvec=matvec, dtype=np.float64)
    v0 = np.zeros(dim, dtype=np.float64)
    v0[0] = 1.0
    if dim <= 250:
        # Build explicit matrix for small spaces (e.g. LiH STO-3G dim=225)
        H_full = np.column_stack([matvec(np.eye(dim)[k]) for k in range(dim)])
        eigvals, eigvecs = eigh(H_full)
        e0 = float(eigvals[0])
        c0 = eigvecs[:, 0].reshape(n_a_det, n_b_det)
        roots = eigvals[:n_roots] + e_core
    else:
        eigvals, eigvecs = eigsh(H_op, k=max(n_roots, 2), which="SA", v0=v0, tol=1e-10)
        order = np.argsort(eigvals)
        eigvals = eigvals[order]
        eigvecs = eigvecs[:, order]
        e0 = float(eigvals[0])
        c0 = eigvecs[:, 0].reshape(n_a_det, n_b_det)
        roots = eigvals[:n_roots] + e_core

    # Exact 1-RDM in active MO basis: gamma_{pq} = <c0 | E_{pq} | c0>
    rdm1_act = np.zeros((M, M), dtype=np.float64)
    for p in range(M):
        for q in range(M):
            E_c0 = apply_E(p * M + q, c0)
            rdm1_act[p, q] = float(np.sum(c0 * E_c0))

    e_tot = e0 + e_core
    t_exp = t_core_exp + float(np.sum(rdm1_act * t_act))

    return {
        "E_tot": e_tot,
        "E_elec": e_tot - e_nuc,
        "T_exp": t_exp,
        "V_exp": e_tot - t_exp,
        "rdm1_act": rdm1_act,
        "ci_vec": c0,
        "n_det": dim,
        "roots": roots,
    }
