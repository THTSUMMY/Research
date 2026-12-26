"""
Build low-text visual workflow flowcharts natively in PowerPoint (.pptx) for both
English and Chinese manuscripts, embedding programmatic mini data plots generated
directly from results/all_results.json and data/basis_sets.json (no generative AI).

Outputs:
  - figures_ppt/AQM_Flowchart_EN.pptx
  - figures_ppt/AQM_Flowchart_ZH.pptx
  - figures/fig0_workflow_flowchart.png       (exported via PowerPoint COM)
  - figures_zh/fig0_workflow_flowchart.png    (exported via PowerPoint COM)
"""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parent.parent
RESULTS_JSON = ROOT / "results" / "all_results.json"
BASIS_JSON = ROOT / "data" / "basis_sets.json"
PPT_DIR = ROOT / "figures_ppt"
SPARK_DIR = PPT_DIR / "_mini_plots"
EN_OUT = ROOT / "figures" / "fig0_workflow_flowchart.png"
ZH_OUT = ROOT / "figures_zh" / "fig0_workflow_flowchart.png"

HARTREE_TO_KJMOL = 2625.49963948
BOHR_ANG = 0.529177210903
R_GAS = 8.31446261815324

# Palette
C_NAVY = RGBColor(0x1B, 0x36, 0x5D)
C_BLUE = RGBColor(0x1F, 0x77, 0xB4)
C_TEAL = RGBColor(0x16, 0x8A, 0x7E)
C_AMBER = RGBColor(0xD9, 0x6B, 0x18)
C_CRIMSON = RGBColor(0xB8, 0x2B, 0x35)
C_GREEN = RGBColor(0x27, 0x7D, 0x46)
C_BG = RGBColor(0xF7, 0xF9, 0xFC)
C_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
C_BORDER = RGBColor(0xD2, 0xDC, 0xE8)
C_TEXT = RGBColor(0x22, 0x2C, 0x38)
C_MUTED = RGBColor(0x5A, 0x67, 0x77)
C_BADGE_BG = RGBColor(0xEA, 0xF5, 0xEE)
C_BADGE_BDR = RGBColor(0x8B, 0xC9, 0xA2)


