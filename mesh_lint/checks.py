"""Four-dimensional mesh quality checks and deterministic agent repair hints."""

from itertools import permutations
import math
from typing import Any

from .parsers import MeshParseError, ParsedMesh
from .presets import PresetConfig


DIAGNOSTIC_LIMIT = 40
SVG_WIREFRAME_EDGE_LIMIT = 400


def _clean_zero(value: float) -> float:
    return 0.0 if value == 0.0 else value


def _round_num(value: float, digits: int = 6) -> float:
    rounded = round(value, digits)
    return 0.0 if rounded == 0.0 else rounded


def _check_geometry_units(
    mesh: ParsedMesh,
    preset: PresetConfig,
    bbox_min_mm: list[float],
    bbox_max_mm: list[float],
    expected_mm: dict[str, float] | None,
    tolerance_mm: float | None,
) -> dict[str, Any]:
    dims_mm = {
        axis: _clean_zero(bbox_max_mm[i] - bbox_min_mm[i])
        for i, axis in enumerate(("x", "y", "z"))
    }
    dims_m = {axis: _clean_zero(val / 1000.0) for axis, val in dims_mm.items()}
    result: dict[str, Any] = {
        "status": "pass",
        "source_unit": mesh.source_unit,
        "bbox_min_mm": [_clean_zero(v) for v in bbox_min_mm],
        "bbox_max_mm": [_clean_zero(v) for v in bbox_max_mm],
        "dimensions_mm": dims_mm,
        "dimensions_m": dims_m,
        "unit_scale_mismatch": False,
        "detected_scale_factor": None,
    }

    if expected_mm is not None:
        tol = preset.default_tolerance_mm if tolerance_mm is None else tolerance_mm
        deviation_mm = {axis: _clean_zero(dims_mm[axis] - expected_mm[axis]) for axis in ("x", "y", "z")}
        out_axes = [axis for axis in ("x", "y", "z") if abs(deviation_mm[axis]) > tol]
        result.update(
            mode="expectation_contract",
            expected_mm=expected_mm,
            tolerance_mm=tol,
            deviation_mm=deviation_mm,
            out_of_tolerance_axes=out_axes,
        )
        if out_axes:
            result["status"] = "fail"
            for factor in (1000.0, 0.001):
                if all(
                    expected_mm[a] > 0.0
                    and math.isclose(dims_mm[a] / expected_mm[a], factor, rel_tol=0.0, abs_tol=factor * 0.01)
                    for a in ("x", "y", "z")
                ):
                    result["unit_scale_mismatch"] = True
                    result["detected_scale_factor"] = factor
                    result["diagnosis"] = (
                        f"All axes differ by ~{factor:g}x from expected_mm (likely mm vs meters export mismatch)."
                    )
                    break
            if not result["unit_scale_mismatch"]:
                for order in permutations(("x", "y", "z")):
                    if all(abs(dims_mm[src] - expected_mm[dst]) <= tol for src, dst in zip(("x", "y", "z"), order)):
                        result["axis_permutation"] = dict(zip(("x", "y", "z"), order))
                        result["diagnosis"] = "Dimensions match expected_mm under an axis permutation."
                        break
                else:
                    result["diagnosis"] = f"Axis span(s) {', '.join(out_axes)} exceed +/-{tol:g} mm tolerance."
        return result

    result["mode"] = "heuristic"
    if mesh.file_format == "glb":
        max_m = max(dims_m.values())
        result["heuristic_bounds_m"] = {"min": preset.glb_min_extent_m, "max": preset.glb_max_extent_m}
        if max_m > preset.glb_max_extent_m:
            result["status"] = "fail"
            result["unit_scale_mismatch"] = True
            result["detected_scale_factor"] = 1000.0
            result["diagnosis"] = (
                f"GLB max extent {max_m:.3f} m exceeds {preset.glb_max_extent_m:g} m; "
                "likely exported in millimeters without scaling to meters (1000x)."
            )
        elif max_m < preset.glb_min_extent_m:
            result["status"] = "fail"
            result["unit_scale_mismatch"] = True
            result["detected_scale_factor"] = 0.001
            result["diagnosis"] = (
                f"GLB max extent {max_m:.6f} m is below {preset.glb_min_extent_m:g} m; "
                "likely 0.001x unit scale error."
            )
    else:
        max_mm = max(dims_mm.values())
        result["heuristic_bounds_mm"] = {"min": preset.stl_min_extent_mm, "max": preset.stl_max_extent_mm}
        if max_mm > preset.stl_max_extent_mm:
            result["status"] = "fail"
            result["unit_scale_mismatch"] = True
            result["detected_scale_factor"] = 1000.0
            result["diagnosis"] = (
                f"STL max extent {max_mm:.3f} mm exceeds {preset.stl_max_extent_mm:g} mm; "
                "likely 1000x scale mismatch."
            )
        elif max_mm < preset.stl_min_extent_mm:
            result["status"] = "fail"
            result["unit_scale_mismatch"] = True
            result["detected_scale_factor"] = 0.001
            result["diagnosis"] = (
                f"STL max extent {max_mm:.6f} mm is below {preset.stl_min_extent_mm:g} mm; "
                "likely exported in meters instead of millimeters (0.001x)."
            )
    return result


