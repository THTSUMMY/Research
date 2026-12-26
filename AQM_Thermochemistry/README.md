# From Second Quantization and Identical-Particle Statistics to Molecular Thermochemistry

First-principles pure-Python computational codebase, OriginPro 2025b data figures, PowerPoint workflow flowchart, and automated verification suite accompanying the *Advanced Quantum Mechanics* research paper:

> **From Second Quantization and Identical-Particle Statistics to Molecular Thermochemistry: Electron Correlation, Anharmonic Zero-Point Energy, and Nuclear Spin Isomerism in $\mathrm{H_2}$ and $\mathrm{LiH}$**

## Overview

This project implements a transparent, end-to-end *ab initio* quantum mechanics $\to$ molecular thermochemistry pipeline across **223 geometries** of $\mathrm{H_2}$ and $\mathrm{LiH}$:

1. **Analytical Gaussian Molecular Integrals (`src/integrals.py`)**: Exact McMurchie–Davidson Hermite Gaussian engine ($S$, $T$, $V$, and 4-index ERIs) for contracted Cartesian and spherical GTOs loaded from official Basis Set Exchange JSON files (`data/basis_sets.json`: STO-3G, 6-31G, 6-31G**, cc-pVDZ, cc-pVTZ).
2. **Second-Quantized Electronic Structure (`src/electronic_structure.py`)**:
   - Restricted Hartree–Fock (`AE-RHF`) with Pulay DIIS, adaptive damping, and level shifting
   - Unrestricted Hartree–Fock (`AE-UHF`) with HOMO–LUMO mixing, antiferromagnetic Superposition of Atomic Densities (SAD) initialization, exact $\langle\hat{S}^2\rangle$, and exact Coulson–Fischer triplet-instability root finding ($R_{\mathrm{CF}} = 2.1797\ a_0$ in $\mathrm{H_2}$/STO-3G)
   - Restricted MP2 perturbation theory
   - Exact Fock-space Full Configuration Interaction (`AE-FCI` and frozen-core `FC-FCI`) using the Knowles–Handy spin-free excitation formalism $\hat{H} = E_{\mathrm{core}} + \sum_{pq}\tilde{h}_{pq}\hat{E}_{pq} + \frac{1}{2}\sum_{pqrs}g_{pqrs}\hat{E}_{pq}\hat{E}_{rs}$, plus exact 1-RDM kinetic/potential expectations for Virial theorem checks
3. **Nuclear Dynamics & Identical-Particle Statistical Thermochemistry (`src/nuclear_thermochem.py`)**:
   - Well-region cubic spline stitched with monotone long-range PCHIP tail interpolation
   - Adaptive-$J$ Colbert–Miller sinc-DVR radial Schrödinger solver ($J_{\max} = 31$ for $\mathrm{H_2}$/cc-pVTZ, $J_{\max} = 57\text{–}58$ for $\mathrm{LiH}$) with boundary tail-probability auditing ($\le 7.3\times 10^{-7}$)
   - Direct-sum quantum partition functions incorporating proton Fermi–Dirac spin symmetry (para-$\mathrm{H_2}$, ortho-$\mathrm{H_2}$, equilibrium-$\mathrm{H_2}$, frozen 3:1 normal-$\mathrm{H_2}$, distinguishable-nuclei control) contrasted with heteronuclear $\mathrm{LiH}$ ($\sigma = 1$), plus a 3-tier matched-temperature comparison (Classical RRHO vs. Quantum-Rotor Pauli RRHO vs. Anharmonic DVR)
4. **Automated Verification Suite (`src/run_all.py`, `src/test_verify.py`, `src/inspect_results.py`)**:
   - **13 unit tests** + **9 end-to-end physics checks**: Szabo–Ostlund $\mathrm{H_2}$/STO-3G benchmark, exact analytical $R\to\infty$ RHF error $\frac{1}{2}(J_{11}-J_{12})$ and FCI size consistency, 223/223 SCF convergence ($<10^{-10}$) and nested variational bounds, Coulson–Fischer stability root, Slater molecular Virial theorem with direct central finite-difference checks, fixed-$R$ core-correlation diagnostic on $\mathrm{LiH}$/6-31G, adaptive-$J$ DVR & tail convergence, low-$T$ Third Law & frozen normal-$\mathrm{H_2}$ residual entropy ($\frac{3}{4}R\ln 3$), and high-$T$ equipartition ($x_{\mathrm{ortho}}\to 3/4$) & classical symmetry number $\sigma = 2$ ($\Delta S \to R\ln 2$)
5. **Publication Visualization (`src/generate_origin_figures.py`, `src/build_flowchart_pptx.py`)**:
   - Data figures rendered natively in **OriginPro 2025b** (1.5 pt 4-sided closed box frame, 1.0 pt data curves, top-right legends) with editable `.opju` project files (`figures_origin/`)
   - Low-text visual workflow flowchart built natively in **PowerPoint** (`figures_ppt/*.pptx`) embedding programmatic mini data plots from `results/all_results.json`

## Repository Structure

