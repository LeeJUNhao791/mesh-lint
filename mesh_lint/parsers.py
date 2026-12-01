"""Pure-Python parsers for static GLB 2.0 and binary/ASCII STL meshes."""

import base64
from dataclasses import dataclass
import io
import json
import math
import re
import struct
from pathlib import Path


IDENTITY_4X4 = (
    (1.0, 0.0, 0.0, 0.0),
    (0.0, 1.0, 0.0, 0.0),
    (0.0, 0.0, 1.0, 0.0),
    (0.0, 0.0, 0.0, 1.0),
)
INDEX_FORMATS = {5121: "B", 5123: "H", 5125: "I"}
UNSUPPORTED_GLTF_EXTENSIONS = {
    "EXT_mesh_gpu_instancing",
    "EXT_meshopt_compression",
    "KHR_meshopt_compression",
    "KHR_draco_mesh_compression",
    "KHR_mesh_quantization",
}
ALLOWED_REQUIRED_EXTENSIONS = {"KHR_materials_unlit"}
MAX_STL_BYTES = 64 * 1024 * 1024
MAX_STL_FACES = 1_000_000
MAX_GLB_BYTES = 64 * 1024 * 1024
MAX_GLB_FACES = 1_000_000
MAX_GLB_VERTICES = 3_000_000
_ASCII_NUM = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
_JPEG_SOF_MARKERS = {
    0xC0, 0xC1, 0xC2, 0xC3,
    0xC5, 0xC6, 0xC7,
    0xC9, 0xCA, 0xCB,
    0xCD, 0xCE, 0xCF,
}


class MeshParseError(ValueError):
    """Raised when the input file is malformed or outside supported profiles."""


@dataclass(frozen=True)
class EmbeddedImageInfo:
    index: int
    mime_type: str
    width: int | None
    height: int | None
    byte_length: int
    source: str


@dataclass(frozen=True)
class ParsedMesh:
    file_path: str
    file_format: str  # "glb" or "stl"
    source_unit: str  # "m" or "mm"
    triangles_mm: tuple[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]], ...]
    triangle_count: int
    primitive_count: int | None
    node_count: int | None
    images: tuple[EmbeddedImageInfo, ...]
    stl_encoding: str | None = None


def parse_image_dimensions(raw: bytes, declared_mime: str = "") -> tuple[int | None, int | None, str]:
    """Extract (width, height, detected_mime) from PNG or JPEG header bytes."""
    if len(raw) >= 24 and raw[:8] == b"\x89PNG\r\n\x1a\n" and raw[12:16] == b"IHDR":
        width, height = struct.unpack_from(">II", raw, 16)
        if width > 0 and height > 0:
            return width, height, "image/png"
    if len(raw) >= 4 and raw[:2] == b"\xff\xd8":
        offset = 2
        length = len(raw)
        while offset + 1 < length:
            if raw[offset] != 0xFF:
                offset += 1
                continue
            while offset < length and raw[offset] == 0xFF:
                offset += 1
            if offset >= length:
                break
            marker = raw[offset]
            offset += 1
            if marker == 0x00 or marker == 0x01 or 0xD0 <= marker <= 0xD7 or marker == 0xD8:
                continue
            if marker in (0xD9, 0xDA):  # EOI or SOS
                break
            if offset + 2 > length:
                break
            seg_len = struct.unpack_from(">H", raw, offset)[0]
            if seg_len < 2 or offset + seg_len > length:
                break
            if marker in _JPEG_SOF_MARKERS and seg_len >= 7:
                height, width = struct.unpack_from(">HH", raw, offset + 3)
                if width > 0 and height > 0:
                    return width, height, "image/jpeg"
                break
            offset += seg_len
        return None, None, declared_mime or "image/jpeg"
    return None, None, declared_mime or "application/octet-stream"


def _entry(items: list, index: object, label: str) -> object:
    if type(index) is not int or not 0 <= index < len(items):
        raise MeshParseError(f"Out-of-range glTF {label} index: {index!r}.")
    return items[index]


