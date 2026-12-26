"""Inspect a pipeline JSON file and fail on violated mandatory checks."""
import json
import math
import sys
from pathlib import Path

from run_all import RESULTS_DIR, R_GAS, VAR_TOL, _require_verifications, variational_checks


def inspect(data):
    print(f"=== NESTED VARIATIONAL CHECKS (tolerance {VAR_TOL:g} Eh) ===")
    failures = []
    descriptive = []
    for mol, scans in (("H2", data["h2_pes"]), ("LiH", data["lih_pes"])):
        for basis, rows in scans.items():
            for row in rows:
                frozen = row.get("n_frozen", int(mol == "LiH" and basis != "sto-3g")) > 0
                checks = variational_checks(row, frozen)
                loc = f"{mol}/{basis} R={row['R']:g}"
                if not checks["uhf_le_rhf"]:
                    failures.append(f"{loc}: AE-UHF > RHF")
                if not checks["fci_le_nested_reference"]:
                    relation = "FC-FCI > RHF (same core)" if frozen else "AE-FCI > AE-UHF"
                    failures.append(f"{loc}: {relation}")
                if checks["fc_above_ae_uhf"]:
                    descriptive.append(f"{loc}: {row['E_fci'] - row['E_uhf']:.3e} Eh")
                if not row.get("rhf_converged", True) or not row.get("uhf_converged", True):
                    failures.append(f"{loc}: unconverged SCF")
    print(f"Mandatory violations: {len(failures)}")
    for message in failures:
        print("  FAIL", message)
    print(f"Descriptive only: FC-FCI above AE-UHF at {len(descriptive)} points")
    for message in descriptive:
        print(" ", message)

    verif = data["verifications"]
    if "metadata" not in data:
        print("Legacy output: missing SCF diagnostics and run metadata. Regenerate for full checks.")
    tc = data["temperature_curves"]
    for T in (298.15, 1000.0):
        if T in tc["T"]:
            idx = tc["T"].index(T)
            delta = tc["h2_dist_S_prac"][idx] - tc["h2_eq_S_prac"][idx]
            print(f"T={T:g} K S_dist - S_eq_prac = {delta:.6f} J/(mol K), R ln 2 = {R_GAS*math.log(2):.6f}")

    print("\n=== INTERNAL Cv (J/mol/K) ===")
    comparison = data["rrho_compare"]
    if "T_eval" in comparison:
        print("Mol  T(K)   Classical RRHO   Quantum RRHO   Anharmonic DVR")
        for mol in ("H2", "LiH"):
            for row in comparison[mol]:
                print(f"{mol:3s} {row['T_K']:7.2f} {row['classical_RRHO_CV_int']:13.6f} "
                      f"{row['quantum_RRHO_CV_int']:14.6f} {row['anharmonic_DVR_CV_int']:16.6f}")
    else:
        print("Legacy comparison, temperatures may be unmatched")

    print("\n=== VIRIAL THEOREM ===")
    for key, check in verif["virial_theorem"].items():
        print(f"{key:12s} -V/T at Re = {check['virial_ratio_Re']:.5f}, "
              f"RMS interpolated residual = {check['rms_virial_residual_au']:.5f} Eh")
        for label, point in check.get("direct_finite_difference", {}).items():
            print(f"  {label}: R={point['R_bohr']:.6f} bohr, direct residual "
                  f"{point['virial_residual_fd_au']:.4e} Eh, spline slope error "
                  f"{point['spline_derivative_error']:.3e} Eh/bohr")

    print("\n=== THERMOCHEMISTRY SUMMARY ===")
    print("Mol Basis    Method     Re(A)     we   nu01     De   ZPE     D0  dH298   S298  Cp298   -V/T Jmax")
    columns = (("R_e_ang", "7.4f"), ("omega_e_cm1", "6.1f"), ("nu_01_cm1", "6.1f"),
               ("D_e_kJmol", "6.2f"), ("ZPE_kJmol", "5.2f"), ("D_0_kJmol", "6.2f"),
               ("dH_298_kJmol", "6.2f"), ("S_298_JmolK", "6.2f"), ("Cp_298_JmolK", "6.2f"),
               ("virial_ratio_Re", "6.4f"), ("J_max_bound", "4d"))
    for row in data["summary_table"]:
        values = []
        for key, fmt in columns:
            val = row.get(key)
            values.append(format(val, fmt) if val is not None and math.isfinite(val)
                          else "---".rjust(int(fmt[0])))
        label = row.get("method_label", row["method"])
        print(f"{row['molecule']:3s} {row['basis']:8s} {label:7s}", *values)
    _require_verifications(verif)
    if failures:
        raise RuntimeError("Recomputed mandatory checks failed")


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else RESULTS_DIR / "all_results.json"
    inspect(json.loads(path.read_text(encoding="utf-8")))
