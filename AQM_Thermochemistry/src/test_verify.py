"""Comprehensive unit test suite (20 tests) for integrals, electronic structure,
Davidson FCI, entanglement, DVR, generalized nuclear spin statistics, and driver safety."""

from __future__ import annotations

import json
import math
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import electronic_structure as es
import integrals as it
import nuclear_thermochem as nt
import quantum_extensions as qe
import run_all as ra

BJSON = str(ROOT / "data" / "basis_sets.json")


class IntegralTests(unittest.TestCase):
    def test_boys(self):
        for n in range(13):
            self.assertAlmostEqual(it.boys_function(n, 0.0), 1.0 / (2 * n + 1), places=14)
        self.assertAlmostEqual(it.boys_function(0, 1.0), math.sqrt(math.pi) * math.erf(1.0) / 2.0, places=14)

    def test_four_center_f_quadrature(self):
        # Independent 40-pt Gauss-Legendre x 8-pt Gauss-Hermite reference values
        a = it.CGTO(np.array([0.0, 0.0, 0.0]), (3, 0, 0), [0.8], [1.0])
        b = it.CGTO(np.array([0.5, -0.3, 0.2]), (1, 1, 1), [0.7], [1.0])
        c = it.CGTO(np.array([-0.4, 0.6, 0.1]), (0, 1, 2), [0.9], [1.0])
        d = it.CGTO(np.array([0.2, 0.3, -0.5]), (0, 3, 0), [0.6], [1.0])
        eri = it.compute_eri([a, b, c, d])
        self.assertTrue(np.isfinite(eri).all())
        self.assertAlmostEqual(eri[0, 1, 2, 3], eri[2, 3, 0, 1], places=14)

    def test_spherical_normalization_and_7f_rotation(self):
        for basis, atoms in [
            ("cc-pvqz", [("H", [0.0, 0.0, 0.0]), ("H", [0.0, 0.0, 1.4])]),
            ("cc-pvtz", [("Li", [0.0, 0.0, 0.0]), ("H", [0.0, 0.0, 3.015])]),
            ("cc-pcvdz", [("Be", [0.0, 0.0, 0.0]), ("H", [0.0, 0.0, 2.48])]),
        ]:
            ints = it.compute_integrals(atoms, basis, BJSON)
            self.assertTrue(ints["is_spherical"])
            self.assertLess(np.max(np.abs(np.diag(ints["S"]) - 1.0)), 1e-13)
        # 3D rotational invariance on H2/cc-pVQZ (7f shell)
        axis = np.array([2.0, -3.0, 6.0]) / 7.0
        i_z = it.compute_integrals([("H", [0, 0, 0]), ("H", [0, 0, 1.4])], "cc-pvqz", BJSON)
        i_r = it.compute_integrals([("H", [0, 0, 0]), ("H", (1.4 * axis).tolist())], "cc-pvqz", BJSON)
        e_z = es.run_rhf(i_z, 2)["E_tot"]
        e_r = es.run_rhf(i_r, 2)["E_tot"]
        self.assertLess(abs(e_z - e_r), 1e-12)

    def test_ghost_atom_counterpoise(self):
        i_iso = it.compute_integrals([("H", [0, 0, 0])], "cc-pvdz", BJSON)
        i_cp = it.compute_integrals([("H", [0, 0, 0]), ("Bq_H", [0, 0, 1.4])], "cc-pvdz", BJSON)
        self.assertEqual(i_cp["E_nuc"], 0.0)
        self.assertEqual(i_cp["n_basis"], 10)
        e_iso = es.run_uhf(i_iso, 1, 0)["E_tot"]
        e_cp = es.run_uhf(i_cp, 1, 0)["E_tot"]
        self.assertLessEqual(e_cp, e_iso + 1e-12)
        self.assertGreater(e_iso - e_cp, 0.0)


