"""Layout toolset, part four: a sheet to judge the work by.

The same cameras, drawn several ways: finished, as clay, as wire, with faces the
wrong way round in red, with a checker on the UV map. Each tile is kept clean as a
file of its own and labelled only on the sheet. What a sheet shows a person, the
reply says in words: inverted faces, pictures that are missing, a loop that jumps.
The scene, its camera and its view are put back.
"""

import json
import os
import shutil
import tempfile

import bpy
import numpy as np

from . import layout_geo as G
from . import ops
from .ops import OpError, _choice, _int, _name, _scene, progress
from .ops_framing import cameras, cycles, quiet, size_of
from .ops_handoff import _Saved

PASSES = ("picture", "clay", "wire", "normals", "uv", "material", "viewport")
TITLES = {"picture": "finished picture", "clay": "clay", "wire": "wire", "normals": "normals: red = back", "uv": "UVs: magenta = none", "material": "materials in plain light"}
BAND = 22


# ---------------------------------------------------------------- drawing

def _paint(kind):
    """A material that shows one thing about a surface."""
    m = bpy.data.materials.new(f"bgmcp review {kind}")
    if m.node_tree is None:
        m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()

    def node(t, **kw):
        n = nt.nodes.new(t)
        for k, v in kw.items():
            setattr(n, k, v)
        return n
    end = node("ShaderNodeOutputMaterial")
    link = nt.links.new
    if kind == "clay":
        d = node("ShaderNodeBsdfDiffuse")
        d.inputs["Color"].default_value = (0.62, 0.6, 0.57, 1)
        link(d.outputs[0], end.inputs[0])
        return m
    glow = node("ShaderNodeEmission")
    link(glow.outputs[0], end.inputs[0])
    face = node("ShaderNodeLayerWeight")
    if kind == "wire":
        w = node("ShaderNodeWireframe", use_pixel_size=True)
        w.inputs["Size"].default_value = 0.7
        mix = node("ShaderNodeMix", data_type="RGBA")
        mix.inputs[6].default_value, mix.inputs[7].default_value = (0.75, 0.77, 0.8, 1), (0.01, 0.02, 0.05, 1)
        link(w.outputs[0], mix.inputs[0])
        link(mix.outputs[2], glow.inputs["Color"])
    elif kind == "normals":
        g = node("ShaderNodeNewGeometry")
        mix = node("ShaderNodeMix", data_type="RGBA")
        mix.inputs[6].default_value, mix.inputs[7].default_value = (0.12, 0.3, 0.75, 1), (0.9, 0.02, 0.01, 1)
        link(g.outputs["Backfacing"], mix.inputs[0])
        link(mix.outputs[2], glow.inputs["Color"])
        dim = node("ShaderNodeMath", operation="MULTIPLY_ADD")
        dim.inputs[1].default_value, dim.inputs[2].default_value = -0.7, 1.0
        link(face.outputs["Facing"], dim.inputs[0])
        link(dim.outputs[0], glow.inputs["Strength"])
    elif kind == "uv":
        uv = node("ShaderNodeUVMap")
        check = node("ShaderNodeTexChecker")
        check.inputs["Scale"].default_value = 16
        check.inputs["Color1"].default_value, check.inputs["Color2"].default_value = (0.8, 0.8, 0.78, 1), (0.05, 0.16, 0.3, 1)
        size = node("ShaderNodeVectorMath", operation="LENGTH")
        none = node("ShaderNodeMath", operation="LESS_THAN")
        none.inputs[1].default_value = 1e-9
        mix = node("ShaderNodeMix", data_type="RGBA")
        mix.inputs[7].default_value = (1, 0, 1, 1)
        link(uv.outputs[0], check.inputs["Vector"])
        link(uv.outputs[0], size.inputs[0])
        link(size.outputs["Value"], none.inputs[0])
        link(none.outputs[0], mix.inputs[0])
        link(check.outputs["Color"], mix.inputs[6])
        link(mix.outputs[2], glow.inputs["Color"])
    return m


def _white():
    w = bpy.data.worlds.new("bgmcp review light")
    if w.node_tree is None:
        w.use_nodes = True
    for n in w.node_tree.nodes:
        if n.type == "BACKGROUND":
            n.inputs["Color"].default_value, n.inputs["Strength"].default_value = (0.9, 0.93, 1, 1), 1.0
    return w