```text
AQM_Thermochemistry/
├── README.md
├── requirements.txt
├── data/
│   └── basis_sets.json                     # Official Basis Set Exchange parameters (H, Li)
├── src/
│   ├── integrals.py                        # McMurchie–Davidson GTO integral engine
│   ├── electronic_structure.py             # AE-RHF, AE-UHF, MP2, AE-FCI/FC-FCI & stability solvers
│   ├── nuclear_thermochem.py               # Adaptive-J Colbert–Miller DVR & spin-isomer thermochemistry
│   ├── run_all.py                          # Master 223-geometry driver & 9-check verification suite
│   ├── inspect_results.py                  # Tabular summary & verification report printer
│   ├── test_verify.py                      # 13-test unittest verification suite
│   ├── generate_origin_figures.py          # OriginPro 2025b COM/LabTalk figure & .opju generator
│   ├── build_flowchart_pptx.py             # PowerPoint (.pptx) visual workflow flowchart builder
│   └── build_manuscripts.py                # Automated EN/ZH Word (.docx) manuscript & citation checker
├── figures/
│   ├── fig0_workflow_flowchart.png         # PowerPoint low-text visual workflow flowchart (EN)
│   ├── fig1_pes_correlation.png            # OriginPro 2025b: H2 & LiH PES (RHF/UHF/MP2/FCI)
│   ├── fig2_spin_isomer_cv.png             # OriginPro 2025b: Ortho/para-H2 Cv & symmetry entropy
│   ├── fig3_thermochem_decomposition.png   # OriginPro 2025b: D0 basis & correlation convergence
│   └── fig4_verification_checks.png        # OriginPro 2025b: Virial residual & R -> inf analytic check
├── figures_origin/
│   ├── AQM_Figures_Origin2025b_EN.opju     # Editable OriginPro 2025b project (English)
│   └── AQM_Figures_Origin2025b_ZH.opju     # Editable OriginPro 2025b project (Chinese)
├── figures_ppt/
│   ├── AQM_Flowchart_EN.pptx               # Editable PowerPoint visual flowchart (English)
│   └── AQM_Flowchart_ZH.pptx               # Editable PowerPoint visual flowchart (Chinese)
└── results/
    └── thermochemistry_summary.csv         # Complete 24-row spectroscopic & thermochemical summary table
```

## Quick Reproduction

```bash
pip install -r requirements.txt

# 1. Run 13 automated unit tests (~4 s)
python src/test_verify.py

# 2. Run all 223 geometries, adaptive-J DVR, thermochemistry, and 9 physics checks (~17 s on 8 cores)
python src/run_all.py

# 3. Print full verification & thermochemistry summary tables
python src/inspect_results.py

# 4. Regenerate OriginPro 2025b data figures (.opju + PNGs) and PowerPoint flowcharts (.pptx + PNGs)
#    (requires OriginPro 2025b and Microsoft PowerPoint on Windows)
python src/generate_origin_figures.py
python src/build_flowchart_pptx.py

# 5. Rebuild English and Chinese Word manuscripts and verify sequential citations [1]-[29]
python src/build_manuscripts.py
```

## Key Benchmark Agreement ($\mathrm{H_2}$ cc-pVTZ AE-FCI+DVR vs. NIST/JANAF)

| Property | Computed ($\mathrm{H_2}$ cc-pVTZ AE-FCI+DVR) | NIST / JANAF Exp. |
| :--- | :---: | :---: |
| $R_e$ ($\text{\AA}$) | 0.7426 | 0.7414 |
| $\omega_e$ ($\text{cm}^{-1}$) | 4412.9 | 4401.2 |
| $\nu_{01}$ ($\text{cm}^{-1}$) | 4166.5 | 4161.2 |
| $\mathrm{ZPE}$ ($\text{kJ mol}^{-1}$) | 26.11 | 26.06 |
| $D_0$ ($\text{kJ mol}^{-1}$) | 427.36 | 432.07 |
| $\Delta H^\circ_{\mathrm{diss}}(298.15\text{ K})$ ($\text{kJ mol}^{-1}$) | 431.29 | 436.00 (JANAF cycle) |
| $S^\circ_{298}$ ($\text{J mol}^{-1}\text{ K}^{-1}$) | 130.71 | 130.68 |
| $C_p^\circ(298.15\text{ K})$ ($\text{J mol}^{-1}\text{ K}^{-1}$) | 28.84 | 28.84 |

## Figures Preview

### Pipeline Flowchart (Built in PowerPoint)
![Workflow Flowchart](figures/fig0_workflow_flowchart.png)

### Data Figures (Plotted in OriginPro 2025b)

| PES & Electron Correlation | Spin-Isomer Heat Capacity & Entropy |
| :---: | :---: |
| ![Fig 1](figures/fig1_pes_correlation.png) | ![Fig 2](figures/fig2_spin_isomer_cv.png) |
| **Thermochemical Convergence** | **Physical-Principle Verification** |
| ![Fig 3](figures/fig3_thermochem_decomposition.png) | ![Fig 4](figures/fig4_verification_checks.png) |

## License

Released under the repository license in `THTSUMMY/Research`.
