"""The dragon toolset through the real MCP server, the way a client uses it: a
dragon that flies, eats, lands, drinks and catches a fish, its fire, the far
country, the splashes, the cuts, and one rendered frame.

    BLENDER_PATH=... python3 tests/dragon.py target/debug/blender-gpu-mcp OUT_DIR
Standard library only."""
# proof: {exe} {ws}
import json, math, os, shutil, subprocess, sys, tempfile

exe, ws = sys.argv[1], os.path.realpath(sys.argv[2])
if not ws.startswith((os.path.realpath(tempfile.gettempdir()) + os.sep, "/tmp/", "/private/tmp/")):
    sys.exit(f"refusing to use {ws!r}: pass a new folder under the temp dir")
shutil.rmtree(ws, ignore_errors=True)
os.makedirs(ws)


class Server:
    def __init__(self):
        self.p = subprocess.Popen([exe, "serve", "--workspace", ws, "--no-resume", "--toolsets", "core,dragon,render,animation,advanced,modeling,video,editable"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env={**os.environ, "BGMCP_HEADLESS": "1"})
        self.n = 0
        self.rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "dragon-check", "version": "0"}})

    def rpc(self, method, params):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        while True:
            m = json.loads(self.p.stdout.readline())
            if m.get("id") == self.n:
                return m

    def __call__(self, tool, ok=True, **args):
        r = self.rpc("tools/call", {"name": tool, "arguments": args})
        r = r.get("result") or {"isError": True, "content": [{"text": json.dumps(r["error"])}]}
        text = r["content"][0]["text"]
        print(f"{'err' if r['isError'] else 'ok '} {tool}: {text.splitlines()[0][:170]}")
        assert r["isError"] != ok, f"{tool}: expected {'success' if ok else 'a refusal'}: {text[:600]}"
        try:
            return json.loads(text)
        except ValueError:
            return text


s = Server()
s("reset_scene")
s("render_settings", frame_range=[1, 48], fps=24)
n = 41
s("mesh_from_data", name="Meadow", vertices=[[3 * x - 60, 3 * y - 60, .2 * math.sin(x) * math.cos(y)] for y in range(n) for x in range(n)],
  faces=[[y * n + x, y * n + x + 1, y * n + n + x + 1, y * n + n + x] for y in range(n - 1) for x in range(n - 1)])

# ---- the far country
s("mountains_new", ok=False, ground="Meadow", nearest=300, farthest=200)
assert "no material" in s("mountains_new", ok=False, ground="Meadow", lake={"level": 0, "from_y": -60, "x": [-9, 9], "material": "Nobody's water"})
s("set_material", name="Meadow", material="Mountains Rock", base_color=[1, 0, 0, 1])             # an artist's own, by the same name: the peak and the cave still find the air
land = s("mountains_new", ground="Meadow", seed=3, count=6, detail=0.3, plants=0.002, land_plants=0.0005, clear_views=[{"toward": [0, -1], "degrees": 15}])
s("mountains_new", ok=False, ground="Meadow")
s("mountains_new", ok=False, ground="Nothing", name="Other")
top = s("mountains_peak", name="Snow", at=[0, -3600, -20], height=1400)
assert 1200 < top["top_z"] < 1500, top
s("mountains_cave", name="Home", at=[100, 40, 12], facing=[-1, 0])
s("mountains_cave", ok=False, name="Home 2", at=[100, 40, 12], facing=[0, 0])

# ---- the dragon: carries a fish, lands on the water, drinks, catches one that leaps
s("dragon_new", name="Long", detail=0.4)
s("dragon_new", ok=False, name="Long")
s("dragon_new", ok=False, name="Far", detail=0.25, air_of="Hills nobody made")
s("dragon_act", ok=False, dragon="Meadow", path=[{"t": 0, "at": [0, 0, 5]}, {"t": 3, "at": [0, -9, 5]}])
s("dragon_act", ok=False, dragon="Long", seconds=5, path=[{"t": 0, "at": [0, 0, 5]}, {"t": 3, "at": [0, -9, 5]}])
W = 0.5
score = dict(dragon="Long", seconds=14, water_level=W,
             path=[{"t": t, "at": p} for t, p in ((-2, [0, 60, 9]), (0, [0, 48, 9]), (3, [0, 24, 7]), (5, [0, 9, 2.4]), (7, [0, -1, W + .12]), (9, [0, -3, W + .12]), (14, [0, -4, W + .12]))],
             swim=[{"t": 0, "do": "cruise"}, {"t": 3, "take": 2, "do": "land"}, {"t": 5.5, "take": 2, "do": "float"}], afloat=[{"t": 0, "to": 0}, {"t": 6, "take": 1.5, "to": 1}],
             hold=[{"t": 0, "to": 1}, {"t": 3.2, "take": 1.2, "to": 0}],
             head=[{"t": 0, "do": "ahead"}, {"t": .3, "take": 1.4, "do": "eat"}, {"t": 2.6, "take": 1.5, "do": "ahead"}, {"t": 7, "take": 2, "do": "upright"}, {"t": 12.9, "take": 1, "do": "swallow"}],
             bites=[{"t": 2.1}], blink=[1, 6, 10], fish=[{"name": "Supper", "eaten": [2.1]}, {"name": "Leaper", "length": .9, "leap": {"t": 11.4, "from": [4, -7.5, W], "at": [1.2, -7.1, W + 2.0], "caught": 12.3}}])
