"""The space toolset through the server: a port on a planet that circles its star at 1 au, a ship, an antenna.

    BLENDER_PATH=... python3 tests/space_e2e.py target/debug/blender-gpu-mcp OUT_DIR

What Blender holds is read by plain Blender from the saved file, never from a tool's reply. The artist's hand is plain
Blender too: a script moves and keys things in the .blend with the add-on not loaded.
"""
# proof: {exe} {ws}
import json
import math
import os
import subprocess
import sys
import textwrap

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
server = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "space,advanced,editable,render,interchange,vfx"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
n = 0


def rpc(method, params):
    global n
    n += 1
    server.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params}) + "\n")
    server.stdin.flush()
    while True:
        m = json.loads(server.stdout.readline())
        if m.get("id") == n:
            return m


def tool(tool_name, ok=True, **args):
    r = rpc("tools/call", {"name": tool_name, "arguments": args})["result"]
    text = r["content"][0]["text"]
    if bool(r.get("isError")) == ok:
        raise SystemExit(f"{tool_name}: expected {'success' if ok else 'a refusal'}, got: {text[:1500]}")
    print(f"{'ok ' if ok else 'err'} {tool_name}: {text.splitlines()[0][:200]}", flush=True)
    return json.JSONDecoder().raw_decode(text)[0] if ok and text.startswith("{") else text


def plain(code, *argv):
    """Run a script in plain Blender. It prints one line of JSON, or nothing."""
    path = os.path.join(ws, "hand.py")
    with open(path, "w") as f:
        f.write("import bpy, json, sys, math\nargv = sys.argv[sys.argv.index('--') + 1:]\n" + textwrap.dedent(code))
    r = subprocess.run([os.environ["BLENDER_PATH"], "-b", "--factory-startup", "--python-exit-code", "1", "--python", path, "--", *argv], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-3000:]
    lines = [x for x in r.stdout.splitlines() if x.startswith("{")]
    return json.loads(lines[-1]) if lines else None


saves = 0


def held(*names, frame=None):
    """World positions and matrices as Blender holds them in a saved copy."""
    global saves
    saves += 1
    out = f"look{saves}.blend"
    tool("save_blend", output=out)
    return plain("""
        bpy.ops.wm.open_mainfile(filepath=argv[0])
        s = bpy.context.scene
        if argv[1] != "-":
            s.frame_set(int(argv[1]))
        bpy.context.view_layer.update()
        print(json.dumps({x: {"at": list(bpy.data.objects[x].matrix_world.translation), "m": [list(r) for r in bpy.data.objects[x].matrix_world],
                              "own": list(bpy.data.objects[x].location)} for x in argv[2:]}))
    """, os.path.join(ws, out), "-" if frame is None else str(frame), *names)


def dist(a, b):
    return math.dist(a["at"], b["at"])


def compare(a, b):
    """Share of pixels that differ by more than 6 of 255, and the largest difference."""
    return plain("""
        import numpy as np
        p = []
        for f in argv:
            i = bpy.data.images.load(f)
            i.colorspace_settings.name = "Non-Color"
            v = np.empty(len(i.pixels), np.float32)
            i.pixels.foreach_get(v)
            p.append(v.reshape(-1, 4)[:, :3])
        d = np.abs(p[0] - p[1]).max(1) * 255
        print(json.dumps({"share": float((d > 6).mean()), "most": float(d.max())}))
    """, os.path.join(ws, a), os.path.join(ws, b))


def shot(out, frame=None, **more):
    if frame is not None:
        tool("set_timeline", frame=frame)
    tool("render", output=out, engine="cycles", samples=16, width=480, height=270, denoise=False, **more)


rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "space", "version": "1"}})