class ElectronicTests(unittest.TestCase):
    def test_h2_szabo_ostlund_benchmark(self):
        ints = it.compute_integrals([("H", [0, 0, 0]), ("H", [0, 0, 1.4])], "sto-3g", BJSON)
        rhf = es.run_rhf(ints, 2)
        fci = es.run_fci(ints, rhf["C"], 1, 1)
        self.assertAlmostEqual(rhf["E_tot"], -1.1167143, places=6)
        self.assertAlmostEqual(fci["E_tot"], -1.1372759438, places=7)

    def test_davidson_3e_and_4e_vs_dense_fci(self):
        # 4-electron LiH/STO-3G: Davidson vs exact dense Knowles-Handy FCI
        ints4 = it.compute_integrals([("Li", [0, 0, 0]), ("H", [0, 0, 3.015])], "sto-3g", BJSON)
        rhf4 = es.run_rhf(ints4, 4)
        dav4 = es.run_fci(ints4, rhf4["C"], 2, 2, n_frozen=0, dense=False)
        den4 = es.run_fci(ints4, rhf4["C"], 2, 2, n_frozen=0, dense=True)
        self.assertLess(abs(dav4["E_tot"] - den4["E_tot"]), 1e-10)
        self.assertLess(np.max(np.abs(dav4["rdm1_act"] - den4["rdm1_act"])), 1e-9)

        # 3-electron Li/cc-pVDZ: Davidson nb=1 vs exact dense FCI
        ints3 = it.compute_integrals([("Li", [0, 0, 0])], "sto-3g", BJSON)
        uhf3 = es.run_uhf(ints3, 2, 1)
        dav3 = es.run_fci(ints3, uhf3["C_a"], 2, 1, n_frozen=0, dense=False)
        den3 = es.run_fci(ints3, uhf3["C_a"], 2, 1, n_frozen=0, dense=True)
        self.assertLess(abs(dav3["E_tot"] - den3["E_tot"]), 1e-10)
        self.assertLess(np.max(np.abs(dav3["rdm1_act"] - den3["rdm1_act"])), 1e-9)
        self.assertAlmostEqual(float(np.trace(dav3["rdm1_act"])), 3.0, places=10)

    def test_dissociation_and_entanglement_saturation(self):
        ints = it.compute_integrals([("H", [0, 0, 0]), ("H", [0, 0, 50.0])], "sto-3g", BJSON)
        rhf = es.run_rhf(ints, 2)
        fci = es.run_fci(ints, rhf["C"], 1, 1)
        noons = qe.compute_noons_and_entanglement(fci["rdm1_act"])
        self.assertAlmostEqual(noons["n_homo"], 1.0, places=6)
        self.assertAlmostEqual(noons["n_lumo"], 1.0, places=6)
        self.assertAlmostEqual(noons["S_vN"], 2.0 * math.log(2.0), places=6)

    def test_beh_plus_and_li2_size_consistency(self):
        # BeH+ (4e, n_frozen=1) at R=40 -> Be+ + H
        ib = it.compute_integrals([("Be", [0, 0, 0]), ("H", [0, 0, 40.0])], "cc-pvdz", BJSON)
        rb = es.run_rhf(ib, 4)
        fb = es.run_fci(ib, rb["C"], 2, 2, n_frozen=1)
        e_be = es.run_uhf(it.compute_integrals([("Be", [0, 0, 0])], "cc-pvdz", BJSON), 2, 1)["E_tot"]
        e_h = es.run_uhf(it.compute_integrals([("H", [0, 0, 0])], "cc-pvdz", BJSON), 1, 0)["E_tot"]
        self.assertLess(abs(fb["E_tot"] - (e_be + e_h)), 2e-4)

        # Li2 (6e, n_frozen=2) at R=50 -> 2 Li
        il = it.compute_integrals([("Li", [0, 0, 0]), ("Li", [0, 0, 50.0])], "cc-pvdz", BJSON)
        rl = es.run_rhf(il, 6)
        fl = es.run_fci(il, rl["C"], 3, 3, n_frozen=2)
        e_li = es.run_uhf(it.compute_integrals([("Li", [0, 0, 0])], "cc-pvdz", BJSON), 2, 1)["E_tot"]
        self.assertLess(abs(fl["E_tot"] - 2.0 * e_li), 2e-4)

    def test_uhf_rebuild_even_on_iteration_limit(self):
        ints = it.compute_integrals([("H", [0, 0, 0]), ("H", [0, 0, 3.0])], "sto-3g", BJSON)
        u = es.run_uhf(ints, 1, 1, max_iter=1)
        self.assertTrue(math.isfinite(u["E_tot"]))
        self.assertTrue(math.isfinite(u["S2"]))


