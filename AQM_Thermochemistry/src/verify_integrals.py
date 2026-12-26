"""Run python src/verify_integrals.py for the s through f acceptance checks.

Uses the repository BSE coefficients and bohr. If installed, PySCF independently
rebuilds both RHF benchmarks from those same coefficients. No external downloads.
"""
import json
from importlib.util import find_spec
from time import perf_counter

import numpy as np
from scipy.linalg import eigvalsh

from electronic_structure import ao_to_mo, run_fci, run_rhf
from integrals import (ATOMIC_NUMBERS, BASIS_JSON, build_basis, compute_1e_integrals,
                       compute_eri, compute_integrals)

ORIGIN = np.zeros(3)
AXES = (np.array([0., 0., 1.]), np.array([2., -3., 6.]) / 7)
BSE = json.loads(BASIS_JSON.read_text(encoding="utf-8"))


def check_shells():
    for name, data in BSE.items():
        for number in sorted(data["elements"]):
            atoms = [(int(number), ORIGIN)]
            basis = build_basis(atoms, name)
            cart, c, _ = basis
            assert basis.is_spherical == name.startswith("cc-")
            s = c.T @ compute_1e_integrals(cart, atoms)[0] @ c
            err = np.max(np.abs(s.diagonal() - 1))
            print(f"{name:9} Z={number} n={len(s):2} diag={err:.16e}", end="")
            assert err < 1e-13
            f = [j for j, i in enumerate(np.argmax(abs(c), axis=0)) if sum(cart[i].ang) == 3]
            if f:
                assert len(f) == 7
                gram = np.max(abs(s[np.ix_(f, f)] - np.eye(7)))
                print(f" 7f Gram={gram:.16e}", end="")
                assert gram < 1e-13
            print()


def check_counterpoise():
    h = ("H", ORIGIN)
    r = 1.4 * AXES[0]
    name = "cc-pvdz"
    atom = compute_integrals([h], name)
    ghost = compute_integrals([h, ("Bq_H", r)], name)
    explicit = compute_integrals([h, (1, r, 0.)], name)
    n = atom["n_basis"]
    assert ghost["E_nuc"] == explicit["E_nuc"] == 0.0
    assert ghost["nuclear_charges"] == (1, 0)
    assert ghost["basis_atomic_numbers"] == (1, 1)
    for key in ("S", "T", "V", "eri"):
        np.testing.assert_array_equal(ghost[key], explicit[key])
        block = (slice(n),) * atom[key].ndim
        np.testing.assert_array_equal(atom[key], ghost[key][block])
    e, cp = [eigvalsh(x["H_core"], x["S"])[0] for x in (atom, ghost)]
    print(f"H/{name} S block exact, E_nuc=0, E={e:.16f}, E_CP={cp:.16f}, delta={cp-e:.16e}")
    assert cp < e
    for element in ("Li", "Be"):
        g = compute_integrals([h, ("Bq_" + element, r)], "sto-3g")
        assert g["basis_atomic_numbers"] == (1, ATOMIC_NUMBERS[element])
        assert g["nuclear_charges"] == (1, 0) and g["E_nuc"] == 0
        assert g["V"][0, 0] == compute_integrals([h], "sto-3g")["V"][0, 0]


def spectra(ints):
    s, h, g = ints["S"], ints["H_core"], ints["eri"]
    n = len(s)
    out = {key: eigvalsh(ints[key]) for key in ("S", "T", "V", "H_core")}
    out["H_core generalized"] = eigvalsh(h, s)
    # Orthonormal symmetric AO pairs give the entire nonzero spectrum of the
    # n^2 x n^2 Coulomb matrix. The omitted antisymmetric sector is zero.
    i, j = np.tril_indices(n)
    weight = np.sqrt(1.0 + (i != j))
    pair = g[i[:, None], j[:, None], i, j] * weight[:, None] * weight
    out["ERI (ij|kl)"] = eigvalsh(pair)
    # Both electron labels remain distinct in this product-basis AO matrix.
    two = np.kron(h, s) + np.kron(s, h)
    two += g.transpose(0, 2, 1, 3).reshape(n*n, n*n)
    out["1e+2e AO"] = eigvalsh(two, overwrite_a=True)
    return out


def pyscf_rhf(atoms, name):
    """Use local BSE rows, including general contractions, to avoid basis-version drift."""
    from pyscf import gto, scf
    basis = {}
    for symbol, _ in atoms:
        data = BSE[name]["elements"][str(ATOMIC_NUMBERS[symbol])]
        basis[symbol] = []
        for sh in data["electron_shells"]:
            l, = sh["angular_momentum"]  # the two cc reference bases have no SP shells
            rows = zip(sh["exponents"], *sh["coefficients"])
            basis[symbol].append([l, *[list(map(float, row)) for row in rows]])
    mol = gto.Mole()
    mol.precision = 1e-15
    mol.build(atom=atoms, unit="Bohr", basis=basis, cart=False, verbose=0)
    mf = scf.RHF(mol)
    mf.conv_tol = 1e-14
    mf.conv_tol_grad = 1e-10
    mf.direct_scf_tol = 1e-15
    value = mf.kernel()
    assert mf.converged
    return value


