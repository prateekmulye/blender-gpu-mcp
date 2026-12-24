"""Reusing pictures is only safe if every change that shows also changes the fingerprint.

Each case makes one change to a small scene, renders six frames before and after for real, and compares.
A frame that looks different must have another fingerprint. Changes that can't show must keep it, or nothing
would ever be reused. Run with
blender -b --factory-startup --python-exit-code 1 -P tests/same_picture_blender.py"""
# proof: in-blender
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops, same_picture

FRAMES = range(1, 7)


def picture(name, color):
    img = bpy.data.images.new(name, 8, 8)
    img.pixels[:] = [*color, 1] * 64
    img.filepath_raw, img.file_format = str(Path(ops.WORKSPACE) / f"{name}.png"), "PNG"
    img.save()
    bpy.data.images.remove(img)


def fresh():
    ops.op_reset_scene({})
    sc = bpy.context.scene
    ops.op_add_primitive({"kind": "cube", "name": "Box", "location": [-1, 0, 0.6], "size": 1.2})
    ops.op_add_primitive({"kind": "plane", "name": "Ground", "size": 12})
    ops.op_add_primitive({"kind": "uv_sphere", "name": "Ball", "location": [1.2, 0, 0.6], "size": 1.2, "segments": 12})
    ops.op_add_primitive({"kind": "cube", "name": "Offscreen", "location": [0, 0, 9], "size": 1})
    for n, c in (("Box", [0.8, 0.2, 0.1, 1]), ("Ground", [0.6, 0.6, 0.6, 1]), ("Ball", [0.2, 0.4, 0.8, 1])):
        ops.op_set_material({"name": n, "base_color": c})
    ops.op_add_light({"kind": "sun", "name": "Sun", "energy": 3, "rotation_deg": [10, 25, 0]})
    ops.op_set_camera({"location": [0, -7, 3], "target": [0, 0, 0.5]})
    ops.op_set_world({"color": [0.05, 0.06, 0.1], "strength": 1})
    ops.op_keyframe({"name": "Box", "frame": 1, "location": [-2, 0, 0.6]})
    ops.op_keyframe({"name": "Box", "frame": 6, "location": [0, 0, 0.6]})
    empty = bpy.data.objects.new("Aim", None)
    sc.collection.objects.link(empty)
    empty.location = (0, 0, 0.5)
    r = sc.render
    r.engine, r.resolution_x, r.resolution_y, r.resolution_percentage = "CYCLES", 64, 40, 100
    sc.cycles.samples, sc.cycles.use_denoising, sc.cycles.device = 8, False, "CPU"
    sc.view_settings.view_transform = "Standard"
    picture("tex", (0.9, 0.8, 0.1))
    tree = bpy.data.materials["Ball_mat"].node_tree
    tex = tree.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(str(Path(ops.WORKSPACE) / "tex.png"))
    value = tree.nodes.new("ShaderNodeAttribute")
    value.attribute_type, value.attribute_name = "OBJECT", "glow"
    bsdf = tree.nodes["Principled BSDF"]
    bpy.data.objects["Ball"]["glow"] = 0.0
    tree.links.new(tex.outputs[0], bsdf.inputs["Base Color"])
    tree.links.new(value.outputs["Fac"], bsdf.inputs["Emission Strength"])
    bsdf.inputs["Emission Color"].default_value = (1, 1, 1, 1)
    bpy.context.view_layer.update()


def shots():
    """The six frames as they really look."""
    sc = bpy.context.scene
    out = {}
    for f in FRAMES:
        sc.frame_set(f)
        sc.render.filepath = str(Path(ops.WORKSPACE) / "shot.png")
        sc.render.image_settings.file_format = "PNG"
        bpy.ops.render.render(write_still=True)
        out[f] = same_picture.pixels(sc.render.filepath)
    return out


def prints():
    return same_picture.fingerprints(bpy.context.scene, list(FRAMES), "CPU", lambda *_: None)


def curves(name):
    act = bpy.data.objects[name].animation_data.action
    return [c for layer in act.layers for s in layer.strips for b in s.channelbags for c in b.fcurves]