act = s("dragon_act", **score)
assert act["frames"] == [1, 337], act
caught = [f for f in act["fish"] if f["name"] == "Leaper"][0]
assert caught["mouth_misses_by_cm"] < 25, caught
assert act["splashes"] and abs(act["splashes"][0]["t"] - 11.4) < .1, act["splashes"]
far = json.loads(json.dumps(score))
far["fish"][1]["leap"]["at"] = [1.2, -12, W + 2.0]
assert "out of reach" in s("dragon_act", **far)["fish"][1]["note"]
again = s("dragon_act", **score)
keys = s("anim_info", object="Leaper")["object"]["shape_keys"]        # new keys start fully on: a whole fish would come out bitten
assert all(keys[k] == 0 for k in ("Bite 1", "Bite 2", "Bite 3")), keys
assert again == act, "the same score must give the same flight"
s("dragon_fire", dragon="Long", from_t=9.5, to_t=10.4)
plain, thins = (s("dragon_fire", dragon="Long", from_t=1, to_t=2, name=k, **a)["frames"] for k, a in (("Torn", {}), ("Thinning", {"fade": 1})))
assert plain[0] == thins[0] and thins[1] - plain[1] == 24, (plain, thins)          # a second longer
s("dragon_fire", ok=False, dragon="Long", from_t=3, to_t=2, name="Backward")

# ---- what an artist made is never taken for a fish, and an action of theirs is never thrown away
s("add_primitive", kind="cube", name="Face", location=[50, 50, 0])
s("keyframe", object="Face", frame=1, location=[50, 50, 0])
s("keyframe", object="Face", frame=20, location=[50, 50, 3])
before = [s("anim_info", object="Face"), s("anim_info", object="Long")]
assert "not a fish" in s("dragon_act", ok=False, dragon="Long", **{**{k: v for k, v in score.items() if k != "dragon"}, "fish": [{"name": "Face", "eaten": [1]}]})
assert [s("anim_info", object="Face"), s("anim_info", object="Long")] == before, "a refused score must leave everything as it was"
theirs = "Snack Move"                                   # the name the tool would give its own action
s("set_props", target="actions/FaceAction", props={"name": theirs})
def played():
    a = s("anim_info", object="Face")
    return a["object"], [x for x in a["actions"] if x["name"] == theirs]
kept = played()
assert kept[1] and kept[1][0]["users"] == 1, kept
s("dragon_act", **{**score, "fish": [*score["fish"], {"name": "Snack", "eaten": [6]}]})
assert played() == kept, "an artist's action with the name of ours must stay"
s("dragon_act", ok=False, **{**score, "fish": [{"name": "Snack", "eaten": [6]}, {"name": "Snack", "eaten": [7]}]})
late = json.loads(json.dumps(score))
late["fish"][1]["leap"]["caught"] = 15
s("dragon_act", ok=False, **late)
s("dragon_act", ok=False, **{**score, "fish": [{"name": "Idle"}]})
assert played() == kept

# ---- a second dragon that watches and bites the first
s("dragon_new", name="Rival", detail=0.4, length=39)
near = [{"t": t, "at": [14, y, 6]} for t, y in ((-1, 30), (0, 26), (3, 14), (6, 2))]
watch = lambda **k: [{"t": 0, "do": "ahead"}, {"t": 1, "take": 1, "do": "track", **k}]
s("dragon_new", name="Unflown", detail=0.4, air_of="Mountains")
s("dragon_act", ok=False, dragon="Rival", seconds=6, path=near, head=watch(follow={"dragon": "Unflown"}))
s("dragon_act", ok=False, dragon="Rival", seconds=6, path=near, head=watch(follow={"dragon": "Long", "bone": "wing"}))
s("dragon_act", ok=False, dragon="Rival", seconds=6, path=near, head=watch())
s("dragon_act", dragon="Unflown", seconds=.5, path=[{"t": 0, "at": [30, 0, 9]}, {"t": .5, "at": [30, -2, 9]}])
still = s("dragon_act", dragon="Unflown", seconds=2, path=[{"t": 0, "at": [30, 0, 9]}, {"t": 2, "at": [30, 0, 9]}], swim=[{"t": 0, "do": "perch"}])
assert all(isinstance(still[k], (int, float)) and still[k] == still[k] for k in ("head_off_target_cm", "most_pull_g")), still
s("dragon_act", ok=False, dragon="Rival", seconds=6, path=near, head=[{"t": 0, "do": "ahead", "follow": {"dragon": "Long"}}])
s("dragon_act", dragon="Rival", seconds=6, path=near, head=watch(follow={"dragon": "Long", "bone": "spine.4"}))
assert "fish of Long" in s("dragon_act", ok=False, dragon="Rival", seconds=6, path=near, fish=[{"name": "Snack", "eaten": [1]}])

