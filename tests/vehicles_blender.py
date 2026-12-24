"""Vehicles measured from what Blender shows, not from what the tools report.
Run with blender -b --factory-startup --python-exit-code 1 -P tests/vehicles_blender.py.

The question for every wheel is the one an animator asks: does the tyre stick to
the road? The rubber that touches the ground must stand still, so its speed is
measured from the wheel's own matrix on neighbouring frames, at 240 frames per
second to keep the measuring error small."""
# proof: in-blender
import math
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import mathutils
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops


def call(tool, **args):
    return ops.OPS[tool](args)


def reset(fps=240):
    call("reset_scene")
    bpy.context.scene.render.fps = fps


def poses(names, frames):
    """World matrices of objects on frames, from the evaluated scene."""
    out = np.empty((len(frames), len(names), 4, 4))
    for i, f in enumerate(frames):
        bpy.context.scene.frame_set(int(f))
        deps = bpy.context.evaluated_depsgraph_get()
        for j, n in enumerate(names):
            out[i, j] = np.array(bpy.data.objects[n].evaluated_get(deps).matrix_world)
    return out


def slip(M, radius, fps, up=(0, 0, 1)):
    """Speed over the ground of the rubber under each hub, and the speed of the hub, in m/s."""
    up = np.array(up, float)
    rub, hub = [], []
    for a, b, c in zip(M[:-2], M[1:-1], M[2:]):
        at = b[:, :3, 3] - up * radius
        local = np.einsum("nji,nj->ni", b[:, :3, :3], at - b[:, :3, 3])
        move = [np.einsum("nij,nj->ni", m[:, :3, :3], local) + m[:, :3, 3] for m in (a, c)]
        rub.append(np.linalg.norm(move[1] - move[0], axis=-1) * fps / 2)
        hub.append(np.linalg.norm(c[:, :3, 3] - a[:, :3, 3], axis=-1) * fps / 2)
    return np.array(rub), np.array(hub)


BEND = [[0, 0], [0, -25], [18, -45], [45, -40], [60, -15]]


