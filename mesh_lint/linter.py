"""Core audit orchestrator and CLI entry point for MeshLint."""

import argparse
import json
import os
from pathlib import Path
import struct
import sys
from typing import Any

from .checks import build_repair_hints, run_all_checks
from .parsers import MeshParseError, load_mesh
from .presets import PRESETS, load_expectation
from .render import render_static_html, render_xray_svg


SCHEMA_VERSION = "1.0"
TOOL_VERSION = "0.1.0"


def _invalid_report(message: str, error_code: str = "E_INVALID_INPUT", file_path: str | None = None, preset: str | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "tool": "mesh-lint",
        "tool_version": TOOL_VERSION,
        "status": "invalid",
        "exit_code": 2,
        "error_code": error_code,
        "error": message,
    }
    if file_path is not None:
        payload["file"] = file_path
    if preset is not None:
        payload["preset"] = preset
    return payload


def audit_model(
    model_path: str | Path,
    preset: str = "webgl-mobile",
    expect_path: str | Path | None = None,
    stl_unit: str | None = None,
    agent_json: bool = False,
) -> tuple[int, dict[str, Any], dict[str, Any] | None]:
    """Run the 4-dimensional MeshLint audit and return (exit_code, report, diagnostics)."""
    if preset not in PRESETS:
        return 2, _invalid_report(
            f"Unknown preset {preset!r}. Expected one of: {', '.join(PRESETS)}.",
            error_code="E_INVALID_PRESET",
            file_path=str(model_path),
        ), None

    preset_cfg = PRESETS[preset]
    path_str = str(model_path)
    if "\0" in path_str:
        return 2, _invalid_report("Model path contains NUL byte.", file_path=path_str, preset=preset), None

    path = Path(model_path)
    expected_mm = None
    tolerance_mm = None
    if expect_path is not None:
        exp_str = str(expect_path)
        if "\0" in exp_str:
            return 2, _invalid_report("Expectation path contains NUL byte.", file_path=path_str, preset=preset), None
        try:
            expected_mm, tolerance_mm = load_expectation(Path(expect_path), default_tolerance_mm=preset_cfg.default_tolerance_mm)
        except (OSError, ValueError, RecursionError) as exc:
            return 2, _invalid_report(f"Expectation contract error: {exc}", error_code="E_INVALID_CONTRACT", file_path=path_str, preset=preset), None

    try:
        if not path.is_file():
            raise FileNotFoundError(f"Model file not found: {path_str}")
        mesh = load_mesh(path, stl_unit=stl_unit)
    except (OSError, MeshParseError, KeyError, IndexError, TypeError, AttributeError, OverflowError, struct.error, ValueError) as exc:
        return 2, _invalid_report(str(exc), error_code="E_INVALID_INPUT", file_path=path_str, preset=preset), None

    try:
        overall_status, dimensions, diagnostics = run_all_checks(
            mesh, preset_cfg, expected_mm=expected_mm, tolerance_mm=tolerance_mm,
        )
    except (MeshParseError, OverflowError) as exc:
        return 2, _invalid_report(str(exc), file_path=path_str, preset=preset), None
    exit_code = 1 if overall_status == "fail" else 0

    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "tool": "mesh-lint",
        "tool_version": TOOL_VERSION,
        "status": overall_status,
        "exit_code": exit_code,
        "preset": preset_cfg.name,
        "file": path_str,
        "format": mesh.file_format,
        "summary": {
            "triangle_count": mesh.triangle_count,
            "primitive_count": mesh.primitive_count,
            "node_count": mesh.node_count,
            "image_count": len(mesh.images),
            "stl_encoding": mesh.stl_encoding,
        },
        "dimensions": dimensions,
    }
    if agent_json:
        report["repair_hints"] = build_repair_hints(mesh, dimensions, preset_cfg)

    return exit_code, report, diagnostics