# ---- water, plants, cuts
s("add_primitive", kind="plane", name="Lake", size=40, location=[0, 0, W])
wet = s("water_spray", name="Splash", water_level=W, splashes=[{"t": 11.4, "at": [4, -7.5, W], "drops": 500}, {"t": 6, "seconds": 2, "object": "Long", "bone": "spine.6", "only_below": 1.5, "drops": 800}])
assert wet["splashes"][0]["drops"] == 500 and 0 < wet["splashes"][1]["drops"] <= 800, wet
s("water_spray", ok=False, name="Splash", splashes=[{"t": 1, "at": [0, 0, W]}])
s("water_spray", ok=False, name="Air", splashes=[{"t": 1, "object": "Long", "bone": "wing"}])
hit = {"t": 11.4, "at": [4, -7.5, W], "drops": 4000, "hard": 12, "width": 2}
plain = s("water_spray", name="Fall", water_level=W, splashes=[hit])["splashes"][0]
assert plain["drop_mm"][0] < plain["drop_mm"][1] < 26, plain           # a hard splash throws no balls unless asked to
big = s("water_spray", name="Fall", water_level=W, replace=True, splashes=[{**hit, "largest": 5}])["splashes"][0]
fine = s("water_spray", name="Fall", water_level=W, replace=True, splashes=[{**hit, "largest": .01, "haze": 1, "haze_seconds": 2}])
low = fine["splashes"][0]
assert big["drop_mm"][1] > 40 and low["drop_mm"][1] <= 10 and low["haze"] == "Fall Haze 1", (big, low)
assert low["frames"][1] - low["frames"][0] == 48, low            # two seconds at 24 a second
again = s("water_spray", name="Fall", water_level=W, replace=True, splashes=[hit])
assert "Fall Haze 1" not in json.dumps(s("list_objects")), "the vapour of a replaced spray stayed"
assert again["frames"] == fine["frames"], (again, fine)            # a smaller drop keeps its flight
s("water_spray", ok=False, name="Trail", splashes=[{"t": 1, "object": "Long", "haze": 1}])
s("mesh_from_data", name="Tufts", vertices=[[x, y, 0] for x in range(-30, 31, 10) for y in range(-30, 31, 10)])
under = s("plants_clear", plants="Tufts", under="Lake", only_count=True)
assert 9 <= under["would_clear"] <= 25 and under["would_clear"] + under["left"] == 49, under     # 9 well inside the lake, 16 more on its rim
gone = s("plants_clear", plants="Tufts", under="Lake")
assert gone["cleared"] == under["would_clear"], gone
assert s("plants_clear", plants="Tufts", under="Lake")["cleared"] == 0
s("plants_clear", ok=False, plants="Meadow", under="Lake")
s("mesh_from_data", name="Shore", vertices=[[0, 0, 0], [2, 0, 0], [4, 0, 0], [0, 4, 5], [2, 4, 5], [4, 4, 5], [6, 4, 5]])
assert s("plants_clear", plants="Shore", under="Lake", only_count=True) == {"plants": "Shore", "would_clear": 3, "left": 4}, "plants above the water stay"
s("mesh_from_data", name="Bed", vertices=[[-1, -1, -2], [7, -1, -2], [7, 2, -2], [-1, 2, -2], [-1, 2, 3], [7, 2, 3], [7, 6, 3], [-1, 6, 3]], faces=[[0, 1, 2, 3], [4, 5, 6, 7]])
s("mesh_from_data", name="Hung", vertices=[[1, 0, 4], [3, 1, 4], [3, 4, 3.5], [5, 5, 3], [40, 0, 0]])   # two over the dug bed, two on the bank, one beside it all
assert s("plants_clear", plants="Hung", under="Lake", only_count=True)["would_clear"] == 0
hung = s("plants_clear", plants="Hung", under="Lake", ground="Bed")
assert hung["cleared"] == 2 and hung["left"] == 3 and hung["off_the_ground"] == 1 and "1 plants" in hung["note"], hung
s("plants_clear", ok=False, plants="Hung", under="Lake", settle=True)
s("mesh_from_data", name="Shelf", vertices=[[-9, -9, 2], [50, -9, 2], [50, 9, 2], [-9, 9, 2]], faces=[[0, 1, 2, 3]])
set_down = s("plants_clear", plants="Hung", under="Lake", ground="Shelf", settle=True)
assert set_down["cleared"] == 0 and set_down["settled"] == 3, set_down
assert s("plants_clear", plants="Hung", under="Lake", ground="Shelf", settle=True)["settled"] == 0, "what stands on the ground is left alone"
assert s("plants_clear", plants="Shore", under="Lake")["cleared"] == 3