# ------------------------------------------------ the addendum's distances, under a turned and stretched parent
tool("reset_scene")
tool("add_primitive", kind="cube", name="Mark", size=0.2, location=[3, -2, 1])
for far in ("0 m", "8192 m", "1000 km", "1 au", "4 ly"):
    tool("space_place", name="Set", **{"at": [far, 0, 0]}, rotation_deg=[17, 31, 53], scale=[1, 1, 1])
    tool("space_place", name="Prop", **{"in": "Set"}, at=["5 m", 0, 0], rotation_deg=[0, 0, 20], scale=[2, 0.5, 3], objects=["Mark"])
    tool("space_origin", place="Set", anyway=["loose"])
    a = held("Mark")["Mark"]
    r = tool("space_place", name="Prop", move_by=["1 mm", 0, 0])
    b = held("Mark")["Mark"]
    step = [y - x for x, y in zip(a["at"], b["at"])]
    print(f"   at {far}: moved {step}")
    assert abs(step[0] - 0.001) < 1e-6 and max(abs(step[1]), abs(step[2])) < 1e-6, (far, step)  # one millimeter, stored
    assert "warning" not in r and r["moved_in_blender"].startswith(("999.", "1 mm", "1.00")), r
# From an origin 1,000 km away the tool does not claim it.
tool("space_place", name="Set", at=["1000 km", 0, 0])
tool("space_origin", place="universe")
r = tool("space_place", name="Prop", move_by=["1 mm", 0, 0])
assert "space_origin" in r["warning"] and "off by" in r["warning"], r

# ------------------------------------------------ star, planet, port, ship
tool("reset_scene")
tool("set_timeline", frame_start=1, frame_end=60, fps=24)
tool("add_primitive", kind="cube", name="Quay", size=1, location=[0, 0, 0], scale=[60, 30, 1])
tool("add_primitive", kind="cube", name="Hull", size=2, location=[0, 0, 1.5], scale=[4, 1, 1])
tool("add_primitive", kind="cylinder", name="Antenna", size=0.1, location=[2, 0, 3.5], scale=[1, 1, 20])
tool("add_primitive", kind="cube", name="Crate", size=1, location=[0, -4, 1])
tool("set_material", name="Hull", base_color=[0.7, 0.2, 0.1, 1])
tool("set_material", name="Quay", base_color=[0.3, 0.3, 0.35, 1])
tool("add_light", kind="sun", name="Sun", energy=3, rotation_deg=[50, 10, 0])
tool("space_place", name="Star", radius="696000 km")
tool("space_place", name="Planet", **{"in": "Star"}, radius="6371 km", orbit={"radius": "1 au", "period": "1 y", "eccentricity": 0.0167}, spin={"period": "23.9 h"})
r = tool("space_place", name="Port", **{"in": "Planet"}, ground={"latitude": 12, "longitude": 40}, objects=["Quay", "Crate"])
assert "space_origin" in r["warning"]  # 1 au from the origin nothing can be placed
tool("space_origin", ok=False, place="Port")  # the ship would be left behind
tool("space_place", name="Ship", **{"in": "Port"}, objects=["Hull", "Antenna"])
tool("space_origin", place="Port")
tool("space_body", place="Planet", near="Port")
tool("space_body", place="Planet", ring={"inner": "9000 km", "outer": "15000 km"})
tool("set_material", name="Planet surface", base_color=[0.1, 0.25, 0.4, 1])
now = held("Hull", "Quay", "Planet", "Star", "Planet surface")
assert now["Hull"]["at"] == [0, 0, 1.5] and now["Quay"]["own"] == [0, 0, 0]  # what the artist placed kept its numbers
assert abs(math.hypot(*now["Planet"]["at"]) - 6371e3) < 1
assert abs(math.hypot(*now["Star"]["at"]) / 149597870700 - 1) < 0.02
later = held("Hull", "Crate", "Star", frame=60)
assert later["Hull"]["at"] == now["Hull"]["at"] and dist(later["Star"], now["Star"]) > 1e6  # the star crosses the sky, the ship doesn't tremble

# ------------------------------------------------ no popping when the origin moves
tool("space_fly", name="Descent", camera="Shot cam", stops=[{"frame": 1, "place": "Port", "at": ["-2000 km", "-6000 km", "9000 km"]}, {"frame": 40, "place": "Port", "at": [14, -16, 8]}, {"frame": 60, "place": "Ship", "at": [6, -5, 4.5]}], look_at={"place": "Ship", "at": [2, 0, 3]})
end = held("Shot cam", "Ship", frame=60)
assert math.dist(end["Shot cam"]["at"], [6, -5, 4.5]) < 2e-6, end  # it ends where it was told
for f in (1, 30, 40, 58):
    shot(f"home{f}.png", f)
