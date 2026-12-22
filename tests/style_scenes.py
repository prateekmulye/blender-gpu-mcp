"""Three small scenes with nothing in common, for the style tests. Runs inside Blender."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "addon"))
import bpy  # noqa: E402
from gpu_mcp_bridge import ops  # noqa: E402

NAMES = ("toys", "grove", "desk")


def op(tool, **args):
    return ops.OPS[tool](args)


def _thing(kind, name, color, smooth=False, metallic=0.0, roughness=0.5, **where):
    op("add_primitive", kind=kind, name=name, **where)
    op("set_material", name=name, base_color=[*color, 1], metallic=metallic, roughness=roughness)
    if smooth:
        for p in bpy.data.objects[name].data.polygons:
            p.use_smooth = True


def build(name, width=960, height=640):
    op("reset_scene")
    if name == "toys":
        _thing("plane", "Floor", (.35, .3, .25), roughness=.8, size=20)
        _thing("monkey", "Hero", (.8, .25, .1), True, roughness=.4, size=2, location=[0, 0, 1.05])
        _thing("cube", "Box", (.1, .3, .6), size=1.2, location=[-2.1, .8, .6])
        _thing("uv_sphere", "Ball", (.8, .8, .75), True, metallic=1.0, roughness=.25, size=1.3, location=[2, .4, .65])
        op("set_camera", location=[2.2, -6.5, 2.6], look_at=[0, 0, .9])
        op("add_light", kind="sun", name="Sun", energy=3, rotation_deg=[50, 0, -30])
    elif name == "grove":
        _thing("plane", "Meadow", (.15, .35, .12), roughness=.9, size=30)
        for i in range(5):
            x, y = i * 1.7 - 3.4, i * 7 % 3
            _thing("cylinder", f"Trunk {i}", (.3, .18, .09), size=.4, location=[x, y, .8], scale=[1, 1, 4])
            _thing("ico_sphere", f"Crown {i}", (.1 + .12 * i, .4, .1), True, size=1.7, location=[x, y, 2.2])
        _thing("cone", "Hut", (.7, .5, .3), size=2, location=[.6, -2, .9])
        op("set_camera", location=[-3, -10, 3], look_at=[0, 0, 1.2])
        op("add_light", kind="sun", name="Sun", energy=4, rotation_deg=[40, 0, 40])
    else:
        _thing("plane", "Table", (.5, .5, .52), roughness=.4, size=8)
        _thing("torus", "Ring", (.9, .6, .1), True, metallic=1.0, roughness=.3, size=1.6, location=[-1, 0, .3])
        _thing("cylinder", "Cup", (.7, .1, .25), roughness=.2, size=1, location=[.8, .2, .5])
        _thing("cube", "Book", (.1, .15, .35), size=1, location=[0, 1.6, .3], scale=[2, 1.4, .5], rotation_deg=[0, 0, 25])
        op("set_camera", location=[0, -3.6, 3.2], look_at=[0, .4, .2])
        op("add_light", kind="point", name="Lamp", energy=300, location=[2, -1, 3])
    r = bpy.context.scene.render
    r.resolution_x, r.resolution_y = width, height