shots = [{"name": "Wide", "from_t": 0, "to_t": 5, "lens": 30, "path": [{"t": 0, "at": [-22, 10, 6]}, {"t": 5, "at": [-20, 6, 5]}], "look": [{"at": [{"object": "Long", "bone": "spine.6"}]}]},
         {"name": "Close", "from_t": 5, "to_t": 14, "lens": 45, "ride": {"object": "Long", "bone": "neck.1", "toward": "spine.14"}, "path": [{"t": 5, "at": [9, -9, 1.5]}], "look": [{"at": [{"object": "Long", "bone": "head"}]}]}]
s("set_camera", location=[30, 30, 5], target=[0, 0, 0])
s("markers", add=[{"name": "My cut", "frame": 121, "camera": "Camera"}])
assert "at frame 121" in s("camera_shots", ok=False, shots=shots)     # it would have pushed the artist's own cut off the timeline
s("markers", remove=["My cut"])
assert "same frame" in s("camera_shots", ok=False, shots=[shots[0], {**shots[1], "from_t": 0}])
assert "stands on" in s("camera_shots", ok=False, shots=[shots[0], {"name": "Blind", "from_t": 5, "to_t": 6, "path": [{"t": 5, "at": [1, 1, 1]}], "look": [{"at": [{"point": [1, 1, 1]}]}]}])
cut = s("camera_shots", shots=shots)      # and the good shot beside the bad one was not made either, or its name would be taken
assert [c["frames"] for c in cut["shots"]] == [[1, 120], [121, 336]], cut
s("camera_shots", ok=False, shots=shots)
assert s("camera_shots", shots=shots, replace=True) == cut
# a dragon that waits before it leaves has its body behind it, not folded forward: seen from behind,
# a camera has to turn far from its chest to its back; seen from in front, hardly at all
def turn(at):
    return s("camera_shots", replace=True, shots=[{"name": "Still", "from_t": .1, "to_t": 1, "path": [{"t": 0, "at": at}], "look": [
        {"t": 0, "at": [{"object": "Unflown", "bone": "spine.1"}]}, {"t": .2, "take": .6, "at": [{"object": "Unflown", "bone": "spine.14"}]}]}])["shots"][0]["fastest_turn_deg_s"]
s("dragon_act", dragon="Unflown", seconds=2, path=[{"t": 0, "at": [30, 0, 9]}, {"t": 1, "at": [30, 0, 9]}, {"t": 2, "at": [34, 0, 9]}])
ahead, behind = turn([38, -4, 9]), turn([22, -4, 9])
s("markers", remove=["Still"])
assert behind > 2 * ahead, (ahead, behind)
s("camera_shots", ok=False, shots=[{**shots[0], "name": "Lost", "look": [{"at": [{"object": "Long", "bone": "wing"}]}]}])

s("add_light", name="Sunny", kind="sun", rotation_deg=[60, 0, 0])
assert abs(s("sun_glow", light="Sunny")["toward"][2] - .5) < .01
s("sun_glow", ok=False, light="Long")
s("set_material", name="Face", material="Dawn", base_color=[1, 0, 0, 1])
face = s("describe", target="materials/Dawn/node_tree", props=["nodes"])
s("sun_glow", light="Sunny", name="Dawn")
assert s("describe", target="materials/Dawn/node_tree", props=["nodes"]) == face, "a material that happens to have the sun's name must stay"

# the scene really shows it: the head is where the camera looks, on both sides of the cut
s("render_animation", frames="reel/shot_", format="png", start=119, end=122, engine="cycles", samples=4, width=320, height=180)
names = sorted(os.listdir(os.path.join(ws, "reel")))
assert len(names) == 4, names
sizes = [os.path.getsize(os.path.join(ws, "reel", n)) for n in names]
assert min(sizes) > 10_000 and len(set(sizes)) == 4, sizes


# ---- what a person does to the file by hand, in plain Blender, between two calls
def hand(code):
    """Save, run lines in Blender itself, open again. Returns what the lines put into `out`."""
    s("save_blend", output="hand.blend")
    lines = f"import bpy, json\nD, out = bpy.data, {{}}\n{code}\nbpy.ops.wm.save_mainfile()\nprint('OUT' + json.dumps(out))\n"
    with open(os.path.join(ws, "hand.py"), "w") as f:
        f.write(lines)
    r = subprocess.run([os.environ["BLENDER_PATH"], "-b", os.path.join(ws, "hand.blend"), "--python-exit-code", "1", "--python", os.path.join(ws, "hand.py")], capture_output=True, text=True)
    got = [x for x in r.stdout.splitlines() if x.startswith("OUT")]
    assert r.returncode == 0 and got, r.stdout[-1500:] + r.stderr[-1500:]
    s("open_blend", path="hand.blend")
    return json.loads(got[-1][3:])


