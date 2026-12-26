# First-Principles Error Decomposition from Electronic Correlation to Multi-Spin Diatomic Thermochemistry

A self-contained, fully auditable *ab initio* electronic-structure, anharmonic nuclear dynamics, and molecular statistical thermodynamics framework written in Python (NumPy/SciPy + optional Numba JIT acceleration) under **CODATA 2022** physical constants.

Across **319 nuclear geometries** spanning four chemically distinct diatomic molecules—**H₂** (strong covalent, fermion *I* = 1/2), **BeH⁺** (polar cationic), **LiH** (polar covalent with appreciable core–valence coupling), and **⁷Li₂** (weak, strongly correlated metallic covalent bond, fermion *I* = 3/2)—this repository quantifies error propagation across five coupled physical layers:

1. **Electronic Correlation & 1-RDM Orbital Entanglement**: Analytic spherical-harmonic (`5d`, `7f`) McMurchie–Davidson integrals (*l* ≤ 3), Pulay-DIIS RHF/UHF (with Coulson–Fischer broken-symmetry stability search), *O*(*M*⁴) MP2, exact dense/matrix-free Davidson FCI, and spin-summed 1-RDM natural orbital occupation numbers (NOONs) + von Neumann orbital entanglement entropy *S*_vN(*R*).
2. **Basis-Set Completeness, Helgaker CBS(T,Q) & Counterpoise BSSE**: STO-3G → 6-31G → cc-pVDZ → cc-pVTZ → cc-pVQZ (H₂) convergence, two-point Helgaker *X*⁻³ CBS extrapolation, and ghost-atom (`Bq_*`) Boys–Bernardi counterpoise BSSE across all correlated basis sets.
3. **Core–Valence (CV) Correlation Audit on `cc-pCVDZ`**: Direct 4-electron all-electron (AE-FCI) vs. frozen-core (FC-FCI) matrix-free Davidson comparisons (*N*_det = 64,009) on LiH and BeH⁺, cleanly isolating core–valence bond contraction (Δ*R*_e = −0.0036 Å in LiH) from valence basis truncation.
4. **Adaptive Anharmonic Nuclear Sinc-DVR & 7-Species Multi-Spin Statistics**: Colbert–Miller radial sinc-DVR with monotone PCHIP long-range tails, adaptive *J*_max ≤ 123, and automatic outer-box expansion (`tail prob. < 10⁻⁵`) across seven isotopologues (**H₂**, **HD**, **D₂**, **⁷Li¹H**, **⁷Li²H**, **⁹Be¹H⁺**, **⁷Li₂**), spanning *I* = 1/2 fermions, *I* = 1 bosons, *I* = 3/2 fermions, and distinguishable nuclei.
5. **Three-Tier RRHO Audits & 1-Bar Thermal Dissociation Boundaries**: Direct comparison of Classical RRHO, Quantum RRHO, and exact anharmonic DVR (*S*°₂₉₈ and *C*_{V,int} at 298.15, 1000, and 2000 K), plus 1-bar equilibrium thermal dissociation fractions α(*T*) from 600 to 2500 K.

---

## Headline Quantitative Results

| System | Highest Level | *R*_e (Å) | ω_e (cm⁻¹) | *D*_e (kJ mol⁻¹) | *D*₀ (kJ mol⁻¹) | *S*°₂₉₈ (J mol⁻¹ K⁻¹) | *C*_p°(298 K) | *S*_vN(*R*_e) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **H₂** | AE-FCI / cc-pVQZ | 0.7419 | 4401.2 | 456.59 | 430.52 | 130.69 | 28.84 | 0.2035 |
| **H₂** | Helgaker CBS(T,Q) | — | — | 458.43 | **432.36** (+0.29 vs. exp.) | — | — | — |
| **BeH⁺** | FC-FCI / cc-pVTZ | 1.3185 | 2190.6 | 300.21 | 287.21 | 170.74 | 29.20 | 0.2863 |
| **LiH** | FC-FCI / cc-pVTZ | 1.6084 | 1391.3 | 235.98 | 227.71 | 171.18 | 29.75 | 0.3039 |
| **⁷Li₂** | FC-FCI / cc-pVTZ | 2.7007 | 344.8 | 99.44 | **97.39** (−2.40 vs. exp.) | 197.56 | 36.18 | **0.7528** |

