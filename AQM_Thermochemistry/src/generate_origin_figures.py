"""
Generate all 5 publication data figures (10 panels) natively in OriginPro 2025b
via COM + LabTalk automation, saving both:
  - Editable OriginPro 2025b projects (.opju) in figures_origin/
  - High-DPI paired PNG figures in figures/ (English) and figures_zh/ (Chinese)

Enforced styling standards across every panel:
  - Full 4-sided closed box frame (top, bottom, left, right) = 1.5 pt thickness
  - All data curves / bar outlines = 1.0 pt thickness (LabTalk -w 500)
  - Legend placed cleanly in the top-right corner with zero curve overlap
  - Unified Angstrom (A) length units across all internuclear-distance panels
  - Colorblind-safe Okabe-Ito palette + distinct line styles
"""

from __future__ import annotations

import csv
import json
import math
import subprocess
from pathlib import Path
from typing import Dict, List

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
RESULTS_JSON = ROOT / "results" / "all_results.json"
CSV_DIR = ROOT / "results" / "origin_data"
ORIGIN_DIR = ROOT / "figures_origin"
EN_DIR = ROOT / "figures"
ZH_DIR = ROOT / "figures_zh"

HARTREE_TO_KJMOL = 2625.499639479163
BOHR_ANG = 0.529177210544
R_GAS = 8.31446261815324


def _write_csv(path: Path, headers: List[str], cols: List[List]):
    path.parent.mkdir(parents=True, exist_ok=True)
    n = len(cols[0])
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        for i in range(n):
            row = []
            for c in cols:
                v = c[i]
                if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
                    row.append("")
                else:
                    row.append(v)
            w.writerow(row)


def _pad_cols(col_list: List[List]) -> List[List]:
    nmax = max(len(c) for c in col_list)
    return [list(c) + [None] * (nmax - len(c)) for c in col_list]


