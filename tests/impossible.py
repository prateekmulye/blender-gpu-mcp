"""End-to-end test of the impossible toolset over MCP stdio.

    BLENDER_PATH=... python3 tests/impossible.py target/debug/blender-gpu-mcp OUT_DIR [PART ...]
Standard library only. Pictures are compared inside Blender by the tools themselves,
and here from rendered PNGs.
"""
# proof: {exe} {ws}
import json
import os
import struct
import subprocess
import sys
import zlib

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
p = subprocess.Popen([exe, "serve", "--no-resume", "--workspace", ws, "--toolsets", "core,impossible,animation,modeling,render,advanced"],
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
n = 0


def rpc(method, params):
    global n
    n += 1
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params}) + "\n")
    p.stdin.flush()
    while True:
        m = json.loads(p.stdout.readline())
        if m.get("id") == n:
            return m["result"]


def tool(tool_name, **args):
    r = rpc("tools/call", {"name": tool_name, "arguments": args})
    text = r["content"][0]["text"]
    if r["isError"]:
        raise SystemExit(f"{tool_name} failed: {text[:600]}")
    print(f"ok  {tool_name}: {text[:150]}")
    return json.loads(text) if text.startswith("{") else text


def refused(words, tool_name, **args):
    r = rpc("tools/call", {"name": tool_name, "arguments": args})
    text = r["content"][0]["text"]
    assert r["isError"] and words in text, f"{tool_name} should refuse with {words!r}: {text[:400]}"
    print(f"err {tool_name}: {text[:150]}")


def png(path):
    """8-bit RGB(A) pixels of a PNG as rows of tuples."""
    b = open(os.path.join(ws, path), "rb").read()
    w, h, depth, kind = struct.unpack(">IIBB", b[16:26])
    assert depth == 8, depth
    ch = {2: 3, 6: 4}[kind]
    data, i = b"", 8
    while i < len(b):
        ln, tag = struct.unpack(">I4s", b[i:i + 8])
        if tag == b"IDAT":
            data += b[i + 8:i + 8 + ln]
        i += ln + 12
    raw, out, prev, st = zlib.decompress(data), [], bytearray(w * ch), w * ch
    for y in range(h):
        f, row = raw[y * (st + 1)], bytearray(raw[y * (st + 1) + 1:(y + 1) * (st + 1)])
        for x in range(st):
            a = row[x - ch] if x >= ch else 0
            u = prev[x]
            c = prev[x - ch] if x >= ch else 0
            if f == 1:
                row[x] = (row[x] + a) & 255
            elif f == 2:
                row[x] = (row[x] + u) & 255
            elif f == 3:
                row[x] = (row[x] + (a + u) // 2) & 255
            elif f == 4:
                q = a + u - c
                pa, pb, pc = abs(q - a), abs(q - u), abs(q - c)
                row[x] = (row[x] + (a if pa <= pb and pa <= pc else u if pb <= pc else c)) & 255
        out.append([tuple(row[i:i + 3]) for i in range(0, st, ch)])
        prev = row
    return out


def differ(a, b, tol=24):
    a, b = png(a), png(b)
    bad = sum(max(abs(x - y) for x, y in zip(p1, p2)) > tol for r1, r2 in zip(a, b) for p1, p2 in zip(r1, r2))
    return bad / (len(a) * len(a[0]))


def picture(name, **kw):
    tool("render", output=name, engine="cycles", device="cpu", width=200, height=200, samples=kw.pop("samples", 4), look="standard", **kw)
    return name


rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "impossible", "version": "0"}})


