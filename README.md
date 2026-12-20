# MeshLint

[English](README.md) · [简体中文](README.zh-CN.md)

[![CI](https://github.com/LeeJUNhao791/mesh-lint/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/LeeJUNhao791/mesh-lint/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/LeeJUNhao791/mesh-lint?include_prereleases)](https://github.com/LeeJUNhao791/mesh-lint/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

Zero-dependency 4-dimensional linter for static `.glb` and `.stl` 3D assets — catch unit scale errors, broken topology, floating pivots, and WebGL budget overruns before publishing or handing off to AI 3D agents.

零依赖 3D 资产四维质检工具：离线筛查静态 `.glb` 与 `.stl` 模型的单位缩放错误、拓扑缺陷、悬空/偏心锚点与 WebGL 资源预算超标。

![MeshLint X-Ray 3-view diagnostic card showing bounding-box spans, boundary edges, non-manifold edge, floating pivot, and 4096px texture violation](docs/assets/meshlint-demo.svg)

![15-second offline CLI walkthrough of MeshLint catching GLB/STL failures, emitting deterministic repair hints, guarding existing --out paths, and passing clean synthetic fixtures](docs/assets/meshlint-demo.gif)

*15-second terminal replay rendered from real offline `mesh_lint` CLI runs on bundled synthetic fixtures (`crate_fail.glb`, `crate_pass.glb`, `bracket_open_fail.stl`, `bracket_pass.stl`; not real-world CAD recordings). See the [verbatim sanitized transcript](docs/assets/meshlint-demo-transcript.txt).*

## Quick Start

Requires Python 3.11+ with **zero third-party dependencies** for the core CLI and tests.

```sh
# Pass example (GLB against expected_crate.json)
python -m mesh_lint check examples/crate_pass.glb --expect examples/expected_crate.json

# Fail example with deterministic AI agent repair hints and X-Ray output bundle
python -m mesh_lint check examples/crate_fail.glb --expect examples/expected_crate.json --format agent-json --out lint-report

# STL screening (binary or ASCII; webgl_budget honestly marked not_applicable)
python -m mesh_lint check examples/bracket_pass.stl --preset 3d-print
```

## Four Audit Dimensions

| Dimension | What It Checks | `.glb` | `.stl` |
| --- | --- | --- | --- |
| `geometry_units` | World-space bounding-box X/Y/Z spans, `--expect` contract tolerances, and `1000x` mm/m mismatch detection | Supported (`m` -> `mm`) | Supported (default `mm`, or `--stl-unit m`) |
| `topology` | Welded edge-incidence screen for open boundary edges (`count == 1`), non-manifold edges (`count > 2`), and degenerate triangles | Supported | Supported |
| `pivot_grounding` | Ground-plane `min_y` offset (`grounded` / `floating` / `sunken`) and X/Z bounding-box center offset | Supported | Supported |
| `webgl_budget` | Triangle count, primitive/draw-call count, scene node count, max embedded PNG/JPEG texture dimension, and total embedded image bytes | Supported | `not_applicable` |

## Presets

| Preset | Max Triangles | Max Primitives | Max Nodes | Max Texture Dim | Max Image Bytes | XZ Center Tolerance |
| --- | --- | --- | --- | --- | --- | --- |
| `webgl-mobile` (default) | 50,000 | 16 | 64 | 2048 px | 4 MiB | ±5.0 mm |
| `ar-quicklook` | 100,000 | 32 | 128 | 2048 px | 8 MiB | ±2.0 mm |
| `3d-print` | 500,000 | 64 | 128 | 4096 px | 16 MiB | ±5.0 mm |

## Exit Codes & Output Bundle

| Exit Code | JSON `status` | Meaning |
| --- | --- | --- |
| `0` | `pass` | Input valid and every applicable dimension passed |
| `1` | `fail` | Input valid and one or more dimensions failed |
| `2` | `invalid` | Invalid CLI args, unreadable/unsupported file, invalid `--expect` JSON, or existing `--out` path (`E_OUTPUT_EXISTS`) |

- `--out <new_dir>`: Refuses to overwrite any existing file or directory (including empty directories, exiting `2` with `E_OUTPUT_EXISTS`). When `<new_dir>` does not exist and the input is valid (`0` or `1`), writes deterministic `report.json`, zero-script static `report.html`, and 3-view `report-xray.svg`.
- `--format agent-json`: Appends concise, deterministic `repair_hints` (e.g. `SCALE_MISMATCH_1000X`, `BOUNDARY_EDGES_OPEN`, `NON_MANIFOLD_EDGES`, `PIVOT_FLOATING`, `TEXTURE_DIM_EXCEEDED`) for Blender-MCP / Three.js workflows without making any LLM calls.

## Optional MCP Server & Agent Skill

The core CLI requires no external packages. To expose the read-only `mesh_lint_check(model_path, preset="webgl-mobile")` stdio tool (`read_only_hint=True`, `open_world_hint=False`):

```sh
python -m pip install -r requirements-mcp.txt
python server.py
```

See [SKILL.md](SKILL.md) for agent integration instructions and [docs/design/contract.md](docs/design/contract.md) for the full schema specification.

## Verification

See the [actual CAD export acceptance example](examples/ribbed-bracket/README.md)
for immutable OpenCascade GLB/STL inputs, axis-specific dimension contracts,
expected off-center findings, and world-transform/SVG numeric checks.

```sh
python -B -m unittest discover -s tests -t . -v
```

## Scope & Limitations

- Topology screening inspects triangle edge incidence (`1`, `2`, `>2`) after `0.0001 mm` coordinate welding; passing `topology` does not certify vertex-link manifoldness, absence of self-intersections, or physical manufacturability.
- Static `.glb` parsing rejects Draco/meshopt/quantization extensions, animations, skins, and morph targets (`exit 2`).
- GLB parsing is bounded to 64 MiB, 3,000,000 expanded positions, and 1,000,000 expanded triangles. External or unreadable image dimensions are rejected instead of being counted as zero; PNG/JPEG inspection reads headers only. See the [contract](docs/design/contract.md) for parser and topology limits.

## License

[MIT License](LICENSE) © 2026 LeeJUNhao791