def export_csv_datasets(data: dict) -> Dict[str, Path]:
    """Export all 10 Origin-ready CSV tables from results/all_results.json."""
    paths: Dict[str, Path] = {}
    pes = data["pes"]

    # Fig 1a: Multi-molecule PES curves (H2/cc-pVQZ, BeH+/cc-pVTZ, LiH/cc-pVTZ, Li2/cc-pVTZ + H2/RHF)
    def _pes_xy(mol, bas, key="E_fci", rmax_bohr=12.5):
        rows = [r for r in pes[mol][bas] if r["R"] <= rmax_bohr]
        einf = pes[mol][bas][-1]["E_fci"]
        return [r["R"] * BOHR_ANG for r in rows], [(r[key] - einf) * HARTREE_TO_KJMOL for r in rows]

    rx_h2, y_h2 = _pes_xy("H2", "cc-pvqz", "E_fci", 12.5)
    _, y_h2_rhf = _pes_xy("H2", "cc-pvqz", "E_rhf", 12.5)
    rx_beh, y_beh = _pes_xy("BeH+", "cc-pvtz", "E_fci", 12.5)
    rx_lih, y_lih = _pes_xy("LiH", "cc-pvtz", "E_fci", 12.5)
    rx_li2, y_li2 = _pes_xy("Li2", "cc-pvtz", "E_fci", 12.5)
    paths["fig1a"] = CSV_DIR / "fig1a_4mol_pes.csv"
    _write_csv(
        paths["fig1a"],
        ["R_h2", "H2_FCI", "H2_RHF", "R_beh", "BeHp_FCI", "R_lih", "LiH_FCI", "R_li2", "Li2_FCI", "Zero"],
        _pad_cols([rx_h2, y_h2, y_h2_rhf, rx_beh, y_beh, rx_lih, y_lih, rx_li2, y_li2, [0.0] * len(rx_h2)]),
    )

    # Fig 1b: 1-RDM Single-orbital von Neumann entanglement entropy S_vN(R) across all 4 molecules (in Angstrom)
    def _svn_xy(mol, bas, rmax_bohr=15.5):
        rows = [r for r in pes[mol][bas] if r["R"] <= rmax_bohr]
        return [r["R"] * BOHR_ANG for r in rows], [r["S_vN"] for r in rows]

    sx_h2, sy_h2 = _svn_xy("H2", "cc-pvqz", 16.5)
    sx_beh, sy_beh = _svn_xy("BeH+", "cc-pvtz", 16.5)
    sx_lih, sy_lih = _svn_xy("LiH", "cc-pvtz", 16.5)
    sx_li2, sy_li2 = _svn_xy("Li2", "cc-pvtz", 16.5)
    lim_2ln2 = 2.0 * math.log(2.0)
    paths["fig1b"] = CSV_DIR / "fig1b_entanglement_svn.csv"
    _write_csv(
        paths["fig1b"],
        ["R_h2", "S_H2", "R_beh", "S_BeHp", "R_lih", "S_LiH", "R_li2", "S_Li2", "Limit_2ln2"],
        _pad_cols([sx_h2, sy_h2, sx_beh, sy_beh, sx_lih, sy_lih, sx_li2, sy_li2, [lim_2ln2] * len(sx_h2)]),
    )

    # Fig 2a: Multi-spin & isotopologue internal heat capacity C_V,int / R (T in [8, 2500] K)
    tc = data["temperature_curves"]
    ic = tc["isotopologue_curves"]
    T = np.array(tc["T"])
    m2a = (T >= 8.0) & (T <= 2500.0)
    paths["fig2a"] = CSV_DIR / "fig2a_multispin_cv.csv"
    _write_csv(
        paths["fig2a"],
        ["T_K", "H2_eq", "H2_para", "D2_ortho", "D2_eq", "HD", "LiH", "Li2"],
        [
            T[m2a].tolist(),
            (np.array(tc["h2_eq_CV"])[m2a] / R_GAS).tolist(),
            (np.array(tc["h2_para_CV"])[m2a] / R_GAS).tolist(),
            (np.array(ic["D2"]["even_CV"])[m2a] / R_GAS).tolist(),
            (np.array(ic["D2"]["eq_CV"])[m2a] / R_GAS).tolist(),
            (np.array(ic["HD"]["eq_CV"])[m2a] / R_GAS).tolist(),
            (np.array(tc["lih_CV"])[m2a] / R_GAS).tolist(),
            (np.array(ic["7Li2"]["eq_CV"])[m2a] / R_GAS).tolist(),
        ],
    )

    # Fig 2b: Symmetry-number entropy & fermion/boson frozen residual entropies (T in [5, 1000] K)
    m2b = (T >= 5.0) & (T <= 1000.0)
    s_sig_R = (np.array(tc["h2_dist_S_prac"]) - np.array(tc["h2_eq_S_prac"])) / R_GAS
    s_h2_norm_diff = (np.array(tc["h2_normal_S_prac"]) - np.array(tc["h2_eq_S_prac"])) / R_GAS
    s_d2_norm_diff = (np.array(ic["D2"]["norm_S_prac"]) - np.array(ic["D2"]["eq_S_prac"])) / R_GAS
    paths["fig2b"] = CSV_DIR / "fig2b_spin_entropy.csv"
    _write_csv(
        paths["fig2b"],
        ["T_K", "x_ortho_H2", "dS_sigma2_R", "H2_norm_minus_eq_R", "D2_norm_minus_eq_R", "Limit_ln2"],
        [
            T[m2b].tolist(),
            np.array(tc["h2_x_ortho"])[m2b].tolist(),
            s_sig_R[m2b].tolist(),
            s_h2_norm_diff[m2b].tolist(),
            s_d2_norm_diff[m2b].tolist(),
            [math.log(2.0) for _ in range(int(np.sum(m2b)))],
        ],
    )

    # Fig 3a: H2 D0 Basis-set convergence up to cc-pVQZ & Helgaker CBS(T,Q) vs Exp
    rows_s = data["summary_table"]
    nist = data["nist_ref"]

    def _get(mol, bas, meth):
        for r in rows_s:
            if r["molecule"] == mol and r["basis"] == bas and r["method"].endswith(meth):
                return r
        raise KeyError((mol, bas, meth))

    cbs = data["cbs_extrapolation"]
    h2_exp_d0 = nist["H2"]["D_0_kJmol"]
    paths["fig3a"] = CSV_DIR / "fig3a_h2_cbs_d0.csv"
    _write_csv(
        paths["fig3a"],
        ["Method_Label", "D0_kJmol", "Exp_Ref"],
        [
            ["RHF/QZ", "STO-3G", "6-31G", "DZ", "TZ", "QZ", "CBS", "Exp."],
            [
                _get("H2", "cc-pvqz", "RHF")["D_0_kJmol"],
                _get("H2", "sto-3g", "FCI")["D_0_kJmol"],
                _get("H2", "6-31g", "FCI")["D_0_kJmol"],
                _get("H2", "cc-pvdz", "FCI")["D_0_kJmol"],
                _get("H2", "cc-pvtz", "FCI")["D_0_kJmol"],
                _get("H2", "cc-pvqz", "FCI")["D_0_kJmol"],
                cbs["H2_CBS_TQ"]["D0_CBS_TQ_kJmol"],
                h2_exp_d0,
            ],
            [h2_exp_d0] * 8,
        ],
    )

    # Fig 3b: 4-Molecule Correlation Recovery (De: RHF vs Best FCI vs Literature Benchmark)
    paths["fig3b"] = CSV_DIR / "fig3b_4mol_de_recovery.csv"
    _write_csv(
        paths["fig3b"],
        ["Molecule", "RHF_De", "FCI_De", "Ref_De"],
        [
            ["H2 (QZ)", "BeH+ (TZ)", "LiH (TZ)", "7Li2 (TZ)"],
            [
                _get("H2", "cc-pvqz", "RHF")["D_e_kJmol"],
                _get("BeH+", "cc-pvtz", "RHF")["D_e_kJmol"],
                _get("LiH", "cc-pvtz", "RHF")["D_e_kJmol"],
                _get("Li2", "cc-pvtz", "RHF")["D_e_kJmol"],
            ],
            [
                _get("H2", "cc-pvqz", "FCI")["D_e_kJmol"],
                _get("BeH+", "cc-pvtz", "FCI")["D_e_kJmol"],
                _get("LiH", "cc-pvtz", "FCI")["D_e_kJmol"],
                _get("Li2", "cc-pvtz", "FCI")["D_e_kJmol"],
            ],
            [
                nist["H2"]["D_e_kJmol"],
                nist["BeH+"]["D_e_kJmol"],
                nist["LiH"]["D_e_kJmol"],
                nist["Li2"]["D_e_kJmol"],
            ],
        ],
    )

    # Fig 4a: Molecular Virial Residual vs R (Angstrom) across STO-3G, cc-pVDZ, cc-pVTZ, cc-pVQZ
    vt = data["verifications"]["5_virial_theorem_and_fd"]["by_basis"]
    paths["fig4a"] = CSV_DIR / "fig4a_virial_res.csv"
    _write_csv(
        paths["fig4a"],
        ["R_A", "STO3G", "cc_pVDZ", "cc_pVTZ", "cc_pVQZ", "Zero"],
        [
            vt["H2_sto-3g"]["R_ang"],
            vt["H2_sto-3g"]["residual"],
            vt["H2_cc-pvdz"]["residual"],
            vt["H2_cc-pvtz"]["residual"],
            vt["H2_cc-pvqz"]["residual"],
            [0.0] * len(vt["H2_sto-3g"]["R_ang"]),
        ],
    )

    # Fig 4b: Analytical R->inf (1/2 J11 = 0.3873 Eh) vs finite-R Coulomb tail (1/2(J11 - 1/R)) in Angstrom!
    sto_rows = [r for r in pes["H2"]["sto-3g"] if r["R"] <= 12.5]
    e2h = 2.0 * data["atom_refs"]["sto-3g"]["E_H"]
    v2 = data["verifications"]["2_analytic_RHF_dissociation_H2_STO3G"]
    half_j11 = v2["analytic_R_inf_half_J11_au"]
    R_ang_4b = [r["R"] * BOHR_ANG for r in sto_rows]
    asy_vals = [(half_j11 - 0.5 / r["R"]) if r["R"] >= 2.4 else None for r in sto_rows]
    paths["fig4b"] = CSV_DIR / "fig4b_dissoc_limit_ang.csv"
    _write_csv(
        paths["fig4b"],
        ["R_A", "RHF_err", "Analytic_tail", "UHF_err", "FCI_err", "R_inf_limit"],
        [
            R_ang_4b,
            [r["E_rhf"] - e2h for r in sto_rows],
            asy_vals,
            [r["E_uhf"] - e2h for r in sto_rows],
            [r["E_fci"] - e2h for r in sto_rows],
            [half_j11] * len(sto_rows),
        ],
    )

    # Fig 5a: 1-Bar Ideal-Gas Equilibrium Thermal Dissociation alpha(T) (%) across 500..2500 K (fine smooth curve!)
    # Recompute fine curve cleanly from exact DVR partition functions or smooth interpolation of our exact points
    import sys
    sys.path.insert(0, str(ROOT / "src"))
    from nuclear_thermochem import build_pes_interpolator, reduced_mass_au, MASS_H1, MASS_LI7, HARTREE_TO_CM1
    from quantum_extensions import generalized_spin_thermochemistry, thermal_dissociation_equilibrium
    from run_all import _solve_dvr_adaptive_box

    T_alpha = np.linspace(600.0, 2500.0, 77).tolist()
    alpha_cols = {}
    for mol, bas, d0_ref, homo, spin_I, mA, mB, rng in [
        ("H2", "cc-pvqz", 432.07, True, 0.5, MASS_H1, MASS_H1, (0.45, 24.0)),
        ("LiH", "cc-pvtz", 234.35, False, 0.0, MASS_LI7, MASS_H1, (1.40, 28.0)),
        ("Li2", "cc-pvtz", 99.789, True, 1.5, MASS_LI7, MASS_LI7, (3.10, 42.0)),
    ]:
        rows_m = pes[mol][bas]
        R_m = np.array([r["R"] for r in rows_m])
        E_m = np.array([r["E_fci"] for r in rows_m])
        vf, _, _, _, _ = build_pes_interpolator(R_m, E_m, float(E_m[-1]))
        dvr = _solve_dvr_adaptive_box(vf, float(E_m[-1]), reduced_mass_au(mA, mB), rng[0], rng[1], n_grid=360)
        lvl_J: Dict[int, List[float]] = {}
        e00 = float(dvr["E_00"])
        for _, j, e_au in dvr["levels"]:
            lvl_J.setdefault(j, []).append((e_au - e00) * HARTREE_TO_CM1)
        th_a = generalized_spin_thermochemistry(lvl_J, np.array(T_alpha), mA, mB, homo, spin_I)
        z_map = {T_alpha[k]: float(th_a["eq"]["Z_prac"][k]) for k in range(len(T_alpha))}
        eq_res = thermal_dissociation_equilibrium(T_alpha, d0_ref, lambda t: z_map[t], mA, mB, homo, 2, 2, 1, 1.0)
        alpha_cols[mol] = [r["alpha"] * 100.0 for r in eq_res]

    paths["fig5a"] = CSV_DIR / "fig5a_thermal_dissoc_alpha.csv"
    _write_csv(
        paths["fig5a"],
        ["T_K", "H2_pct", "LiH_pct", "Li2_pct", "Threshold_5pct"],
        [T_alpha, alpha_cols["H2"], alpha_cols["LiH"], alpha_cols["Li2"], [5.0] * len(T_alpha)],
    )

    # Fig 5b: Boys-Bernardi CP-BSSE & Core-Valence Error Decomposition across correlated bases (kJ/mol)
    cp = data["cp_bsse"]
    paths["fig5b"] = CSV_DIR / "fig5b_bsse_cv.csv"
    _write_csv(
        paths["fig5b"],
        ["System", "BSSE_kJmol"],
        [
            ["H2/DZ", "H2/TZ", "H2/QZ", "LiH/DZ", "LiH/TZ", "LiH/CV", "BeH+/DZ", "BeH+/TZ", "Li2/TZ"],
            [
                cp["H2_cc-pvdz"]["BSSE_kJmol"],
                cp["H2_cc-pvtz"]["BSSE_kJmol"],
                cp["H2_cc-pvqz"]["BSSE_kJmol"],
                cp["LiH_cc-pvdz_FC"]["BSSE_kJmol"],
                cp["LiH_cc-pvtz_FC"]["BSSE_kJmol"],
                cp["LiH_cc-pcvdz_AE"]["BSSE_kJmol"],
                cp["BeH+_cc-pvdz_FC"]["BSSE_kJmol"],
                cp["BeH+_cc-pvtz_FC"]["BSSE_kJmol"],
                cp["Li2_cc-pvtz_FC"]["BSSE_kJmol"],
            ],
        ],
    )

    return paths


