"""What an artist does in Blender, with the server and its add-on nowhere near.

    blender -b --factory-startup --python-exit-code 1 -P tests/editable/hands.py -- IN.blend OUT.blend step [step ...]

Only Blender's own calls. Each step is one the first proof asks for. It is a script, so it stands in for hands, not
for an artist's judgement.
"""
import math
import sys

import bpy
import mathutils

src, out, *steps = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=src, use_scripts=False)
D, sc = bpy.data, bpy.context.scene
assert not hasattr(bpy.types.WindowManager, "bgmcp") and "gpu_mcp_bridge" not in sys.modules


def material(name, colour, rough):
    m = D.materials.new(name)
    if m.node_tree is None:
        m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value, b.inputs["Roughness"].default_value = (*colour, 1), rough
    return m


def solid(name, rings, sides, mat):
    """A turned shape from (radius, height) rings."""
    v, f = [], []
    for r, z in rings:
        v += [(r * math.cos(i * math.tau / sides), r * math.sin(i * math.tau / sides), z) for i in range(sides)]
    for k in range(len(rings) - 1):
        f += [(k * sides + i, k * sides + (i + 1) % sides, (k + 1) * sides + (i + 1) % sides, (k + 1) * sides + i) for i in range(sides)]
    f += [tuple(reversed(range(sides))), tuple(range(len(v) - sides, len(v)))]
    me = D.meshes.new(name)
    me.from_pydata(v, [], f)
    me.materials.append(mat)
    o = D.objects.new(name, me)
    sc.collection.objects.link(o)
    return o


def drop(o, x, y):
    dg = bpy.context.evaluated_depsgraph_get()
    g = next(q for q in sc.objects if q.name.endswith("ground"))
    hit, at, *_ = g.ray_cast(g.matrix_world.inverted() @ mathutils.Vector((x, y, 500)), (0, 0, -1), depsgraph=dg)
    assert hit
    o.location = (x, y, (g.matrix_world @ at).z - 0.02)


def part(name):
    return next(o for o in sc.objects if o.name.endswith(name))


