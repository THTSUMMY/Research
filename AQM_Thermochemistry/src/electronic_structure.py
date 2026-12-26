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
import math
from functools import lru_cache
from typing import Dict, List, Tuple

import numpy as np
from scipy.linalg import eigh
from scipy.sparse.linalg import LinearOperator, eigsh


def _orthogonalizer(S: np.ndarray, tol: float = 1e-10, n_required: int = 1) -> np.ndarray:
    """Canonical orthogonalization in the retained overlap eigenspace."""
    s, U = eigh(S)
    keep = s > tol
    if keep.sum() < n_required:
        raise ValueError(f"Only {keep.sum()} independent AOs for {n_required} occupied orbitals")
    return U[:, keep] / np.sqrt(s[keep])[None, :]


def _density(C, n):
    return C[:, :n] @ C[:, :n].T


def _check_orbitals(C, S, D, n):
    if not np.allclose(C.T @ S @ C, np.eye(C.shape[1]), atol=1e-8, rtol=0):
        raise RuntimeError("Nonorthonormal SCF orbitals")
    if not np.isclose(np.trace(D @ S), n, atol=1e-8, rtol=0):
        raise RuntimeError("Incorrect SCF particle number")


def _fock_energy(ints, densities, X):
    """One density for RHF (per spin), two for UHF. Rebuild all observables together."""
    S, H, eri = ints["S"], ints["H_core"], ints["eri"]
    factor = 2 if len(densities) == 1 else 1
    total = factor * sum(densities)
    h_j = H + np.einsum("ijkl,kl->ij", eri, total)
    focks = [h_j - np.einsum("ikjl,kl->ij", eri, D) for D in densities]
    energy = 0.5 * factor * sum(np.sum(D * (H + F)) for D, F in zip(densities, focks))
    errors = [X.T @ (F @ D @ S - S @ D @ F) @ X for D, F in zip(densities, focks)]
    return np.array(focks), float(energy + ints["E_nuc"]), np.ravel(errors)


def _diis(history, F, error):
    history.append((F, error))
    if len(history) > 8:
        history.pop(0)
    m = len(history)
    if m < 2 or np.linalg.norm(error) > 1:
        return F
    errors = np.array([e for _, e in history])
    B = np.ones((m + 1, m + 1))
    B[:-1, :-1] = errors @ errors.T
    B[-1, -1] = 0
    try:
        coeff = np.linalg.solve(B, np.eye(m + 1)[-1])[:-1]
    except np.linalg.LinAlgError:
        return F
    if np.max(np.abs(coeff)) > 1e5:
        return F
    return sum(c * f for c, (f, _) in zip(coeff, history))


def _canonicalize(C, F, n):
    # Preserve the occupied subspace even at a near degeneracy. The off-block
    # residual is measured independently against the final unshifted Fock.
    blocks = []
    for block in (C[:, :n], C[:, n:]):
        if block.shape[1]:
            blocks.append(block @ eigh(block.T @ F @ block)[1])
    return np.column_stack(blocks)


