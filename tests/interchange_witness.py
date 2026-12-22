"""Second opinion for tests/interchange.py. Runs in a fresh Blender process that never loads
the add-on, reads the files with the open libraries other studio tools use (OpenUSD, OpenImageIO,
OpenColorIO) or a small Alembic reader written here, and prints one line of JSON.

    blender -b --factory-startup --python tests/interchange_witness.py -- <command> <json arguments>
"""
import json
import struct
import sys

import bpy
import numpy as np

bpy.utils.expose_bundled_modules()
import OpenImageIO as oiio
import PyOpenColorIO as ocio
from pxr import Gf, Usd, UsdGeom, UsdLux, UsdShade, UsdSkel


def usd(path, frames):
    """World-space points in meters with Z up, whatever units and up axis the file uses."""
    st = Usd.Stage.Open(path)
    mpu = UsdGeom.GetStageMetersPerUnit(st)
    up = str(UsdGeom.GetStageUpAxis(st))
    if any(p.IsA(UsdSkel.Root) for p in st.Traverse()):
        st.GetSessionLayer().timeCodesPerSecond = st.GetTimeCodesPerSecond()  # or the baked poses land on other frames
        st.SetEditTarget(st.GetSessionLayer())
        UsdSkel.BakeSkinning(st.Traverse())
    turn = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]]) if up == "Y" else np.eye(3)

    def world(prim, pts, t):
        m = np.array(UsdGeom.XformCache(t).GetLocalToWorldTransform(prim))
        p = np.c_[np.asarray(pts, dtype=float), np.ones(len(pts))] @ m
        return (p[:, :3] * mpu @ turn.T).round(6).tolist()

    out = {"up": up, "mpu": mpu, "fps": st.GetTimeCodesPerSecond(), "range": [st.GetStartTimeCode(), st.GetEndTimeCode()],
           "default": st.GetDefaultPrim().GetName(), "meshes": {}, "cameras": {}, "lights": [], "materials": {}, "instances": 0}
    for p in Usd.PrimRange.Stage(st, Usd.TraverseInstanceProxies()):
        if p.IsA(UsdGeom.Mesh):
            m = UsdGeom.Mesh(p)
            out["meshes"][str(p.GetPath())] = {
                "points": {str(f): world(p, m.GetPointsAttr().Get(f), f) for f in frames},
                "counts": list(m.GetFaceVertexCountsAttr().Get() or []), "subdivision": m.GetSubdivisionSchemeAttr().Get()}
        elif p.IsA(UsdGeom.Camera):
            c = {}
            for f in frames:
                g = UsdGeom.Camera(p).GetCamera(f)
                c[str(f)] = {"fov": g.frustum and round(g.GetFieldOfView(Gf.Camera.FOVHorizontal), 4), "eye": world(p, [[0, 0, 0]], f)[0]}
            out["cameras"][str(p.GetPath())] = c
        elif p.HasAPI(UsdLux.LightAPI):
            out["lights"].append(p.GetTypeName())
        elif p.IsA(UsdShade.Shader) and UsdShade.Shader(p).GetIdAttr().Get() == "UsdPreviewSurface":
            v = p.GetAttribute("inputs:diffuseColor").Get()
            out["materials"][p.GetParent().GetName()] = [round(x, 4) for x in v] if v else None
        out["instances"] += p.IsInstance()
    return out


def abc(path, count):
    """Every array of `count` float3 values in an Alembic (Ogawa) file, in file order, plus the up axis they imply."""
    raw = open(path, "rb").read()
    assert raw[:5] == b"Ogawa" and raw[5] == 0xFF, "not a finished Alembic file"
    found, seen = [], set()

    def group(at):
        n, = struct.unpack_from("<Q", raw, at)
        for child in struct.unpack_from(f"<{n}Q", raw, at + 8):
            data, pos = child >> 63, child & ((1 << 63) - 1)
            if not pos or pos in seen:
                continue
            seen.add(pos)
            if data:
                size, = struct.unpack_from("<Q", raw, pos)
                if size == 16 + 12 * count:  # 16-byte key, then the values
                    found.append(np.frombuffer(raw, "<f4", 3 * count, pos + 24).reshape(-1, 3).round(6).tolist())
            else:
                group(pos)

    group(struct.unpack_from("<Q", raw, 8)[0])
    return {"arrays": found}


