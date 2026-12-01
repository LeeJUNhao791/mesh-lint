"""Projection-specific ground-plane marker regressions."""

from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

from mesh_lint.linter import audit_model
from mesh_lint.render import render_xray_svg


class GroundProjectionTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "crate_pass.glb"
        _, self.report, self.diagnostics = audit_model(path)

    def marker(self, projection):
        root = ET.fromstring(render_xray_svg(self.report, self.diagnostics))
        ns = {"svg": "http://www.w3.org/2000/svg"}
        panel = root.find(f'.//svg:g[@data-projection="{projection}"]', ns)
        return panel.find('svg:line[@stroke="#22c55e"][@stroke-dasharray="6 4"]', ns)

    def test_grounded_crate_xy_horizontal_yz_vertical_at_y_zero(self):
        xy = self.marker("XY · Front")
        yz = self.marker("YZ · Side")
        self.assertIsNotNone(xy)
        self.assertIsNotNone(yz)
        self.assertEqual(xy.get("y1"), xy.get("y2"))
        self.assertNotEqual(xy.get("x1"), xy.get("x2"))
        self.assertEqual(yz.get("x1"), yz.get("x2"))
        self.assertAlmostEqual(float(yz.get("x1")), 40.0)
        self.assertEqual((float(yz.get("y1")), float(yz.get("y2"))), (46.0, 316.0))

    def test_yz_ground_visibility_uses_y_range_not_z_range(self):
        geometry = self.report["dimensions"]["geometry_units"]
        geometry["bbox_min_mm"] = [0, 10, -1]
        geometry["bbox_max_mm"] = [1, 20, 1]
        self.assertIsNone(self.marker("YZ · Side"))

    def test_yz_ground_visible_when_z_zero_is_outside_frame(self):
        geometry = self.report["dimensions"]["geometry_units"]
        geometry["bbox_min_mm"] = [0, 0, 100]
        geometry["bbox_max_mm"] = [1, 10, 110]
        self.assertIsNotNone(self.marker("YZ · Side"))


if __name__ == "__main__":
    unittest.main()