def _scf(ints, X, occ, orbitals, max_iter, tol, initial_densities=None, level_shift=0.0):
    if max_iter < 1 or not np.isfinite(tol) or tol <= 0:
        raise ValueError("Invalid SCF iteration limit or tolerance")
    S = ints["S"]
    densities = initial_densities or [_density(C, n) for C, n in zip(orbitals, occ)]
    converged = False
    history = []
    previous = None
    restart = 0
    e_old = np.inf
    residual_tol = 10 * tol
    for it in range(1, max_iter + 1):
        focks, energy, error = _fock_energy(ints, densities, X)
        if (it > 1 and abs(energy - e_old) < tol and np.linalg.norm(error) < residual_tol):
            converged = True
            break
        e_old = energy
        # Restart stalled DIIS with a level shift on the virtual subspace
        # (equivalently a negative shift on occupied orbitals).
        if it in (31, 71):
            history.clear()
            restart = it - 1
        shift = level_shift or (0.0 if it <= 30 else (0.3 if it <= 70 else 0.8))
        trial = focks
        if shift:
            trial = focks - shift * np.array([S @ D @ S for D in densities])
        if 1 < it - restart <= 4:
            trial = 0.5 * (trial + previous)
        else:
            trial = _diis(history, trial, error)
        previous = trial
        orbitals = [X @ eigh(X.T @ F @ X)[1] for F in trial]
        densities = [_density(C, n) for C, n in zip(orbitals, occ)]

    focks, before, _ = _fock_energy(ints, densities, X)
    orbitals = [_canonicalize(C, F, n) for C, F, n in zip(orbitals, focks, occ)]
    densities = [_density(C, n) for C, n in zip(orbitals, occ)]
    focks, energy, error = _fock_energy(ints, densities, X)
    err_norm = float(np.linalg.norm(error))
    eps = [np.diag(C.T @ F @ C) for C, F in zip(orbitals, focks)]
    residual = 0.0
    for C, D, F, ev, n in zip(orbitals, densities, focks, eps, occ):
        _check_orbitals(C, S, D, n)
        residual = max(residual, float(np.linalg.norm(X.T @ (F @ C - (S @ C) * ev))))
    total = (2 if len(occ) == 1 else 1) * sum(densities)
    particle_number = float(np.trace(total @ S))
    expected = 2 * occ[0] if len(occ) == 1 else sum(occ)
    if not np.isclose(particle_number, expected, atol=1e-8, rtol=0):
        raise RuntimeError("Incorrect total particle number")
    kin = float(np.sum(total * ints["T"]))
    converged = bool(converged and abs(energy - e_old) < tol and abs(energy - before) < tol
                     and err_norm < residual_tol and residual < residual_tol)
    result = dict(E_tot=energy, E_elec=energy - ints["E_nuc"], T_exp=kin, V_exp=energy - kin,
                  converged=converged, iterations=it, err_norm=err_norm, commutator_norm=err_norm,
                  canonical_residual=residual, particle_number=particle_number)
    for n, ev in zip(occ, eps):
        if 0 < n < len(ev) and ev[n] < ev[n-1] - residual_tol:
            result["converged"] = False
    if len(occ) == 1:
        n = occ[0]
        gap = float(eps[0][n] - eps[0][n-1]) if n < len(eps[0]) else None
        result.update(C=orbitals[0], D=densities[0], F=focks[0], eps=eps[0], homo_lumo_gap=gap)
    else:
        na, nb = occ
        overlap = orbitals[0][:, :na].T @ S @ orbitals[1][:, :nb]
        spin = 0.5 * abs(na - nb)
        s2 = spin * (spin + 1) + min(na, nb) - float(np.sum(overlap**2))
        result.update(C_a=orbitals[0], C_b=orbitals[1], Da=densities[0], Db=densities[1],
                      Fa=focks[0], Fb=focks[1], eps_a=eps[0], eps_b=eps[1], S2=s2)
    return result


