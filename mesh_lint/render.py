"""Deterministic zero-script HTML and X-Ray 3-view SVG renderers for MeshLint."""

from html import escape
import json
from pathlib import Path
from typing import Any


def _xml(value: object) -> str:
    text = str(value)
    cleaned = "".join(
        ch if ch in "\t\n\r" or 0x20 <= ord(ch) <= 0xD7FF or 0xE000 <= ord(ch) <= 0xFFFD or 0x10000 <= ord(ch) <= 0x10FFFF
        else "\ufffd"
        for ch in text
    )
    return escape(cleaned, quote=True)


def _fmt_num(val: float | int) -> str:
    if isinstance(val, int):
        return f"{val:,}"
    if val == 0:
        return "0"
    if abs(val) < 0.01 or abs(val) >= 1e7:
        return f"{val:.3g}"
    return f"{val:,.2f}".rstrip("0").rstrip(".")


def _status_colors(status: str) -> tuple[str, str, str]:
    if status == "pass":
        return ("#dcfce7", "#166534", "#22c55e")
    if status == "fail":
        return ("#fee2e2", "#991b1b", "#ef4444")
    return ("#e2e8f0", "#334155", "#64748b")


def render_xray_svg(report: dict[str, Any], diagnostics: dict[str, Any]) -> str:
    """Render an X-Ray 3-view SVG diagnostic card (XY, XZ, YZ) with 4-dimension scorecard."""
    status = report["status"]
    badge_bg, badge_fg, _ = _status_colors(status)
    dims = report["dimensions"]
    geo = dims["geometry_units"]
    topo = dims["topology"]
    pivot = dims["pivot_grounding"]
    budget = dims["webgl_budget"]

    low = list(geo["bbox_min_mm"])
    high = list(geo["bbox_max_mm"])
    summary = report["summary"]
    file_label = Path(report["file"]).name

    lines = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1128" height="720" viewBox="0 0 1128 720" role="img" aria-labelledby="ml-title ml-desc">',
        f'  <title id="ml-title">MeshLint X-Ray Diagnostic · {_xml(file_label)} · {_xml(status.upper())}</title>',
        '  <desc id="ml-desc">Three orthographic X-Ray projections (XY, XZ, YZ) with boundary and non-manifold edge markers plus 4-dimension audit summary.</desc>',
        '  <rect x="0.5" y="0.5" width="1127" height="719" rx="14" fill="#f8fafc" stroke="#cbd5e1"/>',
        '  <g font-family="ui-sans-serif, system-ui, -apple-system, Segoe UI, Arial, sans-serif" fill="#0f172a">',
        '    <text x="24" y="38" font-size="22" font-weight="700">MeshLint · X-Ray 3-View Diagnostic</text>',
        f'    <text x="24" y="60" font-size="13" fill="#475569">Asset: {_xml(file_label)} · Format: {_xml(report["format"].upper())} · Preset: {_xml(report["preset"])} · Triangles: {_fmt_num(summary["triangle_count"])}</text>',
        f'    <rect x="976" y="20" width="128" height="36" rx="18" fill="{badge_bg}"/>',
        f'    <text x="1040" y="43" text-anchor="middle" font-size="14" font-weight="700" fill="{badge_fg}">{_xml(status.upper())}</text>',
    ]

    panels = (
        ("XY · Front", 0, 1, True),
        ("XZ · Top", 0, 2, False),
        ("YZ · Side", 1, 2, True),
    )

    wireframe = diagnostics.get("wireframe_edges_mm", [])
    boundary_items = diagnostics.get("boundary_edges", {}).get("items", [])
    nonmanifold_items = diagnostics.get("nonmanifold_edges", {}).get("items", [])
    degen_items = diagnostics.get("degenerate_triangles", {}).get("items", [])

    for panel_idx, (title, u, v, has_ground_y) in enumerate(panels):
        px = 24 + panel_idx * 366
        py = 78
        pw = 348
        ph = 376
        vx, vy, vw, vh = 24, 46, 300, 270

        # Include ground y=0 or origin (0,0) in frame if reasonably near the model
        u_low, u_high = low[u], high[u]
        v_low, v_high = low[v], high[v]
        model_span = max(u_high - u_low, v_high - v_low, 1e-6)
        if abs(u_low) <= model_span * 1.2 and abs(u_high) <= model_span * 1.2:
            u_low = min(u_low, 0.0)
            u_high = max(u_high, 0.0)
        if abs(v_low) <= model_span * 1.2 and abs(v_high) <= model_span * 1.2:
            v_low = min(v_low, 0.0)
            v_high = max(v_high, 0.0)

        du = u_high - u_low
        dv = v_high - v_low
        span = max(du, dv) or 1.0
        pad_u = (1.0 - du / span) * 0.5
        pad_v = (1.0 - dv / span) * 0.5
        margin = 16.0
        draw_w = vw - 2.0 * margin
        draw_h = vh - 2.0 * margin

        def proj(pt: list[float] | tuple[float, float, float]) -> tuple[float, float]:
            sx = vx + margin + (pad_u + (pt[u] - u_low) / span) * draw_w
            sy = vy + margin + (1.0 - pad_v - (pt[v] - v_low) / span) * draw_h
            return sx, sy

        lines.append(f'    <g data-projection="{_xml(title)}" transform="translate({px} {py})">')
        lines.append(f'      <rect width="{pw}" height="{ph}" rx="10" fill="#0f172a" stroke="#334155"/>')
        lines.append(f'      <text x="16" y="28" font-size="14" font-weight="700" fill="#e2e8f0">{_xml(title)}</text>')
        lines.append(f'      <text x="{pw - 16}" y="28" text-anchor="end" font-size="11" fill="#94a3b8">{"XYZ"[u]}/{"XYZ"[v]} (mm)</text>')
        lines.append(f'      <rect x="{vx}" y="{vy}" width="{vw}" height="{vh}" rx="6" fill="#0b1220" stroke="#1e293b"/>')

        # Subtle background grid
        for step in range(1, 4):
            gx = vx + vw * step / 4.0
            gy = vy + vh * step / 4.0
            lines.append(f'      <line x1="{gx:.1f}" y1="{vy}" x2="{gx:.1f}" y2="{vy + vh}" stroke="#17253b" stroke-width="1"/>')
            lines.append(f'      <line x1="{vx}" y1="{gy:.1f}" x2="{vx + vw}" y2="{gy:.1f}" stroke="#17253b" stroke-width="1"/>')

        # Ground plane y=0 or origin crosshair
        if has_ground_y and v == 1 and v_low <= 0.0 <= v_high:
            _, gy0 = proj((0.0, 0.0, 0.0))
            lines.append(f'      <line x1="{vx}" y1="{gy0:.2f}" x2="{vx + vw}" y2="{gy0:.2f}" stroke="#22c55e" stroke-width="1.2" stroke-dasharray="6 4" stroke-opacity="0.8"/>')
            lines.append(f'      <text x="{vx + 6}" y="{gy0 - 4:.2f}" font-size="10" fill="#4ade80">y=0</text>')
        elif has_ground_y and u == 1 and u_low <= 0.0 <= u_high:
            gx0, _ = proj((0.0, 0.0, 0.0))
            lines.append(f'      <line x1="{gx0:.2f}" y1="{vy}" x2="{gx0:.2f}" y2="{vy + vh}" stroke="#22c55e" stroke-width="1.2" stroke-dasharray="6 4" stroke-opacity="0.8"/>')
            lines.append(f'      <text x="{gx0 + 6:.2f}" y="{vy + 12}" font-size="10" fill="#4ade80">y=0</text>')
        elif not has_ground_y and u_low <= 0.0 <= u_high and v_low <= 0.0 <= v_high:
            ox, oy = proj((0.0, 0.0, 0.0))
            lines.append(f'      <line x1="{ox - 8:.2f}" y1="{oy:.2f}" x2="{ox + 8:.2f}" y2="{oy:.2f}" stroke="#22c55e" stroke-width="1.5"/>')
            lines.append(f'      <line x1="{ox:.2f}" y1="{oy - 8:.2f}" x2="{ox:.2f}" y2="{oy + 8:.2f}" stroke="#22c55e" stroke-width="1.5"/>')

        # Bounding box dashed rectangle
        bx0, by0 = proj((low[0], low[1], low[2]))
        bx1, by1 = proj((high[0], high[1], high[2]))
        rx, ry = min(bx0, bx1), min(by0, by1)
        rw, rh = abs(bx1 - bx0), abs(by1 - by0)
        lines.append(f'      <rect x="{rx:.2f}" y="{ry:.2f}" width="{rw:.2f}" height="{rh:.2f}" fill="none" stroke="#64748b" stroke-width="1" stroke-dasharray="4 3"/>')

        # X-Ray wireframe silhouette
        if wireframe:
            path_parts = []
            for a, b in wireframe:
                x1, y1 = proj(a)
                x2, y2 = proj(b)
                path_parts.append(f"M{x1:.2f},{y1:.2f}L{x2:.2f},{y2:.2f}")
            lines.append(f'      <path d="{"".join(path_parts)}" fill="none" stroke="#38bdf8" stroke-width="1" stroke-opacity="0.38"/>')

        # Boundary edges (red)
        for item in boundary_items:
            a, b = item["vertices_mm"]
            x1, y1 = proj(a)
            x2, y2 = proj(b)
            lines.append(
                f'      <line data-category="boundary_edge" x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
                'stroke="#ef4444" stroke-width="2.6" stroke-linecap="round"><title>Boundary edge (incidence=1)</title></line>'
            )

        # Non-manifold edges (purple dashed)
        for item in nonmanifold_items:
            a, b = item["vertices_mm"]
            x1, y1 = proj(a)
            x2, y2 = proj(b)
            lines.append(
                f'      <line data-category="nonmanifold_edge" x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
                f'stroke="#a855f7" stroke-width="2.8" stroke-dasharray="6 3" stroke-linecap="round"><title>Non-manifold edge (incidence={item["incidence"]})</title></line>'
            )

        # Degenerate triangles (amber)
        for item in degen_items:
            pts = [proj(p) for p in item["vertices_mm"]]
            pts_str = " ".join(f"{x:.2f},{y:.2f}" for x, y in pts)
            lines.append(
                f'      <polygon data-category="degenerate_triangle" points="{pts_str}" fill="none" '
                'stroke="#f59e0b" stroke-width="2"><title>Degenerate triangle</title></polygon>'
            )

        lines.append(f'      <text x="24" y="340" font-size="11" font-family="Consolas, monospace" fill="#cbd5e1">{"XYZ"[u]}: {_fmt_num(low[u])} .. {_fmt_num(high[u])} mm</text>')
        lines.append(f'      <text x="24" y="358" font-size="11" font-family="Consolas, monospace" fill="#cbd5e1">{"XYZ"[v]}: {_fmt_num(low[v])} .. {_fmt_num(high[v])} mm</text>')
        lines.append('    </g>')

    # 4-Dimension Scorecard row
    geo_detail = f'{_fmt_num(geo["dimensions_mm"]["x"])} × {_fmt_num(geo["dimensions_mm"]["y"])} × {_fmt_num(geo["dimensions_mm"]["z"])} mm'
    geo_sub = (
        f'Scale mismatch (~{geo["detected_scale_factor"]:g}x)'
        if geo.get("unit_scale_mismatch")
        else ("Contract OK" if geo.get("mode") == "expectation_contract" and geo["status"] == "pass" else geo.get("diagnosis", f'Source unit: {geo["source_unit"]}'))
    )

    topo_detail = f'Boundary {topo["boundary_edges"]} · Non-man {topo["nonmanifold_edges"]}'
    topo_sub = f'Degenerate {topo["degenerate_triangles"]} · Dup {topo["duplicate_triangles"]}'

    pivot_detail = f'min_y: {_fmt_num(pivot["min_y_mm"])} mm ({pivot["grounding_state"]})'
    pivot_sub = f'XZ center: ({_fmt_num(pivot["center_x_mm"])}, {_fmt_num(pivot["center_z_mm"])}) mm'

    if budget["status"] == "not_applicable":
        budget_detail = "N/A for STL"
        budget_sub = f'Triangles: {_fmt_num(budget["triangles"])}'
    else:
        budget_detail = f'Tris {_fmt_num(budget["triangles"])} · Prims {budget["primitives"]} · Nodes {budget["nodes"]}'
        budget_sub = f'MaxTex {budget["max_texture_dim"]}px · Imgs {_fmt_num(budget["embedded_image_bytes"])} B'

    cards = (
        ("1. Geometry & Units", geo["status"], geo_detail, geo_sub),
        ("2. Topology Screen", topo["status"], topo_detail, topo_sub),
        ("3. Pivot & Grounding", pivot["status"], pivot_detail, pivot_sub),
        ("4. WebGL Budget", budget["status"], budget_detail, budget_sub),
    )

    for idx, (label, d_status, line1, line2) in enumerate(cards):
        cx = 24 + idx * 273
        cy = 472
        cw = 261
        ch = 148
        c_bg, c_fg, c_border = _status_colors(d_status)
        badge_text = "N/A" if d_status == "not_applicable" else d_status.upper()
        lines.extend([
            f'    <g data-dimension="{_xml(label)}" transform="translate({cx} {cy})">',
            f'      <rect width="{cw}" height="{ch}" rx="10" fill="#ffffff" stroke="{c_border}" stroke-width="1.5"/>',
            f'      <text x="14" y="26" font-size="13" font-weight="700" fill="#0f172a">{_xml(label)}</text>',
            f'      <rect x="{cw - 78}" y="10" width="66" height="22" rx="11" fill="{c_bg}"/>',
            f'      <text x="{cw - 45}" y="25" text-anchor="middle" font-size="11" font-weight="700" fill="{c_fg}">{_xml(badge_text)}</text>',
            f'      <line x1="14" y1="42" x2="{cw - 14}" y2="42" stroke="#e2e8f0"/>',
            f'      <text x="14" y="70" font-size="12" font-family="Consolas, monospace" font-weight="700" fill="#1e293b">{_xml(line1[:36])}</text>',
            f'      <text x="14" y="96" font-size="11" fill="#475569">{_xml(line2[:42])}</text>',
            f'      <text x="14" y="130" font-size="10" fill="#64748b">Preset: {_xml(report["preset"])}</text>',
            '    </g>',
        ])

    # Legend & footer
    lines.extend([
        '    <g transform="translate(24 640)" font-size="12" fill="#334155">',
        '      <line x1="0" y1="10" x2="22" y2="10" stroke="#38bdf8" stroke-width="2"/>',
        '      <text x="28" y="14">X-Ray wireframe</text>',
        '      <line x1="150" y1="10" x2="172" y2="10" stroke="#ef4444" stroke-width="3"/>',
        f'      <text x="178" y="14">Boundary edges ({topo["boundary_edges"]})</text>',
        '      <line x1="348" y1="10" x2="370" y2="10" stroke="#a855f7" stroke-width="3" stroke-dasharray="6 3"/>',
        f'      <text x="376" y="14">Non-manifold edges ({topo["nonmanifold_edges"]})</text>',
        '      <line x1="576" y1="10" x2="598" y2="10" stroke="#f59e0b" stroke-width="3"/>',
        f'      <text x="604" y="14">Degenerate ({topo["degenerate_triangles"]})</text>',
        '      <line x1="740" y1="10" x2="762" y2="10" stroke="#22c55e" stroke-width="2" stroke-dasharray="5 3"/>',
        '      <text x="768" y="14">Ground y=0 / Origin</text>',
        '      <text x="0" y="42" font-size="11" fill="#64748b">Deterministic zero-script SVG generated by MeshLint. Edge-incidence screening does not test self-intersection or vertex-link manifoldness.</text>',
        '    </g>',
        '  </g>',
        '</svg>',
    ])
    return "\n".join(lines) + "\n"


