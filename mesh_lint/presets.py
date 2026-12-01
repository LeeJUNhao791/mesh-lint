"""Preset budgets and JSON expectation contract loader for MeshLint."""

from dataclasses import dataclass
import json
import math
from pathlib import Path


@dataclass(frozen=True)
class PresetConfig:
    """Thresholds for a MeshLint quality preset."""

    name: str
    description: str
    # geometry_units heuristic bounds (when --expect is omitted)
    glb_min_extent_m: float
    glb_max_extent_m: float
    stl_min_extent_mm: float
    stl_max_extent_mm: float
    default_tolerance_mm: float
    # topology
    allow_boundary_edges: bool
    allow_nonmanifold_edges: bool
    allow_degenerate_triangles: bool
    # pivot_grounding
    grounding_tolerance_mm: float
    center_xz_tolerance_mm: float
    # webgl_budget (GLB only; not_applicable for STL)
    max_triangles: int
    max_primitives: int
    max_nodes: int
    max_texture_dim: int
    max_embedded_image_bytes: int


PRESETS: dict[str, PresetConfig] = {
    "webgl-mobile": PresetConfig(
        name="webgl-mobile",
        description="Mobile WebGL / Three.js storefront & interactive product preview",
        glb_min_extent_m=0.001,
        glb_max_extent_m=50.0,
        stl_min_extent_mm=1.0,
        stl_max_extent_mm=2000.0,
        default_tolerance_mm=0.5,
        allow_boundary_edges=False,
        allow_nonmanifold_edges=False,
        allow_degenerate_triangles=False,
        grounding_tolerance_mm=1.0,
        center_xz_tolerance_mm=5.0,
        max_triangles=50_000,
        max_primitives=16,
        max_nodes=64,
        max_texture_dim=2048,
        max_embedded_image_bytes=4 * 1024 * 1024,
    ),
    "3d-print": PresetConfig(
        name="3d-print",
        description="Watertight CAD / desktop additive manufacturing screen",
        glb_min_extent_m=0.001,
        glb_max_extent_m=50.0,
        stl_min_extent_mm=1.0,
        stl_max_extent_mm=2000.0,
        default_tolerance_mm=0.2,
        allow_boundary_edges=False,
        allow_nonmanifold_edges=False,
        allow_degenerate_triangles=False,
        grounding_tolerance_mm=1.0,
        center_xz_tolerance_mm=5.0,
        max_triangles=500_000,
        max_primitives=64,
        max_nodes=128,
        max_texture_dim=4096,
        max_embedded_image_bytes=16 * 1024 * 1024,
    ),
    "ar-quicklook": PresetConfig(
        name="ar-quicklook",
        description="Mobile AR Quick Look / WebXR placement with strict grounding & texture caps",
        glb_min_extent_m=0.001,
        glb_max_extent_m=50.0,
        stl_min_extent_mm=1.0,
        stl_max_extent_mm=2000.0,
        default_tolerance_mm=0.5,
        allow_boundary_edges=False,
        allow_nonmanifold_edges=False,
        allow_degenerate_triangles=False,
        grounding_tolerance_mm=1.0,
        center_xz_tolerance_mm=2.0,
        max_triangles=100_000,
        max_primitives=32,
        max_nodes=128,
        max_texture_dim=2048,
        max_embedded_image_bytes=8 * 1024 * 1024,
    ),
}


def _finite_nonnegative(value: object, field: str) -> float:
    if type(value) not in (int, float):
        raise ValueError(f"{field} must be a finite, nonnegative JSON number.")
    try:
        num = float(value)
    except OverflowError as exc:
        raise ValueError(f"{field} must be a finite, nonnegative JSON number.") from exc
    if num < 0.0 or not math.isfinite(num):
        raise ValueError(f"{field} must be a finite, nonnegative JSON number.")
    return num


def load_expectation(path: Path, default_tolerance_mm: float = 0.5) -> tuple[dict[str, float], float]:
    """Load expected_mm {x, y, z} and optional tolerance_mm from UTF-8 JSON."""
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Expectation file must be UTF-8 JSON.") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid expectation JSON: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError("Expectation JSON root must be an object.")
    unknown = [k for k in data if k not in ("expected_mm", "tolerance_mm")]
    if unknown:
        raise ValueError(f"Unknown field(s) in expectation JSON: {', '.join(unknown)}.")

    expected = data.get("expected_mm")
    if not isinstance(expected, dict):
        raise ValueError("expected_mm must be an object with x, y, and z fields.")
    unknown_axes = [k for k in expected if k not in ("x", "y", "z")]
    if unknown_axes:
        raise ValueError(f"Unknown axis field(s) in expected_mm: {', '.join(unknown_axes)}.")

    expected_mm = {axis: _finite_nonnegative(expected.get(axis), f"expected_mm.{axis}") for axis in ("x", "y", "z")}
    tolerance_mm = _finite_nonnegative(data.get("tolerance_mm", default_tolerance_mm), "tolerance_mm")
    return expected_mm, tolerance_mm
