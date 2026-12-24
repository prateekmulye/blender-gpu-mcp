"""Physics nobody has played yet still moves in everything we write.

Blender leaves a simulation frozen at its first frame when a file is rendered or exported without playing it first.
Run with blender -b --factory-startup --python-exit-code 1 -P tests/playback_blender.py."""
# proof: in-blender
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops, playback


LAST = 14
SMALL = {"width": 96, "height": 64, "samples": 1, "engine": "cycles", "device": "cpu"}


def height(name, frame=None):
    if frame is not None:
        bpy.context.scene.frame_set(frame)
    o = bpy.data.objects[name].evaluated_get(bpy.context.evaluated_depsgraph_get())
    return min((o.matrix_world @ v.co).z for v in o.data.vertices)


def pixels(path):
    img = bpy.data.images.load(str(path))
    out = np.array(img.pixels[:])
    bpy.data.images.remove(img)
    return out


def red_row(path):
    """The row, counted from the bottom, where the red box is."""
    rgb = pixels(path).reshape(64, 96, 4)
    rows = np.nonzero(rgb[..., 0] > 2 * rgb[..., 1] + 0.05)[0]
    return rows.mean()


class Unplayed(unittest.TestCase):
    def setUp(self):
        self.ws = Path(tempfile.mkdtemp(prefix="bgmcp-playback-")).resolve()
        ops.WORKSPACE = str(self.ws)
        ops.op_reset_scene({})
        ops.op_add_primitive({"kind": "cube", "name": "Box", "location": [0, 0, 3], "size": 1})
        ops.op_set_material({"name": "Box", "base_color": [1, 0, 0, 1]})
        ops.op_add_primitive({"kind": "plane", "name": "Ground", "size": 12})
        ops.op_add_primitive({"kind": "plane", "name": "Sheet", "location": [2.5, 0, 3], "size": 2})
        ops.op_add_light({"kind": "sun", "name": "Sun", "energy": 3})
        ops.op_set_camera({"location": [0, -14, 3], "target": [0, 0, 1.5]})
        ops.OPS["rigid_body"]({"objects": ["Box"], "type": "active"})
        ops.OPS["rigid_body"]({"objects": ["Ground"], "type": "passive"})
        bpy.data.objects["Sheet"].modifiers.new("Cloth", "CLOTH")
        self.sc = bpy.context.scene
        self.sc.frame_start, self.sc.frame_end = 1, LAST
        self.sc.frame_set(1)

    def tearDown(self):
        shutil.rmtree(self.ws, ignore_errors=True)

    def test_blender_alone_leaves_it_frozen(self):
        """The reason this file exists. If Blender ever fixes it, playback can go."""
        self.sc.frame_set(LAST)
        self.assertGreater(height("Box"), 2.4)

    def test_going_to_a_frame_plays_up_to_it(self):
        r = ops.op_set_timeline({"frame": LAST})
        self.assertLess(height("Box"), 1.3)
        self.assertLess(height("Sheet"), 2.6)
        self.assertIn("played from frame 1", r["physics"])

    def test_a_sequence_moves(self):
        ops.OPS["render_animation"]({**SMALL, "frames": str(self.ws / "seq/f_"), "start": 1, "end": LAST})
        first, last = (red_row(self.ws / f"seq/f_{f:04d}.png") for f in (1, LAST))
        self.assertGreater(first - last, 8)  # pixel rows the red box fell
        self.assertEqual(self.sc.frame_current, 1)  # the artist's frame stays

    def test_part_of_a_shot_starts_with_the_right_physics(self):
        ops.OPS["render_animation"]({**SMALL, "frames": str(self.ws / "all/f_"), "start": 1, "end": LAST})
        self.setUp_again()
        ops.OPS["render_animation"]({**SMALL, "frames": str(self.ws / "part/f_"), "start": LAST, "end": LAST})
        a, b = pixels(self.all / f"all/f_{LAST:04d}.png"), pixels(self.ws / f"part/f_{LAST:04d}.png")
        self.assertLess(np.abs(a - b).max(), 1 / 255 + 1e-6)

    def setUp_again(self):
        self.all = self.ws
        self.addCleanup(shutil.rmtree, self.all, True)
        self.setUp()

    def test_alembic_moves(self):
        ops.OPS["alembic_export"]({"output": str(self.ws / "a.abc"), "frames": [1, LAST]})
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.wm.alembic_import(filepath=str(self.ws / "a.abc"), as_background_job=False)
        self.assertLess(height("Box", LAST), height("Box", 1) - 1)
        self.assertLess(height("Sheet", LAST), height("Sheet", 1) - 0.4)

    def test_usd_moves(self):
        ops.OPS["usd_export"]({"output": str(self.ws / "a.usdc"), "animation": True, "frames": [1, LAST]})
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.wm.usd_import(filepath=str(self.ws / "a.usdc"))
        self.assertLess(height("Box", LAST), height("Box", 1) - 1)
        self.assertLess(height("Sheet", LAST), height("Sheet", 1) - 0.4)

    def test_keys_made_from_the_middle_are_right(self):
        ops.OPS["sim_to_keys"]({"objects": ["Box"], "frames": [LAST - 1, LAST]})
        self.assertLess(height("Box", LAST), 1.3)

    def test_a_game_export_says_what_stands_still(self):
        r = ops.op_export_gltf({"output": str(self.ws / "a.glb")})
        self.assertTrue(any("Box" in w and "sim_to_keys" in w for w in r["warnings"]), r)

    def test_baked_physics_is_not_played_again(self):
        ops.OPS["bake_physics"]({"frames": [1, LAST]})
        self.assertIsNone(playback.Playback(self.sc).start)
        self.sc.frame_set(1)
        self.assertNotIn("physics", ops.op_set_timeline({"frame": LAST}))
        self.assertLess(height("Box"), 1.3)

    def test_a_scene_without_physics_only_jumps(self):
        for n in ("Box", "Ground", "Sheet"):
            ops.OPS["delete"]({"name": n})
        self.assertIsNone(playback.Playback(self.sc).start)


if __name__ == "__main__":
    unittest.main(argv=["playback"])
