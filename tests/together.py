"""One scene that needs most toolsets at once, checked after everything is in it.

    BLENDER_PATH=... python3 tests/together.py target/debug/blender-gpu-mcp OUT_DIR

Each toolset has its own tests, alone in an empty file. This one asks whether they leave each
other alone: a town in the hills, a square where a crowd passes an impossible triangle, a ball
that breaks a brick wall, and a walker who leaves through a door into a cell. Every measuring
tool runs again at the end, and once more after the server and Blender restart.
Standard library only. OUT_DIR/together.blend is the finished scene.
"""
# proof: {exe} {ws}
import json, os, subprocess, sys, time

exe, ws = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
SETS = "core,modeling,animation,render,vfx,precision,surface,worlds,motion,crowds,destruct,fluids,impossible,micro,interchange,handoff,style,video,editorial,rigging,matter,brushes"
LAST = 72


class Server:
    def __init__(self):
        self.n = 0
        self.p = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", SETS], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "together", "version": "0"}})

    def rpc(self, method, params):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        while True:
            m = json.loads(self.p.stdout.readline())
            if m.get("id") == self.n:
                return m["result"]

    def __call__(self, name, /, **args):
        at = time.time()
        r = self.rpc("tools/call", {"name": name, "arguments": args})
        text = r["content"][0]["text"]
        assert not r["isError"], f"{name}: {text[:900]}"
        print(f"{time.time() - at:6.1f} s  {name}: {text[:170]}", flush=True)
        text = text[text.find("\n{") + 1:] if text.startswith("Continuing") else text
        return json.loads(text) if text.startswith("{") else text

    def stop(self):
        self.p.stdin.close()
        assert self.p.wait(timeout=120) == 0


s = Server()
s("reset_scene")
s("set_timeline", fps=24, frame_start=1, frame_end=LAST)

# The far side of the door first: micro_stage brings its own camera, light and background, which the square replaces below.
FAR = [3000, 0, 500]
s("micro_stage", field_um=40, um_per_unit=4, target=FAR, scale_bar=False)
s("cell_new", name="Cell", kind="animal", cutaway=True, location=[FAR[0] + 7, FAR[1] + 7, FAR[2] - 4])
s("virus_new", name="Visitor", kind="corona", size_um=4, location=[FAR[0] + 2.6, FAR[1] + 3.6, FAR[2] - 0.6])
s("add_primitive", kind="uv_sphere", name="Fluid", size=60, location=FAR)
s("set_material", name="Fluid", material="Fluid", base_color=[0, 0, 0, 1], emission_color=[0.01, 0.10, 0.16, 1], emission_strength=1)
micro = s("micro_info")

# Land, a town and trees.
s("terrain_new", name="Land", preset="hills", size=700, resolution=257, seed=6, height=70)
s("terrain_shape", terrain="Land", features=[{"kind": "flatten", "points": [[0, 0]], "radius": 130, "blend": 70, "level": 0}])
town = s("city_new", name="Town", terrain="Land", style="oldtown", center=[14, 66], size=[120, 70], block_size=34, lot_area=160, parks=0, seed=3)
for i in (1, 2):
    s("prop_new", name=f"Pine {i}", kind="pine", seed=i, location=[0, 0, -500])
s("add_primitive", kind="plane", name="Square", size=52, location=[0, 0, 0.05])
s("surface_material", objects=["Square"], material="Paving", layers=[{"preset": "concrete"}, {"preset": "dirt", "mask": {"by": "noise", "amount": 0.3}}])
forest = s("scatter", name="Forest", surface="Land", objects=["Pine 1", "Pine 2"], density=0.012, slope=[0, 35], seed=2,
           avoid=[{"object": "Square", "distance": 14}, {"object": "Town Blocks", "distance": 6}])
assert forest["instances"] > 500, forest

# An exact part from the precision kernel, worn by the surface tools.
s("precise_model", code="Ring = cyl(1.6, 0.5, segs=64) | cut(cyl(1.0, 1, segs=64)) | cut(cyl(0.14, 1), at=[(1.3,0,0),(-1.3,0,0),(0,1.3,0),(0,-1.3,0)])", place=True)
s("transform", name="Ring", location=[-9.5, 3, 1.7], rotation_deg=[90, 0, 20], on="Square")
s("surface_material", objects=["Ring"], material="Old bronze", layers=[{"preset": "copper"}, {"preset": "plain", "color": [0.16, 0.42, 0.34], "mask": {"by": "cavity", "amount": 0.5}}])
ring = s("mesh_info", object="Ring")

