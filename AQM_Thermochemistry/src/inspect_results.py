"""Inspect results/all_results.json and print clean verification and benchmark tables."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = json.loads((ROOT / "results" / "all_results.json").read_text(encoding="utf-8"))


def fmt(v, f=".2f"):
    return "---" if v is None else format(v, f)


def main():
    print("=== 10 AUTOMATED VERIFICATION CHECKS ===")
    for k, v in DATA["verifications"].items():
        if isinstance(v, dict) and "PASS" in v:
            print(f"  [{'PASS' if v['PASS'] else 'FAIL'}] {k}")

    print("\n=== THERMOCHEMISTRY SUMMARY (4 MOLECULES) ===")
    hdr = f"{'Mol':5s} {'Basis':8s} {'Method':7s} {'Re(A)':>7s} {'we':>7s} {'nu01':>7s} {'De':>7s} {'ZPE':>6s} {'D0':>7s} {'dH298':>7s} {'S298':>7s} {'Cp298':>6s} {'-V/T':>7s} {'Jmax':>4s}"
    print(hdr)
    for r in DATA["summary_table"]:
        if r["method"] == "AE-UHF" and r["basis"] not in ("cc-pvtz", "cc-pvqz"):
            continue
        if r["method"] == "AE-RHF" and r["basis"] not in ("cc-pvtz", "cc-pvqz"):
            continue
        print(
            f"{r['molecule']:5s} {r['basis']:8s} {r['method']:7s} "
            f"{fmt(r['R_e_ang'], '.4f'):>7s} {fmt(r['omega_e_cm1'], '.1f'):>7s} {fmt(r['nu_01_cm1'], '.1f'):>7s} "
            f"{fmt(r['D_e_kJmol']):>7s} {fmt(r['ZPE_kJmol']):>6s} {fmt(r['D_0_kJmol']):>7s} "
            f"{fmt(r['dH_298_kJmol']):>7s} {fmt(r['S_298_JmolK']):>7s} {fmt(r['Cp_298_JmolK']):>6s} "
            f"{fmt(r['virial_ratio_Re'], '.4f'):>7s} {fmt(r['J_max_bound'], 'd'):>4s}"
        )

    print("\n=== CBS & CORE-VALENCE & CP-BSSE ===")
    print("H2 CBS(T,Q):", DATA["cbs_extrapolation"]["H2_CBS_TQ"])
    print("LiH composite:", DATA["cbs_extrapolation"]["LiH_composite"])
    print("LiH cc-pCVDZ CV audit:", DATA["core_valence_audit"]["LiH_cc-pcvdz"])
    print("BeH+ cc-pCVDZ CV audit:", DATA["core_valence_audit"]["BeH+_cc-pcvdz"])
    for k, v in DATA["cp_bsse"].items():
        print(f"  CP-BSSE {k:16s}: BSSE={v['BSSE_kJmol']:.3f} kJ/mol, De_raw={v['De_raw_kJmol']:.2f} -> De_CP={v['De_CP_kJmol']:.2f}")

    print("\n=== 7-SPECIES ISOTOPOLOGUE & MULTI-SPIN MATRIX ===")
    for k, v in DATA["isotopologues"].items():
        print(
            f"  {k:7s} (I={v['nuclear_spin_I']:.1f}, g={v['g_even']}:{v['g_odd']}): "
            f"B0={v['B_0_cm1']:.2f}, ZPE={v['ZPE_kJmol']:.2f}, D0={v['D_0_kJmol']:.2f}, "
            f"S298={v['S_298_eq_JmolK']:.2f}, S_res(2K)={v['S_norm_residual_2K_JmolK']:.3f}, "
            f"eq_pk={v['eq_CV_peak_over_R']:.3f}R@{v['eq_CV_peak_T_K']:.0f}K"
        )

    print("\n=== 1-BAR THERMAL DISSOCIATION alpha(T) ===")
    for mol in ("H2", "LiH", "Li2"):
        vals = ", ".join(f"{r['T']:.0f}K:{r['alpha']*100:.2f}%" for r in DATA["thermal_dissociation"][mol])
        print(f"  {mol:4s}: {vals}")
    print(f"  LiH 7Li1H vs natural S_trans offset: +{DATA['thermal_dissociation']['LiH_7Li1H_vs_natural_S_trans_offset_JmolK']:.4f} J/(mol K)")

    print("\n=== 3-TIER RRHO COMPARISON (CV_int & S_298) ===")
    rr = DATA["rrho_compare"]
    for mol in ("H2", "LiH"):
        print(f"  {mol} S_298: Class-RRHO={rr[f'{mol}_S298_classical_RRHO']:.2f}, Q-RRHO={rr[f'{mol}_S298_quantum_RRHO']:.2f}, DVR={rr[f'{mol}_S298_anharmonic_DVR']:.2f}")
        for row in rr[mol]:
            print(f"    T={row['T_K']:6.2f} K: Class={row['classical_RRHO_CV_int']:.2f}, Q-RRHO={row['quantum_RRHO_CV_int']:.2f}, DVR={row['anharmonic_DVR_CV_int']:.2f}")


if __name__ == "__main__":
    main()
