# From Second Quantization and Identical-Particle Statistics to Molecular Thermochemistry

First-principles pure-Python computational codebase, publication figures, and automated verification suite accompanying the *Advanced Quantum Mechanics* research paper:

> **From Second Quantization and Identical-Particle Statistics to Molecular Thermochemistry: Electron Correlation, Anharmonic Zero-Point Energy, and Nuclear Spin Isomerism in $\mathrm{H_2}$ and $\mathrm{LiH}$**

## Overview

This project implements a transparent, end-to-end *ab initio* quantum mechanics $\to$ molecular thermochemistry pipeline without black-box quantum chemistry dependencies:

1. **Analytical Gaussian Molecular Integrals (`src/integrals.py`)**: Exact McMurchie–Davidson Hermite Gaussian engine ($S$, $T$, $V$, and 4-index ERIs) for contracted Cartesian and spherical GTOs loaded from official Basis Set Exchange JSON files (`data/basis_sets.json`: STO-3G, 6-31G, 6-31G**, cc-pVDZ, cc-pVTZ).
2. **Second-Quantized Electronic Structure (`src/electronic_structure.py`)**:
   - Restricted Hartree–Fock (RHF) with Pulay DIIS and initial Fock damping
   - Unrestricted Hartree–Fock (UHF) with HOMO–LUMO symmetry breaking, antiferromagnetic Superposition of Atomic Densities (SAD) initialization, and exact $\langle\hat{S}^2\rangle$
   - Restricted MP2 perturbation theory
   - Exact Fock-space Full Configuration Interaction (FCI) using the Knowles–Handy spin-free excitation formalism $\hat{H} = E_{\mathrm{core}} + \sum_{pq}\tilde{h}_{pq}\hat{E}_{pq} + \frac{1}{2}\sum_{pqrs}g_{pqrs}\hat{E}_{pq}\hat{E}_{rs}$, plus exact 1-RDM kinetic/potential expectations for Virial theorem checks
3. **Nuclear Dynamics & Identical-Particle Statistical Thermochemistry (`src/nuclear_thermochem.py`)**:
   - Colbert–Miller sinc-DVR radial Schrödinger solver ($J = 0\text{–}45$) for exact anharmonic rovibrational levels $E_{v,J}$ and zero-point energy (ZPE)
   - Direct-sum quantum partition functions incorporating proton Fermi–Dirac spin symmetry (para-$\mathrm{H_2}$, ortho-$\mathrm{H_2}$, equilibrium-$\mathrm{H_2}$, frozen 3:1 normal-$\mathrm{H_2}$, distinguishable-nuclei control) contrasted with heteronuclear $\mathrm{LiH}$ ($\sigma = 1$)
4. **Automated Verification Suite (`src/run_all.py`, `src/test_verify.py`, `src/inspect_results.py`)**:
   - Szabo–Ostlund $\mathrm{H_2}$/STO-3G benchmark ($R = 1.4\ a_0$)
   - Exact analytical $R \to \infty$ RHF error $\frac{1}{2}(J_{11}-J_{12})$ and FCI size consistency
   - All-electron variational principle across all 210 geometries & MP2 non-variational breakdown
   - Slater molecular Virial theorem $2\langle\hat{T}\rangle + \langle\hat{V}\rangle + R\frac{dE}{dR} = 0$
   - Frozen-core vs. all-electron core-correlation audit on $\mathrm{LiH}$/6-31G
   - Low-$T$ Third Law, frozen normal-$\mathrm{H_2}$ residual entropy ($\frac{3}{4}R\ln 3$), high-$T$ equipartition ($x_{\mathrm{ortho}}\to 3/4$), and emergence of classical symmetry number $\sigma = 2$ ($\Delta S \to R\ln 2$)

## Repository Structure

```text
AQM_Thermochemistry/
├── README.md
├── requirements.txt
├── data/
│   └── basis_sets.json                 # Official Basis Set Exchange parameters (H, Li)
├── src/
│   ├── integrals.py                    # McMurchie–Davidson GTO integral engine
│   ├── electronic_structure.py         # RHF, UHF, MP2, and Knowles–Handy FCI solvers
│   ├── nuclear_thermochem.py           # Colbert–Miller DVR & spin-isomer thermochemistry
│   ├── run_all.py                      # Master PES scan, DVR, thermochemistry & verification driver
│   ├── inspect_results.py              # Tabular result & verification summary printer
│   ├── test_verify.py                  # Fast unit benchmark verification script
│   ├── generate_figures.py             # Publication-quality EN/ZH figure generator (300 DPI)
│   └── build_manuscripts.py            # Automated EN/ZH Word (.docx) manuscript & citation checker
├── figures/
│   ├── fig1_pes_correlation.png        # H2 & LiH PES (RHF/UHF/MP2/FCI) + <S^2>
│   ├── fig2_spin_isomer_cv.png         # Ortho/para-H2 heat capacity anomalies & entropy
│   ├── fig3_thermochem_decomposition.png # D0 basis & correlation convergence vs. NIST
│   └── fig4_verification_checks.png    # Virial theorem & R -> inf analytic checks
└── results/
    └── thermochemistry_summary.csv     # Complete spectroscopic & thermochemical summary table
```

## Quick Reproduction

```bash
pip install -r requirements.txt

# 1. Fast unit benchmark (Szabo-Ostlund H2/STO-3G, cc-pVTZ, LiH)
python src/test_verify.py

# 2. Full PES scans, DVR spectra, thermochemistry, and 7 verification checks (~90 s on 8 cores)
python src/run_all.py

# 3. Inspect full numerical tables and regenerate 300-DPI figures
python src/inspect_results.py
python src/generate_figures.py

# 4. Rebuild English and Chinese Word manuscripts and verify sequential citations [1]-[29]
python src/build_manuscripts.py
```

## Key Benchmark Agreement ($\mathrm{H_2}$ cc-pVTZ FCI+DVR vs. NIST/JANAF)

| Property | Computed ($\mathrm{H_2}$ cc-pVTZ FCI+DVR) | NIST / JANAF Exp. |
| :--- | :---: | :---: |
| $R_e$ ($\text{\AA}$) | 0.7426 | 0.7414 |
| $\nu_{01}$ ($\text{cm}^{-1}$) | 4165.1 | 4161.2 |
| $\mathrm{ZPE}$ ($\text{kJ mol}^{-1}$) | 26.10 | 26.06 |
| $D_0$ ($\text{kJ mol}^{-1}$) | 427.37 | 432.07 |
| $\Delta H^\circ_{\mathrm{diss}}(298.15\text{ K})$ ($\text{kJ mol}^{-1}$) | 431.30 | 435.78 |
| $S^\circ_{298}$ ($\text{J mol}^{-1}\text{ K}^{-1}$) | 130.71 | 130.68 |
| $C_p^\circ(298.15\text{ K})$ ($\text{J mol}^{-1}\text{ K}^{-1}$) | 28.84 | 28.84 |

## Figures Preview

| PES & Electron Correlation | Spin-Isomer Heat Capacity & Entropy |
| :---: | :---: |
| ![Fig 1](figures/fig1_pes_correlation.png) | ![Fig 2](figures/fig2_spin_isomer_cv.png) |
| **Thermochemical Convergence** | **Physical-Principle Verification** |
| ![Fig 3](figures/fig3_thermochem_decomposition.png) | ![Fig 4](figures/fig4_verification_checks.png) |

## License

Released under the repository license in `THTSUMMY/Research`.