LOOK = """
for o in D.objects:
    a = o.animation_data and o.animation_data.action
    out[o.name] = [[m.name for m in getattr(o.data, 'materials', []) if m], a.name if a else None, [c.name for c in o.users_scene]]
out['materials'], out['actions'] = sorted(m.name for m in D.materials), sorted(a.name for a in D.actions)
"""
cloud = {"t": 1, "at": [0, 0, 0], "hard": 4, "width": 1, "drops": 200, "haze": 1}
dry = {k: v for k, v in cloud.items() if k != "haze"}
again = lambda name, hit: s("water_spray", name=name, replace=True, splashes=[hit])

# a spray of another name knows its vapour, a repaint stays on it, and a motion changed by hand is made anew but not lost
s("reset_scene")
first = s("water_spray", name="Old", splashes=[cloud])
assert "in Scene" in first["render"] and "EEVEE" in first["eevee"], first
hand("""
D.objects['Old Haze 1'].data.materials[0] = D.materials.new('Repainted')
D.objects['Old'].name = 'Big Fall'
""")
new = s("water_spray", name="Old", splashes=[dry])          # another spray that now has the old name
assert "kept" not in new and "not_touched" not in new, new
moved = again("Big Fall", {**cloud, "t": 2})
assert moved["splashes"][0]["haze"] == "Old Haze 1" and moved["splashes"][0]["frames"][0] == 49 and "not_touched" not in moved, moved
seen = hand(LOOK + "D.objects['Old Haze 1'].animation_data.action.layers[0].strips[0].channelbags[0].fcurves[0].keyframe_points[5].co.y += 3\n")
assert seen["Old Haze 1"][0] == ["Repainted"] and [k for k in seen if "Haze" in k] == ["Old Haze 1"], seen
redone = again("Big Fall", cloud)
assert redone["kept"] == ["Old Haze 1 Move"] and "note" in redone, redone
assert again("Big Fall", dry)["not_touched"] == ["Old Haze 1"], "vapour with an artist's paint is not taken away"
seen = hand(LOOK)
assert seen["Old Haze 1"][0] == ["Repainted"] and "Old Haze 1 Move" in seen["actions"], seen
assert again("Big Fall", cloud)["splashes"][0]["haze"] == "Old Haze 1"      # and it is found again

# vapour nobody touched goes, with all it was made of. After any change by hand, however small, it stays and is named
s("reset_scene")
CHANGES = {
    "nothing": "", "looked at": "o.select_set(True); D.scenes[0].frame_set(40); a.fcurves[0].select = True",
    "shape": "o.data.vertices[5].co.z += .2", "modifier": "o.modifiers.new('Mine', 'DISPLACE')", "turned": "o.rotation_euler.z = 1", "note": "o['mine'] = 3",
    "own shape": "me = D.meshes.new('Mine'); me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)]); o.data = me",
    "shading": "o.data.polygons[7].use_smooth = not o.data.polygons[7].use_smooth", "renamed": "o.name = 'Mist ' + str(i)",
    "ease": "a.fcurves[0].keyframe_points[3].interpolation = 'CONSTANT'", "curve modifier": "a.fcurves[0].modifiers.new('NOISE')", "muted": "a.fcurves[1].mute = True",
    "node": "next(n for n in m.node_tree.nodes if n.type == 'ATTRIBUTE').attribute_name = 'mine'", "node value": "next(n for n in m.node_tree.nodes if n.type == 'TEX_NOISE').inputs['Scale'].default_value = 3",
    "volume": "m.volume_intersection_method = 'ACCURATE'", "displacement": "m.displacement_method = 'BOTH'", "color in the view": "m.diffuse_color = (1, 0, 0, 1)", "note on paint": "m['mine'] = 5", "asset": "m.asset_mark()",
    "take": "t = o.animation_data.nla_tracks.new(); t.strips.new('x', 1, o.animation_data.action); o.animation_data.action = None",
    "constraint": "o.constraints.new('COPY_LOCATION')", "driver": "o.driver_add('[\"thick\"]').driver.expression = '7'",
    "child": "e = D.objects.new('Lamp', D.lights.new('L', 'POINT')); D.scenes[0].collection.objects.link(e); e.parent = o",
    "aimed at": "e = D.objects.new('Eye', D.cameras.new('E')); D.scenes[0].collection.objects.link(e); e.constraints.new('TRACK_TO').target = o",
    "cut out": "o.is_holdout = True", "only its shadow": "o.is_shadow_catcher = True", "light": "o['light'] = 2.0", "let go": "o.parent = None",
    "a place of its own": """c = D.collections.new('My FX'); D.scenes[0].collection.children.link(c); c.objects.link(o); D.scenes[0].collection.objects.unlink(o)
e = D.objects.new('Stamp', None); D.scenes[0].collection.objects.link(e); e.instance_type = 'COLLECTION'; e.instance_collection = c""",
    "a second scene": "D.scenes.new('Second').collection.objects.link(o)", "named by a scene": "D.scenes[0]['hero'] = o",
    "half its motion": "o.animation_data.action_influence = .5", "motion goes on": "o.animation_data.action_extrapolation = 'NOTHING'",
    "a second motion": "o.animation_data.action.slots.new('OBJECT', 'Mine')", "group muted": "a.groups[0].mute = True",
    "a hair's breadth": "next(n for n in m.node_tree.nodes if n.type == 'VOLUME_SCATTER').inputs['Anisotropy'].default_value += .0001"}
