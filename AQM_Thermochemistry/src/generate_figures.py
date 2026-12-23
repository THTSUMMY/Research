"""
Generate 4 publication-quality figures (300 DPI) in both English (figures/)
and Chinese (figures_zh/) from results/all_results.json.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
RESULTS_JSON = ROOT / "results" / "all_results.json"

HARTREE_TO_KJMOL = 2625.49963948
BOHR_ANG = 0.529177210903
R_GAS = 8.31446261815324


def configure_style(lang: str):
    plt.rcParams.update({
        "figure.dpi": 300,
        "savefig.dpi": 300,
        "font.size": 9.5,
        "axes.titlesize": 10.5,
        "axes.labelsize": 9.5,
        "xtick.labelsize": 8.5,
        "ytick.labelsize": 8.5,
        "legend.fontsize": 8.0,
        "axes.linewidth": 0.9,
        "lines.linewidth": 1.7,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "mathtext.fontset": "stix",
    })
    if lang == "zh":
        plt.rcParams["font.family"] = "sans-serif"
        plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False
    else:
        plt.rcParams["font.family"] = "serif"
        plt.rcParams["font.serif"] = ["Times New Roman", "DejaVu Serif", "STIXGeneral"]


def fig1_pes_correlation(data: dict, out_dir: Path, lang: str):
    fig, axes = plt.subplots(1, 2, figsize=(10.2, 4.1))

    configs = [
        ("H2", "cc-pvtz", data["h2_pes"]["cc-pvtz"], 10.0, (-500, 340), "(a) H$_2$ (cc-pVTZ)" if lang == "en" else "(a) H$_2$ 势能曲线 (cc-pVTZ)"),
        ("LiH", "cc-pvdz", data["lih_pes"]["cc-pvdz"], 9.5, (-270, 260), "(b) LiH (cc-pVDZ)" if lang == "en" else "(b) LiH 势能曲线 (cc-pVDZ)"),
    ]

    for ax, (mol, bas, rows, r_lim, ylim, title) in zip(axes, configs):
        pts = [r for r in rows if r["R"] <= r_lim + 0.6]
        R_ang = np.array([r["R"] * BOHR_ANG for r in pts])
        e_inf = rows[-1]["E_fci"]

        dE_rhf = (np.array([r["E_rhf"] for r in pts]) - e_inf) * HARTREE_TO_KJMOL
        dE_uhf = (np.array([r["E_uhf"] for r in pts]) - e_inf) * HARTREE_TO_KJMOL
        dE_mp2 = (np.array([r["E_mp2"] for r in pts]) - e_inf) * HARTREE_TO_KJMOL
        dE_fci = (np.array([r["E_fci"] for r in pts]) - e_inf) * HARTREE_TO_KJMOL
        s2 = np.array([r["S2_uhf"] for r in pts])

        lbl_rhf = "RHF (mean-field)" if lang == "en" else "RHF (平均场)"
        lbl_uhf = "UHF (broken-sym.)" if lang == "en" else "UHF (对称性破缺)"
        lbl_mp2 = "MP2 (perturbative)" if lang == "en" else "MP2 (二阶微扰)"
        lbl_fci = "Exact FCI" if lang == "en" else "精确 FCI"

        ax.axhline(0.0, color="#666666", lw=0.9, ls=":")
        ax.plot(R_ang, dE_rhf, color="#D62728", ls="--", label=lbl_rhf)
        ax.plot(R_ang, dE_uhf, color="#FF7F0E", ls="-.", label=lbl_uhf)
        ax.plot(R_ang, dE_mp2, color="#9467BD", ls=":", lw=1.9, label=lbl_mp2)
        ax.plot(R_ang, dE_fci, color="#1F77B4", lw=2.1, label=lbl_fci)

        # Mark Coulson-Fischer onset
        cf_idx = np.where(s2 > 1e-3)[0]
        if len(cf_idx) > 0:
            r_cf = R_ang[cf_idx[0]]
            y_cf = dE_uhf[cf_idx[0]]
            ax.scatter([r_cf], [y_cf], color="#FF7F0E", s=34, zorder=5, edgecolor="k", lw=0.6)
            cf_txt = "Coulson–Fischer\npoint" if lang == "en" else "Coulson–Fischer\n临界点"
            ax.annotate(
                cf_txt,
                xy=(r_cf, y_cf),
                xytext=(r_cf + 0.32, y_cf - 115 if mol == "H2" else y_cf - 75),
                fontsize=7.6,
                arrowprops=dict(arrowstyle="->", color="#333333", lw=0.8),
            )

        # Mark v=0 ZPE line inside FCI well
        srow = [r for r in data["summary_table"] if r["molecule"] == mol and r["basis"] == bas and r["method"] == "FCI"][0]
        e_v0 = -srow["D_0_kJmol"]
        r_e = srow["R_e_ang"]
        ax.hlines(e_v0, r_e - 0.16, r_e + 0.22, colors="#2CA02C", lw=1.8, label="$v=0$ (ZPE)" if lang == "en" else "$v=0$ 零点能级")

        ax.set_xlim(R_ang[0], r_lim * BOHR_ANG)
        ax.set_ylim(*ylim)
        ax.set_title(title, fontweight="bold")
        ax.set_xlabel(r"Internuclear distance $R$ ($\mathrm{\AA}$)" if lang == "en" else r"核间距 $R$ ($\mathrm{\AA}$)")
        ax.set_ylabel(r"$E(R) - E_{\mathrm{FCI}}(\infty)$ (kJ mol$^{-1}$)" if lang == "en" else r"相对势能 $E(R) - E_{\mathrm{FCI}}(\infty)$ (kJ mol$^{-1}$)")
        ax.legend(loc="lower right", frameon=True, framealpha=0.92, edgecolor="#CCCCCC")

        # Inset: UHF spin contamination <S^2>
        ins = ax.inset_axes([0.54, 0.60, 0.42, 0.33])
        ins.plot(R_ang, s2, color="#FF7F0E", lw=1.5)
        ins.axhline(1.0, color="#666666", ls=":", lw=0.8)
        ins.set_ylim(-0.05, 1.15)
        ins.set_xlim(R_ang[0], r_lim * BOHR_ANG)
        ins.set_ylabel(r"$\langle \hat{S}^2 \rangle_{\mathrm{UHF}}$", fontsize=7.4)
        ins.set_xlabel(r"$R$ ($\mathrm{\AA}$)", fontsize=7.2, labelpad=1.5)
        ins.tick_params(labelsize=6.7)
        ins.set_facecolor("#FAFAFA")

    plt.tight_layout(w_pad=2.0)
    fig.savefig(out_dir / "fig1_pes_correlation.png", bbox_inches="tight")
    plt.close(fig)


def fig2_spin_isomer_cv(data: dict, out_dir: Path, lang: str):
    tc = data["temperature_curves"]
    T = np.array(tc["T"])

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.4, 4.15))

    # Panel (a): C_{V,int}(T)/R
    ax1.axhline(1.0, color="#888888", ls=":", lw=0.9)
    ax1.axhline(2.0, color="#888888", ls=":", lw=0.9)
    ax1.plot(T, np.array(tc["h2_para_CV"]) / R_GAS, color="#1F77B4", lw=1.8,
             label="Para-H$_2$ (even $J$, $I=0$)" if lang == "en" else "仲氢 para-H$_2$ (偶 $J$, $I=0$)")
    ax1.plot(T, np.array(tc["h2_ortho_CV"]) / R_GAS, color="#2CA02C", lw=1.6, ls="--",
             label="Ortho-H$_2$ (odd $J$, $I=1$)" if lang == "en" else "正氢 ortho-H$_2$ (奇 $J$, $I=1$)")
    ax1.plot(T, np.array(tc["h2_eq_CV"]) / R_GAS, color="#D62728", lw=2.0,
             label="Equilibrium H$_2$" if lang == "en" else "平衡氢 eq-H$_2$")
    ax1.plot(T, np.array(tc["h2_normal_CV"]) / R_GAS, color="#111111", lw=1.9,
             label="Normal H$_2$ (frozen 3:1)" if lang == "en" else "常态氢 normal-H$_2$ (冻结 3:1)")
    ax1.plot(T, np.array(tc["h2_dist_CV"]) / R_GAS, color="#9467BD", lw=1.5, ls="-.",
             label="Naive Boltzmann (no Pauli)" if lang == "en" else "忽略泡利统计 (可分辨核)")
    ax1.plot(T, np.array(tc["lih_CV"]) / R_GAS, color="#FF7F0E", lw=1.6, ls=":",
             label="LiH (heteronuclear, $\\sigma=1$)" if lang == "en" else "LiH (异核分子, $\\sigma=1$)")

    ax1.set_xscale("log")
    ax1.set_xlim(8, 2500)
    ax1.set_ylim(-0.05, 2.75)
    ax1.set_xlabel("Temperature $T$ (K)" if lang == "en" else "温度 $T$ (K)")
    ax1.set_ylabel(r"Internal Heat Capacity $C_{V,\mathrm{int}} / R$" if lang == "en" else r"内自由度定容热容 $C_{V,\mathrm{int}} / R$")
    ax1.set_title("(a) Quantum Spin-Isomer Heat Capacity Anomaly" if lang == "en" else "(a) 全同核自旋统计与分子热容反常", fontweight="bold")
    ax1.text(1050, 0.87, r"Rigid rotor ($R$)" if lang == "en" else r"刚性转子极限 ($R$)", fontsize=7.3, color="#555555")
    ax1.text(9.5, 2.04, r"Rot + Vib ($2R$)" if lang == "en" else r"转动+振动 ($2R$)", fontsize=7.3, color="#555555")
    ax1.legend(loc="upper center", ncol=2, fontsize=6.9, frameon=True, framealpha=0.94, edgecolor="#CCCCCC", columnspacing=0.9, handlelength=1.6)

    # Panel (b): x_ortho(T) and Entropy Difference / Residual Entropy
    x_o = np.array(tc["h2_x_ortho"])
    s_diff = np.array(tc["h2_dist_S_prac"]) - np.array(tc["h2_eq_S_prac"])
    s_norm_res = np.array(tc["h2_normal_S_prac"]) - np.array(tc["h2_eq_S_prac"])

    color_left = "#1F77B4"
    color_right = "#D62728"
    l1, = ax2.plot(T, x_o, color=color_left, lw=2.0,
                   label=r"Equilibrium ortho fraction $x_{\mathrm{ortho}}(T)$" if lang == "en" else r"平衡态正氢分数 $x_{\mathrm{ortho}}(T)$")
    ax2.axhline(0.75, color=color_left, ls=":", lw=1.0)
    ax2.text(180, 0.775, r"High-$T$ limit $3/4$" if lang == "en" else r"高温统计极限 $3/4$", fontsize=7.4, color=color_left)
    ax2.set_xscale("log")
    ax2.set_xlim(5, 1000)
    ax2.set_ylim(-0.04, 0.94)
    ax2.set_xlabel("Temperature $T$ (K)" if lang == "en" else "温度 $T$ (K)")
    ax2.set_ylabel(r"Ortho-H$_2$ Mole Fraction $x_{\mathrm{ortho}}$" if lang == "en" else r"正氢摩尔分数 $x_{\mathrm{ortho}}$", color=color_left)
    ax2.tick_params(axis="y", labelcolor=color_left)

    ax2r = ax2.twinx()
    ax2r.spines["top"].set_visible(False)
    l2, = ax2r.plot(T, s_diff, color=color_right, lw=1.8, ls="--",
                    label=r"$S_{\mathrm{dist}} - S_{\mathrm{eq}}^{\mathrm{prac}} \to R\ln 2 = 5.76$" if lang == "en" else r"对称数熵差 $S_{\mathrm{dist}} - S_{\mathrm{eq}}^{\mathrm{prac}} \to R\ln 2$")
    l3, = ax2r.plot(T, s_norm_res, color="#2CA02C", lw=1.8, ls="-.",
                    label=r"$S_{\mathrm{norm}} - S_{\mathrm{eq}} \to R\ln 4 + \frac{3}{4}R\ln 3$" if lang == "en" else r"常态氢熵差 $S_{\mathrm{norm}} - S_{\mathrm{eq}}$ (0 K 达 $18.38$)")
    ax2r.axhline(R_GAS * math.log(2.0), color=color_right, ls=":", lw=0.9)
    ax2r.axhline(R_GAS * math.log(4.0) + 0.75 * R_GAS * math.log(3.0), color="#2CA02C", ls=":", lw=0.9)
    ax2r.text(140, 18.7, r"$R\ln 4 + \frac{3}{4}R\ln 3 = 18.38$", fontsize=7.2, color="#2CA02C")
    ax2r.set_ylim(-0.6, 20.8)
    ax2r.set_ylabel(r"Entropy Difference $\Delta S$ (J mol$^{-1}$ K$^{-1}$)" if lang == "en" else r"摩尔熵差 $\Delta S$ (J mol$^{-1}$ K$^{-1}$)", color="#333333")

    lines = [l1, l2, l3]
    labels = [l.get_label() for l in lines]
    ax2.legend(lines, labels, loc="center right", bbox_to_anchor=(0.99, 0.56), fontsize=7.1, frameon=True, framealpha=0.93, edgecolor="#CCCCCC")
    ax2.set_title("(b) Ortho–Para Equilibrium & Symmetry Entropy" if lang == "en" else "(b) 正仲氢平衡与泡利对称性熵检验", fontweight="bold")

    plt.tight_layout(w_pad=2.2)
    fig.savefig(out_dir / "fig2_spin_isomer_cv.png", bbox_inches="tight")
    plt.close(fig)


def fig3_thermochem_decomposition(data: dict, out_dir: Path, lang: str):
    rows = data["summary_table"]
    nist = data["nist_ref"]

    def get_row(mol, bas, meth):
        return [r for r in rows if r["molecule"] == mol and r["basis"] == bas and r["method"] == meth][0]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.4, 4.15))

    # Panel (a): Method & Basis Progression of D_0 for H2 and LiH vs NIST
    h2_labels = ["RHF\ncc-pVTZ", "FCI\nSTO-3G", "FCI\n6-31G", "FCI\ncc-pVDZ", "FCI\ncc-pVTZ", "NIST\nExp." if lang == "en" else "NIST\n实验值"]
    h2_vals = [
        get_row("H2", "cc-pvtz", "RHF")["D_0_kJmol"],
        get_row("H2", "sto-3g", "FCI")["D_0_kJmol"],
        get_row("H2", "6-31g", "FCI")["D_0_kJmol"],
        get_row("H2", "cc-pvdz", "FCI")["D_0_kJmol"],
        get_row("H2", "cc-pvtz", "FCI")["D_0_kJmol"],
        nist["H2"]["D_0_kJmol"],
    ]
    colors_h2 = ["#D62728", "#AEC7E8", "#6BAED6", "#3182BD", "#08519C", "#2CA02C"]
    x1 = np.arange(len(h2_labels))
    bars1 = ax1.bar(x1, h2_vals, width=0.58, color=colors_h2, edgecolor="k", lw=0.6)
    ax1.axhline(nist["H2"]["D_0_kJmol"], color="#2CA02C", ls="--", lw=1.0)
    ax1.axhspan(nist["H2"]["D_0_kJmol"] - 4.184, nist["H2"]["D_0_kJmol"] + 4.184, color="#2CA02C", alpha=0.14,
                label=r"Chemical accuracy ($\pm 4.18$ kJ/mol)" if lang == "en" else r"化学精度区间 ($\pm 4.18$ kJ/mol)")
    for b, v in zip(bars1, h2_vals):
        ax1.text(b.get_x() + b.get_width() / 2, v + 6, f"{v:.1f}", ha="center", va="bottom", fontsize=7.6)
    ax1.set_xticks(x1)
    ax1.set_xticklabels(h2_labels, fontsize=7.8)
    ax1.set_ylim(0, 565)
    ax1.set_ylabel(r"0 K Bond Dissociation Energy $D_0$ (kJ mol$^{-1}$)" if lang == "en" else r"0 K 键解离能 $D_0$ (kJ mol$^{-1}$)")
    ax1.set_title("(a) H$_2$ Basis & Correlation Convergence" if lang == "en" else "(a) H$_2$ 键解离能的方法与基组收敛", fontweight="bold")
    ax1.legend(loc="lower right", fontsize=7.5, frameon=True)

    # Panel (b): LiH Progression of D_0 vs NIST + Waterfall Error Breakdown
    lih_labels = ["RHF\ncc-pVDZ", "FCI\nSTO-3G", "FCI\n6-31G", "FCI\n6-31G**", "FCI\ncc-pVDZ", "NIST\nExp." if lang == "en" else "NIST\n实验值"]
    lih_vals = [
        get_row("LiH", "cc-pvdz", "RHF")["D_0_kJmol"],
        get_row("LiH", "sto-3g", "FCI")["D_0_kJmol"],
        get_row("LiH", "6-31g", "FCI")["D_0_kJmol"],
        get_row("LiH", "6-31g**", "FCI")["D_0_kJmol"],
        get_row("LiH", "cc-pvdz", "FCI")["D_0_kJmol"],
        nist["LiH"]["D_0_kJmol"],
    ]
    colors_lih = ["#D62728", "#FDD0A2", "#FDAE6B", "#E6550D", "#A63603", "#2CA02C"]
    x2 = np.arange(len(lih_labels))
    bars2 = ax2.bar(x2, lih_vals, width=0.58, color=colors_lih, edgecolor="k", lw=0.6)
    ax2.axhline(nist["LiH"]["D_0_kJmol"], color="#2CA02C", ls="--", lw=1.0)
    ax2.axhspan(nist["LiH"]["D_0_kJmol"] - 4.184, nist["LiH"]["D_0_kJmol"] + 4.184, color="#2CA02C", alpha=0.14,
                label=r"Chemical accuracy ($\pm 4.18$ kJ/mol)" if lang == "en" else r"化学精度区间 ($\pm 4.18$ kJ/mol)")
    for b, v in zip(bars2, lih_vals):
        ax2.text(b.get_x() + b.get_width() / 2, v + 4, f"{v:.1f}", ha="center", va="bottom", fontsize=7.6)
    ax2.set_xticks(x2)
    ax2.set_xticklabels(lih_labels, fontsize=7.8)
    ax2.set_ylim(0, 295)
    ax2.set_ylabel(r"0 K Bond Dissociation Energy $D_0$ (kJ mol$^{-1}$)" if lang == "en" else r"0 K 键解离能 $D_0$ (kJ mol$^{-1}$)")
    ax2.set_title("(b) LiH Basis & Correlation Convergence" if lang == "en" else "(b) LiH 键解离能的方法与基组收敛", fontweight="bold")
    ax2.legend(loc="lower right", fontsize=7.5, frameon=True)

    plt.tight_layout(w_pad=2.0)
    fig.savefig(out_dir / "fig3_thermochem_decomposition.png", bbox_inches="tight")
    plt.close(fig)


def fig4_verification_checks(data: dict, out_dir: Path, lang: str):
    ver = data["verifications"]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.3, 4.05))

    # Panel (a): Molecular Virial Theorem Residual 2<T> + <V> + R*(dE/dR) across basis sets
    styles = [
        ("H2_sto-3g", "STO-3G", "#D62728", "--"),
        ("H2_cc-pvdz", "cc-pVDZ", "#FF7F0E", "-."),
        ("H2_cc-pvtz", "cc-pVTZ", "#1F77B4", "-"),
    ]
    ax1.axhline(0.0, color="#333333", ls=":", lw=1.0)
    for key, label, col, ls in styles:
        vc = ver["virial_theorem"][key]
        R_ang = np.array(vc["R"]) * BOHR_ANG
        res = np.array(vc["residual"])
        ratio_re = vc["virial_ratio_Re"]
        lbl = f"H$_2$ FCI/{label} ($-\\langle V\\rangle/\\langle T\\rangle|_{{R_e}}={ratio_re:.4f}$)"
        ax1.plot(R_ang, res, color=col, ls=ls, lw=1.8, label=lbl)

    ax1.set_xlim(0.35, 3.8)
    ax1.set_xlabel(r"Internuclear distance $R$ ($\mathrm{\AA}$)" if lang == "en" else r"核间距 $R$ ($\mathrm{\AA}$)")
    ax1.set_ylabel(r"Virial Residual $2\langle \hat{T}\rangle + \langle \hat{V}\rangle + R\frac{dE}{dR}$ ($E_h$)" if lang == "en" else r"维里定理残差 $2\langle \hat{T}\rangle + \langle \hat{V}\rangle + R\frac{dE}{dR}$ ($E_h$)")
    ax1.set_title("(a) Molecular Virial Theorem Convergence" if lang == "en" else "(a) 分子维里定理随基组完备性的收敛检验", fontweight="bold")
    ax1.legend(loc="upper right", fontsize=7.4, frameon=True, framealpha=0.92, edgecolor="#CCCCCC")

    # Panel (b): Analytical Dissociation Limit Check in H2/STO-3G (RHF vs 0.5*(J11 - 1/R) & FCI -> 0)
    rows = [r for r in data["h2_pes"]["sto-3g"] if r["R"] <= 10.5]
    R_bohr = np.array([r["R"] for r in rows])
    e2h = 2.0 * data["atom_refs"]["sto-3g"]["E_H"]
    err_rhf = np.array([r["E_rhf"] - e2h for r in rows])
    err_uhf = np.array([r["E_uhf"] - e2h for r in rows])
    err_fci = np.array([r["E_fci"] - e2h for r in rows])
    j11_half = 0.5 * 0.7746059439  # exact (1s1s|1s1s)/2 in STO-3G

    # Large-R analytical asymptotic form: 0.5*(J11 - 1/R)
    R_asy = np.linspace(2.6, 10.2, 100)
    asy_curve = j11_half - 0.5 / R_asy

    ax2.axhline(0.0, color="#333333", ls=":", lw=0.9)
    ax2.axhline(j11_half, color="#D62728", ls=":", lw=1.0)
    ax2.plot(R_bohr, err_rhf, color="#D62728", lw=1.9,
             label="RHF: $E_{\\mathrm{RHF}}(R) - 2E(\\mathrm{H})$")
    ax2.plot(R_asy, asy_curve, color="#111111", ls="--", lw=1.5,
             label=r"Analytic asymptote $\frac{1}{2}(J_{11} - 1/R)$" if lang == "en" else r"解析渐近式 $\frac{1}{2}(J_{11} - 1/R)$")
    ax2.plot(R_bohr, err_uhf, color="#FF7F0E", ls="-.", lw=1.7,
             label="UHF: $E_{\\mathrm{UHF}}(R) - 2E(\\mathrm{H})$")
    ax2.plot(R_bohr, err_fci, color="#1F77B4", lw=2.0,
             label="FCI: $E_{\\mathrm{FCI}}(R) - 2E(\\mathrm{H}) \\to 0$")

    ax2.text(5.2, j11_half + 0.015, r"$\frac{1}{2}J_{11} = 0.3873\ E_h$ (1017 kJ/mol)", fontsize=7.6, color="#D62728")
    ax2.set_xlim(0.8, 10.2)
    ax2.set_ylim(-0.24, 0.46)
    ax2.set_xlabel(r"Internuclear distance $R$ ($a_0$)" if lang == "en" else r"核间距 $R$ (玻尔 $a_0$)")
    ax2.set_ylabel(r"$E(R) - 2E(\mathrm{H})$ ($E_h$)" if lang == "en" else r"相对解离极限能量 $E(R) - 2E(\mathrm{H})$ ($E_h$)")
    ax2.set_title("(b) Analytical Dissociation & Size-Consistency Check" if lang == "en" else "(b) 解离极限解析式与尺度一致性验证", fontweight="bold")
    ax2.legend(loc="lower right", fontsize=7.4, frameon=True, framealpha=0.92, edgecolor="#CCCCCC")

    plt.tight_layout(w_pad=2.1)
    fig.savefig(out_dir / "fig4_verification_checks.png", bbox_inches="tight")
    plt.close(fig)


def main():
    with open(RESULTS_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)

    for lang, folder in [("en", ROOT / "figures"), ("zh", ROOT / "figures_zh")]:
        folder.mkdir(parents=True, exist_ok=True)
        configure_style(lang)
        fig1_pes_correlation(data, folder, lang)
        fig2_spin_isomer_cv(data, folder, lang)
        fig3_thermochem_decomposition(data, folder, lang)
        fig4_verification_checks(data, folder, lang)
        print(f"Generated 4 figures ({lang}) in {folder}")


if __name__ == "__main__":
    main()
