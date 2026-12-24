"""A look artist's work on one hero object, in Blender without the add-on.

    blender -b --factory-startup --python-exit-code 1 -P tests/editable/hero_hands.py -- make - HERO.blend
    blender -b --factory-startup --python-exit-code 1 -P tests/editable/hero_hands.py -- tune IN.blend OUT.blend

make: a brass lantern with a brass made by hand (a painted picture, two ramps, noise, a painted grime mask, a driven
bump), glass, a flame, a key on the table that wears the same brass, light and a camera. tune: what the artist does after the AI
had a turn: moves a slider on the AI's node, recolors a ramp, paints more grime, dents the cap.
"""
import math
import sys

import bpy
import mathutils
import numpy as np

way, src, out = sys.argv[sys.argv.index("--") + 1:]
D = bpy.data
rng = np.random.default_rng(12)


def lathe(parts, n=72):
    """Turned pieces: each a list of (radius, height) and the slot it wears."""
    v, f, slot, uv = [], [], [], []
    for prof, m in parts:
        b, k = len(v), len(prof)
        v += [(r * math.cos(a), r * math.sin(a), z) for r, z in prof for a in np.linspace(0, 2 * math.pi, n, endpoint=False)]
        for i in range(k - 1):
            for j in range(n):
                f.append((b + i * n + j, b + i * n + (j + 1) % n, b + (i + 1) * n + (j + 1) % n, b + (i + 1) * n + j))
                uv += [(j / n, i / k), ((j + 1) / n, i / k), ((j + 1) / n, (i + 1) / k), (j / n, (i + 1) / k)]
                slot.append(m)
    return v, f, slot, uv


def tube(path, r, m, closed=False, n=14):
    v, f, slot, uv, k = [], [], [], [], len(path)
    side = mathutils.Vector([float(i == np.argmin(np.ptp(np.array(path), 0))) for i in range(3)])  # the way the path does not go, so the tube never twists
    for i, p in enumerate(path):
        a, b = path[(i - 1) % k if closed else max(i - 1, 0)], path[(i + 1) % k if closed else min(i + 1, k - 1)]
        up = side.cross(mathutils.Vector(b) - mathutils.Vector(a)).normalized()
        v += [tuple(mathutils.Vector(p) + side * r * math.cos(t) + up * r * math.sin(t)) for t in np.linspace(0, 2 * math.pi, n, endpoint=False)]
    for i in range(k if closed else k - 1):
        for j in range(n):
            f.append((i * n + j, (i + 1) % k * n + j, (i + 1) % k * n + (j + 1) % n, i * n + (j + 1) % n))
            uv += [(j / n, i / k), ((j + 1) / n, i / k), ((j + 1) / n, (i + 1) / k), (j / n, (i + 1) / k)]
            slot.append(m)
    return v, f, slot, uv


def mesh(name, pieces):
    v, f, slot, uv = [], [], [], []
    for a, b, c, d in pieces:
        f += [tuple(i + len(v) for i in q) for q in b]
        v, slot, uv = v + a, slot + c, uv + d
    me = D.meshes.new(name)
    me.from_pydata(v, [], f)
    me.polygons.foreach_set("material_index", slot)
    me.uv_layers.new(name="UVMap").data.foreach_set("uv", np.array(uv, np.float32).ravel())
    me.shade_smooth()
    o = D.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


def grime(me, low, high, strength):
    a = me.attributes.get("grime") or me.attributes.new("grime", "FLOAT", "POINT")
    z = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", z)
    old = np.empty(len(me.vertices), np.float32)
    a.data.foreach_get("value", old)
    z = z[2::3]
    a.data.foreach_set("value", np.maximum(old, strength * np.clip((high - z) / (high - low), 0, 1)))