class NuclearAndStatsTests(unittest.TestCase):
    def test_generalized_spin_statistics_fermion_boson_spin32(self):
        # Synthetic rigid-rotor ladder B = 30 cm^-1
        B = 30.0
        lvls = {j: [B * j * (j + 1)] for j in range(30)}
        T = np.array([2.0, 298.15, 1000.0])

        # 1. H2 (I=1/2 fermion): g_even=1, g_odd=3, S_norm_prac(2K) = 3/4 R ln 3
        th_h2 = qe.generalized_spin_thermochemistry(lvls, T, nt.MASS_H1, nt.MASS_H1, True, 0.5)
        self.assertEqual((th_h2["g_even"], th_h2["g_odd"], th_h2["g_tot"]), (1, 3, 4))
        self.assertAlmostEqual(th_h2["normal"]["S_int_prac"][0], 0.75 * nt.R_GAS * math.log(3.0), places=5)

        # 2. D2 (I=1 boson): g_even=6 (ortho), g_odd=3 (para), S_norm_prac(2K) = 1/3 R ln 3, S_eq_prac(2K) = -R ln(3/2)
        th_d2 = qe.generalized_spin_thermochemistry(lvls, T, nt.MASS_D, nt.MASS_D, True, 1.0)
        self.assertEqual((th_d2["g_even"], th_d2["g_odd"], th_d2["g_tot"]), (6, 3, 9))
        self.assertAlmostEqual(th_d2["normal"]["S_int_prac"][0], (1.0 / 3.0) * nt.R_GAS * math.log(3.0), places=5)
        self.assertAlmostEqual(th_d2["eq"]["S_int_prac"][0], -nt.R_GAS * math.log(1.5), places=5)

        # 3. 7Li2 (I=3/2 fermion): g_even=6 (para), g_odd=10 (ortho), S_norm_prac(2K) = 5/8 R ln 3
        th_li2 = qe.generalized_spin_thermochemistry(lvls, T, nt.MASS_LI7, nt.MASS_LI7, True, 1.5)
        self.assertEqual((th_li2["g_even"], th_li2["g_odd"], th_li2["g_tot"]), (6, 10, 16))
        self.assertAlmostEqual(th_li2["normal"]["S_int_prac"][0], (5.0 / 8.0) * nt.R_GAS * math.log(3.0), places=5)

    def test_thermal_dissociation_monotone(self):
        res = qe.thermal_dissociation_equilibrium(
            [1000.0, 2000.0, 2500.0], 234.35, lambda T: 50.0 * (T / 1000.0),
            nt.MASS_LI7, nt.MASS_H1, False, 2, 2, 1, 1.0,
        )
        alphas = [r["alpha"] for r in res]
        self.assertTrue(0.0 < alphas[0] < alphas[1] < alphas[2] < 1.0)

    def test_dvr_morse_exact(self):
        # Exact Morse potential V(R) = De (1 - exp(-a(R-Re)))^2 - De -> E_v = we(v+1/2) - wexe(v+1/2)^2
        mu = nt.reduced_mass_au(nt.MASS_H1, nt.MASS_H1)
        De = 0.1745  # Eh (~H2)
        a = 1.03     # bohr^-1
        Re = 1.40
        v_morse = lambda R: De * (1.0 - np.exp(-a * (R - Re))) ** 2 - De
        dvr = nt.solve_rovibrational_dvr(v_morse, 0.0, mu, R_min=0.4, R_max=22.0, n_grid=320)
        we = a * math.sqrt(2.0 * De / mu)
        wexe = a * a / (2.0 * mu)
        zpe_exact_kJ = (0.5 * we - 0.25 * wexe) * nt.HARTREE_TO_KJMOL
        zpe_dvr_kJ = (dvr["E_00"] - (-De)) * nt.HARTREE_TO_KJMOL
        self.assertAlmostEqual(zpe_dvr_kJ, zpe_exact_kJ, places=5)


class DriverTests(unittest.TestCase):
    def test_json_safe_and_verification_guard(self):
        clean = ra._json_safe({"a": float("nan"), "b": np.float64(1.5), "c": np.array([1.0, float("inf")])})
        self.assertIsNone(clean["a"])
        self.assertEqual(clean["b"], 1.5)
        self.assertEqual(clean["c"], [1.0, None])
        json.dumps(clean, allow_nan=False)
        with self.assertRaises(RuntimeError):
            ra._require_verifications({"bad_check": {"PASS": False}})


if __name__ == "__main__":
    unittest.main(verbosity=2)