def run_rhf(ints, n_elec: int, max_iter: int = 120, tol: float = 1e-11, C_init=None):
    """Closed-shell RHF. C_init may be an adjacent-geometry MO guess."""
    if n_elec <= 0 or n_elec % 2:
        raise ValueError("RHF requires a positive even electron count")
    n = n_elec // 2
    S = ints["S"]
    X = _orthogonalizer(S, n_required=n)
    if C_init is not None:
        # Reorthogonalize in the new metric and complete the virtual space.
        Q, _ = np.linalg.qr(X.T @ S @ C_init[:, :n], mode="complete")
        C = X @ Q
    else:
        H = ints["H_core"]
        if ints.get("atomic_numbers") in ((1, 1), (3, 3)):
            # Split degenerate atomic pairs only in the guess, favoring
            # gerade combinations under center exchange and spatial inversion.
            parity = ints["basis_parity"]
            swap = np.roll(np.diag(parity), len(S) // 2, axis=1)
            H = H - 1e-4 * S @ swap
        C = X @ eigh(X.T @ H @ X)[1]
    lih = n == 2 and ints.get("atomic_numbers") in ((3, 1), (1, 3), (4, 1), (1, 4))
    budget = min(max_iter, 80) if lih else max_iter
    result = _scf(ints, X, (n,), [C], budget, tol)
    remaining = max_iter - result["iterations"]
    if lih and not result["converged"] and remaining > 0:
        # The ionic core guess can be stationary with an inverted gap at
        # dissociation. Start instead with a delocalized Li 2s + H 1s pair.
        idx = ints["basis_atom_idx"]
        fragments = []
        for Z in (max(ints["atomic_numbers"]), 1):
            atom = ints["atomic_numbers"].index(Z)
            mask = np.flatnonzero(idx == atom)
            block = np.ix_(mask, mask)
            Y = _orthogonalizer(S[block], n_required=2 if Z > 1 else 1)
            local = Y @ eigh(Y.T @ ints["H_core"][block] @ Y)[1]
            full = np.zeros((len(S), local.shape[1]))
            full[mask] = local
            fragments.append(full)
        li, h = fragments
        val = li[:, 1]
        if val @ S @ h[:, 0] < 0:
            val = -val
        guess = np.column_stack((li[:, 0], val + h[:, 0]))
        Q, _ = np.linalg.qr(X.T @ S @ guess, mode="complete")
        retry = _scf(ints, X, (n,), [X @ Q], remaining, tol, level_shift=0.5)
        retry["iterations"] += result["iterations"]
        return retry
    return result


@lru_cache(maxsize=32)
def _atomic_uhf(Z, basis, path, na, nb):
    from integrals import compute_molecular_integrals
    atom = compute_molecular_integrals([(Z, [0, 0, 0])], basis, path)
    result = run_uhf(atom, na, nb)
    if not result["converged"]:
        raise RuntimeError(f"Atomic UHF failed for Z={Z}, {basis}")
    return result["Da"], result["Db"]


def _embed_fragments(ints, occupations, atomic):
    S = ints["S"]
    Da, Db = np.zeros_like(S), np.zeros_like(S)
    if len(occupations) != len(np.unique(ints["basis_atom_idx"])):
        raise ValueError("Expected one spin occupation pair per atom")
    for i, (na, nb) in enumerate(occupations):
        idx = np.flatnonzero(ints["basis_atom_idx"] == i)
        block = np.ix_(idx, idx)
        if atomic:
            Z = ints["atomic_numbers"][i]
            Da[block], Db[block] = _atomic_uhf(Z, ints["basis_name"], ints["basis_json_path"], na, nb)
        else:
            X = _orthogonalizer(S[block], n_required=max(na, nb))
            C = X @ eigh(X.T @ ints["H_core"][block] @ X)[1]
            Da[block], Db[block] = _density(C, na), _density(C, nb)
    return Da, Db


def fragment_core_guess(ints, occupations):
    """Embed eigenstates of diagonal blocks of the molecular core Hamiltonian."""
    return _embed_fragments(ints, occupations, atomic=False)


def atomic_sad_guess(ints, occupations):
    """Embed isolated-atom UHF spin densities, e.g. Li(alpha) + H(beta)."""
    return _embed_fragments(ints, occupations, atomic=True)


def run_uhf(ints, n_alpha: int, n_beta: int, mix_homo_lumo: float = 0.0,
            C_init=None, staggered_field: float = 0.0, sad_occ=None,
            max_iter: int = 250, tol: float = 1e-11, fragment_occ=None):
    """Unrestricted SCF with orbital rotation, staggered field or fragment guesses."""
    if min(n_alpha, n_beta) < 0 or n_alpha + n_beta == 0:
        raise ValueError("Invalid UHF occupations")
    S, H = ints["S"], ints["H_core"]
    X = _orthogonalizer(S, n_required=max(n_alpha, n_beta))
    densities = None
    occ = (n_alpha, n_beta)
    if sad_occ is not None or fragment_occ is not None:
        occupations = sad_occ if sad_occ is not None else fragment_occ
        if tuple(np.sum(occupations, axis=0)) != occ:
            raise ValueError("Fragment and molecular spin occupations disagree")
        guess = atomic_sad_guess if sad_occ is not None else fragment_core_guess
        densities = guess(ints, occupations)
        Ca = Cb = X
    elif staggered_field:
        signs = np.where(ints["basis_atom_idx"] == 0, -1.0, 1.0)
        field = 0.5 * staggered_field * S * (signs[:, None] + signs[None, :])
        Ca = X @ eigh(X.T @ (H + field) @ X)[1]
        Cb = X @ eigh(X.T @ (H - field) @ X)[1]
    else:
        if C_init is None and mix_homo_lumo and n_alpha == n_beta:
            # Rotate RHF frontier orbitals, not arbitrary vectors in a
            # degenerate atomic core eigenspace at dissociation.
            reference = run_rhf(ints, n_alpha + n_beta, tol=tol)
            if not reference["converged"]:
                raise RuntimeError("Cannot rotate unconverged RHF orbitals")
            C_init = reference["C"]
        Ca = C_init.copy() if C_init is not None else X @ eigh(X.T @ H @ X)[1]
        Cb = Ca.copy()
        if mix_homo_lumo and n_alpha == n_beta and 0 < n_alpha < Ca.shape[1]:
            h, l = n_alpha - 1, n_alpha
            ch = np.cos(mix_homo_lumo) * Ca[:, h]
            cl = np.sin(mix_homo_lumo) * Ca[:, l]
            Ca[:, h], Cb[:, h] = ch + cl, ch - cl
    return _scf(ints, X, occ, [Ca, Cb], max_iter, tol, densities)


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
) -> Dict[str, float | None]:
    """Restricted MP2 correlation energy and smallest absolute denominator (Eh)."""
    n_occ = n_elec // 2
    C = rhf_res["C"]
    eps = rhf_res["eps"]


    # Occupied active: n_frozen .. n_occ-1; Virtual: n_occ .. n_mo-1
    o = slice(n_frozen, n_occ)
    v = slice(n_occ, C.shape[1])
    g_ovov = np.einsum("pi,qa,rj,sb,pqrs->iajb", C[:,o], C[:,v], C[:,o], C[:,v], ints["eri"], optimize=True)  # (ia|jb)
    denom = (
        eps[o, None, None, None]
        + eps[None, None, o, None]
        - eps[None, v, None, None]
        - eps[None, None, None, v]
    )
    min_denom = float(np.min(np.abs(denom))) if denom.size else None
    if min_denom is not None and (min_denom == 0 or not math.isfinite(min_denom)):
        raise ValueError("Singular MP2 energy denominator")
    e_corr = float(np.sum(g_ovov * (2.0 * g_ovov - g_ovov.transpose(0, 3, 2, 1)) / denom))
    return {
        "E_corr": e_corr,
        "min_denom": min_denom,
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


def _check_ci_residual(H, eigenvalues, vectors):
    residuals = [np.linalg.norm(H @ c - e * c) for e, c in zip(eigenvalues, vectors.T)]
    if not np.all(np.isfinite(residuals)) or max(residuals) > 1e-8:
        raise RuntimeError(f"FCI eigenvector residuals too large: {residuals}")
    return float(max(residuals))


def run_fci(
    ints: Dict[str, np.ndarray | float],
    C_mo: np.ndarray,
    n_alpha: int,
    n_beta: int,
    n_frozen: int = 0,
    n_roots: int = 1,
    *, dense=False,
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

    if not 0 <= n_frozen <= min(n_alpha, n_beta) or max(n_alpha, n_beta) > n_mo:
        raise ValueError("Invalid electron or frozen-core count for FCI")
    if n_roots < 1:
        raise ValueError("FCI requires at least one root")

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

    if not dense and n_roots == 1 and na == 2 and nb in (1,2):
        from quantum_extensions import solve_pair_ci, solve_fci_davidson_4e
        sol = (solve_fci_davidson_4e(h_act,g_act,e_core,t_act) if nb == 2
               else solve_pair_ci(h_act,g_act,nb))
        e = sol["e_elec"] + e_core
        t = t_core_exp + float(np.sum(sol["rdm1"]*t_act))
        return dict(E_tot=e,E_elec=e-e_nuc,T_exp=t,V_exp=e-t,rdm1_act=sol["rdm1"],
                    ci_vec=sol["civec"].reshape(math.comb(M,2),-1),n_det=sol["civec"].size,
                    eigen_residual=sol["residual"],roots=np.array([e]),iterations=sol["n_iter"])

    if not dense and n_roots == 1 and na == nb == 1:
        # The symmetric amplitude matrix spans the singlet sector, including
        # at exact singlet-triplet degeneracy. Project before diagonalization.
        from quantum_extensions import davidson
        i,j = np.triu_indices(M)
        norm = np.where(i==j,1.,np.sqrt(2.))
        x,y = i[:,None],j[:,None]
        pair = (g_act[x,i,y,j] + g_act[x,j,y,i])*(.5*norm[:,None]*norm)
        diag = h_act.diagonal()[i]+h_act.diagonal()[j]+pair.diagonal()
        def unpack(v):
            a = np.empty((M,M))
            a[i,j] = a[j,i] = v/norm
            return a
        def action(v):
            a = h_act @ unpack(v)
            return pair @ v + norm*(a[i,j]+a[j,i])
        start = np.zeros_like(diag)
        start[0] = 1.
        start[diag.argmin()] += 1.
        e,v,_,res,it = davidson(action,diag,start,tol=1e-9,max_iter=300)
        c = unpack(v)
        d = 2*c @ c.T
        t = t_core_exp + float(np.sum(d*t_act))
        e += e_core
        return dict(E_tot=e,E_elec=e-e_nuc,T_exp=t,V_exp=e-t,rdm1_act=d,ci_vec=c,
                    n_det=M*M,eigen_residual=res,roots=np.array([e]),iterations=it)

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
        eigvals, eigvecs = eigh(H_mat, subset_by_index=(0, min(n_roots, dim) - 1))
        residual = _check_ci_residual(H_mat, eigvals, eigvecs)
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
            "eigen_residual": residual,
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

    # Initial guess = HF determinant (index 0,0)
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

    residual = _check_ci_residual(H_op, eigvals[:n_roots], eigvecs[:, :n_roots])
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
        "eigen_residual": residual,
    }
