"""Read a hero object's file with Blender alone: every node, wire, driver, point, UV and painted value, as JSON.

    blender -b --factory-startup --python-exit-code 1 -P tests/editable/hero_read.py -- FILE.blend OUT.json [PICTURE.png]

Nodes that carry the custom property bgmcp_look were put in by the tool. They are listed apart, and wires are followed
through them, so what is left is the artist's own setup. Shares no code with the add-on.
"""
import hashlib
import json
import sys

import bpy
import numpy as np

src, out, *pic = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=src, use_scripts=False)
assert "gpu_mcp_bridge" not in sys.modules


def sha(a):
    return hashlib.sha256(a.tobytes()).hexdigest()[:20]


def value(s):
    return [round(v, 6) for v in s.default_value] if s.type in ("RGBA", "VECTOR") else round(s.default_value, 6)


def look(m):
    t = m.node_tree
    ours = {n.name for n in t.nodes if n.get("bgmcp_look")}
    own, wires = {}, {}
    for n in t.nodes:
        row = {"at": [round(v, 3) for v in n.location], "in": frame(n), "values": [[s.identifier, value(s)] for s in n.inputs if s.type in ("RGBA", "VECTOR", "VALUE", "INT")]}
        for p in n.bl_rna.properties:
            if p.type in ("INT", "FLOAT", "STRING", "ENUM", "BOOLEAN") and not getattr(p, "is_array", False) and p.identifier != "select":
                row[p.identifier] = str(getattr(n, p.identifier))
        if n.type == "VALTORGB":
            row["ramp"] = [[round(e.position, 6), *[round(v, 6) for v in e.color]] for e in n.color_ramp.elements]
        if n.type == "TEX_IMAGE":
            a = np.empty(len(n.image.pixels), np.float32)
            n.image.pixels.foreach_get(a)
            row["image"] = [n.image.name, sha(a)]
        own[n.name] = row
        for s in n.inputs:
            for lk in s.links:
                while lk is not None and lk.from_node.name in ours and n.name not in ours:
                    lk = next(iter(lk.from_node.inputs["From"].links), None)
                if lk is not None and n.name not in ours:
                    wires[f"{n.name}/{s.identifier}"] = [lk.from_node.name, lk.from_socket.identifier]
    a = t.animation_data
    return {"nodes": {k: v for k, v in own.items() if k not in ours}, "wires": wires, "drivers": [[d.data_path, d.driver.expression] for d in a.drivers] if a else [],
            "added": {k: dict(v["values"]) | {"label": v["label"], "sliders": {s.name: value(s) for s in t.nodes[k].inputs}} for k, v in own.items() if k in ours}, "users": m.users, "fake": m.use_fake_user}


def frame(n):
    return n.parent.name if n.parent else ""


def thing(o):
    row = {"place": [round(v, 6) for r in o.matrix_world for v in r], "wears": [[s.link, s.material.name if s.material else None] for s in o.material_slots], "modifiers": [[m.name, m.type] for m in o.modifiers]}
    if o.type == "MESH":
        for key, store, field, k in (("points", o.data.vertices, "co", 3), ("uv", o.data.uv_layers[0].uv if o.data.uv_layers else [], "vector", 2), ("grime", o.data.attributes["grime"].data if "grime" in o.data.attributes else [], "value", 1)):
            a = np.empty(len(store) * k, np.float32)
            if len(store):
                store.foreach_get(field, a)
            row[key] = [len(store), sha(a)]
    if o.type == "LIGHT":
        row["light"] = [round(o.data.energy, 4), [round(v, 4) for v in o.data.color]]
    if o.type == "CAMERA":
        row["lens"] = round(o.data.lens, 4)
    return row


res = {"objects": {o.name: thing(o) for o in bpy.data.objects}, "materials": {m.name: look(m) for m in bpy.data.materials}, "groups": sorted(g.name for g in bpy.data.node_groups)}
if pic:
    s = bpy.context.scene
    s.render.engine, s.cycles.samples, s.cycles.seed, s.cycles.use_denoising = "CYCLES", 32, 3, True
    s.render.resolution_percentage, s.render.filepath = 40, pic[0]
    bpy.ops.render.render(write_still=True)
    im = bpy.data.images.load(pic[0])
    a = np.empty(len(im.pixels), np.float32)
    im.pixels.foreach_get(a)
    res["pixels"] = sha(a)
with open(out, "w") as f:
    json.dump(res, f, indent=1, sort_keys=True)
