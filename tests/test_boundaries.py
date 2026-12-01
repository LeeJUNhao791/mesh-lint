"""Post-release static-profile boundary regression tests."""

import copy
import json
import struct
import tempfile
import unittest
from pathlib import Path

from mesh_lint.linter import audit_model
from tests.test_acceptance import pack_glb
from tests.test_mesh_lint import ROOT, _run_cli


class StaticProfileBoundaryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "model.glb"
        raw = (ROOT / "examples/crate_pass.glb").read_bytes()
        size = struct.unpack_from("<I", raw, 12)[0]
        self.model = json.loads(raw[20:20 + size])
        self.binary = raw[28 + size:]

    def assert_invalid_cli(self, message):
        self.path.write_bytes(pack_glb(self.model, self.binary))
        result = _run_cli(["check", str(self.path)])
        self.assertEqual(result.returncode, 2, result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "invalid")
        self.assertEqual(report["error_code"], "E_INVALID_INPUT")
        self.assertIn(message, report["error"])
        self.assertNotIn("Traceback", result.stderr)

    def test_unsupported_minimum_version_is_not_a_pass(self):
        self.model["asset"]["minVersion"] = "2.1"
        self.assert_invalid_cli("minVersion")

    def test_skin_reference_is_rejected_even_without_skin_table(self):
        self.model["nodes"][0]["skin"] = 0
        self.assert_invalid_cli("skin")

    def test_undeclared_geometry_extensions_are_not_ignored(self):
        original = copy.deepcopy(self.model)
        for target, extension in (
            ("nodes", "EXT_mesh_gpu_instancing"),
            ("primitives", "KHR_draco_mesh_compression"),
            ("bufferViews", "EXT_meshopt_compression"),
            ("bufferViews", "KHR_meshopt_compression"),
        ):
            with self.subTest(extension=extension):
                self.model = copy.deepcopy(original)
                obj = (self.model["meshes"][0]["primitives"][0] if target == "primitives"
                       else self.model[target][0])
                obj["extensions"] = {extension: {}}
                self.assert_invalid_cli(extension)

    def test_supported_minimum_version_and_optional_material_extension(self):
        self.model["asset"]["minVersion"] = "2.0"
        self.model["extensionsUsed"] = ["KHR_materials_unlit"]
        self.model["materials"] = [{"extensions": {"KHR_materials_unlit": {}}}]
        self.path.write_bytes(pack_glb(self.model, self.binary))
        code, report, _ = audit_model(self.path)
        self.assertEqual(code, 0, report)


if __name__ == "__main__":
    unittest.main()