for i in range(len(CHANGES)):
    s("water_spray", name=f"S{i}", splashes=[cloud])
hand("".join(f"""
i = {i}; o = D.objects['S{i} Haze 1']; m = o.data.materials[0]; a = o.animation_data.action.layers[0].strips[0].channelbags[0]
{code}
""" for i, code in enumerate(CHANGES.values())))
told = [again(f"S{i}", dry).get("not_touched") for i in range(len(CHANGES))]
seen = hand(LOOK)
for i, what in enumerate(CHANGES):
    name = f"Mist {i}" if what == "renamed" else f"S{i} Haze 1"
    if i < 2:
        assert told[i] is None and name not in seen and name not in seen["materials"] and name + " Move" not in seen["actions"], (what, told[i], seen)
    else:
        assert told[i] == [name] and name in seen, (what, told[i], seen.get(name))

assert seen["Stamp"] and hand("out['fx'] = len(D.collections['My FX'].objects); out['two'] = len(D.scenes['Second'].objects)") == {"fx": 1, "two": 1}

# every setting Blender has on a vapour and its parts, changed one by one: the list above can forget one, this finds it
r = subprocess.run([os.environ["BLENDER_PATH"], "-b", "--factory-startup", "--python-exit-code", "1", "-P", os.path.join(os.path.dirname(os.path.abspath(__file__)), "spray_hands.py"),
                    "--", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "addon")], capture_output=True, text=True)
got = [json.loads(x[5:]) for x in r.stdout.splitlines() if x.startswith("HANDS")]
assert got and got[0]["tried"] > 300 and not got[0]["missed"] and not got[0]["stuck"], got or r.stdout[-1500:] + r.stderr[-1500:]
print("ok  changed one by one:", got[0]["tried"], "settings")

# made again, vapour gets its new motion; what was set by hand and no action holds is told
s("reset_scene")
s("water_spray", name="Sp", splashes=[cloud])
hand("o = D.objects['Sp Haze 1']; o.animation_data_clear(); o.location = (1, 2, 3); o['thick'] = 7.0; o['light'] = 2.0; o.hide_render = True")
got = again("Sp", cloud)
told = got["replaced"][0]
assert told["location"] == [1, 2, 3] and told["thick"] == 7 and told["hide_render"] and told["light"] == 2, got
assert "replaced" not in again("Sp", cloud)
for code, want in (("[b.fcurves.remove(c) for c in list(b.fcurves) if c.data_path == 'location']; o.location = (7, 8, 9)", {"location": [7, 8, 9]}),
                   ("next(c for c in b.fcurves if 'thick' in c.data_path).mute = True; o['thick'] = 3.0", {"thick": 3}),
                   ("[b.fcurves.remove(c) for c in list(b.fcurves) if c.data_path == 'hide_render']; o.hide_render = True", {"hide_render": True})):
    hand("o = D.objects['Sp Haze 1']; b = o.animation_data.action.layers[0].strips[0].channelbags[0]\n" + code)
    got = again("Sp", cloud)
    assert got["replaced"] == [{"vapour": "Sp Haze 1", **want}] and got["kept"], (code, got)

# a scene or a collection with another name is still the same place, also beside a copy of the scene
s("reset_scene")
s("water_spray", name="Sp", splashes=[dry])
hand("c = D.collections.new('Lake'); D.scenes[0].collection.children.link(c); c.objects.link(D.objects['Sp'])")
again("Sp", cloud)
hand("D.scenes[0].name = 'Shot 10'; D.collections['Lake'].name = 'Pond'")
assert "not_touched" not in again("Sp", dry) and "Sp Haze 1" not in hand(LOOK)