def generate_mini_plots(data: dict, basis_db: dict) -> dict[str, Path]:
    """Generate 4 crisp programmatic mini data plots from actual computed data."""
    SPARK_DIR.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "axes.edgecolor": "#445566",
        "axes.linewidth": 1.0,
        "xtick.labelsize": 7.5,
        "ytick.labelsize": 7.5,
    })

    out: dict[str, Path] = {}

    # 1. Mini Plot 1: Contracted GTO radial functions (H 1s in STO-3G vs cc-pVTZ 1s, 2p)
    fig, ax = plt.subplots(figsize=(2.6, 1.55), dpi=300)
    r = np.linspace(0.0, 4.0, 250)
    # Extract H 1s STO-3G contraction
    def eval_s(shells, idx=0):
        sh = shells[idx]
        exps = [float(e) for e in sh["exponents"]]
        coefs = [float(c) for c in sh["coefficients"][0]]
        val = np.zeros_like(r)
        for a, c in zip(exps, coefs):
            norm = (2.0 * a / math.pi) ** 0.75
            val += c * norm * np.exp(-a * r * r)
        return val / (np.max(np.abs(val)) + 1e-12)

    h_sto = basis_db["sto-3g"]["elements"]["1"]["electron_shells"]
    h_tz = basis_db["cc-pvtz"]["elements"]["1"]["electron_shells"]
    y_sto = eval_s(h_sto, 0)
    y_tz_s = eval_s(h_tz, 0)
    # 2p radial function r * exp(-a r^2)
    p_shell = [s for s in h_tz if 1 in s["angular_momentum"]][0]
    a_p = float(p_shell["exponents"][0])
    y_p = r * np.exp(-a_p * r * r)
    y_p = y_p / np.max(y_p)

    ax.plot(r, y_sto, "--", color="#D62728", lw=1.3, label="STO-3G 1s")
    ax.plot(r, y_tz_s, "-", color="#1F77B4", lw=1.5, label="cc-pVTZ 1s")
    ax.plot(r, y_p, "-.", color="#168A7E", lw=1.3, label="cc-pVTZ 2p")
    ax.fill_between(r, 0, y_tz_s, color="#1F77B4", alpha=0.08)
    ax.set_xlim(0, 3.8)
    ax.set_ylim(-0.04, 1.15)
    ax.set_xticks([0, 1, 2, 3])
    ax.set_yticks([0, 0.5, 1.0])
    ax.set_xlabel("r (a₀)", fontsize=7.5, labelpad=1)
    ax.legend(loc="upper right", fontsize=6.3, frameon=True, framealpha=0.92, edgecolor="#CCCCCC", handlelength=1.6)
    ax.tick_params(length=2.5, pad=1.5)
    fig.tight_layout(pad=0.25)
    p1 = SPARK_DIR / "mini_1_gto.png"
    fig.savefig(p1, dpi=300, facecolor="white")
    plt.close(fig)
    out["gto"] = p1

    # 2. Mini Plot 2: H2/cc-pVTZ PES (RHF vs UHF vs FCI)
    fig, ax = plt.subplots(figsize=(2.6, 1.55), dpi=300)
    h2_rows = [row for row in data["h2_pes"]["cc-pvtz"] if row["R"] <= 8.5]
    e_inf = data["h2_pes"]["cc-pvtz"][-1]["E_fci"]
    R_a = np.array([row["R"] * BOHR_ANG for row in h2_rows])
    e_rhf = np.array([(row["E_rhf"] - e_inf) * HARTREE_TO_KJMOL for row in h2_rows])
    e_uhf = np.array([(row["E_uhf"] - e_inf) * HARTREE_TO_KJMOL for row in h2_rows])
    e_fci = np.array([(row["E_fci"] - e_inf) * HARTREE_TO_KJMOL for row in h2_rows])

    ax.axhline(0, color="#888888", ls=":", lw=0.8)
    ax.plot(R_a, e_rhf, "--", color="#D62728", lw=1.25, label="RHF")
    ax.plot(R_a, e_uhf, "-.", color="#FF7F0E", lw=1.25, label="UHF")
    ax.plot(R_a, e_fci, "-", color="#1F77B4", lw=1.55, label="FCI")
    ax.set_xlim(0.35, 4.4)
    ax.set_ylim(-500, 620)
    ax.set_xticks([1, 2, 3, 4])
    ax.set_yticks([-400, 0, 400])
    ax.set_xlabel("R (Å)", fontsize=7.5, labelpad=1)
    ax.legend(loc="upper right", fontsize=6.5, frameon=True, framealpha=0.92, edgecolor="#CCCCCC", handlelength=1.6)
    ax.tick_params(length=2.5, pad=1.5)
    fig.tight_layout(pad=0.25)
    p2 = SPARK_DIR / "mini_2_pes.png"
    fig.savefig(p2, dpi=300, facecolor="white")
    plt.close(fig)
    out["pes"] = p2

    # 3. Mini Plot 3: Anharmonic DVR potential well with v=0,1,2,3 levels & ZPE
    fig, ax = plt.subplots(figsize=(2.6, 1.55), dpi=300)
    h2_well = [row for row in data["h2_pes"]["cc-pvtz"] if 0.7 <= row["R"] <= 5.2]
    Rw = np.array([row["R"] * BOHR_ANG for row in h2_well])
    Ew = np.array([(row["E_fci"] - e_inf) * HARTREE_TO_KJMOL for row in h2_well])
    e_min = float(np.min(Ew))
    # Smooth interpolation for crisp turning points
    from scipy.interpolate import CubicSpline
    cs = CubicSpline(Rw, Ew)
    R_fine = np.linspace(Rw[0], Rw[-1], 400)
    E_fine = cs(R_fine)

    ax.plot(R_fine, E_fine, "-", color="#1B365D", lw=1.5)
    # Approximate v=0,1,2,3 levels from computed H2/cc-pVTZ ZPE & nu_01
    h2_tz = [r for r in data["summary_table"] if r["molecule"] == "H2" and r["basis"] == "cc-pvtz" and r["method"].endswith("FCI")][0]
    zpe = h2_tz["ZPE_kJmol"]
    nu01_kj = h2_tz["nu_01_cm1"] * 0.0119626565
    levels = [
        (e_min + zpe, "#277D46", "v=0 (ZPE)"),
        (e_min + zpe + nu01_kj, "#168A7E", "v=1"),
        (e_min + zpe + 1.94 * nu01_kj, "#5DA5A0", "v=2"),
        (e_min + zpe + 2.82 * nu01_kj, "#8BC0BC", "v=3"),
    ]
    for lv, col, lbl in levels:
        mask = E_fine <= lv
        if np.any(mask):
            idx = np.where(mask)[0]
            x0, x1 = R_fine[idx[0]], R_fine[idx[-1]]
            ax.plot([x0, x1], [lv, lv], "-", color=col, lw=1.35)
    # Shaded ZPE gap
    mask0 = E_fine <= (e_min + zpe)
    ax.fill_between(R_fine[mask0], E_fine[mask0], e_min + zpe, color="#277D46", alpha=0.22)
    ax.annotate("v=0..3", xy=(1.35, e_min + zpe + 1.5 * nu01_kj), fontsize=6.5, color="#168A7E", fontweight="bold")
    ax.annotate("ZPE", xy=(1.22, e_min + 0.35 * zpe), fontsize=6.5, color="#277D46", fontweight="bold")
    ax.set_xlim(0.35, 2.45)
    ax.set_ylim(-485, 45)
    ax.set_xticks([0.5, 1.0, 1.5, 2.0])
    ax.set_yticks([-400, -200, 0])
    ax.set_xlabel("R (Å)", fontsize=7.5, labelpad=1)
    ax.tick_params(length=2.5, pad=1.5)
    fig.tight_layout(pad=0.25)
    p3 = SPARK_DIR / "mini_3_dvr.png"
    fig.savefig(p3, dpi=300, facecolor="white")
    plt.close(fig)
    out["dvr"] = p3

    # 4. Mini Plot 4: Spin-isomer Cv,int / R (eq-H2, para-H2, normal-H2, LiH)
    fig, ax = plt.subplots(figsize=(2.6, 1.55), dpi=300)
    tc = data["temperature_curves"]
    T = np.array(tc["T"])
    m = (T >= 10.0) & (T <= 2500.0)
    ax.semilogx(T[m], np.array(tc["h2_eq_CV"])[m] / R_GAS, "-", color="#D62728", lw=1.35, label="eq-H₂")
    ax.semilogx(T[m], np.array(tc["h2_para_CV"])[m] / R_GAS, "-", color="#1F77B4", lw=1.25, label="para")
    ax.semilogx(T[m], np.array(tc["h2_normal_CV"])[m] / R_GAS, "-", color="#222222", lw=1.25, label="norm")
    ax.semilogx(T[m], np.array(tc["lih_CV"])[m] / R_GAS, ":", color="#FF7F0E", lw=1.35, label="LiH")
    ax.set_xlim(10, 2500)
    ax.set_ylim(-0.05, 2.75)
    ax.set_yticks([0, 1, 2])
    ax.set_xlabel("T (K)", fontsize=7.5, labelpad=1)
    ax.legend(loc="upper right", fontsize=6.0, frameon=True, framealpha=0.92, edgecolor="#CCCCCC", handlelength=1.4, labelspacing=0.2)
    ax.tick_params(length=2.5, pad=1.5)
    fig.tight_layout(pad=0.25)
    p4 = SPARK_DIR / "mini_4_cv.png"
    fig.savefig(p4, dpi=300, facecolor="white")
    plt.close(fig)
    out["cv"] = p4

    return out


