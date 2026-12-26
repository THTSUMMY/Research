"""Numerical regression and failure-path tests. Run with python src/test_verify.py."""
import json
import math
import unittest
from unittest.mock import mock_open, patch

import numpy as np
from numpy.testing import assert_allclose
from scipy.optimize import brentq
from scipy.special import hyp1f1

from integrals import (CGTO, boys_function, build_basis, compute_eri,
                       compute_molecular_integrals, primitive_norm)
from electronic_structure import (atomic_sad_guess, fragment_core_guess, run_rhf, run_uhf,
                                  run_mp2, run_fci, _check_ci_residual)
from nuclear_thermochem import (
    MASS_CONVENTION, MASS_H1, R_GAS, HARTREE_TO_CM1, build_pes_interpolator,
    compute_h2_spin_isomer_thermochem, compute_standard_298_properties,
    reduced_mass_au, solve_rovibrational_dvr, translational_entropy,
)
from run_all import (BJSON, _cf_stability, _json_safe, _limit_threads,
                     _require_verifications, _select_uhf, variational_checks)


def molecule(Z, R, basis="sto-3g"):
    return compute_molecular_integrals([(Z, [0, 0, 0]), (1, [0, 0, R])], basis, BJSON)


class IntegralTests(unittest.TestCase):
    def test_boys(self):
        t = np.array([0., 1e-12, 1e-10, .02, 3., 40., 40.01, 100., 1000.])
        for n in (0, 1, 8, 32):
            expected = hyp1f1(n + .5, n + 1.5, -t) / (2*n+1)
            assert_allclose(boys_function(n, t), expected, atol=0, rtol=2e-13)
        self.assertAlmostEqual(float(boys_function(0, 1e100)) * 1e50, math.sqrt(math.pi)/2)

    def test_schwarz_product(self):
        # The weak pair is below 0.4 individually but its product with the
        # tight pair exceeds 0.4. A single-pair threshold would drop (00|11).
        norm = primitive_norm(3.0, 0, 0, 0)
        basis = [CGTO(np.zeros(3), (0, 0, 0), np.array([3.]), np.array([norm * c]))
                 for c in (.5, 1.)]
        eri = compute_eri(basis, eri_tol=.4)
        self.assertAlmostEqual(eri[0, 0, 1, 1], .25 * 2 * math.sqrt(3/math.pi))
        self.assertEqual(eri[0, 0, 0, 0], 0.)

    def test_shell_validation(self):
        for change, exc in [
            (dict(angular_momentum=[3]), NotImplementedError),
            (dict(angular_momentum=[0, 3], coefficients=[[1], [1]]), NotImplementedError),
            (dict(angular_momentum=[0, 1]), ValueError),
            (dict(exponents=[0]), ValueError), (dict(exponents=["NaN"]), ValueError),
            (dict(coefficients=[[1, 2]]), ValueError),
        ]:
            shell = dict(angular_momentum=[0], exponents=[1], coefficients=[[1]], function_type="gto")
            shell.update(change)
            raw = json.dumps({"x": {"elements": {"1": {"electron_shells": [shell]}}}})
            with self.subTest(change=change), patch("builtins.open", mock_open(read_data=raw)):
                with self.assertRaises(exc):
                    build_basis([(1, [0, 0, 0])], "x", "unused")