def _is_degenerate_triangle(a: tuple[float, float, float], b: tuple[float, float, float], c: tuple[float, float, float]) -> bool:
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    cx = uy * vz - uz * vy
    cy = uz * vx - ux * vz
    cz = ux * vy - uy * vx
    area2_sq = cx * cx + cy * cy + cz * cz
    if not math.isfinite(area2_sq):
        raise MeshParseError("Triangle coordinates exceed finite topology arithmetic range.")
    return area2_sq <= 1e-18


def _check_topology(mesh: ParsedMesh, preset: PresetConfig) -> tuple[dict[str, Any], dict[str, Any]]:
    vertex_map: dict[tuple[float, float, float], int] = {}
    vertices_mm: list[tuple[float, float, float]] = []
    edge_faces: dict[tuple[int, int], list[int]] = {}
    face_map: dict[tuple[int, int, int], list[int]] = {}
    degenerate_items: list[dict[str, Any]] = []
    degenerate_total = 0

    for face_idx, (p0, p1, p2) in enumerate(mesh.triangles_mm):
        ids = []
        for pt in (p0, p1, p2):
            key = (_round_num(pt[0], 4), _round_num(pt[1], 4), _round_num(pt[2], 4))
            vid = vertex_map.get(key)
            if vid is None:
                vid = len(vertices_mm)
                vertex_map[key] = vid
                vertices_mm.append(pt)
            ids.append(vid)
        a, b, c = ids
        if len({a, b, c}) < 3 or _is_degenerate_triangle(p0, p1, p2):
            degenerate_total += 1
            if len(degenerate_items) < DIAGNOSTIC_LIMIT:
                degenerate_items.append({
                    "triangle_index": face_idx,
                    "vertices_mm": [list(p0), list(p1), list(p2)],
                })
            continue

        face_key = tuple(sorted((a, b, c)))
        face_map.setdefault((face_key[0], face_key[1], face_key[2]), []).append(face_idx)
        for u, v in ((a, b), (b, c), (c, a)):
            edge = (u, v) if u < v else (v, u)
            edge_faces.setdefault(edge, []).append(face_idx)

    boundary_edges = []
    boundary_total = 0
    nonmanifold_edges = []
    nonmanifold_total = 0
    wireframe_edges = []

    for (u, v), indices in edge_faces.items():
        seg = [list(vertices_mm[u]), list(vertices_mm[v])]
        if len(wireframe_edges) < SVG_WIREFRAME_EDGE_LIMIT:
            wireframe_edges.append(seg)
        if len(indices) == 1:
            boundary_total += 1
            if len(boundary_edges) < DIAGNOSTIC_LIMIT:
                boundary_edges.append({"vertices_mm": seg, "triangle_indices": indices[:DIAGNOSTIC_LIMIT]})
        elif len(indices) > 2:
            nonmanifold_total += 1
            if len(nonmanifold_edges) < DIAGNOSTIC_LIMIT:
                nonmanifold_edges.append({
                    "vertices_mm": seg,
                    "incidence": len(indices),
                    "triangle_indices": indices[:DIAGNOSTIC_LIMIT],
                })

    duplicate_total = sum(1 for indices in face_map.values() if len(indices) > 1)
    failed = (
        (boundary_total > 0 and not preset.allow_boundary_edges)
        or (nonmanifold_total > 0 and not preset.allow_nonmanifold_edges)
        or (degenerate_total > 0 and not preset.allow_degenerate_triangles)
    )

    dim_result = {
        "status": "fail" if failed else "pass",
        "watertight_candidate": boundary_total == 0 and nonmanifold_total == 0 and degenerate_total == 0,
        "unique_vertices": len(vertices_mm),
        "unique_edges": len(edge_faces),
        "boundary_edges": boundary_total,
        "nonmanifold_edges": nonmanifold_total,
        "degenerate_triangles": degenerate_total,
        "duplicate_triangles": duplicate_total,
        "note": "Edge-incidence screen only; does not test self-intersection or vertex-link manifoldness.",
    }
    diagnostics = {
        "boundary_edges": {
            "total": boundary_total,
            "items": boundary_edges,
            "truncated": boundary_total > len(boundary_edges),
        },
        "nonmanifold_edges": {
            "total": nonmanifold_total,
            "items": nonmanifold_edges,
            "truncated": nonmanifold_total > len(nonmanifold_edges),
        },
        "degenerate_triangles": {
            "total": degenerate_total,
            "items": degenerate_items,
            "truncated": degenerate_total > len(degenerate_items),
        },
        "wireframe_edges_mm": wireframe_edges,
    }
    return dim_result, diagnostics


