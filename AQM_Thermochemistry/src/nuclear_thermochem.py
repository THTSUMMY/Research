"""
Nuclear radial Schrodinger solver (Colbert-Miller sinc-DVR) and exact
quantum statistical thermochemistry module with identical-particle
nuclear spin statistics (ortho/para-H2 vs distinguishable-nuclei LiH).
"""

from __future__ import annotations

import math
from typing import Dict, List, Tuple

import numpy as np
from scipy.interpolate import CubicSpline, CubicHermiteSpline, PchipInterpolator
from scipy.linalg import eigh
from scipy.special import logsumexp

# CODATA 2022 physical constants
H_PLANCK = 6.62607015e-34        # J s
HBAR = H_PLANCK / (2.0 * math.pi)
C_LIGHT = 2.99792458e8           # m/s
K_B = 1.380649e-23               # J/K
N_A = 6.02214076e23              # 1/mol
R_GAS = N_A * K_B                # 8.31446261815324 J/(mol K)
HARTREE_J = 4.3597447222060e-18  # J
BOHR_M = 5.29177210544e-11       # m
BOHR_ANG = BOHR_M * 1e10         # 0.529177210544 Angstrom
AMU_KG = 1.66053906892e-27       # kg
ME_KG = 9.1093837139e-31         # kg
AMU_TO_ME = AMU_KG / ME_KG       # 1822.888486

HARTREE_TO_KJMOL = HARTREE_J * N_A / 1000.0            # 2625.49963948 kJ/mol
HARTREE_TO_EV = HARTREE_J / 1.602176634e-19            # 27.211386246 eV
HARTREE_TO_CM1 = HARTREE_J / (H_PLANCK * C_LIGHT * 100.0)  # 219474.631363 cm^-1
P_STD = 1.0e5  # 1 bar standard pressure (NIST-JANAF convention)

# Neutral isotopic atomic masses (Da), including bound electrons.
MASS_CONVENTION = "atomic_mass"
MASS_D = 2.01410177812     # 2H (deuterium atom) atomic mass (Da)
MASS_D2 = MASS_D           # Backward-compatible alias for deuterium atomic mass
MASS_BE9_PLUS = 9.012183065 - ME_KG/AMU_KG
MASS_H1 = 1.00782503223
MASS_LI7 = 7.0160034366


def _require_positive(**values):
    for name, value in values.items():
        if not np.all(np.isfinite(value) & (np.asarray(value) > 0)):
            raise ValueError(f"{name} must be finite and positive")


def reduced_mass_au(m1_da: float, m2_da: float) -> float:
    _require_positive(m1=m1_da, m2=m2_da)
    return (m1_da * m2_da / (m1_da + m2_da)) * AMU_TO_ME


