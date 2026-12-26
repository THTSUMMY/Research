# Research Workspace

Computational physics and theoretical chemistry research projects.

## Projects

### [`AQM_Thermochemistry/`](./AQM_Thermochemistry/)
**Quantitative Error Decomposition from Electronic Correlation and Orbital Entanglement to Multi-Spin Diatomic Thermochemistry**

- **Four diatomic benchmarks (319 geometries)**: H₂, BeH⁺, LiH, and ⁷Li₂ from minimal `STO-3G` through spherical-harmonic (`5d`, `7f`) `cc-pVTZ`, `cc-pVQZ`, and `cc-pCVDZ` under **CODATA 2022** constants.
- **Electronic structure & entanglement**: Analytical *l* ≤ 3 McMurchie–Davidson integrals (`verify_integrals.py` rotation invariance < 10⁻¹³ *E*_h), Pulay-DIIS RHF/UHF, *O*(*M*⁴) MP2, BLAS-3 matrix-free Davidson AE-FCI/FC-FCI (*N*_det = 64,009 for `cc-pCVDZ`), 1-RDM NOONs & orbital entanglement entropy *S*_vN(*R*), Helgaker CBS(T,Q), and ghost-atom Boys–Bernardi CP-BSSE.
- **Nuclear dynamics & multi-spin statistics**: Adaptive Colbert–Miller radial sinc-DVR (*J*_max ≤ 123, monotone PCHIP tails) across **7 isotopologues** (H₂, HD, D₂, ⁷Li¹H, ⁷Li²H, ⁹Be¹H⁺, ⁷Li₂), three-tier RRHO audits, and 1-bar equilibrium thermal dissociation boundaries α(*T*) up to 2500 K.
- **Verification & publication figures**: **13/13** unit tests and **10/10** automated physics checks pass (~86 s end-to-end); includes OriginPro 2025b `.opju` figure projects and native PowerPoint `.pptx` vector workflow diagrams.