def _check_pivot_grounding(
    preset: PresetConfig,
    bbox_min_mm: list[float],
    bbox_max_mm: list[float],
) -> dict[str, Any]:
    min_y_mm = _clean_zero(bbox_min_mm[1])
    center_x_mm = _clean_zero(0.5 * (bbox_min_mm[0] + bbox_max_mm[0]))
    center_z_mm = _clean_zero(0.5 * (bbox_min_mm[2] + bbox_max_mm[2]))

    if min_y_mm > preset.grounding_tolerance_mm:
        grounding_state = "floating"
    elif min_y_mm < -preset.grounding_tolerance_mm:
        grounding_state = "sunken"
    else:
        grounding_state = "grounded"

    xz_centered = (
        abs(center_x_mm) <= preset.center_xz_tolerance_mm
        and abs(center_z_mm) <= preset.center_xz_tolerance_mm
    )
    status = "pass" if (grounding_state == "grounded" and xz_centered) else "fail"
    return {
        "status": status,
        "min_y_mm": min_y_mm,
        "min_y_m": _clean_zero(min_y_mm / 1000.0),
        "grounding_state": grounding_state,
        "grounding_tolerance_mm": preset.grounding_tolerance_mm,
        "center_x_mm": center_x_mm,
        "center_z_mm": center_z_mm,
        "xz_radial_offset_mm": _clean_zero(math.hypot(center_x_mm, center_z_mm)),
        "xz_centered": xz_centered,
        "center_xz_tolerance_mm": preset.center_xz_tolerance_mm,
    }


def _check_webgl_budget(mesh: ParsedMesh, preset: PresetConfig) -> dict[str, Any]:
    if mesh.file_format != "glb":
        return {
            "status": "not_applicable",
            "applicable": False,
            "triangles": mesh.triangle_count,
            "reason": "STL format has no scene nodes, draw-call primitives, or embedded textures.",
        }

    embedded_bytes = sum(img.byte_length for img in mesh.images)
    max_tex_dim = max((max(img.width or 0, img.height or 0) for img in mesh.images), default=0)
    violations: list[str] = []
    if mesh.triangle_count > preset.max_triangles:
        violations.append("triangles")
    if (mesh.primitive_count or 0) > preset.max_primitives:
        violations.append("primitives")
    if (mesh.node_count or 0) > preset.max_nodes:
        violations.append("nodes")
    if max_tex_dim > preset.max_texture_dim:
        violations.append("max_texture_dim")
    if embedded_bytes > preset.max_embedded_image_bytes:
        violations.append("embedded_image_bytes")

    return {
        "status": "fail" if violations else "pass",
        "applicable": True,
        "triangles": mesh.triangle_count,
        "max_triangles": preset.max_triangles,
        "primitives": mesh.primitive_count,
        "max_primitives": preset.max_primitives,
        "nodes": mesh.node_count,
        "max_nodes": preset.max_nodes,
        "image_count": len(mesh.images),
        "max_texture_dim": max_tex_dim,
        "max_texture_dim_budget": preset.max_texture_dim,
        "embedded_image_bytes": embedded_bytes,
        "max_embedded_image_bytes": preset.max_embedded_image_bytes,
        "images": [
            {
                "index": img.index,
                "mime_type": img.mime_type,
                "width": img.width,
                "height": img.height,
                "bytes": img.byte_length,
                "source": img.source,
            }
            for img in mesh.images
        ],
        "violations": violations,
    }