def four_electron_fci(ints, mo):
    """All-electron closed-shell check without the M^2 x Ndet intermediate.

    Store coefficients for ordered alpha and beta pairs, C[ij,kl] (i>j, k>l).
    For opposite spins apply the Coulomb operator to one alpha and one beta
    index, then antisymmetrize over both pairs to include all four terms.
    Davidson starts from RHF and targets the lowest root in its symmetry.
    """
    h, _, g = ao_to_mo(ints, mo)
    n = len(h)
    i, j = np.tril_indices(n, -1)
    m = len(i)
    cross = np.ascontiguousarray(g.transpose(0, 2, 1, 3)).reshape(n*n, n*n)
    k, l = i[:, None], j[:, None]
    same = (g[k, i, l, j] - g[k, j, l, i]
            + h[k, i]*(l == j) + h[l, j]*(k == i)
            - h[k, j]*(l == i) - h[l, i]*(k == j))
    coul = np.einsum("iijj->ij", g)
    diag = (same.diagonal()[:, None] + same.diagonal()
            + coul[k, i] + coul[k, j] + coul[l, i] + coul[l, j])

    def apply(c):
        c = c.reshape(m, m)
        tmp = np.zeros((m, n, n))
        tmp[:, i, j], tmp[:, j, i] = c, -c
        full = np.zeros((n, n, n, n))
        full[i, j], full[j, i] = tmp, -tmp
        y = cross @ full.transpose(0, 2, 1, 3).reshape(n*n, n*n)
        y = y.reshape(n, n, n, n).transpose(0, 2, 1, 3)
        diff = y[i, j] - y[j, i]
        return (same @ c + c @ same.T + diff[:, i, j] - diff[:, j, i]).ravel()

    # Retain at most 16 trial and image vectors, then restart at the Ritz vector.
    q = np.empty((16, m*m))
    aq = np.empty_like(q)
    trial = np.zeros(m*m)
    trial[0] = 1
    count = 0
    for _ in range(80):
        if count:
            for _pass in range(2):
                trial -= (q[:count] @ trial) @ q[:count]
        q[count] = trial / np.linalg.norm(trial)
        aq[count] = apply(q[count])
        count += 1
        sub = q[:count] @ aq[:count].T
        roots, vec = np.linalg.eigh((sub + sub.T)*0.5)
        e = roots[0]
        state = vec[:, 0] @ q[:count]
        residual = vec[:, 0] @ aq[:count] - e*state
        err = np.linalg.norm(residual)
        if err < 1e-11:
            return e + ints["E_nuc"], err
        if count == len(q):
            trial = state
            count = 0
        else:
            trial = residual / np.minimum(e - diag.ravel(), -1e-4)
    raise RuntimeError(f"Four-electron CI residual {err}")


def benchmark():
    for symbol, name, distance in (("H", "cc-pvqz", 1.4), ("Li", "cc-pvtz", 5.05)):
        atoms = [(symbol, ORIGIN), (symbol, AXES[0]*distance)]
        basis = build_basis(atoms, name)
        times, eri_times = [], []
        for _ in range(3):
            start = perf_counter()
            ints = compute_integrals(atoms, name)
            times.append(perf_counter() - start)
            assert ints["eri"].shape == (60,)*4
            start = perf_counter()
            eri = compute_eri(basis)
            eri_times.append(perf_counter() - start)
            assert np.array_equal(eri, ints["eri"])
            del ints, eri
        print(f"{symbol}2/{name} warm full builds (s): {times}")
        print(f"{symbol}2/{name} warm ERI only (s): {eri_times}")


def check_rotation(symbol, name, distance, occupied):
    reference = None
    for axis in AXES:
        atoms = [(symbol, ORIGIN), ("H", axis*distance)]
        ints = compute_integrals(atoms, name)
        assert ints["is_spherical"] and ints["harmonic_convention"] == "spherical (5d, 7f)"
        assert np.max(abs(ints["S"].diagonal()-1)) < 1e-13
        values = spectra(ints)
        hf = run_rhf(ints, 2*occupied)
        assert hf["converged"]
        values["RHF"] = hf["E_tot"]
        ci = run_fci(ints, hf["C"], occupied, occupied, n_frozen=occupied-1)
        values["FC-FCI" if occupied == 2 else "AE-FCI"] = ci["E_tot"]
        residual = ci["eigen_residual"]
        if occupied == 2:
            values["AE-FCI"], residual = four_electron_fci(ints, hf["C"])
        molecule = "H2" if symbol == "H" else "LiH"
        print(f"{molecule}/{name} R={distance} axis={axis} RHF={values['RHF']:.16f} "
              f"AE-FCI={values['AE-FCI']:.16f} residual={residual:.4e}")
        if occupied == 2:
            print(f"FC-FCI={values['FC-FCI']:.16f}")
        if reference is None:
            if find_spec("pyscf") is not None:
                external = pyscf_rhf(atoms, name)
                print(f"PySCF RHF={external:.16f} difference={abs(external-hf['E_tot']):.16e}")
                assert abs(external - hf["E_tot"]) < 1e-11
            else:
                print("PySCF unavailable, external RHF comparison skipped")
            reference = values
        else:
            for key in values:
                delta = np.max(abs(values[key] - reference[key]))
                print(f"max |delta| {key:20} {delta:.16e}")
                assert delta < 1e-11, (name, key, delta)
        del ints


def main():
    start = perf_counter()
    first = compute_integrals([("H", ORIGIN), ("H", 1.4 * AXES[0])], "cc-pvqz")
    print(f"H2/cc-pvqz first full build (s), including JIT or cache load: {perf_counter()-start:.7f}")
    del first
    benchmark()
    check_shells()
    check_counterpoise()
    # Cross-check the memory-efficient 4-electron operator against the project solver.
    small = compute_integrals([("Li", ORIGIN), ("H", 3.015 * AXES[0])], "sto-3g")
    mo = run_rhf(small, 4)["C"]
    assert abs(four_electron_fci(small, mo)[0] - run_fci(small, mo, 2, 2)["E_tot"]) < 1e-11
    check_rotation("H", "cc-pvqz", 1.4, 1)
    check_rotation("Li", "cc-pvtz", 3.015, 2)


if __name__ == "__main__":
    main()