# a spray that was moved and turned has its vapour with it, also after it is made again; undo brings vapour back
s("reset_scene")
bright = {**cloud, "at": [2, 0, 0], "haze_light": .5}
assert "render" not in s("water_spray", name="Sp", splashes=[bright]), "with light of its own the scene stays as it is"
WHERE = "o = D.objects['Sp Haze 1']; D.scenes[0].frame_set(25); bpy.context.view_layer.update(); out['at'] = list(o.matrix_world.translation); out['light'] = o['light']; out['bounces'] = D.scenes[0].cycles.volume_bounces"
got = hand("D.objects['Sp'].location = (20, 0, 3); D.objects['Sp'].rotation_euler.z = 1.5707963\nbpy.context.view_layer.update()\n" + WHERE)
assert abs(got["at"][0] - 20) < .1 and abs(got["at"][1] - 2) < .1 and 3 < got["at"][2] < 3.1 and got["light"] == .5 and got["bounces"] == 0, got
again("Sp", bright)
assert hand(WHERE) == got
assert "not_touched" not in again("Sp", dry) and "Sp Haze 1" not in json.dumps(s("list_objects"))
s("checkpoint", action="undo")
assert "Sp Haze 1" in json.dumps(s("list_objects")), "undo did not bring the vapour back"

# drops of any size that is allowed need no word on the largest
for i, e in enumerate(({"drop_size": 3}, {"drop_size": 1.3, "hard": 50}, {"drop_size": .0005, "hard": .02})):
    s("water_spray", name=f"Size {i}", splashes=[{"t": 1, "at": [0, 0, 0], "drops": 50, **e}])

# two sprays whose clouds changed shapes with each other, and a collection that another scene shows too
s("reset_scene")
for name in "AB":
    s("water_spray", name=name, splashes=[cloud])
hand("a, b = D.objects['A Haze 1'], D.objects['B Haze 1']; a.data, b.data = b.data, a.data")
assert [again(name, dry).get("not_touched") for name in "AB"] == [["A Haze 1"], ["B Haze 1"]]
hand("D.objects['A Haze 1'].parent = D.objects['B']")
again("A", cloud)
assert hand("out['on'] = D.objects['A Haze 1'].parent.name")["on"] == "B", "a parent given by hand was taken away"
for code in ("D.scenes.new('Second').collection.children.link(c)", "e = D.objects.new('Stamp', None); D.scenes[0].collection.objects.link(e); e.instance_type = 'COLLECTION'; e.instance_collection = c"):
    s("reset_scene")
    s("water_spray", name="Sp", splashes=[dry])
    hand("c = D.collections.new('Lake'); D.scenes[0].collection.children.link(c); o = D.objects['Sp']; c.objects.link(o); D.scenes[0].collection.objects.unlink(o)")
    again("Sp", cloud)
    assert "not_touched" not in again("Sp", dry)
    again("Sp", cloud)
    hand("c = D.collections['Lake']\n" + code)
    assert again("Sp", dry)["not_touched"] == ["Sp Haze 1"], code

# copies carry the same mark, and names can be swapped: with a copy beside it nothing is taken away, and all of it is named
COPY = """
def twin(n, new):
    o = D.objects[n]; d = o.copy(); d.data = o.data.copy(); D.scenes[0].collection.objects.link(d)
    if o.animation_data: d.animation_data.action = o.animation_data.action.copy()
    if new: d.name = new
    return o, d
"""
for code, name, left in (("twin('Sp Haze 1', 'My cloud')", "Sp", ["My cloud", "Sp Haze 1"]),
                         ("o, d = twin('Sp Haze 1', None); o.name = 'Kept cloud'; d.name = 'Sp Haze 1'", "Sp", ["Kept cloud", "Sp Haze 1"]),
                         ("o, d = twin('Sp', None); o.name = 'First fall'; d.name = 'Sp'", "Sp", ["Sp Haze 1"]),
                         ("twin('Sp', 'Second'); twin('Sp Haze 1', 'Second mist')", "Second", ["Second mist", "Sp Haze 1"]),
                         ("o, d = twin('Sp Haze 1', 'Mine'); D.objects.remove(o)", "Sp", ["Mine"])):
    s("reset_scene")
    s("water_spray", name="Sp", splashes=[cloud])
    hand(COPY + code)
    got = again(name, cloud)
    assert got["not_touched"] == left and got["splashes"][0]["haze"] not in left, (code, got)
    assert "not_touched" not in again(name, dry), "its new vapour is its own"
    assert [k for k in hand(LOOK) if k in left] and all(k in hand(LOOK) for k in left), code

# a whole scene copied: each spray has the vapour of its own scene, and works in that scene though another is open
s("reset_scene")
s("water_spray", name="Sp", splashes=[cloud])
hand("bpy.ops.scene.new(type='FULL_COPY')\nbpy.context.window.scene = D.scenes[0]\nfor x in D.scenes: x.cycles.volume_bounces = 0")
there = again("Sp.001", cloud)
assert there["scene"] == "Scene.001" and "in Scene.001:" in there["render"] and there["splashes"][0]["haze"] == "Sp Haze 1.001" and "not_touched" not in there, there
assert hand("out['b'] = [x.cycles.volume_bounces for x in D.scenes]")["b"] == [0, 4]
again("Sp", dry)
seen = hand(LOOK)
assert "Sp Haze 1" not in seen and "Sp Haze 1.001" in seen, seen
again("Sp.001", dry)
assert not [k for k in hand(LOOK) if "Haze" in k], "vapour nobody touched stayed"

