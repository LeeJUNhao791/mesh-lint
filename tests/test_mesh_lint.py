"""Comprehensive unit tests for MeshLint CLI, parsers, 4-dimension checks, SVG/HTML outputs, and MCP parity."""

import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.generate_examples import (  # noqa: E402
    box_mesh_triangles,
    build_ascii_stl_bytes,
    build_binary_stl_bytes,
    build_glb_bytes,
    make_minimal_jpeg,
    make_minimal_png,
)
from mesh_lint.linter import audit_model  # noqa: E402
import server  # noqa: E402


def _run_cli(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", "-m", "mesh_lint", *args],
        cwd=str(cwd or ROOT),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


class MeshLintCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="mesh_lint_test_")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def test_cli_version_flag(self) -> None:
        res = _run_cli(["--version"])
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), "mesh-lint 0.1.0")

    def test_passing_glb_and_stl_examples(self) -> None:
        glb = ROOT / "examples" / "crate_pass.glb"
        expect = ROOT / "examples" / "expected_crate.json"
        res = _run_cli(["check", str(glb), "--expect", str(expect)])
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["status"], "pass")
        self.assertNotIn("repair_hints", data)
        for dim in ("geometry_units", "topology", "pivot_grounding", "webgl_budget"):
            self.assertEqual(data["dimensions"][dim]["status"], "pass")

        stl = ROOT / "examples" / "bracket_pass.stl"
        res_stl = _run_cli(["check", str(stl), "--preset", "3d-print"])
        self.assertEqual(res_stl.returncode, 0, res_stl.stderr)
        data_stl = json.loads(res_stl.stdout)
        self.assertEqual(data_stl["status"], "pass")
        self.assertEqual(data_stl["dimensions"]["webgl_budget"]["status"], "not_applicable")
        self.assertFalse(data_stl["dimensions"]["webgl_budget"]["applicable"])

    def test_passing_ascii_stl_and_unit_m(self) -> None:
        tris_m = box_mesh_triangles(0.0, 0.0, 0.0, 0.04, 0.03, 0.02)
        stl_path = self.tmp / "ascii_meters.stl"
        stl_path.write_bytes(build_ascii_stl_bytes(tris_m))

        # Without --stl-unit m, assumed mm sees 0.04 mm -> 0.001x mismatch fail
        fail_res = _run_cli(["check", str(stl_path)])
        self.assertEqual(fail_res.returncode, 1)
        fail_data = json.loads(fail_res.stdout)
        self.assertEqual(fail_data["dimensions"]["geometry_units"]["status"], "fail")
        self.assertTrue(fail_data["dimensions"]["geometry_units"]["unit_scale_mismatch"])
        self.assertEqual(fail_data["dimensions"]["geometry_units"]["detected_scale_factor"], 0.001)

        # With --stl-unit m, scales to 40 x 30 x 20 mm -> pass
        pass_res = _run_cli(["check", str(stl_path), "--stl-unit", "m"])
        self.assertEqual(pass_res.returncode, 0, pass_res.stderr)
        pass_data = json.loads(pass_res.stdout)
        self.assertEqual(pass_data["status"], "pass")
        self.assertEqual(pass_data["dimensions"]["webgl_budget"]["status"], "not_applicable")

    def test_1000x_glb_unit_mismatch_heuristic_and_expect(self) -> None:
        # 120m x 80m x 40m box (exported mm as meters)
        tris = box_mesh_triangles(0.0, 0.0, 0.0, 120.0, 80.0, 40.0)
        glb_path = self.tmp / "scale_1000x.glb"
        glb_path.write_bytes(build_glb_bytes(tris))

        # Heuristic without --expect
        res = _run_cli(["check", str(glb_path), "--format", "agent-json"])
        self.assertEqual(res.returncode, 1)
        data = json.loads(res.stdout)
        self.assertEqual(data["dimensions"]["geometry_units"]["status"], "fail")
        self.assertTrue(data["dimensions"]["geometry_units"]["unit_scale_mismatch"])
        self.assertEqual(data["dimensions"]["geometry_units"]["detected_scale_factor"], 1000.0)
        codes = {h["code"] for h in data["repair_hints"]}
        self.assertIn("SCALE_MISMATCH_1000X", codes)

        # Contract with --expect
        expect = ROOT / "examples" / "expected_crate.json"
        res2 = _run_cli(["check", str(glb_path), "--expect", str(expect), "--format", "agent-json"])
        self.assertEqual(res2.returncode, 1)
        data2 = json.loads(res2.stdout)
        self.assertTrue(data2["dimensions"]["geometry_units"]["unit_scale_mismatch"])

    def test_topology_failures_nonmanifold_boundary_degenerate(self) -> None:
        tris = box_mesh_triangles(
            0.0, 0.0, 0.0, 0.2, 0.2, 0.2,
            drop_top=True, add_nonmanifold_fin=True, add_degenerate=True,
        )
        glb_path = self.tmp / "bad_topo.glb"
        glb_path.write_bytes(build_glb_bytes(tris))
        res = _run_cli(["check", str(glb_path), "--format", "agent-json"])
        self.assertEqual(res.returncode, 1)
        data = json.loads(res.stdout)
        topo = data["dimensions"]["topology"]
        self.assertEqual(topo["status"], "fail")
        self.assertGreater(topo["boundary_edges"], 0)
        self.assertGreater(topo["nonmanifold_edges"], 0)
        self.assertGreater(topo["degenerate_triangles"], 0)
        codes = {h["code"] for h in data["repair_hints"]}
        self.assertTrue({"BOUNDARY_EDGES_OPEN", "NON_MANIFOLD_EDGES", "DEGENERATE_TRIANGLES"} <= codes)

    def test_pivot_floating_sunken_and_xz_presets(self) -> None:
        # Floating
        float_glb = self.tmp / "floating.glb"
        float_glb.write_bytes(build_glb_bytes(box_mesh_triangles(0.0, 0.05, 0.0, 0.2, 0.2, 0.2)))
        res_f = _run_cli(["check", str(float_glb), "--format", "agent-json"])
        self.assertEqual(res_f.returncode, 1)
        df = json.loads(res_f.stdout)
        self.assertEqual(df["dimensions"]["pivot_grounding"]["grounding_state"], "floating")
        self.assertIn("PIVOT_FLOATING", {h["code"] for h in df["repair_hints"]})

        # Sunken
        sunk_glb = self.tmp / "sunken.glb"
        sunk_glb.write_bytes(build_glb_bytes(box_mesh_triangles(0.0, -0.05, 0.0, 0.2, 0.2, 0.2)))
        res_s = _run_cli(["check", str(sunk_glb), "--format", "agent-json"])
        self.assertEqual(res_s.returncode, 1)
        ds = json.loads(res_s.stdout)
        self.assertEqual(ds["dimensions"]["pivot_grounding"]["grounding_state"], "sunken")
        self.assertIn("PIVOT_SUNKEN", {h["code"] for h in ds["repair_hints"]})

        # 3mm XZ offset: passes webgl-mobile (<=5mm), fails ar-quicklook (<=2mm)
        offset_glb = self.tmp / "offset_3mm.glb"
        offset_glb.write_bytes(build_glb_bytes(box_mesh_triangles(0.003, 0.0, 0.0, 0.2, 0.2, 0.2)))
        self.assertEqual(_run_cli(["check", str(offset_glb), "--preset", "webgl-mobile"]).returncode, 0)
        self.assertEqual(_run_cli(["check", str(offset_glb), "--preset", "ar-quicklook"]).returncode, 1)

    def test_webgl_budget_png_jpeg_primitives_and_nodes(self) -> None:
        tris = box_mesh_triangles(0.0, 0.0, 0.0, 0.2, 0.2, 0.2)

        # Oversized PNG 4096x4096 fails webgl-mobile, passes 3d-print
        png_glb = self.tmp / "big_png.glb"
        png_glb.write_bytes(build_glb_bytes(tris, images=[(make_minimal_png(4096, 4096), "image/png")]))
        res_mob = _run_cli(["check", str(png_glb), "--preset", "webgl-mobile", "--format", "agent-json"])
        self.assertEqual(res_mob.returncode, 1)
        d_mob = json.loads(res_mob.stdout)
        self.assertIn("max_texture_dim", d_mob["dimensions"]["webgl_budget"]["violations"])
        self.assertIn("TEXTURE_DIM_EXCEEDED", {h["code"] for h in d_mob["repair_hints"]})
        self.assertEqual(_run_cli(["check", str(png_glb), "--preset", "3d-print"]).returncode, 0)

        # Oversized JPEG 4096x2048
        jpg_glb = self.tmp / "big_jpg.glb"
        jpg_glb.write_bytes(build_glb_bytes(tris, images=[(make_minimal_jpeg(4096, 2048), "image/jpeg")]))
        res_jpg = _run_cli(["check", str(jpg_glb), "--preset", "ar-quicklook"])
        self.assertEqual(res_jpg.returncode, 1)
        self.assertEqual(json.loads(res_jpg.stdout)["dimensions"]["webgl_budget"]["max_texture_dim"], 4096)

        # Too many primitives (17 > 16) and nodes (65 > 64)
        heavy_glb = self.tmp / "heavy_scene.glb"
        heavy_glb.write_bytes(build_glb_bytes(tris, extra_primitives=16, extra_empty_nodes=64))
        res_heavy = _run_cli(["check", str(heavy_glb), "--preset", "webgl-mobile", "--format", "agent-json"])
        self.assertEqual(res_heavy.returncode, 1)
        violations = set(json.loads(res_heavy.stdout)["dimensions"]["webgl_budget"]["violations"])
        self.assertEqual(violations, {"primitives", "nodes"})

    def test_node_transform_applied_in_glb(self) -> None:
        # Local box is centered at origin (min_y = -0.1), translated up by +0.1 in node transform -> grounded!
        tris = box_mesh_triangles(0.0, -0.1, 0.0, 0.2, 0.2, 0.2)
        glb_path = self.tmp / "transformed.glb"
        glb_path.write_bytes(build_glb_bytes(tris, node_transform={"translation": [0.0, 0.1, 0.0]}))
        res = _run_cli(["check", str(glb_path)])
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertAlmostEqual(data["dimensions"]["pivot_grounding"]["min_y_mm"], 0.0, places=3)

    def test_out_collision_refusal_and_deterministic_artifacts(self) -> None:
        fail_glb = ROOT / "examples" / "crate_fail.glb"
        expect = ROOT / "examples" / "expected_crate.json"

        # 1. Existing empty directory -> exit 2 with E_OUTPUT_EXISTS
        empty_dir = self.tmp / "already_empty"
        empty_dir.mkdir()
        res_empty = _run_cli(["check", str(fail_glb), "--out", str(empty_dir)])
        self.assertEqual(res_empty.returncode, 2)
        self.assertEqual(json.loads(res_empty.stdout)["error_code"], "E_OUTPUT_EXISTS")
        self.assertEqual(list(empty_dir.iterdir()), [])

        # 2. Existing file -> exit 2 with E_OUTPUT_EXISTS
        existing_file = self.tmp / "existing.txt"
        existing_file.write_text("keep me", encoding="utf-8")
        res_file = _run_cli(["check", str(fail_glb), "--out", str(existing_file)])
        self.assertEqual(res_file.returncode, 2)
        self.assertEqual(json.loads(res_file.stdout)["error_code"], "E_OUTPUT_EXISTS")
        self.assertEqual(existing_file.read_text(encoding="utf-8"), "keep me")

        # 3. Brand-new output dirs -> deterministic report.json, zero-script report.html, report-xray.svg
        out1 = self.tmp / "out_1"
        out2 = self.tmp / "out_2"
        r1 = _run_cli(["check", str(fail_glb), "--expect", str(expect), "--format", "agent-json", "--out", str(out1)])
        r2 = _run_cli(["check", str(fail_glb), "--expect", str(expect), "--format", "agent-json", "--out", str(out2)])
        self.assertEqual(r1.returncode, 1)
        self.assertEqual(r2.returncode, 1)

        for name in ("report.json", "report.html", "report-xray.svg"):
            self.assertTrue((out1 / name).is_file())
            self.assertEqual((out1 / name).read_bytes(), (out2 / name).read_bytes(), f"{name} is not deterministic")

        self.assertEqual(json.loads((out1 / "report.json").read_text(encoding="utf-8")), json.loads(r1.stdout))
        html_text = (out1 / "report.html").read_text(encoding="utf-8")
        self.assertNotIn("<script", html_text.lower())
        self.assertIn("report-xray.svg", html_text)
        self.assertIn("BOUNDARY_EDGES_OPEN", html_text)

        svg_text = (out1 / "report-xray.svg").read_text(encoding="utf-8")
        ET.fromstring(svg_text)  # Must parse as valid XML
        self.assertIn('data-category="boundary_edge"', svg_text)
        self.assertIn('data-category="nonmanifold_edge"', svg_text)

    def test_invalid_inputs_return_exit_code_2(self) -> None:
        # Missing file
        self.assertEqual(_run_cli(["check", str(self.tmp / "missing.glb")]).returncode, 2)

        # Bad extension
        bad_ext = self.tmp / "model.obj"
        bad_ext.write_text("v 0 0 0\n", encoding="utf-8")
        self.assertEqual(_run_cli(["check", str(bad_ext)]).returncode, 2)

        # Corrupt GLB
        bad_glb = self.tmp / "broken.glb"
        bad_glb.write_bytes(b"not a glb")
        self.assertEqual(_run_cli(["check", str(bad_glb)]).returncode, 2)

        # --stl-unit passed for .glb
        self.assertEqual(_run_cli(["check", str(ROOT / "examples" / "crate_pass.glb"), "--stl-unit", "mm"]).returncode, 2)

        # Invalid --expect JSON
        bad_expect = self.tmp / "bad_expect.json"
        bad_expect.write_text('{"expected_mm": {"x": -5, "y": 10, "z": 10}}', encoding="utf-8")
        self.assertEqual(_run_cli(["check", str(ROOT / "examples" / "crate_pass.glb"), "--expect", str(bad_expect)]).returncode, 2)

    def test_mcp_wrapper_contract_parity(self) -> None:
        cases = [
            (str(ROOT / "examples" / "crate_pass.glb"), "webgl-mobile", 0),
            (str(ROOT / "examples" / "crate_fail.glb"), "webgl-mobile", 1),
            (str(ROOT / "examples" / "bracket_pass.stl"), "3d-print", 0),
            (str(ROOT / "examples" / "bracket_open_fail.stl"), "3d-print", 1),
            (str(self.tmp / "does_not_exist.glb"), "webgl-mobile", 2),
        ]
        for model_path, preset, expected_code in cases:
            cli_res = _run_cli(["check", model_path, "--preset", preset, "--format", "agent-json"])
            self.assertEqual(cli_res.returncode, expected_code)
            cli_report = json.loads(cli_res.stdout)

            mcp_res = server.mesh_lint_check(model_path, preset=preset)
            self.assertEqual(mcp_res.exit_code, cli_res.returncode)
            self.assertEqual(mcp_res.report, cli_report)

    @unittest.skipUnless(server.HAS_MCP, "Optional MCP SDK unavailable; stdio transport not tested.")
    def test_mcp_stdio_transport(self) -> None:
        from mcp import Client, StdioServerParameters

        async def _exercise() -> None:
            params = StdioServerParameters(command=sys.executable, args=["-B", str(ROOT / "server.py")], cwd=ROOT)
            async with Client(params) as client:
                tools = (await client.list_tools()).tools
                self.assertEqual([t.name for t in tools], ["mesh_lint_check"])
                self.assertTrue(tools[0].annotations.read_only_hint)
                self.assertFalse(tools[0].annotations.open_world_hint)

                res = await client.call_tool(
                    "mesh_lint_check",
                    {"model_path": str(ROOT / "examples" / "crate_pass.glb"), "preset": "webgl-mobile"},
                )
                self.assertFalse(res.is_error)
                expected_code, expected_report, _ = audit_model(
                    ROOT / "examples" / "crate_pass.glb", preset="webgl-mobile", agent_json=True
                )
                self.assertEqual(res.structured_content, {"exit_code": expected_code, "report": expected_report})

        asyncio.run(_exercise())

    @unittest.skipIf(server.HAS_MCP, "MCP SDK installed; missing-dependency fallback not applicable.")
    def test_mcp_missing_dependency_message(self) -> None:
        self.assertEqual(server.main(), 2)


if __name__ == "__main__":
    unittest.main()
