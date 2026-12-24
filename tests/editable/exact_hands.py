"""An artist's work on four ships with antennas, in Blender without the add-on.

    blender -b --factory-startup --python-exit-code 1 -P tests/editable/exact_hands.py -- STEP IN.blend OUT.blend

make: four ships that share a hull shape, each turned and three of them scaled, each with a bezier antenna of four
points; one flies along keys; a camera. turn: the artist reverses one antenna and renames it, which hands its point
numbers and its address out again. work: the artist drags the edited point itself, bends the middle of the same
antenna, moves a hull and gives another antenna's old name to a new object.
"""
import sys

import bpy
from mathutils import Vector

step, src, out = sys.argv[sys.argv.index("--") + 1:]
D = bpy.data


def edit(o, *steps):
    bpy.ops.object.select_all(action="DESELECT")
    o.select_set(True)
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.mode_set(mode="EDIT")
    for s in steps:
        s()
    bpy.ops.object.mode_set(mode="OBJECT")


def make():
    bpy.ops.wm.read_homefile(use_empty=True)
    sc = bpy.context.scene
    metal, red = D.materials.new("Hull paint"), D.materials.new("Antenna")
    metal.diffuse_color, red.diffuse_color = (.35, .42, .5, 1), (.9, .3, .1, 1)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16)
    first = bpy.context.object
    for v in first.data.vertices:
        v.co = (v.co.x * 3, v.co.y * .9, v.co.z * .6)
    first.data.materials.append(metal)
    for n, (at, turn, size) in enumerate((((0, 0, 0), (0, 0, .4), 1), ((9, 5, 1), (.3, -.2, 1.1), 1.25), ((-8, 7, -2), (-.4, .3, -2.2), .85), ((4, 14, 3), (.1, .5, 2.8), 1.1))):
        hull = first if n == 0 else D.objects.new("x", first.data)
        hull.name = f"Ship {n + 1}"
        if n:
            sc.collection.objects.link(hull)
        hull.location, hull.rotation_euler, hull.scale = at, turn, (size, size, size)
        c = D.curves.new(f"Antenna {n + 1}", "CURVE")
        c.dimensions, c.bevel_depth, c.resolution_u = "3D", .012, 12
        c.materials.append(red)
        s = c.splines.new("BEZIER")
        s.bezier_points.add(3)
        for i, (p, co) in enumerate(zip(s.bezier_points, ((0, 0, 0), (.04, .01, .5), (-.05, .02 * n, 1.05), (.12, -.03, 1.6)))):
            p.co, p.handle_left_type, p.handle_right_type, p.radius = co, "AUTO", "AUTO", 1.3 - .25 * i
        o = D.objects.new(f"Antenna {n + 1}", c)
        o.parent, o.location, o.rotation_euler = hull, (-1.2, 0, .5), (.1, .15 * n, 0)
        sc.collection.objects.link(o)
    D.objects["Ship 3"].keyframe_insert("location", frame=1)
    D.objects["Ship 3"].location = (-3, 9, 0)
    D.objects["Ship 3"].keyframe_insert("location", frame=240)
    cam = D.objects.new("Camera", D.cameras.new("Camera"))
    cam.location = (3, -16, 5)
    cam.rotation_euler = (Vector((4, 5, 1)) - cam.location).to_track_quat("-Z", "Y").to_euler()
    sc.collection.objects.link(cam)
    sun = D.objects.new("Sun", D.lights.new("Sun", "SUN"))
    sun.rotation_euler, sun.data.energy = (.6, .3, 0), 3
    sc.collection.objects.link(sun)
    sc.camera, sc.frame_end = cam, 240
    sc.render.resolution_x, sc.render.resolution_y = 1280, 720
    sc.world = D.worlds.new("Space")
    sc.frame_set(1)


def turn():
    o = D.objects["Antenna 2"]
    edit(o, lambda: bpy.ops.curve.select_all(action="SELECT"), bpy.ops.curve.switch_direction)
    o.name = "Comms mast"


def work():
    o = D.objects["Comms mast"]
    tip = o.data.splines[0].bezier_points[0]  # the end that was the last point before the reversal
    tip.co += Vector((0, .05, 0))
    o.data.splines[0].bezier_points[2].co += Vector((.02, 0, .01))
    D.objects["Ship 1"].location.z += .5
    fake = D.objects.new("Antenna 2", D.objects["Antenna 1"].data)
    fake.location = (0, 0, 9)
    bpy.context.scene.collection.objects.link(fake)


if step == "make":
    make()
else:
    bpy.ops.wm.open_mainfile(filepath=src)
    {"turn": turn, "work": work}[step]()
bpy.context.preferences.filepaths.save_version = 0
bpy.ops.wm.save_as_mainfile(filepath=out)