def _parts(path):
    parts, i = {}, 0
    f = oiio.ImageInput.open(path)
    while f.seek_subimage(i, 0):
        s = f.spec()
        px = np.asarray(f.read_image(i, 0, 0, s.nchannels, oiio.FLOAT)).reshape(s.height, s.width, s.nchannels)
        for c, n in enumerate(s.channelnames):
            parts[n] = px[..., c]
        meta = {a.name: a.value for a in s.extra_attribs if isinstance(a.value, (str, int, float))}
        fmt = str(s.format)
        i += 1
    return parts, meta, fmt


def _rgb(parts, prefix):
    return np.stack([parts[f"{prefix}.{c}"] for c in "RGB"], -1)


def exr(path):
    parts, meta, fmt = _parts(path)
    return {"channels": sorted(parts), "space": meta.get("colorInteropID"), "compression": meta.get("compression"), "type": fmt,
            "means": {n: float(a.mean()) for n, a in parts.items()}, "finite": all(bool(np.isfinite(a).all()) for a in parts.values())}


def over(path, front, back, full):
    """Largest and mean gap between front-over-back and the picture rendered in one go."""
    parts, _m, _f = _parts(path)
    f, b, t = (_rgb(parts, x + ".Combined") for x in (front, back, full))
    d = np.abs(f + b * (1 - parts[front + ".Combined.A"][..., None]) - t)
    return {"mean": float(d.mean()), "p99": float(np.quantile(d, 0.99)), "front_covers": float(parts[front + ".Combined.A"].mean())}


def light_sum(path, layer, groups):
    parts, _m, _f = _parts(path)
    whole = _rgb(parts, layer + ".Combined")
    total = sum(_rgb(parts, f"{layer}.Combined_{g}") for g in groups)
    return {"mean": float(np.abs(whole - total).mean()), "level": float(whole.mean()),
            "each": {g: float(_rgb(parts, f"{layer}.Combined_{g}").mean()) for g in groups}}


def _pixels(path):
    b = oiio.ImageBuf(path)
    return np.asarray(b.get_pixels(oiio.FLOAT)).reshape(b.spec().height, b.spec().width, -1)


def pixels(path):
    p, s = _pixels(path), oiio.ImageBuf(path).spec()
    return {"size": [s.width, s.height], "channels": s.nchannels, "type": str(s.format), "bits": s.get_int_attribute("oiio:BitsPerSample"),
            "space": s.get_string_attribute("colorInteropID") or s.get_string_attribute("oiio:ColorSpace"),
            "values": p.reshape(-1, p.shape[-1])[:64].round(6).tolist()}


def means(path):
    p = _pixels(path)[..., :3]
    h, w = p.shape[0] // 4, p.shape[1] // 4
    return {"mean": float(p.mean()), "corners": [float(p[-h:, :w].mean()), float(p[-h:, -w:].mean())]}


def diff(a, b):
    x, y = _pixels(a)[..., :3], _pixels(b)[..., :3]
    return {"max": float(np.abs(x - y).max()), "mean": float(np.abs(x - y).mean())}


def ramp(path, size=16):
    """A float EXR of known scene values: near black, mid gray, bright and saturated."""
    rng = np.random.default_rng(7)
    px = np.exp(rng.uniform(-6, 2.5, (size, size, 3))).astype(np.float32)
    px[0, 0], px[0, 1], px[0, 2] = (0.18, 0.18, 0.18), (1, 0, 0), (0, 0, 0)
    spec = oiio.ImageSpec(size, size, 3, "float")
    spec.attribute("colorInteropID", "lin_rec709_scene")
    out = oiio.ImageOutput.create(path)
    out.open(path, spec)
    out.write_image(px)
    out.close()
    return {"values": px.reshape(-1, 3)[:64].round(6).tolist()}


def veil(path):
    """Mid gray behind a soft edge: the color is the same everywhere, only the alpha changes."""
    a = np.linspace(0.05, 1, 64, dtype=np.float32).reshape(8, 8)
    px = np.dstack([a * 0.18, a * 0.18, a * 0.18, a])
    out = oiio.ImageOutput.create(path)
    out.open(path, oiio.ImageSpec(8, 8, 4, "float"))
    out.write_image(np.ascontiguousarray(px))
    out.close()
    return {}