def brass():
    m = D.materials.new("Old Brass")
    t = m.node_tree
    N, W, b = t.nodes.new, t.links.new, t.nodes["Principled BSDF"]
    im = D.images.new("Patina by hand", 512, 512)
    y, x = np.mgrid[0:512, 0:512] / 512
    p = np.full((512, 512), .62)
    for _ in range(260):  # brush dabs
        u, w, r, s = *rng.random(2), rng.uniform(.01, .06), rng.uniform(-.3, .25)
        dx = np.minimum(abs(x - u), 1 - abs(x - u))
        p += s * np.exp(-((dx / r) ** 2 + ((y - w) / (r * rng.uniform(.5, 2))) ** 2))
    px = np.ones((512, 512, 4), np.float32)
    px[..., :3] = np.clip(p, 0, 1)[..., None]
    im.pixels.foreach_set(px.ravel())
    im.pack()
    pic, tone, mask, dirt, noise, fine, shine, bump, frame = (N(k) for k in ("ShaderNodeTexImage", "ShaderNodeValToRGB", "ShaderNodeAttribute", "ShaderNodeMix", "ShaderNodeTexNoise", "ShaderNodeTexNoise", "ShaderNodeValToRGB", "ShaderNodeBump", "NodeFrame"))
    pic.image, pic.label, tone.label, shine.label, frame.label = im, "my patina", "brass tones", "shine", "wear and dents"
    e = tone.color_ramp.elements
    e[0].color, e[1].color, e[0].position, e[1].position = (.12, .055, .018, 1), (.83, .56, .2, 1), .22, .8
    e.new(.5).color = (.52, .3, .085, 1)
    mask.attribute_name = "grime"
    dirt.data_type = "RGBA"
    noise.inputs["Scale"].default_value, fine.inputs["Scale"].default_value = 9, 140
    s = shine.color_ramp.elements
    s[0].position, s[1].position, s[0].color, s[1].color = .3, .75, (.16, .16, .16, 1), (.46, .46, .46, 1)
    noise.parent = fine.parent = bump.parent = frame
    c = [q for q in dirt.inputs if q.type == "RGBA"]
    c[1].default_value = (.022, .016, .01, 1)
    W(pic.outputs[0], tone.inputs[0])
    W(tone.outputs[0], c[0])
    W(mask.outputs["Fac"], dirt.inputs[0])
    W(next(q for q in dirt.outputs if q.type == "RGBA"), b.inputs["Base Color"])
    co = N("ShaderNodeTexCoord")
    for q in (noise, fine):
        W(co.outputs["Object"], q.inputs["Vector"])
    W(noise.outputs[0], shine.inputs[0])
    W(shine.outputs[0], b.inputs["Roughness"])
    W(fine.outputs[0], bump.inputs["Height"])
    W(bump.outputs[0], b.inputs["Normal"])
    b.inputs["Metallic"].default_value = .95
    bump.inputs["Distance"].default_value = .002
    d = bump.inputs["Strength"].driver_add("default_value").driver
    d.type, d.expression = "SCRIPTED", "0.18"
    for i, n in enumerate(t.nodes):
        if n not in (b, frame):
            n.location = (-1300 + 210 * (i % 6), 300 - 260 * (i // 6))
    return m


def make():
    bpy.ops.wm.read_homefile(use_empty=True)
    sc = bpy.context.scene
    gold = brass()
    glass = D.materials.new("Smoked Glass")
    g = glass.node_tree.nodes["Principled BSDF"].inputs
    g["Transmission Weight"].default_value, g["Roughness"].default_value, g["Base Color"].default_value, g["IOR"].default_value = 1, .03, (.98, .93, .84, 1), 1.12
    fire = D.materials.new("Flame")
    q = fire.node_tree.nodes["Principled BSDF"].inputs
    q["Emission Color"].default_value, q["Emission Strength"].default_value = (1, .45, .12, 1), 22
    base = [(0, 0), (.36, 0), (.38, .02), (.38, .06), (.33, .09), (.3, .1), (.3, .14), (.33, .16), (.33, .2), (.27, .22), (.1, .23), (0, .23)]
    cap = [(.27, .8), (.34, .81), (.35, .84), (.33, .87), (.24, .93), (.2, 1.0), (.12, 1.04), (.12, 1.1), (.15, 1.11), (.15, 1.14), (.07, 1.18), (.045, 1.22), (0, 1.23)]
    wick = [(0, .23), (.09, .23), (.09, .3), (.05, .32), (.03, .35), (0, .35)]
    flame = [(0, .36), (.035, .39), (.045, .43), (.03, .49), (.008, .56), (0, .57)]
    bars = [tube([(.29 * math.cos(a), .29 * math.sin(a), z) for z in np.linspace(.2, .82, 8)], .012, 0) for a in np.linspace(.3, .3 + 2 * math.pi, 6, endpoint=False)]
    ring = tube([(0, .17 * math.sin(a), 1.36 + .17 * math.cos(a)) for a in np.linspace(0, 2 * math.pi, 48, endpoint=False)], .014, 0, True)
    o = mesh("Lantern", [lathe([(base, 0), (cap, 0), (wick, 0), ([(.255, .22), (.262, .5), (.255, .81)], 1), (flame, 2)]), *bars, ring])
    for m in (gold, glass, fire):
        o.data.materials.append(m)
    grime(o.data, -.02, .3, .75)
    o.modifiers.new("Soft edges", "SUBSURF").levels = 1
    key = mesh("Old Key", [tube([(.72 + .07 * math.cos(a), -.28 + .07 * math.sin(a), .02) for a in np.linspace(0, 2 * math.pi, 28, endpoint=False)], .014, 0, True),
                           tube([(.66 - .035 * i, -.31 - .012 * i, .02) for i in range(9)], .014, 0), tube([(.41, -.39, .02), (.425, -.44, .02)], .013, 0), tube([(.45, -.38, .02), (.465, -.43, .02)], .013, 0)])
    key.data.materials.append(gold)
    grime(key.data, 0, .02, .3)
    bpy.ops.mesh.primitive_plane_add(size=14)
    table = bpy.context.object
    table.name = "Table"
    wood = D.materials.new("Dark Oak")
    t = wood.node_tree
    w, r, c, mp = (t.nodes.new(k) for k in ("ShaderNodeTexNoise", "ShaderNodeValToRGB", "ShaderNodeTexCoord", "ShaderNodeMapping"))
    mp.inputs["Scale"].default_value = (1.2, 14, 1)
    r.color_ramp.elements[0].color, r.color_ramp.elements[1].color = (.022, .011, .006, 1), (.12, .06, .03, 1)
    w.inputs["Scale"].default_value = 2.2
    for a, z in ((c.outputs["Object"], mp.inputs[0]), (mp.outputs[0], w.inputs["Vector"]), (w.outputs[0], r.inputs[0]), (r.outputs[0], t.nodes["Principled BSDF"].inputs["Base Color"])):
        t.links.new(a, z)
    t.nodes["Principled BSDF"].inputs["Roughness"].default_value = .42
    table.data.materials.append(wood)
    for name, at, size, power, tint in (("Window", (-2.4, -1.6, 2.6), 1.6, 95, (.72, .84, 1)), ("Warm room", (2.6, .8, 1.6), 1.2, 45, (1, .68, .4)), ("Rim", (.4, 2.6, 2.2), .8, 60, (.9, .95, 1))):
        lamp = D.lights.new(name, "AREA")
        lamp.size, lamp.energy, lamp.color = size, power, tint
        q = D.objects.new(name, lamp)
        sc.collection.objects.link(q)
        q.location = at
        q.rotation_euler = (mathutils.Vector((0, 0, .6)) - q.location).to_track_quat("-Z", "Y").to_euler()
    for f, e in ((1, 60), (12, 48), (24, 60)):
        D.lights["Rim"].energy = e
        D.lights["Rim"].keyframe_insert("energy", frame=f)
    sc.world = D.worlds.new("Dusk")
    sc.world.node_tree.nodes["Background"].inputs[0].default_value = (.015, .02, .03, 1)
    cam = D.objects.new("Hero Cam", D.cameras.new("Hero Cam"))
    sc.collection.objects.link(cam)
    cam.data.lens, cam.location = 70, (1.15, -4.1, 1.25)
    cam.rotation_euler = (mathutils.Vector((.12, 0, .68)) - cam.location).to_track_quat("-Z", "Y").to_euler()
    sc.camera, sc.frame_end = cam, 24
    sc.render.resolution_x, sc.render.resolution_y = 960, 1080
    sc.view_settings.view_transform = "AgX"


def tune():
    bpy.ops.wm.open_mainfile(filepath=src, use_scripts=False)
    o = D.objects["Lantern"]
    t = o.material_slots[0].material.node_tree
    t.nodes["warmer"].inputs["Amount"].default_value = .3  # less than the AI chose
    next(n for n in t.nodes if n.label == "brass tones").color_ramp.elements[1].color = (.58, .31, .075, 1)
    grime(o.data, .78, .95, .5)
    top = [v for v in o.data.vertices if v.co.z > .8 and v.co.x > .15 and v.co.y < 0]
    assert top
    for v in top:
        v.co.z -= .012 * math.exp(-((v.co.x - .28) ** 2 + (v.co.y + .1) ** 2) / .01)


if way == "make":
    make()
else:
    tune()
bpy.context.view_layer.update()
bpy.ops.wm.save_as_mainfile(filepath=out)