def build_pes_interpolator(R_grid: np.ndarray, E_grid: np.ndarray, E_asymp: float):
    """Local cubic well smoothly joined (C1) to a shape-preserving PCHIP tail."""
    R_grid = np.asarray(R_grid, dtype=float)
    E_grid = np.asarray(E_grid, dtype=float)
    if (R_grid.ndim != 1 or R_grid.shape != E_grid.shape or len(R_grid) < 4
            or not np.all(np.diff(R_grid) > 0) or not np.isfinite(E_asymp)):
        raise ValueError("Invalid PES grid or dissociation limit")
    i = int(np.argmin(E_grid))
    if not 0 < i < len(R_grid) - 1:
        raise ValueError("PES minimum must be interior")
    # Match PCHIP slopes from the join onward. The single preceding
    # Hermite interval interpolates both the well and tail tangents.
    join = min(i + 4, len(R_grid) - 1)
    end = min(join + 2, len(R_grid))
    well = CubicSpline(R_grid[:end], E_grid[:end])
    slopes = PchipInterpolator(R_grid, E_grid)(R_grid, 1)
    slopes[:join] = well(R_grid[:join], 1)
    cs = CubicHermiteSpline(R_grid, E_grid, slopes, extrapolate=False)
    roots = cs.derivative().roots(extrapolate=False)
    minima = [r for r in roots if R_grid[i-1] <= r <= R_grid[i+1] and cs(r, 2) > 0]
    if not minima:
        raise ValueError("No equilibrium minimum with positive curvature")
    R_e = float(min(minima, key=cs))
    E_min, k_e = float(cs(R_e)), float(cs(R_e, 2))
    if not np.isfinite(k_e) or k_e <= 0:
        raise ValueError("Equilibrium curvature must be finite and positive")
    # Test all extrema and knots, including the continuation to dissociation.
    # A running maximum also catches cumulative decreases across flat knots.
    critical = np.unique(np.r_[R_e, R_grid[R_grid > R_e], roots[roots > R_e]])
    values = np.r_[cs(critical), E_asymp]
    if not np.isfinite(values).all() or np.any(np.maximum.accumulate(values) - values > 1e-6):
        raise ValueError("Nonmonotone dissociation side or spurious secondary well")

    R_min, R_max = float(R_grid[0]), float(R_grid[-1])
    # Fit short-range exponential decay parameter from first two points
    dE_left = float(cs(R_min, 1))
    E_left = float(E_grid[0])

    # Fit smooth tail to E_asymp for R > R_max
    E_right = float(E_grid[-1])
    diff_right = E_right - E_asymp
    dE_right = float(cs(R_max, 1))
    # If tail is smoothly approaching E_asymp from below with positive slope
    if diff_right < -1e-9 and dE_right > 0:
        alpha_tail = min(max(dE_right / (-diff_right), 0.3), 5.0)
    else:
        alpha_tail = 1.0

    def V_func(R: np.ndarray) -> np.ndarray:
        R_arr = np.asarray(R, dtype=np.float64)
        out = np.empty_like(R_arr)
        mid = (R_arr >= R_min) & (R_arr <= R_max)
        left = R_arr < R_min
        right = R_arr > R_max
        if np.any(mid):
            out[mid] = cs(R_arr[mid])
        if np.any(left):
            # Smoothly matched linear + steep quadratic repulsive wall
            dr = R_arr[left] - R_min
            out[left] = E_left + dE_left * dr + 5.0 * dr * dr
        if np.any(right):
            dr = R_arr[right] - R_max
            out[right] = E_asymp + diff_right * np.exp(-alpha_tail * dr)
        return out

    return V_func, cs, R_e, E_min, k_e