def render_static_html(report: dict[str, Any], xray_svg_filename: str = "report-xray.svg") -> str:
    """Render a zero-script static HTML audit report referencing the X-Ray SVG."""
    status = report["status"]
    badge_bg, badge_fg, _ = _status_colors(status)
    dims = report["dimensions"]
    hints = report.get("repair_hints", [])

    dim_rows = []
    for key, title in (
        ("geometry_units", "1. Geometry & Units"),
        ("topology", "2. Topology Screen"),
        ("pivot_grounding", "3. Pivot & Grounding"),
        ("webgl_budget", "4. WebGL Budget"),
    ):
        d = dims[key]
        d_bg, d_fg, _ = _status_colors(d["status"])
        details_json = escape(json.dumps(d, indent=2, ensure_ascii=False))
        dim_rows.append(
            f"""      <section class="card">
        <div class="card-head">
          <h2>{escape(title)}</h2>
          <span class="pill" style="background:{d_bg};color:{d_fg}">{escape(d["status"].upper())}</span>
        </div>
        <pre>{details_json}</pre>
      </section>"""
        )

    hints_html = ""
    if hints:
        items = "\n".join(
            f'        <li><strong>[{escape(h["code"])}]</strong> {escape(h["summary"])} — <em>Action:</em> {escape(h["action"])}</li>'
            for h in hints
        )
        hints_html = f"""    <section class="card">
      <h2>Deterministic Repair Hints</h2>
      <ul>
{items}
      </ul>
    </section>"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>MeshLint Report · {escape(Path(report["file"]).name)}</title>
  <style>
    body {{ font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Arial, sans-serif; margin: 0; padding: 24px; background: #f8fafc; color: #0f172a; }}
    .wrap {{ max-width: 1140px; margin: 0 auto; }}
    header {{ display: flex; justify-content: space-between; align-items: center; gap: 16px; background: #ffffff; border: 1px solid #cbd5e1; border-radius: 12px; padding: 18px 22px; margin-bottom: 18px; }}
    h1 {{ margin: 0 0 4px 0; font-size: 22px; }}
    h2 {{ margin: 0; font-size: 16px; }}
    .meta {{ color: #475569; font-size: 13px; }}
    .pill {{ display: inline-block; padding: 6px 14px; border-radius: 999px; font-weight: 700; font-size: 13px; }}
    .xray {{ background: #ffffff; border: 1px solid #cbd5e1; border-radius: 12px; padding: 14px; margin-bottom: 18px; }}
    .xray img {{ width: 100%; height: auto; display: block; border-radius: 8px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(460px, 1fr)); gap: 16px; margin-bottom: 18px; }}
    .card {{ background: #ffffff; border: 1px solid #cbd5e1; border-radius: 12px; padding: 16px; }}
    .card-head {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }}
    pre {{ background: #0f172a; color: #e2e8f0; padding: 12px; border-radius: 8px; overflow-x: auto; font-size: 12px; line-height: 1.45; margin: 0; }}
    ul {{ margin: 8px 0 0 0; padding-left: 20px; }}
    li {{ margin-bottom: 6px; font-size: 14px; }}
    footer {{ color: #64748b; font-size: 12px; text-align: center; padding: 8px 0; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>MeshLint Audit Report</h1>
        <div class="meta">File: {escape(report["file"])} · Format: {escape(report["format"].upper())} · Preset: {escape(report["preset"])} · Tool: MeshLint {escape(report["tool_version"])}</div>
      </div>
      <span class="pill" style="background:{badge_bg};color:{badge_fg}">{escape(status.upper())}</span>
    </header>
    <div class="xray">
      <img src="{escape(xray_svg_filename)}" alt="MeshLint X-Ray 3-view diagnostic card">
    </div>
{hints_html}
    <div class="grid">
{chr(10).join(dim_rows)}
    </div>
    <footer>Static zero-script report generated by MeshLint.</footer>
  </div>
</body>
</html>
"""