def _read_buffer_view(model: dict, data: memoryview, view_id: int, offset: int, count: int, fmt: str, *, interleaved: bool) -> list[tuple]:
    view = _entry(model.get("bufferViews", []), view_id, "bufferView")
    if view.get("buffer") != 0:
        raise MeshParseError("GLB geometry must reference embedded buffer 0.")
    start = view.get("byteOffset", 0)
    length = view["byteLength"]
    layout = struct.Struct("<" + fmt)
    stride = view.get("byteStride", layout.size)
    component_size = struct.calcsize("<" + fmt[-1])
    if any(type(v) is not int for v in (start, length, offset, stride)):
        raise MeshParseError("GLB buffer offsets, lengths, and strides must be integers.")
    if offset % component_size or (start + offset) % component_size:
        raise MeshParseError("Misaligned GLB accessor.")
    if "byteStride" in view and (not 4 <= stride <= 252 or stride % 4):
        raise MeshParseError("Invalid GLB bufferView byteStride.")
    if stride < layout.size or ("byteStride" in view and not interleaved):
        raise MeshParseError("Invalid GLB bufferView byteStride.")
    if not (0 <= start <= start + length <= len(data) and offset >= 0 and count > 0):
        raise MeshParseError("GLB accessor exceeds buffer bounds.")
    if offset + (count - 1) * stride + layout.size > length:
        raise MeshParseError("GLB accessor exceeds bufferView length.")
    return [layout.unpack_from(data, start + offset + i * stride) for i in range(count)]


class _SparseValues:
    def __init__(self, count: int, zero: tuple, overrides: dict[int, tuple]):
        self.count = count
        self.zero = zero
        self.overrides = overrides

    def __len__(self) -> int:
        return self.count

    def __getitem__(self, index: int) -> tuple:
        if not 0 <= index < self.count:
            raise IndexError(index)
        return self.overrides.get(index, self.zero)


def _read_accessor(model: dict, data: memoryview, accessor_id: int, *, position: bool) -> list[tuple] | _SparseValues:
    accessor = _entry(model.get("accessors", []), accessor_id, "accessor")
    component = accessor.get("componentType")
    count = accessor.get("count")
    sparse = accessor.get("sparse")
    if type(count) is not int or not 1 <= count <= MAX_GLB_VERTICES or accessor.get("normalized"):
        raise MeshParseError("Invalid GLB geometry accessor.")
    if position:
        if accessor.get("type") != "VEC3" or component != 5126:
            raise MeshParseError("GLB POSITION accessor must be float32 VEC3.")
        fmt = "3f"
        zero: tuple = (0.0, 0.0, 0.0)
    else:
        if accessor.get("type") != "SCALAR" or component not in INDEX_FORMATS:
            raise MeshParseError("GLB index accessor must be unsigned scalar.")
        fmt = INDEX_FORMATS[component]
        zero = (0,)

    if "bufferView" in accessor:
        values: list[tuple] | dict[int, tuple] | None = _read_buffer_view(
            model, data, accessor["bufferView"], accessor.get("byteOffset", 0),
            count, fmt, interleaved=position,
        )
    else:
        values = None

    if sparse is not None:
        indices = sparse["indices"]
        overrides = sparse["values"]
        sparse_count = sparse["count"]
        if type(sparse_count) is not int or not 1 <= sparse_count <= count:
            raise MeshParseError("Invalid GLB sparse accessor count.")
        locations = _read_buffer_view(
            model, data, indices["bufferView"], indices.get("byteOffset", 0),
            sparse_count, INDEX_FORMATS[indices["componentType"]], interleaved=False,
        )
        replacements = _read_buffer_view(
            model, data, overrides["bufferView"], overrides.get("byteOffset", 0),
            sparse_count, fmt, interleaved=False,
        )
        if values is None:
            values = {}
        previous = -1
        for (idx,), replacement in zip(locations, replacements):
            if not previous < idx < count:
                raise MeshParseError("Invalid GLB sparse accessor indices.")
            values[idx] = replacement
            previous = idx

    if isinstance(values, list):
        return values
    return _SparseValues(count, zero, values or {})