class ElectronicTests(unittest.TestCase):
    def check_rhf(self, ints, n, r):
        self.assertTrue(r["converged"])
        self.assertLess(r["commutator_norm"], 1e-10)
        self.assertLess(r["canonical_residual"], 1e-10)
        S, D, C = ints["S"], r["D"], r["C"]
        assert_allclose(C.T @ S @ C, np.eye(C.shape[1]), atol=1e-9)
        self.assertAlmostEqual(2 * np.trace(D @ S), n, places=9)
        F = (ints["H_core"] + 2 * np.einsum("ijkl,kl->ij", ints["eri"], D)
             - np.einsum("ikjl,kl->ij", ints["eri"], D))
        assert_allclose(F, r["F"], atol=1e-12)
        assert_allclose(F @ C, (S @ C) * r["eps"], atol=1e-9, rtol=0)
        self.assertAlmostEqual(r["E_tot"], np.sum(D * (ints["H_core"] + F)) + ints["E_nuc"])
        self.assertAlmostEqual(r["T_exp"] + r["V_exp"], r["E_tot"])
        if r["homo_lumo_gap"] is not None:
            self.assertGreater(r["homo_lumo_gap"], 0.)

    def test_h2_benchmark(self):
        ints = molecule(1, 1.4)
        rhf = run_rhf(ints, 2)
        self.check_rhf(ints, 2, rhf)
        mp2 = run_mp2(ints, rhf, 2)
        fci = run_fci(ints, rhf["C"], 1, 1)
        self.assertAlmostEqual(ints["S"][0, 1], .6593182, delta=1e-7)
        self.assertAlmostEqual(rhf["E_tot"], -1.1167143, delta=1e-7)
        self.assertAlmostEqual(mp2["E_tot"], -1.1298721952, delta=1e-9)
        self.assertAlmostEqual(mp2["min_denom"], 2 * rhf["homo_lumo_gap"])
        self.assertAlmostEqual(fci["E_tot"], -1.1372759438, delta=1e-10)
        self.assertAlmostEqual(np.trace(fci["rdm1_act"]), 2.)
        self.assertLess(fci["eigen_residual"], 1e-10)
        self.assertFalse(run_rhf(ints, 2, max_iter=1)["converged"])
        neighbor = molecule(1, 1.42)
        self.check_rhf(neighbor, 2, run_rhf(neighbor, 2, C_init=rhf["C"]))
        self.assertAlmostEqual(brentq(_cf_stability, 2., 2.2), 2.17969479, places=7)

    def test_dissociation(self):
        atom = run_uhf(compute_molecular_integrals([(1, [0, 0, 0])], "sto-3g", BJSON), 1, 0)
        self.assertTrue(atom["converged"])
        self.assertAlmostEqual(atom["E_tot"], -.4665819, delta=1e-7)
        ints = molecule(1, 50.)
        rhf = run_rhf(ints, 2)
        self.check_rhf(ints, 2, rhf)
        eri = ints["eri"]
        limit = 2 * atom["E_tot"]
        self.assertAlmostEqual(rhf["E_tot"] - limit, .5*(eri[0,0,0,0]-eri[0,0,1,1]), places=10)
        u = run_uhf(ints, 1, 1, sad_occ=((1, 0), (0, 1)))
        self.assertTrue(u["converged"])
        self.assertAlmostEqual(u["S2"], 1.)
        mixed = run_uhf(ints, 1, 1, mix_homo_lumo=.5)
        self.assertTrue(mixed["converged"])
        self.assertAlmostEqual(mixed["E_tot"], limit, places=10)
        self.assertAlmostEqual(u["E_tot"], limit, places=10)
        self.assertAlmostEqual(run_fci(ints, rhf["C"], 1, 1)["E_tot"], limit, places=10)

    def test_larger_basis_and_stretched_rhf(self):
        for R in (1.4, 50.):
            ints = molecule(1, R, "cc-pvtz")
            rhf = run_rhf(ints, 2)
            self.check_rhf(ints, 2, rhf)
            self.assertEqual(ints["n_basis"], 28)
            fci = run_fci(ints, rhf["C"], 1, 1)
            self.assertLess(fci["E_tot"], rhf["E_tot"])
            if R == 1.4:
                self.assertAlmostEqual(rhf["E_tot"], -1.1329605255, places=8)
            else:
                atom = compute_molecular_integrals([(1, [0, 0, 0])], "cc-pvtz", BJSON)
                self.assertAlmostEqual(fci["E_tot"], 2*run_uhf(atom, 1, 0)["E_tot"], delta=1e-9)
        for basis in ("sto-3g", "6-31g", "6-31g**", "cc-pvdz"):
            for R in (10.5, 12.5, 40.):
                with self.subTest(basis=basis, R=R):
                    ints = molecule(3, R, basis)
                    self.check_rhf(ints, 4, run_rhf(ints, 4))

    def test_lih_fci(self):
        for basis in ("sto-3g", "6-31g", "cc-pvdz"):
            ints = molecule(3, 3.015, basis)
            rhf = run_rhf(ints, 4)
            self.check_rhf(ints, 4, rhf)
            fc = run_fci(ints, rhf["C"], 2, 2, n_frozen=1)
            self.assertLess(fc["E_tot"], rhf["E_tot"])
            self.assertAlmostEqual(np.trace(fc["rdm1_act"]), 2.)
            if basis == "cc-pvdz":
                self.assertAlmostEqual(fc["E_tot"], -8.0143800014, places=8)
                continue
            ae = run_fci(ints, rhf["C"], 2, 2)
            self.assertLess(ae["E_tot"], fc["E_tot"])
            self.assertLess(ae["eigen_residual"], 1e-8)
            self.assertAlmostEqual(np.trace(ae["rdm1_act"]), 4.)
        with self.assertRaises(RuntimeError):
            _check_ci_residual(np.eye(2), [0.], np.ones((2, 1)))

    def test_uhf_rebuild_even_on_iteration_limit(self):
        ints = molecule(3, 5.9, "6-31g")
        spins = ((2, 1), (0, 1))
        Da, Db = atomic_sad_guess(ints, spins)
        self.assertAlmostEqual(np.trace(Da @ ints["S"]), 2.)
        self.assertAlmostEqual(np.trace(Db @ ints["S"]), 2.)
        self.assertGreater(np.linalg.norm(Da - fragment_core_guess(ints, spins)[0]), 1e-4)
        for limit in (1, 250):
            u = run_uhf(ints, 2, 2, sad_occ=spins, max_iter=limit)
            self.assertEqual(u["converged"], limit > 1)
            H, g, S = ints["H_core"], ints["eri"], ints["S"]
            a, b = u["Da"], u["Db"]
            J = np.einsum("ijkl,kl->ij", g, a+b)
            for spin, D in (("a", a), ("b", b)):
                assert_allclose(u["F"+spin], H + J - np.einsum("ikjl,kl->ij", g, D), atol=1e-12)
                self.assertAlmostEqual(np.trace(D @ S), 2.)
            energy = .5 * np.sum((a+b)*H + a*u["Fa"] + b*u["Fb"]) + ints["E_nuc"]
            self.assertAlmostEqual(u["E_tot"], energy, places=11)
            s, U = np.linalg.eigh(S)
            X = U / np.sqrt(s)[None, :]
            errors = [X.T @ (F @ D @ S - S @ D @ F) @ X
                      for F, D in [(u["Fa"], a), (u["Fb"], b)]]
            self.assertAlmostEqual(u["err_norm"], np.linalg.norm(errors), places=11)
            self.assertAlmostEqual(u["S2"], 2 - np.trace(a @ S @ b @ S))
            self.assertAlmostEqual(u["T_exp"], np.sum((a+b)*ints["T"]))
            self.assertAlmostEqual(u["V_exp"], energy - u["T_exp"])

    def test_rank_reduction(self):
        ints = dict(S=np.ones((2, 2)), H_core=-np.ones((2, 2)), T=np.ones((2, 2)),
                    eri=np.zeros((2,)*4), E_nuc=0.)
        r = run_rhf(ints, 2)
        self.assertEqual(r["C"].shape, (2, 1))
        self.check_rhf(ints, 2, r)
        self.assertAlmostEqual(run_uhf(ints, 1, 0)["particle_number"], 1.)
        with self.assertRaises(ValueError):
            run_rhf(ints, 4)
        with self.assertRaises(ValueError):
            run_uhf(ints, 2, 1)