# what is linked from another file is not ours to change
s("reset_scene")
s("water_spray", name="Sp", splashes=[cloud])
s("save_blend", output="v1.blend")
LINK = "with D.libraries.load(bpy.path.abspath('//v1.blend'), link=True) as (a, b): b.objects = [%s]\nfor o in b.objects: D.scenes[0].collection.objects.link(o)\n"
FILES = "out['all'] = sorted([o.name, bool(o.library)] for o in D.objects)"
hand("D.objects.remove(D.objects['Sp Haze 1'])\n" + LINK % "'Sp Haze 1'")
assert again("Sp", cloud)["not_touched"] == ["Sp Haze 1"]
assert "not_touched" not in again("Sp", dry) and hand(FILES)["all"] == [["Sp", False], ["Sp", True], ["Sp Haze 1", True]]
hand(LINK % "'Sp'")
again("Sp", dry)                                            # one of this file and one linked have the same name: ours is meant
s("reset_scene")
hand(LINK % "'Sp', 'Sp Haze 1'")
assert "linked from v1.blend" in s("water_spray", ok=False, name="Sp", replace=True, splashes=[cloud])
assert hand(FILES)["all"] == [["Sp", True], ["Sp Haze 1", True]]

# the foot of vapour is as near the water under a high cloud as under a low one, and half of it is left after 60 % of its time
s("reset_scene")
s("water_spray", name="Low", splashes=[{**cloud, "hard": 1}])
s("water_spray", name="High", splashes=[{**cloud, "hard": 24}])
got = hand("""
for n in ('Low', 'High'):
    o = D.objects[n + ' Haze 1']; q = []
    for f in (37, 97):
        D.scenes[0].frame_set(f); q.append([o['foot'] * o.scale.z, o['thick']])
    out[n] = q
""")
assert all(abs(q[0] - .2) < .02 for x in got.values() for q in x) and all(.45 < x[1][1] / x[0][1] < .56 for x in got.values()), got

# a name that is taken: the reply says what the vapour is really called, and the next call leaves the other alone
s("reset_scene")
s("add_primitive", kind="cube", name="Sp Haze 1")
assert s("water_spray", name="Sp", splashes=[cloud])["splashes"][0]["haze"] == "Sp Haze 1.001"
again("Sp", dry)
seen = hand(LOOK)
assert "Sp Haze 1" in seen and "Sp Haze 1.001" not in seen, seen

# a shake moves what is near and what is far alike in the picture, at every distance
AWAY = [2, 5, 10, 20, 40, 100]
s("camera_shots", shots=[{"name": f"Shaken {d}", "from_t": 3 * i, "to_t": 3 * i + 3, "path": [{"t": 0, "at": [0, -d, 5]}], "look": [{"at": [{"point": [0, 0, 5]}]}],
                          "shake": [{"from_t": 3 * i, "to_t": 3 * i + 1}]} for i, d in enumerate(AWAY)])
wide = hand(f"""
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view as seen
S = bpy.context.scene
for i, d in enumerate({AWAY}):
    c = D.objects[f'Shaken {{d}}']; x = []
    for f in range(72 * i + 27, 72 * i + 70):
        S.frame_set(f)
        x.append([1920 * seen(S, c.evaluated_get(bpy.context.evaluated_depsgraph_get()), Vector((0, y, 5))).x for y in (0, 1e5)])
    out[str(d)] = [max(q) - min(q) for q in zip(*x)]
""")
size = [near for near, far in wide.values()]                # each shot shakes at its own time, so not to the pixel
assert 25 < min(size) and max(size) < 1.15 * min(size) and all(abs(near / far - 1) < .01 for near, far in wide.values()), wide

# with fade, the light of a fire goes out with its flames
s("reset_scene")
s("dragon_new", name="Ember", detail=.4)
s("dragon_act", dragon="Ember", seconds=4, path=[{"t": 0, "at": [0, 0, 5]}, {"t": 4, "at": [0, -20, 5]}])
s("dragon_fire", dragon="Ember", from_t=.5, to_t=1.5, fade=1, name="Blaze")
lit = hand("""
S = bpy.context.scene
for f in (30, 48, 54, 58, 62):
    S.frame_set(f); out[str(f)] = [D.objects['Blaze']['thin'], D.objects['Blaze Light'].data.energy]
""")
full = lit["30"][1]
assert full > 100 and all(abs(e / full - thin) < .35 * thin + .001 for thin, e in lit.values()), lit
print("DRAGON CHECK PASSED")
