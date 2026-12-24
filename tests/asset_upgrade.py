"""One temple in two shots. The asset department publishes a new version; one shot takes it, the other stays.

    BLENDER_PATH=... python3 tests/asset_upgrade.py target/debug/blender-gpu-mcp OUT_DIR

Hand work in the shot is done by scripts in a Blender without the add-on, and a separate Blender reads every saved file.
  the bell was moved sideways by hand, and the new version hangs it lower > both stay
  the roof was moved by hand, and the new version moved it too > one question, nothing written before the answer
  the tile color was painted in the shot > it stays, with the new roof's shape under it
  a lamp of the shot hangs from a banner that is gone > a question, not a surprise
  the hand camera and its keys > the same numbers after the upgrade, after undo, and in the other shot
"""
# proof: {exe} {ws}
import json
import os
import subprocess
import sys

exe, ws = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
blender = os.environ.get("BLENDER_PATH") or "blender"
n = 0


def rpc(method, params):
    global n
    n += 1
    p.stdin.write(json.dumps(dict(jsonrpc="2.0", id=n, method=method, params=params)) + "\n")
    p.stdin.flush()
    for line in p.stdout:
        d = json.loads(line)
        if d.get("id") == n:
            return d["result"]
    raise RuntimeError("the server stopped")


def tool(name, /, error=None, **args):
    r = rpc("tools/call", dict(name=name, arguments=args))
    text = r["content"][0]["text"]
    assert bool(r.get("isError")) == bool(error) and (not error or error in text), (name, args, text)
    return None if error else json.loads(text) if text.startswith("{") else text