for step in steps:
    kind, *a = step.split(":")
    if kind == "furnish":  # a lantern by the bridge, three koi with hand-set keys, a camera
        x, y = map(float, a[0].split(","))
        o = solid("Stone Lantern", [(.28, 0), (.24, .12), (.09, .2), (.08, .8), (.22, .9), (.2, .95), (.17, 1.2), (.36, 1.24), (.1, 1.5), (.02, 1.62)], 6, material("Granite", (.33, .32, .3), .85))
        drop(o, x, y)
        glow = D.lights.new("Lantern Glow", "POINT")
        glow.energy, glow.color, glow.shadow_soft_size = 25, (1, .55, .2), .1
        g = D.objects.new("Lantern Glow", glow)
        g.parent, g.location = o, (0, 0, 1.07)
        sc.collection.objects.link(g)
        for i in range(3):
            k = solid(f"Koi {i + 1}", [(.005, -.28), (.05, -.12), (.075, .05), (.05, .2), (.01, .3)], 8, material(f"Koi {i + 1}", ((.8, .16, .03), (.85, .8, .7), (.75, .4, .05))[i], .25))
            w = part("water")
            c = w.matrix_world @ mathutils.Vector(w.data.vertices[len(w.data.vertices) // 2 + i * 9].co)
            for f in range(1, 98, 12):
                t = f / 96 * math.tau + i * 2.1
                k.location = (c.x + .5 * math.cos(t), c.y + .9 * math.sin(t), c.z - .16)
                k.rotation_euler = (math.radians(90), 0, t + math.pi)
                k.keyframe_insert("location", frame=f)
                k.keyframe_insert("rotation_euler", frame=f)
        cx, cy, cz, tx, ty, tz = map(float, a[1].split(","))
        c = D.objects.new("Shot Camera", D.cameras.new("Shot Camera"))
        sc.collection.objects.link(c)
        c.data.lens = 28
        drop(c, cx, cy)
        c.location.z += cz
        c.rotation_euler = (mathutils.Vector((tx, ty, tz)) - c.location).to_track_quat("-Z", "Y").to_euler()
        sc.camera = c
        sc.frame_end = 97
    elif kind == "paint":  # red lacquer brushed on the deck and rails, worn away by hand along the middle
        red = material("Red Lacquer", (.42, .03, .02), .32)
        for n in ("deck", "rail left", "rail right"):
            o = part(n)
            o.data.materials[0] = red
        deck = part("deck").data
        worn = deck.color_attributes.new("Worn By Hand", "FLOAT_COLOR", "POINT")
        far = max(deck.vertices, key=lambda v: v.co.xy.length).co.xy.normalized()
        for i, v in enumerate(deck.vertices):
            worn.data[i].color = (.2, .12, .07, 1) if abs(v.co.xy.cross(far)) < .45 else (.42, .03, .02, 1)
        nt = red.node_tree
        n = nt.nodes.new("ShaderNodeAttribute")
        n.attribute_name = "Worn By Hand"
        m = nt.nodes.new("ShaderNodeMix")
        m.data_type = "RGBA"
        m.inputs[7].default_value = (.42, .03, .02, 1)
        nt.links.new(n.outputs["Color"], m.inputs[6])
        inv = nt.nodes.new("ShaderNodeMath")
        inv.operation = "SUBTRACT"
        inv.inputs[0].default_value = 1
        nt.links.new(n.outputs["Alpha"], inv.inputs[1])
        nt.links.new(inv.outputs[0], m.inputs[0])
        nt.links.new(m.outputs[2], nt.nodes["Principled BSDF"].inputs["Base Color"])
    elif kind == "lantern":
        drop(part("Stone Lantern"), *map(float, a[0].split(",")))
        part("Stone Lantern").rotation_euler.z = math.radians(17)
    elif kind == "railing":  # raised, turned a little, and one post pulled out of line
        o = part("rail left")
        o.location.z += .06
        o.rotation_euler.z += math.radians(.4)
        top = max(v.co.z for v in o.data.vertices)
        for v in o.data.vertices:
            if v.co.z > top - .12:
                v.co.z += .09
    elif kind == "sculpt":  # a mound beside the path, raised by hand after the ground was coloured and planted
        x, y = map(float, a[0].split(","))
        for v in part("ground").data.vertices:
            v.co.z += .5 * max(0, 1 - (v.co.xy - mathutils.Vector((x, y))).length / 2.5) ** .5
    elif kind == "after":  # someone else carries on: a second lantern, wider petals on the paint, one more key
        o = part("Stone Lantern").copy()
        o.name = "Second Lantern"
        sc.collection.objects.link(o)
        drop(o, *map(float, a[0].split(",")))
        k = part("Koi 2")
        k.location.z -= .05
        k.keyframe_insert("location", frame=110)
        D.materials["Red Lacquer"].node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = .5
        for v in part(" frame").data.vertices:
            v.co.z -= .01
    elif kind == "fault":  # damage done on purpose to a copy, one kind at a time, to show that the checks can fail
        if a[0] == "railing":
            part("rail left").data.vertices[0].co.z += .001
        elif a[0] == "paint":
            part("deck").data.materials[0] = D.materials.new("Plain")
        elif a[0] == "key":
            act = part("Koi 3").animation_data.action
            act.layers[0].strips[0].channelbags[0].fcurves[0].keyframe_points[2].co.y += .01
        elif a[0] == "lantern":
            part("Stone Lantern").rotation_euler.z += .001
        elif a[0] == "camera":
            sc.camera.data.lens += 1
        elif a[0] == "twin":
            c = part("deck").copy()
            sc.collection.objects.link(c)
        elif a[0] == "view":
            c = D.objects.new("Wall", D.meshes.new("Wall"))
            c.data.from_pydata([(-3, -3, -2), (3, -3, -2), (3, 3, -2), (-3, 3, -2)], [], [(0, 1, 2, 3)])
            c.parent, c.location = sc.camera, (0, 0, 0)
            sc.collection.objects.link(c)
        else:
            raise SystemExit(f"unknown fault {a[0]}")
    else:
        raise SystemExit(f"unknown step {kind}")
bpy.context.view_layer.update()
bpy.ops.wm.save_as_mainfile(filepath=out, check_existing=False)
print("HANDS OK", steps)
