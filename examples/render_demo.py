#!/usr/bin/env python3
"""Render MeshLint's 15-second offline CLI demo GIF and sanitized transcript.

Invokes the real ``python -B -m mesh_lint`` CLI against bundled synthetic
fixtures under ``examples/`` and captures verbatim (path-redacted) output.

Core ``mesh_lint`` has zero third-party dependencies. Pillow is only required
when rendering ``docs/assets/meshlint-demo.gif`` (pass ``--transcript-only``
to skip GIF rendering).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ASSETS_DIR = ROOT / "docs" / "assets"
GIF_PATH = ASSETS_DIR / "meshlint-demo.gif"
TRANSCRIPT_PATH = ASSETS_DIR / "meshlint-demo-transcript.txt"


def _build_redactions(out_dir: Path, repo_root: Path) -> list[tuple[str, str]]:
    """Return literal path replacements ordered longest-first."""
    raw_pairs: list[tuple[Path, str]] = [
        (out_dir, "<OUT_DIR>"),
        (out_dir.parent, "<TMP_DIR>"),
        (repo_root, "<REPO_ROOT>"),
        (Path.home(), "<HOME>"),
    ]
    replacements: dict[str, str] = {}
    for path_obj, token in raw_pairs:
        resolved = path_obj.resolve()
        for variant in (
            str(path_obj),
            path_obj.as_posix(),
            str(resolved),
            resolved.as_posix(),
        ):
            if not variant:
                continue
            replacements[variant] = token
            json_escaped = json.dumps(variant)[1:-1]
            replacements[json_escaped] = token
            posix_escaped = json.dumps(variant.replace("\\", "/"))[1:-1]
            replacements[posix_escaped] = token
    return sorted(replacements.items(), key=lambda kv: len(kv[0]), reverse=True)


def _sanitize_text(text: str, redactions: list[tuple[str, str]]) -> str:
    sanitized = text.replace("\r\n", "\n").replace("\r", "\n")
    for needle, token in redactions:
        sanitized = sanitized.replace(needle, token)
    return sanitized


def _assert_sanitized(text: str, out_dir: Path, repo_root: Path) -> None:
    forbidden: list[str] = [
        str(out_dir),
        out_dir.as_posix(),
        str(out_dir.parent),
        str(repo_root),
        repo_root.as_posix(),
        str(Path.home()),
        Path.home().as_posix(),
    ]
    lowered = text.lower()
    for item in forbidden:
        if item and item.lower() in lowered:
            raise RuntimeError(f"Unsanitized host path leaked into transcript: {item!r}")
    for token in ("cadabra",):
        if re.search(token, text, flags=re.IGNORECASE):
            raise RuntimeError(f"Forbidden host identifier {token!r} leaked into transcript.")
    # Catch any accidental Windows user home paths or Unix home paths.
    if re.search(r"[A-Za-z]:[/\\]Users[/\\][^/\\<]+", text):
        raise RuntimeError("Windows user home path leaked into transcript.")
    if re.search(r"/home/[^/<\s]+", text):
        raise RuntimeError("POSIX home path leaked into transcript.")


def _run_cli_step(
    label: str,
    display_cmd: str,
    cli_args: list[str],
    redactions: list[tuple[str, str]],
) -> dict[str, Any]:
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "mesh_lint", *cli_args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    stdout_clean = _sanitize_text(proc.stdout, redactions).strip()
    stderr_clean = _sanitize_text(proc.stderr, redactions).strip()
    payload = json.loads(proc.stdout)
    return {
        "label": label,
        "display_cmd": display_cmd,
        "exit_code": proc.returncode,
        "stdout": stdout_clean,
        "stderr": stderr_clean,
        "payload": payload,
    }


def _collect_demo_runs() -> tuple[list[dict[str, Any]], list[tuple[str, int]], str]:
    steps: list[dict[str, Any]] = []
    bundle_files: list[tuple[str, int]] = []

    with tempfile.TemporaryDirectory(prefix="meshlint_demo_") as tmp:
        out_dir = Path(tmp) / "lint-report"
        redactions = _build_redactions(out_dir, ROOT)

        step1 = _run_cli_step(
            label="1/5 GLB fail + deterministic repair hints + X-Ray bundle",
            display_cmd=(
                "python -B -m mesh_lint check examples/crate_fail.glb "
                "--expect examples/expected_crate.json --format agent-json --out <OUT_DIR>"
            ),
            cli_args=[
                "check",
                "examples/crate_fail.glb",
                "--expect",
                "examples/expected_crate.json",
                "--format",
                "agent-json",
                "--out",
                str(out_dir),
            ],
            redactions=redactions,
        )
        assert step1["exit_code"] == 1, f"Expected crate_fail exit 1, got {step1['exit_code']}"
        assert step1["payload"]["status"] == "fail"
        assert len(step1["payload"].get("repair_hints", [])) == 6
        bundle_files = sorted((p.name, p.stat().st_size) for p in out_dir.iterdir() if p.is_file())
        assert [name for name, _ in bundle_files] == [
            "report-xray.svg",
            "report.html",
            "report.json",
        ], f"Unexpected bundle files: {bundle_files}"
        steps.append(step1)

        step2 = _run_cli_step(
            label="2/5 GLB pass against dimension contract",
            display_cmd=(
                "python -B -m mesh_lint check examples/crate_pass.glb "
                "--expect examples/expected_crate.json"
            ),
            cli_args=[
                "check",
                "examples/crate_pass.glb",
                "--expect",
                "examples/expected_crate.json",
            ],
            redactions=redactions,
        )
        assert step2["exit_code"] == 0, f"Expected crate_pass exit 0, got {step2['exit_code']}"
        assert step2["payload"]["status"] == "pass"
        steps.append(step2)

        step3 = _run_cli_step(
            label="3/5 Create-only guard refuses existing --out",
            display_cmd=(
                "python -B -m mesh_lint check examples/crate_pass.glb "
                "--expect examples/expected_crate.json --out <OUT_DIR>"
            ),
            cli_args=[
                "check",
                "examples/crate_pass.glb",
                "--expect",
                "examples/expected_crate.json",
                "--out",
                str(out_dir),
            ],
            redactions=redactions,
        )
        assert step3["exit_code"] == 2, f"Expected E_OUTPUT_EXISTS exit 2, got {step3['exit_code']}"
        assert step3["payload"]["error_code"] == "E_OUTPUT_EXISTS"
        steps.append(step3)

        step4 = _run_cli_step(
            label="4/5 STL ASCII fail (open boundary + floating pivot)",
            display_cmd=(
                "python -B -m mesh_lint check examples/bracket_open_fail.stl --preset 3d-print"
            ),
            cli_args=[
                "check",
                "examples/bracket_open_fail.stl",
                "--preset",
                "3d-print",
            ],
            redactions=redactions,
        )
        assert step4["exit_code"] == 1, f"Expected bracket_open_fail exit 1, got {step4['exit_code']}"
        assert step4["payload"]["status"] == "fail"
        steps.append(step4)

        step5 = _run_cli_step(
            label="5/5 STL binary pass (watertight candidate + grounded)",
            display_cmd=(
                "python -B -m mesh_lint check examples/bracket_pass.stl --preset 3d-print"
            ),
            cli_args=[
                "check",
                "examples/bracket_pass.stl",
                "--preset",
                "3d-print",
            ],
            redactions=redactions,
        )
        assert step5["exit_code"] == 0, f"Expected bracket_pass exit 0, got {step5['exit_code']}"
        assert step5["payload"]["status"] == "pass"
        steps.append(step5)

        py_ver = platform.python_version()
        tool_ver = step1["payload"]["tool_version"]
        lines = [
            "# MeshLint — Actual Offline CLI Execution Transcript",
            f"# Provenance: Executed locally with Python {py_ver} stdlib (tool_version={tool_ver}).",
            "# Fixtures: Bundled synthetic assets under examples/ (not real-world CAD recordings).",
            "# Redactions: Host-specific temporary paths replaced with <OUT_DIR>.",
            "",
        ]
        for idx, step in enumerate(steps):
            lines.append("")
            lines.append(f"=== {step['label']} ===")
            lines.append(f"$ {step['display_cmd']}")
            if step["stderr"]:
                lines.append("[stderr]")
                lines.append(step["stderr"])
                lines.append("[stdout]")
            lines.append(step["stdout"])
            if idx == 0:
                summary_files = ", ".join(f"{name} ({size} B)" for name, size in bundle_files)
                lines.append(f"[bundle_files] {summary_files}")
            lines.append(f"[exit_code={step['exit_code']}]")

        transcript = "\n".join(lines) + "\n"
        _assert_sanitized(transcript, out_dir, ROOT)

    return steps, bundle_files, transcript


def _load_font(paths: list[str], size: int) -> Any:
    from PIL import ImageFont

    for fp in paths:
        if Path(fp).exists():
            return ImageFont.truetype(fp, size)
    return ImageFont.load_default()


def _render_demo_gif(
    gif_path: Path,
    steps: list[dict[str, Any]],
    bundle_files: list[tuple[str, int]],
) -> tuple[tuple[int, int], int, int]:
    """Render a crisp 15-second terminal demo GIF (1000x500, 12 frames = 15,000 ms)."""
    from PIL import Image, ImageDraw

    width, height = 1000, 500
    font_candidates = [
        "C:/Windows/Fonts/consola.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/System/Library/Fonts/Menlo.ttc",
    ]
    bold_candidates = [
        "C:/Windows/Fonts/consolab.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "/System/Library/Fonts/Menlo.ttc",
    ]
    font = _load_font(font_candidates, 14)
    font_bold = _load_font(bold_candidates, 14)
    font_title = _load_font(bold_candidates, 14)
    font_small = _load_font(font_candidates, 13)

    c_bg = "#0b1020"
    c_chrome = "#111933"
    c_border = "#253252"
    c_text = "#e2e8f0"
    c_muted = "#94a3b8"
    c_cyan = "#38bdf8"
    c_green = "#34d399"
    c_red = "#f87171"
    c_amber = "#fbbf24"
    c_purple = "#c084fc"

    crate_fail, crate_pass, guard_err, stl_fail, stl_pass = [s["payload"] for s in steps]
    tool_ver = crate_fail["tool_version"]

    def _dims(p: dict[str, Any]) -> str:
        d = p["dimensions"]["geometry_units"]["dimensions_mm"]
        return f"{d['x']:.1f} x {d['y']:.1f} x {d['z']:.1f} mm"

    cf_g = crate_fail["dimensions"]["geometry_units"]
    cf_t = crate_fail["dimensions"]["topology"]
    cf_p = crate_fail["dimensions"]["pivot_grounding"]
    cf_w = crate_fail["dimensions"]["webgl_budget"]
    cf_hints = [h["code"] for h in crate_fail["repair_hints"]]

    cp_t = crate_pass["dimensions"]["topology"]
    cp_p = crate_pass["dimensions"]["pivot_grounding"]
    cp_w = crate_pass["dimensions"]["webgl_budget"]

    sf_t = stl_fail["dimensions"]["topology"]
    sf_p = stl_fail["dimensions"]["pivot_grounding"]
    sp_t = stl_pass["dimensions"]["topology"]
    sp_p = stl_pass["dimensions"]["pivot_grounding"]

    bundle_names = ", ".join(name for name, _ in bundle_files)

    scene1_cmd: list[tuple[str, bool, str]] = [
        (c_cyan, True, "$ python -B -m mesh_lint check examples/crate_fail.glb \\"),
        (c_cyan, True, "    --expect examples/expected_crate.json --format agent-json --out <OUT_DIR>"),
    ]
    scene1_body: list[tuple[str, bool, str]] = [
        (
            c_red,
            True,
            f"[FAIL] exit {crate_fail['exit_code']} | format=glb | preset={crate_fail['preset']} "
            f"| {crate_fail['summary']['triangle_count']} tris | {crate_fail['summary']['image_count']} img",
        ),
        (
            c_red,
            False,
            f"  geometry_units   FAIL  {_dims(crate_fail)}  "
            f"(expect 120x80x40 +/-{cf_g['tolerance_mm']:.1f} mm; X +{cf_g['deviation_mm']['x']:.1f})",
        ),
        (
            c_purple,
            False,
            f"  topology         FAIL  boundary={cf_t['boundary_edges']}  "
            f"non-manifold={cf_t['nonmanifold_edges']}  degenerate={cf_t['degenerate_triangles']}  watertight=false",
        ),
        (
            c_amber,
            False,
            f"  pivot_grounding  FAIL  min_y={cf_p['min_y_mm']:.1f} mm ({cf_p['grounding_state']})  "
            f"xz_offset={cf_p['xz_radial_offset_mm']:.1f} mm (off-center)",
        ),
        (
            c_red,
            False,
            f"  webgl_budget     FAIL  max_texture_dim={cf_w['max_texture_dim']} px "
            f"> {cf_w['max_texture_dim_budget']} px budget ({cf_w['embedded_image_bytes']} B PNG)",
        ),
        (c_muted, False, ""),
        (c_cyan, False, f"  repair_hints ({len(cf_hints)} deterministic, zero LLM):"),
        (c_amber, False, f"    {', '.join(cf_hints[:3])}"),
        (c_amber, False, f"    {', '.join(cf_hints[3:])}"),
        (c_cyan, False, f"  bundle written: {bundle_names}"),
        (c_red, True, f"$ echo $?  -> {crate_fail['exit_code']}"),
    ]

    scene2_pass: list[tuple[str, bool, str]] = [
        (
            c_cyan,
            True,
            "$ python -B -m mesh_lint check examples/crate_pass.glb --expect examples/expected_crate.json",
        ),
        (
            c_green,
            True,
            f"[PASS] exit {crate_pass['exit_code']} | format=glb | preset={crate_pass['preset']} "
            f"| {crate_pass['summary']['triangle_count']} tris | {crate_pass['summary']['image_count']} img",
        ),
        (c_text, False, f"  geometry_units   PASS  {_dims(crate_pass)}  (within +/-0.5 mm contract)"),
        (
            c_text,
            False,
            f"  topology         PASS  boundary={cp_t['boundary_edges']}  "
            f"non-manifold={cp_t['nonmanifold_edges']}  degenerate={cp_t['degenerate_triangles']}  watertight=true",
        ),
        (
            c_text,
            False,
            f"  pivot_grounding  PASS  min_y={cp_p['min_y_mm']:.1f} mm ({cp_p['grounding_state']})  "
            f"xz_offset={cp_p['xz_radial_offset_mm']:.1f} mm (centered)",
        ),
        (
            c_text,
            False,
            f"  webgl_budget     PASS  max_texture_dim={cp_w['max_texture_dim']} px "
            f"<= {cp_w['max_texture_dim_budget']} px budget ({cp_w['embedded_image_bytes']} B PNG)",
        ),
        (c_green, True, f"$ echo $?  -> {crate_pass['exit_code']}"),
    ]
    scene2_guard: list[tuple[str, bool, str]] = [
        (c_muted, False, ""),
        (c_cyan, True, "$ python -B -m mesh_lint check examples/crate_pass.glb --expect examples/expected_crate.json --out <OUT_DIR>"),
        (
            c_amber,
            True,
            f"[INVALID] exit {guard_err['exit_code']} | {guard_err['error_code']}: "
            "Output path already exists (never overwrites)",
        ),
    ]

    scene3_fail: list[tuple[str, bool, str]] = [
        (c_cyan, True, "$ python -B -m mesh_lint check examples/bracket_open_fail.stl --preset 3d-print"),
        (
            c_red,
            True,
            f"[FAIL] exit {stl_fail['exit_code']} | format=stl ({stl_fail['summary']['stl_encoding']}) "
            f"| {stl_fail['summary']['triangle_count']} tris | {_dims(stl_fail)}",
        ),
        (
            c_purple,
            False,
            f"  topology         FAIL  boundary={sf_t['boundary_edges']}  "
            f"non-manifold={sf_t['nonmanifold_edges']}  watertight=false",
        ),
        (
            c_amber,
            False,
            f"  pivot_grounding  FAIL  min_y={sf_p['min_y_mm']:.1f} mm ({sf_p['grounding_state']})  "
            f"xz_offset={sf_p['xz_radial_offset_mm']:.1f} mm (centered)",
        ),
        (c_muted, False, "  webgl_budget     N/A   not_applicable (STL has no scene nodes or textures)"),
    ]
    scene3_pass: list[tuple[str, bool, str]] = [
        (c_muted, False, ""),
        (c_cyan, True, "$ python -B -m mesh_lint check examples/bracket_pass.stl --preset 3d-print"),
        (
            c_green,
            True,
            f"[PASS] exit {stl_pass['exit_code']} | format=stl ({stl_pass['summary']['stl_encoding']}) "
            f"| {stl_pass['summary']['triangle_count']} tris | {_dims(stl_pass)}",
        ),
        (
            c_text,
            False,
            f"  topology         PASS  boundary={sp_t['boundary_edges']}  "
            f"non-manifold={sp_t['nonmanifold_edges']}  watertight=true",
        ),
        (
            c_text,
            False,
            f"  pivot_grounding  PASS  min_y={sp_p['min_y_mm']:.1f} mm ({sp_p['grounding_state']})  "
            f"xz_offset={sp_p['xz_radial_offset_mm']:.1f} mm (centered)",
        ),
        (c_muted, False, "  webgl_budget     N/A   not_applicable (STL has no scene nodes or textures)"),
        (c_muted, False, ""),
        (c_cyan, False, "Synthetic offline fixtures | Pure Python 3.11+ stdlib | 0 deps | Exit 0 / 1 / 2"),
    ]

    # 12 frames totaling exactly 15,000 ms (all multiples of 10 ms for exact GIF encoding).
    frame_specs: list[tuple[str, list[tuple[str, bool, str]], int, float, str]] = [
        ("1/3 GLB Fail + X-Ray Bundle", scene1_cmd, 700, 0.06, c_red),
        ("1/3 GLB Fail + X-Ray Bundle", scene1_cmd + scene1_body[:3], 1000, 0.14, c_red),
        ("1/3 GLB Fail + X-Ray Bundle", scene1_cmd + scene1_body[:5], 1100, 0.22, c_red),
        ("1/3 GLB Fail + X-Ray Bundle", scene1_cmd + scene1_body[:9], 1200, 0.30, c_red),
        ("1/3 GLB Fail + X-Ray Bundle", scene1_cmd + scene1_body, 2200, 0.40, c_red),
        ("2/3 GLB Pass + Safety Guard", scene2_pass[:2], 700, 0.48, c_green),
        ("2/3 GLB Pass + Safety Guard", scene2_pass, 1500, 0.58, c_green),
        ("2/3 GLB Pass + Safety Guard", scene2_pass + scene2_guard, 1800, 0.68, c_amber),
        ("3/3 STL Fail -> Pass (3d-print)", scene3_fail[:2], 700, 0.74, c_red),
        ("3/3 STL Fail -> Pass (3d-print)", scene3_fail, 1200, 0.82, c_red),
        ("3/3 STL Fail -> Pass (3d-print)", scene3_fail + scene3_pass[:3], 700, 0.90, c_green),
        ("3/3 STL Fail -> Pass (3d-print)", scene3_fail + scene3_pass, 2200, 1.00, c_green),
    ]

    frames: list[Image.Image] = []
    durations: list[int] = []

    max_text_w = width - 56
    for stage_label, lines, duration_ms, progress, bar_color in frame_specs:
        img = Image.new("RGB", (width, height), c_bg)
        draw = ImageDraw.Draw(img)

        draw.rounded_rectangle(
            [(8, 8), (width - 9, height - 9)],
            radius=14,
            fill=c_bg,
            outline=c_border,
            width=2,
        )
        draw.rounded_rectangle([(10, 10), (width - 11, 48)], radius=12, fill=c_chrome)
        draw.rectangle([(10, 34), (width - 11, 48)], fill=c_chrome)
        draw.line([(10, 48), (width - 11, 48)], fill=c_border, width=1)

        draw.ellipse([(26, 23), (38, 35)], fill="#ef4444")
        draw.ellipse([(46, 23), (58, 35)], fill="#f59e0b")
        draw.ellipse([(66, 23), (78, 35)], fill="#10b981")

        draw.text(
            (96, 21),
            f"MeshLint v{tool_ver} — 4D Static GLB/STL Asset Linter",
            fill=c_text,
            font=font_title,
        )
        pill_text_w = draw.textlength(stage_label, font=font_small)
        pill_w = max(250, int(pill_text_w) + 28)
        pill_x0 = width - pill_w - 22
        draw.rounded_rectangle(
            [(pill_x0, 17), (width - 22, 41)],
            radius=10,
            fill="#1e293b",
            outline="#334155",
        )
        draw.text((pill_x0 + 14, 22), stage_label, fill=c_cyan, font=font_small)

        y = 68
        line_h = 28
        for color, is_bold, text in lines:
            fnt = font_bold if is_bold else font
            if text:
                line_w = draw.textlength(text, font=fnt)
                if line_w > max_text_w:
                    raise RuntimeError(f"Line clips terminal width ({line_w:.1f} > {max_text_w}): {text!r}")
                draw.text((28, y), text, fill=color, font=fnt)
            y += line_h
        if y > height - 34:
            raise RuntimeError(f"Lines overflow terminal height ({y} > {height - 34})")

        bar_y = height - 26
        draw.rounded_rectangle([(28, bar_y), (width - 28, bar_y + 8)], radius=4, fill="#1e293b")
        fill_w = max(12, int((width - 56) * progress))
        draw.rounded_rectangle([(28, bar_y), (28 + fill_w, bar_y + 8)], radius=4, fill=bar_color)

        frames.append(img.convert("P", palette=Image.ADAPTIVE, colors=128))
        durations.append(duration_ms)

    gif_path.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(
        gif_path,
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=0,
        optimize=True,
    )
    return (width, height), len(frames), sum(durations)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    transcript_only = "--transcript-only" in args

    prev_cwd = Path.cwd()
    try:
        os.chdir(ROOT)
        steps, bundle_files, transcript = _collect_demo_runs()
    finally:
        os.chdir(prev_cwd)

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    TRANSCRIPT_PATH.write_text(transcript, encoding="utf-8", newline="\n")
    print(f"Wrote sanitized transcript: {TRANSCRIPT_PATH} ({TRANSCRIPT_PATH.stat().st_size} bytes)")

    if not transcript_only:
        dims, frame_count, total_ms = _render_demo_gif(GIF_PATH, steps, bundle_files)
        size_bytes = GIF_PATH.stat().st_size
        print(
            f"Wrote demo GIF: {GIF_PATH} ({dims[0]}x{dims[1]}, "
            f"{frame_count} frames, {total_ms} ms, {size_bytes} bytes)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