def _node_matrix(node: dict) -> tuple[tuple[float, float, float, float], ...]:
    for name, size in (("matrix", 16), ("translation", 3), ("scale", 3), ("rotation", 4)):
        if name in node:
            values = node[name]
            if (not isinstance(values, list) or len(values) != size
                    or any(type(v) not in (int, float) or not math.isfinite(v) for v in values)):
                raise MeshParseError(f"GLB node {name} must contain {size} finite numbers.")
    if "matrix" in node:
        m = node["matrix"]
        if any(name in node for name in ("translation", "rotation", "scale")):
            raise MeshParseError("GLB node cannot combine matrix and TRS transforms.")
        if [m[i] for i in (3, 7, 11, 15)] != [0, 0, 0, 1]:
            raise MeshParseError("GLB node matrix must be affine.")
        return tuple(tuple(float(m[4 * col + row]) for col in range(4)) for row in range(4))
    tx, ty, tz = (float(v) for v in node.get("translation", (0.0, 0.0, 0.0)))
    sx, sy, sz = (float(v) for v in node.get("scale", (1.0, 1.0, 1.0)))
    x, y, z, w = (float(v) for v in node.get("rotation", (0.0, 0.0, 0.0, 1.0)))
    if not math.isclose(math.hypot(x, y, z, w), 1.0, rel_tol=1e-5):
        raise MeshParseError("GLB node rotation must be a unit quaternion.")
    return (
        ((1.0 - 2.0 * (y * y + z * z)) * sx, 2.0 * (x * y - z * w) * sy, 2.0 * (x * z + y * w) * sz, tx),
        (2.0 * (x * y + z * w) * sx, (1.0 - 2.0 * (x * x + z * z)) * sy, 2.0 * (y * z - x * w) * sz, ty),
        (2.0 * (x * z - y * w) * sx, 2.0 * (y * z + x * w) * sy, (1.0 - 2.0 * (x * x + y * y)) * sz, tz),
        (0.0, 0.0, 0.0, 1.0),
    )


def _mat4_mul(a: tuple[tuple[float, ...], ...], b: tuple[tuple[float, ...], ...]) -> tuple[tuple[float, ...], ...]:
    cols = tuple(zip(*b))
    return tuple(
        tuple(sum(x * y for x, y in zip(row, col)) for col in cols)
        for row in a
    )