tool("space_origin", place="Port", at=[700, -300, 40])
moved = held("Hull", "Crate", "Shot cam", frame=58)
assert abs(moved["Hull"]["at"][0] + 700) < 1e-4 and moved["Hull"]["own"] == [0, 0, 1.5]
for f in (1, 30, 40, 58):
    shot(f"away{f}.png", f)
    d = compare(f"home{f}.png", f"away{f}.png")
    print("   origin moved 760 m, frame", f, d)
    assert d["share"] < 0.002, (f, d)  # the origin moved
# The control: without the tool, the same shot 1,000 km from Blender's origin falls apart.
tool("space_origin", place="Port", at=["-1000 km", "300 km", 0])
shot("lost58.png", 58)
lost = compare("home58.png", "lost58.png")
print("   1,000 km from the origin", lost)
assert lost["share"] > 0.02, lost
r = tool("space_info")
cam = next(c for c in r["cameras"] if c["camera"] == "Shot cam")
assert cam["rounding_in_pixels"] > 1 and "space_origin" in cam["mend"], cam

# ------------------------------------------------ a second place, a second camera, and the origin changing in the shot
tool("space_place", name="Moon", **{"in": "Planet"}, at=["30000 km", "5000 km", 0], radius="1737 km")
tool("add_primitive", kind="cube", name="Dome", size=2, location=[0, 0, 1])
tool("space_place", name="Base", **{"in": "Moon"}, ground={"latitude": 0, "longitude": 180}, objects=["Dome"])
tool("space_body", place="Moon", near="Base")
tool("space_fly", name="Moon watch", camera="Moon cam", stops=[{"frame": 1, "place": "Base", "at": [9, -9, 4]}, {"frame": 60, "place": "Base", "at": [6, -11, 3]}], look_at={"place": "Base", "at": [0, 0, 1]})
tool("space_origin", place="Port", at=[0, 0, 0])
# This sets blur for the whole scene; every picture from here on has it.
tool("render_settings", motion_blur=0.5)
tool("space_origin", place="Port", cuts=[])
for f in (49, 50, 51):
    shot(f"one{f}.png", f)
tool("space_origin", place="Port", cuts=[{"frame": 50, "place": "Ship", "at": [300, 200, -100]}])
for f in (49, 50, 51):
    shot(f"cut{f}.png", f)
    d = compare(f"one{f}.png", f"cut{f}.png")
    print("   origin changes at frame 50, with motion blur, frame", f, d)
    assert d["share"] < 0.002, (f, d)  # the origin changed
r = tool("space_info")
rows = {c["camera"]: c for c in r["cameras"]}
assert rows["Shot cam"]["rounding_in_pixels"] == "under 0.001" or rows["Shot cam"]["rounding_in_pixels"] < 0.05, rows
assert rows["Moon cam"]["rounding_in_pixels"] > 1, rows  # the other camera is far from this origin, and it says so
tool("space_origin", place="Base", cuts=[])
r = tool("space_info", place="Moon", **{"from": "Star"})
rows = {c["camera"]: c for c in r["cameras"]}
assert rows["Moon cam"]["rounding_in_pixels"] == "under 0.001", rows
tool("space_origin", place="Port")

# ------------------------------------------------ the artist's hand, in plain Blender
tool("save_blend", output="shot.blend")
plain("""
    bpy.ops.wm.open_mainfile(filepath=argv[0])
    o = bpy.data.objects
    o["Antenna"].location.x += 0.001                      # the antenna, one millimeter
    o["Crate"].keyframe_insert("location", frame=1)       # their own animation
    o["Crate"].location.x += 2
    o["Crate"].keyframe_insert("location", frame=60)
    o["Ship"].location.x += 3                             # the whole ship, by its marker
    o["Ship"].rotation_quaternion = (math.cos(0.1), 0, 0, math.sin(0.1))
    o["Ship"].name = "My ship"
    c = o["Hull"].constraints.new("TRACK_TO")             # and something that looks at something else
    c.target = o["Crate"]
    c.track_axis, c.up_axis = "TRACK_X", "UP_Z"
    bpy.ops.wm.save_as_mainfile(filepath=argv[1])
""", os.path.join(ws, "shot.blend"), os.path.join(ws, "mine.blend"))
tool("open_blend", path="mine.blend")
mine = held("Antenna", "Crate", "Hull", "My ship", "Quay", frame=30)
assert abs(mine["Antenna"]["own"][0] - 2.001) < 1e-6
r = tool("space_info")
assert r["moved_by_hand"] == ["Ship"], r
r = tool("space_origin", place="Port", at=[-40, 25, 0])
assert r["moved_by_hand"] == ["Ship"], r
after = held("Antenna", "Crate", "Hull", "My ship", "Quay", frame=30)
for a in mine:
    assert after[a]["own"] == mine[a]["own"] or a == "My ship", a  # not one number of theirs was rewritten
    for b in mine:
        assert abs(dist(mine[a], mine[b]) - dist(after[a], after[b])) < 1e-5, (a, b)