class NuclearTests(unittest.TestCase):
    def test_pes_and_cutoffs(self):
        R = np.array([.7, .95, 1.2, 1.4, 1.6, 1.9, 2.2, 2.6, 3., 4., 6., 10.])
        E = .17 * (1 - np.exp(-1.1 * (R - 1.4)))**2
        V, _, re, _, k = build_pes_interpolator(R, E, .17)
        self.assertGreater(k, 0)
        self.assertTrue(np.all(np.diff(V(np.linspace(re, 20., 1000))) >= -1e-12))
        E[-2] = E[-3] - .001
        with self.assertRaises(ValueError):
            build_pes_interpolator(R, E, .17)
        mu = reduced_mass_au(MASS_H1, MASS_H1)
        d = solve_rovibrational_dvr(V, .17, mu, R_max=20., n_grid=320)
        self.assertTrue(d["rotational_cutoff_converged"])
        self.assertEqual(d["J_max_bound"]+1, d["J_first_unbound"])
        self.assertLess(d["max_tail_probability"], d["tail_tolerance"])
        self.assertEqual(d["mass_convention"], MASS_CONVENTION)
        self.assertGreater(d["D_0_rot_cm1"], 0)
        e01 = next(e for v, j, e in d["levels"] if v == 0 and j == 1)
        self.assertAlmostEqual(d["B_0_eff_cm1"], .5*(e01-d["E_00"])*HARTREE_TO_CM1)
        with self.assertRaisesRegex(RuntimeError, "J_hard_limit"):
            solve_rovibrational_dvr(V, .17, mu, J_hard_limit=1, tail_tolerance=1)
        with self.assertRaisesRegex(RuntimeError, "No bound"):
            solve_rovibrational_dvr(V, .17, mu, binding_tolerance=1.)
        with self.assertRaisesRegex(RuntimeError, "boundary"):
            solve_rovibrational_dvr(V, .17, mu, R_max=2., n_grid=80)

    def test_spin_statistics(self):
        levels = [(0, 0, 0.), (0, 1, .00054), (0, 2, .00162)]
        iso = compute_h2_spin_isomer_thermochem(levels, 0., np.array([.1, 298.15]))
        self.assertEqual(iso["x_ortho_eq"][0], 0.)
        self.assertLess(iso["ortho"]["log_Z"][0], -1000.)
        self.assertAlmostEqual(iso["normal"]["S_int_practical_JmolK"][0], .75*R_GAS*math.log(3))
        assert_allclose(iso["equilibrium"]["log_Z"],
                        np.logaddexp(iso["para"]["log_Z"], iso["ortho"]["log_Z"]))
        s = compute_standard_298_properties("H2", 2*MASS_H1, .17, -.01, 0., levels, True)
        for ref in ("E00", "normal_0K"):
            enthalpy = s[f"D0_from_{ref}_kJmol"] + 2.5*R_GAS*.29815 - s[f"U_normal_from_{ref}_kJmol"]
            self.assertAlmostEqual(s["dH_diss_298_norm_kJmol"], enthalpy, places=12)
        for invalid in (0., -1., np.nan, np.inf):
            with self.assertRaises(ValueError):
                compute_h2_spin_isomer_thermochem(levels, 0., [invalid])
            with self.assertRaises(ValueError):
                reduced_mass_au(invalid, 1.)
            with self.assertRaises(ValueError):
                translational_entropy(1., 300., invalid)


