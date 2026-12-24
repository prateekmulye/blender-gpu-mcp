"""Measure an exported glTF from the file itself: what an engine will load and draw.

Every node that draws a mesh is one occurrence, placed by its own and its
parents' transforms, whether it was an object, a copy of a collection or a GPU
instance. Shared meshes are counted once as `meshes` and `unique_vertices`, and
once per occurrence in `triangles` and `vertices`. Plain numpy, no Blender.
"""

from pathlib import Path
import struct

import numpy as np

KINDS = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
WIDTHS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
EXACT_POINTS = 50_000_000


def _buffers(path, doc):
    model = Path(path)
    if model.suffix.lower() == ".gltf":
        files = {p.as_uri().rsplit("/", 1)[1]: p for p in model.parent.iterdir() if p.is_file() and not p.is_symlink()}
        return [np.memmap(files[b["uri"]], np.uint8, "r") if b["byteLength"] else b"" for b in doc.get("buffers", [])]
    with model.open("rb") as f:
        length, = struct.unpack("<12xI4x", f.read(20))
    return [np.memmap(model, np.uint8, "r", offset=28 + length)] if doc.get("buffers") else []


def _view(doc, buffers, index, offset, kind, width, count):
    view = doc["bufferViews"][index]
    dtype = np.dtype(KINDS[kind])
    start = view.get("byteOffset", 0) + offset
    stride = view.get("byteStride") or dtype.itemsize * width
    raw = memoryview(buffers[view["buffer"]])
    return np.ndarray((count, width), dtype, raw, start, (stride, dtype.itemsize))


def _read(doc, buffers, index):
    a = doc["accessors"][index]
    width, count = WIDTHS[a["type"]], a["count"]
    if "bufferView" in a:
        out = _view(doc, buffers, a["bufferView"], a.get("byteOffset", 0), a["componentType"], width, count)
    else:
        out = np.zeros((count, width))
    sparse = a.get("sparse")
    if sparse:
        out = np.array(out, dtype=np.float64)
        i, v = sparse["indices"], sparse["values"]
        at = _view(doc, buffers, i["bufferView"], i.get("byteOffset", 0), i["componentType"], 1, sparse["count"])[:, 0]
        out[at] = _view(doc, buffers, v["bufferView"], v.get("byteOffset", 0), a["componentType"], width, sparse["count"])
    return np.asarray(out, dtype=np.float64)


def _trs(t, q, s):
    x, y, z, w = q
    m = np.identity(4)
    m[:3, :3] = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                          [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                          [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]) * np.asarray(s)
    m[:3, 3] = t
    return m


def _local(node):
    if "matrix" in node:
        return np.array(node["matrix"], dtype=float).reshape(4, 4).T
    return _trs(node.get("translation", (0, 0, 0)), node.get("rotation", (0, 0, 0, 1)), node.get("scale", (1, 1, 1)))


def _placed(doc):
    """(node, world matrix) for every node an engine would show."""
    nodes = doc.get("nodes", [])
    scenes = doc.get("scenes", [])
    roots = scenes[doc.get("scene", 0)].get("nodes", []) if scenes else []
    stack = [(i, np.identity(4)) for i in reversed(roots)]
    while stack:
        i, parent = stack.pop()
        world = parent @ _local(nodes[i])
        yield nodes[i], world
        stack.extend((c, world) for c in reversed(nodes[i].get("children", [])))


def _copies(doc, buffers, node, world):
    gpu = node.get("extensions", {}).get("EXT_mesh_gpu_instancing")
    if not gpu:
        return [world]
    got = {k: _read(doc, buffers, i) for k, i in gpu["attributes"].items() if k in ("TRANSLATION", "ROTATION", "SCALE")}
    count = doc["accessors"][next(iter(gpu["attributes"].values()))]["count"]
    # ROTATION may be stored as normalized integers.
    if "ROTATION" in got:
        got["ROTATION"] = got["ROTATION"] / np.linalg.norm(got["ROTATION"], axis=1, keepdims=True)
    return [world @ _trs(got["TRANSLATION"][i] if "TRANSLATION" in got else (0, 0, 0),
                         got["ROTATION"][i] if "ROTATION" in got else (0, 0, 0, 1),
                         got["SCALE"][i] if "SCALE" in got else (1, 1, 1)) for i in range(count)]


def _triangles(doc, mesh):
    total = 0
    for p in mesh["primitives"]:
        mode = p.get("mode", 4)
        if mode in (4, 5, 6):  # Points and lines have no triangles.
            count = doc["accessors"][p.get("indices", p["attributes"]["POSITION"])]["count"]
            # TRIANGLES uses triples. Strips and fans add one triangle per element after the first two.
            total += count // 3 if mode == 4 else max(0, count - 2)
    return total


def _points(doc, buffers, mesh, weights):
    out = []
    for p in mesh["primitives"]:
        co = _read(doc, buffers, p["attributes"]["POSITION"])
        for w, target in zip(weights or (), p.get("targets", ())):
            if w and "POSITION" in target:
                co = co + w * _read(doc, buffers, target["POSITION"])
        out.append(co)
    return np.concatenate(out) if out else np.empty((0, 3))


def measure(path, doc, posed=None):
    """Totals for the file at `path`. `posed` gives skinned meshes' corners as they stand in Blender."""
    buffers = _buffers(path, doc)
    placed, skinned = {}, 0
    for node, world in _placed(doc):
        if "mesh" not in node:
            continue
        if "skin" in node:
            skinned += 1
            placed.setdefault((node["mesh"], None), []).append(None)
            continue
        mesh = doc["meshes"][node["mesh"]]
        weights = tuple(node.get("weights") or mesh.get("weights") or ())
        placed.setdefault((node["mesh"], weights), []).extend(_copies(doc, buffers, node, world))
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    occurrences = triangles = vertices = 0
    exact = True
    seen = {}
    for (index, weights), worlds in placed.items():
        mesh = doc["meshes"][index]
        count = sum(doc["accessors"][p["attributes"]["POSITION"]]["count"] for p in mesh["primitives"])
        seen[index] = count
        occurrences += len(worlds)
        triangles += len(worlds) * _triangles(doc, mesh)
        vertices += len(worlds) * count
        if worlds[0] is None or not count:
            continue
        co = _points(doc, buffers, mesh, weights)
        if len(co) * len(worlds) > EXACT_POINTS:
            # Millions of drawn points: the corners of the mesh's own box can only be too big, never too small.
            a, b = co.min(0), co.max(0)
            co = np.array([[x, y, z] for x in (a[0], b[0]) for y in (a[1], b[1]) for z in (a[2], b[2])])
            exact = False
        for m in worlds:
            p = co @ m[:3, :3].T + m[:3, 3]
            lo, hi = np.minimum(lo, p.min(0)), np.maximum(hi, p.max(0))
    for a, b in (posed or {}).get("boxes", ()):
        lo, hi = np.minimum(lo, a), np.maximum(hi, b)
    if not np.isfinite(np.concatenate([lo, hi])).all():
        lo = hi = np.zeros(3)
    out = {"vertices": vertices, "unique_vertices": sum(seen.values()), "triangles": triangles, "meshes": len(seen),
           "occurrences": occurrences, "bounds_min": [float(v) for v in lo], "bounds_max": [float(v) for v in hi]}
    if skinned:
        out["skinned"] = {"occurrences": skinned, "bounds": f"pose at frame {posed['frame']}" if posed else "not measured"}
    if not exact:
        out["bounds_from"] = "boxes"
    return out