def build_repair_hints(mesh: ParsedMesh, dimensions: dict[str, Any], preset: PresetConfig) -> list[dict[str, str]]:
    """Generate concise deterministic remediation hints for AI 3D agents."""
    hints: list[dict[str, str]] = []

    geo = dimensions["geometry_units"]
    if geo["status"] == "fail":
        factor = geo.get("detected_scale_factor")
        if geo.get("unit_scale_mismatch") and factor == 1000.0:
            hints.append({
                "dimension": "geometry_units",
                "code": "SCALE_MISMATCH_1000X",
                "severity": "error",
                "summary": geo.get("diagnosis", "Model appears 1000x too large (mm exported as meters)."),
                "action": "Scale object by 0.001 on X/Y/Z and apply transforms (Blender: scale=(0.001,0.001,0.001), Apply Scale) before re-exporting.",
            })
        elif geo.get("unit_scale_mismatch") and factor == 0.001:
            hints.append({
                "dimension": "geometry_units",
                "code": "SCALE_MISMATCH_0_001X",
                "severity": "error",
                "summary": geo.get("diagnosis", "Model appears 1000x too small (meters exported as mm)."),
                "action": "Scale object by 1000.0 on X/Y/Z and apply transforms before re-exporting.",
            })
        else:
            hints.append({
                "dimension": "geometry_units",
                "code": "DIMENSION_CONTRACT_MISMATCH",
                "severity": "error",
                "summary": geo.get("diagnosis", "Bounding box dimensions violate expectation contract."),
                "action": "Verify target CAD dimensions and axis orientation (GLB is Y-up in meters; STL is typically mm).",
            })

    topo = dimensions["topology"]
    if topo["status"] == "fail":
        if topo["boundary_edges"] > 0:
            hints.append({
                "dimension": "topology",
                "code": "BOUNDARY_EDGES_OPEN",
                "severity": "error",
                "summary": f"Found {topo['boundary_edges']} open boundary edge(s) (incidence == 1).",
                "action": "Merge vertices by distance and cap/bridge open boundary loops so every edge is shared by 2 triangles.",
            })
        if topo["nonmanifold_edges"] > 0:
            hints.append({
                "dimension": "topology",
                "code": "NON_MANIFOLD_EDGES",
                "severity": "error",
                "summary": f"Found {topo['nonmanifold_edges']} non-manifold edge(s) (incidence > 2).",
                "action": "Remove interior faces, T-junction fins, or duplicate overlapping shells sharing an edge.",
            })
        if topo["degenerate_triangles"] > 0:
            hints.append({
                "dimension": "topology",
                "code": "DEGENERATE_TRIANGLES",
                "severity": "error",
                "summary": f"Found {topo['degenerate_triangles']} zero-area or collapsed triangle(s).",
                "action": "Run Degenerate Dissolve / clean zero-area faces and re-triangulate.",
            })

    pivot = dimensions["pivot_grounding"]
    if pivot["status"] == "fail":
        if pivot["grounding_state"] == "floating":
            hints.append({
                "dimension": "pivot_grounding",
                "code": "PIVOT_FLOATING",
                "severity": "error",
                "summary": f"Model floats above ground plane by min_y = {pivot['min_y_mm']:.3f} mm ({pivot['min_y_m']:.6f} m).",
                "action": f"Translate geometry along Y by {-pivot['min_y_m']:.6f} m ({-pivot['min_y_mm']:.3f} mm) so min_y == 0.",
            })
        elif pivot["grounding_state"] == "sunken":
            hints.append({
                "dimension": "pivot_grounding",
                "code": "PIVOT_SUNKEN",
                "severity": "error",
                "summary": f"Model sinks below ground plane at min_y = {pivot['min_y_mm']:.3f} mm ({pivot['min_y_m']:.6f} m).",
                "action": f"Translate geometry along Y by {-pivot['min_y_m']:.6f} m ({-pivot['min_y_mm']:.3f} mm) so min_y == 0.",
            })
        if not pivot["xz_centered"]:
            dx_m = _clean_zero(-pivot["center_x_mm"] / 1000.0)
            dz_m = _clean_zero(-pivot["center_z_mm"] / 1000.0)
            hints.append({
                "dimension": "pivot_grounding",
                "code": "PIVOT_OFF_CENTER_XZ",
                "severity": "error",
                "summary": f"Bounding-box X/Z center is offset at ({pivot['center_x_mm']:.3f}, {pivot['center_z_mm']:.3f}) mm.",
                "action": f"Translate geometry by X={dx_m:.6f} m, Z={dz_m:.6f} m to center at origin.",
            })

    budget = dimensions["webgl_budget"]
    if budget["status"] == "fail":
        for violation in budget.get("violations", []):
            if violation == "triangles":
                hints.append({
                    "dimension": "webgl_budget",
                    "code": "TRIANGLE_BUDGET_EXCEEDED",
                    "severity": "error",
                    "summary": f"Triangle count {budget['triangles']} exceeds {preset.name} budget ({budget['max_triangles']}).",
                    "action": f"Decimate mesh to <= {budget['max_triangles']} triangles while preserving silhouette.",
                })
            elif violation == "primitives":
                hints.append({
                    "dimension": "webgl_budget",
                    "code": "PRIMITIVE_BUDGET_EXCEEDED",
                    "severity": "error",
                    "summary": f"Primitive/draw-call count {budget['primitives']} exceeds {preset.name} budget ({budget['max_primitives']}).",
                    "action": "Join static meshes sharing materials or bake material slots to reduce draw calls.",
                })
            elif violation == "nodes":
                hints.append({
                    "dimension": "webgl_budget",
                    "code": "NODE_BUDGET_EXCEEDED",
                    "severity": "error",
                    "summary": f"Scene node count {budget['nodes']} exceeds {preset.name} budget ({budget['max_nodes']}).",
                    "action": "Flatten redundant empty transform nodes and merge static child meshes.",
                })
            elif violation == "max_texture_dim":
                hints.append({
                    "dimension": "webgl_budget",
                    "code": "TEXTURE_DIM_EXCEEDED",
                    "severity": "error",
                    "summary": f"Max embedded texture dimension {budget['max_texture_dim']} px exceeds {preset.name} limit ({budget['max_texture_dim_budget']} px).",
                    "action": f"Resize embedded PNG/JPEG textures so width and height are <= {budget['max_texture_dim_budget']} px.",
                })
            elif violation == "embedded_image_bytes":
                hints.append({
                    "dimension": "webgl_budget",
                    "code": "TEXTURE_BYTES_EXCEEDED",
                    "severity": "error",
                    "summary": f"Embedded image payload {budget['embedded_image_bytes']} bytes exceeds {preset.name} limit ({budget['max_embedded_image_bytes']} bytes).",
                    "action": "Re-encode embedded textures (JPEG/WebP/quantized PNG) or resize maps to reduce payload bytes.",
                })

    return hints