def build_labtalk_for_lang(paths: Dict[str, Path], data: dict, lang: str, panel_dir: Path) -> List[str]:
    """Build OriginPro 2025b LabTalk commands for all 10 panels (1.5 pt box, 1.0 pt curves, top-right legends)."""
    panel_dir.mkdir(parents=True, exist_ok=True)
    vt = data["verifications"]["5_virial_theorem_and_fd"]["by_basis"]
    nist = data["nist_ref"]
    pdir_str = str(panel_dir)
    cmds: List[str] = ["doc -s;"]

    def common_frame(xfrom, xto, xinc, yfrom, yto, yinc, xlabel, ylabel, log_x=False, skip_x=False):
        out: List[str] = []
        if not skip_x:
            out.append(f"layer.x.type = {2 if log_x else 0};")
            out.append(f"layer.x.from = {xfrom}; layer.x.to = {xto};")
            if not log_x and xinc is not None:
                out.append(f"layer.x.inc = {xinc};")
        out += [
            f"layer.y.from = {yfrom}; layer.y.to = {yto}; layer.y.inc = {yinc};",
            "layer.x.thickness = 1.5; layer.x2.thickness = 1.5;",
            "layer.y.thickness = 1.5; layer.y2.thickness = 1.5;",
            f'xb.text$ = "{xlabel}"; xb.fsize = 20;',
            f'yl.text$ = "{ylabel}"; yl.fsize = 20;',
        ]
        if lang == "en":
            out += ['xb.font = font("Times New Roman");', 'yl.font = font("Times New Roman");']
        return out

    def place_legend_top_right(x_frac=0.73, y_frac=0.84, fsize=11, log_x=False):
        if log_x:
            x_expr = f"10^(log10(layer.x.from) + {x_frac}*(log10(layer.x.to) - log10(layer.x.from)))"
        else:
            x_expr = f"layer.x.from + {x_frac}*(layer.x.to - layer.x.from)"
        y_expr = f"layer.y.from + {y_frac}*(layer.y.to - layer.y.from)"
        out = [
            "legend -s;",
            f"legend.fsize = {fsize};",
            "legend.background = 1;",
            f"legend.x = {x_expr};",
            f"legend.y = {y_expr};",
        ]
        if lang == "en":
            out.append('legend.font = font("Times New Roman");')
        return out

    xl_R = r"\f:SimSun(核间距) \i(R) (Å)" if lang == "zh" else r"Internuclear distance \i(R) (Å)"
    xl_T = r"\f:SimSun(温度) \i(T) (K)" if lang == "zh" else r"Temperature \i(T) (K)"

    # PANEL 1a: 4-Molecule FCI PES + H2 RHF comparison
    yl1a = r"\i(E)(\i(R)) − \i(E)\-(FCI)(∞) (kJ mol\+(-1))"
    c1a = (
        ["H\\-(2) cc-pVQZ (AE-FCI)", "H\\-(2) cc-pVQZ (RHF)", "BeH\\+(+) cc-pVTZ (FC-FCI)", "LiH cc-pVTZ (FC-FCI)", "Li\\-(2) cc-pVTZ (FC-FCI)", "解离阈值 (0)"]
        if lang == "zh" else
        ["H\\-(2) cc-pVQZ (AE-FCI)", "H\\-(2) cc-pVQZ (RHF)", "BeH\\+(+) cc-pVTZ (FC-FCI)", "LiH cc-pVTZ (FC-FCI)", "Li\\-(2) cc-pVTZ (FC-FCI)", "Dissociation (0)"]
    )
    cmds += [
        "newbook;",
        f'impASC fname:="{paths["fig1a"]}" options.ImpMode:=4;',
        "wks.col1.type=4; wks.col4.type=4; wks.col6.type=4; wks.col8.type=4;",
        f'col(2)[L]$="{c1a[0]}"; col(3)[L]$="{c1a[1]}"; col(5)[L]$="{c1a[2]}"; col(7)[L]$="{c1a[3]}"; col(9)[L]$="{c1a[4]}"; col(10)[L]$="{c1a[5]}";',
        "plotxy iy:=((1,2),(1,3),(4,5),(6,7),(8,9),(1,10)) plot:=200 ogl:=<new template:=line>;",
        "layer -gu;",
        "layer.plot=1; set %C -w 500; set %C -c color(0,114,178); set %C -d 0;",
        "layer.plot=2; set %C -w 500; set %C -c color(213,94,0); set %C -d 1;",
        "layer.plot=3; set %C -w 500; set %C -c color(0,158,115); set %C -d 0;",
        "layer.plot=4; set %C -w 500; set %C -c color(204,121,167); set %C -d 3;",
        "layer.plot=5; set %C -w 500; set %C -c color(230,159,0); set %C -d 0;",
        "layer.plot=6; set %C -w 500; set %C -c color(130,130,130); set %C -d 2;",
        *common_frame(0.3, 6.5, 1.0, -500, 1180, 250, xl_R, yl1a),
        *place_legend_top_right(0.73, 0.83, fsize=11),
        f'expGraph type:=png filename:="panel_1a" path:="{pdir_str}" overwrite:=replace tr1.Unit:=2 tr1.Width:=1600;',
    ]

    # PANEL 1b: 1-RDM Entanglement Entropy S_vN(R) across all 4 molecules
    yl1b = r"\f:SimSun(单轨道冯·诺依曼纠缠熵) \i(S)\-(vN)(\i(R))" if lang == "zh" else r"Orbital Entanglement Entropy \i(S)\-(vN)(\i(R))"
    c1b = (
        ["H\\-(2) cc-pVQZ", "BeH\\+(+) cc-pVTZ", "LiH cc-pVTZ", "Li\\-(2) cc-pVTZ", "最大纠缠极限 2 ln 2 = 1.386"]
        if lang == "zh" else
        ["H\\-(2) cc-pVQZ", "BeH\\+(+) cc-pVTZ", "LiH cc-pVTZ", "Li\\-(2) cc-pVTZ", "Max entanglement 2 ln 2"]
    )
    cmds += [
        "newbook;",
        f'impASC fname:="{paths["fig1b"]}" options.ImpMode:=4;',
        "wks.col1.type=4; wks.col3.type=4; wks.col5.type=4; wks.col7.type=4;",
        f'col(2)[L]$="{c1b[0]}"; col(4)[L]$="{c1b[1]}"; col(6)[L]$="{c1b[2]}"; col(8)[L]$="{c1b[3]}"; col(9)[L]$="{c1b[4]}";',
        "plotxy iy:=((1,2),(3,4),(5,6),(7,8),(1,9)) plot:=200 ogl:=<new template:=line>;",
        "layer -gu;",
        "layer.plot=1; set %C -w 500; set %C -c color(0,114,178); set %C -d 0;",
        "layer.plot=2; set %C -w 500; set %C -c color(0,158,115); set %C -d 1;",
        "layer.plot=3; set %C -w 500; set %C -c color(204,121,167); set %C -d 3;",
        "layer.plot=4; set %C -w 500; set %C -c color(213,94,0); set %C -d 0;",
        "layer.plot=5; set %C -w 500; set %C -c color(90,90,90); set %C -d 2;",
        *common_frame(0.3, 8.2, 1.0, 0.0, 2.05, 0.4, xl_R, yl1b),
        *place_legend_top_right(0.72, 0.85, fsize=11),
        f'expGraph type:=png filename:="panel_1b" path:="{pdir_str}" overwrite:=replace tr1.Unit:=2 tr1.Width:=1600;',
    ]

    # PANEL 2a: Fermion (H2 I=1/2, Li2 I=3/2) vs Boson (D2 I=1) vs Distinguishable (HD, LiH) CV/R
    yl2a = r"\f:SimSun(内定容热容) \i(C)\-(V,int) / \i(R)" if lang == "zh" else r"Internal Heat Capacity \i(C)\-(V,int) / \i(R)"
    c2a = (
        ["H\\-(2) 平衡态 (费米子 I=1/2)", "H\\-(2) 纯仲氢 (偶J)", "D\\-(2) 纯正氘 (玻色子 I=1)", "D\\-(2) 平衡态 (2:1)", "HD (可分辨 σ=1)", "LiH (异核 σ=1)", "Li\\-(2) (费米子 I=3/2)"]
        if lang == "zh" else
        ["H\\-(2) eq. (fermion I=1/2)", "Para-H\\-(2) (even J)", "Ortho-D\\-(2) (boson I=1)", "D\\-(2) eq. (2:1)", "HD (disting. σ=1)", "LiH (heteronuc.)", "7Li\\-(2) (fermion I=3/2)"]
    )
    cmds += [
        "newbook;",
        f'impASC fname:="{paths["fig2a"]}" options.ImpMode:=4;',
        f'col(2)[L]$="{c2a[0]}"; col(3)[L]$="{c2a[1]}"; col(4)[L]$="{c2a[2]}"; col(5)[L]$="{c2a[3]}"; col(6)[L]$="{c2a[4]}"; col(7)[L]$="{c2a[5]}"; col(8)[L]$="{c2a[6]}";',
        "plotxy iy:=(1,2:8) plot:=200 ogl:=<new template:=line>;",
        "layer -gu;",
        "layer.plot=1; set %C -w 500; set %C -c color(213,94,0); set %C -d 0;",
        "layer.plot=2; set %C -w 500; set %C -c color(0,114,178); set %C -d 0;",
        "layer.plot=3; set %C -w 500; set %C -c color(0,158,115); set %C -d 1;",
        "layer.plot=4; set %C -w 500; set %C -c color(86,180,233); set %C -d 3;",
        "layer.plot=5; set %C -w 500; set %C -c color(120,120,120); set %C -d 2;",
        "layer.plot=6; set %C -w 500; set %C -c color(204,121,167); set %C -d 1;",
        "layer.plot=7; set %C -w 500; set %C -c color(230,159,0); set %C -d 0;",
        *common_frame(8, 2500, None, -0.05, 3.85, 0.5, xl_T, yl2a, log_x=True),
        *place_legend_top_right(0.68, 0.84, fsize=10, log_x=True),
        f'expGraph type:=png filename:="panel_2a" path:="{pdir_str}" overwrite:=replace tr1.Unit:=2 tr1.Width:=1600;',
    ]

    # PANEL 2b: Ortho fraction & Fermion/Boson residual & symmetry entropy fingerprints
    yl2b = r"\f:SimSun(无量纲) \i(x)\-(ortho) \f:SimSun(与熵差) Δ\i(S)/\i(R)" if lang == "zh" else r"Dimensionless \i(x)\-(ortho) and Δ\i(S) / \i(R)"
    c2b = (
        ["H\\-(2) 正氢分数 x\\-(ortho)", "对称数熵差 (S\\-(dist)−S\\-(eq)\\+(prac))/R", "H\\-(2) 常态−平衡 ΔS/R (→2.21)", "D\\-(2) 常态−平衡 ΔS/R (→0.77)", "经典对称数极限 ln 2"]
        if lang == "zh" else
        ["H\\-(2) ortho fraction x\\-(ortho)", "(S\\-(dist)−S\\-(eq)\\+(prac))/R → ln 2", "H\\-(2) (S\\-(norm)−S\\-(eq))/R → 2.21", "D\\-(2) (S\\-(norm)−S\\-(eq))/R → 0.77", "Symmetry limit ln 2"]
    )
    cmds += [
        "newbook;",
        f'impASC fname:="{paths["fig2b"]}" options.ImpMode:=4;',
        f'col(2)[L]$="{c2b[0]}"; col(3)[L]$="{c2b[1]}"; col(4)[L]$="{c2b[2]}"; col(5)[L]$="{c2b[3]}"; col(6)[L]$="{c2b[4]}";',
        "plotxy iy:=(1,2:6) plot:=200 ogl:=<new template:=line>;",
        "layer -gu;",
        "layer.plot=1; set %C -w 500; set %C -c color(0,114,178); set %C -d 0;",
        "layer.plot=2; set %C -w 500; set %C -c color(213,94,0); set %C -d 1;",
        "layer.plot=3; set %C -w 500; set %C -c color(0,158,115); set %C -d 0;",
        "layer.plot=4; set %C -w 500; set %C -c color(204,121,167); set %C -d 3;",
        "layer.plot=5; set %C -w 500; set %C -c color(110,110,110); set %C -d 2;",
        *common_frame(5, 1000, None, -0.05, 3.05, 0.5, xl_T, yl2b, log_x=True),
        *place_legend_top_right(0.67, 0.82, fsize=10, log_x=True),
        f'expGraph type:=png filename:="panel_2b" path:="{pdir_str}" overwrite:=replace tr1.Unit:=2 tr1.Width:=1600;',
    ]

    # PANEL 3a: H2 D0 Convergence to QZ & CBS(T,Q)
    h2_exp = nist["H2"]["D_0_kJmol"]
    xl3a = r"\f:SimSun(方法与基组 (H\-(2)))" if lang == "zh" else r"Method / Basis Set (H\-(2))"
    yl3a = r"\f:SimSun(0 K 键解离能) \i(D)\-(0) (kJ mol\+(-1))" if lang == "zh" else r"0 K Dissociation Energy \i(D)\-(0) (kJ mol\+(-1))"
    l_d0 = r"计算值 \i(D)\-(0)" if lang == "zh" else r"Computed \i(D)\-(0)"
    l_ref_h2 = f"实验基准 ({h2_exp:.1f})" if lang == "zh" else f"Exp. Ref. ({h2_exp:.1f})"
    cmds += [
        "newbook;",
        f'impASC fname:="{paths["fig3a"]}" options.ImpMode:=4;',
        "string bk$ = %H;",
        f'col(2)[L]$="{l_d0}"; col(3)[L]$="{l_ref_h2}";',
        "plotxy iy:=(1,2) plot:=203 ogl:=<new template:=column>;",
        "string gname$ = %H;",
        "set %C -c color(30,60,100); set %C -w 500;",
        "plotxy iy:=[%(bk$)]1!(1,3) plot:=200 ogl:=[%(gname$)]1!;",
        "layer.plot=2; set %C -w 500; set %C -c color(0,158,115); set %C -d 1;",
        *common_frame(0, 9, 1, 0, 680, 100, xl3a, yl3a, skip_x=True),
        *place_legend_top_right(0.74, 0.87, fsize=11),
        f'expGraph type:=png filename:="panel_3a" path:="{pdir_str}" overwrite:=replace tr1.Unit:=2 tr1.Width:=1600;',
    ]

    # PANEL 3b: 4-Molecule Correlation Recovery (Grouped Column: RHF vs Best FCI vs Ref De)
    xl3b = r"\f:SimSun(双原子体系与最高基组)" if lang == "zh" else "Diatomic System (Best Basis)"
    yl3b = r"\f:SimSun(电子势阱深度) \i(D)\-(e) (kJ mol\+(-1))" if lang == "zh" else r"Well Depth \i(D)\-(e) (kJ mol\+(-1))"
    c3b = (["RHF 平均场", "精确 FCI", "文献/实验基准"] if lang == "zh" else ["RHF (mean-field)", "Exact FCI", "Benchmark Ref."])
    cmds += [
        "newbook;",
        f'impASC fname:="{paths["fig3b"]}" options.ImpMode:=4;',
        f'col(2)[L]$="{c3b[0]}"; col(3)[L]$="{c3b[1]}"; col(4)[L]$="{c3b[2]}";',
        "plotxy iy:=(1,2:4) plot:=203 ogl:=<new template:=column>;",
        *common_frame(0, 5, 1, 0, 620, 100, xl3b, yl3b, skip_x=True),
        *place_legend_top_right(0.73, 0.87, fsize=11),
        f'expGraph type:=png filename:="panel_3b" path:="{pdir_str}" overwrite:=replace tr1.Unit:=2 tr1.Width:=1600;',
    ]

    # PANEL 4a: Molecular Virial Residual vs R (Angstrom) across STO-3G, DZ, TZ, QZ
    yl4a = r"\f:SimSun(维里残差) 2<\i(T)>+<\i(V)>+\i(R)d\i(E)/d\i(R) (\i(E)\-(h))" if lang == "zh" else r"Virial Residual 2<\i(T)>+<\i(V)>+\i(R)d\i(E)/d\i(R) (\i(E)\-(h))"
    l_ex0 = "精确维里极限 (0)" if lang == "zh" else "Exact Virial limit (0)"
    cmds += [
        "newbook;",
        f'impASC fname:="{paths["fig4a"]}" options.ImpMode:=4;',
        f'col(2)[L]$="STO-3G (−V/T={vt["H2_sto-3g"]["virial_ratio_Re"]:.4f})";',
        f'col(3)[L]$="cc-pVDZ (−V/T={vt["H2_cc-pvdz"]["virial_ratio_Re"]:.4f})";',
        f'col(4)[L]$="cc-pVTZ (−V/T={vt["H2_cc-pvtz"]["virial_ratio_Re"]:.4f})";',
        f'col(5)[L]$="cc-pVQZ (−V/T={vt["H2_cc-pvqz"]["virial_ratio_Re"]:.4f})";',
        f'col(6)[L]$="{l_ex0}";',
        "plotxy iy:=(1,2:6) plot:=200 ogl:=<new template:=line>;",
        "layer -gu;",
        "layer.plot=1; set %C -w 500; set %C -c color(213,94,0); set %C -d 1;",
        "layer.plot=2; set %C -w 500; set %C -c color(230,159,0); set %C -d 3;",
        "layer.plot=3; set %C -w 500; set %C -c color(0,158,115); set %C -d 1;",
        "layer.plot=4; set %C -w 500; set %C -c color(0,114,178); set %C -d 0;",
        "layer.plot=5; set %C -w 500; set %C -c color(120,120,120); set %C -d 2;",
        *common_frame(0.35, 3.8, 0.5, -0.55, 1.25, 0.25, xl_R, yl4a),
        *place_legend_top_right(0.69, 0.85, fsize=10),
        f'expGraph type:=png filename:="panel_4a" path:="{pdir_str}" overwrite:=replace tr1.Unit:=2 tr1.Width:=1600;',
    ]

    # PANEL 4b: Analytical R->inf vs Finite-R Coulomb Tail (UNIFIED Angstrom X-axis!)
    yl4b = r"\f:SimSun(解离残差) \i(E)(\i(R)) − 2\i(E)(H) (\i(E)\-(h))" if lang == "zh" else r"\i(E)(\i(R)) − 2\i(E)(H) (\i(E)\-(h))"
    c4b = (
        ["RHF: E\\-(RHF)−2E(H)", "解析渐近 1/2(J\\-(11)−1/R)", "UHF: E\\-(UHF)−2E(H)", "AE-FCI → 0", "R→∞ 极限 1/2 J\\-(11) = 0.3873"]
        if lang == "zh" else
        ["RHF: E\\-(RHF)−2E(H)", "Finite-R 1/2(J\\-(11)−1/R)", "UHF: E\\-(UHF)−2E(H)", "AE-FCI → 0", "R→∞ limit 1/2 J\\-(11)=0.3873"]
    )
    cmds += [
        "newbook;",
        f'impASC fname:="{paths["fig4b"]}" options.ImpMode:=4;',
        f'col(2)[L]$="{c4b[0]}"; col(3)[L]$="{c4b[1]}"; col(4)[L]$="{c4b[2]}"; col(5)[L]$="{c4b[3]}"; col(6)[L]$="{c4b[4]}";',
        "plotxy iy:=(1,2:6) plot:=200 ogl:=<new template:=line>;",
        "layer -gu;",
        "layer.plot=1; set %C -w 500; set %C -c color(213,94,0); set %C -d 0;",
        "layer.plot=2; set %C -w 500; set %C -c color(20,20,20); set %C -d 1;",
        "layer.plot=3; set %C -w 500; set %C -c color(230,159,0); set %C -d 3;",
        "layer.plot=4; set %C -w 500; set %C -c color(0,114,178); set %C -d 0;",
        "layer.plot=5; set %C -w 500; set %C -c color(204,121,167); set %C -d 2;",
        *common_frame(0.35, 6.4, 1.0, -0.25, 0.88, 0.2, xl_R, yl4b),
        *place_legend_top_right(0.68, 0.82, fsize=10),
        f'expGraph type:=png filename:="panel_4b" path:="{pdir_str}" overwrite:=replace tr1.Unit:=2 tr1.Width:=1600;',
    ]

    # PANEL 5a: 1-Bar Ideal-Gas Thermal Dissociation Boundary alpha(T) (%)
    yl5a = r"\f:SimSun(1 bar 平衡热解离度) α(\i(T)) (%)" if lang == "zh" else r"Equilibrium Dissociation α(\i(T)) at 1 bar (%)"
    c5a = (
        ["H\\-(2) (2500 K: 1.26%)", "LiH (2000 K: 18.4%; 2500 K: 63.9%)", "Li\\-(2) (1500 K: 77.8%)", "5% 单物种近似警戒线"]
        if lang == "zh" else
        ["H\\-(2) (1.26% at 2500 K)", "LiH (18.4% at 2000 K)", "7Li\\-(2) (77.8% at 1500 K)", "5% single-species threshold"]
    )
    cmds += [
        "newbook;",
        f'impASC fname:="{paths["fig5a"]}" options.ImpMode:=4;',
        f'col(2)[L]$="{c5a[0]}"; col(3)[L]$="{c5a[1]}"; col(4)[L]$="{c5a[2]}"; col(5)[L]$="{c5a[3]}";',
        "plotxy iy:=(1,2:5) plot:=200 ogl:=<new template:=line>;",
        "layer -gu;",
        "layer.plot=1; set %C -w 500; set %C -c color(0,114,178); set %C -d 0;",
        "layer.plot=2; set %C -w 500; set %C -c color(213,94,0); set %C -d 1;",
        "layer.plot=3; set %C -w 500; set %C -c color(0,158,115); set %C -d 0;",
        "layer.plot=4; set %C -w 500; set %C -c color(120,120,120); set %C -d 2;",
        *common_frame(600, 2500, 400, -3, 142, 20, xl_T, yl5a),
        *place_legend_top_right(0.67, 0.87, fsize=10),
        f'expGraph type:=png filename:="panel_5a" path:="{pdir_str}" overwrite:=replace tr1.Unit:=2 tr1.Width:=1600;',
    ]

    # PANEL 5b: Boys-Bernardi CP-BSSE Magnitudes Across Systems & Basis Sets (kJ/mol)
    xl5b = r"\f:SimSun(体系与基组)" if lang == "zh" else "System / Basis Set"
    yl5b = r"\f:SimSun(Counterpoise 基组叠加误差 BSSE) (kJ mol\+(-1))" if lang == "zh" else r"Counterpoise BSSE (kJ mol\+(-1))"
    l_bsse = "Boys–Bernardi BSSE (kJ mol\\+(-1))"
    cmds += [
        "newbook;",
        f'impASC fname:="{paths["fig5b"]}" options.ImpMode:=4;',
        f'col(2)[L]$="{l_bsse}";',
        "plotxy iy:=(1,2) plot:=203 ogl:=<new template:=column>;",
        "set %C -c color(0,114,178); set %C -w 500;",
        *common_frame(0, 10, 1, 0, 0.56, 0.1, xl5b, yl5b, skip_x=True),
        "xb.fsize = 15;",
        *place_legend_top_right(0.69, 0.89, fsize=11),
        f'expGraph type:=png filename:="panel_5b" path:="{pdir_str}" overwrite:=replace tr1.Unit:=2 tr1.Width:=1600;',
    ]

    return cmds