class DriverTests(unittest.TestCase):
    def test_failures_and_json(self):
        good = run_uhf(molecule(1, 1.4), 1, 1)
        bad = [("unconverged", dict(good, converged=False, E_tot=-100)),
               ("invalid", dict(good, E_tot=np.nan))]
        with self.assertRaises(RuntimeError):
            _select_uhf(bad, "test")
        self.assertEqual(_select_uhf(bad + [("valid", good)], "test")[0], "valid")
        with self.assertRaises(RuntimeError):
            _require_verifications({"test": {"PASS": False}})
        safe = _json_safe({"missing": np.nan, "ok": np.bool_(True), "values": np.array([1, np.inf])})
        self.assertEqual(json.loads(json.dumps(safe, allow_nan=False)),
                         {"missing": None, "ok": True, "values": [1., None]})

    def test_nested_spaces(self):
        row = dict(E_fci=-1.1, E_uhf=-1.2, E_rhf=-1., E_mp2=-1.3)
        self.assertTrue(variational_checks(row, True)["fc_above_ae_uhf"])
        self.assertTrue(variational_checks(row, True)["fci_le_nested_reference"])
        self.assertFalse(variational_checks(row, False)["fci_le_nested_reference"])
        self.assertFalse(variational_checks(dict(row, E_fci=-.9), True)["fci_le_nested_reference"])


if __name__ == "__main__":
    _limit_threads()
    unittest.main(verbosity=2)
