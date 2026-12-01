# MeshLint Contract & Design Specification

This document defines the deterministic audit contract for `mesh-lint` (`v0.1.0-preview.2`).

## 1. Supported Inputs

- **GLB 2.0 (`.glb`)**: Static glTF 2.0 binary with an embedded `JSON` chunk and a single embedded `BIN\0` buffer.
  - Traverses active scene nodes, applying `matrix` or `translation`/`rotation`/`scale` transforms into world coordinates (meters, Y-up).
  - Supports `TRIANGLES` (`mode=4`), `TRIANGLE_STRIP` (`mode=5`), and `TRIANGLE_FAN` (`mode=6`), indexed (`uint8`/`uint16`/`uint32`) and non-indexed `float32 VEC3` positions, including interleaved `byteStride` and `sparse` accessors.
  - Extracts embedded PNG (`IHDR`) and JPEG (`SOF0`–`SOF15`) image dimensions and byte lengths from `bufferView` and base64 `data:` URIs.
  - Rejects Draco/meshopt/quantization extensions, animations, skins, and morph targets with exit code `2`. Instancing/compression payloads on nodes, primitives, and buffer views are rejected even if an exporter omits `extensionsUsed`; active node skin references are rejected even when the skin table is missing.
  - Accepts absent `asset.minVersion` or `"2.0"`; other values are outside this static 2.0 profile and return `2`.
  - Uses a 64 MiB file limit, at most 3,000,000 elements per geometry accessor, 3,000,000 expanded positions across scene instances, and 1,000,000 expanded triangles. These parser limits return `2`; they are separate from preset budget failures (`1`).
  - Requires finite numeric transforms, unit quaternions (relative tolerance `1e-5`), affine matrices, and mutually exclusive matrix/TRS properties. Geometry accessors must respect component alignment and buffer bounds.
  - Rejects missing images, external image URIs, and embedded images whose PNG/JPEG dimensions cannot be read. It never fetches external resources. Header inspection does not certify that an image fully decodes.
  - This supported-profile parser is not a complete glTF schema validator. Arithmetic that exceeds finite bounds/topology calculations returns `2`.
- **STL (`.stl`)**: Binary STL and strict ASCII STL up to 64 MiB / 1,000,000 facets.
  - Defaults to `mm` unless `--stl-unit m` is explicitly supplied.

## 2. Four Audit Dimensions

### `geometry_units`
- Computes axis-aligned bounding box extents in millimeters (`dimensions_mm`) and meters (`dimensions_m`).
- **With `--expect <expected.json>`**: Compares `dimensions_mm` against `expected_mm.{x,y,z}` within `tolerance_mm` (defaults to preset `default_tolerance_mm`). Detects `~1000x` / `~0.001x` mm-vs-meters export errors and axis permutations.
- **Without `--expect`**: Applies heuristic unit-mismatch bounds (`0.001 m .. 50.0 m` for GLB; `1.0 mm .. 2000.0 mm` for STL).

### `topology`
- Welds vertex positions quantized to `0.0001 mm` (`round(v, 4)`) so flat-shaded GLB meshes with split UV/normal corners do not produce false boundary edges.
  This is grid quantization, not a Euclidean distance tolerance: nearby coordinates across rounding-cell boundaries remain separate.
- Screens undirected edge incidence across non-degenerate triangles:
  - `boundary_edges`: edge shared by `1` triangle
  - `nonmanifold_edges`: edge shared by `> 2` triangles
  - `degenerate_triangles`: repeated welded vertices or near-zero cross-product area
- Passing requires `boundary_edges == 0`, `nonmanifold_edges == 0`, and `degenerate_triangles == 0`.
- **Scope limit**: Edge-incidence screening does not test vertex-link manifoldness, self-intersections, shell overlap, or physical manufacturability.
  `duplicate_triangles` counts repeated welded face groups as a diagnostic; it is not an additional failure condition. Two coincident triangles can therefore pass this limited incidence screen. `watertight_candidate` is not a watertightness certificate.

### `pivot_grounding`
- Measures `min_y_mm` against the `y = 0` ground plane (`grounding_tolerance_mm = 1.0 mm`):
  - `grounded`: `|min_y_mm| <= 1.0`
  - `floating`: `min_y_mm > 1.0`
  - `sunken`: `min_y_mm < -1.0`
- Measures bounding-box X/Z center offset `(center_x_mm, center_z_mm)` against preset `center_xz_tolerance_mm` (`5.0 mm` for `webgl-mobile` and `3d-print`; `2.0 mm` for `ar-quicklook`).

### `webgl_budget`
- **GLB**: Checks `triangles`, `primitives` (draw calls), `nodes` (traversed scene nodes), `max_texture_dim` (px), and `embedded_image_bytes` against the selected preset:

| Preset | Max Triangles | Max Primitives | Max Nodes | Max Texture Dim | Max Embedded Image Bytes |
| --- | --- | --- | --- | --- | --- |
| `webgl-mobile` | 50,000 | 16 | 64 | 2048 px | 4 MiB |
| `ar-quicklook` | 100,000 | 32 | 128 | 2048 px | 8 MiB |
| `3d-print` | 500,000 | 64 | 128 | 4096 px | 16 MiB |

- **STL**: Honestly reports `status: "not_applicable"` (`applicable: false`), because STL has no scene graph, draw calls, or embedded textures.

## 3. Exit Codes & Output Collision Policy

| Exit Code | `status` | Meaning |
| --- | --- | --- |
| `0` | `pass` | Input valid and all applicable dimensions pass |
| `1` | `fail` | Input valid and one or more dimensions fail |
| `2` | `invalid` | Invalid arguments, unreadable/unsupported input, invalid `--expect`, or `--out` already exists (`E_OUTPUT_EXISTS`) |

When `--out <new_dir>` is specified, MeshLint refuses any existing file, symlink, or directory (including empty directories) with exit code `2` and `error_code: "E_OUTPUT_EXISTS"`. On exit `0` or `1`, it writes deterministic `report.json`, zero-script static `report.html`, and 3-view `report-xray.svg`.