def check_triangle():
    # 1. The illusion needs a camera, then holds to a fraction of a pixel, and breaks when the camera leaves.
    tool("reset_scene")
    refused("set_camera", "impossible_object", name="Tri")
    tool("set_world", color=[0.05, 0.05, 0.07], strength=1)
    tool("set_camera", location=[6, -6, 5], target=[0, 0, 0], lens_mm=50)
    r = tool("impossible_object", name="Tri", kind="triangle", size=2)
    assert r["real_gap_m"] > 1 and r["picture_changes_with_join"] < 0.002, r
    c = tool("impossible_check", object="Tri")
    assert c["verdict"] == "holds" and c["worst_error_px"] < 0.01, c
    info = tool("mesh_info", object="Tri")
    assert info["watertight"] and info["normals_outward"], info
    refused("already exists", "impossible_object", name="Tri")
    tool("mesh_edit", object="Tri", steps=[{"op": "select", "by": "all"}, {"op": "transform", "move": [0.3, 0, 0]}])
    assert tool("impossible_check", object="Tri")["verdict"] == "broken"  # the mesh is measured, not the plan for it
    tool("mesh_edit", object="Tri", steps=[{"op": "select", "by": "all"}, {"op": "transform", "move": [-0.3, 0, 0]}])
    tool("camera_lens", lens_mm=80)  # zooming does not move the eye
    assert tool("impossible_check", object="Tri")["verdict"] == "holds"
    tool("set_camera", location=[7, -5, 5], target=[0, 0, 0])
    c = tool("impossible_check", object="Tri")
    assert c["verdict"] == "broken" and c["worst_error_px"] > 5, c
    tool("transform", name="Tri", location=[1, 0, 0])
    refused("moved", "impossible_check", object="Tri")
    for part in (1, 2, 3):  # the join can be sent to a chosen beam, and the picture stays the same
        r = tool("impossible_object", name=f"Join {part}", kind="triangle", size=2, join=part)
        assert r["join_in_part"] == part and r["picture_changes_with_join"] < 0.002, r
    refused("between 1 and 3", "impossible_object", name="Bad", kind="triangle", join=4)
    refused("all three axes", "impossible_object", name="Bad", kind="path", path=["+x", "+y", "-x", "-y"])
    refused("turn a corner", "impossible_object", name="Bad", kind="path", path=["+x", "+x", "+y", "+z"])
    refused("arguments.kind", "impossible_object", name="Bad", kind="cube")


def check_handoff():
    # A depth map tells an AI video model that the loop is broken, so the pack says so. A mirror object is a true solid.
    tool("toolsets", enable=["handoff"])
    tool("reset_scene")
    tool("set_camera", location=[6, -6, 5], target=[0, 0, 0], lens_mm=50)
    pack = dict(tier="draft", engine="cycles", samples=1, width=160, height=160, frames=[1, 2])
    tool("ambiguous_object", name="Solid", size=1)
    assert "warning" not in tool("handoff_pack", shot="Solid", controls=["beauty", "depth"], **pack)
    tool("impossible_object", name="Tri", kind="triangle", size=2)
    r = tool("handoff_pack", shot="Edges", controls=["beauty", "edges"], **pack)
    assert "Tri" in r["warning"] and "Solid" not in r["warning"], r
    s = tool("handoff_pack", shot="Safe", controls=["beauty", "normal"], sequence=True, **pack)
    assert "warning" not in s and os.path.getsize(os.path.join(ws, "handoff/Safe/normal.mp4")) > 0, s
    # The same when the scene rests on the frame where the traveler's second copy is the one that shows.
    tool("add_primitive", kind="uv_sphere", name="Bead", size=0.3)
    tool("impossible_travel", object="Tri", actor="Bead", frames=[1, 24])
    for f in (1, 8, 16, 24):
        tool("set_props", target="scene", props={"frame_current": f})
        r = tool("handoff_pack", shot=f"Travel{f}", controls=["depth"], **pack)
        assert "Tri" in r["warning"], r
        with open(os.path.join(ws, f"handoff/Travel{f}/handoff.json")) as fh:
            assert "Tri" in json.load(fh)["warning"]


