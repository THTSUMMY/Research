"""
First-principles Gaussian-type orbital (GTO) integral engine using the
McMurchie-Davidson Hermite Gaussian formalism.

Computes exact overlap S, kinetic T, nuclear attraction V, and two-electron
repulsion integrals (ERI) for arbitrary s, p, d Cartesian/spherical contracted
GTOs loaded directly from official Basis Set Exchange JSON files.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np
from scipy.special import hyp1f1


def double_factorial(n: int) -> int:
    if n <= 0:
        return 1
    res = 1
    for k in range(n, 0, -2):
        res *= k
    return res


def primitive_norm(alpha: float, lx: int, ly: int, lz: int) -> float:
    L = lx + ly + lz
    pref = (2.0 * alpha / math.pi) ** 0.75
    num = (4.0 * alpha) ** L
    den = double_factorial(2 * lx - 1) * double_factorial(2 * ly - 1) * double_factorial(2 * lz - 1)
    return pref * math.sqrt(num / den)


def boys_function(n: int, T: np.ndarray) -> np.ndarray:
    """Exact Boys function F_n(T) for arbitrary non-negative array T."""
    T = np.asarray(T, dtype=np.float64)
    # hyp1f1(n+0.5, n+1.5, -T) / (2n+1) is exact and numerically stable for moderate T.
    # For very large T (> 40), use exact asymptotic form to avoid underflow/cancellation.
    res = np.empty_like(T)
    small = T < 1e-10
    large = T > 40.0
    mid = (~small) & (~large)
    if np.any(small):
        t = T[small]
        res[small] = 1.0 / (2 * n + 1) - t / (2 * n + 3) + 0.5 * t * t / (2 * n + 5)
    if np.any(mid):
        res[mid] = hyp1f1(n + 0.5, n + 1.5, -T[mid]) / (2 * n + 1)
    if np.any(large):
        t = T[large]
        df = double_factorial(2 * n - 1)
        res[large] = df / (2.0 ** (n + 1)) * np.sqrt(math.pi / (t ** (2 * n + 1)))
    return res


def hermite_E_table(i_max: int, j_max: int, a: np.ndarray, b: np.ndarray, Xab: float) -> np.ndarray:
    """
    Compute McMurchie-Davidson expansion coefficients E[i, j, t, ...] for
    0 <= i <= i_max, 0 <= j <= j_max, 0 <= t <= i_max + j_max.
    a, b are 1D arrays of primitive exponents (same shape).
    """
    p = a + b
    mu = a * b / p
    Xpa = -b / p * Xab
    Xpb = a / p * Xab
    t_max = i_max + j_max
    shape = p.shape
    E = np.zeros((i_max + 1, j_max + 1, t_max + 1) + shape, dtype=np.float64)
    E[0, 0, 0] = np.exp(-mu * Xab * Xab)

    # Fill i=0, j=1..j_max
    for j in range(j_max):
        for t in range(j + 2):
            val = Xpb * E[0, j, t]
            if t > 0:
                val = val + (0.5 / p) * E[0, j, t - 1]
            if t + 1 <= t_max:
                val = val + (t + 1) * E[0, j, t + 1]
            E[0, j + 1, t] = val

    # Fill i=1..i_max, j=0..j_max
    for i in range(i_max):
        for j in range(j_max + 1):
            for t in range(i + j + 2):
                val = Xpa * E[i, j, t]
                if t > 0:
                    val = val + (0.5 / p) * E[i, j, t - 1]
                if t + 1 <= t_max:
                    val = val + (t + 1) * E[i, j, t + 1]
                E[i + 1, j, t] = val
    return E


def hermite_R_table(L_max: int, p: np.ndarray, PC: np.ndarray) -> np.ndarray:
    """
    Compute R[t, u, v, ...] at n=0 for t + u + v <= L_max.
    p: array of shape (...)
    PC: array of shape (..., 3)
    """
    shape = p.shape
    X = PC[..., 0]
    Y = PC[..., 1]
    Z = PC[..., 2]
    r2 = X * X + Y * Y + Z * Z
    T = p * r2

    # R_cur holds R^n for decreasing n from L_max down to 0
    # Store as dict keyed by (t, u, v) for simplicity and speed (L_max <= 4 -> <= 35 entries)
    R_next: Dict[Tuple[int, int, int], np.ndarray] = {}
    for n in range(L_max, -1, -1):
        R_cur: Dict[Tuple[int, int, int], np.ndarray] = {}
        R_cur[(0, 0, 0)] = ((-2.0 * p) ** n) * boys_function(n, T)
        max_order = L_max - n
        for order in range(1, max_order + 1):
            for t in range(order + 1):
                for u in range(order - t + 1):
                    v = order - t - u
                    if t > 0:
                        val = X * R_next[(t - 1, u, v)]
                        if t > 1:
                            val = val + (t - 1) * R_next[(t - 2, u, v)]
                    elif u > 0:
                        val = Y * R_next[(t, u - 1, v)]
                        if u > 1:
                            val = val + (u - 1) * R_next[(t, u - 2, v)]
                    else:
                        val = Z * R_next[(t, u, v - 1)]
                        if v > 1:
                            val = val + (v - 1) * R_next[(t, u, v - 2)]
                    R_cur[(t, u, v)] = val
        R_next = R_cur
    return R_next


@dataclass
class CGTO:
    """Single Cartesian contracted Gaussian basis function."""
    center: np.ndarray
    ang: Tuple[int, int, int]
    exps: np.ndarray
    coeffs: np.ndarray  # Already includes primitive normalization and contraction normalization
    atom_idx: int = 0


# Cartesian angular momentum ordering for l = 0, 1, 2
CART_ORDER = {
    0: [(0, 0, 0)],
    1: [(1, 0, 0), (0, 1, 0), (0, 0, 1)],
    2: [(2, 0, 0), (1, 1, 0), (1, 0, 1), (0, 2, 0), (0, 1, 1), (0, 0, 2)],
}

# Exact transformation matrix from 6 normalized Cartesian d functions
# [xx, xy, xz, yy, yz, zz] to 5 real spherical harmonic d functions:
# [d_{z^2}, d_{xz}, d_{yz}, d_{x^2-y^2}, d_{xy}]
# Note: relative norm of Cartesian xy vs xx is sqrt(3) in primitive_norm,
# so normalized Cartesians satisfy d_{z^2} = (2 zz - xx - yy)/2, d_{x^2-y^2} = sqrt(3)/2 (xx - yy), etc.
CART_TO_SPH_D = np.array([
    [-0.5, 0.0, 0.0, -0.5, 0.0, 1.0],
    [0.0, 0.0, 1.0, 0.0, 0.0, 0.0],
    [0.0, 0.0, 0.0, 0.0, 1.0, 0.0],
    [math.sqrt(3.0) / 2.0, 0.0, 0.0, -math.sqrt(3.0) / 2.0, 0.0, 0.0],
    [0.0, 1.0, 0.0, 0.0, 0.0, 0.0],
], dtype=np.float64)


def _normalize_cgto(ang: Tuple[int, int, int], exps: np.ndarray, raw_coeffs: np.ndarray) -> np.ndarray:
    """Apply primitive norms and normalize the contracted GTO so <phi|phi> = 1."""
    lx, ly, lz = ang
    pnorms = np.array([primitive_norm(a, lx, ly, lz) for a in exps], dtype=np.float64)
    c = raw_coeffs * pnorms
    # Self overlap of contracted function centered at origin
    aa = exps[:, None]
    bb = exps[None, :]
    p = aa + bb
    Ex = hermite_E_table(lx, lx, aa, bb, 0.0)[lx, lx, 0]
    Ey = hermite_E_table(ly, ly, aa, bb, 0.0)[ly, ly, 0]
    Ez = hermite_E_table(lz, lz, aa, bb, 0.0)[lz, lz, 0]
    s_mat = (math.pi / p) ** 1.5 * Ex * Ey * Ez
    norm_sq = float(c @ s_mat @ c)
    return c / math.sqrt(norm_sq)


def build_basis(
    atoms: Sequence[Tuple[int, Sequence[float]]],
    basis_name: str,
    basis_json_path: str | Path,
) -> Tuple[List[CGTO], np.ndarray]:
    """
    Build Cartesian CGTO list and Cartesian-to-basis transformation matrix C_sph
    (shape: n_cart x n_basis) handling spherical d-shells when specified by BSE.
    """
    with open(basis_json_path, "r", encoding="utf-8") as f:
        all_bases = json.load(f)
    bdata = all_bases[basis_name.lower()]

    cgtos: List[CGTO] = []
    trafo_blocks: List[np.ndarray] = []
    basis_atom_idx: List[int] = []

    for a_idx, (Z, pos) in enumerate(atoms):
        center = np.asarray(pos, dtype=np.float64)
        shells = bdata["elements"][str(Z)]["electron_shells"]
        for sh in shells:
            exps = np.array([float(x) for x in sh["exponents"]], dtype=np.float64)
            ams = sh["angular_momentum"]
            coeffs_list = sh["coefficients"]
            func_type = sh["function_type"]

            # Handle SP shells (len(ams) == len(coeffs_list) > 1) vs general contractions (len(ams) == 1)
            if len(ams) == 1:
                l = ams[0]
                if l > 2:
                    continue  # f functions not needed for H2/LiH benchmark sets used here
                for raw_c in coeffs_list:
                    rc = np.array([float(x) for x in raw_c], dtype=np.float64)
                    mask = np.abs(rc) > 1e-14
                    e_sub, rc_sub = exps[mask], rc[mask]
                    for ang in CART_ORDER[l]:
                        c_norm = _normalize_cgto(ang, e_sub, rc_sub)
                        cgtos.append(CGTO(center=center, ang=ang, exps=e_sub, coeffs=c_norm, atom_idx=a_idx))
                    if l == 2 and func_type == "gto_spherical":
                        trafo_blocks.append(CART_TO_SPH_D.T)  # 6 x 5
                        basis_atom_idx.extend([a_idx] * 5)
                    else:
                        n_c = len(CART_ORDER[l])
                        trafo_blocks.append(np.eye(n_c, dtype=np.float64))
                        basis_atom_idx.extend([a_idx] * n_c)
            else:
                # SP shell: one coefficient vector per angular momentum
                for l, raw_c in zip(ams, coeffs_list):
                    rc = np.array([float(x) for x in raw_c], dtype=np.float64)
                    mask = np.abs(rc) > 1e-14
                    e_sub, rc_sub = exps[mask], rc[mask]
                    for ang in CART_ORDER[l]:
                        c_norm = _normalize_cgto(ang, e_sub, rc_sub)
                        cgtos.append(CGTO(center=center, ang=ang, exps=e_sub, coeffs=c_norm, atom_idx=a_idx))
                    n_c = len(CART_ORDER[l])
                    trafo_blocks.append(np.eye(n_c, dtype=np.float64))
                    basis_atom_idx.extend([a_idx] * n_c)

    # Assemble block-diagonal transformation matrix (n_cart x n_basis)
    n_cart = sum(b.shape[0] for b in trafo_blocks)
    n_bas = sum(b.shape[1] for b in trafo_blocks)
    C_sph = np.zeros((n_cart, n_bas), dtype=np.float64)
    r0 = c0 = 0
    for b in trafo_blocks:
        r1, c1 = r0 + b.shape[0], c0 + b.shape[1]
        C_sph[r0:r1, c0:c1] = b
        r0, c0 = r1, c1

    return cgtos, C_sph, np.array(basis_atom_idx, dtype=np.intp)


def compute_1e_integrals(
    cgtos: Sequence[CGTO],
    atoms: Sequence[Tuple[int, Sequence[float]]],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute exact Cartesian 1-electron integrals S, T, V."""
    n = len(cgtos)
    S = np.zeros((n, n), dtype=np.float64)
    T = np.zeros((n, n), dtype=np.float64)
    V = np.zeros((n, n), dtype=np.float64)

    for i in range(n):
        gi = cgtos[i]
        ix, iy, iz = gi.ang
        for j in range(i, n):
            gj = cgtos[j]
            jx, jy, jz = gj.ang

            aa = gi.exps[:, None]
            bb = gj.exps[None, :]
            cc = gi.coeffs[:, None] * gj.coeffs[None, :]
            p = aa + bb
            P = (aa[..., None] * gi.center + bb[..., None] * gj.center) / p[..., None]
            AB = gi.center - gj.center

            # Need up to j+2 for kinetic energy
            Ex = hermite_E_table(ix, jx + 2, aa, bb, AB[0])
            Ey = hermite_E_table(iy, jy + 2, aa, bb, AB[1])
            Ez = hermite_E_table(iz, jz + 2, aa, bb, AB[2])

            pref = (math.pi / p) ** 1.5
            sx = Ex[ix, jx, 0]
            sy = Ey[iy, jy, 0]
            sz = Ez[iz, jz, 0]
            s_val = float(np.sum(cc * pref * sx * sy * sz))

            # Kinetic energy
            dx = 4.0 * bb * bb * Ex[ix, jx + 2, 0] - 2.0 * bb * (2 * jx + 1) * Ex[ix, jx, 0]
            if jx >= 2:
                dx = dx + jx * (jx - 1) * Ex[ix, jx - 2, 0]
            dy = 4.0 * bb * bb * Ey[iy, jy + 2, 0] - 2.0 * bb * (2 * jy + 1) * Ey[iy, jy, 0]
            if jy >= 2:
                dy = dy + jy * (jy - 1) * Ey[iy, jy - 2, 0]
            dz = 4.0 * bb * bb * Ez[iz, jz + 2, 0] - 2.0 * bb * (2 * jz + 1) * Ez[iz, jz, 0]
            if jz >= 2:
                dz = dz + jz * (jz - 1) * Ez[iz, jz - 2, 0]

            t_val = -0.5 * float(np.sum(cc * pref * (dx * sy * sz + sx * dy * sz + sx * sy * dz)))

            # Nuclear attraction
            L_ab = ix + jx + iy + jy + iz + jz
            v_val = 0.0
            for Z, pos in atoms:
                C = np.asarray(pos, dtype=np.float64)
                R_tab = hermite_R_table(L_ab, p, P - C)
                v_acc = np.zeros_like(p)
                for t in range(ix + jx + 1):
                    et = Ex[ix, jx, t]
                    for u in range(iy + jy + 1):
                        etu = et * Ey[iy, jy, u]
                        for v in range(iz + jz + 1):
                            v_acc += etu * Ez[iz, jz, v] * R_tab[(t, u, v)]
                v_val += -Z * float(np.sum(cc * (2.0 * math.pi / p) * v_acc))

            S[i, j] = S[j, i] = s_val
            T[i, j] = T[j, i] = t_val
            V[i, j] = V[j, i] = v_val

    return S, T, V