O = lambda n: bpy.data.objects[n]  # noqa: E731
bsdf = lambda n: bpy.data.materials[n].node_tree.nodes["Principled BSDF"].inputs  # noqa: E731


def handle():
    k = next(c for c in curves("Box") if c.array_index == 0).keyframe_points[0]
    k.interpolation, k.handle_right_type = "BEZIER", "FREE"
    k.handle_right = (4.5, -2.4)


def one_key():
    for c in curves("Box"):
        for k in c.keyframe_points:
            k.interpolation = "LINEAR"
    c = next(c for c in curves("Box") if c.array_index == 2)
    for f, v in ((3, 0.6), (4, 1.8), (5, 0.6)):
        c.keyframe_points.insert(f, v).interpolation = "LINEAR"


def noise():
    m = next(c for c in curves("Box") if c.array_index == 2).modifiers.new("NOISE")
    m.strength, m.scale = 2, 3


def driver():
    d = O("Ball").driver_add("location", 2).driver
    v = d.variables.new()
    v.targets[0].id, v.targets[0].data_path = O("Box"), "location.x"
    d.expression = "0.6 + (var + 2) * 0.6"


def constraint():
    c = O("Ball").constraints.new("COPY_LOCATION")
    c.target, c.use_x, c.use_y, c.influence = O("Box"), False, False, 1
    O("Box").location.z = 1.4
    for x in [c for c in curves("Box") if c.array_index == 2]:
        for k in x.keyframe_points:
            k.co.y += 0.8


def parent():
    O("Ball").parent = O("Box")


def strip():
    ad = O("Box").animation_data
    act, slot = ad.action, ad.action_slot
    ad.action = None
    t = ad.nla_tracks.new()
    s = t.strips.new("s", 1, act)
    s.action_slot, s.scale = slot, 2.0


def shape_key():
    o = O("Ball")
    o.shape_key_add(name="Basis")
    k = o.shape_key_add(name="Tall")
    for p in k.data:
        p.co.z *= 1.8
    k.value = 0
    k.keyframe_insert("value", frame=3)
    k.value = 1
    k.keyframe_insert("value", frame=5)


def bones():
    rig = bpy.data.objects.new("Rig", bpy.data.armatures.new("Rig"))
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    b = rig.data.edit_bones.new("a")
    b.head, b.tail = (1.2, 0, 0), (1.2, 0, 1)
    bpy.ops.object.mode_set(mode="OBJECT")
    o = O("Ball")
    o.vertex_groups.new(name="a").add(range(len(o.data.vertices)), 1, "REPLACE")
    o.modifiers.new("Armature", "ARMATURE").object = rig
    p = rig.pose.bones["a"]
    p.keyframe_insert("location", frame=2)
    p.location = (0.6, 0, 0)
    p.keyframe_insert("location", frame=5)


