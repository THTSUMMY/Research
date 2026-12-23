"""Quick unit benchmark verifying integral engine & second-quantized solvers."""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from integrals import compute_molecular_integrals
from electronic_structure import run_rhf, run_uhf, run_mp2, run_fci

BJSON = ROOT / "data" / "basis_sets.json"


def main():
    # 1. H2 STO-3G at R = 1.4 Bohr (Szabo & Ostlund benchmark)
    ints = compute_molecular_integrals([(1, [0, 0, 0]), (1, [0, 0, 1.4])], "sto-3g", BJSON)
    rhf = run_rhf(ints, 2)
    mp2 = run_mp2(ints, rhf, 2)
    fci = run_fci(ints, rhf["C"], 1, 1)
    h_atom = run_uhf(compute_molecular_integrals([(1, [0, 0, 0])], "sto-3g", BJSON), 1, 0)
    print(
        f"H2/STO-3G R=1.4: S12={ints['S'][0,1]:.7f} (ref 0.6593182), "
        f"RHF={rhf['E_tot']:.7f} (ref -1.1167143), "
        f"MP2={mp2['E_tot']:.7f}, "
        f"FCI={fci['E_tot']:.7f} (ref -1.1372702), "
        f"E(H)={h_atom['E_tot']:.7f} (ref -0.4665819)"
    )

    # 2. H2 STO-3G R = 50 Bohr analytic RHF dissociation error check
    ints50 = compute_molecular_integrals([(1, [0, 0, 0]), (1, [0, 0, 50.0])], "sto-3g", BJSON)
    rhf50 = run_rhf(ints50, 2)
    uhf50 = run_uhf(ints50, 1, 1, mix_homo_lumo=0.5)
    fci50 = run_fci(ints50, rhf50["C"], 1, 1)
    j11 = ints50["eri"][0, 0, 0, 0]
    j12 = ints50["eri"][0, 0, 1, 1]
    print(
        f"H2/STO-3G R=50: RHF-2E(H)={rhf50['E_tot'] - 2*h_atom['E_tot']:.7f} "
        f"vs analytic 0.5*(J11-J12)={0.5*(j11 - j12):.7f}"
    )
    print(
        f"H2/STO-3G R=50: UHF={uhf50['E_tot']:.7f} (<S^2>={uhf50['S2']:.4f}), "
        f"FCI={fci50['E_tot']:.7f}, 2E(H)={2*h_atom['E_tot']:.7f}"
    )

    # 3. H2 cc-pVTZ at R = 1.4 Bohr
    t0 = time.time()
    ints_tz = compute_molecular_integrals([(1, [0, 0, 0]), (1, [0, 0, 1.4])], "cc-pvtz", BJSON)
    t1 = time.time()
    rhf_tz = run_rhf(ints_tz, 2)
    fci_tz = run_fci(ints_tz, rhf_tz["C"], 1, 1)
    t2 = time.time()
    h_tz = run_uhf(compute_molecular_integrals([(1, [0, 0, 0])], "cc-pvtz", BJSON), 1, 0)
    print(
        f"H2/cc-pVTZ (nbas={ints_tz['n_basis']}) R=1.4: "
        f"RHF={rhf_tz['E_tot']:.7f}, FCI={fci_tz['E_tot']:.7f}, "
        f"E(H)={h_tz['E_tot']:.7f}, De(FCI)={(2*h_tz['E_tot']-fci_tz['E_tot'])*2625.4996:.2f} kJ/mol "
        f"(int={t1-t0:.2f}s, solve={t2-t1:.2f}s)"
    )

    # 4. LiH STO-3G at R = 3.015 Bohr
    ints_lih = compute_molecular_integrals([(3, [0, 0, 0]), (1, [0, 0, 3.015])], "sto-3g", BJSON)
    rhf_lih = run_rhf(ints_lih, 4)
    fci_lih_all = run_fci(ints_lih, rhf_lih["C"], 2, 2, n_frozen=0)
    fci_lih_fc = run_fci(ints_lih, rhf_lih["C"], 2, 2, n_frozen=1)
    print(
        f"LiH/STO-3G R=3.015: RHF={rhf_lih['E_tot']:.7f}, "
        f"FCI(all)={fci_lih_all['E_tot']:.7f}, FCI(fc)={fci_lih_fc['E_tot']:.7f}"
    )

    # 5. LiH 6-31G all-electron vs frozen-core at R = 3.015
    t0 = time.time()
    ints_lih6 = compute_molecular_integrals([(3, [0, 0, 0]), (1, [0, 0, 3.015])], "6-31g", BJSON)
    rhf_lih6 = run_rhf(ints_lih6, 4)
    t1 = time.time()
    fci_lih6_all = run_fci(ints_lih6, rhf_lih6["C"], 2, 2, n_frozen=0)
    t2 = time.time()
    fci_lih6_fc = run_fci(ints_lih6, rhf_lih6["C"], 2, 2, n_frozen=1)
    t3 = time.time()
    print(
        f"LiH/6-31G R=3.015: RHF={rhf_lih6['E_tot']:.7f}, "
        f"FCI(all)={fci_lih6_all['E_tot']:.7f} ({t2-t1:.2f}s), "
        f"FCI(fc)={fci_lih6_fc['E_tot']:.7f} ({t3-t2:.2f}s)"
    )

    # 6. LiH cc-pVDZ frozen-core at R = 3.015
    t0 = time.time()
    ints_lihdz = compute_molecular_integrals([(3, [0, 0, 0]), (1, [0, 0, 3.015])], "cc-pvdz", BJSON)
    t1 = time.time()
    rhf_lihdz = run_rhf(ints_lihdz, 4)
    fci_lihdz_fc = run_fci(ints_lihdz, rhf_lihdz["C"], 2, 2, n_frozen=1)
    t2 = time.time()
    li_dz = run_uhf(compute_molecular_integrals([(3, [0, 0, 0])], "cc-pvdz", BJSON), 2, 1)
    h_dz = run_uhf(compute_molecular_integrals([(1, [0, 0, 0])], "cc-pvdz", BJSON), 1, 0)
    print(
        f"LiH/cc-pVDZ (nbas={ints_lihdz['n_basis']}) R=3.015: RHF={rhf_lihdz['E_tot']:.7f}, "
        f"FCI(fc)={fci_lihdz_fc['E_tot']:.7f}, "
        f"De(fc)={(li_dz['E_tot']+h_dz['E_tot']-fci_lihdz_fc['E_tot'])*2625.4996:.2f} kJ/mol "
        f"(int={t1-t0:.2f}s, solve={t2-t1:.2f}s)"
    )


if __name__ == "__main__":
    main()