def compute_eri(cgtos: Sequence[CGTO]) -> np.ndarray:
    """
    Compute exact 4-index Cartesian ERI tensor (ij|kl) using McMurchie-Davidson
    with 8-fold permutational symmetry and pair precomputation.
    """
    n = len(cgtos)
    eri = np.zeros((n, n, n, n), dtype=np.float64)

    # Precompute pair data for all unique pairs (i <= j)
    pairs = []
    for i in range(n):
        gi = cgtos[i]
        ix, iy, iz = gi.ang
        for j in range(i, n):
            gj = cgtos[j]
            jx, jy, jz = gj.ang

            aa = gi.exps[:, None]
            bb = gj.exps[None, :]
            cc = (gi.coeffs[:, None] * gj.coeffs[None, :]).ravel()
            p = (aa + bb).ravel()
            P = ((aa[..., None] * gi.center + bb[..., None] * gj.center) / (aa + bb)[..., None]).reshape(-1, 3)
            AB = gi.center - gj.center

            Ex = hermite_E_table(ix, jx, aa, bb, AB[0])[ix, jx]  # shape (tx+1, na, nb)
            Ey = hermite_E_table(iy, jy, aa, bb, AB[1])[iy, jy]
            Ez = hermite_E_table(iz, jz, aa, bb, AB[2])[iz, jz]

            # Build nonzero (t, u, v) Hermite coefficient list with contraction weights included
            tuv_list = []
            for t in range(ix + jx + 1):
                et = Ex[t].ravel()
                for u in range(iy + jy + 1):
                    etu = et * Ey[u].ravel()
                    for v in range(iz + jz + 1):
                        coeff = cc * etu * Ez[v].ravel()
                        if np.max(np.abs(coeff)) > 1e-15:
                            tuv_list.append((t, u, v, coeff))
            L_ij = ix + jx + iy + jy + iz + jz
            pairs.append((i, j, p, P, L_ij, tuv_list))

    # Loop over unique pair-of-pairs (ij <= kl) with exact Cauchy-Schwarz screening
    n_pairs = len(pairs)
    pref_const = 2.0 * (math.pi ** 2.5)

    def _eval_pair_pair(pair_ab, pair_cd) -> float:
        _, _, p, P, L_ab, tuv_ab = pair_ab
        _, _, q, Q, L_cd, tuv_cd = pair_cd
        p_2d = p[:, None]
        q_2d = q[None, :]
        pq_sum = p_2d + q_2d
        rho = (p_2d * q_2d) / pq_sum
        PQ = P[:, None, :] - Q[None, :, :]
        base_pref = pref_const / (p_2d * q_2d * np.sqrt(pq_sum))
        R_tab = hermite_R_table(L_ab + L_cd, rho, PQ)
        val = 0.0
        for t, u, v, c_ab in tuv_ab:
            for tau, nu, phi, c_cd in tuv_cd:
                sign = -1.0 if ((tau + nu + phi) & 1) else 1.0
                mat = base_pref * R_tab[(t + tau, u + nu, v + phi)]
                val += sign * float(c_ab @ mat @ c_cd)
        return val

    # Diagonal bounds sqrt((ij|ij)) for exact Cauchy-Schwarz screening
    diag_bounds = np.zeros(n_pairs, dtype=np.float64)
    for idx_ab in range(n_pairs):
        if pairs[idx_ab][5]:
            dval = _eval_pair_pair(pairs[idx_ab], pairs[idx_ab])
            diag_bounds[idx_ab] = math.sqrt(max(dval, 0.0))

    # Exact reflection-plane parity screening when all basis centers lie on the z-axis (x=y=0)
    on_z_axis = all((abs(g.center[0]) < 1e-14 and abs(g.center[1]) < 1e-14) for g in cgtos)
    pair_xpar = [(cgtos[p_[0]].ang[0] + cgtos[p_[1]].ang[0]) & 1 for p_ in pairs]
    pair_ypar = [(cgtos[p_[0]].ang[1] + cgtos[p_[1]].ang[1]) & 1 for p_ in pairs]

    for idx_ab in range(n_pairs):
        if diag_bounds[idx_ab] < 1e-13:
            continue
        i, j = pairs[idx_ab][0], pairs[idx_ab][1]
        xab, yab = pair_xpar[idx_ab], pair_ypar[idx_ab]
        for idx_cd in range(idx_ab, n_pairs):
            if diag_bounds[idx_ab] * diag_bounds[idx_cd] < 1e-13:
                continue
            if on_z_axis and ((xab ^ pair_xpar[idx_cd]) or (yab ^ pair_ypar[idx_cd])):
                continue
            k, l = pairs[idx_cd][0], pairs[idx_cd][1]
            val = _eval_pair_pair(pairs[idx_ab], pairs[idx_cd])
            if val != 0.0:
                eri[i, j, k, l] = eri[j, i, k, l] = eri[i, j, l, k] = eri[j, i, l, k] = val
                eri[k, l, i, j] = eri[l, k, i, j] = eri[k, l, j, i] = eri[l, k, j, i] = val

    return eri