def nodes_modifier():
    g = bpy.data.node_groups.new("Copies", "GeometryNodeTree")
    g.interface.new_socket("G", in_out="INPUT", socket_type="NodeSocketGeometry")
    g.interface.new_socket("G", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    a, z = g.nodes.new("NodeGroupInput"), g.nodes.new("NodeGroupOutput")
    line, put, t = g.nodes.new("GeometryNodeMeshLine"), g.nodes.new("GeometryNodeInstanceOnPoints"), g.nodes.new("GeometryNodeInputSceneTime")
    line.inputs["Count"].default_value = 3
    mul = g.nodes.new("ShaderNodeCombineXYZ")
    g.links.new(t.outputs["Seconds"], mul.inputs["Y"])
    line.inputs["Offset"].default_value = (0, 0, 1)
    g.links.new(line.outputs[0], put.inputs["Points"])
    g.links.new(a.outputs[0], put.inputs["Instance"])
    g.links.new(mul.outputs[0], put.inputs["Rotation"])
    g.links.new(put.outputs[0], z.inputs[0])
    O("Ball").modifiers.new("Copies", "NODES").node_group = g


def compositor():
    sc = bpy.context.scene
    g = bpy.data.node_groups.new("Comp", "CompositorNodeTree")
    g.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    rl, inv, z = g.nodes.new("CompositorNodeRLayers"), g.nodes.new("CompositorNodeInvert"), g.nodes.new("NodeGroupOutput")
    g.links.new(rl.outputs["Image"], inv.inputs["Color"])
    g.links.new(inv.outputs[0], z.inputs[0])
    sc.compositing_node_group, sc.render.use_compositing = g, True


def focus():
    d = bpy.context.scene.camera.data
    d.dof.use_dof, d.dof.focus_object, d.dof.aperture_fstop = True, O("Aim"), 0.05


def refocus():
    O("Aim").location = (0, 6, 0.5)


def hidden_half():
    o = O("Ball")
    o.hide_render = False
    o.keyframe_insert("hide_render", frame=1)
    o.hide_render = True
    o.keyframe_insert("hide_render", frame=4)


def render_only_modifier():
    m = O("Box").modifiers.new("Array", "ARRAY")
    m.count, m.show_viewport, m.show_render = 3, False, True


def subdivide():
    m = O("Box").modifiers.new("Round", "SUBSURF")
    m.levels, m.render_levels = 0, 2


def link_light():
    c = bpy.data.collections.new("Lit")
    c.objects.link(O("Ground"))
    O("Sun").light_linking.receiver_collection = c


def holdout():
    c = bpy.data.collections.new("Cut")
    bpy.context.scene.collection.children.link(c)
    c.objects.link(O("Ball"))
    bpy.context.scene.collection.objects.unlink(O("Ball"))
    bpy.context.view_layer.layer_collection.children["Cut"].holdout = True


def vertex_color():
    o = O("Box")
    a = o.data.color_attributes.new("Paint", "FLOAT_COLOR", "POINT")
    for i, x in enumerate(a.data):
        x.color = (0, i % 2, 1, 1)
    t = bpy.data.materials["Box_mat"].node_tree
    n = t.nodes.new("ShaderNodeVertexColor")
    n.layer_name = "Paint"
    t.links.new(n.outputs[0], bsdf("Box_mat")["Base Color"])


def repaint():
    for x in O("Box").data.color_attributes["Paint"].data:
        x.color = (1, 1, 0, 1)


def props(obj, **values):
    def do():
        for k, v in values.items():
            setattr(obj(), k, v)
        for s in (bpy.context.scene, *bpy.data.objects):
            s.update_tag()
    return do


SC = lambda: bpy.context.scene  # noqa: E731
# name: (prepare or None, change). The change must show in at least one frame.
SHOWS = {
    "one key": (None, one_key),
    "a curve handle": (None, handle),
    "noise on a curve": (None, noise),
    "a driver": (None, driver),
    "a constraint": (None, constraint),
    "a parent": (None, parent),
    "an NLA strip": (None, strip),
    "a keyed shape": (None, shape_key),
    "a bone": (None, bones),
    "copies from Geometry Nodes": (None, nodes_modifier),
    "the compositor": (None, compositor),
    "depth of field": (None, focus),
    "the object in focus": (focus, refocus),
    "a keyed visibility": (None, hidden_half),
    "a modifier only renders show": (None, render_only_modifier),
    "render subdivision": (None, subdivide),
    "light linking": (None, link_light),
    "a holdout collection": (None, holdout),
    "vertex colors": (vertex_color, repaint),
    "a texture file with the same name": (None, lambda: (picture("tex", (0.1, 0.9, 0.3)), bpy.data.images["tex.png"].reload())),
    "a custom property a shader reads": (None, lambda: (O("Ball").__setitem__("glow", 1.0), O("Ball").update_tag())),
    "an object outside the picture that throws a shadow": (None, props(lambda: O("Offscreen"), location=(-4.2, -1.6, 9), scale=(2, 2, 2))),
    "a material color": (None, lambda: setattr(bsdf("Box_mat")["Base Color"], "default_value", (0.1, 0.9, 0.1, 1))),
    "roughness": (None, lambda: setattr(bsdf("Ground_mat")["Roughness"], "default_value", 0.05)),
    "the world": (None, lambda: ops.op_set_world({"color": [0.5, 0.1, 0.1]})),
    "light strength": (None, props(lambda: O("Sun").data, energy=6)),
    "light size": (None, props(lambda: O("Sun").data, angle=0.8)),
    "the lens": (None, props(lambda: SC().camera.data, lens=80)),
    "the lens shift": (None, props(lambda: SC().camera.data, shift_x=0.2)),
    "one point of a shape": (None, lambda: (setattr(O("Box").data.vertices[7], "co", (1, -1, 1.5)), O("Box").data.update())),
    "smooth shading": (None, lambda: O("Ball").data.shade_smooth()),
    "samples": (None, props(lambda: SC().cycles, samples=2)),
    "the seed": (None, props(lambda: SC().cycles, seed=9)),
    "light bounces": (None, props(lambda: SC().cycles, max_bounces=0, diffuse_bounces=0)),
    "exposure": (None, props(lambda: SC().view_settings, exposure=1)),
    "the view transform": (None, props(lambda: SC().view_settings, view_transform="AgX")),
    "a transparent background": (None, props(lambda: SC().render, film_transparent=True)),
    "picture size": (None, props(lambda: SC().render, resolution_x=48)),
    "a crop": (None, props(lambda: SC().render, use_border=True, border_max_x=0.5)),
    "camera visibility": (None, props(lambda: O("Ball"), visible_camera=False)),
    "shadow visibility": (None, props(lambda: O("Box"), visible_shadow=False)),
    "a shadow catcher": (None, props(lambda: O("Ground"), is_shadow_catcher=True)),
    "another camera": (None, lambda: (lambda c: (SC().collection.objects.link(c), setattr(c, "matrix_world", SC().camera.matrix_world), setattr(c.data, "lens", 30),
                                                 setattr(SC(), "camera", c)))(bpy.data.objects.new("Cam2", bpy.data.cameras.new("Cam2")))),
}
STAYS = {
    "selecting": lambda: O("Box").select_set(True),
    "the frame you look at": lambda: SC().frame_set(4),
    "the output path": props(lambda: SC().render, filepath="/tmp/elsewhere"),
    "the frame range": props(lambda: SC(), frame_end=99),
    "a node moved in its editor": lambda: setattr(bpy.data.materials["Box_mat"].node_tree.nodes[0], "location", (500, 500)),
    "a new timeline marker": lambda: SC().timeline_markers.new("m", frame=3),
    "an unused material": lambda: bpy.data.materials.new("Unused"),
}
REFUSED = {
    "motion blur": props(lambda: SC().render, use_motion_blur=True),
    "physics": lambda: ops.OPS["rigid_body"]({"objects": ["Box"], "type": "active"}),
    "cloth": lambda: O("Box").modifiers.new("Cloth", "CLOTH"),
    "particles": lambda: O("Box").modifiers.new("Hair", "PARTICLE_SYSTEM"),
    "text on the picture": props(lambda: SC().render, use_stamp=True),
    "a picture painted but not saved": lambda: bpy.data.images["tex.png"].pixels.__setitem__(0, 0.5),
    "a movie as texture": lambda: setattr(bpy.data.images["tex.png"], "source", "SEQUENCE"),
}


class SamePicture(unittest.TestCase):
    def setUp(self):
        self.ws = Path(tempfile.mkdtemp(prefix="bgmcp-same-")).resolve()
        ops.WORKSPACE = str(self.ws)
        fresh()

    def tearDown(self):
        shutil.rmtree(self.ws, ignore_errors=True)

    def test_every_change_that_shows_is_noticed(self):
        shown = unsafe = needless = 0
        reused = {}
        for name, (prepare, change) in SHOWS.items():
            with self.subTest(name):
                fresh()
                if prepare:
                    prepare()
                a, x = prints(), shots()
                change()
                bpy.context.view_layer.update()
                b, y = prints(), shots()
                looks = [f for f in FRAMES if x[f].shape != y[f].shape or np.abs(x[f] - y[f]).max() > 0]
                kept = [f for f in FRAMES if a[f] == b[f]]
                wrong = sorted(set(looks) & set(kept))
                reused[name] = kept
                print(f"  {name}: looks different in {looks}, would be reused {kept}")
                self.assertTrue(looks, "this case shows nothing, so it proves nothing")
                shown, unsafe = shown + len(looks), unsafe + len(wrong)
                needless += len(set(FRAMES) - set(looks) - set(kept))
                self.assertEqual(wrong, [])
        print(f"measured: {unsafe} of {shown} frames that look different would have been reused (limit: 0); {len(SHOWS)} kinds of change; {needless} frames rendered for nothing")
        self.assertEqual(unsafe, 0, "a changed frame would have been reused")
        self.assertEqual((reused["one key"], reused["a curve handle"]), ([1, 2, 3, 5, 6], [1, 6]), "it must also find what stayed the same")

    def render(self, name, **more):
        r = ops.OPS["render_animation"]({"frames": str(self.ws / name), "start": 1, "end": 6, "width": 64, "height": 40, "samples": 8, "device": "cpu", **more})
        return r, [same_picture.pixels(str(self.ws / f"{name}{f:04d}.png")) for f in FRAMES]

    def test_the_sequence_is_the_same_as_a_full_render(self):
        self.render("a_", reuse=True)
        one_key()
        r, got = self.render("b_", reuse=True)
        self.assertEqual((r["reuse"]["frames"], r["written"]), ([[1, 3], [5, 6]], 1))
        _, full = self.render("c_")
        self.assertTrue(all(np.array_equal(x, y) for x, y in zip(got, full)))
        with open(self.ws / "a_0002.png", "ab") as f:  # a picture somebody touched is not taken
            f.write(b"x")
        with open(self.ws / "b_0002.png", "ab") as f:
            f.write(b"x")
        r, got = self.render("d_", reuse=True)
        self.assertEqual((r["reuse"]["frames"], r["written"]), ([[1, 1], [3, 6]], 1))
        self.assertTrue(all(np.array_equal(x, y) for x, y in zip(got, full)))
        self.assertEqual([p.name for p in self.ws.iterdir() if p.name.startswith(".bgmcp-")], [])

    def test_a_blind_fingerprint_is_caught(self):
        """If the fingerprint ever misses a change, the frame that is rendered again shows it."""
        real = same_picture.fingerprints
        same_picture.fingerprints = lambda sc, frames, *_: {f: f"always the same {f}" for f in frames}
        try:
            self.render("a_", reuse=True)
            ops.op_set_world({"color": [0.5, 0.1, 0.1]})
            r, got = self.render("b_", reuse=True)
        finally:
            same_picture.fingerprints = real
        _, full = self.render("c_")
        self.assertEqual((r["reuse"]["reused"], r["written"]), (0, 6))
        self.assertIn("came out different", r["reuse"]["why"])
        self.assertTrue(all(np.array_equal(x, y) for x, y in zip(got, full)))

    def test_changes_that_cannot_show_keep_the_picture(self):
        a = prints()
        for name, change in STAYS.items():
            with self.subTest(name):
                change()
                self.assertEqual(prints(), a, name)

    def test_many_curves_give_the_same_answer_each_time(self):
        """Blender may put the shape of one curve where the shape of the last one was. That must not count as a change."""
        for i in range(15):
            c = bpy.data.curves.new(f"Wire {i}", "CURVE")
            c.dimensions, c.bevel_depth = "3D", 0.01
            s = c.splines.new("POLY")
            s.points.add(1 + i % 7)
            for j, q in enumerate(s.points):
                q.co = (j * 0.1, i * 0.05, 0, 1)
            c.materials.append(bpy.data.materials[0].copy())
            bpy.context.collection.objects.link(bpy.data.objects.new(f"Wire {i}", c))
        bpy.context.view_layer.update()
        seen, keep = set(), []
        for i in range(4):
            seen.add(tuple(prints().values()))
            keep.append(bpy.data.meshes.new_from_object(O(f"Wire {i}")))  # moves what is free in memory
        self.assertEqual(len(seen), 1, "the same scene got different answers")

    def test_what_it_cannot_see_into_is_refused(self):
        for name, change in REFUSED.items():
            with self.subTest(name):
                fresh()
                change()
                with self.assertRaises(same_picture.Unsure) as e:
                    prints()
                print(f"  {name}: {e.exception}")


if __name__ == "__main__":
    unittest.main(argv=["same_picture"])
