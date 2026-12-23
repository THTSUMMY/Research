# Research

Remote research workspace hosting reproducible scientific computing projects, codebases, and verification suites.

## Projects

| Project | Topic | Highlights | Entry |
| :--- | :--- | :--- | :--- |
| **AQM_Thermochemistry** | Advanced Quantum Mechanics & Molecular Thermochemistry | Pure-Python first-principles McMurchie–Davidson GTO integrals, RHF/UHF/MP2 & Knowles–Handy FCI, Colbert–Miller sinc-DVR nuclear eigenstates, and ortho/para-$\mathrm{H_2}$ vs. $\mathrm{LiH}$ quantum statistical thermochemistry with 7 automated physical-principle verifications | [AQM_Thermochemistry/](AQM_Thermochemistry/README.md) |

---

### Quick Highlights — [AQM_Thermochemistry](AQM_Thermochemistry/README.md)

- **Systems**: Homonuclear $\mathrm{H_2}$ (STO-3G $\to$ cc-pVTZ) and heteronuclear $\mathrm{LiH}$ (STO-3G $\to$ cc-pVDZ).
- **Benchmark accuracy ($\mathrm{H_2}$/cc-pVTZ FCI+DVR vs. NIST/JANAF)**:
  - $\nu_{01} = 4165.1\ \text{cm}^{-1}$ (NIST .2$), $\mathrm{ZPE} = 26.10\ \text{kJ mol}^{-1}$ (NIST .06$)
  -  = 427.37\ \text{kJ mol}^{-1}$ (NIST .07$), ^\circ_{298} = 130.71\ \text{J mol}^{-1}\text{K}^{-1}$ (NIST .68$), ^\circ(298) = 28.84\ \text{J mol}^{-1}\text{K}^{-1}$ (NIST .84$)
- **Verification**: All 7 automated tests pass (Szabo–Ostlund benchmark, analytical \to\infty$ RHF error $\frac{1}{2}(J_{11}-J_{12})$, all-electron variational principle, Slater molecular Virial theorem, frozen-core audit, low-$ Third Law & $\frac{3}{4}R\ln 3$ residual entropy, and high-$ $\sigma=2$ emergence \ln 2$).

## License

See [LICENSE](LICENSE) for details.