def _set_font(run, lang: str, size: float, bold: bool = False, color: RGBColor = C_TEXT):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    run.font.name = "Microsoft YaHei" if lang == "zh" else "Segoe UI"


def _add_rounded_box(slide, left, top, width, height, fill_rgb, border_rgb, border_pt=1.25, radius=0.06):
    shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height))
    shp.adjustments[0] = radius
    shp.fill.solid()
    shp.fill.fore_color.rgb = fill_rgb
    shp.line.color.rgb = border_rgb
    shp.line.width = Pt(border_pt)
    shp.shadow.inherit = False
    return shp


def _add_textbox(slide, left, top, width, height, text, lang, size, bold=False, color=C_TEXT, align=PP_ALIGN.CENTER):
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.04)
    tf.margin_right = Inches(0.04)
    tf.margin_top = Inches(0.02)
    tf.margin_bottom = Inches(0.02)
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = align
    r = p.add_run()
    r.text = text
    _set_font(r, lang, size, bold=bold, color=color)
    return tb


def _add_tag_pill(slide, left, top, width, height, text, lang, fill_rgb, border_rgb, text_rgb, size=8.5, bold=True):
    shp = _add_rounded_box(slide, left, top, width, height, fill_rgb, border_rgb, border_pt=0.9, radius=0.35)
    tf = shp.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.04)
    tf.margin_right = Inches(0.04)
    tf.margin_top = Inches(0.01)
    tf.margin_bottom = Inches(0.01)
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = text
    _set_font(r, lang, size, bold=bold, color=text_rgb)
    return shp