# The wall gets its material before it breaks, so the pieces must carry it.
s("add_primitive", kind="cube", name="Wall", size=1, scale=[5, 0.35, 2.6], location=[-3.6, 3, 1.35])
s("rigid_body", objects=["Square"], type="passive", shape="mesh")
s("set_material", name="Wall", material="Brick", base_color=[0.42, 0.13, 0.07, 1], roughness=0.9)
broken = s("fracture", object="Wall", pattern="bricks", brick_size=[0.5, 0.22], material="brick", inner_color=[0.6, 0.35, 0.25])
s("fracture_bond", group="Wall pieces", anchor=["-z"])
s("strike", at=[-3.4, 3.1, 1.5], **{"from": [-6.5, 13, 3.0]}, speed=17, frame=24, name="Ball", radius=0.45)
baked = s("destruct_bake", frames=[1, LAST])
assert baked["bonds_torn"] > 20 and 23 <= baked["first_motion"] <= 26, baked

# People: a crowd that walks round the wall, and one who walks through the door.
s("biped_new", name="Extra", height=1.72, location=[0, -400, 0], face=False)
s("crowd_cast", name="People", members=[{"object": "Extra"}], poses=32,
  colors=[{"material": "ExtraTop", "choices": [[0.7, 0.1, 0.08, 1], [0.08, 0.25, 0.7, 1], [0.8, 0.55, 0.1, 1], [0.1, 0.45, 0.3, 1]]}])
crowd = s("crowd_new", name="Passers", cast="People", ground="Square", obstacles=["Wall", "Ring"], seed=5, groups=[
    {"count": 24, "start": {"center": [-15, 11, 0], "size": [14, 7, 0]}, "route": [[20, 11, 0]]},
    {"count": 24, "start": {"center": [15, 11, 0], "size": [14, 7, 0]}, "route": [[-20, 11, 0]]}])
s("biped_new", name="Hero", height=1.8, location=[5.2, -2.6, 0.05], heading_deg=180)
s("gait_cycle", armature="Hero", name="Stroll", style="walk", speed=1.5)
s("clip_use", armature="Hero", clip="Stroll", start=1, until=LAST)
s("portal_pair", name="Door", a_location=[5.2, 0, 1.75], a_facing=[0, -1, 0], b_location=FAR, b_facing=[0, 1, 0],
  width=2.6, height=3.4, rim=0.12, rim_glow=6, a_color=[0.2, 0.7, 1], b_color=[0.2, 0.7, 1])
crossed = [s("portal_send", object=part, portal="Door A", frames=[1, LAST])["crosses_at_frame"] for part in ("HeroBody", "HeroHead")]
assert max(crossed) - min(crossed) <= 6, crossed

# A guard who stands breathing with full rig controls, and turns the head on top of that motion.
s("biped_new", name="Guard", height=1.85, location=[10, -6, 0.05], heading_deg=230)
s("gait_cycle", armature="Guard", name="Breathe", style="idle")
s("control_rig", armature="Guard")
s("clip_use", armature="Guard", clip="Breathe", start=1, until=LAST)
copied = s("rig_transfer", armature="Guard", to="controls", start=1, end=LAST)
assert copied["largest_difference"]["mm"] < 0.1, copied
s("control_keys", armature="Guard", on_top=True, keys=[
    {"frame": 20, "controls": {"head": {"turn_deg": [0, 0, 0]}}}, {"frame": 40, "controls": {"head": {"turn_deg": [0, 30, 0]}}}])

# A steel ball let go from 2 m under the scene's own gravity, among people and bricks that it must leave alone.
s("add_primitive", kind="uv_sphere", name="Steel ball", size=0.3, location=[6, -9, 0.05 + 0.15 + 2])
s("matter", objects=["Steel ball"], material="steel")
s("matter", objects=["Square"], material="concrete", behaves="still")
dropped = s("matter_bake", frames=[1, LAST])
fell = next(o for o in dropped["objects"] if o["object"] == "Steel ball")["first_hit"]  # 0.639 s and 6.26 m/s from 2 m
assert fell[0] == 17 and abs(fell[1] - 6.26) < 0.05, dropped

# A boulder shaped by one of Blender's own brushes.
s("add_primitive", kind="uv_sphere", name="Boulder", size=1.6, segments=96, location=[-14, -8, 0.7])
smooth = s("mesh_info", object="Boulder")["bounds_max"][2]
s("brush_stroke", object="Boulder", mode="sculpt", brush="Clay Strips", radius=0.5, strength=1, strokes=[{"path": [[-14.4, -8, 1.5], [-13.6, -8, 1.5]]}])
boulder = s("mesh_info", object="Boulder")
assert boulder["bounds_max"][2] > smooth + 0.01, (smooth, boulder)

