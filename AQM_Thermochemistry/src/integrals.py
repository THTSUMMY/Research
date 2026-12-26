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
from scipy.special import gammainc, gammaln, hyp1f1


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
    if not isinstance(n, (int, np.integer)) or n < 0 or not np.all(np.isfinite(T) & (T >= 0)):
        raise ValueError("Boys order and argument must be nonnegative and finite")
    res = np.empty_like(T)
    small = T < 1e-10
    t = T[small]
    res[small] = 1 / (2*n + 1) - t / (2*n + 3) + 0.5*t*t / (2*n + 5)
    a = n + 0.5
    t = T[~small]
    reg = gammainc(a, t)
    # P(a,t) can underflow at high orders even when F_n itself is representable.
    ok = reg >= np.finfo(float).tiny
    vals = np.empty_like(t)
    vals[ok] = 0.5 * np.exp(gammaln(a) + np.log(reg[ok]) - a * np.log(t[ok]))
    if not ok.all():
        vals[~ok] = hyp1f1(a, a + 1, -t[~ok]) / (2*n + 1)
    res[~small] = vals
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


def hermite_R_table(L_max: int, p: np.ndarray, PC: np.ndarray) -> Dict[Tuple[int, int, int], np.ndarray]:
    """
    Compute R[t, u, v, ...] at n=0 for t + u + v <= L_max.
    p: array of shape (...)
    PC: array of shape (..., 3)
    """
    X = PC[..., 0]
    Y = PC[..., 1]
    Z = PC[..., 2]
    r2 = X * X + Y * Y + Z * Z
    T = p * r2

    # R_cur holds R^n for decreasing n from L_max down to 0
    # Cartesian d-shell quartets require total orders through eight.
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
    if not math.isfinite(norm_sq) or norm_sq <= 0:
        raise ValueError("Invalid contraction norm")
    return c / math.sqrt(norm_sq)


def build_basis(
    atoms: Sequence[Tuple[int, Sequence[float]]],
    basis_name: str,
    basis_json_path: str | Path,
) -> Tuple[List[CGTO], np.ndarray, np.ndarray]:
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
            func_type = sh.get("function_type", "gto")

            for l in ams:
                if l not in CART_ORDER:
                    raise NotImplementedError(f"Unsupported angular momentum l={l}")
            if not exps.size or not np.all(np.isfinite(exps) & (exps > 0)):
                raise ValueError("Shell exponents must be finite and positive")
            if not ams or not coeffs_list or (len(ams) > 1 and len(ams) != len(coeffs_list)):
                raise ValueError("Invalid angular momentum / contraction count")
            # General contractions share one l. SP shells have one vector per l.
            orders = ams * len(coeffs_list) if len(ams) == 1 else ams
            for l, raw in zip(orders, coeffs_list):
                rc = np.asarray(raw, dtype=float)
                if rc.shape != exps.shape or not np.isfinite(rc).all() or not rc.any():
                    raise ValueError("Invalid coefficients or exponent/coefficient length mismatch")
                mask = rc != 0
                for ang in CART_ORDER[l]:
                    coeff = _normalize_cgto(ang, exps[mask], rc[mask])
                    cgtos.append(CGTO(center, ang, exps[mask], coeff, a_idx))
                block = CART_TO_SPH_D.T if l == 2 and func_type == "gto_spherical" else np.eye(len(CART_ORDER[l]))
                trafo_blocks.append(block)
                basis_atom_idx.extend([a_idx] * block.shape[1])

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