def write_output_bundle(out_dir: Path, report: dict[str, Any], diagnostics: dict[str, Any]) -> None:
    """Create a brand-new output directory and write report.json, report.html, and report-xray.svg."""
    if out_dir.exists() or out_dir.is_symlink():
        raise FileExistsError(f"Refusing to overwrite existing output path: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=False)

    json_bytes = (json.dumps(report, indent=2, allow_nan=False) + "\n").encode("utf-8")
    svg_bytes = render_xray_svg(report, diagnostics).encode("utf-8")
    html_bytes = render_static_html(report, xray_svg_filename="report-xray.svg").encode("utf-8")

    (out_dir / "report.json").write_bytes(json_bytes)
    (out_dir / "report-xray.svg").write_bytes(svg_bytes)
    (out_dir / "report.html").write_bytes(html_bytes)


class _StrictParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise ValueError(message)


def _build_parser() -> _StrictParser:
    parser = _StrictParser(
        prog="mesh_lint",
        description="Zero-dependency 4-dimensional linter for static GLB 2.0 and STL meshes.",
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=f"mesh-lint {TOOL_VERSION}")
    sub = parser.add_subparsers(dest="command")
    check_cmd = sub.add_parser("check", help="Audit a .glb or .stl file across 4 quality dimensions.")
    check_cmd.add_argument("model", help="Path to a .glb or .stl file.")
    check_cmd.add_argument(
        "--preset",
        choices=tuple(PRESETS.keys()),
        default="webgl-mobile",
        help="Target quality budget preset (default: webgl-mobile).",
    )
    check_cmd.add_argument("--expect", metavar="PATH", help="Optional UTF-8 JSON expectation contract (expected_mm, tolerance_mm).")
    check_cmd.add_argument("--out", metavar="NEW_DIR", help="Write report.json, report.html, and report-xray.svg to a new directory (never overwrites).")
    check_cmd.add_argument(
        "--format",
        choices=("json", "agent-json"),
        default="json",
        help="Output JSON format (default: json; agent-json adds deterministic repair_hints).",
    )
    check_cmd.add_argument(
        "--stl-unit",
        choices=("mm", "m"),
        default=None,
        help="Explicit unit for .stl inputs (default: mm; invalid for .glb).",
    )
    return parser


def run_cli(argv: list[str] | None = None) -> int:
    """Execute the MeshLint CLI and return exit code 0 (pass), 1 (fail), or 2 (invalid)."""
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except ValueError as exc:
        report = _invalid_report(str(exc), error_code="E_INVALID_ARGS")
        print(json.dumps(report, indent=2, allow_nan=False))
        print(f"CLI error: {exc}", file=sys.stderr)
        return 2

    if args.command != "check":
        msg = "Missing subcommand. Usage: python -m mesh_lint check <model.glb|stl> [options]"
        report = _invalid_report(msg, error_code="E_INVALID_ARGS")
        print(json.dumps(report, indent=2, allow_nan=False))
        print(f"CLI error: {msg}", file=sys.stderr)
        return 2

    if args.out is not None:
        if "\0" in args.out:
            report = _invalid_report("Output path contains NUL byte.", error_code="E_INVALID_ARGS")
            print(json.dumps(report, indent=2, allow_nan=False))
            return 2
        out_path = Path(args.out)
        if out_path.exists() or out_path.is_symlink():
            report = _invalid_report(
                f"Output path already exists and will not be overwritten: {out_path}",
                error_code="E_OUTPUT_EXISTS",
                file_path=args.model,
                preset=args.preset,
            )
            print(json.dumps(report, indent=2, allow_nan=False))
            print(f"E_OUTPUT_EXISTS: {out_path}", file=sys.stderr)
            return 2

    code, report, diagnostics = audit_model(
        args.model,
        preset=args.preset,
        expect_path=args.expect,
        stl_unit=args.stl_unit,
        agent_json=(args.format == "agent-json"),
    )

    if args.out is not None and code != 2 and diagnostics is not None:
        try:
            write_output_bundle(Path(args.out), report, diagnostics)
        except FileExistsError as exc:
            err_report = _invalid_report(str(exc), error_code="E_OUTPUT_EXISTS", file_path=args.model, preset=args.preset)
            print(json.dumps(err_report, indent=2, allow_nan=False))
            print(f"E_OUTPUT_EXISTS: {exc}", file=sys.stderr)
            return 2
        except OSError as exc:
            err_report = _invalid_report(f"Failed writing output bundle: {exc}", error_code="E_OUTPUT_IO", file_path=args.model, preset=args.preset)
            print(json.dumps(err_report, indent=2, allow_nan=False))
            print(f"Output error: {exc}", file=sys.stderr)
            return 2

    print(json.dumps(report, indent=2, allow_nan=False))
    if code == 2:
        print(f"{report.get('error_code', 'E_INVALID_INPUT')}: {report.get('error', '')}", file=sys.stderr)
    return code