def build_pptx(lang: str, mini_plots: dict[str, Path], out_pptx: Path):
    """Build a crisp, low-text 16:7.4 PowerPoint workflow slide."""
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(6.20)
    slide = prs.slides.add_slide(prs.slide_layouts[6])  # blank

    # Clean light background
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = C_BG

    # Top title banner strip (minimal, sleek)
    if lang == "zh":
        main_title = "第一性原理“量子力学 → 分子热化学”计算与验证流程图"
        sub_title = "纯 Python 解析积分  •  二次量子化 FCI  •  Colbert–Miller DVR  •  全同核泡利统计  •  9 项自动化物理核验"
        stages = [
            {
                "num": "01",
                "title": "高斯基组与解析积分",
                "accent": C_NAVY,
                "plot": mini_plots["gto"],
                "eq": "S, T, V, (pq|rs)",
                "tags": ["STO-3G → cc-pVTZ", "McMurchie–Davidson", "H₂ & LiH (223 构型)"],
                "out": "分子轨道积分",
            },
            {
                "num": "02",
                "title": "二次量子化与 FCI",
                "accent": C_BLUE,
                "plot": mini_plots["pes"],
                "eq": "Ĥₑ = ∑ hₚq Êₚq + ½ ∑ g ÊÊ",
                "tags": ["RHF / UHF / MP2", "AE-FCI & FC-FCI", "⟨Ŝ²⟩ & 1-RDM"],
                "out": "绝热势能面 E(R)",
            },
            {
                "num": "03",
                "title": "核运动非谐 DVR",
                "accent": C_TEAL,
                "plot": mini_plots["dvr"],
                "eq": "[−(ℏ²/2μ)d²/dR² + V(J)] χ = Eχ",
                "tags": ["Colbert–Miller sinc", "自适应 Jmax ≤ 58", "ZPE, ν₀₁, B₀, D₀"],
                "out": "精确振转能谱 E_{v,J}",
            },
            {
                "num": "04",
                "title": "泡利自旋与热化学",
                "accent": C_AMBER,
                "plot": mini_plots["cv"],
                "eq": "Z(T) = ∑偶(2J+1)e⁻ᵝᵋ + 3∑奇(2J+1)e⁻ᵝᵋ",
                "tags": ["正/仲氢 → σ = 2", "3 级 RRHO 对照", "ΔH°₂₉₈, S°₂₉₈, Cₚ°"],
                "out": "宏观热化学基准",
            },
        ]
        ver_label = "闭环物理核验"
        ver_sub = "9 项自动校验 + 13 项单元测试"
        ver_badges = [
            "SCF 223/223 收敛",
            "变分界 0 违背",
            "维里 −V/T = 2.002",
            "R→∞ 解析一致",
            "DVR 尾概率 < 10⁻⁶",
            "第三定律 & σ = 2",
        ]
    else:
        main_title = "First-Principles Quantum Mechanics to Molecular Thermochemistry Pipeline"
        sub_title = "Analytical GTO Integrals  •  Second-Quantized FCI  •  Colbert–Miller DVR  •  Pauli Spin Statistics  •  9 Automated Checks"
        stages = [
            {
                "num": "01",
                "title": "Basis & GTO Integrals",
                "accent": C_NAVY,
                "plot": mini_plots["gto"],
                "eq": "S, T, V, (pq|rs)",
                "tags": ["STO-3G → cc-pVTZ", "McMurchie–Davidson", "223 Geometries"],
                "out": "MO Integrals",
            },
            {
                "num": "02",
                "title": "Second-Quantized FCI",
                "accent": C_BLUE,
                "plot": mini_plots["pes"],
                "eq": "Ĥₑ = ∑ hₚq Êₚq + ½ ∑ g ÊÊ",
                "tags": ["RHF / UHF / MP2", "AE-FCI & FC-FCI", "⟨Ŝ²⟩ & 1-RDM"],
                "out": "PES  E_el(R)",
            },
            {
                "num": "03",
                "title": "Nuclear Sinc-DVR",
                "accent": C_TEAL,
                "plot": mini_plots["dvr"],
                "eq": "[−(ℏ²/2μ)d²/dR² + V(J)] χ = Eχ",
                "tags": ["Colbert–Miller DVR", "Adaptive Jmax ≤ 58", "ZPE, ν₀₁, B₀, D₀"],
                "out": "Bound Levels E_{v,J}",
            },
            {
                "num": "04",
                "title": "Pauli Spin & Thermo",
                "accent": C_AMBER,
                "plot": mini_plots["cv"],
                "eq": "Z(T) = ∑even(2J+1)e⁻ᵝᵋ + 3∑odd(2J+1)e⁻ᵝᵋ",
                "tags": ["Ortho/Para → σ = 2", "3-Tier RRHO Audit", "ΔH°₂₉₈, S°₂₉₈, Cₚ°"],
                "out": "NIST-JANAF Output",
            },
        ]
        ver_label = "PHYSICS VERIFICATION"
        ver_sub = "9 Checks + 13 Unit Tests"
        ver_badges = [
            "SCF 223/223 Conv.",
            "Variational: 0 Viol.",
            "Virial −V/T = 2.002",
            "Exact R→∞ Limit",
            "DVR Tail < 10⁻⁶",
            "3rd Law & σ = 2",
        ]

    # Header bar
    hdr = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.0), Inches(0.0), Inches(13.333), Inches(0.76))
    hdr.fill.solid()
    hdr.fill.fore_color.rgb = C_NAVY
    hdr.line.fill.background()
    _add_textbox(slide, 0.35, 0.06, 12.6, 0.38, main_title, lang, 16.5, bold=True, color=C_WHITE, align=PP_ALIGN.LEFT)
    _add_textbox(slide, 0.35, 0.43, 12.6, 0.26, sub_title, lang, 9.2, bold=False, color=RGBColor(0xC8, 0xD9, 0xEC), align=PP_ALIGN.LEFT)

    # 4 Main Stage Cards
    card_w = 2.94
    card_h = 3.92
    gap = 0.31
    x_start = 0.32
    y_top = 0.98

    for idx, st in enumerate(stages):
        cx = x_start + idx * (card_w + gap)
        accent = st["accent"]

        # Main card body
        _add_rounded_box(slide, cx, y_top, card_w, card_h, C_WHITE, C_BORDER, border_pt=1.25, radius=0.05)

        # Colored header pill inside card
        _add_rounded_box(slide, cx + 0.08, y_top + 0.08, card_w - 0.16, 0.44, accent, accent, border_pt=0.5, radius=0.14)
        # Step number badge
        _add_tag_pill(slide, cx + 0.14, y_top + 0.14, 0.40, 0.32, st["num"], lang, C_WHITE, C_WHITE, accent, size=10.5, bold=True)
        _add_textbox(slide, cx + 0.58, y_top + 0.11, card_w - 0.72, 0.38, st["title"], lang, 11.2, bold=True, color=C_WHITE, align=PP_ALIGN.LEFT)

        # Compact equation bar
        _add_rounded_box(slide, cx + 0.10, y_top + 0.60, card_w - 0.20, 0.36, RGBColor(0xF1, 0xF5, 0xFA), RGBColor(0xD8, 0xE2, 0xEE), border_pt=0.75, radius=0.12)
        eq_size = 8.4 if len(st["eq"]) > 32 else 9.3
        _add_textbox(slide, cx + 0.12, y_top + 0.61, card_w - 0.24, 0.34, st["eq"], lang, eq_size, bold=True, color=C_NAVY, align=PP_ALIGN.CENTER)

        # Mini data plot image (real computed data!)
        pic_w = card_w - 0.22
        pic_h = 1.64
        slide.shapes.add_picture(str(st["plot"]), Inches(cx + 0.11), Inches(y_top + 1.03), width=Inches(pic_w), height=Inches(pic_h))
        # Subtle frame around mini plot
        frame = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(cx + 0.11), Inches(y_top + 1.03), Inches(pic_w), Inches(pic_h))
        frame.fill.background()
        frame.line.color.rgb = RGBColor(0xD5, 0xDE, 0xE8)
        frame.line.width = Pt(0.8)

        # 3 concise pill tags (no paragraph text!)
        tag_y = y_top + 2.77
        for t_idx, tag_txt in enumerate(st["tags"]):
            ty = tag_y + t_idx * 0.33
            _add_tag_pill(
                slide, cx + 0.14, ty, card_w - 0.28, 0.27, tag_txt, lang,
                RGBColor(0xF6, 0xF8, 0xFB), RGBColor(0xDC, 0xE4, 0xEE), C_TEXT, size=8.6, bold=False
            )

        # Connector arrow to next stage
        if idx < 3:
            ax = cx + card_w + 0.04
            ay = y_top + 1.72
            arr = slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(ax), Inches(ay), Inches(gap - 0.08), Inches(0.32))
            arr.fill.solid()
            arr.fill.fore_color.rgb = accent
            arr.line.fill.background()

    # Bottom Verification Feedback Strip
    vy = 5.10
    vh = 0.90
    _add_rounded_box(slide, 0.32, vy, 12.69, vh, C_WHITE, C_BADGE_BDR, border_pt=1.5, radius=0.14)

    # Left green badge header inside strip
    _add_rounded_box(slide, 0.42, vy + 0.11, 2.30, vh - 0.22, C_GREEN, C_GREEN, border_pt=0.5, radius=0.16)
    _add_textbox(slide, 0.46, vy + 0.14, 2.22, 0.34, ver_label, lang, 10.5, bold=True, color=C_WHITE, align=PP_ALIGN.CENTER)
    _add_textbox(slide, 0.46, vy + 0.45, 2.22, 0.28, ver_sub, lang, 8.2, bold=False, color=RGBColor(0xD9, 0xF2, 0xE2), align=PP_ALIGN.CENTER)

    # 6 compact green check pills (2 rows x 3 cols? No, 1 clean row of 6 pills!)
    bx0 = 2.86
    bw = 1.62
    bgap = 0.085
    for i, btxt in enumerate(ver_badges):
        bx = bx0 + i * (bw + bgap)
        _add_tag_pill(slide, bx, vy + 0.20, bw, 0.50, "✓ " + btxt, lang, C_BADGE_BG, C_BADGE_BDR, C_GREEN, size=8.4, bold=True)

    # Subtle upward feedback arrows from verification strip to all 4 stages
    for idx in range(4):
        cx = x_start + idx * (card_w + gap) + card_w / 2.0
        up_arr = slide.shapes.add_shape(MSO_SHAPE.UP_ARROW, Inches(cx - 0.09), Inches(y_top + card_h + 0.02), Inches(0.18), Inches(0.16))
        up_arr.fill.solid()
        up_arr.fill.fore_color.rgb = C_GREEN
        up_arr.line.fill.background()

    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_pptx))