def solve_rovibrational_dvr(
    V_func,
    E_asymp: float,
    mu_au: float,
    R_min: float = 0.4,
    R_max: float = 12.0,
    n_grid: int = 300,
    J_hard_limit: int = 120,
    binding_tolerance: float = 1e-6,
    tail_points: int = 5,
    tail_tolerance: float = 1e-5,
) -> Dict[str, object]:
    """Bound sinc-DVR states. Energies and binding_tolerance are in Hartree."""
    _require_positive(mu_au=mu_au, R_min=R_min, R_max=R_max, tail_tolerance=tail_tolerance)
    if (R_min >= R_max or not 0 < tail_points < n_grid or J_hard_limit < 0
            or not np.isfinite(binding_tolerance) or binding_tolerance < 0 or not np.isfinite(E_asymp)):
        raise ValueError("Invalid DVR grid, binding tolerance or cutoff")
    R = np.linspace(R_min, R_max, n_grid)
    dR = R[1] - R[0]

    # Colbert-Miller kinetic energy matrix (exact for infinite-domain sinc basis)
    idx = np.arange(n_grid)
    diff = idx[:, None] - idx[None, :]
    T = np.zeros((n_grid, n_grid), dtype=np.float64)
    np.fill_diagonal(T, math.pi * math.pi / 3.0)
    off = diff != 0
    T[off] = 2.0 * ((-1.0) ** diff[off]) / (diff[off].astype(np.float64) ** 2)
    T /= 2.0 * mu_au * dR * dR

    V0 = V_func(R)
    levels: List[Tuple[int, int, float]] = []  # (v, J, E_hartree)
    j0_levels: List[float] = []

    cutoff = E_asymp - binding_tolerance
    max_tail = 0.0
    for J in range(J_hard_limit + 1):
        V_eff = V0 + J * (J + 1) / (2.0 * mu_au * R * R)
        H = T + np.diag(V_eff)
        evals, vectors = eigh(H, subset_by_value=(-np.inf, cutoff))
        bound = evals[evals < cutoff]
        if len(bound) == 0:
            break
        if J == J_hard_limit:
            raise RuntimeError(f"Bound states remain at J_hard_limit={J}")
        # DVR eigenvectors already include the quadrature normalization.
        tails = np.sum(vectors[-tail_points:, :len(bound)]**2, axis=0)
        max_tail = max(max_tail, float(tails.max()))
        if max_tail > tail_tolerance:
            raise RuntimeError(f"DVR outer boundary probability {max_tail:.3e} at J={J}, "
                               f"v={tails.argmax()} exceeds {tail_tolerance:g}. Increase R_max")
        levels.extend((v, J, float(e)) for v, e in enumerate(bound))
        if J == 0:
            j0_levels = bound.tolist()
    if not j0_levels:
        raise RuntimeError("No bound J=0 states on the DVR grid")
    first_unbound = J

    E_00 = j0_levels[0]
    E_10 = j0_levels[1] if len(j0_levels) > 1 else math.nan
    E_20 = j0_levels[2] if len(j0_levels) > 2 else math.nan

    # Fit E(0,J) - E(0,0) = B_0 x - D_0_rot x^2, x = J(J+1).
    rot = np.array([e for v, J, e in levels if v == 0 and J <= 3]) - E_00
    B_eff = rot[1] / 2 if len(rot) >= 2 else math.nan
    B_0_au = D_rot = math.nan
    if len(rot) == 4:
        x = np.array([0., 2., 6., 12.])
        B_0_au, D_rot = np.linalg.lstsq(np.column_stack((x, -x**2)), rot, rcond=None)[0]

    # Dunham-style fundamental nu_01 and anharmonicity omega_e x_e
    nu_01_cm1 = (E_10 - E_00) * HARTREE_TO_CM1 if not math.isnan(E_10) else math.nan
    nu_12_cm1 = (E_20 - E_10) * HARTREE_TO_CM1 if not math.isnan(E_20) else math.nan
    wexe_cm1 = 0.5 * (nu_01_cm1 - nu_12_cm1) if not math.isnan(nu_12_cm1) else math.nan
    we_anharm_cm1 = nu_01_cm1 + 2.0 * wexe_cm1 if not math.isnan(wexe_cm1) else math.nan

    return {
        "levels": levels,
        "J_max_bound": first_unbound - 1,
        "J_first_unbound": first_unbound,
        "rotational_cutoff_converged": True,
        "binding_tolerance": binding_tolerance,
        "max_tail_probability": max_tail,
        "tail_tolerance": tail_tolerance,
        "tail_points": tail_points,
        "mass_convention": MASS_CONVENTION,
        "B_0_eff_cm1": B_eff * HARTREE_TO_CM1,
        "D_0_rot_cm1": D_rot * HARTREE_TO_CM1,
        "we_3level_cm1": we_anharm_cm1,
        "wexe_3level_cm1": wexe_cm1,
        "j0_levels": j0_levels,
        "E_00": E_00,
        "nu_01_cm1": nu_01_cm1,
        "we_anharm_cm1": we_anharm_cm1,
        "wexe_cm1": wexe_cm1,
        "B_0_cm1": B_0_au * HARTREE_TO_CM1,
        "Theta_rot_K": (B_0_au * HARTREE_J) / K_B,
        "n_bound_states": len(levels),
        "n_vib_J0": len(j0_levels),
    }


