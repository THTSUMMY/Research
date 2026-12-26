"""
Master driver for the Advanced Quantum Mechanics research project:
"From Second Quantization and Identical-Particle Statistics to Molecular
Thermochemistry: Electron Correlation, Anharmonic Zero-Point Energy, and
Nuclear Spin Isomerism in H2 and LiH"

Executes:
  1. First-principles PES scans (RHF, UHF, MP2, exact FCI) across basis sets
     for H2 (STO-3G, 6-31G, cc-pVDZ, cc-pVTZ) and LiH (STO-3G, 6-31G, 6-31G**, cc-pVDZ).
  2. Colbert-Miller sinc-DVR nuclear Schrodinger solutions for exact anharmonic
     rovibrational spectra, ZPE, and spectroscopic constants.
  3. Exact quantum statistical thermochemistry with Pauli identical-particle
     nuclear spin statistics (para/ortho/equilibrium/normal H2 vs distinguishable
     control and heteronuclear LiH).
  4. Automated verification suite against equations, limiting cases, physical
     principles, and NIST/JANAF experimental benchmarks.

Outputs JSON and CSV tables to ../results/.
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
except ImportError:  # Optional for already-loaded BLAS runtimes.
    threadpool_limits = None

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from integrals import compute_molecular_integrals
from electronic_structure import ao_to_mo, run_rhf, run_uhf, run_mp2, run_fci
from nuclear_thermochem import (
    BOHR_ANG,
    HARTREE_TO_CM1,
    HARTREE_J,
    K_B,
    MASS_CONVENTION,
    _partition_thermo,
    HARTREE_TO_KJMOL,
    MASS_H1,
    MASS_LI7,
    R_GAS,
    build_pes_interpolator,
    compute_h2_spin_isomer_thermochem,
    compute_heteronuclear_thermochem,
    compute_standard_298_properties,
    reduced_mass_au,
    solve_rovibrational_dvr,
)

BJSON = str(ROOT / "data" / "basis_sets.json")
RESULTS_DIR = ROOT / "results"


VAR_TOL = 1e-8  # Hartree, shared with inspect_results
T_EVAL = np.array([298.15, 1000.0, 2000.0])
THREAD_VARS = ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS")


def _limit_threads():
    for name in THREAD_VARS:
        os.environ[name] = "1"
    # Also limit libraries already loaded before the pool was created.
    if threadpool_limits is not None:
        threadpool_limits(limits=1)


def _checked_scf(result, context):
    if not _valid_scf(result):
        raise RuntimeError(f"{context}: SCF failure, residual={result['err_norm']}")
    return result


def _valid_scf(result):
    fields = ("E_tot", "E_elec", "T_exp", "V_exp", "err_norm", "canonical_residual")
    return (result["converged"] and all(math.isfinite(result[k]) for k in fields)
            and math.isfinite(result.get("S2", 0)))


def _select_uhf(candidates, context):
    valid = [(name, u) for name, u in candidates if _valid_scf(u)]
    if not valid:
        raise RuntimeError(f"{context}: no finite converged UHF candidate")
    return min(valid, key=lambda item: item[1]["E_tot"])


def _h2_reference(basis, R):
    ints = compute_molecular_integrals([(1, [0, 0, 0]), (1, [0, 0, R])], basis, BJSON)
    return ints, _checked_scf(run_rhf(ints, 2), f"H2/{basis} R={R}")


def _cf_stability(R):
    """E''(0)/4 for opposite occupied-virtual rotations in the two-MO basis."""
    ints, rhf = _h2_reference("sto-3g", R)
    _, _, g = ao_to_mo(ints, rhf["C"])
    return rhf["homo_lumo_gap"] - g[0, 0, 1, 1] - g[0, 1, 0, 1]


def _direct_fci(args):
    basis, R = args
    ints, rhf = _h2_reference(basis, R)
    fci = run_fci(ints, rhf["C"], 1, 1)
    return fci["E_tot"], fci["T_exp"], fci["V_exp"]


def _virial_fd(pool, basis, R, cs):
    steps = (0.002, 0.001)
    radii = [R] + [R + s*h for h in steps for s in (-1, 1)]
    center, *sides = pool.map(_direct_fci, [(basis, r) for r in radii])
    derivatives = [(plus[0] - minus[0]) / (2*h)
                   for h, minus, plus in zip(steps, sides[::2], sides[1::2])]
    slope = (4 * derivatives[1] - derivatives[0]) / 3
    interp = float(cs(R, 1))
    base = 2 * center[1] + center[2]
    return dict(R_bohr=R, steps_bohr=steps, central_dE_dR=derivatives,
                step_difference=abs(derivatives[1] - derivatives[0]),
                richardson_dE_dR=slope, spline_dE_dR=interp,
                spline_derivative_error=interp - slope,
                virial_residual_fd_au=base + R * slope,
                virial_residual_spline_au=base + R * interp)


def variational_checks(row, frozen):
    """Only nested spaces imply inequalities. FC-FCI vs AE-UHF is descriptive."""
    rhf, uhf, fci = (row["E_" + key] for key in ("rhf", "uhf", "fci"))
    return {
        "uhf_le_rhf": uhf <= rhf + VAR_TOL,
        "fci_le_nested_reference": fci <= (rhf if frozen else uhf) + VAR_TOL,
        "fc_above_ae_uhf": frozen and fci > uhf + VAR_TOL,
        "mp2_below_fci": row["E_mp2"] < fci - VAR_TOL,
    }


def _rrho_comparison(h2, lih):
    """Internal Cv in J/(mol K). Keep the quantum HO in both RRHO baselines."""
    report = {"T_eval": T_EVAL.tolist()}
    for mol, data in (("H2", h2), ("LiH", lih)):
        homo = mol == "H2"
        levels = data["dvr_levels"]
        e00 = data["E_00_au"]
        dvr = (compute_h2_spin_isomer_thermochem(levels, e00, T_EVAL)["equilibrium"]
               if homo else compute_heteronuclear_thermochem(levels, e00, T_EVAL))
        theta = data["omega_harm_cm1"] / HARTREE_TO_CM1 * HARTREE_J / K_B
        x = theta / T_EVAL
        vib = R_GAS * x**2 * np.exp(-x) / np.expm1(-x)**2
        # Rigid rotor at the equilibrium geometry. Retain terms to exp(-60).
        mu = reduced_mass_au(MASS_H1, MASS_H1 if homo else MASS_LI7)
        B_e = 1 / (2 * mu * data["R_e_bohr"]**2)
        jmax = math.ceil(math.sqrt(60 * K_B * T_EVAL.max() / (HARTREE_J * B_e)))
        rotor = [(0, j, B_e*j*(j+1)) for j in range(jmax+1)]
        qrot = _partition_thermo(rotor, T_EVAL, lambda j: 3 if homo and j % 2 else 1, 0)
        report[mol] = []
        for i, T in enumerate(T_EVAL):
            classical = float(R_GAS + vib[i])
            quantum = float(qrot["CV_int_JmolK"][i] + vib[i])
            full = float(dvr["CV_int_JmolK"][i])
            report[mol].append(dict(T_K=T, classical_RRHO_CV_int=classical,
                                    quantum_RRHO_CV_int=quantum, anharmonic_DVR_CV_int=full))
            for key, value in (("RRHO", classical), ("quantum_RRHO", quantum), ("exact", full)):
                report[f"{mol}_{int(T)}_{key}_CV_int"] = value
    return report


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


def _require_verifications(verifications):
    failed = [name for name, item in verifications.items() if isinstance(item, dict)
              and "PASS" in item and not item["PASS"]]
    if failed:
        raise RuntimeError(f"Mandatory verification failed: {', '.join(failed)}")


def _eval_single_point(args: Tuple[str, str, float, int]) -> Dict[str, object]:
    """Worker function for parallel geometry evaluation."""
    mol, basis, R, n_frozen = args
    if mol == "H2":
        atoms = [(1, [0.0, 0.0, 0.0]), (1, [0.0, 0.0, R])]
        n_elec, na, nb = 2, 1, 1
    elif mol == "LiH":
        atoms = [(3, [0.0, 0.0, 0.0]), (1, [0.0, 0.0, R])]
        n_elec, na, nb = 4, 2, 2
    else:
        raise ValueError(mol)

    ints = compute_molecular_integrals(atoms, basis, BJSON)
    context = f"{mol}/{basis} R={R}"
    rhf = _checked_scf(run_rhf(ints, n_elec), context)
    sad_cfg = ((na, nb-1), (0, 1))
    guesses = {
        "rhf": {"C_init": rhf["C"]},
        "rotation": {"mix_homo_lumo": 0.45, "C_init": rhf["C"]},
        "atomic_sad": {"sad_occ": sad_cfg},
        "fragment_core": {"fragment_occ": sad_cfg},
        "staggered": {"staggered_field": 0.15},
    }
    candidates = [(name, run_uhf(ints, na, nb, **kw)) for name, kw in guesses.items()]
    guess, uhf_best = _select_uhf(candidates, context)
    mp2 = run_mp2(ints, rhf, n_elec, n_frozen=n_frozen)
    fci = run_fci(ints, rhf["C"], na, nb, n_frozen=n_frozen)

    return {
        "R": R,
        "rhf_converged": rhf["converged"],
        "rhf_iterations": rhf["iterations"],
        "rhf_commutator_norm": rhf["commutator_norm"],
        "rhf_canonical_residual": rhf["canonical_residual"],
        "homo_lumo_gap": rhf["homo_lumo_gap"],
        "uhf_converged": uhf_best["converged"],
        "uhf_iterations": uhf_best["iterations"],
        "uhf_err_norm": uhf_best["err_norm"],
        "uhf_canonical_residual": uhf_best["canonical_residual"],
        "uhf_guess": guess,
        "uhf_candidate_converged": {name: _valid_scf(u) for name, u in candidates},
        "mp2_min_denom": mp2["min_denom"],
        "fci_eigen_residual": fci["eigen_residual"],
        "fci_label": "FC-FCI" if n_frozen else "AE-FCI",
        "n_frozen": n_frozen,
        "rhf_particle_number": rhf["particle_number"],
        "uhf_particle_number": uhf_best["particle_number"],
        "T_uhf": uhf_best["T_exp"],
        "V_uhf": uhf_best["V_exp"],
        "E_rhf": float(rhf["E_tot"]),
        "T_rhf": float(rhf["T_exp"]),
        "V_rhf": float(rhf["V_exp"]),
        "E_uhf": float(uhf_best["E_tot"]),
        "S2_uhf": float(uhf_best["S2"]),
        "E_mp2": float(mp2["E_tot"]),
        "E_fci": float(fci["E_tot"]),
        "T_fci": float(fci["T_exp"]),
        "V_fci": float(fci["V_exp"]),
        "n_basis": int(ints["n_basis"]),
        "n_det": int(fci["n_det"]),
    }


def scan_pes(
    mol: str,
    basis: str,
    R_list: List[float],
    n_frozen: int = 0,
    max_workers: int = 6,
    pool=None,
) -> List[Dict[str, object]]:
    tasks = [(mol, basis, float(r), n_frozen) for r in R_list]
    if pool is not None:
        rows = list(pool.map(_eval_single_point, tasks))
    elif len(tasks) > 4 and max_workers > 1:
        _limit_threads()
        with ProcessPoolExecutor(max_workers=max_workers, initializer=_limit_threads) as ex:
            rows = list(ex.map(_eval_single_point, tasks))
    else:
        rows = [_eval_single_point(t) for t in tasks]
    rows.sort(key=lambda d: d["R"])
    return rows


def compute_atomic_references() -> Dict[str, Dict[str, float]]:
    """Compute isolated-atom UHF references for H and Li."""
    refs: Dict[str, Dict[str, float]] = {}
    for basis in ["sto-3g", "6-31g", "6-31g**", "cc-pvdz", "cc-pvtz"]:
        ints_h = compute_molecular_integrals([(1, [0.0, 0.0, 0.0])], basis, BJSON)
        h_u = _checked_scf(run_uhf(ints_h, 1, 0), f"H/{basis}")
        entry = {"E_H": float(h_u["E_tot"])}
        if basis != "cc-pvtz":
            ints_li = compute_molecular_integrals([(3, [0.0, 0.0, 0.0])], basis, BJSON)
            li_u = _checked_scf(run_uhf(ints_li, 2, 1), f"Li/{basis}")
            entry["E_Li_UHF"] = float(li_u["E_tot"])
        refs[basis] = entry
    return refs


DVR_FIELDS = (
    "B_0_eff_cm1", "D_0_rot_cm1", "we_3level_cm1", "wexe_3level_cm1", "mass_convention",
    "J_max_bound", "J_first_unbound", "rotational_cutoff_converged", "binding_tolerance",
    "max_tail_probability", "tail_tolerance", "tail_points",
)


def analyze_pes_thermochem(
    mol: str,
    basis: str,
    method: str,
    rows: List[Dict[str, object]],
    E_asymp: float,
    mu_au: float,
    mass_da: float,
    is_h2: bool,
) -> Dict[str, object]:
    """Fit PES, solve exact nuclear DVR, and compute 298.15 K thermochemistry."""
    R_arr = np.array([r["R"] for r in rows if r["R"] <= 16.0], dtype=np.float64)
    E_arr = np.array([r[f"E_{method}"] for r in rows if r["R"] <= 16.0], dtype=np.float64)

    # A finite-basis FC tail can approach the threshold from slightly above.
    # Preserve every raw point in the scan. Only saturate terminal above-limit
    # knots within the binding tolerance, and report the correction explicitly.
    binding_tolerance = 1e-6
    excess = E_arr - E_asymp
    tail = np.arange(len(E_arr)) > np.argmin(E_arr)
    above = tail & (excess > 0)
    if above.any():
        if excess[above].max() > binding_tolerance or not above[np.flatnonzero(above)[0]:].all():
            raise ValueError(f"{mol}/{basis}/{method}: nonphysical dissociation tail")
        E_arr[above] = E_asymp
    V_func, cs, R_e, E_min, k_e = build_pes_interpolator(R_arr, E_arr, E_asymp)
    D_e_au = E_asymp - E_min
    omega_harm_au = math.sqrt(k_e / mu_au)
    omega_harm_cm1 = omega_harm_au * HARTREE_TO_CM1
    zpe_harm_kJ = 0.5 * omega_harm_au * HARTREE_TO_KJMOL

    r_lo = 0.35 if is_h2 else 1.2
    r_hi = 18.0 if is_h2 else 24.0
    dvr = solve_rovibrational_dvr(
        V_func, E_asymp, mu_au, R_min=r_lo, R_max=r_hi, n_grid=360 if is_h2 else 400,
        binding_tolerance=binding_tolerance,
    )

    std298 = compute_standard_298_properties(
        molecule=mol,
        mass_da=mass_da,
        D_e_au=D_e_au,
        E_min_au=E_min,
        E_00_au=dvr["E_00"],
        levels=dvr["levels"],
        is_homonuclear_h2=is_h2,
    )

    # Virial check at equilibrium R_e (interpolated from T_fci/V_fci if available)
    virial_ratio_Re = math.nan
    if f"T_{method}" in rows[0]:
        T_arr = np.array([r[f"T_{method}"] for r in rows if r["R"] <= 16.0], dtype=np.float64)
        V_arr = np.array([r[f"V_{method}"] for r in rows if r["R"] <= 16.0], dtype=np.float64)
        from scipy.interpolate import CubicSpline
        T_Re = float(CubicSpline(R_arr, T_arr)(R_e))
        V_Re = float(CubicSpline(R_arr, V_arr)(R_e))
        virial_ratio_Re = -V_Re / T_Re

    return {
        "molecule": mol,
        "basis": basis,
        "method": method,
        "R_e_bohr": R_e,
        "R_e_ang": R_e * BOHR_ANG,
        "E_min_au": E_min,
        "E_asymp_au": E_asymp,
        "D_e_au": D_e_au,
        "D_e_kJmol": D_e_au * HARTREE_TO_KJMOL,
        "omega_harm_cm1": omega_harm_cm1,
        "zpe_harm_kJmol": zpe_harm_kJ,
        "nu_01_cm1": dvr["nu_01_cm1"],
        "we_anharm_cm1": dvr["we_anharm_cm1"],
        "wexe_cm1": dvr["wexe_cm1"],
        "B_0_cm1": dvr["B_0_cm1"],
        "diagnostics": {
            **{k: dvr[k] for k in DVR_FIELDS},
            "tail_saturated_knots": int(above.sum()),
            "tail_max_excess_au": float(excess[above].max(initial=0)),
        },
        "Theta_rot_K": dvr["Theta_rot_K"],
        "n_vib_J0": dvr["n_vib_J0"],
        "n_bound_states": dvr["n_bound_states"],
        "virial_ratio_Re": virial_ratio_Re,
        "std298": std298,
        "dvr_levels": dvr["levels"],
        "E_00_au": dvr["E_00"],
        "cs": cs,
    }


def main():
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    _limit_threads()
    n_cpu = min(os.cpu_count() or 4, 8)
    with ProcessPoolExecutor(max_workers=n_cpu, initializer=_limit_threads) as pool:
        _run_pipeline(pool, n_cpu)


def _run_pipeline(pool, n_cpu):
    t_start = time.time()
    print(f"Starting full AQM -> Thermochemistry pipeline using {n_cpu} workers...")

    atom_refs = compute_atomic_references()
    print("Atomic references computed:", {k: round(v["E_H"], 6) for k, v in atom_refs.items()})

    # ------------------------------------------------------------------
    # 1. H2 PES Scans across STO-3G, 6-31G, cc-pVDZ, cc-pVTZ
    # ------------------------------------------------------------------
    R_h2_dense = [
        0.55, 0.65, 0.75, 0.85, 0.95, 1.05, 1.15, 1.25, 1.32, 1.38,
        1.40, 1.42, 1.46, 1.52, 1.60, 1.70, 1.85, 2.00, 2.20, 2.40,
        2.60, 2.80, 3.00, 3.30, 3.60, 4.00, 4.50, 5.00, 6.00, 8.00,
        10.00, 50.00,
    ]
    R_h2_tz = [
        0.60, 0.75, 0.90, 1.05, 1.20, 1.30, 1.38, 1.401, 1.44, 1.52,
        1.65, 1.85, 2.10, 2.40, 2.80, 3.20, 3.80, 4.60, 5.60, 6.00, 7.00,
        8.20, 9.50, 10.00, 11.00, 13.00, 50.00,
    ]

    h2_pes: Dict[str, List[Dict[str, object]]] = {}
    for basis, rgrid in [
        ("sto-3g", R_h2_dense),
        ("6-31g", R_h2_dense),
        ("cc-pvdz", R_h2_dense),
        ("cc-pvtz", R_h2_tz),
    ]:
        t0 = time.time()
        h2_pes[basis] = scan_pes("H2", basis, rgrid, n_frozen=0, max_workers=n_cpu, pool=pool)
        print(f"  H2/{basis:8s}: {len(rgrid)} geometries completed in {time.time() - t0:.1f}s")

    # ------------------------------------------------------------------
    # 2. LiH PES Scans across STO-3G, 6-31G, 6-31G**, cc-pVDZ
    # ------------------------------------------------------------------
    R_lih = [
        1.60, 1.85, 2.10, 2.35, 2.60, 2.80, 2.95, 3.015, 3.10, 3.25,
        3.45, 3.70, 4.00, 4.40, 4.80, 5.30, 5.90, 6.60, 7.50, 8.80,
        10.50, 12.50, 14.00, 16.00, 40.00,
    ]
    lih_pes: Dict[str, List[Dict[str, object]]] = {}
    for basis, n_frz in [
        ("sto-3g", 0),   # Exact all-electron 4e FCI (225 dets)
        ("6-31g", 1),    # Frozen-core valence FCI for full scan (all-electron checked separately!)
        ("6-31g**", 1),
        ("cc-pvdz", 1),
    ]:
        t0 = time.time()
        lih_pes[basis] = scan_pes("LiH", basis, R_lih, n_frozen=n_frz, max_workers=n_cpu, pool=pool)
        print(f"  LiH/{basis:8s} (n_frozen={n_frz}): {len(R_lih)} geometries completed in {time.time() - t0:.1f}s")

    # Explicit all-electron 4e FCI vs frozen-core FCI check for LiH/6-31G at fixed reference and stretched geometries
    ints_lih6_eq = compute_molecular_integrals([(3, [0, 0, 0]), (1, [0, 0, 3.015])], "6-31g", BJSON)
    rhf_lih6_eq = _checked_scf(run_rhf(ints_lih6_eq, 4), "LiH/6-31G Rref")
    fci_lih6_all_eq = run_fci(ints_lih6_eq, rhf_lih6_eq["C"], 2, 2, n_frozen=0)
    fci_lih6_fc_eq = run_fci(ints_lih6_eq, rhf_lih6_eq["C"], 2, 2, n_frozen=1)

    ints_lih6_inf = compute_molecular_integrals([(3, [0, 0, 0]), (1, [0, 0, 40.0])], "6-31g", BJSON)
    rhf_lih6_inf = _checked_scf(run_rhf(ints_lih6_inf, 4), "LiH/6-31G R=40")
    fci_lih6_all_inf = run_fci(ints_lih6_inf, rhf_lih6_inf["C"], 2, 2, n_frozen=0)
    fci_lih6_fc_inf = run_fci(ints_lih6_inf, rhf_lih6_inf["C"], 2, 2, n_frozen=1)

    core_corr_check = {
        "Rref_bohr": 3.015, "R_dissociation_bohr": 40.0,
        "E_eq_all": float(fci_lih6_all_eq["E_tot"]),
        "E_eq_fc": float(fci_lih6_fc_eq["E_tot"]),
        "E_inf_all": float(fci_lih6_all_inf["E_tot"]),
        "E_inf_fc": float(fci_lih6_fc_inf["E_tot"]),
        "binding_energy_at_Rref_all_kJmol": float((fci_lih6_all_inf["E_tot"] - fci_lih6_all_eq["E_tot"]) * HARTREE_TO_KJMOL),
        "binding_energy_at_Rref_fc_kJmol": float((fci_lih6_fc_inf["E_tot"] - fci_lih6_fc_eq["E_tot"]) * HARTREE_TO_KJMOL),
        "core_diff_at_Rref_kJmol": float(
            ((fci_lih6_all_inf["E_tot"] - fci_lih6_all_eq["E_tot"])
             - (fci_lih6_fc_inf["E_tot"] - fci_lih6_fc_eq["E_tot"])) * HARTREE_TO_KJMOL
        ),
    }
    # Compatibility aliases for the existing manuscript reader.
    core_corr_check.update(De_all_kJmol=core_corr_check["binding_energy_at_Rref_all_kJmol"],
                           De_fc_kJmol=core_corr_check["binding_energy_at_Rref_fc_kJmol"],
                           core_diff_De_kJmol=core_corr_check["core_diff_at_Rref_kJmol"])
    print("  LiH/6-31G core correction at 3.015 bohr:", round(core_corr_check["core_diff_at_Rref_kJmol"], 4), "kJ/mol")

    # ------------------------------------------------------------------
    # 3. Nuclear DVR & Thermochemistry across Basis Sets and Methods
    # ------------------------------------------------------------------
    mu_h2 = reduced_mass_au(MASS_H1, MASS_H1)
    mu_lih = reduced_mass_au(MASS_LI7, MASS_H1)
    mass_h2 = 2.0 * MASS_H1
    mass_lih = MASS_LI7 + MASS_H1

    summary_rows = []
    detailed_thermo: Dict[str, Dict[str, object]] = {}

    for basis in ["sto-3g", "6-31g", "cc-pvdz", "cc-pvtz"]:
        rows = h2_pes[basis]
        e_inf_fci = rows[-1]["E_fci"]  # R=50 Bohr finite-distance reference
        e_inf_uhf = rows[-1]["E_uhf"]
        # RHF dissociation limit: compute both against true 2*E(H) (physical!) and RHF(50) (erroneous)
        e_2H = 2.0 * atom_refs[basis]["E_H"]

        for method, e_asymp in [("fci", e_inf_fci), ("uhf", e_inf_uhf), ("rhf", e_2H)]:
            # Note: for RHF at large R, E_rhf goes ABOVE 2*E(H), so for DVR on RHF we only
            # evaluate harmonic well properties + D_e = 2E(H) - E_min(RHF); DVR uses FCI/UHF bound wells
            if method == "rhf":
                R_a = np.array([r["R"] for r in rows if r["R"] <= 4.0])
                E_a = np.array([r["E_rhf"] for r in rows if r["R"] <= 4.0])
                _, cs_r, R_e, E_min, k_e = build_pes_interpolator(R_a, E_a, rows[-1]["E_rhf"])
                omega_h = math.sqrt(k_e / mu_h2) * HARTREE_TO_CM1
                zpe_h = 0.5 * math.sqrt(k_e / mu_h2) * HARTREE_TO_KJMOL
                De_phys = (e_2H - E_min) * HARTREE_TO_KJMOL
                De_raw = (rows[-1]["E_rhf"] - E_min) * HARTREE_TO_KJMOL
                summary_rows.append({
                    "molecule": "H2", "basis": basis, "method": "RHF", "method_label": "AE-RHF", "mass_convention": MASS_CONVENTION,
                    "R_e_ang": R_e * BOHR_ANG, "omega_e_cm1": omega_h, "nu_01_cm1": math.nan,
                    "D_e_kJmol": De_phys, "D_e_raw_RHF_kJmol": De_raw,
                    "ZPE_kJmol": zpe_h, "D_0_kJmol": De_phys - zpe_h,
                    "dH_298_kJmol": math.nan, "S_298_JmolK": math.nan, "Cp_298_JmolK": math.nan,
                    "virial_ratio_Re": math.nan,
                })
                continue

            res = analyze_pes_thermochem("H2", basis, method, rows, e_asymp, mu_h2, mass_h2, is_h2=True)
            key = f"H2_{basis}_{method}"
            detailed_thermo[key] = res
            s298 = res["std298"]
            summary_rows.append({
                "molecule": "H2", "basis": basis, "method": method.upper(),
                "R_e_ang": res["R_e_ang"],
                "omega_e_cm1": res["omega_harm_cm1"],
                "we_anharm_cm1": res["we_anharm_cm1"],
                "wexe_cm1": res["wexe_cm1"],
                "nu_01_cm1": res["nu_01_cm1"],
                "B_0_cm1": res["B_0_cm1"],
                "method_label": rows[0]["fci_label"] if method == "fci" else "AE-UHF",
                **res["diagnostics"],
                "D_e_kJmol": res["D_e_kJmol"],
                "ZPE_kJmol": s298["ZPE_kJmol"],
                "ZPE_harm_kJmol": res["zpe_harm_kJmol"],
                "D_0_kJmol": s298["D_0_kJmol"],
                "D_0_eV": s298["D_0_eV"],
                "dH_298_kJmol": s298["dH_diss_298_eq_kJmol"],
                "dH_298_norm_kJmol": s298["dH_diss_298_norm_kJmol"],
                **{key: value for key, value in s298.items() if "_from_" in key},
                "S_298_JmolK": s298["S_298_eq_JmolK"],
                "S_298_norm_JmolK": s298["S_298_norm_JmolK"],
                "S_298_dist_JmolK": s298["S_298_dist_JmolK"],
                "Cp_298_JmolK": s298["Cp_298_eq_JmolK"],
                "Cp_298_norm_JmolK": s298["Cp_298_norm_JmolK"],
                "virial_ratio_Re": res["virial_ratio_Re"],
                "n_vib_J0": res["n_vib_J0"],
                "n_bound_states": res["n_bound_states"],
            })

    for basis in ["sto-3g", "6-31g", "6-31g**", "cc-pvdz"]:
        rows = lih_pes[basis]
        e_inf_fci = rows[-1]["E_fci"]
        e_inf_uhf = rows[-1]["E_uhf"]
        e_atoms_uhf = atom_refs[basis]["E_Li_UHF"] + atom_refs[basis]["E_H"]

        # RHF summary
        R_a = np.array([r["R"] for r in rows if r["R"] <= 6.0])
        E_a = np.array([r["E_rhf"] for r in rows if r["R"] <= 6.0])
        _, _, R_e, E_min, k_e = build_pes_interpolator(R_a, E_a, rows[-1]["E_rhf"])
        omega_h = math.sqrt(k_e / mu_lih) * HARTREE_TO_CM1
        zpe_h = 0.5 * math.sqrt(k_e / mu_lih) * HARTREE_TO_KJMOL
        De_phys = (e_atoms_uhf - E_min) * HARTREE_TO_KJMOL
        De_raw = (rows[-1]["E_rhf"] - E_min) * HARTREE_TO_KJMOL
        summary_rows.append({
            "molecule": "LiH", "basis": basis, "method": "RHF", "method_label": "AE-RHF", "mass_convention": MASS_CONVENTION,
            "R_e_ang": R_e * BOHR_ANG, "omega_e_cm1": omega_h, "nu_01_cm1": math.nan,
            "D_e_kJmol": De_phys, "D_e_raw_RHF_kJmol": De_raw,
            "ZPE_kJmol": zpe_h, "D_0_kJmol": De_phys - zpe_h,
            "dH_298_kJmol": math.nan, "S_298_JmolK": math.nan, "Cp_298_JmolK": math.nan,
            "virial_ratio_Re": math.nan,
        })

        for method, e_asymp in [("fci", e_inf_fci), ("uhf", e_inf_uhf)]:
            res = analyze_pes_thermochem("LiH", basis, method, rows, e_asymp, mu_lih, mass_lih, is_h2=False)
            key = f"LiH_{basis}_{method}"
            detailed_thermo[key] = res
            s298 = res["std298"]
            summary_rows.append({
                "molecule": "LiH", "basis": basis, "method": method.upper(),
                "R_e_ang": res["R_e_ang"],
                "omega_e_cm1": res["omega_harm_cm1"],
                "we_anharm_cm1": res["we_anharm_cm1"],
                "wexe_cm1": res["wexe_cm1"],
                "nu_01_cm1": res["nu_01_cm1"],
                "B_0_cm1": res["B_0_cm1"],
                "method_label": rows[0]["fci_label"] if method == "fci" else "AE-UHF",
                **res["diagnostics"],
                "D_e_kJmol": res["D_e_kJmol"],
                "ZPE_kJmol": s298["ZPE_kJmol"],
                "ZPE_harm_kJmol": res["zpe_harm_kJmol"],
                "D_0_kJmol": s298["D_0_kJmol"],
                "D_0_eV": s298["D_0_eV"],
                "dH_298_kJmol": s298["dH_diss_298_kJmol"],
                "S_298_JmolK": s298["S_298_JmolK"],
                "Cp_298_JmolK": s298["Cp_298_JmolK"],
                "virial_ratio_Re": res["virial_ratio_Re"],
                "n_vib_J0": res["n_vib_J0"],
                "n_bound_states": res["n_bound_states"],
            })

    # ------------------------------------------------------------------
    # 4. Temperature-Dependent Quantum Thermochemistry Curves (5 K .. 2500 K)
    # ------------------------------------------------------------------
    T_grid = np.unique(np.concatenate([
        T_EVAL,
        np.linspace(5.0, 40.0, 36),
        np.linspace(42.0, 400.0, 180),
        np.linspace(410.0, 2500.0, 105),
    ]))
    h2_best = detailed_thermo["H2_cc-pvtz_fci"]
    h2_temp = compute_h2_spin_isomer_thermochem(h2_best["dvr_levels"], h2_best["E_00_au"], T_grid)

    lih_best = detailed_thermo["LiH_cc-pvdz_fci"]
    lih_temp = compute_heteronuclear_thermochem(lih_best["dvr_levels"], lih_best["E_00_au"], T_grid)

    rrho_compare = _rrho_comparison(h2_best, lih_best)

    # ------------------------------------------------------------------
    # 5. Numerical verification and experimental comparisons
    # ------------------------------------------------------------------
    verif: Dict[str, object] = {}

    # Check 1: Szabo & Ostlund H2/STO-3G R=1.4 Bohr
    r14 = [r for r in h2_pes["sto-3g"] if abs(r["R"] - 1.40) < 1e-6][0]
    verif["szabo_ostlund_H2_STO3G_R14"] = {
        "E_rhf": r14["E_rhf"], "ref_rhf": -1.1167143, "err_rhf": abs(r14["E_rhf"] - (-1.1167143)),
        "E_fci": r14["E_fci"], "ref_fci": -1.1372759438, "err_fci": abs(r14["E_fci"] - (-1.1372759438)),
        "E_H": atom_refs["sto-3g"]["E_H"], "ref_H": -0.4665819,
        "PASS": (abs(r14["E_rhf"] + 1.1167143) < 1e-6
                 and abs(r14["E_fci"] + 1.1372759438) < 1e-9
                 and abs(atom_refs["sto-3g"]["E_H"] + 0.4665819) < 1e-7),
    }

    # Check 2: Closed-form analytical RHF dissociation limit at R=50 Bohr (H2/STO-3G)
    ints50 = compute_molecular_integrals([(1, [0, 0, 0]), (1, [0, 0, 50.0])], "sto-3g", BJSON)
    j11 = float(ints50["eri"][0, 0, 0, 0])
    j12 = float(ints50["eri"][0, 0, 1, 1])
    r50 = h2_pes["sto-3g"][-1]
    e2h = 2.0 * atom_refs["sto-3g"]["E_H"]
    rhf_err_num = r50["E_rhf"] - e2h
    rhf_err_ana = 0.5 * (j11 - j12)
    verif["analytic_RHF_dissociation_H2_STO3G"] = {
        "numerical_RHF_minus_2EH_au": rhf_err_num,
        "analytic_half_J11_minus_J12_au": rhf_err_ana,
        "abs_diff_au": abs(rhf_err_num - rhf_err_ana),
        "RHF_error_kJmol": rhf_err_num * HARTREE_TO_KJMOL,
        "FCI_size_consistency_err_au": abs(r50["E_fci"] - e2h),
        "PASS": abs(rhf_err_num - rhf_err_ana) < 1e-9 and abs(r50["E_fci"] - e2h) < 1e-9,
    }

    # Only compare nested spaces for the variational pass/fail criterion.
    counts = dict(ae=0, fc=0, descriptive=0, mp2=0, total=0)
    brackets = {}
    cf_points = {}
    for mol_name, pes_dict in [("H2", h2_pes), ("LiH", lih_pes)]:
        for bas, rows in pes_dict.items():
            key = f"{mol_name}_{bas}"
            onset = next((i for i, row in enumerate(rows) if row["S2_uhf"] > 1e-3), None)
            cf_points[key] = None if onset is None else rows[onset]["R"]
            brackets[key] = [rows[onset-1]["R"] if onset else None, cf_points[key]]
            for row in rows:
                frozen = bool(row["n_frozen"])
                checks = variational_checks(row, frozen)
                counts["total"] += 1
                counts["ae"] += not checks["uhf_le_rhf"]
                counts["fc" if frozen else "ae"] += not checks["fci_le_nested_reference"]
                counts["descriptive"] += checks["fc_above_ae_uhf"]
                counts["mp2"] += checks["mp2_below_fci"]
    verif["variational_principle_all_geoms"] = {
        "tolerance_au": VAR_TOL,
        "total_geometries_checked": counts["total"],
        "all_electron_variational_violations": counts["ae"],
        "fc_fci_above_same_core_rhf": counts["fc"],
        "descriptive_fc_fci_above_ae_uhf": counts["descriptive"],
        "mp2_below_fci_nonvariational_points": counts["mp2"],
        "PASS": counts["ae"] == counts["fc"] == 0,
    }

    verif["coulson_fischer_onset_bohr"] = cf_points
    verif["coulson_fischer_brackets_bohr"] = brackets
    lo, hi = brackets["H2_sto-3g"]
    if lo is None or hi is None:
        raise RuntimeError("Missing H2/STO-3G stability bracket")
    root = brentq(_cf_stability, lo, hi, xtol=1e-12)
    stability = _cf_stability(root)
    verif["coulson_fischer_stability_H2_STO3G"] = {
        "root_bohr": root, "stability_residual_au": abs(stability),
        "grid_S2_threshold": 1e-3,
        "PASS": abs(stability) < 1e-10 and all(None not in pair for pair in brackets.values()),
    }

    # Check 5: Molecular Virial Theorem along PES: 2<T> + <V> + R*(dE/dR) = 0
    virial_checks = {}
    for basis in ["sto-3g", "cc-pvdz", "cc-pvtz"]:
        rows = [r for r in h2_pes[basis] if r["R"] <= 8.0]
        R_v = np.array([r["R"] for r in rows])
        T_v = np.array([r["T_fci"] for r in rows])
        V_v = np.array([r["V_fci"] for r in rows])
        dEdR = detailed_thermo[f"H2_{basis}_fci"]["cs"](R_v, 1)
        vir_res = 2.0 * T_v + V_v + R_v * dEdR
        data = detailed_thermo[f"H2_{basis}_fci"]
        direct = {label: _virial_fd(pool, basis, R, data["cs"])
                  for label, R in [("equilibrium", data["R_e_bohr"]), ("stretched", 4.0)]}
        virial_checks[f"H2_{basis}"] = {
            "direct_finite_difference": direct,
            "virial_ratio_Re": float(detailed_thermo[f"H2_{basis}_fci"]["virial_ratio_Re"]),
            "rms_virial_residual_au": float(np.sqrt(np.mean(vir_res ** 2))),
            "R": R_v.tolist(),
            "residual": vir_res.tolist(),
            "neg_V_over_T": (-V_v / T_v).tolist(),
        }
    verif["virial_theorem"] = virial_checks
    verif["virial_derivative_convergence"] = {
        "PASS": all(point["step_difference"] < 1e-5 for check in virial_checks.values()
                    for point in check["direct_finite_difference"].values())
    }
    verif["dvr_cutoffs"] = {
        "PASS": all(r["diagnostics"]["rotational_cutoff_converged"]
                    and r["diagnostics"]["max_tail_probability"] <= r["diagnostics"]["tail_tolerance"]
                    for r in detailed_thermo.values())
    }

    # Check 6: Thermodynamic Limiting Cases (Third Law, Residual Entropy, High-T Equipartition, sigma=2)
    T_low_high = np.array([2.0, 5.0, 298.15, 600.0, 1000.0, 2000.0])
    h2_lim = compute_h2_spin_isomer_thermochem(h2_best["dvr_levels"], h2_best["E_00_au"], T_low_high)
    # Peak of para-H2 rotational heat capacity hump
    idx_para_peak = int(np.argmax(h2_temp["para"]["CV_int_JmolK"][:210]))
    T_para_peak = float(T_grid[idx_para_peak])
    CV_para_peak = float(h2_temp["para"]["CV_int_JmolK"][idx_para_peak])
    # Peak of equilibrium-H2 low-T anomaly
    idx_eq_peak = int(np.argmax(h2_temp["equilibrium"]["CV_int_JmolK"][:100]))
    T_eq_peak = float(T_grid[idx_eq_peak])
    CV_eq_peak = float(h2_temp["equilibrium"]["CV_int_JmolK"][idx_eq_peak])

    S_resid_normal_num = float(h2_lim["normal"]["S_int_practical_JmolK"][0])
    S_resid_normal_ana = 0.75 * R_GAS * math.log(3.0)
    S_sigma_diff_298 = float(
        h2_lim["distinguishable"]["S_int_practical_JmolK"][2]
        - h2_lim["equilibrium"]["S_int_practical_JmolK"][2]
    )
    S_sigma_diff_1000 = float(
        h2_lim["distinguishable"]["S_int_practical_JmolK"][4]
        - h2_lim["equilibrium"]["S_int_practical_JmolK"][4]
    )
    R_ln2 = R_GAS * math.log(2.0)

    verif["thermodynamic_limits"] = {
        "third_law_S_eq_total_at_2K": float(h2_lim["equilibrium"]["S_int_total_JmolK"][0]),
        "normal_H2_residual_entropy_2K_JmolK": S_resid_normal_num,
        "analytic_3_4_R_ln3_JmolK": S_resid_normal_ana,
        "residual_entropy_abs_err": abs(S_resid_normal_num - S_resid_normal_ana),
        "sigma2_entropy_diff_298K_JmolK": S_sigma_diff_298,
        "sigma2_entropy_diff_1000K_JmolK": S_sigma_diff_1000,
        "analytic_R_ln2_JmolK": R_ln2,
        "x_ortho_at_2K": float(h2_lim["x_ortho_eq"][0]),
        "x_ortho_at_298K": float(h2_lim["x_ortho_eq"][2]),
        "x_ortho_at_1000K": float(h2_lim["x_ortho_eq"][4]),
        "CV_rot_at_600K_over_R": float(h2_lim["equilibrium"]["CV_int_JmolK"][3] / R_GAS),
        "para_H2_CV_peak_T_K": T_para_peak,
        "para_H2_CV_peak_over_R": CV_para_peak / R_GAS,
        "eq_H2_anomaly_peak_T_K": T_eq_peak,
        "eq_H2_anomaly_peak_over_R": CV_eq_peak / R_GAS,
        "PASS": bool(
            abs(h2_lim["equilibrium"]["S_int_total_JmolK"][0]) < 1e-6
            and abs(S_resid_normal_num - S_resid_normal_ana) < 1e-4
            and abs(S_sigma_diff_1000 - R_ln2) < 1e-4
            and abs(h2_lim["x_ortho_eq"][4] - 0.75) < 1e-4
        ),
    }

    all_rows = [r for scans in (h2_pes, lih_pes) for rows in scans.values() for r in rows]
    verif["scf_convergence"] = {
        "max_rhf_commutator_norm": max(r["rhf_commutator_norm"] for r in all_rows),
        "max_uhf_err_norm": max(r["uhf_err_norm"] for r in all_rows),
        "rejected_uhf_candidates": sum(not ok for r in all_rows
                                       for ok in r["uhf_candidate_converged"].values()),
        "PASS": all(r["rhf_converged"] and r["uhf_converged"] for r in all_rows),
    }
    verif["matched_temperatures"] = {
        "PASS": all(row["T_K"] == T and math.isclose(row["anharmonic_DVR_CV_int"], cv[T_grid == T].item(),
                                                      rel_tol=1e-12, abs_tol=1e-12)
                    for mol, cv in (("H2", h2_temp["equilibrium"]["CV_int_JmolK"]),
                                    ("LiH", lih_temp["CV_int_JmolK"]))
                    for T, row in zip(T_EVAL, rrho_compare[mol]))
    }
    # JANAF gas-phase formation cycles, kept separate from spectroscopic data.
    formation = {"H(g)": 217.999, "Li(g)": 159.300, "H2(g)": 0.0, "LiH(g)": 140.624}
    h2_dh = 2 * formation["H(g)"] - formation["H2(g)"]
    lih_dh = formation["Li(g)"] + formation["H(g)"] - formation["LiH(g)"]
    janaf_thermochemistry = {
        "H2": {"dH_298_kJmol": round(h2_dh, 3), "S_298_JmolK": 130.68, "Cp_298_JmolK": 28.84},
        "LiH": {"dH_298_kJmol": round(lih_dh, 3),
                "S_298_JmolK": 170.91, "Cp_298_JmolK": 29.73},
    }
    spectroscopic_references = {
        "H2": {
            "R_e_ang": 0.74144,
            "omega_e_cm1": 4401.21,
            "wexe_cm1": 121.34,
            "nu_01_cm1": 4161.17,
            "B_0_cm1": 59.33,
            "D_e_kJmol": 458.13,
            "ZPE_kJmol": 26.06,
            "D_0_kJmol": 432.07,
        },
        "LiH": {
            "R_e_ang": 1.5957,
            "omega_e_cm1": 1405.65,
            "wexe_cm1": 23.20,
            "nu_01_cm1": 1359.71,
            "B_0_cm1": 7.427,
            "D_e_kJmol": 242.68,   # 2.5152 eV (Stwalley & Zemke, JPCRD 1993)
            "ZPE_kJmol": 8.33,     # 696.4 cm^-1
            "D_0_kJmol": 234.35,   # 2.4288 eV (Stwalley & Zemke, JPCRD 1993)
        },
    }

    nist_ref = {mol: {**spectroscopic_references[mol], **janaf_thermochemistry[mol]}
                for mol in spectroscopic_references}
    _require_verifications(verif)
    full_payload = {
        "metadata": {
            "python_version": platform.python_version(), "numpy_version": np.__version__,
            "scipy_version": scipy.__version__, "mass_convention": MASS_CONVENTION,
            "basis_sets_sha256": hashlib.sha256(Path(BJSON).read_bytes()).hexdigest(),
            "fci_methods": {f"{mol}_{bas}": rows[0]["fci_label"]
                            for mol, scans in [("H2", h2_pes), ("LiH", lih_pes)]
                            for bas, rows in scans.items()},
            "spectroscopic_sources": {"H2": "Huber-Herzberg", "LiH": "Stwalley-Zemke"},
            "janaf_formation_298_kJmol": formation,
            "rotational_fit": "v=0, J=0..3, B*x - D*x^2, x=J(J+1)",
            "dunham_fit": "J=0, v=0..2 (three-level estimate)",
        },
        "janaf_thermochemistry": janaf_thermochemistry,
        "spectroscopic_references": spectroscopic_references,
        "atom_refs": atom_refs,
        "core_corr_check": core_corr_check,
        "h2_pes": h2_pes,
        "lih_pes": lih_pes,
        "summary_table": summary_rows,
        "rrho_compare": rrho_compare,
        "verifications": verif,
        "nist_ref": nist_ref,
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
        },
    }
    with open(RESULTS_DIR / "all_results.json", "w", encoding="utf-8") as f:
        json.dump(_json_safe(full_payload), f, indent=2, allow_nan=False)

    # Save clean CSV summary table
    csv_cols = [
        "molecule", "basis", "method", "method_label", "R_e_ang", "omega_e_cm1",
        "nu_01_cm1", "we_anharm_cm1", "wexe_cm1", "B_0_cm1", *DVR_FIELDS,
        "tail_saturated_knots", "tail_max_excess_au",
        "D_e_kJmol", "D_e_raw_RHF_kJmol", "ZPE_kJmol", "ZPE_harm_kJmol",
        "D_0_kJmol", "D_0_eV", "D0_from_E00_kJmol", "D0_from_normal_0K_kJmol",
        "U_normal_from_E00_kJmol", "U_normal_from_normal_0K_kJmol",
        "dH_298_kJmol", "dH_298_norm_kJmol", "S_298_JmolK", "S_298_norm_JmolK",
        "S_298_dist_JmolK", "Cp_298_JmolK", "Cp_298_norm_JmolK", "virial_ratio_Re",
        "n_vib_J0", "n_bound_states",
    ]
    with open(RESULTS_DIR / "thermochemistry_summary.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=csv_cols)
        w.writeheader()
        for row in summary_rows:
            w.writerow(_json_safe(row))

    print("\n================ VERIFICATION SUMMARY ================")
    for k, v in verif.items():
        if isinstance(v, dict) and "PASS" in v:
            print(f"  [{ 'PASS' if v['PASS'] else 'FAIL' }] {k}")
    print("\nKey Best-Basis FCI vs NIST Experimental Benchmarks:")
    for mol, bas in [("H2", "cc-pvtz"), ("LiH", "cc-pvdz")]:
        row = [r for r in summary_rows if r["molecule"] == mol and r["basis"] == bas and r["method"] == "FCI"][0]
        ref = nist_ref[mol]
        print(f"  {mol} ({bas} {row['method_label']} vs NIST):")
        print(f"    R_e     = {row['R_e_ang']:.4f} A   (NIST {ref['R_e_ang']:.4f} A)")
        print(f"    nu_01   = {row['nu_01_cm1']:.1f} cm-1 (NIST {ref['nu_01_cm1']:.1f} cm-1)")
        print(f"    D_e     = {row['D_e_kJmol']:.2f} kJ/mol (NIST {ref['D_e_kJmol']:.2f})")
        print(f"    ZPE     = {row['ZPE_kJmol']:.2f} kJ/mol (NIST {ref['ZPE_kJmol']:.2f})")
        print(f"    D_0     = {row['D_0_kJmol']:.2f} kJ/mol (NIST {ref['D_0_kJmol']:.2f})")
        print(f"    dH_298  = {row['dH_298_kJmol']:.3f} kJ/mol (JANAF {ref['dH_298_kJmol']:.3f})")
        print(f"    S_298   = {row['S_298_JmolK']:.2f} J/molK (NIST {ref['S_298_JmolK']:.2f})")
        print(f"    Cp_298  = {row['Cp_298_JmolK']:.2f} J/molK (NIST {ref['Cp_298_JmolK']:.2f})")
    print(f"\nTotal runtime: {time.time() - t_start:.1f}s. Saved to {RESULTS_DIR}")


if __name__ == "__main__":
    main()
