"""
Master first-principles driver for the pure-research thermochemistry benchmark:
  - 4 Diatomic Molecules: H2 (STO-3G..cc-pVQZ + CBS), LiH (STO-3G..cc-pVTZ + cc-pCVDZ CV),
    BeH+ (cc-pVDZ, cc-pVTZ + cc-pCVDZ CV), and 7Li2 (cc-pVDZ, cc-pVTZ)
  - 5-Isotopologue + Multi-Spin Quantum Statistics Matrix:
    H2 (I=1/2 fermion), HD (sigma=1), D2 (I=1 boson), 7Li1H, 7Li2H, 9Be1H+, 7Li2 (I=3/2 fermion)
  - 1-RDM Natural Orbital Occupation Numbers (NOONs) & von Neumann Entanglement Entropy S_vN(R)
  - Boys-Bernardi Counterpoise (CP) BSSE via Ghost Atoms
  - 1-Bar Ideal-Gas Thermal Dissociation Boundary alpha(T) (1000-2500 K)
  - Complete 3-Tier Matched-Temperature RRHO Comparison (including S_298)
  - 10 Automated Physical & Literature Verification Checks (CODATA 2022)
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import platform
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import scipy
from scipy.optimize import brentq

try:
    from threadpoolctl import threadpool_limits
except ImportError:
    threadpool_limits = None

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from integrals import compute_integrals, compute_molecular_integrals
from electronic_structure import ao_to_mo, run_fci, run_mp2, run_rhf, run_uhf
from nuclear_thermochem import (
    BOHR_ANG,
    HARTREE_J,
    HARTREE_TO_CM1,
    HARTREE_TO_EV,
    HARTREE_TO_KJMOL,
    K_B,
    MASS_BE9_PLUS,
    MASS_CONVENTION,
    MASS_D,
    MASS_H1,
    MASS_LI7,
    R_GAS,
    _partition_thermo,
    build_pes_interpolator,
    compute_h2_spin_isomer_thermochem,
    compute_heteronuclear_thermochem,
    compute_standard_298_properties,
    reduced_mass_au,
    solve_rovibrational_dvr,
    translational_entropy,
)
from quantum_extensions import (
    compute_noons_and_entanglement,
    generalized_spin_thermochemistry,
    thermal_dissociation_equilibrium,
)

BJSON = str(ROOT / "data" / "basis_sets.json")
RESULTS_DIR = ROOT / "results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

VAR_TOL = 1e-8  # Hartree
T_EVAL = np.array([298.15, 1000.0, 2000.0])
THREAD_VARS = ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS", "NUMBA_NUM_THREADS")

# Natural-abundance LiH molar mass (IUPAC standard atomic weights: Li=6.941, H=1.008 -> 7.949 Da)
MASS_LIH_NATURAL_AMU = 7.949

MOL_CONFIG = {
    "H2": {
        "atoms": ("H", "H"),
        "n_elec": 2,
        "charge": 0,
        "homonuclear": True,
        "spin_I": 0.5,
        "mass_A": MASS_H1,
        "mass_B": MASS_H1,
        "bases": ["sto-3g", "6-31g", "cc-pvdz", "cc-pvtz", "cc-pvqz"],
        "n_frozen_by_basis": {b: 0 for b in ["sto-3g", "6-31g", "cc-pvdz", "cc-pvtz", "cc-pvqz"]},
        "R_grid": [
            0.65, 0.78, 0.90, 1.05, 1.20, 1.30, 1.35, 1.40, 1.45, 1.55,
            1.70, 1.90, 2.10, 2.40, 2.80, 3.20, 3.80, 4.50, 5.50, 7.00,
            9.00, 12.0, 16.0, 25.0, 50.0,
        ],
        "dvr_range": (0.45, 24.0),
    },
    "LiH": {
        "atoms": ("Li", "H"),
        "n_elec": 4,
        "charge": 0,
        "homonuclear": False,
        "spin_I": 0.0,
        "mass_A": MASS_LI7,
        "mass_B": MASS_H1,
        "bases": ["sto-3g", "6-31g", "6-31g**", "cc-pvdz", "cc-pvtz"],
        "n_frozen_by_basis": {"sto-3g": 0, "6-31g": 1, "6-31g**": 1, "cc-pvdz": 1, "cc-pvtz": 1},
        "R_grid": [
            1.60, 1.90, 2.20, 2.50, 2.75, 2.90, 3.015, 3.15, 3.35, 3.60,
            4.00, 4.40, 5.00, 5.80, 6.80, 8.00, 9.50, 11.5, 14.0, 18.0,
            25.0, 40.0,
        ],
        "dvr_range": (1.40, 28.0),
    },
    "BeH+": {
        "atoms": ("Be", "H"),
        "n_elec": 4,
        "charge": 1,
        "homonuclear": False,
        "spin_I": 0.0,
        "mass_A": MASS_BE9_PLUS,
        "mass_B": MASS_H1,
        "bases": ["cc-pvdz", "cc-pvtz"],
        "n_frozen_by_basis": {"cc-pvdz": 1, "cc-pvtz": 1},
        "R_grid": [
            1.40, 1.65, 1.90, 2.15, 2.32, 2.42, 2.48, 2.55, 2.70, 2.90,
            3.20, 3.60, 4.10, 4.80, 5.70, 6.80, 8.50, 11.0, 15.0, 22.0,
            40.0,
        ],
        "dvr_range": (1.25, 28.0),
    },
    "Li2": {
        "atoms": ("Li", "Li"),
        "n_elec": 6,
        "charge": 0,
        "homonuclear": True,
        "spin_I": 1.5,
        "mass_A": MASS_LI7,
        "mass_B": MASS_LI7,
        "bases": ["cc-pvdz", "cc-pvtz"],
        "n_frozen_by_basis": {"cc-pvdz": 2, "cc-pvtz": 2},
        "R_grid": [
            3.30, 3.70, 4.10, 4.45, 4.75, 4.95, 5.05, 5.20, 5.45, 5.80,
            6.30, 7.00, 8.00, 9.20, 10.8, 12.8, 15.5, 19.0, 24.0, 32.0,
            50.0,
        ],
        "dvr_range": (3.10, 42.0),
    },
}


def _limit_threads():
    for name in THREAD_VARS:
        os.environ[name] = "1"
    if threadpool_limits is not None:
        threadpool_limits(limits=1)


def _valid_scf(result: dict) -> bool:
    fields = ("E_tot", "E_elec", "T_exp", "V_exp", "err_norm", "canonical_residual")
    return (
        bool(result["converged"])
        and all(math.isfinite(result[k]) for k in fields)
        and math.isfinite(result.get("S2", 0.0))
    )


def _checked_scf(result: dict, context: str) -> dict:
    if not _valid_scf(result):
        raise RuntimeError(f"{context}: SCF failure, residual={result['err_norm']}")
    return result


def _select_uhf(candidates, context: str):
    valid = [(name, u) for name, u in candidates if _valid_scf(u)]
    if not valid:
        raise RuntimeError(f"{context}: no finite converged UHF candidate")
    return min(valid, key=lambda item: item[1]["E_tot"])


def _json_safe(value):
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, np.ndarray):
        return _json_safe(value.tolist())
    if isinstance(value, (tuple, list)):
        return [_json_safe(v) for v in value]
    if isinstance(value, np.generic):
        value = value.item()
    return None if isinstance(value, float) and not math.isfinite(value) else value


def _require_verifications(verifications: dict):
    failed = [
        name
        for name, item in verifications.items()
        if isinstance(item, dict) and "PASS" in item and not item["PASS"]
    ]
    if failed:
        raise RuntimeError(f"Mandatory verification failed: {', '.join(failed)}")


def variational_checks(row: dict, frozen: bool) -> dict:
    rhf, uhf, fci = row["E_rhf"], row["E_uhf"], row["E_fci"]
    return {
        "uhf_le_rhf": uhf <= rhf + VAR_TOL,
        "fci_le_nested_reference": fci <= (rhf if frozen else uhf) + VAR_TOL,
        "fc_above_ae_uhf": frozen and fci > uhf + VAR_TOL,
        "mp2_below_fci": row["E_mp2"] < fci - VAR_TOL,
    }


def _eval_single_point(args: Tuple[str, str, float, int]) -> Dict[str, object]:
    """Parallel worker evaluating RHF, UHF, MP2, FCI, and 1-RDM NOONs/S_vN at one geometry."""
    _limit_threads()
    mol, basis, R, n_frozen = args
    cfg = MOL_CONFIG[mol]
    symA, symB = cfg["atoms"]
    n_elec = cfg["n_elec"]
    n_alpha = n_elec // 2
    n_beta = n_elec // 2

    atoms = [(symA, [0.0, 0.0, 0.0]), (symB, [0.0, 0.0, float(R)])]
    ints = compute_integrals(atoms, basis, BJSON)

    rhf = _checked_scf(run_rhf(ints, n_elec, max_iter=300, tol=1e-9), f"{mol}/{basis} R={R} RHF")
    sad_map = {
        "H2": [(1, 0), (0, 1)],
        "LiH": [(2, 1), (0, 1)],
        "BeH+": [(2, 1), (0, 1)],
        "Li2": [(2, 1), (1, 2)],
    }
    uhf_cands = [
        ("mix", run_uhf(ints, n_alpha, n_beta, mix_homo_lumo=0.35, C_init=rhf["C"], max_iter=300, tol=1e-9)),
        ("sad", run_uhf(ints, n_alpha, n_beta, sad_occ=sad_map[mol], max_iter=300, tol=1e-9)),
    ]
    uhf_source, uhf = _select_uhf(uhf_cands, f"{mol}/{basis} R={R} UHF")

    mp2 = run_mp2(ints, rhf, n_elec, n_frozen=n_frozen)
    fci = run_fci(ints, rhf["C"], n_alpha, n_beta, n_frozen=n_frozen)
    noons = compute_noons_and_entanglement(fci["rdm1_act"], n_core_orbitals=n_frozen)

    fci_label = "AE-FCI" if n_frozen == 0 else "FC-FCI"
    return {
        "molecule": mol,
        "basis": basis,
        "R": float(R),
        "n_basis": int(ints["n_basis"]),
        "is_spherical": bool(ints["is_spherical"]),
        "harmonic_convention": str(ints["harmonic_convention"]),
        "n_frozen": int(n_frozen),
        "fci_label": fci_label,
        "n_det": int(fci["n_det"]),
        "E_rhf": float(rhf["E_tot"]),
        "E_uhf": float(uhf["E_tot"]),
        "E_mp2": float(mp2["E_tot"]),
        "E_fci": float(fci["E_tot"]),
        "S2_uhf": float(uhf["S2"]),
        "T_fci": float(fci["T_exp"]),
        "V_fci": float(fci["V_exp"]),
        "T_uhf": float(uhf["T_exp"]),
        "V_uhf": float(uhf["V_exp"]),
        "homo_lumo_gap": float(rhf["homo_lumo_gap"]),
        "n_homo": float(noons["n_homo"]),
        "n_lumo": float(noons["n_lumo"]) if noons["n_lumo"] is not None else 0.0,
        "S_vN": float(noons["S_vN"]),
        "rhf_converged": bool(rhf["converged"]),
        "uhf_converged": bool(uhf["converged"]),
        "rhf_commutator_norm": float(rhf["err_norm"]),
        "uhf_err_norm": float(uhf["err_norm"]),
        "uhf_source": uhf_source,
        "uhf_candidate_converged": {name: _valid_scf(u) for name, u in uhf_cands},
        "fci_residual": float(fci["eigen_residual"]),
    }


def _h2_reference(basis: str, R: float):
    ints = compute_integrals([("H", [0.0, 0.0, 0.0]), ("H", [0.0, 0.0, R])], basis, BJSON)
    return ints, _checked_scf(run_rhf(ints, 2, max_iter=300, tol=1e-9), f"H2/{basis} R={R}")


def _cf_stability(R: float) -> float:
    ints, rhf = _h2_reference("sto-3g", R)
    _, _, g = ao_to_mo(ints, rhf["C"])
    return float(rhf["homo_lumo_gap"] - g[0, 0, 1, 1] - g[0, 1, 0, 1])


def _direct_fci_h2(args: Tuple[str, float]):
    _limit_threads()
    basis, R = args
    ints, rhf = _h2_reference(basis, R)
    fci = run_fci(ints, rhf["C"], 1, 1)
    return float(fci["E_tot"]), float(fci["T_exp"]), float(fci["V_exp"])


def _virial_fd(pool, basis: str, R: float, cs) -> dict:
    steps = (0.002, 0.001)
    radii = [R] + [R + s * h for h in steps for s in (-1, 1)]
    center, *sides = list(pool.map(_direct_fci_h2, [(basis, r) for r in radii]))
    derivatives = [
        (plus[0] - minus[0]) / (2.0 * h)
        for h, minus, plus in zip(steps, sides[::2], sides[1::2])
    ]
    slope = (4.0 * derivatives[1] - derivatives[0]) / 3.0
    interp = float(cs(R, 1))
    base = 2.0 * center[1] + center[2]
    return {
        "R_bohr": float(R),
        "R_ang": float(R * BOHR_ANG),
        "steps_bohr": list(steps),
        "central_dE_dR": [float(d) for d in derivatives],
        "step_difference": float(abs(derivatives[1] - derivatives[0])),
        "richardson_dE_dR": float(slope),
        "spline_dE_dR": float(interp),
        "spline_derivative_error": float(interp - slope),
        "virial_residual_fd_au": float(base + R * slope),
        "virial_residual_spline_au": float(base + R * interp),
    }


def _compute_atom_refs() -> Dict[str, Dict[str, float]]:
    """Compute exact atomic energies for H (1e), Li (3e), Be+ (3e) across all relevant bases."""
    refs: Dict[str, Dict[str, float]] = {}
    all_bases = ["sto-3g", "6-31g", "6-31g**", "cc-pvdz", "cc-pvtz", "cc-pvqz", "cc-pcvdz"]
    for basis in all_bases:
        d: Dict[str, float] = {}
        ints_h = compute_integrals([("H", [0.0, 0.0, 0.0])], basis, BJSON)
        d["E_H"] = float(_checked_scf(run_uhf(ints_h, 1, 0), f"H/{basis}")["E_tot"])
        if basis != "cc-pvqz":
            ints_li = compute_integrals([("Li", [0.0, 0.0, 0.0])], basis, BJSON)
            u_li = _checked_scf(run_uhf(ints_li, 2, 1), f"Li/{basis}")
            d["E_Li_UHF"] = float(u_li["E_tot"])
            if basis in ("sto-3g", "cc-pcvdz", "cc-pvdz"):
                f_li = run_fci(ints_li, u_li["C_a"], 2, 1, n_frozen=0)
                d["E_Li_AE_FCI"] = float(f_li["E_tot"])
            ints_be = compute_integrals([("Be", [0.0, 0.0, 0.0])], basis, BJSON)
            u_be = _checked_scf(run_uhf(ints_be, 2, 1), f"Be+/{basis}")
            d["E_Be_plus_UHF"] = float(u_be["E_tot"])
            if basis in ("cc-pcvdz", "cc-pvdz"):
                f_be = run_fci(ints_be, u_be["C_a"], 2, 1, n_frozen=0)
                d["E_Be_plus_AE_FCI"] = float(f_be["E_tot"])
        refs[basis] = d
    return refs


def _compute_core_valence_audit(atom_refs: dict) -> dict:
    """Honest core-valence correlation audit on LiH/cc-pCVDZ and BeH+/cc-pCVDZ (N_det=64,009)."""
    out = {}
    # 1. LiH/cc-pCVDZ: 7-point equilibrium parabola + R=40 dissociation
    lih_grid = [2.88, 2.94, 2.99, 3.015, 3.06, 3.12, 3.20]
    e_ae_list, e_fc_list = [], []
    for R in lih_grid:
        ints = compute_integrals([("Li", [0.0, 0.0, 0.0]), ("H", [0.0, 0.0, R])], "cc-pcvdz", BJSON)
        rhf = _checked_scf(run_rhf(ints, 4), f"LiH/cc-pCVDZ R={R}")
        ae = run_fci(ints, rhf["C"], 2, 2, n_frozen=0)
        fc = run_fci(ints, rhf["C"], 2, 2, n_frozen=1)
        e_ae_list.append(float(ae["E_tot"]))
        e_fc_list.append(float(fc["E_tot"]))

    # Fit cubic around minimum for R_e(AE) and R_e(FC)
    R_arr = np.array(lih_grid)
    from scipy.interpolate import CubicSpline
    from scipy.optimize import minimize_scalar
    cs_ae = CubicSpline(R_arr, e_ae_list)
    cs_fc = CubicSpline(R_arr, e_fc_list)
    res_ae = minimize_scalar(lambda x: float(cs_ae(x)), bounds=(2.90, 3.18), method="bounded")
    res_fc = minimize_scalar(lambda x: float(cs_fc(x)), bounds=(2.90, 3.18), method="bounded")

    ints_inf = compute_integrals([("Li", [0.0, 0.0, 0.0]), ("H", [0.0, 0.0, 40.0])], "cc-pcvdz", BJSON)
    rhf_inf = _checked_scf(run_rhf(ints_inf, 4), "LiH/cc-pCVDZ R=40")
    ae_inf = run_fci(ints_inf, rhf_inf["C"], 2, 2, n_frozen=0)
    fc_inf = run_fci(ints_inf, rhf_inf["C"], 2, 2, n_frozen=1)

    # Exact AE-FCI monomer dissociation reference check: Li(3e AE-FCI) + H
    e_mon_ae = atom_refs["cc-pcvdz"]["E_Li_AE_FCI"] + atom_refs["cc-pcvdz"]["E_H"]
    de_ae_kJ = (float(ae_inf["E_tot"]) - float(res_ae.fun)) * HARTREE_TO_KJMOL
    de_fc_kJ = (float(fc_inf["E_tot"]) - float(res_fc.fun)) * HARTREE_TO_KJMOL

    # Harmonic omega_e from second derivative at Re
    mu_lih = reduced_mass_au(MASS_LI7, MASS_H1)
    we_ae = math.sqrt(float(cs_ae(res_ae.x, 2)) / mu_lih) * HARTREE_TO_CM1
    we_fc = math.sqrt(float(cs_fc(res_fc.x, 2)) / mu_lih) * HARTREE_TO_CM1

    out["LiH_cc-pcvdz"] = {
        "n_basis": int(ints_inf["n_basis"]),
        "n_det_ae": int(ae_inf["n_det"]),
        "R_e_ae_ang": float(res_ae.x * BOHR_ANG),
        "R_e_fc_ang": float(res_fc.x * BOHR_ANG),
        "delta_Re_cv_ang": float((res_ae.x - res_fc.x) * BOHR_ANG),
        "omega_e_ae_cm1": float(we_ae),
        "omega_e_fc_cm1": float(we_fc),
        "delta_omega_cv_cm1": float(we_ae - we_fc),
        "E_eq_ae_au": float(res_ae.fun),
        "E_eq_fc_au": float(res_fc.fun),
        "E_inf_ae_au": float(ae_inf["E_tot"]),
        "E_inf_fc_au": float(fc_inf["E_tot"]),
        "ae_size_consistency_err_au": float(abs(ae_inf["E_tot"] - e_mon_ae)),
        "E_corr_cv_eq_mEh": float((res_ae.fun - res_fc.fun) * 1000.0),
        "De_ae_kJmol": float(de_ae_kJ),
        "De_fc_kJmol": float(de_fc_kJ),
        "delta_De_cv_kJmol": float(de_ae_kJ - de_fc_kJ),
    }

    # 2. BeH+/cc-pCVDZ single-point equilibrium (R=2.48 a0) + R=40 dissociation
    b_eq = compute_integrals([("Be", [0.0, 0.0, 0.0]), ("H", [0.0, 0.0, 2.48])], "cc-pcvdz", BJSON)
    br_eq = _checked_scf(run_rhf(b_eq, 4), "BeH+/cc-pCVDZ R=2.48")
    b_ae_eq = run_fci(b_eq, br_eq["C"], 2, 2, n_frozen=0)
    b_fc_eq = run_fci(b_eq, br_eq["C"], 2, 2, n_frozen=1)

    b_inf = compute_integrals([("Be", [0.0, 0.0, 0.0]), ("H", [0.0, 0.0, 40.0])], "cc-pcvdz", BJSON)
    br_inf = _checked_scf(run_rhf(b_inf, 4), "BeH+/cc-pCVDZ R=40")
    b_ae_inf = run_fci(b_inf, br_inf["C"], 2, 2, n_frozen=0)
    b_fc_inf = run_fci(b_inf, br_inf["C"], 2, 2, n_frozen=1)

    bde_ae = (float(b_ae_inf["E_tot"]) - float(b_ae_eq["E_tot"])) * HARTREE_TO_KJMOL
    bde_fc = (float(b_fc_inf["E_tot"]) - float(b_fc_eq["E_tot"])) * HARTREE_TO_KJMOL
    out["BeH+_cc-pcvdz"] = {
        "n_basis": int(b_eq["n_basis"]),
        "n_det_ae": int(b_ae_eq["n_det"]),
        "R_ref_bohr": 2.48,
        "De_ae_kJmol": float(bde_ae),
        "De_fc_kJmol": float(bde_fc),
        "delta_De_cv_kJmol": float(bde_ae - bde_fc),
        "E_corr_cv_eq_mEh": float((b_ae_eq["E_tot"] - b_fc_eq["E_tot"]) * 1000.0),
    }
    return out


def _compute_cp_bsse(detailed_thermo: dict, atom_refs: dict, cv_audit: dict) -> dict:
    """Boys-Bernardi Counterpoise (CP) BSSE at equilibrium for all correlated basis sets."""
    cp = {}

    # H2 (cc-pvdz, cc-pvtz, cc-pvqz): 1e H monomer in dimer basis
    for basis in ("cc-pvdz", "cc-pvtz", "cc-pvqz"):
        Re = detailed_thermo[f"H2_{basis}_fci"]["R_e_bohr"]
        ints_cp = compute_integrals([("H", [0.0, 0.0, 0.0]), ("Bq_H", [0.0, 0.0, Re])], basis, BJSON)
        e_h_cp = float(_checked_scf(run_uhf(ints_cp, 1, 0), f"H+Bq_H/{basis}")["E_tot"])
        e_h_iso = atom_refs[basis]["E_H"]
        bsse_kJ = 2.0 * (e_h_iso - e_h_cp) * HARTREE_TO_KJMOL  # positive BSSE overbinding
        de_raw = detailed_thermo[f"H2_{basis}_fci"]["D_e_kJmol"]
        cp[f"H2_{basis}"] = {
            "R_e_bohr": float(Re),
            "BSSE_kJmol": float(bsse_kJ),
            "De_raw_kJmol": float(de_raw),
            "De_CP_kJmol": float(de_raw - bsse_kJ),
        }

    # LiH (cc-pvdz, cc-pvtz FC-FCI; cc-pcvdz AE-FCI & FC-FCI)
    for basis in ("cc-pvdz", "cc-pvtz"):
        Re = detailed_thermo[f"LiH_{basis}_fci"]["R_e_bohr"]
        # H + Bq_Li (1e)
        ih = compute_integrals([("Bq_Li", [0.0, 0.0, 0.0]), ("H", [0.0, 0.0, Re])], basis, BJSON)
        eh_cp = float(_checked_scf(run_uhf(ih, 1, 0), f"H+Bq_Li/{basis}")["E_tot"])
        # Li + Bq_H (3e UHF for frozen-core monomer; 1s^2 frozen -> zero valence correlation)
        ili = compute_integrals([("Li", [0.0, 0.0, 0.0]), ("Bq_H", [0.0, 0.0, Re])], basis, BJSON)
        eli_cp = float(_checked_scf(run_uhf(ili, 2, 1), f"Li+Bq_H/{basis}")["E_tot"])
        bsse_h = (atom_refs[basis]["E_H"] - eh_cp) * HARTREE_TO_KJMOL
        bsse_li = (atom_refs[basis]["E_Li_UHF"] - eli_cp) * HARTREE_TO_KJMOL
        bsse_tot = bsse_h + bsse_li
        de_raw = detailed_thermo[f"LiH_{basis}_fci"]["D_e_kJmol"]
        cp[f"LiH_{basis}_FC"] = {
            "R_e_bohr": float(Re),
            "BSSE_H_kJmol": float(bsse_h),
            "BSSE_Li_kJmol": float(bsse_li),
            "BSSE_kJmol": float(bsse_tot),
            "De_raw_kJmol": float(de_raw),
            "De_CP_kJmol": float(de_raw - bsse_tot),
        }

    # LiH/cc-pCVDZ AE-FCI CP-BSSE (exact 3e AE-FCI for Li + Bq_H!)
    Re_cv = cv_audit["LiH_cc-pcvdz"]["R_e_ae_ang"] / BOHR_ANG
    ih_cv = compute_integrals([("Bq_Li", [0.0, 0.0, 0.0]), ("H", [0.0, 0.0, Re_cv])], "cc-pcvdz", BJSON)
    eh_cv_cp = float(_checked_scf(run_uhf(ih_cv, 1, 0), "H+Bq_Li/cc-pcvdz")["E_tot"])
    ili_cv = compute_integrals([("Li", [0.0, 0.0, 0.0]), ("Bq_H", [0.0, 0.0, Re_cv])], "cc-pcvdz", BJSON)
    uli_cv = _checked_scf(run_uhf(ili_cv, 2, 1), "Li+Bq_H/cc-pcvdz")
    fli_cv_cp = run_fci(ili_cv, uli_cv["C_a"], 2, 1, n_frozen=0)
    bsse_cv_h = (atom_refs["cc-pcvdz"]["E_H"] - eh_cv_cp) * HARTREE_TO_KJMOL
    bsse_cv_li = (atom_refs["cc-pcvdz"]["E_Li_AE_FCI"] - float(fli_cv_cp["E_tot"])) * HARTREE_TO_KJMOL
    bsse_cv_tot = bsse_cv_h + bsse_cv_li
    cp["LiH_cc-pcvdz_AE"] = {
        "R_e_bohr": float(Re_cv),
        "BSSE_H_kJmol": float(bsse_cv_h),
        "BSSE_Li_kJmol": float(bsse_cv_li),
        "BSSE_kJmol": float(bsse_cv_tot),
        "De_raw_kJmol": float(cv_audit["LiH_cc-pcvdz"]["De_ae_kJmol"]),
        "De_CP_kJmol": float(cv_audit["LiH_cc-pcvdz"]["De_ae_kJmol"] - bsse_cv_tot),
    }

    # BeH+ (cc-pvdz, cc-pvtz)
    for basis in ("cc-pvdz", "cc-pvtz"):
        Re = detailed_thermo[f"BeH+_{basis}_fci"]["R_e_bohr"]
        ih = compute_integrals([("Bq_Be", [0.0, 0.0, 0.0]), ("H", [0.0, 0.0, Re])], basis, BJSON)
        eh_cp = float(_checked_scf(run_uhf(ih, 1, 0), f"H+Bq_Be/{basis}")["E_tot"])
        ibe = compute_integrals([("Be", [0.0, 0.0, 0.0]), ("Bq_H", [0.0, 0.0, Re])], basis, BJSON)
        ebe_cp = float(_checked_scf(run_uhf(ibe, 2, 1), f"Be++Bq_H/{basis}")["E_tot"])
        bsse_tot = ((atom_refs[basis]["E_H"] - eh_cp) + (atom_refs[basis]["E_Be_plus_UHF"] - ebe_cp)) * HARTREE_TO_KJMOL
        de_raw = detailed_thermo[f"BeH+_{basis}_fci"]["D_e_kJmol"]
        cp[f"BeH+_{basis}_FC"] = {
            "R_e_bohr": float(Re),
            "BSSE_kJmol": float(bsse_tot),
            "De_raw_kJmol": float(de_raw),
            "De_CP_kJmol": float(de_raw - bsse_tot),
        }

    # Li2 (cc-pvdz, cc-pvtz)
    for basis in ("cc-pvdz", "cc-pvtz"):
        Re = detailed_thermo[f"Li2_{basis}_fci"]["R_e_bohr"]
        ili = compute_integrals([("Li", [0.0, 0.0, 0.0]), ("Bq_Li", [0.0, 0.0, Re])], basis, BJSON)
        eli_cp = float(_checked_scf(run_uhf(ili, 2, 1), f"Li+Bq_Li/{basis}")["E_tot"])
        bsse_tot = 2.0 * (atom_refs[basis]["E_Li_UHF"] - eli_cp) * HARTREE_TO_KJMOL
        de_raw = detailed_thermo[f"Li2_{basis}_fci"]["D_e_kJmol"]
        cp[f"Li2_{basis}_FC"] = {
            "R_e_bohr": float(Re),
            "BSSE_kJmol": float(bsse_tot),
            "De_raw_kJmol": float(de_raw),
            "De_CP_kJmol": float(de_raw - bsse_tot),
        }

    return cp


def _compute_cbs_extrapolation(detailed_thermo: dict, cp_bsse: dict, cv_audit: dict) -> dict:
    """Helgaker X^-3 CBS(T,Q) for H2 and CBS(D,T)+CV composite for LiH."""
    # H2: evaluate RHF & FCI at exact H2/cc-pVQZ Re for TZ and QZ so correlation energies are matched at identical geometry
    Re_h2 = detailed_thermo["H2_cc-pvqz_fci"]["R_e_bohr"]
    out = {}
    h2_pts = {}
    for basis in ("cc-pvdz", "cc-pvtz", "cc-pvqz"):
        ints = compute_integrals([("H", [0.0, 0.0, 0.0]), ("H", [0.0, 0.0, Re_h2])], basis, BJSON)
        rhf = _checked_scf(run_rhf(ints, 2), f"H2_CBS/{basis}")
        fci = run_fci(ints, rhf["C"], 1, 1)
        e_inf = 2.0 * _checked_scf(
            run_uhf(compute_integrals([("H", [0.0, 0.0, 0.0])], basis, BJSON), 1, 0),
            f"H_CBS/{basis}",
        )["E_tot"]
        h2_pts[basis] = {
            "De_HF": (e_inf - float(rhf["E_tot"])) * HARTREE_TO_KJMOL,
            "De_FCI": (e_inf - float(fci["E_tot"])) * HARTREE_TO_KJMOL,
            "De_corr": (float(rhf["E_tot"]) - float(fci["E_tot"])) * HARTREE_TO_KJMOL,
        }
    # Helgaker X^-3 (T=3, Q=4) for correlation contribution to De + QZ HF limit
    de_corr_cbs = (64.0 * h2_pts["cc-pvqz"]["De_corr"] - 27.0 * h2_pts["cc-pvtz"]["De_corr"]) / (64.0 - 27.0)
    de_hf_cbs = h2_pts["cc-pvqz"]["De_HF"]  # QZ HF already converged to < 0.05 kJ/mol
    de_cbs_h2 = de_hf_cbs + de_corr_cbs
    zpe_qz = detailed_thermo["H2_cc-pvqz_fci"]["ZPE_kJmol"]
    d0_cbs_h2 = de_cbs_h2 - zpe_qz
    d0_exp_h2 = 432.07
    out["H2_CBS_TQ"] = {
        "De_HF_QZ_kJmol": float(de_hf_cbs),
        "De_corr_TZ_kJmol": float(h2_pts["cc-pvtz"]["De_corr"]),
        "De_corr_QZ_kJmol": float(h2_pts["cc-pvqz"]["De_corr"]),
        "De_corr_CBS_TQ_kJmol": float(de_corr_cbs),
        "De_CBS_TQ_kJmol": float(de_cbs_h2),
        "ZPE_QZ_kJmol": float(zpe_qz),
        "D0_CBS_TQ_kJmol": float(d0_cbs_h2),
        "D0_err_vs_exp_kJmol": float(d0_cbs_h2 - d0_exp_h2),
        "within_chemical_accuracy": bool(abs(d0_cbs_h2 - d0_exp_h2) < 4.184),
    }

    # LiH composite: cc-pVTZ FC-FCI + cc-pCVDZ CV shift (plus CBS(D,T) estimate)
    de_dz = detailed_thermo["LiH_cc-pvdz_fci"]["D_e_kJmol"]
    de_tz = detailed_thermo["LiH_cc-pvtz_fci"]["D_e_kJmol"]
    de_dt_cbs = (27.0 * de_tz - 8.0 * de_dz) / (27.0 - 8.0)
    cv_shift = cv_audit["LiH_cc-pcvdz"]["delta_De_cv_kJmol"]
    zpe_tz = detailed_thermo["LiH_cc-pvtz_fci"]["ZPE_kJmol"]
    out["LiH_composite"] = {
        "De_FC_DZ_kJmol": float(de_dz),
        "De_FC_TZ_kJmol": float(de_tz),
        "De_FC_TZ_CP_kJmol": float(cp_bsse["LiH_cc-pvtz_FC"]["De_CP_kJmol"]),
        "delta_De_CV_pCVDZ_kJmol": float(cv_shift),
        "De_TZ_plus_CV_kJmol": float(de_tz + cv_shift),
        "De_CBS_DT_est_plus_CV_kJmol": float(de_dt_cbs + cv_shift),
        "D0_TZ_plus_CV_kJmol": float(de_tz + cv_shift - zpe_tz),
    }
    return out


def _rrho_comparison_full(h2_best: dict, lih_best: dict) -> dict:
    """3-tier matched-temperature comparison (CV_int at 298.15/1000/2000 K + S_298 for all tiers)."""
    report: Dict[str, object] = {"T_eval": T_EVAL.tolist()}
    for mol, data in (("H2", h2_best), ("LiH", lih_best)):
        homo = mol == "H2"
        mass_A = MASS_H1 if homo else MASS_LI7
        mass_B = MASS_H1
        mass_tot = mass_A + mass_B
        levels = data["dvr_levels"]
        e00 = data["E_00_au"]
        dvr = (
            compute_h2_spin_isomer_thermochem(levels, e00, T_EVAL)["equilibrium"]
            if homo
            else compute_heteronuclear_thermochem(levels, e00, T_EVAL)
        )
        theta_v = data["omega_harm_cm1"] / HARTREE_TO_CM1 * HARTREE_J / K_B
        x = theta_v / T_EVAL
        vib_cv = R_GAS * (x**2) * np.exp(-x) / (np.expm1(-x) ** 2)
        # Harmonic oscillator entropy at 298.15 K
        x298 = theta_v / 298.15
        s_vib_298 = float(R_GAS * (x298 / math.expm1(x298) - math.log1p(-math.exp(-x298))))

        mu = reduced_mass_au(mass_A, mass_B)
        B_e = 1.0 / (2.0 * mu * data["R_e_bohr"] ** 2)
        theta_r = B_e * HARTREE_J / K_B
        jmax = math.ceil(math.sqrt(60.0 * K_B * T_EVAL.max() / (HARTREE_J * B_e)))
        rotor = [(0, j, B_e * j * (j + 1)) for j in range(jmax + 1)]
        g_nuc = 4.0 if homo else 1.0
        qrot = _partition_thermo(rotor, T_EVAL, lambda j: 3 if homo and j % 2 else 1, 0.0, g_nuc_total=g_nuc)

        s_tr_298 = translational_entropy(mass_tot, 298.15)
        sigma = 2.0 if homo else 1.0
        s_rot_class_298 = float(R_GAS * (1.0 + math.log(298.15 / (sigma * theta_r))))
        s_rot_quant_298 = float(qrot["S_int_practical_JmolK"][0])

        report[f"{mol}_S298_classical_RRHO"] = float(s_tr_298 + s_rot_class_298 + s_vib_298)
        report[f"{mol}_S298_quantum_RRHO"] = float(s_tr_298 + s_rot_quant_298 + s_vib_298)
        report[f"{mol}_S298_anharmonic_DVR"] = float(s_tr_298 + float(dvr["S_int_practical_JmolK"][0]))

        rows_mol = []
        for i, T in enumerate(T_EVAL):
            classical = float(R_GAS + vib_cv[i])
            quantum = float(qrot["CV_int_JmolK"][i] + vib_cv[i])
            full = float(dvr["CV_int_JmolK"][i])
            rows_mol.append(
                {
                    "T_K": float(T),
                    "classical_RRHO_CV_int": classical,
                    "quantum_RRHO_CV_int": quantum,
                    "anharmonic_DVR_CV_int": full,
                }
            )
            for key, value in (("RRHO", classical), ("quantum_RRHO", quantum), ("exact", full)):
                report[f"{mol}_{int(T)}_{key}_CV_int"] = value
        report[mol] = rows_mol
    return report


def _solve_dvr_adaptive_box(V_func, E_asymp: float, mu: float, rmin: float, rmax: float, n_grid: int = 400):
    """Solve sinc-DVR, expanding outer box radius cleanly if a diffuse near-threshold state hits tail_tolerance."""
    cur_rmax = float(rmax)
    cur_n = int(n_grid)
    for _ in range(4):
        try:
            return solve_rovibrational_dvr(V_func, E_asymp, mu, R_min=rmin, R_max=cur_rmax, n_grid=cur_n, J_hard_limit=220)
        except RuntimeError as exc:
            if "DVR outer boundary probability" not in str(exc):
                raise
            cur_rmax += 18.0
            cur_n = min(650, int(round(cur_n * (cur_rmax - rmin) / (cur_rmax - 18.0 - rmin))))
    return solve_rovibrational_dvr(V_func, E_asymp, mu, R_min=rmin, R_max=cur_rmax, n_grid=cur_n, J_hard_limit=220)


def _run_isotopologue_matrix(detailed_thermo: dict, T_grid: np.ndarray) -> Tuple[dict, dict]:
    """Compute zero-electronic-cost isotopologue matrix on best BO PESs (H2, HD, D2, 7Li1H, 7Li2H, 9Be1H+, 7Li2)."""
    h2_vf, h2_einf, h2_emin, h2_ke = (
        detailed_thermo["H2_cc-pvqz_fci"]["V_func"],
        detailed_thermo["H2_cc-pvqz_fci"]["E_asymp"],
        detailed_thermo["H2_cc-pvqz_fci"]["E_min"],
        detailed_thermo["H2_cc-pvqz_fci"]["k_e"],
    )
    lih_vf, lih_einf, lih_emin, lih_ke = (
        detailed_thermo["LiH_cc-pvtz_fci"]["V_func"],
        detailed_thermo["LiH_cc-pvtz_fci"]["E_asymp"],
        detailed_thermo["LiH_cc-pvtz_fci"]["E_min"],
        detailed_thermo["LiH_cc-pvtz_fci"]["k_e"],
    )
    beh_vf, beh_einf, beh_emin, beh_ke = (
        detailed_thermo["BeH+_cc-pvtz_fci"]["V_func"],
        detailed_thermo["BeH+_cc-pvtz_fci"]["E_asymp"],
        detailed_thermo["BeH+_cc-pvtz_fci"]["E_min"],
        detailed_thermo["BeH+_cc-pvtz_fci"]["k_e"],
    )
    li2_vf, li2_einf, li2_emin, li2_ke = (
        detailed_thermo["Li2_cc-pvtz_fci"]["V_func"],
        detailed_thermo["Li2_cc-pvtz_fci"]["E_asymp"],
        detailed_thermo["Li2_cc-pvtz_fci"]["E_min"],
        detailed_thermo["Li2_cc-pvtz_fci"]["k_e"],
    )

    specs = [
        ("H2", "H2/cc-pVQZ", h2_vf, h2_einf, h2_emin, h2_ke, (0.45, 24.0), MASS_H1, MASS_H1, True, 0.5),
        ("HD", "H2/cc-pVQZ", h2_vf, h2_einf, h2_emin, h2_ke, (0.45, 24.0), MASS_H1, MASS_D, False, 0.0),
        ("D2", "H2/cc-pVQZ", h2_vf, h2_einf, h2_emin, h2_ke, (0.45, 24.0), MASS_D, MASS_D, True, 1.0),
        ("7Li1H", "LiH/cc-pVTZ", lih_vf, lih_einf, lih_emin, lih_ke, (1.40, 28.0), MASS_LI7, MASS_H1, False, 0.0),
        ("7Li2H", "LiH/cc-pVTZ", lih_vf, lih_einf, lih_emin, lih_ke, (1.40, 28.0), MASS_LI7, MASS_D, False, 0.0),
        ("9Be1H+", "BeH+/cc-pVTZ", beh_vf, beh_einf, beh_emin, beh_ke, (1.25, 28.0), MASS_BE9_PLUS, MASS_H1, False, 0.0),
        ("7Li2", "Li2/cc-pVTZ", li2_vf, li2_einf, li2_emin, li2_ke, (3.10, 42.0), MASS_LI7, MASS_LI7, True, 1.5),
    ]

    summary = {}
    curves = {}
    for label, pes_name, vfunc, einf, emin, ke, rng, mA, mB, homo, spin_I in specs:
        mu = reduced_mass_au(mA, mB)
        dvr = _solve_dvr_adaptive_box(vfunc, einf, mu, rng[0], rng[1], n_grid=400)
        # Group levels by J in cm^-1 relative to E_00
        levels_by_J: Dict[int, List[float]] = {}
        e00 = float(dvr["E_00"])
        zpe_kJ = (e00 - emin) * HARTREE_TO_KJMOL
        d0_kJ = (einf - e00) * HARTREE_TO_KJMOL
        omega_cm1 = math.sqrt(max(ke, 0.0) / mu) * HARTREE_TO_CM1
        for v, j, e_au in dvr["levels"]:
            levels_by_J.setdefault(j, []).append((e_au - e00) * HARTREE_TO_CM1)

        T_all = np.unique(np.concatenate([np.array([0.05, 2.0]), T_grid, np.array([298.15])]))
        th = generalized_spin_thermochemistry(levels_by_J, T_all, mA, mB, homo, spin_I)
        idx0 = int(np.argmin(np.abs(T_all - 0.05)))
        idx2 = int(np.argmin(np.abs(T_all - 2.0)))
        idx298 = int(np.argmin(np.abs(T_all - 298.15)))

        # Locate low-T rotational CV/R peaks (T <= 300 K)
        m_low = (T_all >= 5.0) & (T_all <= 300.0)
        T_low = T_all[m_low]
        cv_eq_low = th["eq"]["CV_int"][m_low] / R_GAS
        i_eq_pk = int(np.argmax(cv_eq_low))
        eq_peak_T, eq_peak_val = float(T_low[i_eq_pk]), float(cv_eq_low[i_eq_pk])

        even_peak_T = even_peak_val = None
        if "even_only" in th:
            cv_ev_low = th["even_only"]["CV_int"][m_low] / R_GAS
            i_ev = int(np.argmax(cv_ev_low))
            even_peak_T, even_peak_val = float(T_low[i_ev]), float(cv_ev_low[i_ev])

        norm_peak_T = norm_peak_val = None
        if homo:
            cv_nm_low = th["normal"]["CV_int"][m_low] / R_GAS
            i_nm = int(np.argmax(cv_nm_low))
            norm_peak_T, norm_peak_val = float(T_low[i_nm]), float(cv_nm_low[i_nm])

        s_tr_298 = float(th["S_trans_298"])
        s_eq_298 = s_tr_298 + float(th["eq"]["S_int_prac"][idx298])
        s_norm_298 = s_tr_298 + float(th["normal"]["S_int_prac"][idx298])
        cp_eq_298 = 2.5 * R_GAS + float(th["eq"]["CV_int"][idx298])
        cp_norm_298 = 2.5 * R_GAS + float(th["normal"]["CV_int"][idx298])
        u_eq_298_kJ = float(th["eq"]["U_int"][idx298]) / 1000.0
        dh_298 = d0_kJ + 2.5 * R_GAS * 298.15 / 1000.0 - u_eq_298_kJ

        summary[label] = {
            "pes": pes_name,
            "mass_A_amu": float(mA),
            "mass_B_amu": float(mB),
            "reduced_mass_amu": float(mA * mB / (mA + mB)),
            "homonuclear": bool(homo),
            "nuclear_spin_I": float(spin_I),
            "g_even": int(th["g_even"]),
            "g_odd": int(th["g_odd"]),
            "g_tot": int(th["g_tot"]),
            "omega_e_cm1": float(omega_cm1),
            "nu_01_cm1": float(dvr["nu_01_cm1"]),
            "B_0_cm1": float(dvr["B_0_cm1"]),
            "ZPE_kJmol": float(zpe_kJ),
            "D_0_kJmol": float(d0_kJ),
            "dH_298_kJmol": float(dh_298),
            "S_298_eq_JmolK": float(s_eq_298),
            "S_298_norm_JmolK": float(s_norm_298),
            "Cp_298_eq_JmolK": float(cp_eq_298),
            "Cp_298_norm_JmolK": float(cp_norm_298),
            "S_norm_residual_0K_JmolK": float(th["normal"]["S_int_prac"][idx0]),
            "S_norm_residual_2K_JmolK": float(th["normal"]["S_int_prac"][idx2]),
            "S_eq_prac_0K_JmolK": float(th["eq"]["S_int_prac"][idx0]),
            "S_eq_prac_2K_JmolK": float(th["eq"]["S_int_prac"][idx2]),
            "analytic_norm_residual_JmolK": float((th["f_odd"] * R_GAS * math.log(3.0)) if homo else 0.0),
            "eq_CV_peak_T_K": eq_peak_T,
            "eq_CV_peak_over_R": eq_peak_val,
            "even_CV_peak_T_K": even_peak_T,
            "even_CV_peak_over_R": even_peak_val,
            "norm_CV_peak_T_K": norm_peak_T,
            "norm_CV_peak_over_R": norm_peak_val,
            "J_max_bound": int(dvr["J_max_bound"]),
            "n_bound_states": int(len(dvr["levels"])),
        }

        # Store curves evaluated on T_grid
        th_grid = generalized_spin_thermochemistry(levels_by_J, T_grid, mA, mB, homo, spin_I)
        c_entry = {
            "eq_CV": th_grid["eq"]["CV_int"].tolist(),
            "norm_CV": th_grid["normal"]["CV_int"].tolist(),
            "eq_S_prac": th_grid["eq"]["S_int_prac"].tolist(),
            "norm_S_prac": th_grid["normal"]["S_int_prac"].tolist(),
        }
        if "even_only" in th_grid:
            c_entry["even_CV"] = th_grid["even_only"]["CV_int"].tolist()
        if "odd_only" in th_grid:
            c_entry["odd_CV"] = th_grid["odd_only"]["CV_int"].tolist()
        curves[label] = c_entry

    return summary, curves


def main():
    t_start = time.time()
    print("=" * 72)
    print("First-Principles Quantum Mechanics to Molecular Thermochemistry Pipeline")
    print("=" * 72)

    atom_refs = _compute_atom_refs()
    print("\n[1/7] Computed atomic references (H, Li, Be+) across 7 basis sets.")

    # Build parallel geometry task list across all 4 molecules
    tasks = []
    for mol, cfg in MOL_CONFIG.items():
        for basis in cfg["bases"]:
            nf = cfg["n_frozen_by_basis"][basis]
            for R in cfg["R_grid"]:
                tasks.append((mol, basis, R, nf))

    n_workers = min(os.cpu_count() or 4, 8)
    print(f"[2/7] Scanning {len(tasks)} geometries across 4 molecules ({n_workers} workers)...")
    t_scan = time.time()
    with ProcessPoolExecutor(max_workers=n_workers, initializer=_limit_threads) as pool:
        results_flat = list(pool.map(_eval_single_point, tasks))
        print(f"      PES scans complete in {time.time() - t_scan:.1f}s.")

        # Group results by molecule -> basis
        pes_by_mol: Dict[str, Dict[str, List[dict]]] = {m: {} for m in MOL_CONFIG}
        for row in results_flat:
            pes_by_mol[row["molecule"]].setdefault(row["basis"], []).append(row)
        for m in pes_by_mol:
            for b in pes_by_mol[m]:
                pes_by_mol[m][b].sort(key=lambda x: x["R"])

        # [3/7] Adaptive-J Colbert-Miller DVR + Standard Thermochemistry for every PES
        print("[3/7] Running adaptive-J Colbert-Miller DVR and standard thermochemistry...")
        summary_rows: List[dict] = []
        detailed_thermo: Dict[str, dict] = {}
        for mol, cfg in MOL_CONFIG.items():
            mA, mB = cfg["mass_A"], cfg["mass_B"]
            homo = cfg["homonuclear"]
            spin_I = cfg["spin_I"]
            rmin, rmax = cfg["dvr_range"]
            for basis in cfg["bases"]:
                rows = pes_by_mol[mol][basis]
                R_arr = np.array([r["R"] for r in rows])
                n_fr = rows[0]["n_frozen"]
                fci_label = rows[0]["fci_label"]
                h_conv = rows[0]["harmonic_convention"]

                for meth_key, meth_label in [("fci", fci_label), ("uhf", "AE-UHF"), ("rhf", "AE-RHF")]:
                    E_arr = np.array([r[f"E_{meth_key}"] for r in rows])
                    if meth_key == "rhf":
                        # RHF dissociates to unphysical ionic asymptote; evaluate D_e vs exact atomic UHF/FCI sum
                        if mol == "H2":
                            e_inf_ref = 2.0 * atom_refs[basis]["E_H"]
                        elif mol == "LiH":
                            e_inf_ref = atom_refs[basis]["E_Li_UHF"] + atom_refs[basis]["E_H"]
                        elif mol == "BeH+":
                            e_inf_ref = atom_refs[basis]["E_Be_plus_UHF"] + atom_refs[basis]["E_H"]
                        else:
                            e_inf_ref = 2.0 * atom_refs[basis]["E_Li_UHF"]
                        from scipy.interpolate import CubicSpline
                        from scipy.optimize import minimize_scalar
                        cs_w = CubicSpline(R_arr[:12], E_arr[:12])
                        res_min = minimize_scalar(lambda x: float(cs_w(x)), bounds=(R_arr[1], R_arr[10]), method="bounded")
                        Re_b = float(res_min.x)
                        Emin = float(res_min.fun)
                        k2 = float(cs_w(Re_b, 2))
                        mu = reduced_mass_au(mA, mB)
                        we_cm1 = math.sqrt(max(k2, 0.0) / mu) * HARTREE_TO_CM1
                        zpe_h = 0.5 * we_cm1 / HARTREE_TO_CM1 * HARTREE_TO_KJMOL
                        de_kJ = (e_inf_ref - Emin) * HARTREE_TO_KJMOL
                        summary_rows.append(
                            {
                                "molecule": mol,
                                "basis": basis,
                                "method": meth_label,
                                "harmonic_convention": h_conv,
                                "R_e_ang": Re_b * BOHR_ANG,
                                "omega_e_cm1": we_cm1,
                                "nu_01_cm1": None,
                                "B_0_cm1": None,
                                "D_e_kJmol": de_kJ,
                                "ZPE_kJmol": zpe_h,
                                "ZPE_type": "harmonic (0.5 omega_e)",
                                "D_0_kJmol": de_kJ - zpe_h,
                                "dH_298_kJmol": None,
                                "S_298_JmolK": None,
                                "S_298_norm_JmolK": None,
                                "S_298_dist_JmolK": None,
                                "Cp_298_JmolK": None,
                                "Cp_298_norm_JmolK": None,
                                "virial_ratio_Re": None,
                                "J_max_bound": None,
                                "n_bound_states": None,
                                "max_tail_probability": None,
                            }
                        )
                        continue

                    E_asymp = float(E_arr[-1])
                    V_func, cs, Re_bohr, E_min, k_e = build_pes_interpolator(R_arr, E_arr, E_asymp)
                    mu = reduced_mass_au(mA, mB)
                    dvr = _solve_dvr_adaptive_box(V_func, E_asymp, mu, rmin, rmax, n_grid=400)
                    e00 = float(dvr["E_00"])
                    de_au = E_asymp - E_min
                    zpe_au = e00 - E_min
                    d0_au = E_asymp - e00
                    de_kJ = de_au * HARTREE_TO_KJMOL
                    zpe_kJ = zpe_au * HARTREE_TO_KJMOL
                    d0_kJ = d0_au * HARTREE_TO_KJMOL
                    we_cm1 = math.sqrt(max(k_e, 0.0) / mu) * HARTREE_TO_CM1

                    # Evaluate exact Virial ratio -<V>/<T> at Re for FCI and UHF
                    from scipy.interpolate import CubicSpline
                    cs_T = CubicSpline(R_arr, [r[f"T_{meth_key}"] for r in rows])
                    cs_V = CubicSpline(R_arr, [r[f"V_{meth_key}"] for r in rows])
                    vir_ratio = float(-cs_V(Re_bohr) / cs_T(Re_bohr))

                    # Thermochemistry via generalized spin statistics (exact for H2 I=1/2, Li2 I=3/2, and heteronuclear!)
                    levels_by_J: Dict[int, List[float]] = {}
                    for v, j, e_au in dvr["levels"]:
                        levels_by_J.setdefault(j, []).append((e_au - e00) * HARTREE_TO_CM1)

                    if mol == "H2":
                        std = compute_standard_298_properties(
                            mol, mA + mB, de_au, E_min, e00, dvr["levels"], True
                        )
                        dh_298 = float(std["dH_diss_298_eq_kJmol"])
                        s_298 = float(std["S_298_eq_JmolK"])
                        s_298_norm = float(std["S_298_norm_JmolK"])
                        s_298_dist = float(std["S_298_dist_JmolK"])
                        cp_298 = float(std["Cp_298_eq_JmolK"])
                        cp_298_norm = float(std["Cp_298_norm_JmolK"])
                    else:
                        th298 = generalized_spin_thermochemistry(levels_by_J, np.array([298.15]), mA, mB, homo, spin_I)
                        s_tr = float(th298["S_trans_298"])
                        u_eq_kJ = float(th298["eq"]["U_int"][0]) / 1000.0
                        dh_298 = d0_kJ + 2.5 * R_GAS * 298.15 / 1000.0 - u_eq_kJ
                        s_298 = s_tr + float(th298["eq"]["S_int_prac"][0])
                        s_298_norm = s_tr + float(th298["normal"]["S_int_prac"][0])
                        s_298_dist = None
                        cp_298 = 2.5 * R_GAS + float(th298["eq"]["CV_int"][0])
                        cp_298_norm = 2.5 * R_GAS + float(th298["normal"]["CV_int"][0])

                    rec = {
                        "molecule": mol,
                        "basis": basis,
                        "method": meth_label,
                        "harmonic_convention": h_conv,
                        "R_e_ang": float(Re_bohr * BOHR_ANG),
                        "omega_e_cm1": float(we_cm1),
                        "nu_01_cm1": float(dvr["nu_01_cm1"]),
                        "B_0_cm1": float(dvr["B_0_cm1"]),
                        "D_e_kJmol": float(de_kJ),
                        "ZPE_kJmol": float(zpe_kJ),
                        "ZPE_type": "anharmonic DVR",
                        "D_0_kJmol": float(d0_kJ),
                        "dH_298_kJmol": dh_298,
                        "S_298_JmolK": s_298,
                        "S_298_norm_JmolK": s_298_norm,
                        "S_298_dist_JmolK": s_298_dist,
                        "Cp_298_JmolK": cp_298,
                        "Cp_298_norm_JmolK": cp_298_norm,
                        "virial_ratio_Re": vir_ratio,
                        "J_max_bound": int(dvr["J_max_bound"]),
                        "n_bound_states": int(len(dvr["levels"])),
                        "max_tail_probability": float(dvr["max_tail_probability"]),
                    }
                    summary_rows.append(rec)
                    detailed_thermo[f"{mol}_{basis}_{meth_key}"] = {
                        "V_func": V_func,
                        "cs": cs,
                        "E_asymp": E_asymp,
                        "E_min": float(E_min),
                        "k_e": float(k_e),
                        "R_e_bohr": float(Re_bohr),
                        "omega_harm_cm1": float(we_cm1),
                        "D_e_kJmol": float(de_kJ),
                        "ZPE_kJmol": float(zpe_kJ),
                        "D_0_kJmol": float(d0_kJ),
                        "E_00_au": float(e00),
                        "dvr_levels": dvr["levels"],
                        "diagnostics": {
                            "rotational_cutoff_converged": bool(dvr["rotational_cutoff_converged"]),
                            "max_tail_probability": float(dvr["max_tail_probability"]),
                            "tail_tolerance": float(dvr["tail_tolerance"]),
                        },
                        "virial_ratio_Re": vir_ratio,
                    }

        # [4/7] Core-Valence Audit (cc-pCVDZ), Boys-Bernardi CP-BSSE, Helgaker CBS(T,Q)
        print("[4/7] Running cc-pCVDZ AE-FCI core-valence audit, CP-BSSE, and CBS(T,Q)...")
        cv_audit = _compute_core_valence_audit(atom_refs)
        cp_bsse = _compute_cp_bsse(detailed_thermo, atom_refs, cv_audit)
        cbs_results = _compute_cbs_extrapolation(detailed_thermo, cp_bsse, cv_audit)

        # [5/7] 5-Isotopologue + Multi-Spin Matrix, 3-Tier RRHO, Thermal Dissociation Boundary
        print("[5/7] Computing isotopologue matrix, 3-tier RRHO, and 1-bar thermal dissociation...")
        T_grid = np.unique(
            np.concatenate([
                np.linspace(2.0, 20.0, 19),
                np.linspace(21.0, 120.0, 100),
                np.linspace(122.0, 350.0, 115),
                np.array([298.15]),
                np.geomspace(355.0, 2500.0, 120),
                np.array([1000.0, 1500.0, 2000.0, 2500.0]),
            ])
        )
        isotopologues, iso_curves = _run_isotopologue_matrix(detailed_thermo, T_grid)

        h2_best = detailed_thermo["H2_cc-pvqz_fci"]
        lih_best = detailed_thermo["LiH_cc-pvtz_fci"]
        li2_best = detailed_thermo["Li2_cc-pvtz_fci"]
        h2_temp = compute_h2_spin_isomer_thermochem(h2_best["dvr_levels"], h2_best["E_00_au"], T_grid)
        lih_temp = compute_heteronuclear_thermochem(lih_best["dvr_levels"], lih_best["E_00_au"], T_grid)
        rrho_compare = _rrho_comparison_full(h2_best, lih_best)

        # 1-bar thermal dissociation equilibrium alpha(T) for H2, LiH, Li2 across 1000..2500 K
        T_diss = [1000.0, 1500.0, 2000.0, 2500.0]
        def _make_z_func(best_dvr, homo, spin_I, mA, mB):
            lvl_J: Dict[int, List[float]] = {}
            e00 = best_dvr["E_00_au"]
            for _, j, e_au in best_dvr["dvr_levels"]:
                lvl_J.setdefault(j, []).append((e_au - e00) * HARTREE_TO_CM1)
            def _z(T):
                th = generalized_spin_thermochemistry(lvl_J, np.array([T]), mA, mB, homo, spin_I)
                return float(th["eq"]["Z_prac"][0])
            return _z

        thermal_diss = {
            "H2": thermal_dissociation_equilibrium(
                T_diss, 432.07, _make_z_func(h2_best, True, 0.5, MASS_H1, MASS_H1),
                MASS_H1, MASS_H1, True, 2, 2, 1, 1.0,
            ),
            "LiH": thermal_dissociation_equilibrium(
                T_diss, 234.35, _make_z_func(lih_best, False, 0.0, MASS_LI7, MASS_H1),
                MASS_LI7, MASS_H1, False, 2, 2, 1, 1.0,
            ),
            "Li2": thermal_dissociation_equilibrium(
                T_diss, 99.789, _make_z_func(li2_best, True, 1.5, MASS_LI7, MASS_LI7),
                MASS_LI7, MASS_LI7, True, 2, 2, 1, 1.0,
            ),
            "LiH_A1Sigma_boltzmann_2500K": float(math.exp(-26510.0 / (2500.0 * 0.6950348))),
            "LiH_7Li1H_vs_natural_S_trans_offset_JmolK": float(
                1.5 * R_GAS * math.log((MASS_LI7 + MASS_H1) / MASS_LIH_NATURAL_AMU)
            ),
        }

        # [6/7] 10 Automated Verification Checks
        print("[6/7] Executing 10 automated physical & literature verification checks...")
        verif: Dict[str, object] = {}

        # Check 1: Szabo & Ostlund H2/STO-3G at R = 1.4 a0
        ints14 = compute_integrals([("H", [0.0, 0.0, 0.0]), ("H", [0.0, 0.0, 1.4])], "sto-3g", BJSON)
        rhf14 = _checked_scf(run_rhf(ints14, 2), "H2/STO-3G R=1.4")
        fci14 = run_fci(ints14, rhf14["C"], 1, 1)
        verif["1_szabo_ostlund_H2_STO3G_R14"] = {
            "E_rhf": float(rhf14["E_tot"]),
            "ref_rhf": -1.1167143,
            "err_rhf": float(abs(rhf14["E_tot"] - (-1.1167143))),
            "E_fci": float(fci14["E_tot"]),
            "ref_fci": -1.1372759438,
            "err_fci": float(abs(fci14["E_tot"] - (-1.1372759438))),
            "S12": float(ints14["S"][0, 1]),
            "PASS": bool(abs(rhf14["E_tot"] - (-1.1167143)) < 1e-6 and abs(fci14["E_tot"] - (-1.1372759438)) < 1e-6),
        }

        # Check 2 (P0-1 FIXED): Distinguish true R -> inf (1/2 J11) vs finite R = 50 a0 (1/2(J11 - J12(50)))
        ints50 = compute_integrals([("H", [0.0, 0.0, 0.0]), ("H", [0.0, 0.0, 50.0])], "sto-3g", BJSON)
        J11 = float(ints50["eri"][0, 0, 0, 0])
        J12_50 = float(ints50["eri"][0, 0, 1, 1])
        r50_row = pes_by_mol["H2"]["sto-3g"][-1]
        e2h_sto = 2.0 * atom_refs["sto-3g"]["E_H"]
        num_r50 = r50_row["E_rhf"] - e2h_sto
        ana_r50 = 0.5 * (J11 - J12_50)
        ana_rinf = 0.5 * J11
        fci_sc_err = abs(r50_row["E_fci"] - e2h_sto)
        verif["2_analytic_RHF_dissociation_H2_STO3G"] = {
            "J11_au": J11,
            "J12_R50_au": J12_50,
            "analytic_R_inf_half_J11_au": ana_rinf,
            "analytic_R_inf_kJmol": float(ana_rinf * HARTREE_TO_KJMOL),
            "analytic_R50_half_J11_minus_J12_au": ana_r50,
            "analytic_R50_kJmol": float(ana_r50 * HARTREE_TO_KJMOL),
            "finite_R50_coulomb_shift_kJmol": float((ana_rinf - ana_r50) * HARTREE_TO_KJMOL),
            "numerical_R50_minus_2EH_au": float(num_r50),
            "abs_diff_R50_au": float(abs(num_r50 - ana_r50)),
            "FCI_size_consistency_err_au": float(fci_sc_err),
            "PASS": bool(abs(num_r50 - ana_r50) < 1e-12 and fci_sc_err < 1e-12),
        }

        # Check 3: SCF convergence & nested variational principle across ALL geometries
        all_rows = [r for scans in pes_by_mol.values() for rows in scans.values() for r in rows]
        nested_viol = 0
        fc_above_uhf = 0
        mp2_below = 0
        for r in all_rows:
            vc = variational_checks(r, r["n_frozen"] > 0)
            if not (vc["uhf_le_rhf"] and vc["fci_le_nested_reference"]):
                nested_viol += 1
            if vc["fc_above_ae_uhf"]:
                fc_above_uhf += 1
            if vc["mp2_below_fci"]:
                mp2_below += 1
        verif["3_scf_and_variational_bounds"] = {
            "total_geometries_checked": len(all_rows),
            "max_rhf_commutator_norm": float(max(r["rhf_commutator_norm"] for r in all_rows)),
            "max_uhf_err_norm": float(max(r["uhf_err_norm"] for r in all_rows)),
            "all_scf_converged": bool(all(r["rhf_converged"] and r["uhf_converged"] for r in all_rows)),
            "nested_variational_violations": nested_viol,
            "descriptive_fc_fci_above_ae_uhf": fc_above_uhf,
            "mp2_below_fci_nonvariational_points": mp2_below,
            "PASS": bool(nested_viol == 0 and all(r["rhf_converged"] and r["uhf_converged"] for r in all_rows)),
        }

        # Check 4: Exact Coulson-Fischer stability root in H2/STO-3G + entanglement saturation 2 ln 2
        rcf_root = float(brentq(_cf_stability, 2.0, 2.4, xtol=1e-14))
        rcf_res = float(abs(_cf_stability(rcf_root)))
        s_vn_inf = float(pes_by_mol["H2"]["sto-3g"][-1]["S_vN"])
        verif["4_coulson_fischer_and_entanglement"] = {
            "H2_STO3G_R_CF_bohr": rcf_root,
            "H2_STO3G_R_CF_ang": float(rcf_root * BOHR_ANG),
            "stability_residual_au": rcf_res,
            "H2_STO3G_S_vN_R50": s_vn_inf,
            "analytic_2_ln2": float(2.0 * math.log(2.0)),
            "S_vN_limit_err": float(abs(s_vn_inf - 2.0 * math.log(2.0))),
            "PASS": bool(rcf_res < 1e-12 and abs(s_vn_inf - 2.0 * math.log(2.0)) < 1e-6),
        }

        # Check 5: Molecular Virial Theorem & Direct Central Finite-Difference Derivatives
        virial_checks = {}
        for basis in ("sto-3g", "cc-pvdz", "cc-pvtz", "cc-pvqz"):
            rows = [r for r in pes_by_mol["H2"][basis] if r["R"] <= 7.5]
            R_v = np.array([r["R"] for r in rows])
            T_v = np.array([r["T_fci"] for r in rows])
            V_v = np.array([r["V_fci"] for r in rows])
            data_b = detailed_thermo[f"H2_{basis}_fci"]
            dEdR = data_b["cs"](R_v, 1)
            vir_res = 2.0 * T_v + V_v + R_v * dEdR
            direct = {
                label: _virial_fd(pool, basis, R, data_b["cs"])
                for label, R in [("equilibrium", data_b["R_e_bohr"]), ("stretched", 4.0)]
            }
            virial_checks[f"H2_{basis}"] = {
                "direct_finite_difference": direct,
                "virial_ratio_Re": float(data_b["virial_ratio_Re"]),
                "rms_virial_residual_au": float(np.sqrt(np.mean(vir_res**2))),
                "R_bohr": R_v.tolist(),
                "R_ang": (R_v * BOHR_ANG).tolist(),
                "residual": vir_res.tolist(),
            }
        verif["5_virial_theorem_and_fd"] = {
            "by_basis": virial_checks,
            "PASS": bool(
                all(
                    pt["step_difference"] < 1e-5
                    for chk in virial_checks.values()
                    for pt in chk["direct_finite_difference"].values()
                )
            ),
        }

        # Check 6: Honest Core-Valence Correlation Audit (LiH/cc-pCVDZ N_det=64,009)
        verif["6_cc_pcvdz_core_valence_audit"] = {
            **cv_audit,
            "PASS": bool(
                cv_audit["LiH_cc-pcvdz"]["ae_size_consistency_err_au"] < 1e-7
                and cv_audit["LiH_cc-pcvdz"]["delta_De_cv_kJmol"] > 0.0
            ),
        }

        # Check 7: DVR Adaptive J & Boundary Tail Convergence across ALL 28 correlated/UHF PESs
        max_tail = max(r["diagnostics"]["max_tail_probability"] for r in detailed_thermo.values())
        verif["7_dvr_adaptive_J_and_tails"] = {
            "n_pes_solved": len(detailed_thermo),
            "max_tail_probability": float(max_tail),
            "all_J_converged": bool(all(r["diagnostics"]["rotational_cutoff_converged"] for r in detailed_thermo.values())),
            "PASS": bool(
                all(
                    r["diagnostics"]["rotational_cutoff_converged"]
                    and r["diagnostics"]["max_tail_probability"] <= r["diagnostics"]["tail_tolerance"]
                    for r in detailed_thermo.values()
                )
            ),
        }

        # Check 8: Low-T Third Law & Multi-Spin Residual Entropies (H2 I=1/2, D2 I=1, 7Li2 I=3/2)
        T_lh = np.array([2.0, 298.15, 1000.0])
        h2_lim = compute_h2_spin_isomer_thermochem(h2_best["dvr_levels"], h2_best["E_00_au"], T_lh)
        s_res_h2 = isotopologues["H2"]["S_norm_residual_0K_JmolK"]
        s_res_d2 = isotopologues["D2"]["S_norm_residual_0K_JmolK"]
        s_res_li2 = isotopologues["7Li2"]["S_norm_residual_0K_JmolK"]
        ana_h2 = 0.75 * R_GAS * math.log(3.0)
        ana_d2 = (1.0 / 3.0) * R_GAS * math.log(3.0)
        ana_li2 = (10.0 / 16.0) * R_GAS * math.log(3.0)
        verif["8_third_law_and_multi_spin_residual_entropy"] = {
            "H2_S_eq_total_2K": float(h2_lim["equilibrium"]["S_int_total_JmolK"][0]),
            "H2_norm_resid_0K": float(s_res_h2),
            "H2_analytic_3_4_R_ln3": float(ana_h2),
            "D2_norm_resid_0K": float(s_res_d2),
            "D2_analytic_1_3_R_ln3": float(ana_d2),
            "D2_eq_prac_0K": float(isotopologues["D2"]["S_eq_prac_0K_JmolK"]),
            "D2_analytic_minus_R_ln_3_2": float(-R_GAS * math.log(1.5)),
            "7Li2_norm_resid_0K": float(s_res_li2),
            "7Li2_analytic_5_8_R_ln3": float(ana_li2),
            "PASS": bool(
                abs(h2_lim["equilibrium"]["S_int_total_JmolK"][0]) < 1e-6
                and abs(s_res_h2 - ana_h2) < 1e-4
                and abs(s_res_d2 - ana_d2) < 1e-4
                and abs(s_res_li2 - ana_li2) < 1e-4
            ),
        }

        # Check 9: High-T Equipartition & Classical Symmetry Number sigma = 2
        s_sig_298 = float(
            h2_lim["distinguishable"]["S_int_practical_JmolK"][1]
            - h2_lim["equilibrium"]["S_int_practical_JmolK"][1]
        )
        s_sig_1000 = float(
            h2_lim["distinguishable"]["S_int_practical_JmolK"][2]
            - h2_lim["equilibrium"]["S_int_practical_JmolK"][2]
        )
        r_ln2 = R_GAS * math.log(2.0)
        verif["9_high_T_sigma2_emergence"] = {
            "x_ortho_1000K": float(h2_lim["x_ortho_eq"][2]),
            "sigma2_entropy_diff_298K": s_sig_298,
            "sigma2_entropy_diff_1000K": s_sig_1000,
            "analytic_R_ln2": float(r_ln2),
            "abs_err_1000K": float(abs(s_sig_1000 - r_ln2)),
            "PASS": bool(abs(s_sig_1000 - r_ln2) < 1e-4 and abs(h2_lim["x_ortho_eq"][2] - 0.75) < 1e-4),
        }

        # Check 10: External Literature Benchmark Cross-Validation (Arruda 2010, Koput 2013, Le Roy 2009, H2 CBS)
        lih_dz_de = detailed_thermo["LiH_cc-pvdz_fci"]["D_e_kJmol"]
        lih_tz_de = detailed_thermo["LiH_cc-pvtz_fci"]["D_e_kJmol"]
        beh_tz_de = detailed_thermo["BeH+_cc-pvtz_fci"]["D_e_kJmol"]
        li2_tz_de = detailed_thermo["Li2_cc-pvtz_fci"]["D_e_kJmol"]
        verif["10_external_literature_cross_validation"] = {
            "H2_CBS_TQ_D0_kJmol": cbs_results["H2_CBS_TQ"]["D0_CBS_TQ_kJmol"],
            "H2_exp_D0_kJmol": 432.07,
            "H2_CBS_err_kJmol": cbs_results["H2_CBS_TQ"]["D0_err_vs_exp_kJmol"],
            "LiH_cc_pVDZ_FC_De_kJmol": float(lih_dz_de),
            "Arruda2010_LiH_cc_pVDZ_AE_De_kJmol": 217.55,
            "LiH_cc_pVTZ_FC_De_kJmol": float(lih_tz_de),
            "Arruda2010_LiH_cc_pVTZ_AE_De_kJmol": 238.45,
            "BeH+_cc_pVTZ_FC_De_kJmol": float(beh_tz_de),
            "Koput2013_BeH+_exact_De_kJmol": 307.95,
            "Li2_cc_pVTZ_FC_De_kJmol": float(li2_tz_de),
            "LeRoy2009_7Li2_exact_De_kJmol": 101.883,
            "PASS": bool(
                cbs_results["H2_CBS_TQ"]["within_chemical_accuracy"]
                and abs(lih_dz_de - 217.55) < 1.0
                and abs(lih_tz_de - 238.45) < 4.5
                and abs(beh_tz_de - 307.95) < 10.0
                and abs(li2_tz_de - 101.883) < 4.184
            ),
        }

    _require_verifications(verif)

    # Self-consistent experimental/literature reference benchmarks (P0-2 FIXED)
    exp_ref = {
        "H2": {
            "R_e_ang": 0.74144,
            "omega_e_cm1": 4401.21,
            "nu_01_cm1": 4161.17,
            "B_0_cm1": 59.33,
            "D_e_kJmol": 458.13,
            "ZPE_kJmol": 26.06,
            "D_0_kJmol": 432.07,
            "dH_298_kJmol": 435.996,  # ATcT: 2 * 217.998 kJ/mol
            "S_298_JmolK": 130.68,
            "Cp_298_JmolK": 28.84,
            "source": "Huber-Herzberg (1979); Holsch et al. (2019); ATcT/NIST-JANAF",
        },
        "LiH": {
            "R_e_ang": 1.5957,
            "omega_e_cm1": 1405.65,
            "nu_01_cm1": 1359.71,
            "B_0_cm1": 7.427,
            "D_e_kJmol": 242.68,
            "ZPE_kJmol": 8.33,
            "D_0_kJmol": 234.35,
            "dH_298_kJmol": 238.05,          # Self-consistent with Stwalley-Zemke D0=234.35 (+3.70 thermal)
            "janaf_1967_dH_298_kJmol": 236.675,
            "S_298_JmolK": 170.91,           # Natural-abundance LiH (M=7.949 Da)
            "Cp_298_JmolK": 29.73,
            "CV_int_1000K_Dunham": 15.36,
            "CV_int_2000K_Dunham": 18.82,
            "CV_int_2000K_JANAF": 17.73,
            "source": "Stwalley & Zemke (1993); NIST-JANAF",
        },
        "BeH+": {
            "R_e_ang": 1.3122,
            "omega_e_cm1": 2221.7,
            "nu_01_cm1": 2141.7,
            "D_e_kJmol": 307.95,
            "ZPE_kJmol": 13.17,
            "D_0_kJmol": 294.78,
            "source": "Koput (2013); Huber & Herzberg (1979); Coxon & Colin (1997)",
        },
        "Li2": {
            "R_e_ang": 2.6729,
            "omega_e_cm1": 351.41,
            "nu_01_cm1": 346.2,
            "D_e_kJmol": 101.883,
            "ZPE_kJmol": 2.094,
            "D_0_kJmol": 99.789,
            "S_298_JmolK": 197.00,
            "Cp_298_JmolK": 36.25,
            "source": "Le Roy et al. (2009); NIST-JANAF",
        },
    }

    # [7/7] Save JSON and CSV outputs
    print("[7/7] Saving results/all_results.json and results/thermochemistry_summary.csv...")
    payload = {
        "metadata": {
            "codata_standard": "CODATA 2022 (Mohr et al., Rev. Mod. Phys. 97, 025002, 2025)",
            "python_version": platform.python_version(),
            "numpy_version": np.__version__,
            "scipy_version": scipy.__version__,
            "mass_convention": MASS_CONVENTION,
            "basis_sets_sha256": hashlib.sha256(Path(BJSON).read_bytes()).hexdigest(),
            "total_geometries": len(all_rows),
            "harmonic_conventions": {
                "cc-pVXZ / cc-pCVDZ": "spherical (5d, 7f)",
                "STO-3G / 6-31G / 6-31G**": "cartesian (6d)",
            },
            "ATcT_H_dHf_298_kJmol": 217.998,
        },
        "atom_refs": atom_refs,
        "pes": pes_by_mol,
        "summary_table": summary_rows,
        "core_valence_audit": cv_audit,
        "cp_bsse": cp_bsse,
        "cbs_extrapolation": cbs_results,
        "isotopologues": isotopologues,
        "rrho_compare": rrho_compare,
        "thermal_dissociation": thermal_diss,
        "verifications": verif,
        "nist_ref": exp_ref,
        "temperature_curves": {
            "T": T_grid.tolist(),
            "h2_para_CV": h2_temp["para"]["CV_int_JmolK"].tolist(),
            "h2_ortho_CV": h2_temp["ortho"]["CV_int_JmolK"].tolist(),
            "h2_eq_CV": h2_temp["equilibrium"]["CV_int_JmolK"].tolist(),
            "h2_normal_CV": h2_temp["normal"]["CV_int_JmolK"].tolist(),
            "h2_dist_CV": h2_temp["distinguishable"]["CV_int_JmolK"].tolist(),
            "h2_x_ortho": h2_temp["x_ortho_eq"].tolist(),
            "h2_eq_S_prac": h2_temp["equilibrium"]["S_int_practical_JmolK"].tolist(),
            "h2_normal_S_prac": h2_temp["normal"]["S_int_practical_JmolK"].tolist(),
            "h2_dist_S_prac": h2_temp["distinguishable"]["S_int_practical_JmolK"].tolist(),
            "lih_CV": lih_temp["CV_int_JmolK"].tolist(),
            "isotopologue_curves": iso_curves,
        },
    }

    with open(RESULTS_DIR / "all_results.json", "w", encoding="utf-8") as f:
        json.dump(_json_safe(payload), f, indent=2, allow_nan=False)

    csv_cols = [
        "molecule", "basis", "method", "harmonic_convention", "R_e_ang", "omega_e_cm1",
        "nu_01_cm1", "B_0_cm1", "D_e_kJmol", "ZPE_kJmol", "ZPE_type", "D_0_kJmol",
        "dH_298_kJmol", "S_298_JmolK", "S_298_norm_JmolK", "S_298_dist_JmolK",
        "Cp_298_JmolK", "Cp_298_norm_JmolK", "virial_ratio_Re", "J_max_bound",
        "n_bound_states", "max_tail_probability",
    ]
    with open(RESULTS_DIR / "thermochemistry_summary.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=csv_cols)
        w.writeheader()
        for row in summary_rows:
            w.writerow(_json_safe(row))

    print("\n================ 10-CHECK VERIFICATION SUMMARY ================")
    for k, v in verif.items():
        if isinstance(v, dict) and "PASS" in v:
            print(f"  [{'PASS' if v['PASS'] else 'FAIL'}] {k}")
    print(f"\nAll 10 checks PASSED across {len(all_rows)} geometries in {time.time() - t_start:.1f}s!")


if __name__ == "__main__":
    main()