def _shoot(scene, cam, kind, path, wide, tall, samples):
    """One clean tile. Everything touched goes back, the helpers are removed."""
    vl, sv, mine, light = bpy.context.view_layer, _Saved(), None, None
    try:
        quiet(sv, scene, cam, wide, tall)
        i = scene.render.image_settings
        if hasattr(i, "media_type"):
            i.media_type = "IMAGE"
        i.file_format, i.color_mode, i.color_depth = "PNG", "RGB", "8"
        scene.render.filepath = path
        if kind == "viewport" and not bpy.app.background:
            bpy.ops.render.opengl(write_still=True, view_context=False)
            return "viewport"
        if kind == "viewport":
            kind = "material"
        cycles(sv, scene, samples if kind in ("picture", "material", "clay") else 16, 4 if kind in ("picture", "material") else 1)
        if kind == "picture":
            if cam.data.dof:
                cam.data.dof.use_dof = next(v for o, k, v in sv.items if o == cam.data.dof and k == "use_dof")
        if kind in ("picture", "clay", "material"):
            scene.cycles.use_denoising = True
        if kind != "picture":
            light = _white()
            sv.set(scene, "world", light)
            for o in scene.objects:
                if o.type == "LIGHT" and not o.hide_render:
                    sv.set(o, "hide_render", True)
            for k, v in (("view_transform", "Standard"), ("look", "None"), ("exposure", 0.0), ("gamma", 1.0)):
                sv.set(scene.view_settings, k, v)
        if kind in ("clay", "wire", "normals", "uv"):
            mine = _paint(kind)
            sv.set(vl, "material_override", mine)
            for o in scene.objects:  # painted, a box of fog would be a wall in front of everything
                if o.type in G.SOLID and not o.hide_render and G.only_mist(o):
                    sv.set(o, "hide_render", True)
        bpy.ops.render.render(write_still=True)
        return "render"
    finally:
        sv.restore()
        if mine:
            bpy.data.materials.remove(mine)
        if light:
            bpy.data.worlds.remove(light)


def _load(path):
    """Rows from the top, as stored."""
    img = bpy.data.images.load(path, check_existing=False)
    try:
        img.colorspace_settings.name = "Non-Color"
        w, h = img.size
        px = np.empty(w * h * 4, np.float32)
        img.pixels.foreach_get(px)
    finally:
        bpy.data.images.remove(img)
    return px.reshape(h, w, 4)[::-1, :, :3].copy()


def _store(px, path):
    h, w = px.shape[:2]
    img = bpy.data.images.new("bgmcp review", w, h, alpha=False)
    try:
        img.colorspace_settings.name = "Non-Color"
        img.pixels.foreach_set(np.concatenate([px, np.ones((h, w, 1), px.dtype)], 2)[::-1].astype(np.float32).ravel())
        img.filepath_raw, img.file_format = path, "PNG"
        img.save()
    finally:
        bpy.data.images.remove(img)


def _write_words(path, words):
    """Labels on a finished sheet. Works with nothing on screen."""
    import blf
    import imbuf
    ib = imbuf.load(path)
    tall = ib.size[1]
    blf.size(0, 13)
    blf.color(0, 0.93, 0.94, 0.96, 1)
    with blf.bind_imbuf(0, ib):
        for x, y, text, room in words:
            while text and blf.dimensions(0, text)[0] > room:
                text = text[:-2] + "…" if len(text) > 2 else ""
            blf.position(0, x, tall - y, 0)
            blf.draw_buffer(0, text)
    imbuf.write(ib, filepath=path)


def _sheet(rows, path):
    """Rows of (label, picture) on one dark page."""
    pad = 6
    wide = max(sum(p.shape[1] + pad for _l, p in r) for r in rows) + pad
    tall = sum(max(p.shape[0] for _l, p in r) + BAND + pad for r in rows) + pad
    if wide * tall > 80_000_000:
        raise OpError("that sheet is too large; ask for fewer cameras or passes, or a smaller width")
    page = np.full((tall, wide, 3), 0.09, np.float32)
    words, y = [], pad
    for r in rows:
        x = pad
        for label, p in r:
            words.append((x + 2, y + 15, label, p.shape[1] - 4))
            page[y + BAND:y + BAND + p.shape[0], x:x + p.shape[1]] = p
            x += p.shape[1] + pad
        y += max(p.shape[0] for _l, p in r) + BAND + pad
    _store(page, path)
    _write_words(path, words)
    return [wide, tall]


