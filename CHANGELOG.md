# Changelog

## [v0.1.0-preview.2] - Unreleased

- Reject unsupported `asset.minVersion` values and active node skin references even when skin data is absent, instead of reporting static geometry as a pass.
- Reject instancing and compressed-geometry extension payloads on nodes, primitives, and buffer views even when `extensionsUsed` is missing or incomplete.
- Add CLI regressions for these false-pass cases; preserve supported static GLB/STL behavior and document the profile boundary.

## [v0.1.0-preview.1] - 2026-12-01

- Initial preview release of **MeshLint** (`mesh-lint`), a zero-dependency Python 3.11+ 4-dimensional linter for static `.glb` (glTF 2.0) and binary/ASCII `.stl` models.
- Implement pure-Python binary `.glb` parser (scene node transforms, indexed/non-indexed primitives, embedded PNG/JPEG header dimensions) and binary/ASCII `.stl` parser.
- Implement 4-dimension audit (`geometry_units`, `topology`, `pivot_grounding`, `webgl_budget`) with `webgl-mobile`, `3d-print`, and `ar-quicklook` presets, `--expect` dimension contract checking, and `1000x` mm/m mismatch detection.
- Add `--out <new_dir>` strict non-overwriting bundle output (`E_OUTPUT_EXISTS` exit `2` on existing files/directories including empty directories) generating `report.json`, zero-script static `report.html`, and 3-view `report-xray.svg`.
- Add `--format agent-json` deterministic `repair_hints` for AI 3D agents (no LLM calls).
- Add optional read-only stdio MCP server (`server.py`, `requirements-mcp.txt` with `mcp==2.3.0`) and `SKILL.md`.
- Add bilingual `README.md` / `README.zh-CN.md`, design contract, synthetic examples, CI workflows, and full `unittest` suite.
