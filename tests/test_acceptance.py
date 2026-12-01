"""Adversarial regression and supported-profile acceptance tests."""

import json
import math
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from examples.generate_examples import build_binary_stl_bytes, build_glb_bytes, box_mesh_triangles
from mesh_lint.linter import audit_model
from mesh_lint.parsers import MeshParseError, _read_accessor, parse_glb
from tests.test_mesh_lint import _run_cli


def pack_glb(model, binary):
    payload = json.dumps(model, separators=(",", ":")).encode()
    payload += b" " * (-len(payload) % 4)
    binary += b"\0" * (-len(binary) % 4)
    return (struct.pack("<4sII", b"glTF", 2, 28 + len(payload) + len(binary))
            + struct.pack("<I4s", len(payload), b"JSON") + payload
            + struct.pack("<I4s", len(binary), b"BIN\0") + binary)


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "model.glb"
        raw = build_glb_bytes(box_mesh_triangles(0, 0, 0, .2, .1, .3))
        json_size = struct.unpack_from("<I", raw, 12)[0]
        self.model = json.loads(raw[20:20 + json_size])
        self.binary = raw[28 + json_size:]

    def write(self):
        self.path.write_bytes(pack_glb(self.model, self.binary))
        return self.path

    def assert_invalid(self):
        code, report, _ = audit_model(self.write())
        self.assertEqual(code, 2, report)
        self.assertEqual(report["error_code"], "E_INVALID_INPUT")

    def test_rejects_conflicting_or_invalid_transforms(self):
        identity = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
        for transform in (
            {"matrix": identity, "translation": [0, 0, 0]},
            {"matrix": identity[:3] + [1] + identity[4:]},
            {"rotation": [0, 0, 0, 0]},
            {"translation": ["0", 0, 0]},
        ):
            with self.subTest(transform=transform):
                self.model["nodes"][0] = {"mesh": 0, **transform}
                self.assert_invalid()

    def test_nested_trs_matrix_and_instances_use_world_bounds(self):
        self.model["nodes"] = [
            {"translation": [1, 0, 0], "rotation": [0, 0, math.sqrt(.5), math.sqrt(.5)], "children": [1]},
            {"mesh": 0, "scale": [2, 1, 1], "translation": [0, 1, 0]},
            {"mesh": 0, "matrix": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 3, 0, 0, 1]},
        ]
        self.model["scenes"][0]["nodes"] = [0, 2]
        code, report, _ = audit_model(self.write())
        self.assertEqual(code, 1)
        geometry = report["dimensions"]["geometry_units"]
        for actual, expected in zip(geometry["bbox_min_mm"], [-100, -200, -150]):
            self.assertAlmostEqual(actual, expected, places=4)
        for actual, expected in zip(geometry["bbox_max_mm"], [3100, 200, 150]):
            self.assertAlmostEqual(actual, expected, places=4)
        self.assertEqual(report["summary"]["triangle_count"], 24)
        self.assertEqual(report["summary"]["primitive_count"], 2)
        self.assertEqual(report["summary"]["node_count"], 3)

    def test_accessor_bounds_and_indices_are_rejected(self):
        for field, value in (("byteOffset", -1), ("count", True), ("count", 100000)):
            with self.subTest(field=field):
                accessor = self.model["accessors"][0]
                previous = accessor.get(field)
                accessor[field] = value
                self.assert_invalid()
                if previous is None:
                    accessor.pop(field)
                else:
                    accessor[field] = previous
        offset = self.model["bufferViews"][1]["byteOffset"]
        self.binary = self.binary[:offset] + struct.pack("<I", 36) + self.binary[offset + 4:]
        self.assert_invalid()

    def test_rejects_misaligned_accessor(self):
        self.model["accessors"][1]["count"] = 3
        self.model["accessors"][1]["byteOffset"] = 1
        offset = self.model["bufferViews"][1]["byteOffset"]
        self.binary = self.binary[:offset] + bytes(len(self.binary) - offset)
        self.assert_invalid()

    def test_sparse_count_is_bounded_before_expansion(self):
        for position, kind, component in ((True, "VEC3", 5126), (False, "SCALAR", 5125)):
            with self.subTest(position=position):
                model = {"accessors": [{"type": kind, "componentType": component, "count": 2**32}]}
                with self.assertRaises(MeshParseError):
                    _read_accessor(model, memoryview(b""), 0, position=position)

    def test_glb_file_read_is_bounded(self):
        self.write()
        with patch("mesh_lint.parsers.MAX_GLB_BYTES", 100, create=True):
            with self.assertRaises(MeshParseError):
                parse_glb(self.path)

    def test_instanced_triangle_expansion_is_bounded(self):
        self.model["nodes"].append({"mesh": 0})
        self.model["scenes"][0]["nodes"].append(1)
        with patch("mesh_lint.parsers.MAX_GLB_FACES", 12, create=True):
            self.assert_invalid()

    def test_repeated_position_expansion_is_bounded(self):
        self.model["nodes"].append({"mesh": 0})
        self.model["scenes"][0]["nodes"].append(1)
        with patch("mesh_lint.parsers.MAX_GLB_VERTICES", 36, create=True):
            self.assert_invalid()

    def test_unmeasurable_images_do_not_pass_budget(self):
        for image in ({"uri": "outside.png"}, {"uri": "data:image/png;base64,YmFk"}, {}):
            with self.subTest(image=image):
                self.model["images"] = [image]
                self.assert_invalid()

    def test_deep_json_returns_cli_invalid_without_traceback(self):
        raw = b'{"extras":' + b'[' * 1100 + b'0' + b']' * 1100 + b'}'
        raw += b' ' * (-len(raw) % 4)
        self.path.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 20 + len(raw), len(raw), b"JSON") + raw)
        result = _run_cli(["check", str(self.path)])
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "invalid")
        self.assertNotIn("Traceback", result.stderr)

    def test_large_expectation_integer_returns_invalid_contract(self):
        expect = self.path.with_suffix(".json")
        expect.write_text('{"expected_mm":{"x":' + '9' * 400 + ',"y":1,"z":1}}')
        result = _run_cli(["check", str(self.write()), "--expect", str(expect)])
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout)["error_code"], "E_INVALID_CONTRACT")

    def test_extreme_finite_coordinates_return_structured_invalid(self):
        self.model["nodes"][0]["scale"] = [1e306, 1e306, 1e306]
        result = _run_cli(["check", str(self.write())])
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "invalid")

    def test_sparse_positions_and_interleaved_positions(self):
        points = [(0, 0, 0), (.1, 0, 0), (0, .1, 0)]
        self.binary = bytes([0, 1, 2, 0]) + b"".join(struct.pack("<3f", *p) for p in points)
        self.model["buffers"][0]["byteLength"] = len(self.binary)
        self.model["bufferViews"] = [
            {"buffer": 0, "byteLength": 3},
            {"buffer": 0, "byteOffset": 4, "byteLength": 36},
        ]
        self.model["accessors"] = [{"componentType": 5126, "type": "VEC3", "count": 3,
                                    "sparse": {"count": 3, "indices": {"bufferView": 0, "componentType": 5121},
                                               "values": {"bufferView": 1}}}]
        self.model["meshes"][0]["primitives"] = [{"attributes": {"POSITION": 0}}]
        sparse = parse_glb(self.write())
        self.assertEqual(sparse.triangle_count, 1)
        self.assertAlmostEqual(sparse.triangles_mm[0][1][0], 100, places=4)
        self.binary = b"".join(struct.pack("<4f", *p, 999) for p in points)
        self.model["buffers"][0]["byteLength"] = len(self.binary)
        self.model["bufferViews"] = [{"buffer": 0, "byteLength": 48, "byteStride": 16}]
        self.model["accessors"] = [{"componentType": 5126, "type": "VEC3", "count": 3, "bufferView": 0}]
        self.assertEqual(parse_glb(self.write()).triangles_mm, sparse.triangles_mm)

    def test_triangle_strip_and_fan_with_unsigned_index_types(self):
        self.model["accessors"][0]["count"] = 4
        self.model["accessors"][1]["count"] = 4
        offset = self.model["bufferViews"][1]["byteOffset"]
        for component, fmt in ((5121, "B"), (5123, "H"), (5125, "I")):
            for mode in (5, 6):
                with self.subTest(component=component, mode=mode):
                    self.model["accessors"][1]["componentType"] = component
                    self.model["meshes"][0]["primitives"][0]["mode"] = mode
                    self.binary = self.binary[:offset] + struct.pack("<4" + fmt, 0, 1, 2, 3)
                    self.model["bufferViews"][1]["byteLength"] = len(self.binary) - offset
                    self.model["buffers"][0]["byteLength"] = len(self.binary)
                    mesh = parse_glb(self.write())
                    self.assertEqual(mesh.triangle_count, 2)
                    first, second = mesh.triangles_mm
                    self.assertEqual(second[:2], (first[2], first[1]) if mode == 5 else (first[0], first[2]))

    def test_welding_is_quantized_and_duplicate_screen_has_documented_limits(self):
        first = ((.000049, 0, 0), (1, 0, 0), (0, 1, 0))
        path = self.path.with_suffix(".stl")
        for x, vertices, boundaries, duplicates in ((.00004, 3, 0, 1), (.000051, 4, 4, 0)):
            with self.subTest(x=x):
                path.write_bytes(build_binary_stl_bytes([first, ((x, 0, 0), first[2], first[1])]))
                _, report, _ = audit_model(path)
                topology = report["dimensions"]["topology"]
                self.assertEqual(topology["unique_vertices"], vertices)
                self.assertEqual(topology["boundary_edges"], boundaries)
                self.assertEqual(topology["duplicate_triangles"], duplicates)
                self.assertIn("Edge-incidence screen only", topology["note"])

    def test_invalid_input_creates_no_output_bundle(self):
        output = self.path.parent / "unused-output"
        self.path.write_bytes(b"broken")
        result = _run_cli(["check", str(self.path), "--out", str(output)])
        self.assertEqual(result.returncode, 2)
        self.assertFalse(output.exists())

    def test_dangling_output_symlink_is_preserved(self):
        output = self.path.parent / "existing-link"
        try:
            output.symlink_to(self.path.parent / "missing-target", target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"Symlink creation unavailable: {exc}")
        result = _run_cli(["check", str(self.write()), "--out", str(output)])
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["error_code"], "E_OUTPUT_EXISTS")
        self.assertTrue(output.is_symlink())


if __name__ == "__main__":
    unittest.main()
