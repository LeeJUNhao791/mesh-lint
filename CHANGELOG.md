# Changelog

## Unreleased

## [v0.1.0] - 2026-12-29

- Promoted **MeshLint** (`mesh-lint`) from `v0.1.0-preview.2` to stable `v0.1.0` (`__version__` / `TOOL_VERSION` = `"0.1.0"`), preserving all static GLB/STL parser and topology boundaries.
- Added CLI `--version` flag (`python -m mesh_lint --version` prints `mesh-lint 0.1.0`) with regression coverage in `tests/test_mesh_lint.py`.
- Consolidated post-preview improvements: 15-second offline CLI demo GIF (`docs/assets/meshlint-demo.gif`), sanitized transcript (`docs/assets/meshlint-demo-transcript.txt`), and community guidelines (`CODE_OF_CONDUCT.md`, `CONTRIBUTING.md`, `SECURITY.md`, GitHub templates; #3).
- Updated `README.md` and `README.zh-CN.md` Release badges to `/releases/latest`, updated `docs/design/contract.md` to `v0.1.0`, and aligned both bilingual READMEs to exact equal-line parity.

## [v0.1.0-preview.2] - 2026-12-01

- Add immutable OpenCascade RB-001 Rev A ribbed bracket `.glb` and `.stl` acceptance fixtures (`examples/ribbed-bracket/`), axis-specific dimension contracts (`expected-glb.json`, `expected-stl.json`), provenance/reproduction docs, and verification links in `README.md` and `README.zh-CN.md` (#1).
- Add `tests/test_cad_exports.py` verifying fixture SHA-256 hashes, CLI exit codes/JSON parity, world-space dimensions, edge-incidence topology, grounding/off-center `PIVOT_OFF_CENTER_XZ` findings, nested world-transform control (`PIVOT_FLOATING`), and `report-xray.svg` / `report.html` numeric bounds and labels (#1).
- Reject unsupported `asset.minVersion` values and active node skin references even when skin data is absent, instead of reporting static geometry as a pass (#2).
- Reject instancing and compressed-geometry extension payloads on nodes, primitives, and buffer views even when `extensionsUsed` is missing or incomplete (#2).
- Add CLI regressions (`tests/test_boundaries.py`) for these false-pass cases; preserve supported static GLB/STL behavior, document the profile boundary in `docs/design/contract.md`, and bump version to `0.1.0-preview.2` (#2).

## [v0.1.0-preview.1] - 2026-12-01

- Initial preview release of **MeshLint** (`mesh-lint`), a zero-dependency Python 3.11+ 4-dimensional linter for static `.glb` (glTF 2.0) and binary/ASCII `.stl` models.
- Implement pure-Python binary `.glb` parser (scene node transforms, indexed/non-indexed primitives, embedded PNG/JPEG header dimensions) and binary/ASCII `.stl` parser.
- Implement 4-dimension audit (`geometry_units`, `topology`, `pivot_grounding`, `webgl_budget`) with `webgl-mobile`, `3d-print`, and `ar-quicklook` presets, `--expect` dimension contract checking, and `1000x` mm/m mismatch detection.
- Add `--out <new_dir>` strict non-overwriting bundle output (`E_OUTPUT_EXISTS` exit `2` on existing files/directories including empty directories) generating `report.json`, zero-script static `report.html`, and 3-view `report-xray.svg`.
- Add `--format agent-json` deterministic `repair_hints` for AI 3D agents (no LLM calls).
- Add optional read-only stdio MCP server (`server.py`, `requirements-mcp.txt` with `mcp==2.3.0`) and `SKILL.md`.
- Add bilingual `README.md` / `README.zh-CN.md`, design contract, synthetic examples, CI workflows, and full `unittest` suite.