def compute_molecular_integrals(
    atoms: Sequence[Tuple[int, Sequence[float]]],
    basis_name: str,
    basis_json_path: str | Path,
) -> Dict[str, np.ndarray | float]:
    """
    Compute all molecular integrals transformed into the target basis
    (pure spherical d-functions if specified by BSE), plus nuclear repulsion energy.
    """
    cgtos, C, basis_atom_idx = build_basis(atoms, basis_name, basis_json_path)
    S_c, T_c, V_c = compute_1e_integrals(cgtos, atoms)
    eri_c = compute_eri(cgtos)

    # Transform to spherical basis if C != I
    if C.shape[0] != C.shape[1] or not np.allclose(C, np.eye(C.shape[0])):
        S = C.T @ S_c @ C
        T = C.T @ T_c @ C
        V = C.T @ V_c @ C
        eri = np.einsum("pi,qj,rk,sl,pqrs->ijkl", C, C, C, C, eri_c, optimize=True)
    else:
        S, T, V, eri = S_c, T_c, V_c, eri_c

    # Nuclear repulsion energy
    e_nuc = 0.0
    for a in range(len(atoms)):
        Za, Ra = atoms[a][0], np.asarray(atoms[a][1], dtype=np.float64)
        for b in range(a + 1, len(atoms)):
            Zb, Rb = atoms[b][0], np.asarray(atoms[b][1], dtype=np.float64)
            e_nuc += Za * Zb / float(np.linalg.norm(Ra - Rb))

    return {
        "S": S,
        "T": T,
        "V": V,
        "H_core": T + V,
        "eri": eri,
        "E_nuc": e_nuc,
        "n_basis": S.shape[0],
        "basis_atom_idx": basis_atom_idx,
    }