def _transform_point_mm(mat: tuple[tuple[float, ...], ...], p: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = p
    out = []
    for row in mat[:3]:
        val = (row[0] * x + row[1] * y + row[2] * z + row[3]) * 1000.0
        if not math.isfinite(val):
            raise MeshParseError("Non-finite vertex or transform coordinate in GLB.")
        out.append(0.0 if val == 0.0 else val)
    return (out[0], out[1], out[2])


def _extract_glb_images(model: dict, data: memoryview) -> tuple[EmbeddedImageInfo, ...]:
    images_meta = model.get("images", [])
    buffer_views = model.get("bufferViews", [])
    results: list[EmbeddedImageInfo] = []
    for idx, img in enumerate(images_meta):
        declared_mime = img.get("mimeType", "")
        if "bufferView" in img:
            view = _entry(buffer_views, img["bufferView"], "image bufferView")
            if view.get("buffer") != 0:
                raise MeshParseError("GLB embedded image must use buffer 0.")
            start = view.get("byteOffset", 0)
            length = view["byteLength"]
            if not 0 <= start <= start + length <= len(data):
                raise MeshParseError("GLB image bufferView exceeds BIN chunk.")
            raw = bytes(data[start:start + length])
            w, h, mime = parse_image_dimensions(raw, declared_mime)
            results.append(EmbeddedImageInfo(idx, mime, w, h, len(raw), "bufferView"))
        elif isinstance(img.get("uri"), str):
            uri = img["uri"]
            if uri.startswith("data:"):
                try:
                    header, b64 = uri.split(",", 1)
                    raw = base64.b64decode(b64, validate=True)
                except (ValueError, TypeError) as exc:
                    raise MeshParseError("Invalid base64 image data URI in GLB.") from exc
                mime_from_uri = header[5:].split(";", 1)[0] if ";" in header else header[5:]
                w, h, mime = parse_image_dimensions(raw, declared_mime or mime_from_uri)
                results.append(EmbeddedImageInfo(idx, mime, w, h, len(raw), "data_uri"))
            else:
                raise MeshParseError("External images cannot be measured by this offline embedded-image profile.")
        else:
            raise MeshParseError("GLB image must have a bufferView or base64 data URI.")
        if w is None or h is None:
            raise MeshParseError("GLB image has no readable PNG/JPEG dimensions.")
    return tuple(results)


def parse_glb(path: Path) -> ParsedMesh:
    """Parse a static GLB 2.0 binary file into triangles (mm), scene counts, and embedded images."""
    with path.open("rb") as stream:
        raw = stream.read(MAX_GLB_BYTES + 1)
    if len(raw) > MAX_GLB_BYTES:
        raise MeshParseError("GLB byte count exceeds 64 MiB limit.")
    if len(raw) < 20:
        raise MeshParseError("Incomplete GLB header or JSON chunk.")
    magic, version, length = struct.unpack_from("<4sII", raw)
    if (magic, version, length) != (b"glTF", 2, len(raw)):
        raise MeshParseError("Invalid GLB 2.0 header or mismatched file length.")

    chunks: dict[bytes, memoryview] = {}
    offset = 12
    while offset < length:
        if offset + 8 > length:
            raise MeshParseError("Truncated GLB chunk header.")
        size, kind = struct.unpack_from("<I4s", raw, offset)
        start = offset + 8
        end = start + size
        if size % 4 or end > length or (offset == 12 and kind != b"JSON"):
            raise MeshParseError("Invalid GLB chunk alignment or layout.")
        if kind in (b"JSON", b"BIN\0"):
            if kind in chunks:
                raise MeshParseError(f"Duplicate GLB chunk {kind!r}.")
            chunks[kind] = memoryview(raw)[start:end]
        offset = end

    if b"JSON" not in chunks:
        raise MeshParseError("Missing GLB JSON chunk.")
    try:
        model = json.loads(bytes(chunks[b"JSON"]).decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise MeshParseError(f"Invalid GLB JSON chunk: {exc}") from exc

    if not isinstance(model, dict) or model.get("asset", {}).get("version") != "2.0":
        raise MeshParseError("Expected a glTF 2.0 asset.")
    if model["asset"].get("minVersion", "2.0") != "2.0":
        raise MeshParseError("Unsupported glTF asset.minVersion (expected 2.0).")
    if model.get("animations") or model.get("skins"):
        raise MeshParseError("Animations and skins are outside static GLB scope.")

    unsupported = UNSUPPORTED_GLTF_EXTENSIONS.intersection(model.get("extensionsUsed", []))
    unsupported.update(
        ext for ext in model.get("extensionsRequired", [])
        if ext not in ALLOWED_REQUIRED_EXTENSIONS
    )
    # Inspect payload locations too: malformed exporters may omit extensionsUsed.
    extension_objects = list(model.get("nodes", [])) + list(model.get("bufferViews", []))
    for mesh in model.get("meshes", []):
        extension_objects.extend(mesh.get("primitives", []))
    for obj in extension_objects:
        unsupported.update(UNSUPPORTED_GLTF_EXTENSIONS.intersection(obj.get("extensions", {})))
    if unsupported:
        raise MeshParseError(f"Unsupported glTF extensions: {', '.join(sorted(unsupported))}.")

    buffers = model.get("buffers", [])
    if len(buffers) != 1 or "uri" in buffers[0] or b"BIN\0" not in chunks:
        raise MeshParseError("Expected a single embedded BIN chunk buffer in GLB.")
    bin_chunk = chunks[b"BIN\0"]
    byte_length = buffers[0].get("byteLength", -1)
    if type(byte_length) is not int or not 0 < byte_length <= len(bin_chunk) <= byte_length + 3:
        raise MeshParseError("GLB BIN chunk size does not match buffer.byteLength.")
    data = bin_chunk[:byte_length]

    scenes = model.get("scenes", [])
    if not scenes:
        raise MeshParseError("GLB contains no scenes.")
    scene = _entry(scenes, model.get("scene", 0), "scene")
    nodes = model.get("nodes", [])
    meshes = model.get("meshes", [])

    pending = [(node_id, IDENTITY_4X4) for node_id in scene.get("nodes", [])]
    visited: set[int] = set()
    triangles_mm: list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]] = []
    primitive_count = 0
    expanded_vertices = 0

    while pending:
        node_id, parent_mat = pending.pop()
        if node_id in visited:
            raise MeshParseError("GLB scene graph contains a cycle or shared node reference.")
        visited.add(node_id)
        node = _entry(nodes, node_id, "node")
        if "skin" in node:
            raise MeshParseError("Node skin references are outside static GLB scope.")
        world = _mat4_mul(parent_mat, _node_matrix(node))
        for child_id in node.get("children", []):
            pending.append((child_id, world))
        if "mesh" not in node:
            continue
        mesh = _entry(meshes, node["mesh"], "mesh")
        for primitive in mesh.get("primitives", []):
            if primitive.get("targets"):
                raise MeshParseError("Morph targets are outside static GLB scope.")
            mode = primitive.get("mode", 4)
            if mode not in (4, 5, 6):
                raise MeshParseError(f"Unsupported GLB primitive topology mode {mode} (expected triangles).")
            attrs = primitive.get("attributes", {})
            if "POSITION" not in attrs:
                raise MeshParseError("GLB primitive is missing POSITION attribute.")
            position_count = _entry(model.get("accessors", []), attrs["POSITION"], "accessor").get("count")
            if type(position_count) is not int or not 1 <= position_count <= MAX_GLB_VERTICES - expanded_vertices:
                raise MeshParseError("GLB scene exceeds expanded vertex limit.")
            expanded_vertices += position_count
            positions = _read_accessor(model, data, attrs["POSITION"], position=True)
            transformed = [_transform_point_mm(world, positions[i]) for i in range(len(positions))]
            if "indices" in primitive:
                raw_indices = _read_accessor(model, data, primitive["indices"], position=False)
                idx_seq = [raw_indices[i][0] for i in range(len(raw_indices))]
                for idx in idx_seq:
                    if not 0 <= idx < len(transformed):
                        raise MeshParseError("GLB vertex index out of bounds.")
            else:
                idx_seq = list(range(len(transformed)))

            primitive_count += 1
            face_count = len(idx_seq) // 3 if mode == 4 else max(0, len(idx_seq) - 2)
            if len(triangles_mm) + face_count > MAX_GLB_FACES:
                raise MeshParseError("GLB scene exceeds expanded triangle limit.")
            if mode == 4:
                if len(idx_seq) % 3 != 0 or len(idx_seq) == 0:
                    raise MeshParseError("GLB TRIANGLES primitive vertex count must be a nonzero multiple of 3.")
                for i in range(0, len(idx_seq), 3):
                    triangles_mm.append((
                        transformed[idx_seq[i]],
                        transformed[idx_seq[i + 1]],
                        transformed[idx_seq[i + 2]],
                    ))
            elif mode == 5:  # TRIANGLE_STRIP
                if len(idx_seq) < 3:
                    raise MeshParseError("GLB TRIANGLE_STRIP requires at least 3 vertices.")
                for i in range(len(idx_seq) - 2):
                    a, b, c = idx_seq[i], idx_seq[i + 1], idx_seq[i + 2]
                    tri = (a, b, c) if i % 2 == 0 else (b, a, c)
                    triangles_mm.append((transformed[tri[0]], transformed[tri[1]], transformed[tri[2]]))
            elif mode == 6:  # TRIANGLE_FAN
                if len(idx_seq) < 3:
                    raise MeshParseError("GLB TRIANGLE_FAN requires at least 3 vertices.")
                root = idx_seq[0]
                for i in range(1, len(idx_seq) - 1):
                    triangles_mm.append((transformed[root], transformed[idx_seq[i]], transformed[idx_seq[i + 1]]))

    if not triangles_mm:
        raise MeshParseError("GLB contains no triangle geometry in the selected scene.")

    images = _extract_glb_images(model, data)
    return ParsedMesh(
        file_path=str(path),
        file_format="glb",
        source_unit="m",
        triangles_mm=tuple(triangles_mm),
        triangle_count=len(triangles_mm),
        primitive_count=primitive_count,
        node_count=len(visited),
        images=images,
    )