def cube(path, lut, to):
    """Apply a .cube with our own trilinear lookup (no OpenColorIO) and compare with another tool's result."""
    rows, n = [], 0
    for line in open(lut):
        w = line.split()
        if w and w[0] == "LUT_3D_SIZE":
            n = int(w[1])
        elif len(w) == 3 and w[0][0] in "-0123456789.":
            rows.append([float(x) for x in w])
    table = np.array(rows).reshape(n, n, n, 3)  # blue slowest, red fastest
    src = np.clip(_pixels(path)[..., :3], 0, 1).astype(float) * (n - 1)
    lo = np.minimum(src.astype(int), n - 2)
    t = src - lo
    acc = 0
    for corner in range(8):
        o = np.array([corner & 1, corner >> 1 & 1, corner >> 2 & 1])
        w = np.where(o, t, 1 - t).prod(-1)[..., None]
        i = lo + o
        acc = acc + w * table[i[..., 2], i[..., 1], i[..., 0]]
    d = np.abs(acc - _pixels(to)[..., :3])
    return {"size": n, "rows": len(rows), "max": float(d.max()), "mean": float(d.mean())}


def cube_file(path, size, gain):
    """A client's LUT: a known gain per channel, clipped at 1."""
    with open(path, "w") as f:
        f.write(f'TITLE "client"\nLUT_3D_SIZE {size}\n')
        for b in range(size):
            for g in range(size):
                for r in range(size):
                    f.write(" ".join(f"{min(1, v / (size - 1) * k):.6f}" for v, k in zip((r, g, b), gain)) + "\n")
    return {}


def show(image, out, display, view, look, space):
    """What Blender itself writes when it saves this picture through a view."""
    s = bpy.context.scene
    im = bpy.data.images.load(image)
    im.colorspace_settings.name = space
    s.display_settings.display_device = display
    s.view_settings.view_transform = view
    s.view_settings.look = look
    s.render.dither_intensity = 0
    f = s.render.image_settings
    f.media_type, f.file_format, f.color_mode, f.color_depth = "IMAGE", "TIFF", "RGB", "16"
    im.save_render(out, scene=s)
    return {}


def studio(blend, image, out, view, look):
    """Open a scene from a color folder the way a colleague would, with no settings from us."""
    bpy.ops.wm.open_mainfile(filepath=blend)
    c = bpy.data.colorspace
    r = {"source": c.ocio_config_source, "failed": c.is_failed_opencolorio_config, "missing": c.is_missing_opencolorio_config,
         "objects": sorted(o.name for o in bpy.data.objects)}
    show(image, out, "sRGB", view, look, "Linear Rec.709")
    return r


def aces(path, to):
    """Rec.709 to AP1 or AP0 with the matrix worked out here from the published primaries (Bradford), against a file."""
    def rgb_xyz(prims, white):
        m = np.array([[x / y, 1, (1 - x - y) / y] for x, y in prims]).T
        w = np.array([white[0] / white[1], 1, (1 - sum(white)) / white[1]])
        return m * np.linalg.solve(m, w), w

    a, wa = rgb_xyz([(0.64, 0.33), (0.3, 0.6), (0.15, 0.06)], (0.3127, 0.3290))
    p = {"ACEScg": [(0.713, 0.293), (0.165, 0.830), (0.128, 0.044)], "ACES2065-1": [(0.7347, 0.2653), (0, 1), (0.0001, -0.077)]}
    prims, name = p[to[1]], to[0]
    b, wb = rgb_xyz(prims, (0.32168, 0.33767))
    brad = np.array([[0.8951, 0.2664, -0.1614], [-0.7502, 1.7135, 0.0367], [0.0389, -0.0685, 1.0296]])
    adapt = np.linalg.inv(brad) @ np.diag((brad @ wb) / (brad @ wa)) @ brad
    m = np.linalg.inv(b) @ adapt @ a
    want = _pixels(path)[..., :3] @ m.T
    d = np.abs(want - _pixels(name)[..., :3]) / np.maximum(np.abs(want), 0.01)
    return {"relative": float(d.max())}


def scene_points(blend, frames):
    """World points of every mesh in a .blend, for comparing an import with its source."""
    bpy.ops.wm.open_mainfile(filepath=blend)
    s, out = bpy.context.scene, {}
    for f in frames:
        s.frame_set(f)
        dg = bpy.context.evaluated_depsgraph_get()
        for o in s.objects:
            if o.type == "MESH":
                e = o.evaluated_get(dg)
                out.setdefault(o.name, {})[str(f)] = [[round(x, 6) for x in e.matrix_world @ v.co] for v in e.data.vertices]
    return {"meshes": out, "range": [s.frame_start, s.frame_end], "fps": s.render.fps, "view": s.view_settings.view_transform}


command, args = sys.argv[sys.argv.index("--") + 1:][:2]
print("WITNESS " + json.dumps(globals()[command](**json.loads(args))))