def run_origin_labtalk(cmds: List[str], opju_path: Path, tag: str):
    cmd_file = ORIGIN_DIR / f"_run_{tag}.txt"
    cmd_file.parent.mkdir(parents=True, exist_ok=True)
    cmd_file.write_text("\n".join(cmds), encoding="utf-8")

    ps_script = f"""
$ErrorActionPreference = 'Stop'
$cmds = Get-Content -Encoding UTF8 -Path '{cmd_file}'
$orig = New-Object -ComObject Origin.ApplicationSI
try {{
    $orig.Visible = 0
    $failed = 0
    foreach ($c in $cmds) {{
        if ([string]::IsNullOrWhiteSpace($c)) {{ continue }}
        $ok = $orig.Execute($c)
        if (-not $ok) {{
            Write-Output ("LT_FAIL: " + $c)
            $failed++
        }}
    }}
    $saved = $orig.Save('{opju_path}')
    Write-Output ("ORIGIN_DONE ({tag}): total=" + $cmds.Count + ", failed=" + $failed + ", saved=" + $saved)
}} finally {{
    $orig.Execute("doc -s;") | Out-Null
    $orig.Exit()
    [System.Runtime.Interopservices.Marshal]::ReleaseComObject($orig) | Out-Null
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}}
"""
    res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], capture_output=True, text=True)
    print(res.stdout.strip())
    if res.stderr.strip():
        print("STDERR:", res.stderr.strip())
    if res.returncode != 0:
        raise RuntimeError(f"Origin 2025b COM execution failed for {tag}")
    cmd_file.unlink(missing_ok=True)