def alone(code, blend):
    """Run code in a Blender without the add-on, with the file open."""
    f = os.path.join(ws, "by_hand.py")
    open(f, "w").write("import bpy, json\n" + code)
    r = subprocess.run([blender, "--background", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1", os.path.join(ws, blend), "--python", f],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    return next((json.loads(x[5:]) for x in r.stdout.splitlines() if x.startswith("READ ")), None)


READ = """
mine = lambda name: next(o for o in bpy.data.objects if o.name == name and o.library is None)
cam = mine("Camera")
paint = next((m for m in bpy.data.materials if m.name == "Tile" and m.library is None), None)
curves = [c for l in cam.animation_data.action.layers for s in l.strips for b in s.channelbags for c in b.fcurves]
print("READ " + json.dumps({
    "links": sorted(l.filepath.replace("\\\\", "/").split("studio/")[-1] for l in bpy.data.libraries),
    "bell": [round(v, 5) for v in mine("Bell").location], "roof": [round(v, 5) for v in mine("Roof").location], "roof_points": len(mine("Roof").data.vertices),
    "paint": [round(v, 4) for v in paint.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value] if paint else None,
    "camera": [[c.data_path, c.array_index, [list(map(float, k.co)) for k in c.keyframe_points]] for c in curves] + [cam.data.lens],
    "holds": (lambda q: q.parent.name if q and q.parent else None)(bpy.data.objects.get("Hung lamp")), "names": sorted(o.name for o in bpy.context.scene.objects), "lamp": [round(v, 4) for v in mine("Hung lamp").matrix_world.translation] if any(o.name == "Hung lamp" for o in bpy.data.objects) else None}))
"""

p = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "all"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
rpc("initialize", dict(protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "asset-upgrade", "version": "1"}))

# the asset department: version 2 has a finer roof, higher, a lower bell, a finial, and no banner
for v in (1, 2):
    tool("reset_scene")
    tool("add_primitive", name="Roof", kind="cone", size=4, segments=4 if v == 1 else 12, location=[0, 0, 3 if v == 1 else 3.5])
    tool("add_primitive", name="Column", kind="cylinder", size=1, location=[0, 0, 1])
    tool("add_primitive", name="Bell", kind="uv_sphere", size=.5, segments=12, location=[0, 0, 2 if v == 1 else 1.7])
    tool("set_material", name="Roof", material="Tile", base_color=[.5, .1, .05, 1])
    tool("add_primitive", name="Banner" if v == 1 else "Finial", kind="cube", size=.3, location=[1, 0, 2.5])
    if v == 2:
        tool("asset_publish", name="temple", version=v, rights={"author": "Asset department"}, error="license")
    tool("asset_publish", name="temple", version=v, **({"rights": {"license": "in-house", "author": "Asset department"}} if v == 2 else {}))

for shot, lens in (("arrival", 35), ("bell", 70)):
    tool("reset_scene")
    tool("asset_link", name="temple", version=1)
    tool("set_camera", location=[2, -9, 3], target=[0, 0, 2], lens_mm=lens)
    for f, x in ((1, 2.), (24, 3.5)):
        tool("keyframe", name="Camera", frame=f, location=[x, -9, 3])
    tool("set_timeline", fps=24, frame_start=1, frame_end=24)
    tool("save_blend", output=f"{shot}.blend")
    tool("shot_publish", name=shot, version=1)

# by hand, in one of the shots
hand = """
s = bpy.context.scene
c = next(x for x in s.collection.children if x.library)
root = c.override_hierarchy_create(s, bpy.context.view_layer, reference=c, do_fully_editable=True)
if c.name in [x.name for x in s.collection.children if x.library]: s.collection.children.unlink(c)
o = {x.name: x for x in root.all_objects}
o["Bell"].location.x = 1.25
o["Roof"].location.z = 3.2
m = o["Roof"].data.materials[0].copy(); m.name = "Tile"
m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (.1, .3, .25, 1)
o["Roof"].material_slots[0].link = "OBJECT"; o["Roof"].material_slots[0].material = m
lamp = bpy.data.objects.new("Hung lamp", bpy.data.lights.new("Hung lamp", "POINT")); s.collection.objects.link(lamp)
lamp.parent = o["Banner"]; lamp.location = (0, 0, -.4)
bpy.ops.wm.save_mainfile()
"""
alone(hand, "arrival.blend")
start = alone(READ, "arrival.blend")
other = open(os.path.join(ws, "bell.blend"), "rb").read()
assert start["bell"] == [1.25, 0, 2] and start["paint"] == [.1, .3, .25, 1], start

tool("open_blend", path="arrival.blend")
tool("asset_compare", name="temple", version=3, error="not published")
tool("asset_compare", name="temple", version=1, error="already links version 1")
tool("asset_compare", name="shrine", version=1, error="does not link the asset")
seen = tool("asset_compare", name="temple", version=2)
ids = [c["id"] for c in seen["conflicts"]]
assert ids == ["Roof.location.z", "Banner.used_by.Hung lamp"], seen
roof = seen["conflicts"][0]
assert [roof["was"], roof["asset"], roof["yours"]] == [3, 3.5, 3.2], roof
assert "Bell.location.x" in seen["kept_by_hand"] and "Bell.location.z" in seen["from_asset"], seen
assert seen["added"] == ["Finial"] and seen["removed"] == ["Banner"], seen
tool("save_blend", output="looked.blend")
assert alone(READ, "looked.blend") == start, "looking changed the shot"

# nothing is written before the answers, or on an old plan
tool("asset_upgrade", name="temple", version=2, plan=seen["plan"], error="both sides changed the same thing")
answers = {"Roof.location.z": "keep", "Banner.used_by.Hung lamp": "take"}
tool("asset_compare", name="temple", version=2, resolve={"Banner.used_by.Hung lamp": "keep"}, error="can be take")
tool("asset_compare", name="temple", version=2, resolve={"Roof.colour": "keep"}, error="no conflict called")
ready = tool("asset_compare", name="temple", version=2, resolve=answers)
tool("asset_upgrade", name="temple", version=2, plan=seen["plan"], resolve=answers, error="out of date")
tool("transform", name="Bell", location=[1.5, 0, 2])
tool("asset_upgrade", name="temple", version=2, plan=ready["plan"], resolve=answers, error="out of date")
tool("save_blend", output="refused.blend")
refused = alone(READ, "refused.blend")
assert {**refused, "bell": start["bell"]} == start and refused["bell"] == [1.5, 0, 2], refused

ready = tool("asset_compare", name="temple", version=2, resolve=answers)
done = tool("asset_upgrade", name="temple", version=2, plan=ready["plan"], resolve=answers)
assert done["applied"], done
tool("save_blend", output="upgraded.blend")
now = alone(READ, "upgraded.blend")
assert now["links"] == ["assets/temple/v0002/asset.blend"], now
assert now["bell"] == [1.5, 0, 1.7], now          # sideways by hand, height from the asset
assert now["roof"] == [0, 0, 3.2], now            # the answer was keep
assert now["roof_points"] == 13 and start["roof_points"] == 5, now
assert now["paint"] == start["paint"], now
assert now["camera"] == start["camera"], now
assert done["let_go"] == ["Hung lamp"] and now["lamp"] == start["lamp"] == [1, 0, 2.1] and now["holds"] is None, now
assert "Finial" in now["names"] and "Banner" not in now["names"], now

# later hand work, then the upgrade alone is taken back, in a file that was closed in between
alone("next(o for o in bpy.data.objects if o.name == 'Bell' and o.library is None).location.x = 1.75\nbpy.ops.wm.save_mainfile()", "upgraded.blend")
tool("open_blend", path="upgraded.blend")
back = tool("asset_upgrade", name="temple", undo=True)
assert back["kept_later_hand_changes"] == ["Bell.location.x"], back
tool("save_blend", output="back.blend")
old = alone(READ, "back.blend")
assert old["bell"] == [1.75, 0, 2] and old["roof"] == start["roof"] and old["roof_points"] == 5, old
assert old["links"] == start["links"] and old["paint"] == start["paint"] and old["camera"] == start["camera"], old
assert old["lamp"] == start["lamp"] and old["holds"] == start["holds"] == "Banner", old
tool("asset_upgrade", name="temple", undo=True, error="no upgrade")

# the sequence: one shot moved on, the other did not, and the list says which
tool("open_blend", path="upgraded.blend")
tool("shot_publish", name="arrival", version=2)
listed = {s["shot"]: s for s in tool("shot_list")["shots"]}
assert listed["arrival"]["version"] == 2 and not listed["arrival"]["behind"], listed
assert listed["bell"]["assets"] == [{"name": "temple", "version": 1, "newest": 2, "license": None}] and listed["bell"]["behind"], listed
assert listed["arrival"]["assets"][0]["license"] == "in-house" and listed["arrival"]["license_missing"] == [] and listed["bell"]["license_missing"] == ["temple"], listed
assert listed["bell"]["setup"]["camera"]["lens_mm"] == 70 and listed["bell"]["setup"]["fps"] == 24, listed
assert open(os.path.join(ws, "bell.blend"), "rb").read() == other, "the other shot was written"

# a shot without any hand change has nothing to ask
tool("open_blend", path="bell.blend")
plain = tool("asset_compare", name="temple", version=2)
assert plain["conflicts"] == [] and plain["kept_by_hand"] == [], plain
tool("asset_upgrade", name="temple", version=2, plan=plain["plan"])
tool("save_blend", output="bell-upgraded.blend")
# one new version for the whole sequence: every shot is asked on its own, and gets a new shot version
tool("reset_scene")
tool("add_primitive", name="Roof", kind="cone", size=4, segments=12, location=[0, 0, 3.8])
tool("add_primitive", name="Column", kind="cylinder", size=1, location=[0, 0, 1])
tool("add_primitive", name="Bell", kind="uv_sphere", size=.5, segments=12, location=[0, 0, 1.4])
tool("set_material", name="Roof", material="Tile", base_color=[.5, .1, .05, 1])
tool("add_primitive", name="Finial", kind="cube", size=.3, location=[1, 0, 2.5])
tool("asset_publish", name="temple", version=3, rights={"license": "in-house"})
tool("reset_scene")
tool("add_primitive", kind="cube", name="Not saved yet", location=[7, 8, 9])
tool("shot_publish", name="empty", version=1)
shots = os.path.join(ws, "studio", "shots")
files = lambda: {os.path.relpath(os.path.join(d, f), shots): open(os.path.join(d, f), "rb").read() for d, _, fs in os.walk(shots) for f in fs}
published = files()

ask = dict(asset="temple", version=3)
tool("shots_upgrade", asset="temple", version=9, error="not published")
tool("shots_upgrade", **ask, shots=["nowhere"], error="no published shot")
tool("shots_upgrade", **ask, shots=["empty"], error="does not link")
seen = tool("shots_upgrade", **ask)
rows = {r["shot"]: r for r in seen["shots"]}
assert sorted(rows) == ["arrival", "bell"] and not seen["applied"], seen
assert [c["id"] for c in rows["arrival"]["conflicts"]] == ["Roof.location.z"] and rows["arrival"]["state"] == "asks", rows
assert "Bell.location.x" in rows["arrival"]["kept_by_hand"] and rows["bell"]["state"] == "ready" and rows["bell"]["conflicts"] == [], rows
tool("shots_upgrade", **ask, plan=seen["plan"], error="arrival: Roof.location.z")
yes = {"arrival": {"Roof.location.z": "keep"}}
tool("shots_upgrade", **ask, resolve={"bell": {"Roof.location.z": "keep"}}, error="no conflict called")
tool("shots_upgrade", **ask, resolve=yes, plan=seen["plan"], error="out of date")
ready = tool("shots_upgrade", **ask, resolve=yes)
assert files() == published, "looking published something"

# somebody publishes one of the shots in between: nothing at all is written
tool("save_blend", output="mine.blend")
tool("open_blend", path="bell-upgraded.blend")
tool("shot_publish", name="bell", version=2)
tool("open_blend", path="mine.blend")
tool("add_primitive", kind="cube", name="Later", location=[1, 2, 3])
published = files()
tool("shots_upgrade", **ask, resolve=yes, plan=ready["plan"], error="out of date")
assert files() == published, "an old plan published something"

ready = tool("shots_upgrade", **ask, resolve=yes)
rolled = tool("shots_upgrade", **ask, resolve=yes, plan=ready["plan"])
assert rolled["applied"] and {r["shot"]: r["published"] for r in rolled["shots"]} == {"arrival": 3, "bell": 3}, rolled
after = files()
assert {k: after[k] for k in published} == published, "a published version was changed"
assert len(after) == len(published) + 4, sorted(after)
a, b = (alone(READ.replace('mine("Bell")', 'bpy.data.objects["Bell"]').replace('mine("Roof")', 'bpy.data.objects["Roof"]'), f"studio/shots/{x}/v0003/shot.blend") for x in ("arrival", "bell"))
assert a["links"] == b["links"] == ["//../../../assets/temple/v0003/asset.blend"], (a, b)
assert a["bell"] == [1.75, 0, 1.4] and a["roof"] == [0, 0, 3.2] and a["paint"] == start["paint"] and a["camera"] == start["camera"], a
assert b["bell"] == [0, 0, 1.4] and b["roof"] == [0, 0, 3.8] and b["camera"][-1] == 70, b
# the scene that was open is still open, with what was not saved
assert {o["name"] for o in tool("list_objects")["objects"]} == {"Not saved yet", "Later"}
tool("shots_upgrade", **ask, error="every shot already links version 3")

# and back again, one shot only
back = dict(asset="temple", version=2, shots=["arrival"], resolve=yes)
tool("shots_upgrade", **back, plan=tool("shots_upgrade", **back)["plan"])
c = alone(READ, "studio/shots/arrival/v0004/shot.blend")
assert c["links"] == ["//../../../assets/temple/v0002/asset.blend"] and c["bell"] == [1.75, 0, 1.7] and c["roof"] == [0, 0, 3.2], c

# a published shot that was changed on disk is named and left out
with open(os.path.join(shots, "bell", "v0003", "shot.blend"), "ab") as f:
    f.write(b"x")
tool("shots_upgrade", asset="temple", version=2, shots=["bell"], error="bell: the published file is not the one that was published")
p.stdin.close()
assert p.wait(60) == 0

# if anything of the shot's own would change on the way, the shot goes back as it was
broken = f"""
import sys
sys.path.insert(0, {os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "addon")!r})
from gpu_mcp_bridge import bridge, ops_upgrade
bridge.configure({ws!r})
ask = {{"name": "temple", "version": 2, "resolve": {answers!r}}}
plan = bridge.handle({{"op": "asset_compare", "args": ask}})["result"]["plan"]
real, calls = ops_upgrade._own, []
def own():
    calls.append(1)
    r = real()
    return r if len(calls) == 1 else {{**r, "Camera": "moved"}}
ops_upgrade._own = own
r = bridge.handle({{"op": "asset_upgrade", "args": {{**ask, "plan": plan}}}})
assert not r["ok"] and "would change Camera" in r["error"], r
"""
assert alone(broken + READ, "arrival.blend") == start, "a failed upgrade left something behind"
json.dump({"before": start, "after": now, "undone": old, "shots": listed}, open(os.path.join(ws, "upgrade.json"), "w"), indent=1)
print("asset upgrade: ok")