def export_pptx_to_png(pptx_path: Path, png_path: Path, width_px: int = 3200, height_px: int = 1488):
    """Export slide 1 of a PowerPoint file to a crisp high-DPI PNG via PowerPoint COM."""
    png_path.parent.mkdir(parents=True, exist_ok=True)
    ps_script = f"""
$ErrorActionPreference = 'Stop'
$ppt = New-Object -ComObject PowerPoint.Application
try {{
    $pres = $ppt.Presentations.Open('{pptx_path}', $true, $false, $false)
    try {{
        $pres.Slides.Item(1).Export('{png_path}', 'PNG', {width_px}, {height_px})
    }} finally {{
        $pres.Close()
    }}
}} finally {{
    $ppt.Quit()
    [System.Runtime.Interopservices.Marshal]::ReleaseComObject($ppt) | Out-Null
}}
Write-Output "PPT_EXPORT_OK: {png_path.name}"
"""
    res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], capture_output=True, text=True)
    print(res.stdout.strip())
    if res.stderr.strip():
        print("STDERR:", res.stderr.strip())
    if res.returncode != 0:
        raise RuntimeError(f"PowerPoint export failed for {pptx_path}")


def main():
    with open(RESULTS_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)
    with open(BASIS_JSON, "r", encoding="utf-8") as f:
        basis_db = json.load(f)

    mini_plots = generate_mini_plots(data, basis_db)
    print(f"Generated {len(mini_plots)} programmatic mini data plots in {SPARK_DIR}")

    en_pptx = PPT_DIR / "AQM_Flowchart_EN.pptx"
    zh_pptx = PPT_DIR / "AQM_Flowchart_ZH.pptx"
    build_pptx("en", mini_plots, en_pptx)
    build_pptx("zh", mini_plots, zh_pptx)
    print("Saved PowerPoint flowcharts:", en_pptx, zh_pptx)

    export_pptx_to_png(en_pptx, EN_OUT)
    export_pptx_to_png(zh_pptx, ZH_OUT)


if __name__ == "__main__":
    main()