def _trim_white(img: Image.Image, pad: int = 16) -> Image.Image:
    bg = Image.new(img.mode, img.size, (255, 255, 255))
    diff = ImageChops.difference(img.convert("RGB"), bg.convert("RGB"))
    bbox = diff.getbbox()
    if not bbox:
        return img
    return img.crop((max(0, bbox[0] - pad), max(0, bbox[1] - pad), min(img.width, bbox[2] + pad), min(img.height, bbox[3] + pad)))


def _draw_rich_title(draw: ImageDraw.ImageDraw, x_center: int, y_top: int, text: str, f_main, f_sub, fill):
    """Render '₂' as crisp lowered subscript and '⁺' as crisp raised superscript."""
    segs = []
    buf = ""
    for ch in text:
        if ch in ("₂", "⁺", "₀"):
            if buf:
                segs.append((buf, 0))
                buf = ""
            if ch == "₂":
                segs.append(("2", 1))
            elif ch == "₀":
                segs.append(("0", 1))
            elif ch == "⁺":
                segs.append(("+", -1))
        else:
            buf += ch
    if buf:
        segs.append((buf, 0))

    ws = [draw.textbbox((0, 0), s, font=(f_sub if m != 0 else f_main))[2] for s, m in segs]
    cur_x = x_center - sum(ws) // 2
    for (s, m), w in zip(segs, ws):
        fnt = f_sub if m != 0 else f_main
        dy = 14 if m == 1 else (-6 if m == -1 else 0)
        draw.text((cur_x, y_top + dy), s, fill=fill, font=fnt)
        cur_x += w


