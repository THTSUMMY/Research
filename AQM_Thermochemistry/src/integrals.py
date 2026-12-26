"""
First-principles Gaussian-type orbital (GTO) integral engine using the
McMurchie-Davidson Hermite Gaussian formalism.

Computes exact overlap S, kinetic T, nuclear attraction V, and two-electron
repulsion integrals (ERI) for s, p, d, f Cartesian/spherical contracted
GTOs loaded directly from official Basis Set Exchange JSON files.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Sequence, Tuple

import numpy as np

try:
    from numba import njit, prange
except ImportError:
    def njit(**kwargs):
        return lambda func: func

    prange = range


# CODATA 2022 (SI defining constants are exact). Input coordinates are in bohr.
BOHR_TO_ANG = 0.529177210544
ANG_TO_BOHR = 1.0 / BOHR_TO_ANG
BOHR_M = 5.29177210544e-11
HARTREE_J = 4.3597447222060e-18
HARTREE_TO_EV = HARTREE_J / 1.602176634e-19
HARTREE_TO_KJMOL = HARTREE_J * 6.02214076e23 / 1000.0
HARTREE_TO_KCALMOL = HARTREE_TO_KJMOL / 4.184
HARTREE_TO_CM1 = HARTREE_J / (6.62607015e-34 * 299792458.0 * 100.0)
BASIS_JSON = Path(__file__).resolve().parents[1] / "data" / "basis_sets.json"
ATOMIC_NUMBERS = {"H": 1, "Li": 3, "Be": 4}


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
    from scipy.special import gammainc, gammaln, hyp1f1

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
    # Four f shells require total orders through twelve.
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


# Cartesian angular momentum ordering for l = 0, 1, 2, 3
CART_ORDER = {
    0: [(0, 0, 0)],
    1: [(1, 0, 0), (0, 1, 0), (0, 0, 1)],
    2: [(2, 0, 0), (1, 1, 0), (1, 0, 1), (0, 2, 0), (0, 1, 1), (0, 0, 2)],
    3: [(3, 0, 0), (2, 1, 0), (2, 0, 1), (1, 2, 0), (1, 1, 1),
        (1, 0, 2), (0, 3, 0), (0, 2, 1), (0, 1, 2), (0, 0, 3)],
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
    # Overlap of normalized primitives at the same center depends only on L.
    a, b = exps[:, None], exps[None, :]
    overlap = (2 * np.sqrt(a*b) / (a+b)) ** (sum(ang) + 1.5)
    norm_sq = float(raw_coeffs @ overlap @ raw_coeffs)
    if not math.isfinite(norm_sq) or norm_sq <= 0:
        raise ValueError("Invalid contraction norm")
    return c / math.sqrt(norm_sq)


# Real solid harmonics in the Schlegel-Frisch convention, rows m=0,+1,-1,...
# (p is x,y,z). The polynomials below use the common normalization N(3,0,0).
# Each column must therefore be multiplied by N(3,0,0)/N(lx,ly,lz).
_f_polynomials = np.array([
    [0, 0, -1.5, 0, 0, 0, 0, -1.5, 0, 1],    # z(5z^2 - 3r^2)/2
    [-1, 0, 0, -1, 0, 4, 0, 0, 0, 0],
    [0, -1, 0, 0, 0, 0, -1, 0, 4, 0],
    [0, 0, 1, 0, 0, 0, 0, -1, 0, 0],
    [0, 0, 0, 0, 1, 0, 0, 0, 0, 0],
    [1, 0, 0, -3, 0, 0, 0, 0, 0, 0],
    [0, 3, 0, 0, 0, 0, -1, 0, 0, 0],
])
_f_factors = np.sqrt([1, 3/8, 3/8, 15/4, 15, 5/8, 5/8])
_f_ratios = np.sqrt([math.prod(double_factorial(2*i-1) for i in xyz) / 15
                     for xyz in CART_ORDER[3]])
CART_TO_SPH_F = _f_factors[:, None] * _f_polynomials * _f_ratios
CART_TO_SPH = {0: np.eye(1), 1: np.eye(3), 2: CART_TO_SPH_D, 3: CART_TO_SPH_F}


def _parse_atoms(atoms):
    """Keep the basis element independent of the effective point charge."""
    elements, centers, charges = [], [], []
    for atom in atoms:
        if len(atom) not in (2, 3):
            raise ValueError("Expected (element, coordinates[, z_eff])")
        symbol, coords = atom[:2]
        ghost = False
        if isinstance(symbol, str):
            ghost = symbol.lower().startswith("bq_")
            name = symbol[3:] if ghost else symbol
            symbol = ATOMIC_NUMBERS.get(name.capitalize(), name)
            if isinstance(symbol, str) and symbol.isdecimal():
                symbol = int(symbol)
        if not isinstance(symbol, (int, np.integer)) or symbol <= 0:
            raise ValueError(f"Invalid element {atom[0]!r}")
        z = float(atom[2]) if len(atom) == 3 else (0 if ghost else int(symbol))
        center = np.asarray(coords, dtype=np.float64)
        if center.shape != (3,) or not np.isfinite(center).all():
            raise ValueError("Coordinates must be three finite values in bohr")
        if not math.isfinite(z) or z < 0 or (ghost and z != 0):
            raise ValueError("Invalid nuclear charge for this center")
        elements.append(int(symbol))
        centers.append(center)
        charges.append(z)
    if not elements:
        raise ValueError("Expected at least one atom")
    return tuple(elements), np.array(centers), tuple(charges)


class Basis(tuple):
    """Legacy (cgtos, C, atom_idx) tuple with additional basis metadata."""

    def __new__(cls, cgtos, transform, atom_idx, spherical):
        obj = super().__new__(cls, (cgtos, transform, atom_idx))
        obj.is_spherical = bool(spherical)
        obj.harmonic_convention = ("spherical (5d, 7f)" if spherical
                                   else "cartesian (6d)")
        return obj

    def __getnewargs__(self):
        return (*self, self.is_spherical)

    @property
    def metadata(self):
        return {"is_spherical": self.is_spherical, "harmonic_convention": self.harmonic_convention}


def build_basis(atoms, basis_name: str, basis_json_path: str | Path = BASIS_JSON,
                *, spherical: bool | None = None) -> Basis:
    """Build normalized Cartesian AOs and the n_cart by n_basis transformation."""
    elements, centers, _ = _parse_atoms(atoms)
    return _build_basis(elements, centers, basis_name, basis_json_path, spherical)


def _build_basis(elements, centers, basis_name, basis_json_path, spherical):
    with open(basis_json_path, "r", encoding="utf-8") as f:
        bdata = json.load(f)[basis_name.lower()]
    if spherical is None:
        name = basis_name.lower()
        if name.startswith("cc-"):
            spherical = True
        elif name in ("sto-3g", "6-31g", "6-31g**"):
            spherical = False
        else:
            spherical = bdata.get("spherical", "gto_spherical" in bdata.get("function_types", ()))
            if "spherical" not in bdata and "function_types" not in bdata:
                spherical = any(sh.get("function_type") == "gto_spherical"
                                for z in elements for sh in
                                bdata["elements"][str(z)]["electron_shells"])
    cgtos, blocks, atom_idx = [], [], []
    for a_idx, (z, center) in enumerate(zip(elements, centers)):
        if str(z) not in bdata["elements"]:
            raise ValueError(f"No {basis_name} basis for atomic number {z}")
        for sh in bdata["elements"][str(z)]["electron_shells"]:
            exps = np.asarray(sh["exponents"], dtype=float)
            ams, coeffs = sh["angular_momentum"], sh["coefficients"]
            for l in ams:
                if l not in CART_ORDER:
                    raise NotImplementedError(f"Unsupported angular momentum l={l}")
            if exps.ndim != 1 or not exps.size or not np.all(np.isfinite(exps) & (exps > 0)):
                raise ValueError("Shell exponents must be finite and positive")
            if not ams or not coeffs or (len(ams) > 1 and len(ams) != len(coeffs)):
                raise ValueError("Invalid angular momentum / contraction count")
            # General contractions share one l. SP shells have one vector per l.
            orders = ams * len(coeffs) if len(ams) == 1 else ams
            for l, raw in zip(orders, coeffs):
                rc = np.asarray(raw, dtype=float)
                if rc.shape != exps.shape or not np.isfinite(rc).all() or not rc.any():
                    raise ValueError("Invalid coefficients or exponent/coefficient length mismatch")
                mask = rc != 0
                alpha, weights = exps[mask], rc[mask]
                for ang in CART_ORDER[l]:
                    coeff = _normalize_cgto(ang, alpha, weights)
                    cgtos.append(CGTO(center, ang, alpha, coeff, a_idx))
                block = CART_TO_SPH[l].T if spherical else np.eye(len(CART_ORDER[l]))
                blocks.append(block)
                atom_idx.extend([a_idx] * block.shape[1])

    transform = np.zeros((len(cgtos), len(atom_idx)))
    i = j = 0
    for block in blocks:
        m, n = block.shape
        transform[i:i+m, j:j+n] = block
        i += m
        j += n
    return Basis(cgtos, transform, np.asarray(atom_idx, dtype=np.intp), spherical)


# Compact Hermite indices, in increasing total degree. The first N[L] indices
# span all derivatives through L. A pair needs degree 6 and a quartet degree 12.
_N = np.array([math.comb(l+3, 3) for l in range(13)])
_XYZ = [(x, y, l-x-y) for l in range(13) for x in range(l+1) for y in range(l-x+1)]
_INDEX = np.zeros((13, 13, 13), dtype=np.int64)
for _i, _xyz in enumerate(_XYZ):
    _INDEX[_xyz] = _i
_PAIR_XYZ = np.asarray(_XYZ[:_N[6]])
_SUM = _INDEX[tuple(np.moveaxis(_PAIR_XYZ[:, None] + _PAIR_XYZ[None, :], -1, 0))]
_SIGN = (-1.0) ** _PAIR_XYZ.sum(axis=1)


def _r_steps():
    steps = np.zeros((len(_XYZ), 4), dtype=np.int64)
    for i, xyz in enumerate(_XYZ[1:], 1):
        axis = next(k for k, v in enumerate(xyz) if v)
        prev = list(xyz)
        prev[axis] -= 1
        first = _INDEX[tuple(prev)]
        second = 0
        if prev[axis]:
            prev[axis] -= 1
            second = _INDEX[tuple(prev)]
        steps[i] = axis, first, second, xyz[axis]-1
    return steps


_STEPS = _r_steps()


@njit(cache=True)
def _coulomb(order, rho, delta, r, boys):
    """Fill R^0 in-place. Start Boys recursion at its numerically stable end."""
    t = rho * (delta[0]**2 + delta[1]**2 + delta[2]**2)
    e = math.exp(-t)
    if t < order + 1.0:
        # Positive Kummer series for the highest order, followed by descent.
        term = 1.0 / (2*order + 1)
        total = term
        k = 1
        while term > 1e-17 * total:
            term *= t / (order + k + 0.5)
            total += term
            k += 1
        boys[order] = e * total
        for n in range(order, 0, -1):
            boys[n-1] = (2*t*boys[n] + e) / (2*n-1)
    else:
        boys[0] = 0.5 * math.sqrt(math.pi/t) * math.erf(math.sqrt(t))
        for n in range(order):
            boys[n+1] = ((2*n+1)*boys[n] - e) / (2*t)
    scale = 1.0
    for n in range(order+1):
        boys[n] *= scale
        scale *= -2*rho
    for n in range(order, -1, -1):
        # Descending indices leave both lower-degree parents intact.
        for i in range(_N[order-n]-1, 0, -1):
            axis, a, b, m = _STEPS[i]
            r[i] = delta[axis] * r[a] + m * r[b]
        r[0] = boys[n]


@njit(cache=True)
def _axis_table(E, i, j, a, b, dist):
    """One Cartesian axis. The Gaussian product prefactor is applied separately."""
    p = a+b
    E.fill(0.0)
    E[0, 0, 0] = 1.0
    for x in range(i+1):
        for y in range(j+1):
            if x+y == 0:
                continue
            u, v = (x-1, y) if x else (x, y-1)
            shift = (-b if x else a) * dist / p
            for t in range(x+y+1):
                val = shift * E[u, v, t] + (t+1) * E[u, v, t+1]
                if t:
                    val += 0.5/p * E[u, v, t-1]
                E[x, y, t] = val


@njit(cache=True)
def _kinetic(E, i, j, b):
    d = b*(2*j+1)*E[i, j, 0] - 2*b*b*E[i, j+2, 0]
    if j >= 2:
        d -= 0.5*j*(j-1)*E[i, j-2, 0]
    return d


@njit(cache=True)
def _prepare(pairs, starts, centers, angular, exps, weights, counts, nuclei, charges):
    """Expand each primitive product once for S, T, V and both sides of the ERI."""
    size = starts[-1]
    products = np.empty((size, 4))
    # At most (2+1)^3 terms for any Cartesian product with total degree <= 6.
    indices = np.empty((size, 27), dtype=np.int32)
    coeff = np.empty((size, 27))
    signed = np.empty_like(coeff)
    nnz = np.empty(size, dtype=np.int32)
    one = np.zeros((3, len(centers), len(centers)))
    Ex, Ey, Ez = np.empty((3, 4, 6, 10))
    r, boys, delta = np.empty(455), np.empty(13), np.empty(3)
    one_body = len(nuclei) > 0
    extra = 2 if one_body else 0
    for row in range(len(pairs)):
        i, j = pairs[row]
        ix, iy, iz = angular[i]
        jx, jy, jz = angular[j]
        order = ix+iy+iz+jx+jy+jz
        ab = centers[i] - centers[j]
        dist2 = ab[0]**2 + ab[1]**2 + ab[2]**2
        h = starts[row]
        s_val = t_val = v_val = 0.0
        for ai in range(counts[i]):
            a = exps[i, ai]
            for bj in range(counts[j]):
                b = exps[j, bj]
                p = a+b
                products[h, 0] = p
                for axis in range(3):
                    products[h, axis+1] = centers[i, axis] - b/p * ab[axis]
                w = weights[i, ai] * weights[j, bj] * math.exp(-a*b/p*dist2)
                _axis_table(Ex, ix, jx+extra, a, b, ab[0])
                _axis_table(Ey, iy, jy+extra, a, b, ab[1])
                _axis_table(Ez, iz, jz+extra, a, b, ab[2])
                k = 0
                for x in range(ix+jx+1):
                    for y in range(iy+jy+1):
                        xy = w * Ex[ix, jx, x] * Ey[iy, jy, y]
                        for z in range(iz+jz+1):
                            value = xy * Ez[iz, jz, z]
                            if value != 0:
                                idx = _INDEX[x, y, z]
                                indices[h, k] = idx
                                coeff[h, k] = value
                                signed[h, k] = value * _SIGN[idx]
                                k += 1
                nnz[h] = k
                if one_body:
                    sx, sy, sz = Ex[ix, jx, 0], Ey[iy, jy, 0], Ez[iz, jz, 0]
                    pref = w * (math.pi/p)**1.5
                    s_val += pref * sx * sy * sz
                    t_val += pref * (_kinetic(Ex, ix, jx, b) * sy * sz
                                     + sx * _kinetic(Ey, iy, jy, b) * sz
                                     + sx * sy * _kinetic(Ez, iz, jz, b))
                    for c in range(len(nuclei)):
                        if charges[c] == 0:
                            continue
                        for axis in range(3):
                            delta[axis] = products[h, axis+1] - nuclei[c, axis]
                        _coulomb(order, p, delta, r, boys)
                        acc = 0.0
                        for u in range(k):
                            acc += coeff[h, u] * r[indices[h, u]]
                        v_val -= charges[c] * (2*math.pi/p) * acc
                h += 1
        one[0, i, j] = one[0, j, i] = s_val
        one[1, i, j] = one[1, j, i] = t_val
        one[2, i, j] = one[2, j, i] = v_val
    return one, (products, indices, coeff, signed, nnz)


def _pair_data(cgtos, nuclei=None, charges=()):
    """Group AO pairs with identical primitive product centers, exponents and L."""
    if not cgtos:
        raise ValueError("Expected a nonempty basis")
    shells = {}
    counts = np.array([len(g.exps) for g in cgtos], dtype=np.int64)
    exps = np.zeros((len(cgtos), counts.max()))
    weights = np.zeros_like(exps)
    centers = np.array([g.center for g in cgtos], dtype=float)
    angular = np.array([g.ang for g in cgtos], dtype=np.int64)
    if centers.shape != (len(cgtos), 3):
        raise ValueError("Expected three coordinates per GTO")
    for i, g in enumerate(cgtos):
        l = sum(g.ang)
        if l not in CART_ORDER or tuple(g.ang) not in CART_ORDER[l]:
            raise ValueError(f"Invalid Cartesian angular momentum {g.ang}")
        if not counts[i] or len(g.coeffs) != counts[i]:
            raise ValueError("Invalid contraction length")
        exps[i, :counts[i]], weights[i, :counts[i]] = g.exps, g.coeffs
        key = l, tuple(g.center), tuple(g.exps)
        shells.setdefault(key, []).append(i)
    groups = list(shells.values())
    pairs, offsets, orders = [], [0], []
    for a, left in enumerate(groups):
        for b, right in enumerate(groups[:a+1]):
            pairs.extend((i, j) for i in left for j in right if a != b or i >= j)
            offsets.append(len(pairs))
            orders.append(sum(cgtos[left[0]].ang) + sum(cgtos[right[0]].ang))
    pairs = np.asarray(pairs, dtype=np.int64)
    starts = np.zeros(len(pairs)+1, dtype=np.int64)
    starts[1:] = np.cumsum(counts[pairs[:, 0]] * counts[pairs[:, 1]])
    if nuclei is None:
        nuclei = np.empty((0, 3))
    one, data = _prepare(pairs, starts, centers, angular, exps, weights, counts,
                         nuclei, np.asarray(charges, dtype=float))
    return one, (pairs, np.asarray(offsets), np.asarray(orders), starts, data)


@njit(cache=True)
def _quartet(a, b, offsets, orders, starts, data, out, r, boys, delta):
    """Accumulate one shell quartet into the lower triangle of the pair matrix."""
    products, indices, coeff, signed, nnz = data
    ia, ib = offsets[a], offsets[b]
    order = orders[a] + orders[b]
    for u in range(starts[ia+1] - starts[ia]):
        x = starts[ia] + u
        p = products[x, 0]
        for v in range(starts[ib+1] - starts[ib]):
            y = starts[ib] + v
            q = products[y, 0]
            for axis in range(3):
                delta[axis] = products[x, axis+1] - products[y, axis+1]
            _coulomb(order, p*q/(p+q), delta, r, boys)
            pref = 2*math.pi**2.5 / (p*q*math.sqrt(p+q))
            for i in range(ia, offsets[a+1]):
                h = starts[i] + u
                for j in range(ib, min(i+1, offsets[b+1])):
                    k = starts[j] + v
                    total = 0.0
                    for m in range(nnz[h]):
                        t = indices[h, m]
                        value = 0.0
                        for n in range(nnz[k]):
                            value += signed[k, n] * r[_SUM[t, indices[k, n]]]
                        total += coeff[h, m] * value
                    out[i, j] += pref * total


@njit(cache=True, parallel=True)
def _off_diagonal(offsets, orders, starts, data, bounds, tol, out):
    # Each task owns a disjoint shell quartet. Flatten the triangular work list.
    ng = len(orders)
    for task in prange(ng*(ng-1)//2):
        a = int((1.0 + math.sqrt(1.0 + 8.0*task)) * 0.5)
        b = int(task) - a*(a-1)//2
        if bounds[a] * bounds[b] >= tol:
            _quartet(a, b, offsets, orders, starts, data, out,
                     np.empty(455), np.empty(13), np.empty(3))


@njit(cache=True)
def _diagonal(offsets, orders, starts, data, out):
    bounds = np.zeros(len(orders))
    r, boys, delta = np.empty(455), np.empty(13), np.empty(3)
    for a in range(len(orders)):
        _quartet(a, a, offsets, orders, starts, data, out, r, boys, delta)
        for i in range(offsets[a], offsets[a+1]):
            bounds[a] = max(bounds[a], math.sqrt(max(out[i, i], 0.0)))
    return bounds


def _transform_pairs(packed, lookup, transform, i, j):
    """Apply the sparse AO-pair transformation on each side without a dense Kronecker product."""
    components = [np.flatnonzero(col) for col in transform.T]
    rows = []
    for a, b in zip(i, j):
        x, y = components[a][:, None], components[b]
        rows.append((lookup[x, y].ravel(), (transform[x, a] * transform[y, b]).ravel()))
    for _ in range(2):
        result = np.empty((len(rows), packed.shape[1]))
        for k, (indices, weights) in enumerate(rows):
            result[k] = weights @ packed[indices]
        packed = result.T
    return (packed + packed.T) * 0.5


def _eri_from_pairs(pair_data, eri_tol, transform=None):
    if not np.isfinite(eri_tol) or eri_tol < 0:
        raise ValueError("Expected a finite, nonnegative ERI tolerance")
    pairs, offsets, orders, starts, data = pair_data
    packed = np.zeros((len(pairs), len(pairs)))
    bounds = _diagonal(offsets, orders, starts, data, packed)
    _off_diagonal(offsets, orders, starts, data, bounds, eri_tol, packed)
    # Apply individual Schwarz products before the basis change, including
    # diagonal entries. Use the unscreened diagonal for every bound.
    if eri_tol:
        norms = np.sqrt(np.maximum(packed.diagonal(), 0.0))
        packed[np.multiply.outer(norms, norms) < eri_tol] = 0.0
    packed += np.tril(packed, -1).T
    n = int(pairs.max()) + 1
    lookup = np.empty((n, n), dtype=np.int64)
    i, j = pairs.T
    lookup[i, j] = lookup[j, i] = np.arange(len(pairs))
    if transform is not None:
        # Transform in pair space before expanding the eight permutations.
        # Each spherical AO uses at most three normalized Cartesian AOs.
        n = transform.shape[1]
        i, j = np.tril_indices(n)
        packed = _transform_pairs(packed, lookup, transform, i, j)
        lookup = np.empty((n, n), dtype=np.int64)
        lookup[i, j] = lookup[j, i] = np.arange(len(i))
    return packed[lookup[:, :, None, None], lookup]


def compute_1e_integrals(cgtos: Sequence[CGTO], atoms):
    """Cartesian S, T and V for the supplied basis and nuclear point charges."""
    _, centers, charges = _parse_atoms(atoms)
    one, _ = _pair_data(cgtos, centers, charges)
    return tuple(one)


def compute_eri(cgtos: Sequence[CGTO] | Basis, eri_tol: float = 1e-13) -> np.ndarray:
    """Return (ij|kl) for Cartesian CGTOs or in the target basis for a full Basis."""
    transform = None
    if isinstance(cgtos, Basis):
        cgtos, c, _ = cgtos
        if c.shape[0] != c.shape[1]:
            transform = c
    return _eri_from_pairs(_pair_data(cgtos)[1], eri_tol, transform)


def compute_molecular_integrals(atoms, basis_name: str, basis_json_path: str | Path = BASIS_JSON,
                                eri_tol: float = 1e-13, *, spherical: bool | None = None) -> dict:
    """Compute molecular integrals in atomic units. Ghosts retain basis functions only.

    Atom formats: (Z or symbol, xyz_bohr), ("Bq_H", xyz_bohr), or
    (Z or symbol, xyz_bohr, effective_charge). Use eri_tol=0 to disable screening.
    """
    elements, centers, charges = _parse_atoms(atoms)
    e_nuc = 0.0
    for a, za in enumerate(charges):
        for b, zb in enumerate(charges[:a]):
            if za and zb:
                dist = float(np.linalg.norm(centers[a] - centers[b]))
                if dist == 0:
                    raise ValueError("Coincident charged nuclei")
                e_nuc += za * zb / dist
    basis = _build_basis(elements, centers, basis_name, basis_json_path, spherical)
    cgtos, C, basis_atom_idx = basis
    one, pairs = _pair_data(cgtos, centers, charges)
    transform = C if C.shape[0] != C.shape[1] else None
    S, T, V = one if transform is None else C.T @ one @ C
    eri = _eri_from_pairs(pairs, eri_tol, transform)
    return {
        "S": S, "T": T, "V": V, "H_core": T + V, "eri": eri, "E_nuc": e_nuc,
        "n_basis": S.shape[0],
        "basis_atom_idx": basis_atom_idx,
        "basis_parity": np.array([(-1)**sum(cgtos[i].ang) for i in np.argmax(abs(C), axis=0)]),
        "atomic_numbers": charges,
        "nuclear_charges": charges,
        "basis_atomic_numbers": elements,
        "basis_name": basis_name,
        "basis_json_path": str(Path(basis_json_path).resolve()),
        **basis.metadata,
    }


compute_integrals = compute_molecular_integrals