turn = max(abs(x - y) for p, q in zip(mine["Hull"]["m"], after["Hull"]["m"]) for x, y in zip(p[:3], q[:3]))
assert turn < 1e-5, turn  # the constraint still points the same way
r = tool("space_info", place="Ship")
assert "moved_by_hand" not in r and abs(float(r["places"][0]["at_m"][0]) - 3) < 1e-6, r  # it is in the true position now
# One step back takes the true position along.
before = tool("space_info", place="Ship")
tool("space_place", name="Ship", move_by=["1 mm", 0, 0])
assert tool("space_info", place="Ship")["places"][0]["at_m"] != before["places"][0]["at_m"]
tool("checkpoint", action="undo")
undone = tool("space_info", place="Ship")
assert undone["places"][0]["at_m"] == before["places"][0]["at_m"], undone
# There and back 40 times: the ship does not creep.
for i in range(20):
    tool("space_origin", place="Port", at=[1000 * i, "123.456 km", i])
    tool("space_origin", place="Star")
tool("space_origin", place="Port", at=[-40, 25, 0])
again = held("Antenna", "Crate", "Hull", "My ship", "Quay", frame=30)
assert again == after, "moving the origin forty times changed something"
# Keys somebody changed on a marker are not written over.
tool("save_blend", output="shot2.blend")
plain("""
    bpy.ops.wm.open_mainfile(filepath=argv[0])
    d = bpy.data.objects["Descent"]
    bag = d.animation_data.action.layers[0].strips[0].channelbags[0]
    bag.fcurves[0].keyframe_points[30].co.y += 1
    bpy.ops.wm.save_as_mainfile(filepath=argv[1])
""", os.path.join(ws, "shot2.blend"), os.path.join(ws, "mine2.blend"))
tool("open_blend", path="mine2.blend")
assert "changed by hand" in tool("space_origin", ok=False, place="Port")
tool("space_origin", place="Port", anyway=["hand_keys"])

# ------------------------------------------------ out and in again
for f in ("port.glb", "port.usdc"):
    objs = ["Hull", "Antenna", "Quay"]
    if f.endswith("glb"):
        tool("export_model", output=f, objects=objs)
    else:
        tool("usd_export", output=f, objects=objs)
size = plain("""
    out = {}
    for f in argv:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        (bpy.ops.import_scene.gltf if f.endswith("glb") else bpy.ops.wm.usd_import)(filepath=f)
        bpy.context.view_layer.update()
        a, b = (next(o for o in bpy.data.objects if o.name.startswith(x) and o.type == "MESH").matrix_world.translation for x in ("Antenna", "Quay"))
        out[f[-3:]] = (a - b).length
    print(json.dumps(out))
""", *(os.path.join(ws, f) for f in ("port.glb", "port.usdc")))
want = dist(again["Antenna"], again["Quay"])
print("   antenna to quay", want, size)
assert all(abs(v - want) < 1e-5 for v in size.values()), (want, size)

# Physics runs in Blender's own coordinates: the origin is not moved from under it without a word.
tool("rigid_body", name="Dome")
assert "Dome" in tool("space_origin", ok=False, place="Port", at=[0, 0, 5])
tool("space_origin", place="Port", at=[0, 0, 5], anyway=["simulations"])
tool("space_place", name="Dock", **{"in": "Port"}, at=[5, 5, 0])
tool("space_place", name="Dock", remove=True)
tool("space_place", ok=False, name="Port", remove=True)
print("space: all checks passed")
server.stdin.close()
server.wait(30)
