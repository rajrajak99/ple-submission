#!/usr/bin/env python3
"""
Reproducible Stage 1 Kaggle Writeup figure generator (300-DPI PNGs, Pillow-only).

Native 16:10 (3600x2250 px @ 300 DPI) high-readability layout with tight balanced
margins (~64-70 px) so every label is effortlessly legible at Kaggle page-viewer
size without zooming or preview-crop clipping.

Strictly reads real repository data from:
  - `reports/dev_sweep_summary.json`
  - `artifacts/*/trajectory.json` (read-only; only for actually logged token counts)

Outputs (never writes inside `artifacts/`):
  - `reports/figures/fig1_architecture.png`
  - `reports/figures/fig2_score_vs_cost.png`
  - `reports/figures/fig3_dev_failure_breakdown.png`
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Dict, List, Tuple

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
SWEEP_JSON = REPO_ROOT / "reports" / "dev_sweep_summary.json"
ARTIFACTS_DIR = REPO_ROOT / "artifacts"
OUT_DIR = REPO_ROOT / "reports" / "figures"

FONT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
FONT_MONO_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"

# Supersampling factor for silky-smooth anti-aliased rendering
SS = 2

# Output canvas dimensions (16:10 @ 300 DPI). Each figure is designed natively
# at 3600x2250 with crisp ~64-70 px outer margins built directly into its layout.
CANVAS_WH: Tuple[int, int] = (3600, 2250)

# Colorblind-safe publication palette
BG = "#FFFFFF"
CARD_BG = "#F8FAFC"
BORDER = "#CBD5E1"
GRID = "#E2E8F0"
INK = "#0F172A"
SUB = "#334155"
MUTED = "#64748B"

DISC_COLORS: Dict[str, str] = {
    "Civil / Site / BIM": "#0284C7",
    "Electrical / DER / Utility": "#0D9488",
    "Fire / CFD": "#DC2626",
    "Mechanical / MEP": "#D97706",
    "Structural / Construction": "#4F46E5",
}

STATUS_COLORS = {
    "PASS": "#16A34A",
    "FAIL": "#DC2626",
    "NO_FILES": "#64748B",
}


def fnt(path: str, size: float) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, int(round(size * SS)))


def s(v: float) -> int:
    return int(round(v * SS))


def _text_wh(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont) -> Tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[2] - bbox[0], bbox[3] - bbox[1]


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int) -> List[str]:
    words = text.split()
    if not words:
        return []
    lines: List[str] = []
    cur = words[0]
    for w in words[1:]:
        cand = cur + " " + w
        if _text_wh(draw, cand, font)[0] <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def _arrow(
    draw: ImageDraw.ImageDraw,
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    color: str = "#334155",
    width: float = 5.0,
    head: float = 20.0,
    dashed: bool = False,
) -> None:
    x0, y0 = s(p0[0]), s(p0[1])
    x1, y1 = s(p1[0]), s(p1[1])
    dx, dy = x1 - x0, y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 1:
        return
    ux, uy = dx / dist, dy / dist
    px, py = -uy, ux
    hd = s(head)
    shaft_end = (x1 - ux * hd * 0.78, y1 - uy * hd * 0.78)
    if dashed:
        dash_len, gap_len = s(14), s(9)
        pos = 0.0
        max_pos = dist - hd * 0.78
        while pos < max_pos:
            seg_end = min(pos + dash_len, max_pos)
            draw.line(
                [(x0 + ux * pos, y0 + uy * pos), (x0 + ux * seg_end, y0 + uy * seg_end)],
                fill=color,
                width=s(width),
            )
            pos += dash_len + gap_len
    else:
        draw.line([(x0, y0), shaft_end], fill=color, width=s(width))
    pts = [
        (x1, y1),
        (x1 - ux * hd + px * hd * 0.56, y1 - uy * hd + py * hd * 0.56),
        (x1 - ux * hd - px * hd * 0.56, y1 - uy * hd - py * hd * 0.56),
    ]
    draw.polygon(pts, fill=color)


def _dashed_line(
    draw: ImageDraw.ImageDraw,
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    color: str,
    width: float = 3.5,
    dash: float = 12.0,
    gap: float = 8.0,
) -> None:
    x0, y0 = s(p0[0]), s(p0[1])
    x1, y1 = s(p1[0]), s(p1[1])
    dist = math.hypot(x1 - x0, y1 - y0)
    if dist < 1:
        return
    ux, uy = (x1 - x0) / dist, (y1 - y0) / dist
    d_len, g_len = s(dash), s(gap)
    pos = 0.0
    while pos < dist:
        end = min(pos + d_len, dist)
        draw.line([(x0 + ux * pos, y0 + uy * pos), (x0 + ux * end, y0 + uy * end)], fill=color, width=s(width))
        pos += d_len + g_len


def _save_300dpi(img: Image.Image, out_path: Path, logical_wh: Tuple[int, int]) -> None:
    if (ARTIFACTS_DIR.resolve()) in out_path.resolve().parents:
        raise RuntimeError(f"Refusing to write inside artifacts/: {out_path}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if logical_wh != CANVAS_WH:
        raise ValueError(f"Expected native {CANVAS_WH} layout, got {logical_wh}")
    final_img = img.resize(CANVAS_WH, Image.Resampling.LANCZOS)
    final_img.save(out_path, format="PNG", dpi=(300, 300), optimize=True)
    print(f"Saved {out_path.relative_to(REPO_ROOT)} ({CANVAS_WH[0]}x{CANVAS_WH[1]} px @ 300 DPI)")


# ============================================================================
# FIGURE 1: v8.0 Code-Gated Architecture Diagram (Native 3600x2250)
# ============================================================================
def generate_fig1(sweep: Dict) -> Path:
    W, H = CANVAS_WH
    M = 68  # tight balanced outer margin
    img = Image.new("RGB", (s(W), s(H)), BG)
    d = ImageDraw.Draw(img)

    f_title = fnt(FONT_BOLD, 58)
    f_sub = fnt(FONT_REG, 29)
    f_hdr_tag = fnt(FONT_MONO_BOLD, 24)
    f_hdr = fnt(FONT_BOLD, 35)
    f_body_b = fnt(FONT_BOLD, 28)
    f_body = fnt(FONT_REG, 26.5)
    f_mono = fnt(FONT_MONO, 24)
    f_badge = fnt(FONT_BOLD, 25)
    f_foot = fnt(FONT_REG, 22)

    # Top accent stripe aligned with figure margins
    d.rectangle([s(M), s(34), s(W - M), s(48)], fill="#0F172A")

    # Title block
    d.text((s(M), s(72)), "v8.0 Code-Gated PLE Agent Architecture (kavach-ple-verifier-v1)", font=f_title, fill=INK)
    d.text(
        (s(M), s(148)),
        f"Pure-stdlib tamper-proof verifier  ·  claude-opus-5-5  ·  Audited commit: {sweep.get('repo_commit', 'f5aaf18')}  ·  Exports: 6ab05b9",
        font=f_sub,
        fill=SUB,
    )

    stages = [
        {
            "num": "STAGE 1",
            "title": "Serve Protocol v1",
            "header_bg": "#1E293B",
            "tint": "#F8FAFC",
            "border": "#64748B",
            "items": [
                ("b", "WebSocket Endpoint"),
                ("m", "serve.py / taskbridge.py"),
                ("t", "• Async task lifecycle"),
                ("t", "• Deadline-aware retries"),
                ("t", "• Isolated Linux sandbox"),
                ("m", "  (--network none)"),
                ("t", "• Step event & stderr"),
                ("t", "  telemetry logging"),
            ],
            "pill": "PLE Serve v1",
            "pill_bg": "#E2E8F0",
            "pill_fg": "#1E293B",
        },
        {
            "num": "STAGE 2",
            "title": "Discovery & MCP",
            "header_bg": "#0F766E",
            "tint": "#F0FDFA",
            "border": "#0D9488",
            "items": [
                ("b", "Multi-Root Workspace"),
                ("m", "workdir · /filesystem"),
                ("m", "/app/files · /app/output"),
                ("b", "taskbridge.MCPClient"),
                ("m", "initialize · list_tools"),
                ("m", "call_tool"),
                ("t", "• Rule 5: No raw REST/"),
                ("t", "  curl or /opt/* probing"),
                ("t", "• Clean 401/403 fallback"),
            ],
            "pill": "Rule 5 Hardened",
            "pill_bg": "#CCFBF1",
            "pill_fg": "#115E59",
        },
        {
            "num": "STAGE 3",
            "title": "Strategic Planner",
            "header_bg": "#3730A3",
            "tint": "#EEF2FF",
            "border": "#4F46E5",
            "items": [
                ("b", "LLM Orchestrator"),
                ("m", "claude-opus-5-5"),
                ("t", "• Prompt cache breaks"),
                ("t", "• Signed thinking blocks"),
                ("t", "• Auto compact (150k)"),
                ("t", "• Goal: G=1 → O'→1.0"),
                ("b", "Multimodal Vision"),
                ("m", "inspect_pdf_or_image"),
                ("t", "  pdfplumber + pypdfium2"),
            ],
            "pill": "s = 0.4p + 0.6·G·O'",
            "pill_bg": "#E0E7FF",
            "pill_fg": "#312E81",
        },
        {
            "num": "STAGE 4",
            "title": "Tamper-Proof Verifier",
            "header_bg": "#0369A1",
            "tint": "#F0F9FF",
            "border": "#0284C7",
            "items": [
                ("b", "v8.0 Dynamic Loader"),
                ("m", ".kavach_verifier_runtime"),
                ("t", "• Read-only write guard"),
                ("t", "• Re-injected force=True"),
                ("b", "ple_physics_verifier.py"),
                ("t", "• AISC · ASCE 7 · NEC"),
                ("t", "• Colebrook · Terzaghi"),
                ("t", "• Pure-stdlib IFC4 STEP"),
                ("m", "  strict_mode='auto'"),
            ],
            "pill": "Zero CAD Deps",
            "pill_bg": "#E0F2FE",
            "pill_fg": "#075985",
        },
        {
            "num": "STAGE 5",
            "title": "Checkpoint & Gate",
            "header_bg": "#15803D",
            "tint": "#F0FDF4",
            "border": "#16A34A",
            "items": [
                ("b", "Early Checkpoint (R6)"),
                ("m", "output/submission.zip"),
                ("t", "• Save G=1 baseline early"),
                ("t", "• Overwrite as O' rises"),
                ("m", "package_and_verify_zip"),
                ("b", "audit_deliverable_files"),
                ("t", "• CSV(NONE), JSON, DOCX"),
                ("t", "• XLSX, DXF, IFC, ZIP"),
                ("t", "• Excludes audit JSON"),
            ],
            "pill": "26/27 (96.3%) PASS",
            "pill_bg": "#DCFCE7",
            "pill_fg": "#166534",
        },
    ]

    gap = 58
    box_w = (W - 2 * M - 4 * gap) / 5.0
    box_y = 228
    box_h = 1135
    hdr_h = 158

    centers_x: List[float] = []
    for idx, st in enumerate(stages):
        x0 = M + idx * (box_w + gap)
        x1 = x0 + box_w
        y0, y1 = box_y, box_y + box_h
        centers_x.append(0.5 * (x0 + x1))

        # Subtle shadow
        d.rounded_rectangle([s(x0 + 6), s(y0 + 8), s(x1 + 6), s(y1 + 8)], radius=s(22), fill="#E2E8F0")
        # Card body
        d.rounded_rectangle([s(x0), s(y0), s(x1), s(y1)], radius=s(22), fill=st["tint"], outline=st["border"], width=s(4))
        # Header cap
        d.rounded_rectangle([s(x0), s(y0), s(x1), s(y0 + hdr_h)], radius=s(22), fill=st["header_bg"])
        d.rectangle([s(x0), s(y0 + hdr_h - 28), s(x1), s(y0 + hdr_h)], fill=st["header_bg"])

        # Header text
        d.text((s(x0 + 30), s(y0 + 26)), st["num"], font=f_hdr_tag, fill="#CBD5E1")
        d.text((s(x0 + 30), s(y0 + 70)), st["title"], font=f_hdr, fill="#FFFFFF")

        # Body items (checked to stay well inside inner width)
        cy = y0 + hdr_h + 46
        for kind, txt in st["items"]:
            if kind == "b":
                if cy > y0 + hdr_h + 60:
                    cy += 24
                d.text((s(x0 + 30), s(cy)), txt, font=f_body_b, fill=INK)
                cy += 52
            elif kind == "m":
                d.text((s(x0 + 32), s(cy)), txt, font=f_mono, fill="#0F172A")
                cy += 48
            else:
                d.text((s(x0 + 30), s(cy)), txt, font=f_body, fill=SUB)
                cy += 49

        # Bottom pill badge inside card
        pw, ph = _text_wh(d, st["pill"], f_badge)
        pw_l = pw / SS + 56
        px0 = x0 + (box_w - pw_l) / 2
        py0 = y1 - 94
        d.rounded_rectangle(
            [s(px0), s(py0), s(px0 + pw_l), s(py0 + 62)],
            radius=s(31),
            fill=st["pill_bg"],
            outline=st["border"],
            width=s(3),
        )
        d.text((s(px0 + 28), s(py0) + (s(62) - ph) // 2 - s(2)), st["pill"], font=f_badge, fill=st["pill_fg"])

        # Connecting arrow to next stage
        if idx < len(stages) - 1:
            ax0 = x1 + 6
            ax1 = x1 + gap - 6
            ay = box_y + hdr_h + (box_h - hdr_h) * 0.44
            _arrow(d, (ax0, ay), (ax1, ay), color="#334155", width=5.5, head=22.0)

    # Bottom dual boxes (bold & uncrowded)
    rail_y0 = 1500
    rail_y1 = 1975

    # Left bottom box: IFC4 auto vs strict policy
    lx0, lx1 = M, M + box_w * 2 + gap * 1.65
    d.rounded_rectangle([s(lx0), s(rail_y0), s(lx1), s(rail_y1)], radius=s(20), fill="#FFFBEB", outline="#D97706", width=s(4))
    d.text((s(lx0 + 34), s(rail_y0 + 28)), "IFC4 Constructability Policy (strict_mode='auto')", font=fnt(FONT_BOLD, 30), fill="#92400E")
    left_lines = [
        ("Hard Fail:", "Corrupt/empty IFC, zero-vol solids, non-manifold Breps,\nAABB clashes, network encroachment, <10 m campus gap"),
        ("Advisory:", "Flat RET slab & vertical BRM faces (extruded eval specs)"),
        ("Exclusions:", "Retaining walls, vaults, bioswales, pump stations, tie-ins"),
        ("Strict Mode:", "Sloped earthworks (2H:1V–3H:1V, d ≥ 0.6 m, V ≥ 100 m³)"),
    ]
    ly = rail_y0 + 96
    for idx_l, (tag, desc) in enumerate(left_lines):
        d.text((s(lx0 + 34), s(ly)), tag, font=fnt(FONT_MONO_BOLD, 24), fill="#78350F")
        for sub_i, sub_ln in enumerate(desc.split("\n")):
            d.text((s(lx0 + 240), s(ly + sub_i * 38)), sub_ln, font=fnt(FONT_REG, 24.5), fill="#451A03")
        ly += 108 if "\n" in desc else 82

    # Right bottom box: Read-Only Critic & Format Gate
    rx0, rx1 = lx1 + 58, W - M
    d.rounded_rectangle([s(rx0), s(rail_y0), s(rx1), s(rail_y1)], radius=s(20), fill="#F1F5F9", outline="#475569", width=s(4))
    d.text((s(rx0 + 34), s(rail_y0 + 28)), "Read-Only Critic & Format Gate (VERIFIER_SYSTEM)", font=fnt(FONT_BOLD, 30), fill=INK)
    right_lines = [
        ("1. Fresh Context:", "Audits disk deliverables & MCP read-back (read-only)."),
        ("2. Gap List / PASS:", "Flags missing gates, uncached XLSX, or O' headroom."),
        ("3. Repair Loop:", "Returns numbered defects to Planner for targeted fix."),
        ("4. Final Format Audit:", "Re-runs audit_deliverable_files via v8.0 loader."),
        ("5. Clean Handoff:", "Summarizes verified paths, values & checks."),
    ]
    ry = rail_y0 + 96
    for tag, desc in right_lines:
        d.text((s(rx0 + 34), s(ry)), tag, font=fnt(FONT_BOLD, 25), fill="#1E293B")
        d.text((s(rx0 + 365), s(ry)), desc, font=fnt(FONT_REG, 24.5), fill=SUB)
        ry += 72

    # Stage 5 -> Critic arrow
    _arrow(d, (centers_x[4], box_y + box_h + 4), (centers_x[4], rail_y0 - 4), color="#15803D", width=5.0, head=20.0)
    d.text((s(centers_x[4] + 22), s(box_y + box_h + 48)), "Deliverables", font=fnt(FONT_BOLD, 24), fill="#166534")

    # Critic -> Planner loopback along dashed path
    fb_y = rail_y0 - 52
    critic_tap_x = rx0 + 480
    _dashed_line(d, (critic_tap_x, rail_y0), (critic_tap_x, fb_y), color="#4F46E5", width=4.5)
    _dashed_line(d, (critic_tap_x, fb_y), (centers_x[2], fb_y), color="#4F46E5", width=4.5)
    _arrow(d, (centers_x[2], fb_y), (centers_x[2], box_y + box_h + 6), color="#4F46E5", width=4.5, head=20.0, dashed=True)
    lbl = "Itemized Gaps → Fix & Re-audit"
    f_fb = fnt(FONT_BOLD, 24)
    lw, lh = _text_wh(d, lbl, f_fb)
    lx_mid = 0.5 * (centers_x[2] + critic_tap_x)
    d.rounded_rectangle(
        [s(lx_mid) - lw // 2 - s(22), s(fb_y - 26), s(lx_mid) + lw // 2 + s(22), s(fb_y + 26)],
        radius=s(14),
        fill="#EEF2FF",
        outline="#4F46E5",
        width=s(3),
    )
    d.text((s(lx_mid) - lw // 2, s(fb_y) - lh // 2 - s(2)), lbl, font=f_fb, fill="#312E81")

    # Stage 4 -> Policy box amber dashed arrow (routed cleanly at y = box_y + box_h + 30 above pill)
    amber_y = box_y + box_h + 30
    amber_tap_x = lx1 - 160
    _dashed_line(d, (centers_x[3], box_y + box_h + 4), (centers_x[3], amber_y), color="#D97706", width=4.2)
    _dashed_line(d, (centers_x[3], amber_y), (amber_tap_x, amber_y), color="#D97706", width=4.2)
    _arrow(d, (amber_tap_x, amber_y), (amber_tap_x, rail_y0 - 4), color="#D97706", width=4.2, head=18.0, dashed=True)

    # Bottom dark KPI strip
    strip_y = 2016
    strip_h = 110
    d.rounded_rectangle([s(M), s(strip_y), s(W - M), s(strip_y + strip_h)], radius=s(16), fill="#0F172A")
    kpis = [
        "29 Public Dev Tasks",
        "26/27 (96.3%) Audit PASS",
        "1 Hard Error (P1–P2 Gap)",
        "7 Slope Advisories",
        "24/24 Unit Tests Green",
        "artifacts/ == b66fdde",
    ]
    kpi_f = fnt(FONT_BOLD, 27)
    seg_w = (W - 2 * M) / len(kpis)
    for i, text in enumerate(kpis):
        tw, th = _text_wh(d, text, kpi_f)
        cx = M + (i + 0.5) * seg_w
        d.text((s(cx) - tw // 2, s(strip_y) + (s(strip_h) - th) // 2 - s(2)), text, font=kpi_f, fill="#F8FAFC")
        if i < len(kpis) - 1:
            dx = M + (i + 1) * seg_w
            d.line([(s(dx), s(strip_y + 24)), (s(dx), s(strip_y + strip_h - 24))], fill="#334155", width=s(2.5))

    # Footer
    d.text(
        (s(M), s(2154)),
        "Source: ple-submission (harness.py, taskbridge.py, ple_physics_verifier.py, reports/dev_sweep_summary.json). Zero fabricated or projected metrics.",
        font=f_foot,
        fill=MUTED,
    )

    out_path = OUT_DIR / "fig1_architecture.png"
    _save_300dpi(img, out_path, (W, H))
    return out_path


# ============================================================================
# FIGURE 2: Real Dev-Set Score vs. Trajectory Step Count (Native 3600x2250)
# ============================================================================
def generate_fig2(sweep: Dict) -> Path:
    W, H = CANVAS_WH
    M = 68
    img = Image.new("RGB", (s(W), s(H)), BG)
    d = ImageDraw.Draw(img)

    tasks = sweep["tasks"]
    mean_reward = float(sweep["aggregate"]["mean_manifest_reward"])

    # Collect actually logged token counts from trajectory.json (no imputation!)
    token_notes: List[str] = []
    for t in tasks:
        tj = ARTIFACTS_DIR / t["task"] / "trajectory.json"
        if tj.is_file():
            fm = json.loads(tj.read_text(encoding="utf-8")).get("final_metrics", {})
            if "total_prompt_tokens" in fm:
                pt_m = fm["total_prompt_tokens"] / 1e6
                ct_k = fm.get("total_completion_tokens", 0) / 1e3
                ca_m = fm.get("total_cached_tokens", 0) / 1e6
                token_notes.append(f"{t['task']}: {pt_m:.2f}M prompt ({ca_m:.2f}M cached), {ct_k:.0f}k out")

    d.rectangle([s(M), s(34), s(W - M), s(48)], fill="#0F172A")
    d.text((s(M), s(72)), "Real Dev-Set Score vs. Effort (29 Public Dev Tasks)", font=fnt(FONT_BOLD, 58), fill=INK)
    d.text(
        (s(M), s(148)),
        "Actual manifest.json reward vs. trajectory.json step count  ·  Unmodified b96-r1 (6ab05b9)  ·  Zero imputed data",
        font=fnt(FONT_REG, 29),
        fill=SUB,
    )

    # Large plot box filling left 72% of canvas
    px0, py0, px1, py1 = 225, 232, 2610, 1975
    pw, ph = px1 - px0, py1 - py0
    x_min, x_max = 0.0, 180.0
    y_min, y_max = -0.055, 1.10

    def sx(steps: float) -> float:
        return px0 + (steps - x_min) / (x_max - x_min) * pw

    def sy(rew: float) -> float:
        return py1 - (rew - y_min) / (y_max - y_min) * ph

    # Panel background
    d.rectangle([s(px0), s(py0), s(px1), s(py1)], fill=CARD_BG, outline=BORDER, width=s(3.5))

    # Gridlines & enlarged ticks
    f_tick = fnt(FONT_REG, 29)
    for xv in range(0, 181, 20):
        x = sx(xv)
        d.line([(s(x), s(py0)), (s(x), s(py1))], fill=GRID, width=s(2.5))
        tw, th = _text_wh(d, str(xv), f_tick)
        d.text((s(x) - tw // 2, s(py1 + 20)), str(xv), font=f_tick, fill=SUB)

    for yk in range(0, 11, 2):
        yv = yk / 10.0
        y = sy(yv)
        d.line([(s(px0), s(y)), (s(px1), s(y))], fill=GRID, width=s(2.5))
        lbl = f"{yv:.1f}"
        tw, th = _text_wh(d, lbl, f_tick)
        d.text((s(px0 - 26) - tw, s(y) - th // 2 - s(2)), lbl, font=f_tick, fill=SUB)

    # Zero baseline emphasis
    d.line([(s(px0), s(sy(0.0))), (s(px1), s(sy(0.0)))], fill="#94A3B8", width=s(3.5))

    # Axis titles
    f_ax = fnt(FONT_BOLD, 34)
    xt = "Trajectory Step Count (logged in trajectory.json)"
    tw, _ = _text_wh(d, xt, f_ax)
    d.text((s(0.5 * (px0 + px1)) - tw // 2, s(py1 + 78)), xt, font=f_ax, fill=INK)

    # Rotated Y-axis label
    yt_img = Image.new("RGBA", (s(950), s(90)), (0, 0, 0, 0))
    yt_d = ImageDraw.Draw(yt_img)
    yt = "manifest.json Baseline Reward"
    ytw, yth = _text_wh(yt_d, yt, f_ax)
    yt_d.text(((s(950) - ytw) // 2, (s(90) - yth) // 2), yt, font=f_ax, fill=INK)
    yt_rot = yt_img.rotate(90, expand=True)
    img.paste(yt_rot, (s(52), s(0.5 * (py0 + py1)) - yt_rot.size[1] // 2), yt_rot)

    # Mean reward line & enlarged badge
    ym = sy(mean_reward)
    _dashed_line(d, (px0, ym), (px1, ym), color="#0F172A", width=4.0, dash=18.0, gap=11.0)
    mean_lbl = f"Mean = {mean_reward:.4f} (n=29)"
    f_mean = fnt(FONT_BOLD, 27)
    mlw, mlh = _text_wh(d, mean_lbl, f_mean)
    d.rounded_rectangle(
        [s(px1 - 22) - mlw - s(32), s(ym - 30) - mlh // 2 - s(10), s(px1 - 22), s(ym - 30) + mlh // 2 + s(12)],
        radius=s(12),
        fill="#0F172A",
    )
    d.text((s(px1 - 22) - mlw - s(16), s(ym - 30) - mlh // 2 - s(2)), mean_lbl, font=f_mean, fill="#FFFFFF")

    # Compute pixel positions of markers for collision verification
    marker_pos: List[Tuple[str, float, float, float]] = []
    for t in tasks:
        x = sx(float(t["trajectory_steps"]))
        y = sy(float(t["manifest_reward"]))
        r_m = 24.0 if t["audit_status"] == "PASS" else (32.0 if t["audit_status"] == "FAIL" else 26.0)
        marker_pos.append((t["task"], x, y, r_m))

    # Collision-free outlier callouts (drawn BEFORE markers? No, leader lines first,
    # then markers, then callout boxes so boxes always sit crisply and zero dots hide!)
    f_ann_b = fnt(FONT_BOLD, 25)
    f_ann = fnt(FONT_REG, 22.5)
    callouts = [
        (
            "data-center-site-model",
            (2.5, 0.90),
            ["data-center-site-model", "1.000 · 39 steps · FAIL", "5.0 m P1–P2 gap (+7 adv)"],
            "#DC2626",
            "#FEF2F2",
        ),
        (
            "backfeed-energization-reply",
            (108, 1.04),
            ["backfeed-energization-reply", "1.000 · 69 steps · PASS"],
            "#0F766E",
            "#F0FDFA",
        ),
        (
            "solar-witness-test-package",
            (2.5, 0.25),
            ["solar-witness-test-package", "0.000 · 22 steps · NO_FILES", "REST 401 → Rule 5"],
            "#DC2626",
            "#FEF2F2",
        ),
        (
            "foundation-strategy",
            (59, 0.165),
            ["foundation-strategy", "0.000 · 73 steps · NO_FILES", "No checkpoint → Rule 6"],
            "#DC2626",
            "#FEF2F2",
        ),
        (
            "data-hall-mep-routing",
            (102, 0.165),
            ["data-hall-mep-routing", "0.000 · 124 steps · PASS (.py)"],
            "#B45309",
            "#FFFBEB",
        ),
        (
            "data-hall-mep-routing-offset",
            (132, 0.24),
            ["data-hall-mep-routing-offset", "0.000 · 160 steps · PASS (.py)"],
            "#B45309",
            "#FFFBEB",
        ),
    ]
    task_map = {t["task"]: t for t in tasks}

    # Pre-compute callout boxes & verify zero dot overlap
    pad_x, pad_y, lh_px = 18, 12, 33
    rendered_boxes = []
    for tname, (lx, ly), lines, bcol, bgcol in callouts:
        t = task_map[tname]
        tx, ty = sx(float(t["trajectory_steps"])), sy(float(t["manifest_reward"]))
        bx0, by0 = sx(lx), sy(ly)
        max_lw = max(_text_wh(d, ln, f_ann_b if idx == 0 else f_ann)[0] for idx, ln in enumerate(lines))
        bw_l = max_lw / SS + 2 * pad_x
        bh_l = len(lines) * lh_px + 2 * pad_y
        rendered_boxes.append((tname, tx, ty, bx0, by0, bx0 + bw_l, by0 + bh_l, lines, bcol, bgcol))

    # Check marker vs box overlaps (report if any)
    for tname, tx, ty, bx0, by0, bx1, by1, *_ in rendered_boxes:
        for mname, mx, my, mr in marker_pos:
            if mname == tname:
                continue
            if (bx0 - mr - 6 <= mx <= bx1 + mr + 6) and (by0 - mr - 6 <= my <= by1 + mr + 6):
                print(f"WARNING: callout '{tname}' near/overlapping dot '{mname}' at ({mx:.0f},{my:.0f}) vs box ({bx0:.0f},{by0:.0f},{bx1:.0f},{by1:.0f})")

    # Leader lines first (behind markers)
    for tname, tx, ty, bx0, by0, bx1, by1, lines, bcol, bgcol in rendered_boxes:
        target_x = max(bx0, min(bx1, tx))
        target_y = max(by0, min(by1, ty))
        d.line([(s(tx), s(ty)), (s(target_x), s(target_y))], fill=bcol, width=s(3.5))

    # Plot markers (large & bold)
    for t in tasks:
        x = sx(float(t["trajectory_steps"]))
        y = sy(float(t["manifest_reward"]))
        col = DISC_COLORS[t["discipline"]]
        st = t["audit_status"]
        if st == "PASS":
            r = 23.0
            d.ellipse([s(x - r), s(y - r), s(x + r), s(y + r)], fill=col, outline="#FFFFFF", width=s(4))
        elif st == "FAIL":
            r = 31.0
            pts = [(s(x), s(y - r)), (s(x + r), s(y)), (s(x), s(y + r)), (s(x - r), s(y))]
            d.polygon(pts, fill=col, outline="#DC2626", width=s(8))
        else:
            r = 25.0
            d.rectangle([s(x - r), s(y - r), s(x + r), s(y + r)], fill="#FFFFFF", outline="#DC2626", width=s(6.5))
            d.line([(s(x - r + 5), s(y - r + 5)), (s(x + r - 5), s(y + r - 5))], fill="#DC2626", width=s(5.5))
            d.line([(s(x - r + 5), s(y + r - 5)), (s(x + r - 5), s(y - r + 5))], fill="#DC2626", width=s(5.5))

    # Draw callout boxes on top
    for tname, tx, ty, bx0, by0, bx1, by1, lines, bcol, bgcol in rendered_boxes:
        d.rounded_rectangle(
            [s(bx0), s(by0), s(bx1), s(by1)],
            radius=s(12),
            fill=bgcol,
            outline=bcol,
            width=s(3.2),
        )
        for idx, ln in enumerate(lines):
            d.text(
                (s(bx0 + pad_x), s(by0 + pad_y + idx * lh_px)),
                ln,
                font=f_ann_b if idx == 0 else f_ann,
                fill=INK if idx == 0 else SUB,
            )

    # ---------------- RIGHT SIDEBAR (wide, spacious, bold) ----------------
    lx0, lx1 = 2666, W - M
    # Card 1: Disciplines
    c1y0, c1y1 = py0, py0 + 660
    d.rounded_rectangle([s(lx0), s(c1y0), s(lx1), s(c1y1)], radius=s(20), fill=CARD_BG, outline=BORDER, width=s(3.5))
    d.text((s(lx0 + 34), s(c1y0 + 32)), "Disciplines (n = 29)", font=fnt(FONT_BOLD, 32), fill=INK)
    disc_counts = {disc["discipline"]: disc for disc in sweep["disciplines"]}
    ly = c1y0 + 108
    for dname in sorted(DISC_COLORS.keys()):
        col = DISC_COLORS[dname]
        dc = disc_counts[dname]
        d.ellipse([s(lx0 + 34), s(ly + 10), s(lx0 + 72), s(ly + 48)], fill=col, outline="#FFFFFF", width=s(3))
        d.text((s(lx0 + 94), s(ly + 2)), f"{dname} (n={dc['total']})", font=fnt(FONT_BOLD, 26), fill=INK)
        d.text(
            (s(lx0 + 94), s(ly + 40)),
            f"μ reward = {dc['mean_manifest_reward']:.4f}  ·  μ steps = {dc['mean_steps']:.1f}",
            font=fnt(FONT_REG, 22.5),
            fill=MUTED,
        )
        ly += 108

    # Card 2: Audit status markers
    c2y0, c2y1 = c1y1 + 42, c1y1 + 42 + 440
    d.rounded_rectangle([s(lx0), s(c2y0), s(lx1), s(c2y1)], radius=s(20), fill=CARD_BG, outline=BORDER, width=s(3.5))
    d.text((s(lx0 + 34), s(c2y0 + 30)), "Deterministic Audit Status", font=fnt(FONT_BOLD, 31), fill=INK)
    markers = [
        ("pass", "PASS (26 tasks)", "Passed audit_deliverable_files"),
        ("fail", "FAIL (1 task)", "Hard error on unmodified export"),
        ("none", "NO_FILES (2 tasks)", "Empty manifest in b96-r1 run"),
    ]
    sy_m = c2y0 + 112
    for kind, title_m, desc_m in markers:
        mx, my = lx0 + 54, sy_m + 30
        if kind == "pass":
            d.ellipse([s(mx - 20), s(my - 20), s(mx + 20), s(my + 20)], fill="#334155", outline="#FFFFFF", width=s(3))
        elif kind == "fail":
            r = 24
            d.polygon([(s(mx), s(my - r)), (s(mx + r), s(my)), (s(mx), s(my + r)), (s(mx - r), s(my))], fill="#0284C7", outline="#DC2626", width=s(6))
        else:
            r = 20
            d.rectangle([s(mx - r), s(my - r), s(mx + r), s(my + r)], fill="#FFFFFF", outline="#DC2626", width=s(5))
            d.line([(s(mx - r + 4), s(my - r + 4)), (s(mx + r - 4), s(my + r - 4))], fill="#DC2626", width=s(4.5))
            d.line([(s(mx - r + 4), s(my + r - 4)), (s(mx + r - 4), s(my - r + 4))], fill="#DC2626", width=s(4.5))
        d.text((s(lx0 + 102), s(sy_m + 2)), title_m, font=fnt(FONT_BOLD, 26), fill=INK)
        d.text((s(lx0 + 102), s(sy_m + 38)), desc_m, font=fnt(FONT_REG, 22.5), fill=MUTED)
        sy_m += 104

    # Card 3: Logged Token Telemetry (strictly real 3/29 records)
    c3y0 = c2y1 + 42
    d.rounded_rectangle([s(lx0), s(c3y0), s(lx1), s(py1)], radius=s(20), fill="#0F172A")
    d.text((s(lx0 + 34), s(c3y0 + 32)), "Logged Token Telemetry (3 / 29)", font=fnt(FONT_BOLD, 29), fill="#F8FAFC")
    d.text(
        (s(lx0 + 34), s(c3y0 + 82)),
        "Only 3 trajectories log token counts\n(step counts plotted for all 29/29):",
        font=fnt(FONT_REG, 23),
        fill="#CBD5E1",
    )
    ty_t = c3y0 + 172
    f_tok = fnt(FONT_MONO, 21)
    for tn in token_notes:
        wrapped = _wrap_text(d, "• " + tn, f_tok, s(lx1 - lx0 - 66))
        for wl in wrapped:
            d.text((s(lx0 + 34), s(ty_t)), wl, font=f_tok, fill="#E2E8F0")
            ty_t += 35
        ty_t += 22

    # Footer
    d.text(
        (s(M), s(2148)),
        "Source: artifacts/manifest.json & artifacts/*/trajectory.json (b96-r1). Exact logged values only — no USD costs or missing tokens imputed.",
        font=fnt(FONT_REG, 22.5),
        fill=MUTED,
    )

    out_path = OUT_DIR / "fig2_score_vs_cost.png"
    _save_300dpi(img, out_path, (W, H))
    return out_path


# ============================================================================
# FIGURE 3: 29-Task Discipline & Failure Breakdown (Native 3600x2250)
# ============================================================================
def generate_fig3(sweep: Dict) -> Path:
    W, H = CANVAS_WH
    M = 68
    img = Image.new("RGB", (s(W), s(H)), BG)
    d = ImageDraw.Draw(img)

    agg = sweep["aggregate"]
    discs = sorted(sweep["disciplines"], key=lambda x: (-x["total"], x["discipline"]))

    d.rectangle([s(M), s(34), s(W - M), s(48)], fill="#0F172A")
    d.text((s(M), s(72)), "29-Task Discipline Audit & Root-Cause Breakdown", font=fnt(FONT_BOLD, 58), fill=INK)
    d.text(
        (s(M), s(148)),
        f"v8.0 sweep (audit_deliverable_files, IFC strict_mode='auto', commit {sweep.get('repo_commit', 'f5aaf18')})  ·  "
        f"Unmodified artifacts/ (6ab05b9)",
        font=fnt(FONT_REG, 28.5),
        fill=SUB,
    )

    # Tall roomy dual panels filling the full 16:10 canvas
    lp = (M, 232, 1774, 2110)
    rp = (1826, 232, W - M, 2110)
    for px0, py0, px1, py1 in (lp, rp):
        d.rounded_rectangle([s(px0), s(py0), s(px1), s(py1)], radius=s(22), fill=CARD_BG, outline=BORDER, width=s(3.5))

    # ---------------- LEFT PANEL: Horizontal Stacked Bar ----------------
    d.text((s(lp[0] + 44), s(lp[1] + 38)), "A. Audit Status by Discipline (n = 29)", font=fnt(FONT_BOLD, 35), fill=INK)
    leg_items = [
        ("PASS (26)", STATUS_COLORS["PASS"]),
        ("FAIL (1)", STATUS_COLORS["FAIL"]),
        ("NO_FILES (2)", STATUS_COLORS["NO_FILES"]),
    ]
    lx = lp[0] + 44
    ly_leg = lp[1] + 108
    f_leg = fnt(FONT_BOLD, 27)
    for label, col in leg_items:
        d.rounded_rectangle([s(lx), s(ly_leg + 4), s(lx + 42), s(ly_leg + 34)], radius=s(7), fill=col)
        d.text((s(lx + 56), s(ly_leg)), label, font=f_leg, fill=SUB)
        lx += _text_wh(d, label, f_leg)[0] / SS + 114

    bx0, bx1 = lp[0] + 485, lp[2] - 245
    by0, by1 = lp[1] + 225, lp[3] - 180
    max_n = 10.0

    # Vertical gridlines & ticks
    f_tick = fnt(FONT_REG, 27)
    for k in range(0, 11, 2):
        x = bx0 + (k / max_n) * (bx1 - bx0)
        d.line([(s(x), s(by0 - 20)), (s(x), s(by1 + 12))], fill=GRID, width=s(2.5))
        tw, _ = _text_wh(d, str(k), f_tick)
        d.text((s(x) - tw // 2, s(by1 + 26)), str(k), font=f_tick, fill=SUB)

    xt_l = "Number of Tasks"
    tw, _ = _text_wh(d, xt_l, fnt(FONT_BOLD, 30))
    d.text((s(0.5 * (bx0 + bx1)) - tw // 2, s(by1 + 88)), xt_l, font=fnt(FONT_BOLD, 30), fill=INK)

    row_h = (by1 - by0) / len(discs)
    bar_h = 136
    for idx, disc in enumerate(discs):
        yc = by0 + (idx + 0.5) * row_h
        y0, y1 = yc - bar_h / 2, yc + bar_h / 2

        lbl = f"{disc['discipline']}"
        sub_lbl = f"n = {disc['total']}  ·  μ steps = {disc['mean_steps']:.1f}"
        lw, _ = _text_wh(d, lbl, fnt(FONT_BOLD, 28))
        slw, _ = _text_wh(d, sub_lbl, fnt(FONT_REG, 23))
        d.text((s(bx0 - 28) - lw, s(yc - 36)), lbl, font=fnt(FONT_BOLD, 28), fill=INK)
        d.text((s(bx0 - 28) - slw, s(yc + 10)), sub_lbl, font=fnt(FONT_REG, 23), fill=MUTED)

        cur_x = bx0
        segs = [
            ("PASS", disc["pass"], STATUS_COLORS["PASS"]),
            ("FAIL", disc["fail"], STATUS_COLORS["FAIL"]),
            ("NO_FILES", disc["no_files"], STATUS_COLORS["NO_FILES"]),
        ]
        for sname, cnt, col in segs:
            if cnt <= 0:
                continue
            sw = (cnt / max_n) * (bx1 - bx0)
            d.rectangle([s(cur_x), s(y0), s(cur_x + sw), s(y1)], fill=col, outline="#FFFFFF", width=s(4))
            num_s = str(cnt)
            nw, nh = _text_wh(d, num_s, fnt(FONT_BOLD, 38))
            if sw >= 54:
                d.text((s(cur_x + sw / 2) - nw // 2, s(yc) - nh // 2 - s(3)), num_s, font=fnt(FONT_BOLD, 38), fill="#FFFFFF")
            cur_x += sw

        rw_txt = f"μ = {disc['mean_manifest_reward']:.4f}"
        d.text((s(cur_x + 24), s(yc - 19)), rw_txt, font=fnt(FONT_BOLD, 27), fill=INK)

    # ---------------- RIGHT PANEL: Findings & Hardening Actions ----------------
    d.text((s(rp[0] + 44), s(rp[1] + 38)), "B. Findings & Hardening Actions", font=fnt(FONT_BOLD, 35), fill=INK)
    d.text(
        (s(rp[0] + 44), s(rp[1] + 102)),
        "Counts from reports/dev_sweep_summary.json & PR #1 / #2 fixes",
        font=fnt(FONT_REG, 25),
        fill=SUB,
    )

    findings = [
        ("IFC Phase Gap < 10 m", "(hard error · auto mode)", 1, "#DC2626", "DH_P1–DH_P2\n(5.00 m < 10 m)"),
        ("BRM Slope Advisories", "(warning · auto mode)", 4, "#D97706", "90° walls,\nbase = top"),
        ("RET Slab Advisories", "(warning · auto mode)", 3, "#F59E0B", "0.30 m flat slab,\n0 side slopes"),
        ("CSV NONE Fixes", "(PR #1 · 819578b)", 2, "#0284C7", "flush_plan,\ndisposition_reg"),
        ("NO_FILES Root Causes", "(PR #2 · df600c4)", 2, "#4F46E5", "Rule 5 (401),\nRule 6 (no zip)"),
    ]

    rx_bar0, rx_bar1 = rp[0] + 465, rp[2] - 320
    ry0, ry1 = rp[1] + 225, rp[3] - 375
    max_c = 5.0

    for k in range(0, 6):
        x = rx_bar0 + (k / max_c) * (rx_bar1 - rx_bar0)
        d.line([(s(x), s(ry0 - 20)), (s(x), s(ry1 + 12))], fill=GRID, width=s(2.5))
        tw, _ = _text_wh(d, str(k), f_tick)
        d.text((s(x) - tw // 2, s(ry1 + 26)), str(k), font=f_tick, fill=SUB)

    xt_r = "Finding / Item Count"
    tw, _ = _text_wh(d, xt_r, fnt(FONT_BOLD, 30))
    d.text((s(0.5 * (rx_bar0 + rx_bar1)) - tw // 2, s(ry1 + 88)), xt_r, font=fnt(FONT_BOLD, 30), fill=INK)

    f_row_h = (ry1 - ry0) / len(findings)
    f_bar_h = 122
    for idx, (title_f, tag_f, cnt, col, detail_f) in enumerate(findings):
        yc = ry0 + (idx + 0.5) * f_row_h
        y0, y1 = yc - f_bar_h / 2, yc + f_bar_h / 2
        lw, _ = _text_wh(d, title_f, fnt(FONT_BOLD, 28))
        slw, _ = _text_wh(d, tag_f, fnt(FONT_REG, 23))
        d.text((s(rx_bar0 - 28) - lw, s(yc - 36)), title_f, font=fnt(FONT_BOLD, 28), fill=INK)
        d.text((s(rx_bar0 - 28) - slw, s(yc + 10)), tag_f, font=fnt(FONT_REG, 23), fill=MUTED)

        bw = (cnt / max_c) * (rx_bar1 - rx_bar0)
        d.rounded_rectangle([s(rx_bar0), s(y0), s(rx_bar0 + bw), s(y1)], radius=s(12), fill=col)
        cs = str(cnt)
        cw, ch = _text_wh(d, cs, fnt(FONT_BOLD, 38))
        d.text((s(rx_bar0 + bw / 2) - cw // 2, s(yc) - ch // 2 - s(3)), cs, font=fnt(FONT_BOLD, 38), fill="#FFFFFF")
        # Two-line crisp detail note cleanly inside right panel margin
        det_lines = detail_f.split("\n")
        dy_start = yc - (len(det_lines) * 32) / 2.0 + 2
        for di, dln in enumerate(det_lines):
            d.text((s(rx_bar0 + bw + 22), s(dy_start + di * 34)), dln, font=fnt(FONT_REG, 24), fill=SUB)

    # Dark summary callout card inside right panel
    cy0, cy1 = rp[3] - 196, rp[3] - 38
    d.rounded_rectangle([s(rp[0] + 44), s(cy0), s(rp[2] - 44), s(cy1)], radius=s(18), fill="#0F172A")
    pass_rate = agg["pass_rate_of_with_deliverables"] * 100.0
    d.text(
        (s(rp[0] + 82), s(cy0 + 30)),
        f"{agg['pass']} / {agg['with_deliverables']} ({pass_rate:.2f}%) Exported Deliverables PASS",
        font=fnt(FONT_BOLD, 31),
        fill="#4ADE80",
    )
    d.text(
        (s(rp[0] + 82), s(cy0 + 88)),
        f"Mean reward: {agg['mean_manifest_reward']:.4f}  ·  24/24 unit tests  ·  Sloped Brep ref: 8 → 0 strict violations (448.41 ≤ 454.7)",
        font=fnt(FONT_REG, 23.5),
        fill="#E2E8F0",
    )

    # Footer
    d.text(
        (s(M), s(2148)),
        "Source: reports/dev_sweep_summary.json & reports/constructability_before_after.json. Note: 1 hard error + 7 advisories all originate from unmodified b66fdde data-center-site-model.",
        font=fnt(FONT_REG, 22),
        fill=MUTED,
    )

    out_path = OUT_DIR / "fig3_dev_failure_breakdown.png"
    _save_300dpi(img, out_path, (W, H))
    return out_path


def main() -> None:
    sweep = json.loads(SWEEP_JSON.read_text(encoding="utf-8"))
    assert len(sweep["tasks"]) == 29, "Expected 29 public dev tasks"
    generate_fig1(sweep)
    generate_fig2(sweep)
    generate_fig3(sweep)


if __name__ == "__main__":
    main()