def _partition_thermo(
    levels: List[Tuple[int, int, float]],
    T_array: np.ndarray,
    weight_fn,
    E_ref: float,
    g_nuc_total: float = 1.0,
) -> Dict[str, np.ndarray]:
    """
    Compute exact quantum statistical mechanics observables from rovibrational
    energy levels E_{v,J} (in Hartree), referenced to E_ref.
    Returns arrays over T_array for:
      Z, U_int (kJ/mol), C_V_int (J/(mol K)), S_int_total (J/(mol K)),
      S_int_practical (J/(mol K), subtracting R*ln(g_nuc_total)).
    """
    T_arr = np.asarray(T_array, dtype=np.float64)
    _require_positive(T=T_arr, g_nuc_total=g_nuc_total)
    if not levels or T_arr.ndim != 1 or not T_arr.size:
        raise ValueError("Expected levels and a nonempty temperature vector")
    eps_J = np.array([(e - E_ref) * HARTREE_J for (_, _, e) in levels], dtype=np.float64)
    deg = np.array([weight_fn(J) * (2 * J + 1) for (_, J, _) in levels], dtype=np.float64)
    mask = deg > 0
    eps_J = eps_J[mask]
    deg = deg[mask]

    if not deg.size or not np.isfinite(eps_J).all():
        raise ValueError("Empty or invalid statistical manifold")
    e_min = eps_J.min()
    excitation = eps_J - e_min
    beta = 1 / (K_B * T_arr)
    log_weights = np.log(deg) - beta[:, None] * excitation
    log_shift = logsumexp(log_weights, axis=1)
    log_Z = log_shift - beta * e_min
    probabilities = np.exp(log_weights - log_shift[:, None])
    average = probabilities @ excitation
    variance = np.sum(probabilities * (excitation - average[:, None])**2, axis=1)
    U_int = N_A * (average + e_min) / 1000
    CV_int = R_GAS * beta**2 * variance
    S_tot = R_GAS * (log_shift + beta * average)
    S_prac = S_tot - R_GAS * math.log(g_nuc_total)
    with np.errstate(over="ignore"):
        Z = np.exp(log_Z)
    return {
        "T": T_arr,
        "Z": Z,
        "log_Z": log_Z,
        "U_int_kJmol": U_int,
        "CV_int_JmolK": CV_int,
        "S_int_total_JmolK": S_tot,
        "S_int_practical_JmolK": S_prac,
    }


def translational_entropy(mass_da: float, T: float, P: float = P_STD) -> float:
    """Sackur-Tetrode ideal-gas translational molar entropy in J/(mol K)."""
    _require_positive(mass=mass_da, T=T, pressure=P)
    m_kg = mass_da * AMU_KG
    q_tr = ((2.0 * math.pi * m_kg * K_B * T) / (H_PLANCK ** 2)) ** 1.5 * (K_B * T / P)
    return R_GAS * (math.log(q_tr) + 2.5)