def run_all_checks(
    mesh: ParsedMesh,
    preset: PresetConfig,
    expected_mm: dict[str, float] | None = None,
    tolerance_mm: float | None = None,
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """Run all 4 audit dimensions and return (overall_status, dimensions, diagnostics)."""
    bbox_min = [math.inf, math.inf, math.inf]
    bbox_max = [-math.inf, -math.inf, -math.inf]
    for tri in mesh.triangles_mm:
        for pt in tri:
            for axis in range(3):
                if pt[axis] < bbox_min[axis]:
                    bbox_min[axis] = pt[axis]
                if pt[axis] > bbox_max[axis]:
                    bbox_max[axis] = pt[axis]

    if not all(math.isfinite(hi - lo) and math.isfinite(hi + lo) for lo, hi in zip(bbox_min, bbox_max)):
        raise MeshParseError("Mesh bounds exceed finite arithmetic range.")
    geo = _check_geometry_units(mesh, preset, bbox_min, bbox_max, expected_mm, tolerance_mm)
    topo, diagnostics = _check_topology(mesh, preset)
    pivot = _check_pivot_grounding(preset, bbox_min, bbox_max)
    budget = _check_webgl_budget(mesh, preset)

    dimensions = {
        "geometry_units": geo,
        "topology": topo,
        "pivot_grounding": pivot,
        "webgl_budget": budget,
    }
    overall_status = "fail" if any(d["status"] == "fail" for d in dimensions.values()) else "pass"
    return overall_status, dimensions, diagnostics
