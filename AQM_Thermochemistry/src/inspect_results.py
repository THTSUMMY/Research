"""Print full numerical summary tables and verification diagnostics."""
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
d = json.load(open(ROOT / "results" / "all_results.json", encoding="utf-8"))

print("=== VARIATIONAL CHECK DETAILS ===")
for mol, pd in [("H2", d["h2_pes"]), ("LiH", d["lih_pes"])]:
    for bas, rows in pd.items():
        for r in rows:
            if not (r["E_fci"] <= r["E_uhf"] + 1e-9 and r["E_uhf"] <= r["E_rhf"] + 1e-9):
                print(
                    f"  {mol}/{bas} R={r['R']}: FCI={r['E_fci']:.8f}, UHF={r['E_uhf']:.8f}, "
                    f"RHF={r['E_rhf']:.8f}, FCI-UHF={r['E_fci']-r['E_uhf']:.2e}"
                )

tc = d["temperature_curves"]
idx1000 = min(range(len(tc["T"])), key=lambda i: abs(tc["T"][i] - 1000.0))
idx298 = min(range(len(tc["T"])), key=lambda i: abs(tc["T"][i] - 298.15))
R_GAS = 8.31446261815324
print(f"\nT=298.15K S_dist - S_eq_prac = {tc['h2_dist_S_prac'][idx298] - tc['h2_eq_S_prac'][idx298]:.6f} J/(mol K)")
print(f"T=1000.0K S_dist - S_eq_prac = {tc['h2_dist_S_prac'][idx1000] - tc['h2_eq_S_prac'][idx1000]:.6f} J/(mol K) vs R*ln2 = {R_GAS*math.log(2):.6f}")

print("\n=== RRHO vs EXACT ANHARMONIC DVR COMPARISON ===")
print(json.dumps(d["rrho_compare"], indent=2))

print("\n=== VIRIAL THEOREM SUMMARY ===")
for k, v in d["verifications"]["virial_theorem"].items():
    print(f"  {k:12s}: -<V>/<T> at Re = {v['virial_ratio_Re']:.5f}, RMS virial residual = {v['rms_virial_residual_au']:.5f} Eh")

print("\n=== COMPLETE THERMOCHEMISTRY SUMMARY TABLE ===")
hdr = f"{'Mol':3s} {'Basis':8s} {'Meth':4s} {'Re(A)':>7s} {'we':>6s} {'nu01':>6s} {'De':>6s} {'ZPE':>5s} {'D0':>6s} {'dH298':>6s} {'S298':>6s} {'Cp298':>5s} {'-V/T':>7s}"
print(hdr)
print("-" * len(hdr))
for r in d["summary_table"]:
    def fmt(val, f):
        if val is None or (isinstance(val, float) and math.isnan(val)):
            return "  ---"
        return format(val, f)
    print(
        f"{r['molecule']:3s} {r['basis']:8s} {r['method']:4s} "
        f"{fmt(r.get('R_e_ang'), '7.4f')} {fmt(r.get('omega_e_cm1'), '6.1f')} "
        f"{fmt(r.get('nu_01_cm1'), '6.1f')} {fmt(r.get('D_e_kJmol'), '6.2f')} "
        f"{fmt(r.get('ZPE_kJmol'), '5.2f')} {fmt(r.get('D_0_kJmol'), '6.2f')} "
        f"{fmt(r.get('dH_298_kJmol'), '6.2f')} {fmt(r.get('S_298_JmolK'), '6.2f')} "
        f"{fmt(r.get('Cp_298_JmolK'), '5.2f')} {fmt(r.get('virial_ratio_Re'), '7.4f')}"
    )
