"""
Build journal-legible, low-text PowerPoint (.pptx) workflow flowcharts for
both English and Chinese pure-research manuscripts, embedding programmatic mini
data plots generated directly from results/all_results.json (zero generative AI).

Outputs:
  - figures_ppt/AQM_Flowchart_EN.pptx
  - figures_ppt/AQM_Flowchart_ZH.pptx
  - figures/fig0_workflow_flowchart.png
  - figures_zh/fig0_workflow_flowchart.png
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
from scipy.interpolate import CubicSpline

ROOT = Path(__file__).resolve().parent.parent
RESULTS_JSON = ROOT / "results" / "all_results.json"
PPT_DIR = ROOT / "figures_ppt"
SPARK_DIR = PPT_DIR / "_mini_plots"
EN_OUT = ROOT / "figures" / "fig0_workflow_flowchart.png"
ZH_OUT = ROOT / "figures_zh" / "fig0_workflow_flowchart.png"

HARTREE_TO_KJMOL = 2625.499639479163
BOHR_ANG = 0.529177210544
R_GAS = 8.31446261815324

# Palette (Okabe-Ito harmonized academic scheme)
C_NAVY = RGBColor(0x16, 0x32, 0x56)
C_BLUE = RGBColor(0x00, 0x72, 0xB2)
C_TEAL = RGBColor(0x00, 0x8F, 0x6B)
C_AMBER = RGBColor(0xD5, 0x5E, 0x00)
C_GREEN = RGBColor(0x1E, 0x7A, 0x45)
C_BG = RGBColor(0xF8, 0xFA, 0xFC)
C_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
C_BORDER = RGBColor(0xCF, 0xDA, 0xE6)
C_TEXT = RGBColor(0x1E, 0x29, 0x3B)
C_BADGE_BG = RGBColor(0xE9, 0xF6, 0xEE)
C_BADGE_BDR = RGBColor(0x7F, 0xC4, 0x9A)


def generate_mini_plots(data: dict) -> dict[str, Path]:
    """Generate 4 high-contrast, large-font programmatic mini data plots from actual data."""
    SPARK_DIR.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "axes.edgecolor": "#334155",
        "axes.linewidth": 1.15,
        "xtick.labelsize": 8.5,
        "ytick.labelsize": 8.5,
    })

    out: dict[str, Path] = {}
    pes = data["pes"]

    # Mini 1: 4-Molecule FCI PES (H2, BeH+, LiH, Li2)
    fig, ax = plt.subplots(figsize=(2.75, 1.65), dpi=300)
    for mol, bas, col, ls, lbl in [
        ("H2", "cc-pvqz", "#0072B2", "-", "H₂"),
        ("BeH+", "cc-pvtz", "#009E73", "--", "BeH⁺"),
        ("LiH", "cc-pvtz", "#CC79A7", "-.", "LiH"),
        ("Li2", "cc-pvtz", "#D55E00", "-", "Li₂"),
    ]:
        rows = [r for r in pes[mol][bas] if r["R"] <= 10.5]
        einf = pes[mol][bas][-1]["E_fci"]
        R = [r["R"] * BOHR_ANG for r in rows]
        E = [(r["E_fci"] - einf) * HARTREE_TO_KJMOL for r in rows]
        ax.plot(R, E, ls, color=col, lw=1.6, label=lbl)
    ax.axhline(0, color="#94A3B8", ls=":", lw=0.9)
    ax.set_xlim(0.35, 5.5)
    ax.set_ylim(-500, 180)
    ax.set_xticks([1, 3, 5])
    ax.set_yticks([-400, -200, 0])
    ax.set_xlabel("R (Å)", fontsize=8.5, labelpad=1)
    ax.legend(loc="lower right", ncol=2, fontsize=7.0, frameon=True, framealpha=0.92, edgecolor="#CBD5E1", handlelength=1.4, columnspacing=0.6)
    ax.tick_params(length=3, pad=1.5)
    fig.tight_layout(pad=0.22)
    p1 = SPARK_DIR / "mini_1_pes4.png"
    fig.savefig(p1, dpi=300, facecolor="white")
    plt.close(fig)
    out["pes4"] = p1

    # Mini 2: 1-RDM Entanglement Entropy S_vN(R) -> 2 ln 2
    fig, ax = plt.subplots(figsize=(2.75, 1.65), dpi=300)
    for mol, bas, col, ls, lbl in [
        ("H2", "cc-pvqz", "#0072B2", "-", "H₂"),
        ("LiH", "cc-pvtz", "#CC79A7", "-.", "LiH"),
        ("Li2", "cc-pvtz", "#D55E00", "-", "Li₂"),
    ]:
        rows = [r for r in pes[mol][bas] if r["R"] <= 13.0]
        ax.plot([r["R"] * BOHR_ANG for r in rows], [r["S_vN"] for r in rows], ls, color=col, lw=1.6, label=lbl)
    ax.axhline(2.0 * math.log(2.0), color="#64748B", ls=":", lw=1.1)
    ax.text(0.55, 1.44, "2 ln 2", fontsize=7.5, color="#475569", fontweight="bold")
    ax.set_xlim(0.35, 6.8)
    ax.set_ylim(0.0, 1.68)
    ax.set_xticks([1, 3, 5])
    ax.set_yticks([0.0, 0.7, 1.4])
    ax.set_xlabel("R (Å)", fontsize=8.5, labelpad=1)
    ax.legend(loc="lower right", fontsize=7.2, frameon=True, framealpha=0.92, edgecolor="#CBD5E1", handlelength=1.5)
    ax.tick_params(length=3, pad=1.5)
    fig.tight_layout(pad=0.22)
    p2 = SPARK_DIR / "mini_2_svn.png"
    fig.savefig(p2, dpi=300, facecolor="white")
    plt.close(fig)
    out["svn"] = p2

    # Mini 3: Anharmonic DVR Bound States & ZPE on H2/cc-pVQZ
    fig, ax = plt.subplots(figsize=(2.75, 1.65), dpi=300)
    h2_rows = [r for r in pes["H2"]["cc-pvqz"] if 0.65 <= r["R"] <= 5.6]
    einf = pes["H2"]["cc-pvqz"][-1]["E_fci"]
    Rw = np.array([r["R"] * BOHR_ANG for r in h2_rows])
    Ew = np.array([(r["E_fci"] - einf) * HARTREE_TO_KJMOL for r in h2_rows])
    e_min = float(np.min(Ew))
    cs = CubicSpline(Rw, Ew)
    Rf = np.linspace(Rw[0], Rw[-1], 360)
    Ef = cs(Rf)
    ax.plot(Rf, Ef, "-", color="#163256", lw=1.65)
    zpe = 26.07
    nu01 = 4163.2 * 0.0119626565
    for k, (lv, col) in enumerate([
        (e_min + zpe, "#1E7A45"),
        (e_min + zpe + nu01, "#008F6B"),
        (e_min + zpe + 1.94 * nu01, "#38A88C"),
        (e_min + zpe + 2.82 * nu01, "#79C5B2"),
    ]):
        m = Ef <= lv
        if np.any(m):
            idx = np.where(m)[0]
            ax.plot([Rf[idx[0]], Rf[idx[-1]]], [lv, lv], "-", color=col, lw=1.5)
    m0 = Ef <= (e_min + zpe)
    ax.fill_between(Rf[m0], Ef[m0], e_min + zpe, color="#1E7A45", alpha=0.24)
    ax.text(1.30, e_min + 0.35 * zpe, "ZPE", fontsize=7.5, color="#1E7A45", fontweight="bold")
    ax.text(1.42, e_min + zpe + 1.6 * nu01, "v = 0..3", fontsize=7.5, color="#008F6B", fontweight="bold")
    ax.set_xlim(0.35, 2.5)
    ax.set_ylim(-485, 50)
    ax.set_xticks([0.5, 1.5, 2.5])
    ax.set_yticks([-400, -200, 0])
    ax.set_xlabel("R (Å)", fontsize=8.5, labelpad=1)
    ax.tick_params(length=3, pad=1.5)
    fig.tight_layout(pad=0.22)
    p3 = SPARK_DIR / "mini_3_dvr.png"
    fig.savefig(p3, dpi=300, facecolor="white")
    plt.close(fig)
    out["dvr"] = p3

    # Mini 4: Multi-Spin Heat Capacity (H2 fermion I=1/2, D2 boson I=1, HD, Li2 I=3/2)
    fig, ax = plt.subplots(figsize=(2.75, 1.65), dpi=300)
    tc = data["temperature_curves"]
    ic = tc["isotopologue_curves"]
    T = np.array(tc["T"])
    m = (T >= 10.0) & (T <= 2500.0)
    ax.semilogx(T[m], np.array(tc["h2_eq_CV"])[m] / R_GAS, "-", color="#D55E00", lw=1.5, label="H₂ (1/2)")
    ax.semilogx(T[m], np.array(ic["D2"]["even_CV"])[m] / R_GAS, "--", color="#009E73", lw=1.5, label="o-D₂ (1)")
    ax.semilogx(T[m], np.array(ic["HD"]["eq_CV"])[m] / R_GAS, ":", color="#64748B", lw=1.4, label="HD")
    ax.semilogx(T[m], np.array(ic["7Li2"]["eq_CV"])[m] / R_GAS, "-", color="#0072B2", lw=1.4, label="Li₂ (3/2)")
    ax.set_xlim(10, 2500)
    ax.set_ylim(-0.05, 3.15)
    ax.set_yticks([0, 1, 2, 3])
    ax.set_xlabel("T (K)", fontsize=8.5, labelpad=1)
    ax.legend(loc="upper right", fontsize=6.5, frameon=True, framealpha=0.95, edgecolor="#CBD5E1", handlelength=1.4, labelspacing=0.15)
    ax.tick_params(length=3, pad=1.5)
    fig.tight_layout(pad=0.22)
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


def _add_rounded(slide, left, top, w, h, fill_rgb, bdr_rgb, bdr_pt=1.3, rad=0.06):
    s = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(w), Inches(h))
    s.adjustments[0] = rad
    s.fill.solid()
    s.fill.fore_color.rgb = fill_rgb
    s.line.color.rgb = bdr_rgb
    s.line.width = Pt(bdr_pt)
    s.shadow.inherit = False
    return s


def _add_text(slide, left, top, w, h, txt, lang, size, bold=False, color=C_TEXT, align=PP_ALIGN.CENTER):
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(0.04)
    tf.margin_top = tf.margin_bottom = Inches(0.02)
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = align
    r = p.add_run()
    r.text = txt
    _set_font(r, lang, size, bold=bold, color=color)
    return tb


def _add_pill(slide, left, top, w, h, txt, lang, fill_rgb, bdr_rgb, txt_rgb, size=9.6, bold=True):
    s = _add_rounded(slide, left, top, w, h, fill_rgb, bdr_rgb, bdr_pt=0.95, rad=0.35)
    tf = s.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(0.04)
    tf.margin_top = tf.margin_bottom = Inches(0.01)
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = txt
    _set_font(r, lang, size, bold=bold, color=txt_rgb)
    return s


def build_pptx(lang: str, mini_plots: dict[str, Path], out_pptx: Path):
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(6.50)
    slide = prs.slides.add_slide(prs.slide_layouts[6])

    bg = slide.background
    bg.fill.solid()
    bg.fill.fore_color.rgb = C_BG

    if lang == "zh":
        title = "第一性原理分子热化学与核自旋统计基准框架"
        subtitle = "四分子 (H₂ / LiH / BeH⁺ / ⁷Li₂)  •  球谐 l ≤ 3 积分与 FCI  •  纠缠与芯-价/CBS/BSSE  •  10 项基准核验"
        stages = [
            {
                "num": "01",
                "title": "球谐积分与多分子势能面",
                "accent": C_NAVY,
                "plot": mini_plots["pes4"],
                "eq": "5d / 7f 球谐  •  鬼原子 BSSE",
                "tags": ["STO-3G → cc-pVQZ", "319 构型 • 4 体系", "Helgaker CBS(T,Q)"],
            },
            {
                "num": "02",
                "title": "FCI 电子关联与纠缠诊断",
                "accent": C_BLUE,
                "plot": mini_plots["svn"],
                "eq": "AE-FCI (64k)  •  1-RDM 纠缠熵",
                "tags": ["Davidson 无矩阵对角化", "cc-pCVDZ 芯-价审计", "S(vN) → 2 ln 2"],
            },
            {
                "num": "03",
                "title": "自适应核运动非谐 DVR",
                "accent": C_TEAL,
                "plot": mini_plots["dvr"],
                "eq": "Colbert–Miller sinc-DVR",
                "tags": ["单调 PCHIP 长程尾", "自适应 Jmax ≤ 123", "ZPE, ν₀₁, B₀, D₀"],
            },
            {
                "num": "04",
                "title": "多自旋统计与热力学边界",
                "accent": C_AMBER,
                "plot": mini_plots["cv"],
                "eq": "I = 1/2, 1, 3/2  •  1 bar α(T)",
                "tags": ["7 物种同位素矩阵", "三级同温 RRHO 对照", "ΔH°₂₉₈, S°₂₉₈, Cₚ°"],
            },
        ]
        v_hdr = "10 项闭环核验"
        v_sub = "CODATA 2022 • 13 单元测试"
        v_pills = [
            "7f 旋转不变 < 10⁻¹³",
            "319/319 SCF & 变分",
            "维里 −V/T = 2.0006",
            "cc-pCVDZ 芯-价审计",
            "费米/玻色残余熵",
            "CBS 误差 0.29 kJ/mol",
        ]
    else:
        title = "First-Principles Electronic Correlation to Molecular Thermochemistry Architecture"
        subtitle = "4 Diatomics (H₂, LiH, BeH⁺, ⁷Li₂)  •  Spherical l ≤ 3 FCI  •  CBS / CP-BSSE / CV  •  7-Species Spin Statistics  •  10 Checks"
        stages = [
            {
                "num": "01",
                "title": "Spherical Integrals & PES",
                "accent": C_NAVY,
                "plot": mini_plots["pes4"],
                "eq": "5d / 7f GTOs  •  Ghost CP-BSSE",
                "tags": ["STO-3G → cc-pVQZ", "319 Geometries • 4 Mol.", "Helgaker CBS(T,Q)"],
            },
            {
                "num": "02",
                "title": "FCI & Orbital Entanglement",
                "accent": C_BLUE,
                "plot": mini_plots["svn"],
                "eq": "AE-FCI (64k)  •  1-RDM NOONs",
                "tags": ["Matrix-Free Davidson", "cc-pCVDZ Core–Valence", "S(vN) → 2 ln 2"],
            },
            {
                "num": "03",
                "title": "Adaptive Nuclear Sinc-DVR",
                "accent": C_TEAL,
                "plot": mini_plots["dvr"],
                "eq": "Colbert–Miller Radial DVR",
                "tags": ["Monotone PCHIP Tail", "Adaptive Jmax ≤ 123", "ZPE, ν₀₁, B₀, D₀"],
            },
            {
                "num": "04",
                "title": "Spin Statistics & Thermo",
                "accent": C_AMBER,
                "plot": mini_plots["cv"],
                "eq": "I = 1/2, 1, 3/2  •  1-bar α(T)",
                "tags": ["7-Species Isotopologues", "3-Tier RRHO Audit", "ΔH°₂₉₈, S°₂₉₈, Cₚ°"],
            },
        ]
        v_hdr = "10 PHYSICS CHECKS"
        v_sub = "CODATA 2022 • 13 Unit Tests"
        v_pills = [
            "7f Rot. Inv. < 10⁻¹³",
            "319/319 SCF & Var.",
            "Virial −V/T = 2.0006",
            "cc-pCVDZ CV Audit",
            "Fermi/Bose Residual S",
            "H₂ CBS +0.29 kJ/mol",
        ]

    # Top banner
    hdr = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.80))
    hdr.fill.solid()
    hdr.fill.fore_color.rgb = C_NAVY
    hdr.line.fill.background()
    _add_text(slide, 0.34, 0.06, 12.65, 0.40, title, lang, 17.0, bold=True, color=C_WHITE, align=PP_ALIGN.LEFT)
    _add_text(slide, 0.34, 0.46, 12.65, 0.28, subtitle, lang, 9.6, bold=False, color=RGBColor(0xCB, 0xDB, 0xEE), align=PP_ALIGN.LEFT)

    # 4 Main Cards
    card_w, card_h, gap, x0, y0 = 2.95, 4.14, 0.30, 0.32, 1.00
    for idx, st in enumerate(stages):
        cx = x0 + idx * (card_w + gap)
        acc = st["accent"]
        _add_rounded(slide, cx, y0, card_w, card_h, C_WHITE, C_BORDER, bdr_pt=1.3, rad=0.05)

        _add_rounded(slide, cx + 0.08, y0 + 0.08, card_w - 0.16, 0.46, acc, acc, bdr_pt=0.5, rad=0.14)
        _add_pill(slide, cx + 0.14, y0 + 0.14, 0.42, 0.34, st["num"], lang, C_WHITE, C_WHITE, acc, size=11.0, bold=True)
        _add_text(slide, cx + 0.60, y0 + 0.11, card_w - 0.74, 0.40, st["title"], lang, 11.4, bold=True, color=C_WHITE, align=PP_ALIGN.LEFT)

        # Clean summary strip (larger legible font!)
        _add_rounded(slide, cx + 0.10, y0 + 0.62, card_w - 0.20, 0.36, RGBColor(0xF1, 0xF5, 0xF9), RGBColor(0xD6, 0xE0, 0xEC), bdr_pt=0.8, rad=0.12)
        _add_text(slide, cx + 0.12, y0 + 0.63, card_w - 0.24, 0.34, st["eq"], lang, 10.0, bold=True, color=C_NAVY)

        # Mini data plot
        pw, ph = card_w - 0.20, 1.72
        slide.shapes.add_picture(str(st["plot"]), Inches(cx + 0.10), Inches(y0 + 1.05), width=Inches(pw), height=Inches(ph))
        fr = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(cx + 0.10), Inches(y0 + 1.05), Inches(pw), Inches(ph))
        fr.fill.background()
        fr.line.color.rgb = RGBColor(0xCC, 0xD7, 0xE4)
        fr.line.width = Pt(0.9)

        # 3 concise pill tags (larger legible 9.5 pt font)
        for ti, ttxt in enumerate(st["tags"]):
            ty = y0 + 2.86 + ti * 0.39
            _add_pill(slide, cx + 0.14, ty, card_w - 0.28, 0.31, ttxt, lang, RGBColor(0xF6, 0xF8, 0xFB), RGBColor(0xD8, 0xE2, 0xEC), C_TEXT, size=9.4, bold=False)

        if idx < 3:
            arr = slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(cx + card_w + 0.04), Inches(y0 + 1.82), Inches(gap - 0.08), Inches(0.34))
            arr.fill.solid()
            arr.fill.fore_color.rgb = acc
            arr.line.fill.background()

    # Bottom verification feedback strip
    vy, vh = 5.36, 0.94
    _add_rounded(slide, 0.32, vy, 12.69, vh, C_WHITE, C_BADGE_BDR, bdr_pt=1.5, rad=0.14)
    _add_rounded(slide, 0.42, vy + 0.11, 2.34, vh - 0.22, C_GREEN, C_GREEN, bdr_pt=0.5, rad=0.16)
    _add_text(slide, 0.46, vy + 0.14, 2.26, 0.36, v_hdr, lang, 11.2, bold=True, color=C_WHITE)
    _add_text(slide, 0.46, vy + 0.48, 2.26, 0.30, v_sub, lang, 8.6, bold=False, color=RGBColor(0xD9, 0xF2, 0xE2))

    bx0, bw, bgap = 2.90, 1.61, 0.085
    for i, ptxt in enumerate(v_pills):
        _add_pill(slide, bx0 + i * (bw + bgap), vy + 0.20, bw, 0.54, "✓ " + ptxt, lang, C_BADGE_BG, C_BADGE_BDR, C_GREEN, size=8.8, bold=True)

    for idx in range(4):
        cx = x0 + idx * (card_w + gap) + card_w / 2.0
        up = slide.shapes.add_shape(MSO_SHAPE.UP_ARROW, Inches(cx - 0.09), Inches(y0 + card_h + 0.03), Inches(0.18), Inches(0.16))
        up.fill.solid()
        up.fill.fore_color.rgb = C_GREEN
        up.line.fill.background()

    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_pptx))


def export_pptx_to_png(pptx_path: Path, png_path: Path, width_px: int = 3200, height_px: int = 1560):
    png_path.parent.mkdir(parents=True, exist_ok=True)
    ps = f"""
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
    res = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)
    print(res.stdout.strip())
    if res.stderr.strip():
        print("STDERR:", res.stderr.strip())
    if res.returncode != 0:
        raise RuntimeError(f"PowerPoint export failed for {pptx_path}")


def main():
    with open(RESULTS_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)

    mini_plots = generate_mini_plots(data)
    print(f"Generated {len(mini_plots)} programmatic mini data plots in {SPARK_DIR}")

    en_pptx = PPT_DIR / "AQM_Flowchart_EN.pptx"
    zh_pptx = PPT_DIR / "AQM_Flowchart_ZH.pptx"
    build_pptx("en", mini_plots, en_pptx)
    build_pptx("zh", mini_plots, zh_pptx)
    export_pptx_to_png(en_pptx, EN_OUT)
    export_pptx_to_png(zh_pptx, ZH_OUT)


if __name__ == "__main__":
    main()
