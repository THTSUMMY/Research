"""
Generate all 4 publication data figures natively in OriginPro 2025b (10.2.5)
via COM + LabTalk automation, saving both:
  - Editable OriginPro 2025b projects (.opju) in figures_origin/
  - High-DPI paired PNG figures in figures/ (English) and figures_zh/ (Chinese)

Enforced styling standards across every panel:
  - Full 4-sided closed box frame (top, bottom, left, right) = 1.5 pt thickness
  - All data curves / bar outlines = 1.0 pt thickness (LabTalk -w 500)
  - Legend placed cleanly in the top-right corner with zero curve overlap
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

HARTREE_TO_KJMOL = 2625.49963948
BOHR_ANG = 0.529177210903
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


def export_csv_datasets(data: dict) -> Dict[str, Path]:
    """Export clean Origin-ready CSV tables from results/all_results.json."""
    paths: Dict[str, Path] = {}

    # Fig 1a: H2 cc-pVTZ PES (R <= 5.3 Angstrom = 10.0 Bohr)
    h2_rows = [r for r in data["h2_pes"]["cc-pvtz"] if r["R"] <= 10.1]
    e_inf_h2 = data["h2_pes"]["cc-pvtz"][-1]["E_fci"]
    paths["fig1a"] = CSV_DIR / "fig1a_h2_pes.csv"
    _write_csv(
        paths["fig1a"],
        ["R_A", "RHF", "UHF", "MP2", "AE_FCI", "Zero"],
        [
            [r["R"] * BOHR_ANG for r in h2_rows],
            [(r["E_rhf"] - e_inf_h2) * HARTREE_TO_KJMOL for r in h2_rows],
            [(r["E_uhf"] - e_inf_h2) * HARTREE_TO_KJMOL for r in h2_rows],
            [(r["E_mp2"] - e_inf_h2) * HARTREE_TO_KJMOL for r in h2_rows],
            [(r["E_fci"] - e_inf_h2) * HARTREE_TO_KJMOL for r in h2_rows],
            [0.0 for _ in h2_rows],
        ],
    )

    # Fig 1b: LiH cc-pVDZ PES (R <= 5.6 Angstrom = 10.6 Bohr)
    lih_rows = [r for r in data["lih_pes"]["cc-pvdz"] if r["R"] <= 10.6]
    e_inf_lih = data["lih_pes"]["cc-pvdz"][-1]["E_fci"]
    paths["fig1b"] = CSV_DIR / "fig1b_lih_pes.csv"
    _write_csv(
        paths["fig1b"],
        ["R_A", "RHF", "UHF", "MP2", "FC_FCI", "Zero"],
        [
            [r["R"] * BOHR_ANG for r in lih_rows],
            [(r["E_rhf"] - e_inf_lih) * HARTREE_TO_KJMOL for r in lih_rows],
            [(r["E_uhf"] - e_inf_lih) * HARTREE_TO_KJMOL for r in lih_rows],
            [(r["E_mp2"] - e_inf_lih) * HARTREE_TO_KJMOL for r in lih_rows],
            [(r["E_fci"] - e_inf_lih) * HARTREE_TO_KJMOL for r in lih_rows],
            [0.0 for _ in lih_rows],
        ],
    )

    # Fig 2a: Spin-isomer internal heat capacity C_V,int / R (T in [8, 2500] K)
    tc = data["temperature_curves"]
    T = np.array(tc["T"])
    m2a = (T >= 8.0) & (T <= 2500.0)
    paths["fig2a"] = CSV_DIR / "fig2a_cv_spin_isomers.csv"
    _write_csv(
        paths["fig2a"],
        ["T_K", "Para_H2", "Ortho_H2", "Eq_H2", "Normal_H2", "Naive_Dist", "LiH"],
        [
            T[m2a].tolist(),
            (np.array(tc["h2_para_CV"])[m2a] / R_GAS).tolist(),
            (np.array(tc["h2_ortho_CV"])[m2a] / R_GAS).tolist(),
            (np.array(tc["h2_eq_CV"])[m2a] / R_GAS).tolist(),
            (np.array(tc["h2_normal_CV"])[m2a] / R_GAS).tolist(),
            (np.array(tc["h2_dist_CV"])[m2a] / R_GAS).tolist(),
            (np.array(tc["lih_CV"])[m2a] / R_GAS).tolist(),
        ],
    )

    # Fig 2b: Dimensionless x_ortho(T), (S_dist - S_eq^prac)/R -> ln2, (S_norm - S_eq)/R
    m2b = (T >= 5.0) & (T <= 1000.0)
    s_diff_R = (np.array(tc["h2_dist_S_prac"]) - np.array(tc["h2_eq_S_prac"])) / R_GAS
    s_norm_R = (np.array(tc["h2_normal_S_prac"]) - np.array(tc["h2_eq_S_prac"])) / R_GAS
    paths["fig2b"] = CSV_DIR / "fig2b_ortho_entropy.csv"
    _write_csv(
        paths["fig2b"],
        ["T_K", "x_ortho", "dS_sigma_over_R", "dS_norm_over_R", "Limit_075", "Limit_ln2"],
        [
            T[m2b].tolist(),
            np.array(tc["h2_x_ortho"])[m2b].tolist(),
            s_diff_R[m2b].tolist(),
            s_norm_R[m2b].tolist(),
            [0.75 for _ in range(int(np.sum(m2b)))],
            [math.log(2.0) for _ in range(int(np.sum(m2b)))],
        ],
    )

    # Fig 3a & 3b: D0 basis & method convergence vs NIST experiment (categorical X labels + ref line)
    rows = data["summary_table"]
    nist = data["nist_ref"]

    def get_row(mol: str, bas: str, meth: str) -> dict:
        for r in rows:
            if r["molecule"] == mol and r["basis"] == bas and r["method"].endswith(meth):
                return r
        raise KeyError((mol, bas, meth))

    h2_d0_vals = [
        get_row("H2", "cc-pvtz", "RHF")["D_0_kJmol"],
        get_row("H2", "sto-3g", "FCI")["D_0_kJmol"],
        get_row("H2", "6-31g", "FCI")["D_0_kJmol"],
        get_row("H2", "cc-pvdz", "FCI")["D_0_kJmol"],
        get_row("H2", "cc-pvtz", "FCI")["D_0_kJmol"],
        nist["H2"]["D_0_kJmol"],
    ]
    paths["fig3a"] = CSV_DIR / "fig3a_h2_d0.csv"
    _write_csv(
        paths["fig3a"],
        ["Method_Label", "D0_kJmol", "NIST_Ref"],
        [
            ["RHF/TZ", "STO-3G", "6-31G", "cc-pVDZ", "cc-pVTZ", "Exp."],
            h2_d0_vals,
            [nist["H2"]["D_0_kJmol"]] * 6,
        ],
    )

    lih_d0_vals = [
        get_row("LiH", "cc-pvdz", "RHF")["D_0_kJmol"],
        get_row("LiH", "sto-3g", "FCI")["D_0_kJmol"],
        get_row("LiH", "6-31g", "FCI")["D_0_kJmol"],
        get_row("LiH", "6-31g**", "FCI")["D_0_kJmol"],
        get_row("LiH", "cc-pvdz", "FCI")["D_0_kJmol"],
        nist["LiH"]["D_0_kJmol"],
    ]
    paths["fig3b"] = CSV_DIR / "fig3b_lih_d0.csv"
    _write_csv(
        paths["fig3b"],
        ["Method_Label", "D0_kJmol", "NIST_Ref"],
        [
            ["RHF/DZ", "STO-3G", "6-31G", "6-31G**", "cc-pVDZ", "Exp."],
            lih_d0_vals,
            [nist["LiH"]["D_0_kJmol"]] * 6,
        ],
    )

    # Fig 4a: Molecular Virial residual vs R (Angstrom) across STO-3G, cc-pVDZ, cc-pVTZ
    vt = data["verifications"]["virial_theorem"]
    r_sto = [r * BOHR_ANG for r in vt["H2_sto-3g"]["R"]]
    y_sto = vt["H2_sto-3g"]["residual"]
    r_dz = [r * BOHR_ANG for r in vt["H2_cc-pvdz"]["R"]]
    y_dz = vt["H2_cc-pvdz"]["residual"]
    r_tz = [r * BOHR_ANG for r in vt["H2_cc-pvtz"]["R"]]
    y_tz = vt["H2_cc-pvtz"]["residual"]
    nmax = max(len(r_sto), len(r_dz), len(r_tz))

    def pad(lst):
        return list(lst) + [None] * (nmax - len(lst))

    paths["fig4a"] = CSV_DIR / "fig4a_virial_res.csv"
    _write_csv(
        paths["fig4a"],
        ["R_sto", "Res_STO3G", "R_dz", "Res_cc_pVDZ", "R_tz", "Res_cc_pVTZ", "Zero"],
        [pad(r_sto), pad(y_sto), pad(r_dz), pad(y_dz), pad(r_tz), pad(y_tz), pad([0.0] * len(r_sto))],
    )

    # Fig 4b: Analytical dissociation limit check in H2/STO-3G (R in [0.8, 10.2] a0)
    sto_rows = [r for r in data["h2_pes"]["sto-3g"] if r["R"] <= 10.5]
    e2h = 2.0 * data["atom_refs"]["sto-3g"]["E_H"]
    j11_half = 0.5 * 0.7746059439
    R_bohr = [r["R"] for r in sto_rows]
    asy_vals = [(j11_half - 0.5 / r) if r >= 2.5 else None for r in R_bohr]
    paths["fig4b"] = CSV_DIR / "fig4b_dissoc_limit.csv"
    _write_csv(
        paths["fig4b"],
        ["R_bohr", "RHF_err", "Analytic_asy", "UHF_err", "FCI_err", "Half_J11"],
        [
            R_bohr,
            [r["E_rhf"] - e2h for r in sto_rows],
            asy_vals,
            [r["E_uhf"] - e2h for r in sto_rows],
            [r["E_fci"] - e2h for r in sto_rows],
            [j11_half for _ in R_bohr],
        ],
    )

    return paths


def build_labtalk_for_lang(paths: Dict[str, Path], data: dict, lang: str, panel_dir: Path) -> List[str]:
    """Build exact OriginPro 2025b LabTalk command sequence for all 8 panels."""
    panel_dir.mkdir(parents=True, exist_ok=True)
    vt = data["verifications"]["virial_theorem"]
    nist = data["nist_ref"]
    pdir_str = str(panel_dir)

    cmds: List[str] = ["doc -s;"]

    def common_frame(xfrom, xto, xinc, yfrom, yto, yinc, xlabel, ylabel, log_x=False, skip_x_limits=False):
        out: List[str] = []
        if not skip_x_limits:
            out.append(f"layer.x.type = {2 if log_x else 0};")
            out.append(f"layer.x.from = {xfrom}; layer.x.to = {xto};")
            if not log_x and xinc is not None:
                out.append(f"layer.x.inc = {xinc};")
        out += [
            f"layer.y.from = {yfrom}; layer.y.to = {yto}; layer.y.inc = {yinc};",
            # Full 4-sided closed box frame = 1.5 pt thickness
            "layer.x.thickness = 1.5; layer.x2.thickness = 1.5;",
            "layer.y.thickness = 1.5; layer.y2.thickness = 1.5;",
            f'xb.text$ = "{xlabel}"; xb.fsize = 20;',
            f'yl.text$ = "{ylabel}"; yl.fsize = 20;',
        ]
        if lang == "en":
            out += [
                'xb.font = font("Times New Roman");',
                'yl.font = font("Times New Roman");',
            ]
        return out

    def place_legend_top_right(x_frac: float = 0.72, y_frac: float = 0.84, fsize: int = 12, log_x: bool = False):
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

    # ------------------------------------------------------------------
    # PANEL 1a: H2 (cc-pVTZ) PES
    # ------------------------------------------------------------------
    if lang == "zh":
        l_rhf, l_uhf, l_mp2, l_fci, l_fcfci, l_zero = (
            "RHF (平均场)", "UHF (对称性破缺)", "MP2 (二阶微扰)",
            "精确 AE-FCI", "精确 FC-FCI", "解离阈值 (0)"
        )
        xl1 = r"\f:SimSun(核间距) \i(R) (Å)"
        yl1 = r"\i(E)(\i(R)) − \i(E)\-(FCI)(∞) (kJ mol\+(-1))"
    else:
        l_rhf, l_uhf, l_mp2, l_fci, l_fcfci, l_zero = (
            "RHF (mean-field)", "UHF (broken-sym.)", "MP2 (perturbative)",
            "Exact AE-FCI", "Exact FC-FCI", "Dissociation (0)"
        )
        xl1 = r"Internuclear distance \i(R) (Å)"
        yl1 = r"\i(E)(\i(R)) − \i(E)\-(FCI)(∞) (kJ mol\+(-1))"

    cmds += [
        "newbook;",
        f'impASC fname:="{paths["fig1a"]}" options.ImpMode:=4;',
        f'col(2)[L]$="{l_rhf}"; col(3)[L]$="{l_uhf}"; col(4)[L]$="{l_mp2}"; col(5)[L]$="{l_fci}"; col(6)[L]$="{l_zero}";',
        "plotxy iy:=(1,2:6) plot:=200 ogl:=<new template:=line>;",
        "layer -gu;",
        "layer.plot=1; set %C -w 500; set %C -c color(214,39,40); set %C -d 1;",
        "layer.plot=2; set %C -w 500; set %C -c color(255,127,14); set %C -d 3;",
        "layer.plot=3; set %C -w 500; set %C -c color(148,103,189); set %C -d 2;",
        "layer.plot=4; set %C -w 500; set %C -c color(31,119,180); set %C -d 0;",
        "layer.plot=5; set %C -w 500; set %C -c color(130,130,130); set %C -d 2;",
        *common_frame(0.3, 5.4, 1.0, -500, 1050, 200, xl1, yl1),
        *place_legend_top_right(0.76, 0.84, fsize=12),
        f'expGraph type:=png filename:="panel_1a" path:="{pdir_str}" overwrite:=replace tr1.Unit:=2 tr1.Width:=1600;',
    ]

    # ------------------------------------------------------------------
    # PANEL 1b: LiH (cc-pVDZ) PES
    # ------------------------------------------------------------------
    cmds += [
        "newbook;",
        f'impASC fname:="{paths["fig1b"]}" options.ImpMode:=4;',
        f'col(2)[L]$="{l_rhf}"; col(3)[L]$="{l_uhf}"; col(4)[L]$="{l_mp2}"; col(5)[L]$="{l_fcfci}"; col(6)[L]$="{l_zero}";',
        "plotxy iy:=(1,2:6) plot:=200 ogl:=<new template:=line>;",
        "layer -gu;",
        "layer.plot=1; set %C -w 500; set %C -c color(214,39,40); set %C -d 1;",
        "layer.plot=2; set %C -w 500; set %C -c color(255,127,14); set %C -d 3;",
        "layer.plot=3; set %C -w 500; set %C -c color(148,103,189); set %C -d 2;",
        "layer.plot=4; set %C -w 500; set %C -c color(31,119,180); set %C -d 0;",
        "layer.plot=5; set %C -w 500; set %C -c color(130,130,130); set %C -d 2;",
        *common_frame(0.8, 5.6, 1.0, -260, 580, 100, xl1, yl1),
        *place_legend_top_right(0.76, 0.84, fsize=12),
        f'expGraph type:=png filename:="panel_1b" path:="{pdir_str}" overwrite:=replace tr1.Unit:=2 tr1.Width:=1600;',
    ]

    # ------------------------------------------------------------------
    # PANEL 2a: Spin-Isomer Heat Capacity C_{V,int}/R (log T)
    # ------------------------------------------------------------------
    if lang == "zh":
        c2a = ["仲氢 para-H\\-(2) (偶J)", "正氢 ortho-H\\-(2) (奇J)", "平衡氢 eq-H\\-(2)", "常态氢 normal-H\\-(2) (3:1)", "忽略泡利统计 (可分辨核)", "LiH (异核, σ=1)"]
        xl2 = r"\f:SimSun(温度) \i(T) (K)"
        yl2a = r"\f:SimSun(内定容热容) \i(C)\-(V,int) / \i(R)"
    else:
        c2a = ["Para-H\\-(2) (even \\i(J))", "Ortho-H\\-(2) (odd \\i(J))", "Equilibrium H\\-(2)", "Normal H\\-(2) (frozen 3:1)", "Naive Boltzmann (no Pauli)", "LiH (heteronuclear, σ=1)"]
        xl2 = r"Temperature \i(T) (K)"
        yl2a = r"Internal Heat Capacity \i(C)\-(V,int) / \i(R)"

    cmds += [
        "newbook;",
        f'impASC fname:="{paths["fig2a"]}" options.ImpMode:=4;',
        f'col(2)[L]$="{c2a[0]}"; col(3)[L]$="{c2a[1]}"; col(4)[L]$="{c2a[2]}"; col(5)[L]$="{c2a[3]}"; col(6)[L]$="{c2a[4]}"; col(7)[L]$="{c2a[5]}";',
        "plotxy iy:=(1,2:7) plot:=200 ogl:=<new template:=line>;",
        "layer -gu;",
        "layer.plot=1; set %C -w 500; set %C -c color(31,119,180); set %C -d 0;",
        "layer.plot=2; set %C -w 500; set %C -c color(44,160,44); set %C -d 1;",
        "layer.plot=3; set %C -w 500; set %C -c color(214,39,40); set %C -d 0;",
        "layer.plot=4; set %C -w 500; set %C -c color(20,20,20); set %C -d 0;",
        "layer.plot=5; set %C -w 500; set %C -c color(148,103,189); set %C -d 3;",
        "layer.plot=6; set %C -w 500; set %C -c color(255,127,14); set %C -d 2;",
        *common_frame(8, 2500, None, -0.05, 3.55, 0.5, xl2, yl2a, log_x=True),
        *place_legend_top_right(0.68, 0.84, fsize=11, log_x=True),
        f'expGraph type:=png filename:="panel_2a" path:="{pdir_str}" overwrite:=replace tr1.Unit:=2 tr1.Width:=1600;',
    ]

    # ------------------------------------------------------------------
    # PANEL 2b: Dimensionless x_ortho(T), (S_dist-S_eq)/R, (S_norm-S_eq)/R
    # ------------------------------------------------------------------
    if lang == "zh":
        c2b = ["平衡态正氢分数 \\i(x)\\-(ortho)", "对称数熵差 (\\i(S)\\-(dist)−\\i(S)\\-(eq)\\+(prac))/\\i(R) → ln 2", "常态氢残余熵差 (\\i(S)\\-(norm)−\\i(S)\\-(eq))/\\i(R)", "高温极限 3/4", "渐近极限 ln 2 = 0.693"]
        yl2b = r"\f:SimSun(无量纲分数) \i(x)\-(ortho) \f:SimSun(与熵差) Δ\i(S)/\i(R)"
    else:
        c2b = ["Ortho fraction \\i(x)\\-(ortho)(\\i(T))", "(\\i(S)\\-(dist)−\\i(S)\\-(eq)\\+(prac))/\\i(R) → ln 2", "(\\i(S)\\-(norm)−\\i(S)\\-(eq))/\\i(R) → 2.21", "High-\\i(T) limit 3/4", "Limit ln 2 = 0.693"]
        yl2b = r"Dimensionless \i(x)\-(ortho) and Δ\i(S) / \i(R)"

    cmds += [
        "newbook;",
        f'impASC fname:="{paths["fig2b"]}" options.ImpMode:=4;',
        f'col(2)[L]$="{c2b[0]}"; col(3)[L]$="{c2b[1]}"; col(4)[L]$="{c2b[2]}"; col(5)[L]$="{c2b[3]}"; col(6)[L]$="{c2b[4]}";',
        "plotxy iy:=(1,2:6) plot:=200 ogl:=<new template:=line>;",
        "layer -gu;",
        "layer.plot=1; set %C -w 500; set %C -c color(31,119,180); set %C -d 0;",
        "layer.plot=2; set %C -w 500; set %C -c color(214,39,40); set %C -d 1;",
        "layer.plot=3; set %C -w 500; set %C -c color(44,160,44); set %C -d 3;",
        "layer.plot=4; set %C -w 500; set %C -c color(120,160,210); set %C -d 2;",
        "layer.plot=5; set %C -w 500; set %C -c color(220,130,130); set %C -d 2;",
        *common_frame(5, 1000, None, -0.1, 2.95, 0.5, xl2, yl2b, log_x=True),
        *place_legend_top_right(0.67, 0.81, fsize=11, log_x=True),
        f'expGraph type:=png filename:="panel_2b" path:="{pdir_str}" overwrite:=replace tr1.Unit:=2 tr1.Width:=1600;',
    ]

    # ------------------------------------------------------------------
    # PANEL 3a & 3b: D0 Convergence (Column with Text X labels + NIST dashed line)
    # ------------------------------------------------------------------
    h2_exp = nist["H2"]["D_0_kJmol"]
    lih_exp = nist["LiH"]["D_0_kJmol"]
    if lang == "zh":
        l_d0 = r"计算值 \i(D)\-(0) (kJ mol\+(-1))"
        l_nist_h2 = f"实验基准 ({h2_exp:.1f} kJ mol\\+(-1))"
        l_nist_lih = f"实验基准 ({lih_exp:.1f} kJ mol\\+(-1))"
        yl3 = r"\f:SimSun(0 K 键解离能) \i(D)\-(0) (kJ mol\+(-1))"
        xl3 = r"\f:SimSun(计算方法与基组)"
    else:
        l_d0 = r"Computed \i(D)\-(0) (kJ mol\+(-1))"
        l_nist_h2 = f"Exp. Ref. ({h2_exp:.1f} kJ mol\\+(-1))"
        l_nist_lih = f"Exp. Ref. ({lih_exp:.1f} kJ mol\\+(-1))"
        yl3 = r"0 K Dissociation Energy \i(D)\-(0) (kJ mol\+(-1))"
        xl3 = "Method / Basis Set"

    for tag, csv_p, ymax, yinc, l_ref in [
        ("3a", paths["fig3a"], 660, 100, l_nist_h2),
        ("3b", paths["fig3b"], 350, 50, l_nist_lih),
    ]:
        cmds += [
            "newbook;",
            f'impASC fname:="{csv_p}" options.ImpMode:=4;',
            "string bk$ = %H;",
            f'col(2)[L]$="{l_d0}"; col(3)[L]$="{l_ref}";',
            "plotxy iy:=(1,2) plot:=203 ogl:=<new template:=column>;",
            "string gname$ = %H;",
            "set %C -c color(40,70,110); set %C -w 500;",
            "plotxy iy:=[%(bk$)]1!(1,3) plot:=200 ogl:=[%(gname$)]1!;",
            "layer.plot=2; set %C -w 500; set %C -c color(34,139,34); set %C -d 1;",
            *common_frame(0.4, 6.6, 1.0, 0, ymax, yinc, xl3, yl3, skip_x_limits=True),
            *place_legend_top_right(0.71, 0.87, fsize=12),
            f'expGraph type:=png filename:="panel_{tag}" path:="{pdir_str}" overwrite:=replace tr1.Unit:=2 tr1.Width:=1600;',
        ]

    # ------------------------------------------------------------------
    # PANEL 4a: Molecular Virial Residual (3 X/Y pairs in Origin)
    # ------------------------------------------------------------------
    r_sto_re = vt["H2_sto-3g"]["virial_ratio_Re"]
    r_dz_re = vt["H2_cc-pvdz"]["virial_ratio_Re"]
    r_tz_re = vt["H2_cc-pvtz"]["virial_ratio_Re"]
    if lang == "zh":
        yl4a = r"\f:SimSun(维里残差) 2<\i(T)>+<\i(V)>+\i(R)d\i(E)/d\i(R) (\i(E)\-(h))"
        l_exact0 = "精确维里极限 (0)"
    else:
        yl4a = r"Virial Residual 2<\i(T)>+<\i(V)>+\i(R)d\i(E)/d\i(R) (\i(E)\-(h))"
        l_exact0 = "Exact limit (0)"

    cmds += [
        "newbook;",
        f'impASC fname:="{paths["fig4a"]}" options.ImpMode:=4;',
        "wks.col1.type = 4; wks.col3.type = 4; wks.col5.type = 4;",
        f'col(2)[L]$="H\\-(2) STO-3G (−V/T={r_sto_re:.4f})";',
        f'col(4)[L]$="H\\-(2) cc-pVDZ (−V/T={r_dz_re:.4f})";',
        f'col(6)[L]$="H\\-(2) cc-pVTZ (−V/T={r_tz_re:.4f})";',
        f'col(7)[L]$="{l_exact0}";',
        "plotxy iy:=((1,2),(3,4),(5,6),(1,7)) plot:=200 ogl:=<new template:=line>;",
        "layer -gu;",
        "layer.plot=1; set %C -w 500; set %C -c color(214,39,40); set %C -d 1;",
        "layer.plot=2; set %C -w 500; set %C -c color(255,127,14); set %C -d 3;",
        "layer.plot=3; set %C -w 500; set %C -c color(31,119,180); set %C -d 0;",
        "layer.plot=4; set %C -w 500; set %C -c color(130,130,130); set %C -d 2;",
        *common_frame(0.3, 3.8, 0.5, -0.55, 1.18, 0.25, xl1, yl4a),
        *place_legend_top_right(0.68, 0.85, fsize=11),
        f'expGraph type:=png filename:="panel_4a" path:="{pdir_str}" overwrite:=replace tr1.Unit:=2 tr1.Width:=1600;',
    ]

    # ------------------------------------------------------------------
    # PANEL 4b: Analytical Dissociation Limit Check (H2/STO-3G)
    # ------------------------------------------------------------------
    if lang == "zh":
        c4b = ["RHF: \\i(E)\\-(RHF) − 2\\i(E)(H)", "解析式 1/2(\\i(J)\\-(11) − 1/\\i(R))", "UHF: \\i(E)\\-(UHF) − 2\\i(E)(H)", "AE-FCI: \\i(E)\\-(FCI) − 2\\i(E)(H) → 0", "1/2 \\i(J)\\-(11) = 0.3873 \\i(E)\\-(h)"]
        xl4b = r"\f:SimSun(核间距) \i(R) (\f:SimSun(玻尔) \i(a)\-(0))"
        yl4b = r"\f:SimSun(解离残差) \i(E)(\i(R)) − 2\i(E)(H) (\i(E)\-(h))"
    else:
        c4b = ["RHF: \\i(E)\\-(RHF) − 2\\i(E)(H)", "Analytic 1/2(\\i(J)\\-(11) − 1/\\i(R))", "UHF: \\i(E)\\-(UHF) − 2\\i(E)(H)", "AE-FCI: \\i(E)\\-(FCI) − 2\\i(E)(H) → 0", "1/2 \\i(J)\\-(11) = 0.3873 \\i(E)\\-(h)"]
        xl4b = r"Internuclear distance \i(R) (\i(a)\-(0))"
        yl4b = r"\i(E)(\i(R)) − 2\i(E)(H) (\i(E)\-(h))"

    cmds += [
        "newbook;",
        f'impASC fname:="{paths["fig4b"]}" options.ImpMode:=4;',
        f'col(2)[L]$="{c4b[0]}"; col(3)[L]$="{c4b[1]}"; col(4)[L]$="{c4b[2]}"; col(5)[L]$="{c4b[3]}"; col(6)[L]$="{c4b[4]}";',
        "plotxy iy:=(1,2:6) plot:=200 ogl:=<new template:=line>;",
        "layer -gu;",
        "layer.plot=1; set %C -w 500; set %C -c color(214,39,40); set %C -d 0;",
        "layer.plot=2; set %C -w 500; set %C -c color(20,20,20); set %C -d 1;",
        "layer.plot=3; set %C -w 500; set %C -c color(255,127,14); set %C -d 3;",
        "layer.plot=4; set %C -w 500; set %C -c color(31,119,180); set %C -d 0;",
        "layer.plot=5; set %C -w 500; set %C -c color(214,39,40); set %C -d 2;",
        *common_frame(0.8, 10.2, 2.0, -0.25, 0.85, 0.2, xl4b, yl4b),
        *place_legend_top_right(0.71, 0.82, fsize=11),
        f'expGraph type:=png filename:="panel_4b" path:="{pdir_str}" overwrite:=replace tr1.Unit:=2 tr1.Width:=1600;',
    ]

    return cmds


def run_origin_labtalk(cmds: List[str], opju_path: Path, tag: str):
    """Execute LabTalk command list inside OriginPro 2025b via COM and save .opju cleanly."""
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
    # Remove temporary LabTalk command file
    cmd_file.unlink(missing_ok=True)


def _trim_white(img: Image.Image, pad: int = 18) -> Image.Image:
    bg = Image.new(img.mode, img.size, (255, 255, 255))
    diff = ImageChops.difference(img.convert("RGB"), bg.convert("RGB"))
    bbox = diff.getbbox()
    if not bbox:
        return img
    x0 = max(0, bbox[0] - pad)
    y0 = max(0, bbox[1] - pad)
    x1 = min(img.width, bbox[2] + pad)
    y1 = min(img.height, bbox[3] + pad)
    return img.crop((x0, y0, x1, y1))


def _draw_title_with_subscripts(draw: ImageDraw.ImageDraw, x_center: int, y_top: int, text: str, font_main, font_sub, fill):
    """Draw title string rendering '₂' as true crisp lowered subscript '2' (avoiding missing CJK glyphs)."""
    segments = []
    buf = ""
    for ch in text:
        if ch == "₂":
            if buf:
                segments.append((buf, False))
                buf = ""
            segments.append(("2", True))
        else:
            buf += ch
    if buf:
        segments.append((buf, False))

    widths = []
    for seg, is_sub in segments:
        fnt = font_sub if is_sub else font_main
        tb = draw.textbbox((0, 0), seg, font=fnt)
        widths.append(tb[2] - tb[0])
    total_w = sum(widths)
    cur_x = x_center - total_w // 2
    for (seg, is_sub), w in zip(segments, widths):
        fnt = font_sub if is_sub else font_main
        y_off = y_top + 15 if is_sub else y_top
        draw.text((cur_x, y_off), seg, fill=fill, font=fnt)
        cur_x += w


def compose_two_panel(left_png: Path, right_png: Path, out_png: Path, title_l: str, title_r: str, lang: str):
    """Combine two Origin 2025b panel PNGs cleanly side-by-side at 300 DPI with crisp panel titles."""
    im_l = _trim_white(Image.open(left_png).convert("RGB"), pad=16)
    im_r = _trim_white(Image.open(right_png).convert("RGB"), pad=16)

    target_h = max(im_l.height, im_r.height)

    def pad_to_h(im: Image.Image, h: int) -> Image.Image:
        if im.height == h:
            return im
        canvas = Image.new("RGB", (im.width, h), (255, 255, 255))
        canvas.paste(im, (0, (h - im.height) // 2))
        return canvas

    im_l = pad_to_h(im_l, target_h)
    im_r = pad_to_h(im_r, target_h)

    title_h = 70
    gap = 44
    margin = 24
    total_w = margin * 2 + im_l.width + gap + im_r.width
    total_h = margin + title_h + target_h + margin

    canvas = Image.new("RGB", (total_w, total_h), (255, 255, 255))
    canvas.paste(im_l, (margin, margin + title_h))
    canvas.paste(im_r, (margin + im_l.width + gap, margin + title_h))

    draw = ImageDraw.Draw(canvas)
    font_candidates = (
        ["C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/simhei.ttf"]
        if lang == "zh"
        else ["C:/Windows/Fonts/timesbd.ttf", "C:/Windows/Fonts/arialbd.ttf"]
    )
    font_main = font_sub = None
    for fp in font_candidates:
        if Path(fp).exists():
            font_main = ImageFont.truetype(fp, 38)
            font_sub = ImageFont.truetype(fp, 26)
            break
    if font_main is None:
        font_main = font_sub = ImageFont.load_default()

    _draw_title_with_subscripts(draw, margin + im_l.width // 2, margin + 8, title_l, font_main, font_sub, (27, 54, 93))
    _draw_title_with_subscripts(draw, margin + im_l.width + gap + im_r.width // 2, margin + 8, title_r, font_main, font_sub, (27, 54, 93))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png, dpi=(300, 300))


def main():
    with open(RESULTS_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)

    csv_paths = export_csv_datasets(data)
    print(f"Exported {len(csv_paths)} Origin datasets to {CSV_DIR}")

    titles = {
        "en": {
            "fig1": ("(a) H₂ Potential Energy Surface (cc-pVTZ)", "(b) LiH Potential Energy Surface (cc-pVDZ)"),
            "fig2": ("(a) Spin-Isomer Internal Heat Capacity", "(b) Ortho Fraction & Symmetry Entropy"),
            "fig3": ("(a) H₂ Basis & Correlation Convergence", "(b) LiH Basis & Correlation Convergence"),
            "fig4": ("(a) Molecular Virial Theorem Residual", "(b) Analytical Dissociation Limit (H₂/STO-3G)"),
        },
        "zh": {
            "fig1": ("(a) H₂ 势能曲线 (cc-pVTZ)", "(b) LiH 势能曲线 (cc-pVDZ)"),
            "fig2": ("(a) 全同核自旋统计与热容反常", "(b) 正氢平衡分数与泡利对称性熵"),
            "fig3": ("(a) H₂ 键解离能的方法与基组收敛", "(b) LiH 键解离能的方法与基组收敛"),
            "fig4": ("(a) 分子维里定理残差随基组收敛", "(b) 解离极限解析式与尺度一致性检验"),
        },
    }
    out_names = {
        "fig1": "fig1_pes_correlation.png",
        "fig2": "fig2_spin_isomer_cv.png",
        "fig3": "fig3_thermochem_decomposition.png",
        "fig4": "fig4_verification_checks.png",
    }

    for lang, out_folder in [("en", EN_DIR), ("zh", ZH_DIR)]:
        panel_dir = ORIGIN_DIR / f"panels_{lang}"
        opju_path = ORIGIN_DIR / f"AQM_Figures_Origin2025b_{lang.upper()}.opju"
        cmds = build_labtalk_for_lang(csv_paths, data, lang, panel_dir)
        run_origin_labtalk(cmds, opju_path, lang)

        for idx, key in enumerate(["fig1", "fig2", "fig3", "fig4"], start=1):
            tl, tr = titles[lang][key]
            compose_two_panel(
                panel_dir / f"panel_{idx}a.png",
                panel_dir / f"panel_{idx}b.png",
                out_folder / out_names[key],
                tl, tr, lang,
            )
        print(f"Composed 4 OriginPro 2025b figures ({lang}) in {out_folder} and saved {opju_path.name}")


if __name__ == "__main__":
    main()