def _part(px, box):
    h, w = px.shape[:2]
    x0, y0, x1, y1 = (round(v / 100 * s) for v, s in zip(box, (w, h, w, h)))
    if x1 - x0 < 2 or y1 - y0 < 2:
        raise OpError(f"crop {box} is empty; it is [left, top, right, bottom] in percent")
    return px[y0:y1, x0:x1]


def _grow(px, wide):
    k = max(1, wide // px.shape[1])
    return px.repeat(k, 0).repeat(k, 1)


# ---------------------------------------------------------------- finding

def _volumes(co, tri, piece, n):
    """Signed volume of each closed piece: below zero when its faces look inwards."""
    a, b, c = (co[tri[:, i]] for i in range(3))
    return np.bincount(piece, np.einsum("ij,ij->i", a, np.cross(b, c)) / 6, n)


def _faces(items):
    """Closed surfaces with faces that look inwards. Every joined piece is judged alone: planks that overlap in one mesh are not a fault."""
    out = []
    for t in items:
        if not t.geo.closed or len(t.tri) > 400_000:
            continue
        co, tri = t.geo.co - t.geo.co.mean(0), t.geo.tri
        names, piece = np.unique(t.geo.pieces[tri[:, 0]], return_inverse=True)
        n = len(names)
        edges = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
        # In a sound surface two neighbours run along their shared edge in opposite directions.
        order = np.lexsort(np.sort(edges, axis=1).T)
        same = (edges[order[::2]] == edges[order[1::2]]).all(1)
        torn = np.zeros(n, bool)
        torn[np.tile(piece, 3)[order[::2]][same]] = True
        volume = _volumes(co, tri, piece, n)
        size = np.bincount(piece, minlength=n)
        wrong = np.zeros(n)
        turned = np.flatnonzero((volume < 0) & ~torn)
        if len(turned):
            lo, hi = np.full((n, 3), np.inf), np.full((n, 3), -np.inf)
            np.minimum.at(lo, piece, co[tri].min(1))
            np.maximum.at(hi, piece, co[tri].max(1))
        for k in turned[:400]:
            # The inner skin of a hollow thing rightly looks at the hollow.
            round_it = ((lo < lo[k]) & (hi > hi[k])).all(1)
            if round_it.any():
                shell = G.BVHTree.FromPolygons(co.tolist(), tri[round_it[piece]].tolist())
                if G.inside(co[np.unique(tri[piece == k])][:12], shell, 2 * float(np.linalg.norm(np.ptp(co, axis=0)))).all():
                    continue
            wrong[k] = size[k]
        for k in np.flatnonzero(torn)[:400]:
            faces = tri[piece == k]
            a, b, c = (co[faces[:, i]] for i in range(3))
            way = np.cross(b - a, c - a)
            long = np.linalg.norm(way, axis=1)
            pick = np.flatnonzero(long > 1e-12)
            pick = pick[:: max(1, len(pick) // 600)]
            way = way[pick] / long[pick, None]
            span = float(np.linalg.norm(np.ptp(a, axis=0)))
            tree, mid = G.BVHTree.FromPolygons(co.tolist(), faces.tolist()), (a + b + c)[pick] / 3
            bad = G.inside(mid + way * span * 1e-4, tree, span * 4)
            # A single slanted ray can slip through a seam; a face counts only if the ray from its other side agrees.
            bad &= ~G.inside(mid - way * span * 1e-4, tree, span * 4)
            wrong[k] = bad.mean() * size[k] if len(pick) else 0
        if wrong.any():
            row = {"kind": "inside_out", "object": t.source.name, "share_of_faces": round(float(wrong.sum() / len(tri)), 3)}
            if n > 1:
                row.update(pieces=n, pieces_with_it=int((wrong > 0).sum()))
            out.append(row)
    return out


def _maps(items):
    """Pictures a material asks for that are not there, and pictures laid on a surface without UVs."""
    out, done = [], set()

    def walk(tree, mat, seen):
        for n in tree.nodes:
            if n.type == "GROUP" and n.node_tree and n.node_tree not in seen:
                walk(n.node_tree, mat, {*seen, n.node_tree})
            if n.type not in ("TEX_IMAGE", "TEX_ENVIRONMENT") or n.mute:
                continue
            used = any(o.is_linked for o in n.outputs)
            if not used:
                continue
            img = n.image
            if img is None:
                out.append({"kind": "missing_map", "material": mat.name, "node": n.name, "say": "the node has no picture"})
            elif img.source in ("FILE", "SEQUENCE", "MOVIE") and not img.packed_file and not img.packed_files:
                file = bpy.path.abspath(img.filepath, library=img.library)
                there = os.path.exists(file) if img.source == "FILE" else os.path.isdir(os.path.dirname(file))
                if not there:
                    out.append({"kind": "missing_map", "material": mat.name, "node": n.name, "image": img.name, "say": "its file is not there"})
    for t in items:
        o = t.source
        if o.name in done:
            continue
        done.add(o.name)
        mats = {s.material for s in o.material_slots if s.material and s.material.node_tree}
        for m in mats:
            if m.name not in {r.get("material") for r in out}:
                walk(m.node_tree, m, set())
            flat = [n for n in m.node_tree.nodes if n.type == "TEX_IMAGE" and n.image and any(x.is_linked for x in n.outputs) and (not n.inputs["Vector"].is_linked or n.inputs["Vector"].links[0].from_node.type == "UVMAP")]
            if flat and o.type == "MESH" and not o.data.uv_layers and not any(k.type == "NODES" for k in o.modifiers):
                out.append({"kind": "no_uvs", "object": o.name, "material": m.name, "say": "a picture is laid on it but it has no UV map"})
    for r in out:
        if "material" in r and "object" not in r:
            r["objects"] = [t.source.name for t in items if t.copy_of is None and any(s.material and s.material.name == r["material"] for s in t.source.material_slots)][:10]
    return out


def _loop(scene, first, last):
    """Does the motion run on from the last frame into the first? Measured on points of every surface that moves."""
    count = last - first + 1
    if count < 4:
        raise OpError("a loop needs at least 4 frames")
    if count > 600:
        raise OpError("a loop of more than 600 frames is too long to measure in one call")
    now = (scene.frame_current, scene.frame_subframe)
    names = [t.name for t in G.things(copies=False)[0]]
    if len(names) > 400:
        raise OpError("too many objects to follow; hide what does not move")
    path, pick, bad = {n: [] for n in names}, {}, set()
    try:
        for f in range(first, last + 1):
            scene.frame_set(f)
            deps = bpy.context.evaluated_depsgraph_get()
            for n in names:
                if n in bad:
                    continue
                o = bpy.data.objects[n]
                t = G.Thing(n, o, o.evaluated_get(deps).matrix_world)
                if not t.geo:
                    bad.add(n)
                    continue
                if n not in pick:
                    pick[n] = (len(t.co), np.unique(np.linspace(0, len(t.co) - 1, 1500).astype(int)))
                if pick[n][0] != len(t.co):
                    bad.add(n)
                    continue
                path[n].append(t.co[pick[n][1]])
    finally:
        scene.frame_set(now[0], subframe=now[1])
    out, moving, same = [], 0, True
    for n in names:
        if n in bad:
            continue
        p = np.array(path[n])
        size = max(1e-6, float(np.linalg.norm(np.ptp(p[0], axis=0))))
        if np.abs(p - p[0]).max() < 1e-5 * size:
            continue
        moving += 1
        if np.linalg.norm(p[-1] - p[0], axis=1).max() < 1e-4 * size:
            p = p[:-1]  # the last frame is the first one again
        else:
            same = False
        step = np.linalg.norm(np.roll(p, -1, 0) - p, axis=2)
        most = step[:-1].max(0)
        over = step[-1] - np.maximum(1.5 * most, 0.002 * size)
        if over.max() > 0:
            v = int(np.argmax(over))
            row = {"kind": "loop_jumps", "object": n, "distance_m": round(float(step[-1][v]), 4), "usual_step_m": round(float(most[v]), 4), "between_frames": [last, first],
                   "at": G.r3(p[-1][v]), "share_of_points": round(float((over > 0).mean()), 3)}
            part = _group_at(bpy.data.objects[n], int(pick[n][1][v]))
            if part:
                row["part"] = part
            if (over > 0).all():
                row["say"] = "all of it jumps, so it may be travel that a game adds itself"
            out.append(row)
            continue
        turn = np.linalg.norm(np.roll(p, -1, 0) - 2 * p + np.roll(p, 1, 0), axis=2)
        seam, inner = np.maximum(turn[0], turn[-1]), turn[1:-1].max(0)
        over = seam - np.maximum(3 * inner, 0.004 * size)
        if over.max() > 0:
            v = int(np.argmax(over))
            row = {"kind": "loop_jerks", "object": n, "between_frames": [last, first], "at": G.r3(p[0][v]), "say": "the place fits but the speed changes at once"}
            part = _group_at(bpy.data.objects[n], int(pick[n][1][v]))
            out.append({**row, **({"part": part} if part else {})})
    return out, {"frames": [first, last], "moving_objects": moving, "last_frame_repeats_first": bool(moving and same), **({"not_followed": sorted(bad)[:10]} if bad else {})}


def _group_at(o, i):
    """The bone or vertex group that holds a point, if the points still match the mesh."""
    if o.type != "MESH" or not o.vertex_groups or i >= len(o.data.vertices):
        return None
    got = sorted(o.data.vertices[i].groups, key=lambda g: -g.weight)
    return o.vertex_groups[got[0].group].name if got else None


# ---------------------------------------------------------------- the tool

def _pose(scene, cam):
    return {"matrix": [round(float(v), 6) for r in cam.matrix_world for v in r], "type": cam.data.type, "lens": round(cam.data.lens, 4), "ortho_scale": round(cam.data.ortho_scale, 5),
            "shift": [round(cam.data.shift_x, 5), round(cam.data.shift_y, 5)]}


def _folder(name):
    base = os.path.realpath(ops.WORKSPACE)
    path = os.path.join(base, "review", name)
    if os.path.realpath(path) != path:
        raise OpError("the review folder is a link that leads elsewhere")
    return path


def op_review_sheet(args):
    scene = _scene()
    name = _name(args, "name", required=False) or "review"
    if not all(c.isalnum() or c in "_-" for c in name):
        raise OpError("name takes letters, digits, - and _")
    kinds = args.get("passes") or ["picture", "clay", "wire", "normals", "uv"]
    for k in kinds:
        if k not in PASSES:
            raise OpError(f"passes are {', '.join(PASSES)}")
    cams = cameras(args, scene)
    wide, tall = size_of(scene, _int(args, "width", 480, 64, 2048))
    samples = _int(args, "samples", 32, 1, 1024)
    strip = args.get("strip")
    crops = args.get("crops") or []
    before = args.get("before")
    if crops and not before:
        raise OpError("crops compare with an earlier review; give its name in before")
    if before == name:
        raise OpError("before must be another review than the one being made")
    old = None
    if before:
        if not all(c.isalnum() or c in "_-" for c in before):
            raise OpError("before takes the name of an earlier review")
        try:
            with open(os.path.join(_folder(before), "review.json"), encoding="utf-8") as f:
                old = json.load(f)
        except (OSError, ValueError):
            raise OpError(f"no review called {before!r} in this workspace") from None
        if "picture" not in kinds:
            kinds = ["picture", *kinds]
    pictures = len(cams) * len(kinds) + (_int(strip, "count", 8, 2, 24) if strip else 0)
    if pictures > 60:
        raise OpError(f"that is {pictures} pictures; ask for 60 at most")
    now = (scene.frame_current, scene.frame_subframe)
    if "frame" in args:
        scene.frame_set(_int(args, "frame", 1, -100000, 110000))
    frame = scene.frame_current
    work = tempfile.mkdtemp(prefix="bgmcp-review-")
    rows, tiles, evidence, found, compared, loop = [], {}, set(), [], [], None
    try:
        for cam in cams:
            row = []
            for k in kinds:
                progress(f"{cam.name}: {k}")
                file = f"{_safe(cam.name)}-{k}.png"
                got = _shoot(scene, cam, k, os.path.join(work, file), wide, tall, samples)
                evidence.add(got)
                title = ("viewport" if got == "viewport" else "offscreen render, not the viewport") if k == "viewport" else TITLES[k]
                row.append((f"{cam.name}  {_mm(cam)}  {title}", _load(os.path.join(work, file))))
                tiles.setdefault(cam.name, {})[k] = file
            rows.append(row)
        items = [t for t in G.things()[0]]
        single = {t.source.name: t for t in items}
        found += _faces(single.values()) if args.get("find", True) else []
        found += _maps(list(items)) if args.get("find", True) else []
        if old:
            more, compared = _compare(old, before, tiles, cams, scene, work, crops, (wide, tall))
            rows += more
        if strip:
            more, bad, loop = _strip(strip, scene, cams[0], work, wide, tall, samples)
            rows += more
            found += bad
        size = _sheet(rows, os.path.join(work, "sheet.png"))
        book = {"kind": "bgmcp-review", "version": 1, "frame": frame, "size": [wide, tall], "tiles": tiles, "cameras": {c.name: _pose(scene, c) for c in cams}, "evidence": sorted(evidence), "found": found}
        with open(os.path.join(work, "review.json"), "w", encoding="utf-8") as f:
            json.dump(book, f, indent=1)
        folder = _folder(name)
        os.makedirs(folder, exist_ok=True)
        for f in os.listdir(work):
            shutil.move(os.path.join(work, f), os.path.join(folder, f))
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if (scene.frame_current, scene.frame_subframe) != now:
            scene.frame_set(now[0], subframe=now[1])
    out = {"sheet": os.path.join(folder, "sheet.png"), "sheet_size": size, "folder": folder, "tiles": tiles, "frame": frame,
           "evidence": "Blender's own viewport for the viewport tiles, offscreen renders for the rest" if "viewport" in evidence else "offscreen renders; no viewport was open to photograph" if bpy.app.background else "offscreen renders",
           "ok": not found, "found": found[:60]}
    if compared:
        out["compared"] = compared
    if loop:
        out["loop"] = loop
    if args.get("preview"):
        out["preview"] = ops._write_preview(out["sheet"], ops._path(args, "preview", (".png",)), _int(args, "preview_size", 1024, 32, 1024))
    return out


def _safe(n):
    return "".join(c if c.isalnum() or c in "_-" else "_" for c in n)


def _mm(cam):
    return f"{cam.data.lens:g} mm" if cam.data.type == "PERSP" else f"{cam.data.ortho_scale:g} m wide"


def _compare(old, before, tiles, cams, scene, work, crops, size):
    rows, out = [], []
    for cam in cams:
        file = old["tiles"].get(cam.name, {}).get("picture")
        if not file or os.path.basename(file) != file:
            out.append({"camera": cam.name, "say": f"{before} has no picture from it"})
            continue
        was, now = _load(os.path.join(_folder(before), file)), _load(os.path.join(work, tiles[cam.name]["picture"]))
        if was.shape != now.shape:
            out.append({"camera": cam.name, "say": f"{before} was drawn at {was.shape[1]}x{was.shape[0]}, this one at {now.shape[1]}x{now.shape[0]}; use the same width"})
            continue
        pose = _pose(scene, cam)
        drift = [k for k in pose if pose[k] != old["cameras"][cam.name][k]]
        for c in crops or [{"box_percent": [0, 0, 100, 100]}]:
            a, b = _part(was, c["box_percent"]), _part(now, c["box_percent"])
            off = np.abs(a - b).max(2)
            row = {"camera": cam.name, "box_percent": c["box_percent"], "changed_share": round(float((off > 0.06).mean()), 4), "mean_difference": round(float(off.mean()), 4)}
            if drift:
                row["camera_changed"] = drift
            out.append(row)
            label = c.get("name") or f"{cam.name} {c['box_percent']}"
            grow = size[0] if crops else 1
            rows.append([(f"{label}: {before}", _grow(a, grow)), (f"{label}: now", _grow(b, grow)),
                         ("difference" + (" (the camera moved)" if drift else ""), _grow(np.repeat(np.clip(off * 3, 0, 1)[:, :, None], 3, 2), grow))])
    return rows, out


def _strip(strip, scene, cam, work, wide, tall, samples):
    first, last = _int(strip, "start", scene.frame_start, -100000, 110000), _int(strip, "end", scene.frame_end, -100000, 110000)
    if last <= first:
        raise OpError("strip needs an end after its start")
    count = min(_int(strip, "count", 8, 2, 24), last - first + 1)
    kind = _choice(strip, "pass", "clay", ("picture", "clay", "material"))
    bad, loop = _loop(scene, first, last) if strip.get("loop") else ([], None)
    now, row = (scene.frame_current, scene.frame_subframe), []
    w, h = wide // 2, tall // 2
    try:
        for f in sorted({round(v) for v in np.linspace(first, last, count)}):
            progress(f"strip, frame {f}")
            scene.frame_set(f)
            file = os.path.join(work, f"strip-{f:05d}.png" if f >= 0 else f"strip-m{-f:05d}.png")
            _shoot(scene, cam, kind, file, w, h, max(8, samples // 2))
            row.append((f"frame {f}", _load(file)))
    finally:
        scene.frame_set(now[0], subframe=now[1])
    lines = [row[i:i + 8] for i in range(0, len(row), 8)]
    return lines, bad, loop


OPS = {"review_sheet": op_review_sheet}
