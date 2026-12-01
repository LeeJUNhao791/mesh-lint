"""Acceptance of immutable OpenCascade exports, not synthetic box fixtures."""

import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET

from tests.test_acceptance import pack_glb
from tests.test_mesh_lint import ROOT, _run_cli


FIXTURE = ROOT / "examples" / "ribbed-bracket"
HASHES = {
    "glb": "f03e4ea258ee833b745003156564cd8f1314cef8c6813b56cb6271c1506580cb",
    "stl": "4e30e8254f6655a63cc0763a2304792a29007fc9feac5bd5f5838f0b8a7751f6",
}


def transformed_glb():
    """Keep CAD mesh bytes; add parent translation and child X scale control."""
    raw = (FIXTURE / "ribbed_bracket.glb").read_bytes()
    size = struct.unpack_from("<I", raw, 12)[0]
    model = json.loads(raw[20:20 + size])
    model["nodes"][0]["scale"] = [2, 1, 1]
    model["nodes"].append({"children": [0], "translation": [-0.057, 0.01, 0.0145]})
    model["scenes"][0]["nodes"] = [1]
    return pack_glb(model, raw[28 + size:])


class CadExportTests(unittest.TestCase):
    def test_public_export_hashes(self):
        for extension, expected in HASHES.items():
            with self.subTest(extension=extension):
                raw = (FIXTURE / f"ribbed_bracket.{extension}").read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), expected)

    def test_original_exports_and_world_transform(self):
        with tempfile.TemporaryDirectory() as directory:
            temporary = Path(directory)
            transformed = temporary / "transformed.glb"
            transformed.write_bytes(transformed_glb())
            contract = temporary / "expected-transformed.json"
            contract.write_text(json.dumps({"expected_mm": {"x": 114, "y": 35, "z": 29},
                                            "tolerance_mm": 0.15}), encoding="utf-8")
            cases = (
                ("glb", FIXTURE / "ribbed_bracket.glb", FIXTURE / "expected-glb.json",
                 [0, 0, -29], [57, 35, 0], "grounded", [28.5, -14.5], "PIVOT_OFF_CENTER_XZ"),
                ("stl", FIXTURE / "ribbed_bracket.stl", FIXTURE / "expected-stl.json",
                 [0, 0, 0], [57, 29, 35], "grounded", [28.5, 17.5], "PIVOT_OFF_CENTER_XZ"),
                ("transformed", transformed, contract,
                 [-57, 10, -14.5], [57, 45, 14.5], "floating", [0, 0], "PIVOT_FLOATING"),
            )
            for name, model, expectation, low, high, grounding, center, hint in cases:
                with self.subTest(case=name):
                    output = temporary / name
                    args = ["check", str(model), "--expect", str(expectation),
                            "--format", "agent-json", "--out", str(output)]
                    if name == "stl":
                        args += ["--preset", "3d-print", "--stl-unit", "mm"]
                    result = _run_cli(args)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    report = json.loads(result.stdout)
                    self.assertEqual(report, json.loads((output / "report.json").read_text(encoding="utf-8")))
                    self.assertEqual(report["status"], "fail")
                    self.assertEqual(report["summary"]["triangle_count"], 1044)
                    dims = report["dimensions"]
                    self.assertEqual(dims["geometry_units"]["status"], "pass")
                    for key, values in (("bbox_min_mm", low), ("bbox_max_mm", high)):
                        for actual, expected in zip(dims["geometry_units"][key], values):
                            self.assertAlmostEqual(actual, expected, places=4)
                    self.assertEqual(dims["topology"]["status"], "pass")
                    for key in ("boundary_edges", "nonmanifold_edges", "degenerate_triangles"):
                        self.assertEqual(dims["topology"][key], 0)
                    pivot = dims["pivot_grounding"]
                    self.assertEqual(pivot["grounding_state"], grounding)
                    for key, value in zip(("center_x_mm", "center_z_mm"), center):
                        self.assertAlmostEqual(pivot[key], value, places=4)
                    self.assertEqual([h["code"] for h in report["repair_hints"]], [hint])
                    self.assertEqual(dims["webgl_budget"]["status"], "not_applicable" if name == "stl" else "pass")
                    svg = ET.parse(output / "report-xray.svg")
                    labels = [e.text for e in svg.iter() if e.tag.endswith("}text")]
                    spans = [hi - lo for lo, hi in zip(low, high)]
                    self.assertIn(" × ".join(f"{v:g}" for v in spans) + " mm", labels)
                    self.assertIn(f"min_y: {low[1]:g} mm ({grounding})", labels)
                    for axis, lo, hi in zip("XYZ", low, high):
                        self.assertEqual(labels.count(f"{axis}: {lo:g} .. {hi:g} mm"), 2)
                    self.assertIn("Boundary 0 · Non-man 0", labels)
                    self.assertIn('report-xray.svg', (output / "report.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