def compute_h2_spin_isomer_thermochem(
    levels: List[Tuple[int, int, float]],
    E_00: float,
    T_array: np.ndarray,
) -> Dict[str, Dict[str, np.ndarray]]:
    """
    Compute exact quantum thermochemistry for H2 across 5 statistical models:
      1. para-H2 (I=0, even J, g_I=1)
      2. ortho-H2 (I=1, odd J, g_I=3)
      3. equilibrium-H2 (thermal ortho/para equilibrium, g_nuc_total=4)
      4. normal-H2 (frozen 1:3 para:ortho mixture, as in non-catalyzed experiment)
      5. distinguishable-nuclei control (naive Boltzmann all J with g_I=1, sigma=1)
    """
    para = _partition_thermo(levels, T_array, lambda J: 1.0 if (J % 2 == 0) else 0.0, E_00, g_nuc_total=1.0)
    ortho = _partition_thermo(levels, T_array, lambda J: 3.0 if (J % 2 == 1) else 0.0, E_00, g_nuc_total=3.0)
    eq = _partition_thermo(levels, T_array, lambda J: 1.0 if (J % 2 == 0) else 3.0, E_00, g_nuc_total=4.0)
    dist = _partition_thermo(levels, T_array, lambda J: 1.0, E_00, g_nuc_total=1.0)

    # Compute exact equilibrium ortho fraction x_ortho(T)
    T_arr = np.asarray(T_array, dtype=np.float64)
    log_Z_p, log_Z_o = para["log_Z"], ortho["log_Z"]
    x_ortho = np.exp(log_Z_o - np.logaddexp(log_Z_p, log_Z_o))

    # Normal H2: frozen 1/4 para + 3/4 ortho mixture
    # Reference for U_normal(0) is 0.25*0 + 0.75*(E_{0,1}-E_{0,0})
    e01_kJ = min(e - E_00 for (v, J, e) in levels if J == 1) * HARTREE_TO_KJMOL
    U_normal_from_E00 = 0.25 * para["U_int_kJmol"] + 0.75 * ortho["U_int_kJmol"]
    U_normal_from_normal_0K = U_normal_from_E00 - 0.75 * e01_kJ
    CV_normal = 0.25 * para["CV_int_JmolK"] + 0.75 * ortho["CV_int_JmolK"]

    # Total entropy of frozen 1/4 para + 3/4 ortho mixture including mixing entropy:
    # S_mix = -R * (0.25 ln 0.25 + 0.75 ln 0.75)
    S_mix = -R_GAS * (0.25 * math.log(0.25) + 0.75 * math.log(0.75))
    S_normal_total = 0.25 * para["S_int_total_JmolK"] + 0.75 * ortho["S_int_total_JmolK"] + S_mix
    S_normal_prac = S_normal_total - R_GAS * math.log(4.0)

    normal = {
        "T": T_arr,
        "U_int_kJmol": U_normal_from_normal_0K,
        "U_int_abs_kJmol": U_normal_from_E00,
        "U_normal_from_E00_kJmol": U_normal_from_E00,
        "U_normal_from_normal_0K_kJmol": U_normal_from_normal_0K,
        "CV_int_JmolK": CV_normal,
        "S_int_total_JmolK": S_normal_total,
        "S_int_practical_JmolK": S_normal_prac,
        "ortho_zero_offset_kJmol": 0.75 * e01_kJ,
    }

    return {
        "para": para,
        "ortho": ortho,
        "equilibrium": eq,
        "normal": normal,
        "distinguishable": dist,
        "x_ortho_eq": x_ortho,
    }


def compute_heteronuclear_thermochem(
    levels: List[Tuple[int, int, float]],
    E_00: float,
    T_array: np.ndarray,
) -> Dict[str, np.ndarray]:
    """Exact quantum thermochemistry for a heteronuclear diatomic (e.g. LiH, sigma=1)."""
    return _partition_thermo(levels, T_array, lambda J: 1.0, E_00, g_nuc_total=1.0)


