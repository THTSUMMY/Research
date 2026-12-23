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
import json
import math
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from integrals import compute_molecular_integrals
from electronic_structure import run_rhf, run_uhf, run_mp2, run_fci
from nuclear_thermochem import (
    BOHR_ANG,
    HARTREE_TO_CM1,
    HARTREE_TO_EV,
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
RESULTS_DIR.mkdir(parents=True, exist_ok=True)


def _eval_single_point(args: Tuple[str, str, float, int]) -> Dict[str, float]:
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
    rhf = run_rhf(ints, n_elec)
    # Try RHF-initialized HOMO-LUMO rotation AND Superposition of Atomic Densities (SAD)
    # with antiferromagnetic radical alignment ((1,0)+(0,1) for H2; (2,1)+(0,1) for LiH).
    sad_cfg = ((1, 0), (0, 1)) if mol == "H2" else ((2, 1), (0, 1))
    uhf_best = run_uhf(ints, na, nb, mix_homo_lumo=0.0, C_init=rhf["C"])
    for kwargs in (
        {"mix_homo_lumo": 0.45, "C_init": rhf["C"]},
        {"sad_occ": sad_cfg},
        {"staggered_field": 0.15},
    ):
        u_try = run_uhf(ints, na, nb, **kwargs)
        if u_try["converged"] and u_try["E_tot"] < uhf_best["E_tot"] - 1e-10:
            uhf_best = u_try
    if not uhf_best["converged"] or uhf_best["E_tot"] > rhf["E_tot"] + 1e-8:
        uhf_best = run_uhf(ints, na, nb, mix_homo_lumo=0.0, C_init=rhf["C"])
    mp2 = run_mp2(ints, rhf, n_elec, n_frozen=n_frozen)
    fci = run_fci(ints, rhf["C"], na, nb, n_frozen=n_frozen)

    return {
        "R": R,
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
) -> List[Dict[str, float]]:
    tasks = [(mol, basis, float(r), n_frozen) for r in R_list]
    if len(tasks) > 4 and max_workers > 1:
        with ProcessPoolExecutor(max_workers=max_workers) as ex:
            rows = list(ex.map(_eval_single_point, tasks))
    else:
        rows = [_eval_single_point(t) for t in tasks]
    rows.sort(key=lambda d: d["R"])
    return rows


def compute_atomic_references() -> Dict[str, Dict[str, float]]:
    """Compute exact atomic energies for H and Li across all basis sets."""
    refs: Dict[str, Dict[str, float]] = {}
    for basis in ["sto-3g", "6-31g", "6-31g**", "cc-pvdz", "cc-pvtz"]:
        ints_h = compute_molecular_integrals([(1, [0.0, 0.0, 0.0])], basis, BJSON)
        h_u = run_uhf(ints_h, 1, 0)
        entry = {"E_H": float(h_u["E_tot"])}
        if basis != "cc-pvtz":
            ints_li = compute_molecular_integrals([(3, [0.0, 0.0, 0.0])], basis, BJSON)
            li_u = run_uhf(ints_li, 2, 1)
            entry["E_Li_UHF"] = float(li_u["E_tot"])
        refs[basis] = entry
    return refs


def analyze_pes_thermochem(
    mol: str,
    basis: str,
    method: str,
    rows: List[Dict[str, float]],
    E_asymp: float,
    mu_au: float,
    mass_da: float,
    is_h2: bool,
) -> Dict[str, object]:
    """Fit PES, solve exact nuclear DVR, and compute 298.15 K thermochemistry."""
    R_arr = np.array([r["R"] for r in rows if r["R"] <= 15.0], dtype=np.float64)
    E_arr = np.array([r[f"E_{method}"] for r in rows if r["R"] <= 15.0], dtype=np.float64)

    V_func, cs, R_e, E_min, k_e = build_pes_interpolator(R_arr, E_arr, E_asymp)
    D_e_au = E_asymp - E_min
    omega_harm_au = math.sqrt(max(k_e, 1e-12) / mu_au)
    omega_harm_cm1 = omega_harm_au * HARTREE_TO_CM1
    zpe_harm_kJ = 0.5 * omega_harm_au * HARTREE_TO_KJMOL

    r_lo = 0.35 if is_h2 else 1.2
    r_hi = 11.0 if is_h2 else 14.0
    dvr = solve_rovibrational_dvr(
        V_func, E_asymp, mu_au, R_min=r_lo, R_max=r_hi, n_grid=320, J_max=45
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
        T_arr = np.array([r[f"T_{method}"] for r in rows if r["R"] <= 15.0], dtype=np.float64)
        V_arr = np.array([r[f"V_{method}"] for r in rows if r["R"] <= 15.0], dtype=np.float64)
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
    t_start = time.time()
    n_cpu = min(os.cpu_count() or 4, 8)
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
        1.65, 1.85, 2.10, 2.40, 2.80, 3.20, 3.80, 4.60, 5.60, 7.00,
        10.00, 50.00,
    ]

    h2_pes: Dict[str, List[Dict[str, float]]] = {}
    for basis, rgrid in [
        ("sto-3g", R_h2_dense),
        ("6-31g", R_h2_dense),
        ("cc-pvdz", R_h2_dense),
        ("cc-pvtz", R_h2_tz),
    ]:
        t0 = time.time()
        h2_pes[basis] = scan_pes("H2", basis, rgrid, n_frozen=0, max_workers=n_cpu)
        print(f"  H2/{basis:8s}: {len(rgrid)} geometries completed in {time.time() - t0:.1f}s")

    # ------------------------------------------------------------------
    # 2. LiH PES Scans across STO-3G, 6-31G, 6-31G**, cc-pVDZ
    # ------------------------------------------------------------------
    R_lih = [
        1.60, 1.85, 2.10, 2.35, 2.60, 2.80, 2.95, 3.015, 3.10, 3.25,
        3.45, 3.70, 4.00, 4.40, 4.80, 5.30, 5.90, 6.60, 7.50, 8.80,
        10.50, 12.50, 40.00,
    ]
    lih_pes: Dict[str, List[Dict[str, float]]] = {}
    for basis, n_frz in [
        ("sto-3g", 0),   # Exact all-electron 4e FCI (225 dets)
        ("6-31g", 1),    # Frozen-core valence FCI for full scan (all-electron checked separately!)
        ("6-31g**", 1),
        ("cc-pvdz", 1),
    ]:
        t0 = time.time()
        lih_pes[basis] = scan_pes("LiH", basis, R_lih, n_frozen=n_frz, max_workers=n_cpu)
        print(f"  LiH/{basis:8s} (n_frozen={n_frz}): {len(R_lih)} geometries completed in {time.time() - t0:.1f}s")

    # Explicit all-electron 4e FCI vs frozen-core FCI check for LiH/6-31G at equilibrium & dissociation
    ints_lih6_eq = compute_molecular_integrals([(3, [0, 0, 0]), (1, [0, 0, 3.015])], "6-31g", BJSON)
    rhf_lih6_eq = run_rhf(ints_lih6_eq, 4)
    fci_lih6_all_eq = run_fci(ints_lih6_eq, rhf_lih6_eq["C"], 2, 2, n_frozen=0)
    fci_lih6_fc_eq = run_fci(ints_lih6_eq, rhf_lih6_eq["C"], 2, 2, n_frozen=1)

    ints_lih6_inf = compute_molecular_integrals([(3, [0, 0, 0]), (1, [0, 0, 40.0])], "6-31g", BJSON)
    rhf_lih6_inf = run_rhf(ints_lih6_inf, 4)
    fci_lih6_all_inf = run_fci(ints_lih6_inf, rhf_lih6_inf["C"], 2, 2, n_frozen=0)
    fci_lih6_fc_inf = run_fci(ints_lih6_inf, rhf_lih6_inf["C"], 2, 2, n_frozen=1)

    core_corr_check = {
        "E_eq_all": float(fci_lih6_all_eq["E_tot"]),
        "E_eq_fc": float(fci_lih6_fc_eq["E_tot"]),
        "E_inf_all": float(fci_lih6_all_inf["E_tot"]),
        "E_inf_fc": float(fci_lih6_fc_inf["E_tot"]),
        "De_all_kJmol": float((fci_lih6_all_inf["E_tot"] - fci_lih6_all_eq["E_tot"]) * HARTREE_TO_KJMOL),
        "De_fc_kJmol": float((fci_lih6_fc_inf["E_tot"] - fci_lih6_fc_eq["E_tot"]) * HARTREE_TO_KJMOL),
        "core_diff_De_kJmol": float(
            ((fci_lih6_all_inf["E_tot"] - fci_lih6_all_eq["E_tot"])
             - (fci_lih6_fc_inf["E_tot"] - fci_lih6_fc_eq["E_tot"])) * HARTREE_TO_KJMOL
        ),
    }
    print("  LiH/6-31G core-correlation impact on De:", round(core_corr_check["core_diff_De_kJmol"], 4), "kJ/mol")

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
        e_inf_fci = rows[-1]["E_fci"]  # R=50 Bohr exact dissociation limit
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
                    "molecule": "H2", "basis": basis, "method": "RHF",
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
                "D_e_kJmol": res["D_e_kJmol"],
                "ZPE_kJmol": s298["ZPE_kJmol"],
                "ZPE_harm_kJmol": res["zpe_harm_kJmol"],
                "D_0_kJmol": s298["D_0_kJmol"],
                "D_0_eV": s298["D_0_eV"],
                "dH_298_kJmol": s298["dH_diss_298_eq_kJmol"],
                "dH_298_norm_kJmol": s298["dH_diss_298_norm_kJmol"],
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
            "molecule": "LiH", "basis": basis, "method": "RHF",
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
    T_grid = np.concatenate([
        np.linspace(5.0, 40.0, 36),
        np.linspace(42.0, 400.0, 180),
        np.linspace(410.0, 2500.0, 105),
    ])
    h2_best = detailed_thermo["H2_cc-pvtz_fci"]
    h2_temp = compute_h2_spin_isomer_thermochem(h2_best["dvr_levels"], h2_best["E_00_au"], T_grid)

    lih_best = detailed_thermo["LiH_cc-pvdz_fci"]
    lih_temp = compute_heteronuclear_thermochem(lih_best["dvr_levels"], lih_best["E_00_au"], T_grid)

    # RRHO analytical comparison at T = 298.15 K and 2000 K for H2/cc-pVTZ and LiH/cc-pVDZ
    def rrho_cv_int(T: float, we_cm1: float) -> float:
        # Classical rigid rotor (R) + quantum harmonic oscillator
        theta_v = (we_cm1 * 100.0 * 2.99792458e8 * 6.62607015e-34) / 1.380649e-23
        x = theta_v / T
        cv_vib = R_GAS * (x * x * math.exp(x) / ((math.exp(x) - 1.0) ** 2)) if x < 500 else 0.0
        return R_GAS + cv_vib

    rrho_compare = {
        "H2_298_exact_CV_int": float(h2_temp["equilibrium"]["CV_int_JmolK"][np.argmin(np.abs(T_grid - 298.15))]),
        "H2_298_RRHO_CV_int": rrho_cv_int(298.15, h2_best["omega_harm_cm1"]),
        "H2_2000_exact_CV_int": float(h2_temp["equilibrium"]["CV_int_JmolK"][np.argmin(np.abs(T_grid - 2000.0))]),
        "H2_2000_RRHO_CV_int": rrho_cv_int(2000.0, h2_best["omega_harm_cm1"]),
        "LiH_298_exact_CV_int": float(lih_temp["CV_int_JmolK"][np.argmin(np.abs(T_grid - 298.15))]),
        "LiH_298_RRHO_CV_int": rrho_cv_int(298.15, lih_best["omega_harm_cm1"]),
        "LiH_2000_exact_CV_int": float(lih_temp["CV_int_JmolK"][np.argmin(np.abs(T_grid - 2000.0))]),
        "LiH_2000_RRHO_CV_int": rrho_cv_int(2000.0, lih_best["omega_harm_cm1"]),
    }

    # ------------------------------------------------------------------
    # 5. Automated "Studying with AI" Verification Checks
    # ------------------------------------------------------------------
    verif: Dict[str, object] = {}

    # Check 1: Szabo & Ostlund H2/STO-3G R=1.4 Bohr
    r14 = [r for r in h2_pes["sto-3g"] if abs(r["R"] - 1.40) < 1e-6][0]
    verif["szabo_ostlund_H2_STO3G_R14"] = {
        "E_rhf": r14["E_rhf"], "ref_rhf": -1.1167143, "err_rhf": abs(r14["E_rhf"] - (-1.1167143)),
        "E_fci": r14["E_fci"], "ref_fci": -1.1372759, "err_fci": abs(r14["E_fci"] - (-1.1372759)),
        "E_H": atom_refs["sto-3g"]["E_H"], "ref_H": -0.4665819,
        "PASS": bool(abs(r14["E_rhf"] - (-1.1167143)) < 1e-6),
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

    # Check 3: Variational inequalities across ALL geometries and basis sets
    # Note: compare all-electron FCI vs all-electron UHF/RHF strictly; for frozen-core LiH,
    # also note the tiny ~0.1-0.2 mHa Li 1s core spin-polarization in UHF at large R.
    var_violations_all_elec = 0
    var_violations_fc_core_pol = 0
    total_geoms = 0
    mp2_nonvar_count = 0
    for mol_name, pes_dict in [("H2", h2_pes), ("LiH", lih_pes)]:
        for bas, rows in pes_dict.items():
            is_fc = (mol_name == "LiH" and bas != "sto-3g")
            for r in rows:
                total_geoms += 1
                if r["E_uhf"] > r["E_rhf"] + 1e-8:
                    var_violations_all_elec += 1
                if r["E_fci"] > r["E_uhf"] + 1e-8:
                    if is_fc:
                        var_violations_fc_core_pol += 1
                    else:
                        var_violations_all_elec += 1
                if r["E_mp2"] < r["E_fci"] - 1e-6:
                    mp2_nonvar_count += 1
    verif["variational_principle_all_geoms"] = {
        "total_geometries_checked": total_geoms,
        "all_electron_variational_violations": var_violations_all_elec,
        "frozen_core_vs_all_elec_uhf_core_pol_points": var_violations_fc_core_pol,
        "mp2_below_fci_nonvariational_points": mp2_nonvar_count,
        "PASS": var_violations_all_elec == 0,
    }

    # Check 4: Coulson-Fischer point detection (where UHF splits from RHF and <S^2> > 0)
    cf_points = {}
    for mol_name, pes_dict in [("H2", h2_pes), ("LiH", lih_pes)]:
        for bas, rows in pes_dict.items():
            cf_r = None
            for r in rows:
                if r["S2_uhf"] > 1e-3:
                    cf_r = r["R"]
                    break
            cf_points[f"{mol_name}_{bas}"] = cf_r
    verif["coulson_fischer_onset_bohr"] = cf_points

    # Check 5: Molecular Virial Theorem along PES: 2<T> + <V> + R*(dE/dR) = 0
    virial_checks = {}
    for basis in ["sto-3g", "cc-pvdz", "cc-pvtz"]:
        rows = [r for r in h2_pes[basis] if r["R"] <= 8.0]
        R_v = np.array([r["R"] for r in rows])
        E_v = np.array([r["E_fci"] for r in rows])
        T_v = np.array([r["T_fci"] for r in rows])
        V_v = np.array([r["V_fci"] for r in rows])
        dEdR = detailed_thermo[f"H2_{basis}_fci"]["cs"](R_v, 1)
        vir_res = 2.0 * T_v + V_v + R_v * dEdR
        virial_checks[f"H2_{basis}"] = {
            "virial_ratio_Re": float(detailed_thermo[f"H2_{basis}_fci"]["virial_ratio_Re"]),
            "rms_virial_residual_au": float(np.sqrt(np.mean(vir_res ** 2))),
            "R": R_v.tolist(),
            "residual": vir_res.tolist(),
            "neg_V_over_T": (-V_v / T_v).tolist(),
        }
    verif["virial_theorem"] = virial_checks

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

    # Check 7: NIST / Huber-Herzberg / Stwalley-Zemke experimental benchmarks
    nist_ref = {
        "H2": {
            "R_e_ang": 0.74144,
            "omega_e_cm1": 4401.21,
            "wexe_cm1": 121.34,
            "nu_01_cm1": 4161.17,
            "B_0_cm1": 59.33,
            "D_e_kJmol": 458.13,
            "ZPE_kJmol": 26.06,
            "D_0_kJmol": 432.07,
            "dH_298_kJmol": 435.78,
            "S_298_JmolK": 130.68,
            "Cp_298_JmolK": 28.84,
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
            "dH_298_kJmol": 238.00,
            "S_298_JmolK": 170.91,
            "Cp_298_JmolK": 29.73,
        },
    }

    # Save full outputs to JSON & CSV
    # Strip non-JSON-serializable objects (CubicSpline) before saving
    full_payload = {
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
        json.dump(full_payload, f, indent=2, default=lambda x: bool(x) if isinstance(x, np.bool_) else float(x))

    # Save clean CSV summary table
    csv_cols = [
        "molecule", "basis", "method", "R_e_ang", "omega_e_cm1", "nu_01_cm1",
        "D_e_kJmol", "ZPE_kJmol", "D_0_kJmol", "dH_298_kJmol",
        "S_298_JmolK", "Cp_298_JmolK", "virial_ratio_Re",
    ]
    with open(RESULTS_DIR / "thermochemistry_summary.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=csv_cols, extrasaction="ignore")
        w.writeheader()
        for row in summary_rows:
            w.writerow(row)

    print("\n================ VERIFICATION SUMMARY ================")
    for k, v in verif.items():
        if isinstance(v, dict) and "PASS" in v:
            print(f"  [{ 'PASS' if v['PASS'] else 'FAIL' }] {k}")
    print("\nKey Best-Basis FCI vs NIST Experimental Benchmarks:")
    for mol, bas in [("H2", "cc-pvtz"), ("LiH", "cc-pvdz")]:
        row = [r for r in summary_rows if r["molecule"] == mol and r["basis"] == bas and r["method"] == "FCI"][0]
        ref = nist_ref[mol]
        print(f"  {mol} ({bas} FCI vs NIST):")
        print(f"    R_e     = {row['R_e_ang']:.4f} A   (NIST {ref['R_e_ang']:.4f} A)")
        print(f"    nu_01   = {row['nu_01_cm1']:.1f} cm-1 (NIST {ref['nu_01_cm1']:.1f} cm-1)")
        print(f"    D_e     = {row['D_e_kJmol']:.2f} kJ/mol (NIST {ref['D_e_kJmol']:.2f})")
        print(f"    ZPE     = {row['ZPE_kJmol']:.2f} kJ/mol (NIST {ref['ZPE_kJmol']:.2f})")
        print(f"    D_0     = {row['D_0_kJmol']:.2f} kJ/mol (NIST {ref['D_0_kJmol']:.2f})")
        print(f"    dH_298  = {row['dH_298_kJmol']:.2f} kJ/mol (NIST {ref['dH_298_kJmol']:.2f})")
        print(f"    S_298   = {row['S_298_JmolK']:.2f} J/molK (NIST {ref['S_298_JmolK']:.2f})")
        print(f"    Cp_298  = {row['Cp_298_JmolK']:.2f} J/molK (NIST {ref['Cp_298_JmolK']:.2f})")
    print(f"\nTotal runtime: {time.time() - t_start:.1f}s. Saved to {RESULTS_DIR}")


if __name__ == "__main__":
    main()