- **Integral Verification**: 19 element/basis normalization checks ≤ 6.7 × 10⁻¹⁶; 4-center `(ffff)` vs. Gauss quadrature ≤ 7.4 × 10⁻¹⁶; 3D rotational invariance 8.9 × 10⁻¹⁶ *E*_h (H₂/cc-pVQZ) and 7.5 × 10⁻¹⁴ *E*_h (LiH/cc-pVTZ).
- **10/10 Automated Physics Checks PASS** & **13/13 Unit Tests PASS** (~86 s end-to-end runtime on a multi-core workstation).

---

## Repository Layout

```text
AQM_Thermochemistry/
├── data/
│   └── basis_sets.json                     # Basis Set Exchange definitions (STO-3G, 6-31G, cc-pV{D,T,Q}Z, cc-pCVDZ)
├── src/
│   ├── integrals.py                        # Analytical l<=3 spherical (5d, 7f) & Cartesian McMurchie-Davidson integrals + ghost Bq
│   ├── verify_integrals.py                 # Normalization, (ffff) quadrature, 3D rotational invariance & timing audit
│   ├── quantum_extensions.py               # BLAS-3 matrix-free Davidson FCI, 1-RDM NOONs/S_vN, multi-spin stats, 1-bar alpha(T)
│   ├── electronic_structure.py             # Pulay-DIIS RHF/UHF, O(M^4) MP2, dense & Davidson FCI, Coulson-Fischer solver
│   ├── nuclear_thermochem.py               # Colbert-Miller sinc-DVR, monotone PCHIP tails, CODATA 2022 thermochemistry
│   ├── run_all.py                          # Full 319-geometry production pipeline & 10 automated verification checks
│   ├── test_verify.py                      # 13 fast unit tests (7f rotation, ghost CP-BSSE, 3e/4e Davidson, Morse DVR, spin limits)
│   ├── inspect_results.py                  # Formatted numerical audit summary printer
│   ├── generate_origin_figures.py          # OriginPro 2025b COM automation for 5 dual-panel figures (EN/ZH + .opju)
│   ├── build_flowchart_pptx.py             # Native PowerPoint (.pptx) research workflow builder with real mini plots
│   └── build_manuscripts.py                # Programmatic EN/ZH ACS Omega manuscript generator with integrity guards
├── results/
│   └── thermochemistry_summary.csv         # Complete 42-row spectroscopic & thermochemical benchmark table
├── figures/                                # Publication figures (300 DPI PNG, OriginPro 2025b + PowerPoint workflow)
├── figures_origin/                         # Native OriginPro 2025b project files (.opju)
├── figures_ppt/                            # Native PowerPoint vector workflow files (.pptx)
└── requirements.txt
```

---

## Quick Reproduction

```bash
pip install -r requirements.txt

# 1. Verify integral kernel (normalization, 4-center ffff quadrature, 3D rotation invariance)
python src/verify_integrals.py

# 2. Run 13 fast unit tests (~2.4 s)
python src/test_verify.py

# 3. Run full 319-geometry calculation & all 10 verification checks (~86 s)
python src/run_all.py

# 4. Print full numerical verification digest
python src/inspect_results.py

# 5. (Windows + OriginPro 2025b + PowerPoint) Regenerate publication figures & workflow slides
python src/generate_origin_figures.py
python src/build_flowchart_pptx.py
```

---

## Dependencies

- Python ≥ 3.10, `numpy`, `scipy`, `matplotlib`, `numba`, `threadpoolctl`
- Optional for figure/manuscript regeneration on Windows: `python-docx`, `python-pptx`, `Pillow`, OriginPro 2025b, Microsoft Office (PowerPoint & Word COM)