def check_stairs():
    # 2. The picture is the same wherever the join is: render both copies.
    tool("reset_scene")
    tool("set_world", color=[0.05, 0.05, 0.07], strength=1)
    tool("set_camera", location=[5, -6, 6], target=[0, 0, -0.3], lens_mm=50)
    tool("set_timeline", frame_start=1, frame_end=48, fps=24)
    s = tool("impossible_object", name="Stairs", kind="stairs", size=3)
    assert s["climb_per_lap_m"] > 1 and s["picture_changes_with_join"] < 0.01, s
    tool("add_primitive", kind="uv_sphere", name="Ball", size=0.3)
    t = tool("impossible_travel", object="Stairs", actor="Ball", frames=[1, 48])
    assert t["join_switches"] >= 1 and t["always_climbs"], t
    refused("already carries", "impossible_travel", object="Stairs", actor="Ball")
    c = tool("impossible_check", object="Stairs", frames=[1, 48])  # both copies are measured, each while it shows
    assert c["verdict"] == "holds" and c["frames_checked"] == 48 and "hidden" not in str(c["notes"]), c
    long = "L" * 61 + " B"  # full length, and it already ends like a twin
    tool("impossible_object", name=long, kind="stairs", size=3, location=[0, 0, 0])
    refused("already has location", "impossible_travel", object=long, actor="Ball")
    tool("add_primitive", kind="cube", name="Tile", size=1, scale=[0.4, 0.2, 0.04], rotation_deg=[0, 90, 0])
    tool("animate", target="objects/Tile", prop="pass_index", keys=[[1, 1], [9, 5]], interpolation="CONSTANT")
    t = tool("impossible_travel", object=long, actor="Tile", frames=[1, 48], laps=-1)
    assert t["twin"] == "L" * 60 + " B" and not t["always_climbs"], t
    # It stands on its turned long side: 0.2 m above the tread, where the 0.3 m ball's center is 0.15 m.
    tool("add_primitive", kind="uv_sphere", name="Ball2", size=0.3)
    tool("impossible_object", name="Again", kind="stairs", size=3)
    b = tool("impossible_travel", object="Again", actor="Ball2", frames=[1, 48], laps=-1)
    assert 0.035 < t["first"][2] - b["first"][2] < 0.051, (t, b)  # the actor is scaled a little for the view
    kept = tool("anim_info", object="Tile")
    assert t["frames"] == [1, 48] and kept["object"]["channels"] == 1 + 3 + 3, kept  # pass_index is kept, location and scale are added
    for n_ in (long, "L" * 60 + " B", "Again", "Again B", "Tile", "Ball2"):
        tool("delete_object", name=n_)
    # The keys show one copy at a time. With the ball gone, every frame must be the same picture.
    tool("delete_object", name="Ball")
    tool("render_settings", contrast="none")
    tool("render_animation", frames="impossible/stairs_", start=1, end=48, step=6, engine="cycles", device="cpu", samples=4, width=240, height=240)
    shots = sorted(f for f in os.listdir(os.path.join(ws, "impossible")) if f.startswith("stairs_"))
    assert len(shots) == 8, shots
    worst = max(differ(f"impossible/{shots[0]}", f"impossible/{f}") for f in shots[1:])
    print(f"two copies of the stairs differ in at most {worst:.2%} of pixels")
    assert worst < 0.005, worst


def check_moving():
    # 3. A moving camera: solved again on every frame.
    tool("reset_scene")
    tool("set_timeline", frame_start=1, frame_end=24, fps=24)
    tool("set_camera", location=[6, -5, 4], target=[0, 0, 0], lens_mm=50)
    tool("keyframe", name="Camera", frame=1, location=[7, -4, 4])
    tool("keyframe", name="Camera", frame=24, location=[4, -7, 5])
    r = tool("impossible_object", name="Moving", kind="square", frames=[1, 24])
    assert r["solved_frames"] == 24, r
    c = tool("impossible_check", object="Moving")
    assert c["verdict"] == "holds" and c["frames_checked"] == 24 and c["worst_error_px"] < 0.01, c
    tool("add_primitive", kind="uv_sphere", name="Bead", size=0.6)
    tool("impossible_travel", object="Moving", actor="Bead", frames=[1, 24], laps=1)


def check_ambiguous():
    # 4. One object, two shapes.
    tool("reset_scene")
    tool("set_camera", location=[0, -9, 7], target=[0, 0, 0.6], lens_mm=60)
    a = tool("ambiguous_object", name="Trick", shape="circle", second_shape="diamond", size=2)
    assert a["shape_error_deg"] < 1e-4 and a["relief_m"] > 0.05 and a["in_mirror"] == "diamond", a
    c = tool("impossible_check", object="Trick")
    assert c["verdict"] == "holds" and c["seen_from_camera"] == "circle", c
    # Turned halfway it is close to the other shape but not solved for it, and the check says which frame is worst.
    tool("animate", target="objects/Trick", prop="rotation_euler", index=2, keys=[[1, 0], [9, 3.14159265]], interpolation="LINEAR")
    c = tool("impossible_check", object="Trick", frames=[1, 9])
    assert c["verdict"] == "broken" and c["worst_frame"] > 1 and c["frames_checked"] == 9 and c["worst_error_px"] < 150, c
    tool("set_props", target="scene", props={"frame_current": 1})
    assert tool("impossible_check", object="Trick")["verdict"] == "holds"
    # Every part of the solid counts, not only the rim: here the outer wall moves and the rim stays.
    pick = {"op": "select", "by": "indices", "mode": "vert", "indices": [a["vertices"] - 1]}
    tool("mesh_edit", object="Trick", steps=[pick, {"op": "transform", "move": [0.3, 0, 0]}])
    assert tool("impossible_check", object="Trick")["verdict"] == "broken"
    tool("mesh_edit", object="Trick", steps=[pick, {"op": "transform", "move": [-0.3, 0, 0]}])
    assert tool("impossible_check", object="Trick")["verdict"] == "holds"
    info = tool("mesh_info", object="Trick")
    assert info["watertight"] and info["normals_outward"], info
    b = tool("ambiguous_object", name="Two", shape="hexagon", second_shape="circle", second_azimuth_deg=120, location=[4, 3, 0])
    assert b["shape_error_deg"] < 1e-4, b
    refused("convex", "ambiguous_object", name="Bad", shape="heart", second_azimuth_deg=120, location=[9, 0, 0])
    refused("exactly twice", "ambiguous_object", name="Bad", shape_points=[[0, 0], [2, 0], [1, 1], [3, 2], [0, 2]], location=[9, 0, 0])
    refused("not both", "ambiguous_object", name="Bad", mirror_distance=2, second_azimuth_deg=90, location=[9, 0, 0])