def _parse_ascii_numbers(tokens: list[str]) -> tuple[float, ...]:
    if not all(_ASCII_NUM.fullmatch(tok) for tok in tokens):
        raise MeshParseError("Invalid number in ASCII STL.")
    vals = tuple(float(tok) for tok in tokens)
    if not all(math.isfinite(v) for v in vals):
        raise MeshParseError("Non-finite number in ASCII STL.")
    return vals


def _parse_ascii_stl(raw: bytes, scale_mm: float) -> list[tuple[tuple[float, float, float], ...]]:
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError as exc:
        raise MeshParseError("Invalid STL: neither valid binary STL nor pure ASCII STL.") from exc

    lines = (line.strip(" \t\r\n") for line in io.StringIO(text, newline=None))
    lines = (line for line in lines if line)

    def next_tokens() -> list[str]:
        return re.split(r"[ \t]+", next(lines, ""))

    def expect(words: list[str], count: int) -> list[str]:
        parts = next_tokens()
        if len(parts) != count or [p.lower() for p in parts[:len(words)]] != words:
            raise MeshParseError("Incomplete or malformed ASCII STL facet.")
        return parts[len(words):]

    first = next_tokens()
    if first[0].lower() != "solid":
        raise MeshParseError("ASCII STL must begin with 'solid'.")

    triangles = []
    while True:
        parts = next_tokens()
        if not parts or not parts[0]:
            raise MeshParseError("Unexpected EOF before 'endsolid' in ASCII STL.")
        if parts[0].lower() == "endsolid":
            if not triangles:
                raise MeshParseError("STL contains zero facets.")
            if next(lines, None) is not None:
                raise MeshParseError("Unexpected trailing content after 'endsolid' in ASCII STL.")
            return triangles
        if len(parts) != 5 or [p.lower() for p in parts[:2]] != ["facet", "normal"]:
            raise MeshParseError("Incomplete or malformed ASCII STL facet header.")
        _parse_ascii_numbers(parts[2:])
        expect(["outer", "loop"], 2)
        verts = []
        for _ in range(3):
            x, y, z = _parse_ascii_numbers(expect(["vertex"], 4))
            pt = (x * scale_mm, y * scale_mm, z * scale_mm)
            if not all(math.isfinite(c) for c in pt):
                raise MeshParseError("STL vertex coordinate overflow.")
            verts.append(tuple(0.0 if c == 0.0 else c for c in pt))
        expect(["endloop"], 1)
        expect(["endfacet"], 1)
        triangles.append((verts[0], verts[1], verts[2]))
        if len(triangles) > MAX_STL_FACES:
            raise MeshParseError(f"STL facet count exceeds {MAX_STL_FACES}.")