def compute_standard_298_properties(
    molecule: str,
    mass_da: float,
    D_e_au: float,
    E_min_au: float,
    E_00_au: float,
    levels: List[Tuple[int, int, float]],
    is_homonuclear_h2: bool = False,
) -> Dict[str, float]:
    """
    Compute full standard-state (T = 298.15 K, P = 1 bar) thermochemical properties:
      D_e, ZPE, D_0, Delta_H_diss(298.15 K), H(298)-H(0), S_298, Cp_298.
    """
    T = 298.15
    T_arr = np.array([T])
    zpe_au = E_00_au - E_min_au
    D_0_au = D_e_au - zpe_au

    S_tr = translational_entropy(mass_da, T)
    H_tr_kJ = 2.5 * R_GAS * T / 1000.0  # (3/2 RT + RT)

    if is_homonuclear_h2:
        iso = compute_h2_spin_isomer_thermochem(levels, E_00_au, T_arr)
        # Report equilibrium and normal H2
        U_int_eq = float(iso["equilibrium"]["U_int_kJmol"][0])
        U_normal_from_E00 = float(iso["normal"]["U_normal_from_E00_kJmol"][0])
        U_normal_from_normal_0K = float(iso["normal"]["U_normal_from_normal_0K_kJmol"][0])
        CV_int_eq = float(iso["equilibrium"]["CV_int_JmolK"][0])
        CV_int_norm = float(iso["normal"]["CV_int_JmolK"][0])
        S_int_eq_prac = float(iso["equilibrium"]["S_int_practical_JmolK"][0])
        S_int_norm_prac = float(iso["normal"]["S_int_practical_JmolK"][0])
        S_int_dist = float(iso["distinguishable"]["S_int_practical_JmolK"][0])

        # Dissociation reaction H2(g) -> 2 H(g):
        # Delta H(T) = D_0 + 2*(5/2 RT) - (5/2 RT + U_int(T)) = D_0 + 5/2 RT - U_int(T)
        dH_298_eq = D_0_au * HARTREE_TO_KJMOL + H_tr_kJ - U_int_eq
        D0_from_E00 = D_0_au * HARTREE_TO_KJMOL
        D0_from_normal_0K = D0_from_E00 - iso["normal"]["ortho_zero_offset_kJmol"]
        dH_from_E00 = D0_from_E00 + H_tr_kJ - U_normal_from_E00
        dH_from_normal_0K = D0_from_normal_0K + H_tr_kJ - U_normal_from_normal_0K
        if not math.isclose(dH_from_E00, dH_from_normal_0K, rel_tol=0, abs_tol=1e-12):
            raise AssertionError("Inconsistent normal-H2 reference energies")

        return {
            "molecule": molecule,
            "D_e_kJmol": D_e_au * HARTREE_TO_KJMOL,
            "ZPE_kJmol": zpe_au * HARTREE_TO_KJMOL,
            "D_0_kJmol": D_0_au * HARTREE_TO_KJMOL,
            "D_0_eV": D_0_au * HARTREE_TO_EV,
            "H_298_minus_H_0_eq_kJmol": H_tr_kJ + U_int_eq,
            "H_298_minus_H_0_norm_kJmol": H_tr_kJ + U_normal_from_normal_0K,
            "dH_diss_298_eq_kJmol": dH_298_eq,
            "dH_diss_298_norm_kJmol": dH_from_E00,
            "D0_from_E00_kJmol": D0_from_E00,
            "D0_from_normal_0K_kJmol": D0_from_normal_0K,
            "U_normal_from_E00_kJmol": U_normal_from_E00,
            "U_normal_from_normal_0K_kJmol": U_normal_from_normal_0K,
            "S_298_eq_JmolK": S_tr + S_int_eq_prac,
            "S_298_norm_JmolK": S_tr + S_int_norm_prac,
            "S_298_dist_JmolK": S_tr + S_int_dist,
            "Cp_298_eq_JmolK": 2.5 * R_GAS + CV_int_eq,
            "Cp_298_norm_JmolK": 2.5 * R_GAS + CV_int_norm,
            "x_ortho_298": float(iso["x_ortho_eq"][0]),
        }
    else:
        het = compute_heteronuclear_thermochem(levels, E_00_au, T_arr)
        U_int = float(het["U_int_kJmol"][0])
        CV_int = float(het["CV_int_JmolK"][0])
        S_int = float(het["S_int_practical_JmolK"][0])
        dH_298 = D_0_au * HARTREE_TO_KJMOL + H_tr_kJ - U_int

        return {
            "molecule": molecule,
            "D_e_kJmol": D_e_au * HARTREE_TO_KJMOL,
            "ZPE_kJmol": zpe_au * HARTREE_TO_KJMOL,
            "D_0_kJmol": D_0_au * HARTREE_TO_KJMOL,
            "D_0_eV": D_0_au * HARTREE_TO_EV,
            "H_298_minus_H_0_kJmol": H_tr_kJ + U_int,
            "dH_diss_298_kJmol": dH_298,
            "S_298_JmolK": S_tr + S_int,
            "Cp_298_JmolK": 2.5 * R_GAS + CV_int,
        }