def check_shapes():
    # 5. Four dimensions, and surfaces that prove their claims.
    tool("reset_scene")
    h = tool("hyper_object", name="Tess", kind="tesseract", frames=[1, 24], turns_xw=0.25)
    assert h["loops_seamlessly"] and (h["points_4d"], h["edges_4d"]) == (16, 32), h
    h = tool("hyper_object", name="Cell120", kind="120-cell", location=[3, 0, 0])
    assert (h["points_4d"], h["edges_4d"]) == (600, 1200), h
    assert not tool("hyper_object", name="Odd", kind="5-cell", frames=[1, 12], turns_xw=0.3)["loops_seamlessly"]
    assert tool("hyper_object", name="Hopf", kind="hopf", frames=[1, 12], turns_yz=1)["fibers"] == 36
    refused("over the limit", "hyper_object", name="Big", kind="120-cell", frames=[1, 900])
    e = tool("surface_morph", name="Eversion", kind="sphere_eversion", frames=[1, 60], detail=32, windows=8)
    assert e["turned_inside_out"] and e["least_stretch"] > 0.001 and abs(e["volume_start"] + e["volume_end"]) < 1e-3, e
    m = tool("surface_morph", name="Bend", kind="catenoid_helicoid", frames=[1, 24], detail=48, location=[4, 0, 0])
    assert m["largest_stretch"] < 0.002, m
    tool("export_model", output="impossible/tess.glb", objects=["Tess"], animations=True)


def check_slices():
    # Our space cuts a 4D shape: nothing, then a solid, then nothing. All cuts together give the textbook 4D content.
    s = tool("hyper_slice", name="Visitor", kind="tesseract", size=2, frames=[1, 25])
    assert s["content_error"] < 1e-4 and s["most_corners"] == 8, s
    assert abs(s["largest_volume_m3"] - 1) < 1e-4, s  # edge 1: flat on, every cut is the same cube
    s = tool("hyper_slice", name="Visitor120", kind="120-cell", frames=[1, 25], tilt_deg=20, turns_xw=0.1)
    assert s["content_error"] < 1e-4 and 1 < s["appears_at_frame"] < s["gone_after_frame"] < 25, s
    # Timed by hand: it comes, holds still, and is sent back the way it came.
    tool("reset_scene")
    tool("set_camera", location=[4, -5, 3], target=[0, 0, 0], lens_mm=50)
    tool("hyper_slice", name="Held", kind="tesseract", size=2, frames=[1, 25], w=[-1, 0], tilt_deg=20,
         moves=[[1, 0.2], [9, 1], [17, 1], [25, 0.2]])
    tool("render_animation", frames="impossible/held_#", start=1, end=25, step=4, engine="cycles", device="cpu", samples=4,
         width=120, height=120)
    held = {f: f"impossible/held_{f}.png" for f in range(1, 26, 4)}
    assert differ(held[9], held[13]) == differ(held[9], held[17]) == 0, "a held slice moves"
    assert differ(held[1], held[25]) == differ(held[5], held[21]) == 0, "a slice sent back takes another way"
    assert differ(held[1], held[5]) > 0.01 and differ(held[5], held[9]) > 0.01, "the slice does not move between holds"
    refused("must go up", "hyper_slice", name="Bad", frames=[1, 5], moves=[[3, 0], [3, 1]])
    refused("0 to 1", "hyper_slice", name="Bad", frames=[1, 5], moves=[[1, 0], [3, 2]])
    refused("never meets", "hyper_slice", name="Miss", frames=[1, 5], w=[1.2, 1.4])
    refused("already exists", "hyper_slice", name="Held", frames=[1, 5])