def _parse_binary_stl(raw: bytes, count: int, scale_mm: float) -> list[tuple[tuple[float, float, float], ...]]:
    if not 1 <= count <= MAX_STL_FACES:
        raise MeshParseError(f"Binary STL facet count must be between 1 and {MAX_STL_FACES}.")
    triangles = []
    for idx in range(count):
        vals = struct.unpack_from("<12f", raw, 84 + 50 * idx)
        if not all(math.isfinite(v) for v in vals):
            raise MeshParseError("Non-finite coordinate in binary STL.")
        pts = []
        for base in (3, 6, 9):
            pt = (vals[base] * scale_mm, vals[base + 1] * scale_mm, vals[base + 2] * scale_mm)
            if not all(math.isfinite(c) for c in pt):
                raise MeshParseError("Binary STL vertex coordinate overflow.")
            pts.append(tuple(0.0 if c == 0.0 else c for c in pt))
        triangles.append((pts[0], pts[1], pts[2]))
    return triangles


def parse_stl(path: Path, stl_unit: str = "mm") -> ParsedMesh:
    """Parse a binary or ASCII STL file into triangles in millimeters."""
    if stl_unit not in ("mm", "m"):
        raise MeshParseError("STL unit must be 'mm' or 'm'.")
    scale_mm = 1000.0 if stl_unit == "m" else 1.0
    with path.open("rb") as stream:
        raw = stream.read(MAX_STL_BYTES + 1)
    if len(raw) > MAX_STL_BYTES:
        raise MeshParseError("STL byte count exceeds 64 MiB limit.")
    if len(raw) == 0:
        raise MeshParseError("STL file is empty.")

    is_ascii_prefix = raw[:5].lower() == b"solid"
    binary_count = struct.unpack_from("<I", raw, 80)[0] if len(raw) >= 84 else None
    matches_binary_len = binary_count is not None and len(raw) == 84 + 50 * binary_count

    if matches_binary_len and not is_ascii_prefix:
        encoding = "binary"
        triangles = _parse_binary_stl(raw, binary_count, scale_mm)
    elif is_ascii_prefix:
        try:
            triangles = _parse_ascii_stl(raw, scale_mm)
            encoding = "ascii"
        except MeshParseError:
            if matches_binary_len:
                encoding = "binary"
                triangles = _parse_binary_stl(raw, binary_count, scale_mm)
            else:
                raise
    else:
        raise MeshParseError("Invalid STL file layout.")

    return ParsedMesh(
        file_path=str(path),
        file_format="stl",
        source_unit=stl_unit,
        triangles_mm=tuple(triangles),
        triangle_count=len(triangles),
        primitive_count=None,
        node_count=None,
        images=(),
        stl_encoding=encoding,
    )


def load_mesh(path: Path, stl_unit: str | None = None) -> ParsedMesh:
    """Load a .glb or .stl file based on extension."""
    suffix = path.suffix.lower()
    if suffix == ".glb":
        if stl_unit is not None:
            raise MeshParseError("--stl-unit is only valid for .stl inputs.")
        return parse_glb(path)
    if suffix == ".stl":
        return parse_stl(path, stl_unit=stl_unit or "mm")
    raise MeshParseError(f"Unsupported model extension {path.suffix!r}; expected .glb or .stl.")
