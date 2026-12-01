---
name: mesh-lint
description: Zero-dependency 4-dimensional quality linter for static GLB 2.0 and STL 3D assets (geometry/units, topology edge-incidence, pivot grounding, and WebGL budgets). Use before publishing, handing off, or repairing AI-generated or CAD-exported 3D models.
license: MIT
---

# MeshLint

Run MeshLint via CLI (Python 3.11+ standard library only) or the read-only `mesh_lint_check` MCP tool (`server.py`):

```sh
python -m mesh_lint check path/to/model.glb --preset webgl-mobile --format agent-json
```

## Options

- `--preset webgl-mobile|3d-print|ar-quicklook`: Select target quality thresholds (default: `webgl-mobile`).
- `--expect path/to/expected.json`: Validate bounding-box extents in millimeters against `expected_mm` (`{x, y, z}`) and optional `tolerance_mm`.
- `--out new_dir`: Write `report.json`, static zero-script `report.html`, and `report-xray.svg` into a brand-new directory. Refuses any existing file or directory (`E_OUTPUT_EXISTS`, exit `2`).
- `--format json|agent-json`: Use `agent-json` to include deterministic `repair_hints` for Blender-MCP, Three.js, or CAD repair loops without calling an LLM.
- `--stl-unit mm|m`: Optional explicit unit for `.stl` inputs (default: `mm`; invalid for `.glb`).

## Interpreting Results

1. **Exit codes**:
   - `0` (`pass`): All applicable dimensions pass.
   - `1` (`fail`): Input is valid, and one or more dimensions failed.
   - `2` (`invalid`): Invalid CLI args, malformed/unsupported model or contract, or existing `--out` directory (`E_OUTPUT_EXISTS`).
2. **4 Dimensions**:
   - `geometry_units`: Bounding-box spans and `1000x` mm/m scale mismatch detection.
   - `topology`: Watertight/manifold edge-incidence screening (`boundary_edges == 0`, `nonmanifold_edges == 0`, `degenerate_triangles == 0`).
   - `pivot_grounding`: `min_y` ground-plane offset (`floating` / `sunken` / `grounded`) and X/Z bounding-box center offset.
   - `webgl_budget`: Triangle, primitive/draw-call, node, max texture dimension, and embedded image byte budgets for `.glb` (`not_applicable` for `.stl`).
3. **Repair workflow**: When using `--format agent-json` or `mesh_lint_check`, apply each entry in `repair_hints` sequentially in your 3D tool (e.g., scale `0.001`, translate `-min_y`, merge vertices/cap holes, resize textures) and re-run MeshLint until exit code `0`.