def compose_two_panel(left_png: Path, right_png: Path, out_png: Path, title_l: str, title_r: str, lang: str):
    im_l = _trim_white(Image.open(left_png).convert("RGB"), pad=16)
    im_r = _trim_white(Image.open(right_png).convert("RGB"), pad=16)
    target_h = max(im_l.height, im_r.height)

    def pad_h(im: Image.Image, h: int) -> Image.Image:
        if im.height == h:
            return im
        c = Image.new("RGB", (im.width, h), (255, 255, 255))
        c.paste(im, (0, (h - im.height) // 2))
        return c

    im_l, im_r = pad_h(im_l, target_h), pad_h(im_r, target_h)
    title_h, gap, margin = 72, 44, 24
    canvas = Image.new("RGB", (margin * 2 + im_l.width + gap + im_r.width, margin * 2 + title_h + target_h), (255, 255, 255))
    canvas.paste(im_l, (margin, margin + title_h))
    canvas.paste(im_r, (margin + im_l.width + gap, margin + title_h))

    draw = ImageDraw.Draw(canvas)
    cands = ["C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/simhei.ttf"] if lang == "zh" else ["C:/Windows/Fonts/timesbd.ttf", "C:/Windows/Fonts/arialbd.ttf"]
    f_main = f_sub = None
    for fp in cands:
        if Path(fp).exists():
            f_main = ImageFont.truetype(fp, 38)
            f_sub = ImageFont.truetype(fp, 25)
            break
    if f_main is None:
        f_main = f_sub = ImageFont.load_default()

    _draw_rich_title(draw, margin + im_l.width // 2, margin + 8, title_l, f_main, f_sub, (27, 54, 93))
    _draw_rich_title(draw, margin + im_l.width + gap + im_r.width // 2, margin + 8, title_r, f_main, f_sub, (27, 54, 93))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png, dpi=(300, 300))


def main():
    with open(RESULTS_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)

    csv_paths = export_csv_datasets(data)
    print(f"Exported {len(csv_paths)} Origin datasets to {CSV_DIR}")

    titles = {
        "en": {
            "fig1": ("(a) Four-Molecule Potential Energy Surfaces", "(b) 1-RDM Orbital Entanglement Entropy"),
            "fig2": ("(a) Fermion, Boson & Distinguishable-Nuclei Heat Capacity", "(b) Spin-Isomer Symmetry & Residual Entropy"),
            "fig3": ("(a) H₂ Basis Convergence to QZ & CBS(T,Q)", "(b) Four-Molecule Correlation Recovery (RHF vs. FCI)"),
            "fig4": ("(a) Molecular Virial Residual (STO-3G to cc-pVQZ)", "(b) R → ∞ vs. Finite-R Coulomb Tail (H₂/STO-3G)"),
            "fig5": ("(a) 1-Bar Ideal-Gas Thermal Dissociation Boundary", "(b) Boys–Bernardi Counterpoise BSSE Audit"),
        },
        "zh": {
            "fig1": ("(a) 四双原子分子第一性原理势能曲线", "(b) 单轨道冯·诺依曼纠缠熵随键长演化"),
            "fig2": ("(a) 费米子/玻色子/异核体系内定容热容", "(b) 核自旋对称数与冻结残余熵指纹"),
            "fig3": ("(a) H₂ 基组收敛至 cc-pVQZ 与 CBS(T,Q)", "(b) 四分子电子关联回收（RHF vs. FCI）"),
            "fig4": ("(a) 分子维里残差随基组完备性收敛", "(b) R→∞ 极限与有限距库仑尾（H₂/STO-3G）"),
            "fig5": ("(a) 1 bar 理想气体平衡热解离边界", "(b) Boys–Bernardi 基组叠加误差审计"),
        },
    }
    out_names = {
        "fig1": "fig1_pes_correlation.png",
        "fig2": "fig2_spin_isomer_cv.png",
        "fig3": "fig3_thermochem_decomposition.png",
        "fig4": "fig4_verification_checks.png",
        "fig5": "fig5_dissociation_bsse.png",
    }

    for lang, out_folder in [("en", EN_DIR), ("zh", ZH_DIR)]:
        panel_dir = ORIGIN_DIR / f"panels_{lang}"
        opju_path = ORIGIN_DIR / f"AQM_Figures_Origin2025b_{lang.upper()}.opju"
        cmds = build_labtalk_for_lang(csv_paths, data, lang, panel_dir)
        run_origin_labtalk(cmds, opju_path, lang)

        for idx, key in enumerate(["fig1", "fig2", "fig3", "fig4", "fig5"], start=1):
            tl, tr = titles[lang][key]
            compose_two_panel(
                panel_dir / f"panel_{idx}a.png",
                panel_dir / f"panel_{idx}b.png",
                out_folder / out_names[key],
                tl, tr, lang,
            )
        print(f"Composed 5 OriginPro 2025b figures ({lang}) in {out_folder} and saved {opju_path.name}")


if __name__ == "__main__":
    main()