# A basin with a floating cork, and a square still wet from rain.
s("add_primitive", kind="cube", name="Basin", size=1, scale=[4.4, 3.4, 0.7], location=[-8.8, -4, 0.4])
s("add_primitive", kind="cube", name="Hollow", size=1, scale=[4, 3, 0.7], location=[-8.8, -4, 0.55])
s("boolean", object="Basin", cutter="Hollow", operation="difference")
s("surface_material", objects=["Basin"], material="Basin stone", layers=[{"preset": "stone"}])
s("add_primitive", kind="uv_sphere", name="Cork", size=0.8, location=[-9.1, -4.1, 1.9])
s("set_material", name="Cork", material="Cork", base_color=[0.8, 0.12, 0.05, 1])
s("water_surface", name="Pool", size=[4, 3], depth=0.4, location=[-8.8, -4, 0.6], frames=[1, LAST], resolution=96,
  floats=[{"object": "Cork", "density": 200}])
s("wet_surface", objects=["Square"], wetness=0.6, puddles=0.25, puddle_size=3)

# The camera sees all three axes at a slant, as an impossible object needs, and it moves, so the triangle is solved again on every frame.
s("world_sky", kind="sky", sun_elevation_deg=24, rotation_deg=215)
eye = s("set_camera", location=[-15, -17, 13], target=[-0.3, 5, 2.4], lens_mm=38)["camera"]
s("keyframe", name=eye, frame=1, location=[-15, -17, 13])
s("keyframe", name=eye, frame=LAST, location=[-12.5, -18, 12])
s("impossible_object", name="Triangle", kind="triangle", size=4.2, location=[1.5, 4.5, 4.4], frames=[1, LAST],
  colors=[[0.9, 0.35, 0.08], [0.95, 0.75, 0.2], [0.35, 0.08, 0.05]])


def measure(s):
    """What every toolset says about its own part of the scene, now that the rest is there."""
    out = {}
    c = s("impossible_check", object="Triangle")
    assert c["verdict"] == "holds" and c["frames_checked"] == LAST and c["worst_error_px"] < 0.05, c
    c = s("crowd_info", crowd="Passers")
    assert c["agents"] == 48 and c["frames_with_contact"] == 0, c
    out["crowd"] = c["closest_gap_cm"]
    c = s("destruct_info")["groups"][0]
    assert c["pieces"] == broken["pieces"] and c["keyed_frames"] == [1, LAST], c
    c = s("motion_info", clip="Stroll", armature="Hero")
    assert c["measured"]["fits"] and c["measured"]["lowest_foot_cm"] >= -0.1, c
    c = s("mesh_info", object="Ring")
    assert c["watertight"] and c["faces"] == ring["faces"] and c["materials"] == ["Old bronze"], c
    assert s("mesh_info", object="Boulder") == boulder
    # The whole reply: sizes in micrometres, the scale, the field. A town must not change a cell.
    assert s("micro_info") == micro
    c = s("fluids_info")
    assert "Pool" in json.dumps(c) and "Square" in json.dumps(c), c
    out["water"] = c
    c = s("world_report")
    out["trees"] = next(x["instances"] for x in c["layers"] if x["layer"] == "Forest")
    assert out["trees"] == forest["instances"], c
    out["guard"] = s("rig_info", armature="Guard")
    out["matter"] = s("matter_info")
    out["first objects"] = s("list_objects")["objects"]
    return out


first = measure(s)
view = s("scene_check", subject="Triangle", frame=1)
triangle = next(o for o in view["objects"] if o["name"] == "Triangle")
assert triangle["hidden"] == 0 and triangle["in_frame"] == 1, triangle

# Out to another studio, measured against the scene by OpenUSD, and out to an engine.
s("usd_export", output="out/hero.usdc", objects=["Hero", "HeroBody", "HeroHead", "Ring", eye], animation=True)
sent = s("exchange_check", path="out/hero.usdc", tolerance_mm=0.5)
assert sent["verdict"] in ("match", "matches", "pass", "ok"), sent
pack = s("handoff_pack", shot="Square", tier="draft", engine="cycles", samples=1, width=192, height=108, frames=[1, LAST], controls=["beauty", "depth"])
assert "Triangle" in pack["warning"], pack
# The shot goes into an edit, and the edit out to another editor.
s("scene_use", name="Cut", create=True)
s("strip_add", kind="image", path="handoff/Square/beauty_start.png", name="Square shot", start=1, length=LAST, channel=1)
s("edit_export", output="out/cut.otio", scene="Cut")
assert s("edit_check", path="out/cut.otio", scene="Cut")["verdict"] == "pass"
s("scene_use", name="Scene")

# A drawn look goes over everything and comes off again without a trace.
s("style_recipe", name="ink-town", look="comic")
s("style_apply", recipe="ink-town")
s("style_apply", clear=True)
assert measure(s) == first, "a style left something behind"

s("render", output="together.png", engine="cycles", device="cpu", samples=4, width=320, height=180)
s("save_blend", output="together.blend")
s.stop()

# A new server and a new Blender: the same scene, the same measurements.
s = Server()
again = measure(s)
assert again == first, (first, again)
s.stop()
print("TOGETHER OK")
