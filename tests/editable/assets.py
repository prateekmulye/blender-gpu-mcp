"""The asset department of a small film: it authors a shrine and a rigged crane, each in a file of its own.

    blender -b --factory-startup --python-exit-code 1 -P tests/editable/assets.py -- OUT_DIR [shrine-2]

Only Blender's own calls. With shrine-2 it publishes a changed shrine under the same name: wider steps, a gold finial.
"""
import math
import os
import sys

import bpy
import mathutils

out, *more = sys.argv[sys.argv.index("--") + 1:]
D = bpy.data
os.makedirs(out, exist_ok=True)


def fresh(name):
    bpy.ops.wm.read_homefile(use_empty=True)
    c = D.collections.new(name)
    bpy.context.scene.collection.children.link(c)
    return c


def material(name, colour, rough, metal=0.0):
    m = D.materials.new(name)
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value, b.inputs["Roughness"].default_value, b.inputs["Metallic"].default_value = (*colour, 1), rough, metal
    return m


def solid(c, name, boxes, mat, soft=.02):
    """One mesh of boxes (centre, size), with rounded edges as a modifier the asset owner can still change."""
    v, f = [], []
    for (x, y, z), (a, b, h) in boxes:
        k = len(v)
        v += [(x + i * a / 2, y + j * b / 2, z + q * h / 2) for q in (-1, 1) for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        f += [(k + 3, k + 2, k + 1, k), (k + 4, k + 5, k + 6, k + 7)] + [(k + i, k + (i + 1) % 4, k + 4 + (i + 1) % 4, k + 4 + i) for i in range(4)]
    me = D.meshes.new(name)
    me.from_pydata(v, [], f)
    me.materials.append(mat)
    o = D.objects.new(name, me)
    c.objects.link(o)
    b = o.modifiers.new("Soft edges", "BEVEL")
    b.width, b.segments = soft, 2
    return o


def shrine(second):
    c = fresh("Shrine")
    stone, wood, tile, wall = material("Shrine Stone", (.36, .35, .32), .9), material("Shrine Timber", (.33, .05, .03), .45), material("Shrine Tile", (.05, .065, .07), .4), material("Shrine Plaster", (.72, .67, .56), .8)
    steps = 1.9 if second else 1.2
    solid(c, "Plinth", [((0, 0, .2), (4.2, 3.4, .5)), *[((0, -1.7 - .3 * i, .28 - .13 * i), (steps * 1.5, .34, .3)) for i in range(1, 4)]], stone)
    solid(c, "Posts", [((x, y, 1.75), (.2, .2, 2.7)) for x in (-1.6, -.55, .55, 1.6) for y in (-1.2, 1.2)] + [((0, y, 2.95), (3.7, .2, .22)) for y in (-1.2, 1.2)] + [((x, 0, 2.95), (.2, 2.7, .22)) for x in (-1.6, 1.6)], wood)
    solid(c, "Walls", [((0, 1.15, 1.6), (3.1, .08, 2.4)), ((-1.6, .3, 1.6), (.08, 1.7, 2.4)), ((1.6, .3, 1.6), (.08, 1.7, 2.4))], wall, .005)
    v, f, n = [], [], 13  # a roof that sweeps up at the corners
    for j in range(n):
        for i in range(n):
            x, y = 2 * i / (n - 1) - 1, 2 * j / (n - 1) - 1
            z = 3.05 + 1.35 * (1 - abs(y)) ** 1.35 + .32 * abs(x) ** 3 * abs(y) ** 2
            v.append((x * 2.75, y * 2.35, z))
    f = [(j * n + i, j * n + i + 1, (j + 1) * n + i + 1, (j + 1) * n + i) for j in range(n - 1) for i in range(n - 1)]
    me = D.meshes.new("Roof")
    me.from_pydata(v, [], f)
    me.materials.append(tile)
    o = D.objects.new("Roof", me)
    c.objects.link(o)
    t = o.modifiers.new("Thickness", "SOLIDIFY")
    t.thickness, t.offset = .14, 1
    solid(c, "Ridge", [((0, 0, 4.5), (5.2, .22, .26))], tile)
    if second:
        solid(c, "Finials", [((x, 0, 4.85), (.16, .16, .55)) for x in (-2.4, 2.4)], material("Shrine Gold", (.8, .5, .12), .25, 1))


def crane():
    c = fresh("Crane")
    arm = D.armatures.new("Crane Rig")
    rig = D.objects.new("Crane Rig", arm)
    c.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    for name, a, b, up in (("body", (0, .5, 0), (0, -.4, 0), None), ("wing.L", (.08, 0, .05), (.75, .1, .08), "body"), ("tip.L", (.75, .1, .08), (1.35, .25, .06), "wing.L"), ("wing.R", (-.08, 0, .05), (-.75, .1, .08), "body"), ("tip.R", (-.75, .1, .08), (-1.35, .25, .06), "wing.R")):
        q = arm.edit_bones.new(name)
        q.head, q.tail = a, b
        q.parent = arm.edit_bones[up] if up else None
    bpy.ops.object.mode_set(mode="OBJECT")
    v, f, who = [], [], []

    def add(rows, faces, bone):
        k = len(v)
        v.extend(rows)
        who.extend([bone] * len(rows))
        f.extend(tuple(k + i for i in q) for q in faces)
    ring = [(.01, .62), (.09, .4), (.13, .1), (.08, -.25), (.035, -.45), (.03, -.85), (.045, -.95), (.005, -1.18)]
    add([(r * math.cos(i * math.tau / 8), y, r * math.sin(i * math.tau / 8)) for r, y in ring for i in range(8)], [(k * 8 + i, k * 8 + (i + 1) % 8, k * 8 + 8 + (i + 1) % 8, k * 8 + 8 + i) for k in range(7) for i in range(8)], "body")
    for s, side in ((1, "L"), (-1, "R")):
        add([(s * .05, -.2, .05), (s * .75, -.12, .08), (s * .75, .42, .07), (s * .05, .38, .05)], [(0, 1, 2, 3)], "wing." + side)
        add([(s * .75, -.12, .08), (s * 1.35, .12, .06), (s * 1.3, .4, .06), (s * .75, .42, .07)], [(0, 1, 2, 3)], "tip." + side)
    me = D.meshes.new("Crane")
    me.from_pydata(v, [], f)
    me.materials.append(material("Crane White", (.85, .84, .8), .6))
    me.materials.append(material("Crane Black", (.02, .02, .025), .5))
    for p in me.polygons:
        p.material_index = int(who[p.vertices[0]].startswith("tip"))
    o = D.objects.new("Crane", me)
    c.objects.link(o)
    for b in ("body", "wing.L", "tip.L", "wing.R", "tip.R"):
        o.vertex_groups.new(name=b).add([i for i, w in enumerate(who) if w == b], 1, "REPLACE")
    o.parent = rig
    o.modifiers.new("Rig", "ARMATURE").object = rig
    o.modifiers.new("Thickness", "SOLIDIFY").thickness = .012


if "shrine-2" in more:
    shrine(True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out, "shrine.blend"))
else:
    shrine(False)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out, "shrine.blend"))
    crane()
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out, "crane.blend"))
print("ASSETS OK", mathutils.Vector((0, 0, 0)).length)
