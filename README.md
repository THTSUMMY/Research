# Research

Remote research workspace hosting reproducible scientific computing projects, codebases, and verification suites.

## Projects

| Project | Topic | Highlights | Entry |
| :--- | :--- | :--- | :--- |
| **AQM_Thermochemistry** | Advanced Quantum Mechanics & Molecular Thermochemistry | Pure-Python first-principles McMurchie–Davidson GTO integrals, RHF/UHF/MP2 & Knowles–Handy FCI, adaptive-$J$ Colbert–Miller sinc-DVR nuclear eigenstates, ortho/para-$\mathrm{H_2}$ vs. $\mathrm{LiH}$ quantum statistical thermochemistry, OriginPro 2025b figures, PowerPoint flowchart, 13 unit tests & 9 automated physics checks | [AQM_Thermochemistry/](AQM_Thermochemistry/README.md) |

---

### Quick Highlights — [AQM_Thermochemistry](AQM_Thermochemistry/README.md)

- **Systems**: Homonuclear $\mathrm{H_2}$ (STO-3G $\to$ cc-pVTZ) and heteronuclear $\mathrm{LiH}$ (STO-3G $\to$ cc-pVDZ) across **223 geometries**.
- **Benchmark accuracy ($\mathrm{H_2}$/cc-pVTZ AE-FCI+DVR vs. NIST/JANAF)**:
  - $\nu_{01} = 4166.5\ \text{cm}^{-1}$ (exp. $4161.2$), $\mathrm{ZPE} = 26.11\ \text{kJ mol}^{-1}$ (exp. $26.06$)
  - $D_0 = 427.36\ \text{kJ mol}^{-1}$ (exp. $432.07$), $\Delta H^\circ_{\mathrm{diss}}(298.15\ \text{K}) = 431.29\ \text{kJ mol}^{-1}$ (JANAF cycle $436.00$)
  - $S^\circ_{298} = 130.71\ \text{J mol}^{-1}\text{K}^{-1}$ (exp. $130.68$), $C_p^\circ(298.15\ \text{K}) = 28.84\ \text{J mol}^{-1}\text{K}^{-1}$ (exp. $28.84$)
- **Verification**: All **13 unit tests** and **9 automated physics checks** pass (Szabo–Ostlund benchmark, analytical $R\to\infty$ RHF error $\frac{1}{2}(J_{11}-J_{12})$, 223/223 SCF convergence & nested variational bounds, exact Coulson–Fischer stability root $R_{\mathrm{CF}} = 2.1797\ a_0$, Slater molecular Virial theorem with direct central finite-difference checks, fixed-$R$ core-correlation diagnostic, adaptive-$J$ DVR & tail probability $<10^{-6}$, low-$T$ Third Law & $\frac{3}{4}R\ln 3$ residual entropy, and high-$T$ $\sigma=2$ emergence $R\ln 2$).
- **Visualization**: Data plots generated natively in **OriginPro 2025b** (`.opju` + 300-DPI PNGs); visual workflow flowchart built natively in **PowerPoint** (`.pptx` + PNG).

## License

See [LICENSE](LICENSE) for details.