def check_time():
    # A moving thing with all its moments at once. The part stamped with a frame is the thing at that frame.
    tool("reset_scene")
    tool("add_primitive", kind="cube", name="Mover", size=0.5)
    tool("keyframe", name="Mover", frame=1, location=[0, 0, 0])
    tool("keyframe", name="Mover", frame=24, location=[0, 0, 1], rotation_deg=[0, 0, 90])
    t = tool("time_solid", name="Block", object="Mover", frames=[1, 24], axis=[6, 0, 0], step=2, lines=4)
    assert t["slice_error_m"] < 1e-5 and t["copies"] == 12, t
    refused("already exists", "time_solid", name="Block", object="Mover", frames=[1, 24])
    refused("must not be zero", "time_solid", name="Flat", object="Mover", frames=[1, 24], axis=[0, 0, 0])


def check_portals():
    # 6. Portals: the picture through A must be the picture a camera would take from B's side.
    def world():
        tool("reset_scene")
        tool("set_world", color=[0.3, 0.4, 0.6], strength=1)
        tool("add_primitive", kind="cube", name="Far", size=1, location=[20.3, -2.5, 0.2])
        tool("set_material", name="Far", base_color=[0.9, 0.1, 0.05, 1])
        tool("add_primitive", kind="cone", name="Far2", size=1.2, location=[19, -4, 0.5])
        tool("set_material", name="Far2", base_color=[0.1, 0.8, 0.1, 1])

    world()
    tool("portal_pair", name="Door", a_location=[0, 0, 0], a_facing=[0, -1, 0], b_location=[20, 0, 0], b_facing=[0, -1, 0], width=12, height=12, rim=0)
    tool("set_camera", location=[0.5, -4, 1], target=[0, 0, 0], lens_mm=50)
    # Straight through A (at the origin, facing -y) and out of B, which also faces -y: half a turn about z, then 20 m along x.
    picture("impossible/portal.png", samples=64)
    world()
    tool("set_camera", location=[19.5, 4, 1], target=[20, 0, 0], lens_mm=50)
    picture("impossible/direct.png", samples=64)
    d = differ("impossible/portal.png", "impossible/direct.png")
    print(f"portal and direct view differ in {d:.2%} of pixels")
    assert d < 0.02, d
    seen = png("impossible/portal.png")
    assert sum(px[0] > 1.6 * px[2] for row in seen for px in row) > 200, "the red cube is not visible through the portal"
    tool("portal_pair", name="Room", a_location=[0, 6, 0], a_facing=[0, -1, 0], b_location=[20, 9, 0], b_facing=[1, 0, 0], b_scale=3)
    tool("add_primitive", kind="cube", name="Walker", size=0.5)
    tool("keyframe", name="Walker", frame=1, location=[0, 4, 0])
    tool("keyframe", name="Walker", frame=20, location=[0, 8, 0])
    s = tool("portal_send", object="Walker", portal="Room A", frames=[1, 20])
    assert 8 <= s["crosses_at_frame"] <= 13, s
    # A character: its armature stays on this side, and the copy still arrives in the pose it has here.
    tool("add_primitive", kind="cube", name="Hero", size=0.5, location=[0, 0, 0.5])
    tool("armature_new", name="Bones", bones=[{"name": "spine", "head": [0, 0, 0], "tail": [0, 0, 1]}])
    tool("rig_bind", armature="Bones", meshes=["Hero"], weights="envelope")
    tool("keyframe", name="Bones", frame=1, location=[0, 4, 0])
    tool("keyframe", name="Bones", frame=20, location=[0, 8, 0])
    s = tool("portal_send", object="Hero", portal="Room A", frames=[1, 20])
    assert 8 <= s["crosses_at_frame"] <= 13, s
    # The same when bones carry the body and the object itself never moves, as a walk clip does.
    tool("add_primitive", kind="cube", name="Strider", size=0.5, location=[0, 0, 0.5])
    tool("armature_new", name="Legs", bones=[{"name": "hips", "head": [0, 0, 0], "tail": [0, 0, 1]}])
    tool("rig_bind", armature="Legs", meshes=["Strider"])
    tool("pose_keys", armature="Legs", interpolation="LINEAR", keys=[
        {"frame": 1, "bones": {"hips": {"location": [0, 0, -4]}}}, {"frame": 20, "bones": {"hips": {"location": [0, 0, -8]}}}])
    s = tool("portal_send", object="Strider", portal="Room A", frames=[1, 20])
    assert 8 <= s["crosses_at_frame"] <= 13, s
    refused("never crosses", "portal_send", object="Far", portal="Room A", frames=[1, 20])
    refused("not a portal", "portal_send", object="Walker", portal="Far", frames=[1, 20])


CHECKS = {k[6:]: v for k, v in list(globals().items()) if k.startswith("check_")}
for part in sys.argv[3:] or CHECKS:  # name parts to run only those
    CHECKS[part]()
p.stdin.close()
p.wait(timeout=60)
print("IMPOSSIBLE OK")