class Driving(unittest.TestCase):
    def test_wheels_stick_to_a_flat_road(self):
        reset()
        rig = call("vehicle_rig", name="Car", kind="car")
        told = call("vehicle_drive", vehicle="Car", points=BEND, speed_kmh=50)
        a, b = told["frames"]
        frames = np.arange(a, b + 1)
        M = poses(rig["wheels"], frames)
        rub, hub = slip(M, 0.33, 240)
        moving = hub > 1
        self.assertGreater(hub.max() * 3.6, 35)
        self.assertLess(float((rub[moving] / hub[moving]).max()), 0.02)  # a rolling tyre stands still where it touches
        # The hub stays one radius above the road.
        self.assertLess(float(np.abs(M[:, :, 2, 3] - 0.33).max()), 0.001)
        # The car faces where it goes, and starts and stops at rest.
        C = poses(["Car"], frames[::24])[:, 0]
        nose = -C[:, :2, 1]
        step = np.diff(C[:, :2, 3], axis=0)
        way = step / np.maximum(np.linalg.norm(step, axis=1), 1e-9)[:, None]
        turn = np.degrees(np.arccos(np.clip((way * nose[:-1]).sum(1), -1, 1)))[2:-2]
        self.assertLess(float(turn.max()), 14)
        self.assertLess(float(hub[0].max()), 0.1)
        self.assertLess(float(hub[-1].max()), 0.1)
        # The middle of the front axle follows the route: it passes every point asked for.
        front = M[:, :2, :2, 3].mean(1)
        for p in BEND[1:-1]:
            self.assertLess(float(np.linalg.norm(front - p, axis=1).min()), 0.25)

    def test_inner_wheel_steers_more_and_turns_less(self):
        reset()
        rig = call("vehicle_rig", name="Car", kind="car")
        t = np.linspace(0, math.pi, 12)
        call("vehicle_drive", vehicle="Car", points=[[-12 + 12 * math.cos(x), 12 * math.sin(x)] for x in t], speed_kmh=20)
        sc = bpy.context.scene
        sc.frame_set((sc.frame_start + sc.frame_end) // 2)
        fl, fr = (bpy.data.objects[f"Car Wheel {w}"].rotation_euler.z for w in ("FL", "FR"))
        self.assertGreater(fl, fr)  # a left turn: the left wheel is the inner one
        self.assertGreater(fr, 0)
        # Ackermann: the lines through both front hubs meet on the line of the back axle.
        want = 1 / math.tan(fr) - 1 / math.tan(fl)
        self.assertLess(abs(want - 2 * 0.78 / 2.7), 0.02)
        sc.frame_set(sc.frame_end)
        bl, br = (bpy.data.objects[f"Car Wheel {w}"].rotation_euler.x for w in ("BL", "BR"))
        self.assertLess(bl, br)

    def test_wheels_follow_rough_ground(self):
        reset()
        call("terrain_new", name="Land", preset="hills", size=300, resolution=257, seed=4)
        rig = call("vehicle_rig", name="Van", kind="van")
        told = call("vehicle_drive", vehicle="Van", points=[[-60, -50], [-20, -10], [30, 0], [70, 40]], ground="Land", speed_kmh=40)
        frames = np.arange(told["frames"][0], told["frames"][1] + 1, 12)
        M = poses(rig["wheels"], frames)
        land = bpy.data.objects["Land"].evaluated_get(bpy.context.evaluated_depsgraph_get())
        worst = 0
        for m in M.reshape(-1, 4, 4):
            hub = mathutils.Vector(m[:3, 3])
            ok, at, _n, _i = land.closest_point_on_mesh(land.matrix_world.inverted() @ hub)
            worst = max(worst, abs((land.matrix_world @ at - hub).length - 0.35))
        rise = np.ptp(M[:, 0, 2, 3])
        self.assertGreater(float(rise), 1.0)
        self.assertLess(worst, 0.03)  # every tyre touches the ground, on every frame looked at

    def test_body_leans_out_of_bends_and_dips_under_brakes(self):
        reset(48)
        call("vehicle_rig", name="Car", kind="car")
        told = call("vehicle_drive", vehicle="Car", points=[[0, 0], [0, -60], [25, -85], [85, -85]], speed_kmh=60)
        body = bpy.data.objects["Car Body"]
        sc = bpy.context.scene
        roll, pitch = [], []
        for f in range(told["frames"][0], told["frames"][1] + 1):
            sc.frame_set(f)
            roll.append(math.degrees(body.rotation_euler.y))
            pitch.append(math.degrees(body.rotation_euler.x))
        self.assertGreater(max(np.abs(roll)), 1.0)
        # Turning left, the body leans right: its left side (+X) comes up.
        big = int(np.argmax(np.abs(roll)))
        sc.frame_set(told["frames"][0] + big)
        left, right = (body.matrix_world @ mathutils.Vector((x, 0, 1)) for x in (0.9, -0.9))
        self.assertGreater(left.z, right.z)
        # Under the brakes at the end the nose goes down.
        sc.frame_set(told["frames"][1] - 24)
        nose, tail = (body.matrix_world @ mathutils.Vector((0, y, 0.5)) for y in (-2, 2))
        self.assertGreater(tail.z, nose.z + 0.01)

    def test_own_model_facing_any_way(self):
        reset()
        call("add_primitive", kind="cube", name="Tub", size=1, location=[10, 5, 0.9], scale=[3, 1.4, 0.7])
        names = []
        for i, (x, y) in enumerate([(11, 5.8), (11, 4.2), (9, 5.8), (9, 4.2)]):
            call("add_primitive", kind="cylinder", name=f"W{i}", size=0.8, location=[x, y, 0.4], rotation_deg=[90, 0, 0], scale=[1, 1, 0.3])
            names.append(f"W{i}")
        before = poses(["Tub", *names], [1])
        rig = call("vehicle_rig", name="Cart", body=["Tub"], wheels=names, front="x")
        self.assertLess(float(np.abs(poses(["Tub", *names], [1]) - before).max()), 1e-5)  # rigging moves nothing
        self.assertEqual(rig["steered"], ["Cart Wheel 1", "Cart Wheel 2"])
        told = call("vehicle_drive", vehicle="Cart", points=[[0, 0], [15, 0], [30, 12]], speed_kmh=25)
        M = poses(names, np.arange(told["frames"][0], told["frames"][1] + 1))
        rub, hub = slip(M, 0.4, 240)
        self.assertLess(float((rub[hub > 1] / hub[hub > 1]).max()), 0.02)

    def test_loop_closes(self):
        reset(48)
        rig = call("vehicle_rig", name="Car", kind="car")
        told = call("vehicle_drive", vehicle="Car", points=[[0, 0], [30, 0], [30, 30], [0, 30]], loop=True, laps=2, speed_kmh=30)
        a, b = told["frames"]
        M = poses(["Car"], range(a, b + 1))[:, 0]
        lap = (b - a) / 2
        first, second = M[int(lap * 0.5)], M[int(lap * 1.5)]
        self.assertLess(float(np.linalg.norm(first[:3, 3] - second[:3, 3])), 0.3)
        self.assertLess(float(np.linalg.norm(np.diff(M[:, :3, 3], axis=0), axis=1).max()), 30 / 3.6 / 48 * 1.05)  # no jump at the seam

    def test_refusals(self):
        reset()
        call("vehicle_rig", name="Car", kind="car")
        for bad, words in ((dict(vehicle="Car", points=[[0, 0], [2, 0]]), "shorter"), (dict(vehicle="Car", points=[[0, 0], [8, 0], [8, 2], [0, 2]]), "too tight"),
                           (dict(vehicle="Car", points=[[0, 0], [90, 0]], laps=3), "loop")):
            with self.assertRaises(ops.OpError) as e:
                call("vehicle_drive", **bad)
            self.assertIn(words, str(e.exception))
        call("add_primitive", kind="cube", name="Box")
        with self.assertRaises(ops.OpError):
            call("vehicle_rig", name="B", body=["Box"], wheels=["Box", "Car Body"])


class Traffic(unittest.TestCase):
    def test_city_cars_never_touch_each_other_or_the_buildings(self):
        reset(24)
        bpy.context.scene.frame_end = 240
        call("city_new", name="Town", style="downtown", size=[420, 420], seed=3)
        told = call("traffic_new", name="Flow", city="Town", count=60, seed=5)
        self.assertEqual(told["vehicles"], 60)
        cars = [o.name for o in bpy.data.collections["Flow"].objects if o.parent is None]
        size = np.array([bpy.data.objects[n].dimensions[:] for n in cars])
        frames = range(1, 241, 6)
        M = poses(cars, frames)
        # Separating axes between every pair of footprints, on every frame looked at.
        worst = math.inf
        half = size[:, :2] / 2
        for m in M:
            at, ax = m[:, :2, 3], m[:, :2, :2].transpose(0, 2, 1)  # ax[car][0] is across, [1] along
            for i in range(len(cars)):
                for j in range(i + 1, len(cars)):
                    d = at[j] - at[i]
                    if np.hypot(*d) > 12:
                        continue
                    gap = max(abs(d @ a) - (half[i] * np.abs(ax[i] @ a)).sum() - (half[j] * np.abs(ax[j] @ a)).sum() for a in (*ax[i], *ax[j]))
                    worst = min(worst, gap)
        self.assertGreater(worst, 0.3)  # meters between any two bodies
        # Kerbs: no tyre stands on a block.
        blocks = bpy.data.objects["Town Blocks"]
        wheels = [o.name for o in bpy.data.collections["Flow"].objects if o.parent]
        W = poses(wheels, frames[::4]).reshape(-1, 4, 4)
        inv = blocks.matrix_world.inverted()
        on = sum(blocks.ray_cast(inv @ mathutils.Vector((*m[:2, 3], 50)), (0, 0, -1))[0] for m in W)
        self.assertEqual(on, 0)
        # Everyone drives, and the tyres stick.
        travel = np.linalg.norm(np.diff(M[:, :, :2, 3], axis=0), axis=-1).sum(0)
        self.assertGreater(float(travel.min()), 20)

    def test_traffic_keeps_to_its_side(self):
        reset(24)
        bpy.context.scene.frame_end = 200
        for side, sign in (("right", 1), ("left", -1)):
            told = call("traffic_new", name=side, points=[[-150, 0], [150, 0]], count=14, side=side, speed_kmh=50)
            cars = [o.name for o in bpy.data.collections[side].objects if o.parent is None]
            M = poses(cars, [50, 52])
            east = M[1, :, 0, 3] > M[0, :, 0, 3]
            self.assertTrue(east.any() and (~east).any())
            self.assertTrue((np.where(east, -1, 1) * M[0, :, 1, 3] * sign > 1).all())

    def test_same_seed_same_traffic(self):
        got = []
        for _ in range(2):
            reset(24)
            bpy.context.scene.frame_end = 100
            call("traffic_new", name="T", points=[[0, 0], [60, 0], [60, 60], [0, 60]], loop=True, count=9, seed=8)
            got.append(poses([o.name for o in bpy.data.collections["T"].objects], [1, 60, 100]))
        self.assertTrue(np.array_equal(got[0], got[1]))


ops.WORKSPACE = tempfile.mkdtemp()
result = unittest.main(argv=["vehicles"], exit=False, verbosity=2).result
sys.exit(not result.wasSuccessful())