def compute_eri(cgtos: Sequence[CGTO], eri_tol: float = 1e-13) -> np.ndarray:
    """
    Compute exact 4-index Cartesian ERI tensor (ij|kl) using McMurchie-Davidson
    with 8-fold permutational symmetry and pair precomputation.
    """
    if not np.isfinite(eri_tol) or eri_tol < 0 or not cgtos:
        raise ValueError("Expected nonempty basis and finite, nonnegative ERI tolerance")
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
                        if np.any(coeff):
                            tuv_list.append((t, u, v, coeff))
            L_ij = ix + jx + iy + jy + iz + jz
            pairs.append((i, j, p, P, L_ij, tuv_list))

    # Loop over unique pair-of-pairs (ij <= kl) with exact Cauchy-Schwarz screening
    n_pairs = len(pairs)
    pref_const = 2.0 * (math.pi ** 2.5)

    # Evaluate primitive quartets in batches. All rows in a batch share
    # primitive dimensions and maximum Hermite order, but not exponents.
    def evaluate(ab, cd):
        groups = {}
        for row, (a, b) in enumerate(zip(ab, cd)):
            key = (pairs[a][2].size, pairs[b][2].size, pairs[a][4] + pairs[b][4])
            groups.setdefault(key, []).append(row)
        values = np.zeros(len(ab))
        for (na, nb, order), rows in groups.items():
            chunk = max(1, 16384 // (na * nb))
            for start in range(0, len(rows), chunk):
                ids = rows[start:start + chunk]
                left = [pairs[ab[i]] for i in ids]
                right = [pairs[cd[i]] for i in ids]
                p = np.stack([a[2] for a in left])[:, :, None]
                q = np.stack([b[2] for b in right])[:, None, :]
                PQ = (np.stack([a[3] for a in left])[:, :, None, :]
                      - np.stack([b[3] for b in right])[:, None, :, :])
                pref = pref_const / (p * q * np.sqrt(p + q))
                table = hermite_R_table(order, p * q / (p + q), PQ)
                terms = {}
                for k, (a, b) in enumerate(zip(left, right)):
                    for t, u, v, ca in a[5]:
                        for x, y, z, cb in b[5]:
                            key = (t + x, u + y, v + z)
                            terms.setdefault(key, []).append((k, ca, cb, (-1)**(x+y+z)))
                result = np.zeros(len(ids))
                for key, entries in terms.items():
                    indices, ca, cb, signs = zip(*entries)
                    idx = np.asarray(indices)
                    integrals = np.einsum("ki,kij,kj->k", np.asarray(ca),
                                          (pref * table[key])[idx], np.asarray(cb))
                    np.add.at(result, idx, signs * integrals)
                values[ids] = result
        return values

    indices = np.arange(n_pairs)
    diagonal = evaluate(indices, indices)
    diag_bounds = np.sqrt(np.maximum(diagonal, 0.0))

    # Exact reflection-plane parity screening when all basis centers lie on the z-axis (x=y=0)
    on_z_axis = all((abs(g.center[0]) < 1e-14 and abs(g.center[1]) < 1e-14) for g in cgtos)
    pair_xpar = [(cgtos[p_[0]].ang[0] + cgtos[p_[1]].ang[0]) & 1 for p_ in pairs]
    pair_ypar = [(cgtos[p_[0]].ang[1] + cgtos[p_[1]].ang[1]) & 1 for p_ in pairs]

    max_bound = float(diag_bounds.max(initial=0.0))
    ab, cd = [], []
    for idx_ab in range(n_pairs):
        if diag_bounds[idx_ab] * max_bound < eri_tol:
            continue
        xab, yab = pair_xpar[idx_ab], pair_ypar[idx_ab]
        for idx_cd in range(idx_ab + 1, n_pairs):
            if diag_bounds[idx_ab] * diag_bounds[idx_cd] < eri_tol:
                continue
            if on_z_axis and ((xab ^ pair_xpar[idx_cd]) or (yab ^ pair_ypar[idx_cd])):
                continue
            ab.append(idx_ab)
            cd.append(idx_cd)
    values = evaluate(ab, cd)
    keep = indices[diag_bounds**2 >= eri_tol]
    pq = np.array([(a[0], a[1]) for a in pairs], dtype=np.intp)
    i, j = pq[np.concatenate((np.asarray(ab, dtype=np.intp), keep))].T
    k, l = pq[np.concatenate((np.asarray(cd, dtype=np.intp), keep))].T
    values = np.concatenate((values, diagonal[keep]))
    eri[i, j, k, l] = eri[j, i, k, l] = eri[i, j, l, k] = eri[j, i, l, k] = values
    eri[k, l, i, j] = eri[l, k, i, j] = eri[k, l, j, i] = eri[l, k, j, i] = values

    return eri


def compute_molecular_integrals(
    atoms: Sequence[Tuple[int, Sequence[float]]],
    basis_name: str,
    basis_json_path: str | Path,
    eri_tol: float = 1e-13,
) -> Dict[str, np.ndarray | float | str | Tuple[int, ...]]:
    """
    Compute all molecular integrals transformed into the target basis
    (pure spherical d-functions if specified by BSE), plus nuclear repulsion energy.
    """
    cgtos, C, basis_atom_idx = build_basis(atoms, basis_name, basis_json_path)
    S_c, T_c, V_c = compute_1e_integrals(cgtos, atoms)
    eri_c = compute_eri(cgtos, eri_tol=eri_tol)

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
        "basis_parity": np.array([(-1)**sum(cgtos[i].ang) for i in np.argmax(abs(C), axis=0)]),
        "atomic_numbers": tuple(z for z, _ in atoms),
        "basis_name": basis_name,
        "basis_json_path": str(Path(basis_json_path).resolve()),
    }
