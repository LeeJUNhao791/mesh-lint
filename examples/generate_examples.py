#!/usr/bin/env python3
"""Deterministic pure-Python generator for MeshLint example GLB/STL fixtures and demo SVG."""

import json
from pathlib import Path
import struct
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mesh_lint.linter import audit_model  # noqa: E402
from mesh_lint.render import render_xray_svg  # noqa: E402


def make_minimal_png(width: int, height: int, payload_padding: int = 0) -> bytes:
    """Build a valid minimal RGBA PNG with exact IHDR dimensions."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(b"\x00\x00\x00\x00\x00") + (b"\x00" * payload_padding)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def make_minimal_jpeg(width: int, height: int) -> bytes:
    """Build a minimal JPEG byte stream containing a valid SOF0 marker."""
    sof0_body = struct.pack(">BHHB", 8, height, width, 3) + b"\x01\x11\x00\x02\x11\x01\x03\x11\x01"
    sof0 = b"\xff\xc0" + struct.pack(">H", len(sof0_body) + 2) + sof0_body
    return b"\xff\xd8" + sof0 + b"\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xff\xd9"


def box_mesh_triangles(
    cx: float,
    min_y: float,
    cz: float,
    sx: float,
    sy: float,
    sz: float,
    *,
    drop_top: bool = False,
    add_nonmanifold_fin: bool = False,
    add_degenerate: bool = False,
) -> list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]]:
    """Return outward-wound triangles for an axis-aligned box."""
    x0, x1 = cx - sx * 0.5, cx + sx * 0.5
    y0, y1 = min_y, min_y + sy
    z0, z1 = cz - sz * 0.5, cz + sz * 0.5
    v = [
        (x0, y0, z0),  # 0
        (x1, y0, z0),  # 1
        (x1, y1, z0),  # 2
        (x0, y1, z0),  # 3
        (x0, y0, z1),  # 4
        (x1, y0, z1),  # 5
        (x1, y1, z1),  # 6
        (x0, y1, z1),  # 7
    ]
    quads = [
        (0, 3, 2, 1),  # -Z
        (4, 5, 6, 7),  # +Z
        (0, 1, 5, 4),  # -Y bottom
        (0, 4, 7, 3),  # -X
        (1, 2, 6, 5),  # +X
    ]
    if not drop_top:
        quads.append((3, 7, 6, 2))  # +Y top

    tris = []
    for a, b, c, d in quads:
        tris.append((v[a], v[b], v[c]))
        tris.append((v[a], v[c], v[d]))

    if add_nonmanifold_fin:
        # Attach a fin triangle sharing bottom-right edge (v[1], v[5]) which already has 2 faces (-Y and +X)
        fin_tip = (x1 + sx * 0.25, y0 + sy * 0.35, cz)
        tris.append((v[1], v[5], fin_tip))

    if add_degenerate:
        tris.append((v[0], v[0], v[1]))
    return tris


def build_glb_bytes(
    triangles: list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]],
    *,
    images: list[tuple[bytes, str]] | None = None,
    node_transform: dict | None = None,
    extra_empty_nodes: int = 0,
    extra_primitives: int = 0,
) -> bytes:
    """Pack triangles and optional embedded images into a deterministic GLB 2.0 binary."""
    bin_parts = bytearray()
    buffer_views = []
    accessors = []

    def append_bin(blob: bytes) -> tuple[int, int]:
        while len(bin_parts) % 4 != 0:
            bin_parts.append(0)
        offset = len(bin_parts)
        bin_parts.extend(blob)
        return offset, len(blob)

    flat_positions = bytearray()
    min_v = [float("inf")] * 3
    max_v = [float("-inf")] * 3
    indices = bytearray()
    vert_idx = 0
    for tri in triangles:
        for pt in tri:
            flat_positions.extend(struct.pack("<3f", *pt))
            for ax in range(3):
                min_v[ax] = min(min_v[ax], pt[ax])
                max_v[ax] = max(max_v[ax], pt[ax])
            indices.extend(struct.pack("<I", vert_idx))
            vert_idx += 1

    pos_off, pos_len = append_bin(bytes(flat_positions))
    buffer_views.append({"buffer": 0, "byteOffset": pos_off, "byteLength": pos_len, "target": 34962})
    accessors.append({
        "bufferView": 0,
        "componentType": 5126,
        "count": vert_idx,
        "type": "VEC3",
        "min": [round(x, 6) for x in min_v],
        "max": [round(x, 6) for x in max_v],
    })

    idx_off, idx_len = append_bin(bytes(indices))
    buffer_views.append({"buffer": 0, "byteOffset": idx_off, "byteLength": idx_len, "target": 34963})
    accessors.append({
        "bufferView": 1,
        "componentType": 5125,
        "count": vert_idx,
        "type": "SCALAR",
    })

    gltf_images = []
    for raw_img, mime in (images or []):
        img_off, img_len = append_bin(raw_img)
        bv_idx = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": img_off, "byteLength": img_len})
        gltf_images.append({"bufferView": bv_idx, "mimeType": mime})

    primitives = [{"attributes": {"POSITION": 0}, "indices": 1, "mode": 4} for _ in range(1 + extra_primitives)]

    root_node: dict = {"mesh": 0, "name": "MeshRoot"}
    if node_transform:
        root_node.update(node_transform)

    nodes = [root_node]
    scene_nodes = [0]
    for i in range(extra_empty_nodes):
        nodes.append({"name": f"Empty_{i}"})
        scene_nodes.append(len(nodes) - 1)

    while len(bin_parts) % 4 != 0:
        bin_parts.append(0)

    gltf: dict = {
        "asset": {"version": "2.0", "generator": "mesh-lint-fixture-builder"},
        "scene": 0,
        "scenes": [{"nodes": scene_nodes}],
        "nodes": nodes,
        "meshes": [{"primitives": primitives}],
        "buffers": [{"byteLength": len(bin_parts)}],
        "bufferViews": buffer_views,
        "accessors": accessors,
    }
    if gltf_images:
        gltf["images"] = gltf_images
        gltf["textures"] = [{"source": i} for i in range(len(gltf_images))]

    json_bytes = bytearray(json.dumps(gltf, separators=(",", ":")).encode("utf-8"))
    while len(json_bytes) % 4 != 0:
        json_bytes.extend(b" ")

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_parts)
    header = struct.pack("<4sII", b"glTF", 2, total_len)
    json_hdr = struct.pack("<I4s", len(json_bytes), b"JSON")
    bin_hdr = struct.pack("<I4s", len(bin_parts), b"BIN\0")
    return header + json_hdr + bytes(json_bytes) + bin_hdr + bytes(bin_parts)


def build_binary_stl_bytes(
    triangles: list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]],
    header_text: str = "mesh-lint synthetic binary STL",
) -> bytes:
    """Build a deterministic binary STL byte buffer."""
    header = header_text.encode("ascii", errors="replace")[:80].ljust(80, b"\x00")
    out = bytearray(header + struct.pack("<I", len(triangles)))
    for a, b, c in triangles:
        out.extend(struct.pack("<12fH", 0.0, 0.0, 1.0, *a, *b, *c, 0))
    return bytes(out)


def build_ascii_stl_bytes(
    triangles: list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]],
    solid_name: str = "mesh_lint_fixture",
) -> bytes:
    """Build a deterministic ASCII STL byte buffer."""
    lines = [f"solid {solid_name}"]
    for a, b, c in triangles:
        lines.append("  facet normal 0 0 1")
        lines.append("    outer loop")
        for vx, vy, vz in (a, b, c):
            lines.append(f"      vertex {vx:g} {vy:g} {vz:g}")
        lines.append("    endloop")
        lines.append("  endfacet")
    lines.append(f"endsolid {solid_name}")
    return ("\n".join(lines) + "\n").encode("ascii")


def main() -> None:
    examples_dir = ROOT / "examples"
    assets_dir = ROOT / "docs" / "assets"
    examples_dir.mkdir(parents=True, exist_ok=True)
    assets_dir.mkdir(parents=True, exist_ok=True)

    # 1. Passing crate GLB: 0.12 x 0.08 x 0.04 m (120 x 80 x 40 mm), grounded, centered, watertight, 256px PNG
    pass_tris = box_mesh_triangles(0.0, 0.0, 0.0, 0.12, 0.08, 0.04)
    (examples_dir / "crate_pass.glb").write_bytes(
        build_glb_bytes(pass_tris, images=[(make_minimal_png(256, 256), "image/png")])
    )
    (examples_dir / "expected_crate.json").write_text(
        json.dumps({"expected_mm": {"x": 120.0, "y": 80.0, "z": 40.0}, "tolerance_mm": 0.5}, indent=2) + "\n",
        encoding="utf-8",
    )

    # 2. Failing crate GLB: floating min_y=+0.02m, open top (boundary edges), non-manifold fin, 4096px PNG texture
    fail_tris = box_mesh_triangles(
        0.01, 0.02, 0.0, 0.12, 0.08, 0.04,
        drop_top=True, add_nonmanifold_fin=True,
    )
    fail_glb = examples_dir / "crate_fail.glb"
    fail_glb.write_bytes(
        build_glb_bytes(fail_tris, images=[(make_minimal_png(4096, 4096), "image/png")])
    )

    # 3. Passing & Failing STL examples (in mm)
    stl_pass_tris = box_mesh_triangles(0.0, 0.0, 0.0, 40.0, 30.0, 20.0)
    (examples_dir / "bracket_pass.stl").write_bytes(build_binary_stl_bytes(stl_pass_tris))

    stl_fail_tris = box_mesh_triangles(0.0, 12.0, 0.0, 40.0, 30.0, 20.0, drop_top=True)
    (examples_dir / "bracket_open_fail.stl").write_bytes(build_ascii_stl_bytes(stl_fail_tris))

    # 4. Generate authentic hero SVG from crate_fail.glb
    code, report, diagnostics = audit_model(fail_glb, preset="webgl-mobile", expect_path=examples_dir / "expected_crate.json")
    assert code == 1 and diagnostics is not None
    (assets_dir / "meshlint-demo.svg").write_text(render_xray_svg(report, diagnostics), encoding="utf-8")


if __name__ == "__main__":
    main()
