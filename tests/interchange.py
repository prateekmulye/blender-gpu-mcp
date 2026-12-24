"""End-to-end for the interchange toolset: files other studios can open, measured.

    BLENDER_PATH=... python3 tests/interchange.py target/debug/blender-gpu-mcp OUT_DIR [group ...]

Groups: usd, layout, alembic, odd, layers, color, delivery (default: all). Each starts its own server, so
they can run side by side. The numbers are checked by tests/interchange_witness.py in a second
Blender process that never loads the add-on: it reads the files with OpenUSD, OpenImageIO and a
small Alembic reader of its own. Uses only the standard library.
"""
# proof: {exe} {ws}
import json, math, os, re, shutil, subprocess, sys

exe, top = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
here = os.path.dirname(os.path.abspath(__file__))
ws = p = None
n = 0


def rpc(method, params=None, notify=False):
    global n
    msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if not notify:
        n += 1
        msg["id"] = n
    p.stdin.write(json.dumps(msg) + "\n")
    p.stdin.flush()
    while not notify:
        m = json.loads(p.stdout.readline())
        if "id" in m:
            return m


def tool(tool_name, ok=True, **args):
    r = rpc("tools/call", {"name": tool_name, "arguments": args})
    if "result" not in r:
        raise SystemExit(f"{tool_name}: {r['error']}")
    r = r["result"]
    text = r["content"][0]["text"]
    if r["isError"] == ok:
        raise SystemExit(f"{tool_name}: expected {'success' if ok else 'error'}, got: {text[:1500]}")
    print(f"{'ok ' if ok else 'err'} {tool_name}: {text.splitlines()[0][:200]}")
    return json.loads(text) if ok else text


def settings(target, props):
    return {k: v["value"] for k, v in tool("describe", target=target, props=props)["props"].items()}


def start(group):
    global ws, p
    ws = os.path.join(top, group)
    os.makedirs(ws, exist_ok=True)
    p = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "all"], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True)
    rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "interchange", "version": "0"}})
    rpc("notifications/initialized", notify=True)


def witness(command, **args):
    out = subprocess.run([os.environ["BLENDER_PATH"], "-b", "--factory-startup", "--python-exit-code", "1", "--python",
                          os.path.join(here, "interchange_witness.py"), "--", command, json.dumps(args)], capture_output=True, text=True)
    lines = [x for x in out.stdout.splitlines() if x.startswith("WITNESS ")]
    if not lines:
        raise SystemExit(f"witness {command} failed:\n{out.stdout[-1500:]}\n{out.stderr[-3000:]}")
    return json.loads(lines[-1][8:])


def at(path):
    return os.path.join(ws, path)


def gap(a, b):
    """Largest distance between two lists of points, in meters."""
    assert len(a) == len(b), (len(a), len(b))
    return max(math.dist(x, y) for x, y in zip(a, b))


def mesh(report, name):
    hits = [m for path, m in report["meshes"].items() if name in path.split("/")]
    assert len(hits) == 1, (name, list(report["meshes"]))
    return hits[0]


def moving_scene():
    """A box that slides 4 m, a bending arm, a shape-keyed ball, a camera on a move, a light."""
    tool("reset_scene")
    tool("set_timeline", fps=25, frame_start=1, frame_end=11)
    tool("add_primitive", kind="cube", name="Box", size=1, location=[0, 0, 0.5])
    tool("set_material", name="Box", material="Paint", base_color=[0.8, 0.2, 0.1, 1])
    tool("keyframe", name="Box", frame=1, location=[0, 0, 0.5])
    tool("keyframe", name="Box", frame=11, location=[4, 0, 0.5])
    tool("add_primitive", kind="cylinder", name="Arm", size=1, segments=12, location=[0, 3, 0.5])
    tool("mesh_edit", object="Arm", steps=[{"op": "select", "by": "all"}, {"op": "subdivide", "cuts": 2}])
    tool("armature_new", name="Rig", location=[0, 3, 0], bones=[
        {"name": "low", "head": [0, 0, 0], "tail": [0, 0, 0.5]},
        {"name": "high", "head": [0, 0, 0.5], "tail": [0, 0, 1], "parent": "low", "connect": True}])
    tool("rig_bind", armature="Rig", meshes=["Arm"])
    tool("pose_keys", armature="Rig", keys=[{"frame": 1, "bones": {"high": {"rotation_deg": [0, 0, 0]}}},
                                            {"frame": 11, "bones": {"high": {"rotation_deg": [60, 0, 0]}}}])
    tool("add_light", kind="area", name="Key", energy=300, location=[2, -3, 4], rotation_deg=[40, 0, 0])
    tool("set_camera", location=[0, -10, 2], target=[0, 0, 1], lens_mm=40)
    tool("keyframe", name="Camera", frame=1, location=[0, -10, 2])
    tool("keyframe", name="Camera", frame=11, location=[0, -7, 2])
    tool("save_blend", output="truth.blend")
    return witness("scene_points", blend=at("truth.blend"), frames=[1, 6, 11])["meshes"]


def group_usd():
    truth = moving_scene()
    # The same scene in the two layouts studios ask for: Y up in meters, Z up in centimeters.
    for name, up, units, mpu in (("y", "Y", "meters", 1), ("z", "Z", "centimeters", 0.01)):
        r = tool("usd_export", output=f"usd/{name}.usdc", up=up, units=units, animation=True)
        assert r["objects_missing"] == [] and r["problems"] == [], r
        seen = witness("usd", path=at(f"usd/{name}.usdc"), frames=[1, 6, 11])
        assert (seen["up"], round(seen["mpu"], 6), seen["fps"], seen["range"]) == (up, mpu, 25, [1, 11]), seen
        for obj in ("Box", "Arm"):
            for f in ("1", "6", "11"):
                assert gap(mesh(seen, obj)["points"][f], truth[obj][f]) < 1e-4, (name, obj, f)
        cam, = seen["cameras"].values()
        assert abs(cam["1"]["fov"] - math.degrees(2 * math.atan(18 / 40))) < 0.01, cam
        assert math.dist(cam["11"]["eye"], [0, -7, 2]) < 1e-4, cam
        assert seen["materials"]["Paint"] == [0.8, 0.2, 0.1] and "RectLight" in seen["lights"], seen["materials"]
    # The scene and its settings are left as they were.
    s = settings("scene", ["frame_start", "frame_end", "frame_current"])
    assert (s["frame_start"], s["frame_end"]) == (1, 11), s

    # One object, one frame, as a single-file package.
    r = tool("usd_export", output="usd/box.usdz", objects=["Box"])
    assert r["objects"] == ["Box"] and r["animated"] is False, r
    # A frame range is only for this file.
    r = tool("usd_export", output="usd/part.usda", objects=["Box"], animation=True, frames=[3, 5])
    assert witness("usd", path=at("usd/part.usda"), frames=[3])["range"] == [3, 5]
    assert settings("scene", ["frame_end"])["frame_end"] == 11
    # Textures travel with the file. A different picture under the same name is not replaced by surprise.
    tool("add_primitive", kind="plane", name="Poster", size=1)
    tool("uv_unwrap", objects=["Poster"])
    tool("uv_checker", objects=["Poster"])
    r = tool("usd_export", output="tex/poster.usda", objects=["Poster"])
    assert r["textures"] and all(os.path.isfile(at(t)) for t in r["textures"]), r
    info = tool("usd_info", path="tex/poster.usda")
    assert info["missing_files"] == [] and any(t.startswith("tex/textures/") for t in info["files"]), info
    with open(at(r["textures"][0]), "wb") as f:
        f.write(b"someone else's picture")
    e = tool("usd_export", ok=False, output="tex/poster2.usda", objects=["Poster"])
    assert "different" in e and not os.path.exists(at("tex/poster2.usda")), e
    assert open(at(r["textures"][0]), "rb").read() == b"someone else's picture"
    tool("usd_export", output="tex/poster2.usda", objects=["Poster"], overwrite=True)
    # A hidden object is refused by name instead of silently left out.
    tool("set_props", target="objects/Poster", props={"hide_viewport": True})
    assert "Poster" in tool("usd_export", ok=False, output="usd/none.usdc", objects=["Poster"])
    assert not os.path.exists(at("usd/none.usdc"))
    tool("set_props", target="objects/Poster", props={"hide_viewport": False})

    # The tool's own check agrees, and catches a scene that moved on after the export.
    ok = tool("exchange_check", path="usd/z.usdc")
    assert ok["verdict"] == "pass" and ok["worst_mm"] < 0.1 and ok["read_with"] == "OpenUSD", ok
    assert {o["name"] for o in ok["objects"]} == {"Box", "Arm", "Camera"} and ok["not_in_file"] == ["Poster"], ok
    tool("transform", name="Arm", scale=[1.01, 1, 1])
    bad = tool("exchange_check", path="usd/z.usdc", objects=["Arm", "Box"])
    assert bad["verdict"] == "fail" and [o["name"] for o in bad["objects"] if not o["ok"]] == ["Arm"], bad
    assert 4 < bad["worst_mm"] < 12, bad
    tool("transform", name="Arm", scale=[1, 1, 1])

    # In: a file from outside lands in its own collection and does not touch the timeline or world.
    tool("reset_scene")
    tool("set_timeline", fps=24, frame_start=1, frame_end=48)
    r = tool("usd_import", path="usd/z.usdc", collection="From client")
    assert r["collection"] == "From client" and r["file_range"] == [1, 11] and r["file_fps"] == 25, r
    assert any("25" in w for w in r["warnings"]), r
    d = settings("scene", ["frame_end"])
    assert d["frame_end"] == 48, d
    tool("save_blend", output="back.blend")
    back = witness("scene_points", blend=at("back.blend"), frames=[1, 6, 11])["meshes"]
    for obj in ("Box", "Arm"):
        for f in ("1", "11"):
            assert gap(back[obj][f], truth[obj][f]) < 1e-4, (obj, f)
    # Only part of a file, and the file's timing when asked.
    tool("reset_scene")
    r = tool("usd_import", path="usd/y.usdc", prims=["/root/Box"], set_timeline=True)
    assert "Box" in r["imported"] and not any(x.startswith("Arm") for x in r["imported"]), r
    assert settings("scene/render", ["fps"])["fps"] == 25

    # Refusals: links that leave the workspace or point at the network, junk, missing prims.
    outside = os.path.join(top, "secret.usda")
    open(outside, "w").write('#usda 1.0\n(defaultPrim = "a")\ndef Xform "a" {}\n')
    for name, link in (("up", "../secret.usda"), ("abs", outside), ("net", "https://example.com/a.usda")):
        open(at(f"{name}.usda"), "w").write(f'#usda 1.0\n(defaultPrim = "a")\ndef Xform "a" (references = @{link}@) {{}}\n')
        for t in ("usd_import", "usd_info", "exchange_check"):
            assert "outside the workspace" in tool(t, ok=False, path=f"{name}.usda"), name
    open(at("deep.usda"), "w").write('#usda 1.0\n(\n subLayers = [@./up.usda@]\n)\n')
    assert "outside the workspace" in tool("usd_info", ok=False, path="deep.usda")
    open(at("tex.usda"), "w").write(f'#usda 1.0\ndef Shader "s" {{\n asset inputs:file = @/etc/hostname@\n}}\n')
    assert "outside the workspace" in tool("usd_import", ok=False, path="tex.usda")
    open(at("clip.usda"), "w").write('#usda 1.0\ndef Xform "a" (clips = { dictionary default = { string templateAssetPath = "../../x.#.usda" } }) {}\n')
    assert "outside the workspace" in tool("usd_info", ok=False, path="clip.usda")
    open(at("junk.usda"), "w").write("not a scene")
    before = tool("list_objects")
    e = tool("usd_import", ok=False, path="junk.usda")
    assert "not a readable USD file" in e and top not in e, e
    assert "no prim" in tool("usd_import", ok=False, path="usd/y.usdc", prims=["/root/Nobody"])
    assert tool("list_objects") == before
    tool("usd_export", ok=False, output="../out.usdc")
    tool("usd_export", ok=False, output="usd/y.usdc", objects=["Nobody"])
    assert os.path.getsize(at("usd/y.usdc")) > 1000  # a refused export leaves the old file


def group_layout():
    """Assets in different units and up axes, put together in one shot file without touching them."""
    tool("reset_scene")
    tool("add_primitive", kind="cube", name="Crate", size=1, location=[0, 0, 0.5])
    tool("set_material", name="Crate", material="Red", base_color=[1, 0, 0, 1])
    tool("usd_export", output="assets/crate_red.usdc", objects=["Crate"], up="Y", units="centimeters")
    tool("set_material", name="Crate", material="Blue", base_color=[0, 0, 1, 1])
    tool("usd_export", output="assets/crate_blue.usdc", objects=["Crate"], up="Y", units="centimeters")
    tool("reset_scene")
    tool("add_primitive", kind="cone", name="Tree", size=2, segments=8, location=[0, 0, 1])
    tool("usd_export", output="assets/tree.usdc", objects=["Tree"], up="Z", units="meters")
    # An asset with two looks to choose from.
    r = tool("usd_compose", output="assets/crate.usda", up="Y", units="centimeters", variants=[
        {"prim": "/Crate", "set": "look", "default": "red", "options": [
            {"name": "red", "path": "assets/crate_red.usdc"}, {"name": "blue", "path": "assets/crate_blue.usdc"}]}])
    info = tool("usd_info", path="assets/crate.usda")
    assert info["variants"] == [{"prim": "/Crate", "set": "look", "options": ["blue", "red"], "selected": "red"}], info
    # The shot: Z up in meters.
    r = tool("usd_compose", output="shots/s01.usda", up="Z", units="meters", fps=24, frames=[1, 48], references=[
        {"prim": "/shot/crate_a", "path": "assets/crate.usda", "location": [2, 0, 0]},
        {"prim": "/shot/crate_b", "path": "assets/crate.usda", "location": [-2, 0, 0], "variants": {"look": "blue"}, "rotation_deg": [0, 0, 90]},
        {"prim": "/shot/tree_1", "path": "assets/tree.usdc", "location": [0, 5, 0], "instance": True},
        {"prim": "/shot/tree_2", "path": "assets/tree.usdc", "location": [3, 5, 0], "scale": [2, 2, 2], "instance": True}])
    assert len(r["converted"]) == 2 and r["problems"] == [], r
    seen = witness("usd", path=at("shots/s01.usda"), frames=[1])
    assert seen["instances"] == 2 and seen["range"] == [1, 48], seen
    a = [m["points"]["1"] for path, m in seen["meshes"].items() if "crate_a" in path][0]
    for axis, lo, hi in ((0, 1.5, 2.5), (1, -0.5, 0.5), (2, 0, 1)):  # one meter, standing on the ground, in spite of the units
        assert abs(min(q[axis] for q in a) - lo) < 1e-4 and abs(max(q[axis] for q in a) - hi) < 1e-4, (axis, a)
    big = [m["points"]["1"] for path, m in seen["meshes"].items() if "tree_2" in path][0]
    assert abs(max(q[2] for q in big) - 4) < 1e-4, big
    text = open(at("shots/s01.usda")).read()
    assert "@../assets/tree.usdc@" in text and top not in text, text[:600]
    # Layers: lighting on top of layout. The strongest is first.
    open(at("shots/override.usda"), "w").write('#usda 1.0\nover "shot" {\n over "tree_1" {\n double3 xformOp:translate = (0, 9, 0)\n }\n}\n')
    tool("usd_compose", output="shots/s01_light.usda", sublayers=["shots/override.usda", "shots/s01.usda"])
    seen = witness("usd", path=at("shots/s01_light.usda"), frames=[1])
    tree = [m["points"]["1"] for path, m in seen["meshes"].items() if "tree_1" in path][0]
    assert abs(sum(q[1] for q in tree) / len(tree) - 9) < 0.2, tree
    assert seen["up"] == "Z" and seen["mpu"] == 1 and seen["fps"] == 24, seen  # taken from the layers
    # Picking a look on the way in.
    tool("reset_scene")
    r = tool("usd_import", path="assets/crate.usda", variants=[{"prim": "/Crate", "set": "look", "choice": "blue"}])
    mats = tool("list_objects")["objects"]
    assert [o["materials"] for o in mats if o["materials"]] == [["Blue"]], mats
    assert "red" in tool("usd_import", ok=False, path="assets/crate.usda", variants=[{"prim": "/Crate", "set": "look", "choice": "green"}])
    # Refusals write nothing.
    for bad in ({"references": [{"prim": "/a", "path": "assets/none.usda"}]}, {"references": [{"prim": "a b", "path": "assets/tree.usdc"}]}, {},
                {"sublayers": ["../x.usda"]}, {"references": [{"prim": "/a", "path": "assets/tree.usdc"}, {"prim": "/a", "path": "assets/tree.usdc"}]},
                {"references": [{"prim": "/a", "path": "assets/crate.usda", "variants": {"look": "green"}}]}):
        tool("usd_compose", ok=False, output="shots/bad.usda", **bad)
    assert not os.path.exists(at("shots/bad.usda"))
    assert "itself" in tool("usd_compose", ok=False, output="shots/s01.usda", sublayers=["shots/s01.usda"])


def group_alembic():
    truth = moving_scene()
    r = tool("alembic_export", output="abc/shot.abc", objects=["Box", "Arm", "Camera"])
    assert r["frames"] == [1, 11] and r["bytes"] > 1000, r
    # Our own reader finds the bent arm of the last frame in the raw file, in object space, Y up.
    count = len(truth["Arm"]["11"])
    arrays = witness("abc", path=at("abc/shot.abc"), count=count)["arrays"]
    local = [[x, z - 0.5, -(y - 3)] for x, y, z in truth["Arm"]["11"]]
    assert min(gap(a, local) for a in arrays) < 1e-4, "the last pose is not in the file"
    assert min(gap(a, local) for a in arrays[:1]) > 0.1, "the first pose should differ"
    ok = tool("exchange_check", path="abc/shot.abc", objects=["Box", "Arm", "Camera"])
    assert ok["verdict"] == "pass" and ok["worst_mm"] < 0.1 and ok["read_with"] == "Blender", ok
    names = {o["name"] for o in tool("list_objects")["objects"]}
    assert names == {"Box", "Arm", "Rig", "Key", "Camera"}, names  # the check cleans up after itself
    # More samples per frame for motion blur make a bigger file.
    more = tool("alembic_export", output="abc/blur.abc", objects=["Arm"], samples_per_frame=4)
    once = tool("alembic_export", output="abc/once.abc", objects=["Arm"])
    assert more["bytes"] > once["bytes"] * 2, (more, once)
    # Back in, in centimeters-to-meters and as is.
    tool("reset_scene")
    tool("set_timeline", fps=25, frame_start=1, frame_end=30)
    r = tool("alembic_import", path="abc/shot.abc", collection="Cache")
    # The arm hangs under its rig, so the rig comes along as an empty.
    assert set(r["imported"]) == {"Box", "Arm", "Camera", "Rig"} and r["types"]["empty"] == 1 and r["file_range"] == [1, 11], r
    assert settings("scene", ["frame_end"])["frame_end"] == 30
    tool("save_blend", output="back.blend")
    back = witness("scene_points", blend=at("back.blend"), frames=[1, 6, 11])["meshes"]
    for obj in ("Box", "Arm"):
        for f in ("1", "6", "11"):
            assert gap(back[obj][f], truth[obj][f]) < 1e-4, (obj, f)
    tool("reset_scene")
    tool("alembic_import", path="abc/shot.abc", scale=0.5)
    tool("save_blend", output="half.blend")
    half = witness("scene_points", blend=at("half.blend"), frames=[11])["meshes"]
    assert gap(half["Box"]["11"], [[c / 2 for c in q] for q in truth["Box"]["11"]]) < 1e-4
    open(at("junk.abc"), "w").write("no")
    before = tool("list_objects")
    tool("alembic_import", ok=False, path="junk.abc")
    assert tool("list_objects") == before
    tool("alembic_export", ok=False, output="abc/x.abc", objects=["Nobody"])
    tool("alembic_export", ok=False, output="abc/x.abc", frames=[5, 2])
    assert not os.path.exists(at("abc/x.abc"))


def group_odd():
    """Scenes that trip exporters: odd names, parents, negative scale, live subdivision, text, copies."""
    tool("reset_scene")
    tool("add_primitive", kind="cube", name="Big Box.001", size=1, location=[1, 0, 0])
    tool("add_primitive", kind="cone", name="Tür é", size=1, segments=7, location=[0, 3, 0])
    tool("add_primitive", kind="cylinder", name="Child", size=0.5, segments=9, location=[2, 2, 2])
    tool("transform", name="Child", rotation_deg=[20, 30, 40])
    tool("set_props", target="objects/Child", props={"scale": [-1, 1, 2], "parent": {"ref": "objects/Big Box.001"}})
    tool("add_primitive", kind="monkey", name="Smooth", size=1, location=[-3, 0, 0])
    tool("add_modifier", name="Smooth", kind="subdivision", levels=2)
    tool("run_op", op="object.text_add", props={"location": [0, -3, 0]})
    tool("set_props", target="objects/Text", props={"name": "Words"})
    tool("run_op", op="curve.primitive_bezier_circle_add", props={"location": [5, 0, 0]})
    ring = [o["name"] for o in tool("list_objects")["objects"] if o["type"] == "CURVE"][0]
    tool("set_props", target=f"objects/{ring}", props={"name": "Ring"})
    tool("set_props", target="objects/Ring/data", props={"bevel_depth": 0.1})
    names = ["Big Box.001", "Tür é", "Child", "Smooth", "Words"]
    r = tool("usd_export", output="odd.usdc", objects=names)
    assert r["objects_missing"] == [], r
    for path in ("odd.usdc", "odd.abc"):
        if path.endswith("abc"):  # Blender's Alembic writer drops text, so it is refused by name, and reported otherwise
            assert "Words" in tool("alembic_export", ok=False, output=path, objects=names, frames=[1, 1])
            assert tool("alembic_export", output=path, frames=[1, 1])["type_left_out"] == ["Words"]
            names = [n for n in names if n != "Words"] + ["Ring"]  # a pipe made from a curve goes as a mesh
        c = tool("exchange_check", path=path, objects=names)
        assert c["verdict"] == "pass" and c["compared"] == 5 and c["frames"] == [1] and c["worst_mm"] < 0.1, c
        before = tool("list_objects")
        assert len(before["objects"]) == 6, before
    # Live subdivision or finished geometry, as asked.
    tool("usd_export", output="cage.usdc", objects=["Smooth"])
    tool("usd_export", output="fine.usdc", objects=["Smooth"], subdivision="tessellate")
    cage, fine = (mesh(witness("usd", path=at(f"{x}.usdc"), frames=[1]), "Smooth") for x in ("cage", "fine"))
    assert cage["subdivision"] == "catmullClark" and fine["subdivision"] == "none" and len(fine["counts"]) == 16 * len(cage["counts"]) - 4 * cage["counts"].count(3), (len(fine["counts"]), len(cage["counts"]))
    # A 1% stretch of one object is caught, and only that object.
    tool("set_props", target="objects/Child", props={"scale": [-1, 1, 2.02]})
    c = tool("exchange_check", path="odd.usdc", objects=["Big Box.001", "Child", "Smooth"])
    assert [o["name"] for o in c["objects"] if not o["ok"]] == ["Child"], c


def group_layers():
    tool("reset_scene")
    tool("add_primitive", kind="plane", name="Floor", size=20)
    tool("set_material", name="Floor", base_color=[0.4, 0.4, 0.4, 1])
    tool("add_primitive", kind="uv_sphere", name="Hero", size=2, location=[0, 0, 1])
    tool("set_material", name="Hero", base_color=[0.8, 0.1, 0.1, 1])
    tool("add_primitive", kind="cube", name="Wall", size=2, location=[1.2, 3, 1])
    tool("add_light", kind="area", name="Warm", energy=600, color=[1, 0.6, 0.3], location=[-3, -3, 5], rotation_deg=[35, -30, 0])
    tool("add_light", kind="area", name="Cool", energy=400, color=[0.3, 0.6, 1], location=[4, -2, 5], rotation_deg=[25, 35, 0])
    tool("set_world", color=[0, 0, 0], strength=0)
    tool("set_camera", location=[0, -9, 2.5], target=[0, 0, 1], lens_mm=45)
    base = settings("scene/render", ["engine", "filepath", "resolution_x", "film_transparent"])
    r = tool("view_layers", collections=[{"name": "fg", "objects": ["Hero"]}, {"name": "bg", "objects": ["Floor", "Wall"]}],
             layers=[{"name": "all", "include": ["fg", "bg"], "passes": ["z", "normal", "cryptomatte_object"]},
                     {"name": "front", "include": ["fg"], "indirect_only": ["bg"]},
                     {"name": "back", "include": ["bg"], "indirect_only": ["fg"]}],
             light_groups=[{"name": "warm", "lights": ["Warm"]}, {"name": "cool", "lights": ["Cool"]}])
    assert [x["name"] for x in r["layers"] if x["renders"]] == ["all", "front", "back"], r
    assert r["in_every_layer"] == [], r
    out = tool("layers_render", output="exr/shot.exr", engine="cycles", samples=48, width=160, height=90, color_space="ACEScg", transparent=True)
    assert out["color_space"] == "ACEScg" and out["files"] == ["exr/shot.exr"], out
    assert out["light_groups"]["error"] < 0.002, out
    e = witness("exr", path=at("exr/shot.exr"))
    assert e["space"] == "lin_ap1_scene" and e["type"] == "half" and e["finite"], e
    want = {"all.Combined.R", "all.Depth.Z", "all.Normal.X", "all.CryptoObject00.r", "front.Combined.A", "back.Combined.R",
            "all.Combined_warm.R", "all.Combined_cool.B"}
    assert want <= set(e["channels"]), sorted(e["channels"])
    # Front over back gives the whole picture, because light still bounces between the layers.
    o = witness("over", path=at("exr/shot.exr"), front="front", back="back", full="all")
    assert o["mean"] < 0.01 and 0.02 < o["front_covers"] < 0.5, o
    s = witness("light_sum", path=at("exr/shot.exr"), layer="all", groups=["warm", "cool"])
    assert s["mean"] < 0.001 and min(s["each"].values()) > 0.01, s
    assert settings("scene/render", ["engine", "filepath", "resolution_x", "film_transparent"]) == base

    # The everyday render still shows the whole scene.
    tool("set_camera", location=[0, -9, 2.5], target=[0, 0, 1], lens_mm=45)
    tool("render", output="plain.png", engine="cycles", samples=8, width=64, height=36)
    v = witness("means", path=at("plain.png"))
    assert min(v["corners"]) > 0.05, v  # floor and wall are there, not only the hero

    # A sequence, one file per layer, in the archive color space.
    tool("keyframe", name="Hero", frame=1, location=[0, 0, 1])
    tool("keyframe", name="Hero", frame=3, location=[1, 0, 1])
    out = tool("layers_render", output="exr/seq.exr", frames=[1, 3], split=True, layers=["front", "back"], engine="cycles", samples=2,
               width=64, height=36, color_space="ACES2065-1", codec="dwaa", full_float=True)
    assert out["written"] == 6 and "exr/seq_front_0001.exr" in out["files"] and "exr/seq_back_0003.exr" in out["files"], out
    moved = witness("diff", a=at("exr/seq_front_0001.exr"), b=at("exr/seq_front_0003.exr"))
    assert moved["max"] > 0.05, moved  # each file is its own frame, with no physics in the scene to play
    e = witness("exr", path=at("exr/seq_front_0002.exr"))
    assert e["space"] == "lin_ap0_scene" and e["compression"].startswith("dwaa") and e["type"] == "float", e
    assert not any(c.startswith("back.") for c in e["channels"]), e["channels"]

    # A holdout cuts its shape out; an override shades everything the same.
    r = tool("view_layers", layers=[{"name": "cut", "include": ["fg", "bg"], "holdout": ["fg"]},
                                    {"name": "clay", "include": ["fg", "bg"], "material_override": "Floor_mat", "samples": 4}], remove=["front", "back"])
    assert {x["name"] for x in r["layers"]} >= {"all", "cut", "clay"} and "front" not in {x["name"] for x in r["layers"]}, r
    tool("layers_render", output="exr/cut.exr", layers=["cut", "clay"], engine="cycles", samples=4, width=64, height=36, frames=[1, 1])
    m = witness("exr", path=at("exr/cut_0001.exr"))["means"]
    assert m["cut.Combined.A"] < m["clay.Combined.A"] - 0.02 and abs(m["clay.Combined.R"] / m["clay.Combined.G"] - 1) < 0.25, m
    # Custom passes from shaders, and settings that can be taken back.
    for names in (["heat", "mask"], ["mask"]):
        r = tool("view_layers", layers=[{"name": "all", "passes": ["z"], "aovs": [{"name": x, "type": "value"} for x in names]}])
        one, = [x for x in r["layers"] if x["name"] == "all"]
        assert one["aovs"] == names and one["passes"] == ["z"] and one["shows"] == ["bg", "fg"], one
    r = tool("view_layers", layers=[{"name": "clay", "material_override": "None", "render": False}])
    one, = [x for x in r["layers"] if x["name"] == "clay"]
    assert "material_override" not in one and one["renders"] is False, one
    # A layer without its lights is called out.
    tool("view_layers", collections=[{"name": "lights", "objects": ["Warm", "Cool"]}])
    r = tool("view_layers", layers=[{"name": "dark", "include": ["fg"]}])
    assert any("dark" in w for w in r["warnings"]), r
    # Refusals change nothing.
    before = tool("view_layers")
    for bad in ({"layers": [{"name": "x", "include": ["nope"]}]}, {"layers": [{"name": "x", "material_override": "nope"}]},
                {"remove": ["nope"]}, {"collections": [{"name": "c", "objects": ["nope"]}]}, {"light_groups": [{"name": "g", "lights": ["Hero"]}]},
                {"remove": [x["name"] for x in before["layers"]]}, {"layers": [{"name": "x", "include": ["fg"], "holdout": ["bg"]}]}):
        tool("view_layers", ok=False, **bad)
        assert tool("view_layers") == before, bad
    tool("layers_render", ok=False, output="exr/x.exr", layers=["nope"])


def group_color():
    tool("reset_scene")
    witness("ramp", path=at("ramp.exr"))
    info = tool("color_info", find="ACES")
    assert "ACES 2.0" in info["displays"]["sRGB"] and "ACEScg" in info["color_spaces"] and info["working_space"] == "Linear Rec.709", info
    # Known answers: the ACES matrices from the published primaries, not from OpenColorIO.
    for space in ("ACEScg", "ACES2065-1"):
        r = tool("image_convert", path="ramp.exr", output=f"conv/{space}.exr", to_space=space)
        assert r["from"] == "Linear Rec.709" and r["to"] == space, r
        assert witness("aces", path=at("ramp.exr"), to=[at(f"conv/{space}.exr"), space])["relative"] < 0.002
    tool("image_convert", path="conv/ACEScg.exr", output="conv/back.exr", to_space="Linear Rec.709", depth="float")
    assert witness("diff", a=at("ramp.exr"), b=at("conv/back.exr"))["max"] < 0.01
    # A view baked into an image is what Blender itself writes.
    for i, (view, look) in enumerate((("AgX", "AgX - Punchy"), ("ACES 2.0", "None"), ("Filmic", "None"))):
        tool("image_convert", path="ramp.exr", output=f"view/{i}.tif", view=view, look=look, display="sRGB")
        witness("show", image=at("ramp.exr"), out=at(f"view/b{i}.tif"), display="sRGB", view=view, look=look, space="Linear Rec.709")
        assert witness("diff", a=at(f"view/{i}.tif"), b=at(f"view/b{i}.tif"))["max"] < 0.001, view
    # 10-bit DPX in a log space, for a grading suite. 18% gray in LogC3 is code 0.391.
    r = tool("image_convert", path="ramp.exr", output="conv/log.dpx", to_space="ARRI LogC3 (EI800)")
    d = witness("pixels", path=at("conv/log.dpx"))
    assert d["bits"] == 10 and abs(d["values"][0][1] - 0.391) < 0.002, d

    # A CDL is plain arithmetic, a soft edge keeps its color, and ordinary pictures are taken as sRGB.
    tool("image_convert", path="ramp.exr", output="conv/cdl.exr", to_space="Linear Rec.709", depth="float",
         cdl={"slope": [2, 1, 0.5], "offset": [0.1, 0, 0], "power": [1, 2, 1]})
    a, b = (witness("pixels", path=at(x))["values"] for x in ("ramp.exr", "conv/cdl.exr"))
    want = [[2 * r + 0.1, g * g, b / 2] for r, g, b in a]
    assert max(abs(x - y) / max(1, y) for p, q in zip(b, want) for x, y in zip(p, q)) < 1e-3
    witness("veil", path=at("veil.exr"))
    r = tool("image_convert", path="veil.exr", output="conv/veil.exr", view="AgX", depth="float")
    assert "assumed" in r["from_because"], r
    v = [p[0] / p[3] for p in witness("pixels", path=at("conv/veil.exr"))["values"]]
    assert max(v) - min(v) < 1e-4, v
    tool("image_convert", path="ramp.exr", output="conv/s.png", view="Standard")
    r = tool("image_convert", path="conv/s.png", output="conv/s.exr", to_space="Linear Rec.709")
    gray = witness("pixels", path=at("conv/s.exr"))["values"][0]
    assert r["from"] == "sRGB" and abs(gray[1] - 0.18) < 1e-3, (r, gray)
    tool("image_convert", path="ramp.exr", output="conv/s.jpg", view="AgX")
    assert "from_space" in tool("image_convert", ok=False, path="conv/log.dpx", output="conv/x.exr", to_space="ACEScg")

    # A LUT of the scene's look: a reader that is not OpenColorIO gets the picture Blender writes.
    tool("color_manage", view="AgX", look="AgX - Punchy", exposure=0.5)
    r = tool("lut_export", output="lut/show.cube", input_space="ACEScct", size=65)
    assert r["mean_8bit"] < 0.3 and r["p99_8bit"] < 2.5 and r["worst_8bit"] < 8 and r["checked_against"] == "Blender", r
    tool("image_convert", path="ramp.exr", output="lut/in.exr", to_space="ACEScct", depth="float")
    tool("image_convert", path="lut/in.exr", from_space="ACEScct", output="lut/out.exr", lut="lut/show.cube", to_space="ACEScct", depth="float")
    c = witness("cube", path=at("lut/in.exr"), lut=at("lut/show.cube"), to=at("lut/out.exr"))
    assert c["size"] == 65 and c["rows"] == 65 ** 3 and c["mean"] < 0.002, c

    # A LUT written again under the same name is read again, and a view it cannot follow is called out.
    tool("lut_export", output="lut/show.cube", input_space="ACEScct", size=33, view="ACES 2.0", scene_exposure=False)
    tool("image_convert", path="lut/in.exr", from_space="ACEScct", output="lut/out2.exr", lut="lut/show.cube", to_space="ACEScct", depth="float")
    assert witness("cube", path=at("lut/in.exr"), lut=at("lut/show.cube"), to=at("lut/out2.exr"))["mean"] < 0.004
    assert "warning" in tool("lut_export", output="lut/std.cube", size=17, view="Standard", scene_exposure=False)
    tool("lut_export", ok=False, output="lut/x.cube", input_space="ACEScg")
    r = tool("color_manage", white_balance={"temperature": 5000, "tint": 0})
    assert r["white_balance"] == {"temperature": 5000, "tint": 0}, r
    assert "white balance" in tool("lut_export", ok=False, output="lut/x.cube")
    assert tool("color_manage", white_balance=False)["white_balance"] is False and not os.path.exists(at("lut/x.cube"))

    # A studio color folder: their LUT as a view, a CDL grade as a look, opened in another Blender.
    witness("cube_file", path=at("client.cube"), size=17, gain=[1.0, 0.8, 0.5])
    tool("add_primitive", kind="cube", name="Here", size=1)
    tool("color_manage", view="AgX", look="None", exposure=0)
    r = tool("color_config", folder="show_color", name="Show", save_scene="shot.blend", grades=[
        {"name": "Client Film", "kind": "view", "lut": "client.cube", "space": "ACEScct"},
        {"name": "Day Grade", "kind": "look", "space": "ACEScct", "cdl": {"slope": [1.1, 1, 0.9], "offset": [0.01, 0, 0], "power": [1, 1, 1], "saturation": 0.9}}])
    assert r["views"] == ["Client Film"] and r["looks"] == ["Day Grade"] and r["valid"] is True, r
    s = witness("studio", blend=at("show_color/shot.blend"), image=at("ramp.exr"), out=at("show_color/seen.tif"), view="Client Film", look="None")
    assert s == {"source": "PROJECT", "failed": False, "missing": False, "objects": ["Here"]}, s
    tool("image_convert", path="ramp.exr", output="lut/cct.exr", to_space="ACEScct", depth="float")
    c = witness("cube", path=at("lut/cct.exr"), lut=at("client.cube"), to=at("show_color/seen.tif"))
    assert c["max"] < 0.002, c
    # The folder can be moved: a colleague's copy opens the same way.
    shutil.copytree(at("show_color"), at("elsewhere/show"))
    s = witness("studio", blend=at("elsewhere/show/shot.blend"), image=at("ramp.exr"), out=at("elsewhere/seen.tif"), view="Client Film", look="Day Grade")
    assert s["source"] == "PROJECT" and not s["missing"], s
    # The same folder used by our own tools.
    tool("image_convert", path="ramp.exr", output="lut/ours.tif", config="show_color/ocio/config.ocio", view="Client Film", display="sRGB")
    assert witness("diff", a=at("lut/ours.tif"), b=at("show_color/seen.tif"))["max"] < 0.001
    tool("image_convert", path="ramp.exr", output="lut/look.tif", config="show_color/ocio/config.ocio", view="AgX", look="Day Grade")
    tool("image_convert", path="ramp.exr", output="lut/nolook.tif", config="show_color/ocio/config.ocio", view="AgX")
    assert witness("diff", a=at("lut/look.tif"), b=at("lut/nolook.tif"))["max"] > 0.02

    # Working in ACEScg keeps the picture.
    tool("reset_scene")
    tool("add_primitive", kind="plane", name="Card", size=4)
    tool("set_material", name="Card", base_color=[0.6, 0.2, 0.1, 1], roughness=1)
    tool("add_light", kind="sun", name="Sun", energy=3)  # white light: colored light mixes a little differently in a wider space
    tool("set_camera", location=[0, 0, 5], target=[0, 0, 0])
    shot = dict(engine="cycles", samples=4, width=32, height=32, color_space="Linear Rec.709")
    tool("layers_render", output="ws/a.exr", **shot)
    r = tool("color_manage", working_space="ACEScg")
    assert r["working_space"] == "ACEScg", r
    tool("layers_render", output="ws/b.exr", **shot)
    a, b = (witness("exr", path=at(f"ws/{x}.exr"))["means"] for x in "ab")
    for ch in "RGB":
        assert abs(a[f"ViewLayer.Combined.{ch}"] / b[f"ViewLayer.Combined.{ch}"] - 1) < 0.01, (ch, a, b)
    # The file is converted to the space it names, not just labelled.
    tool("layers_render", output="ws/ap1.exr", **{**shot, "color_space": "ACEScg", "full_float": True})
    tool("layers_render", output="ws/709.exr", **{**shot, "full_float": True})
    assert witness("aces", path=at("ws/709.exr"), to=[at("ws/ap1.exr"), "ACEScg"])["relative"] < 0.002
    # The maths follows the working space.
    r = tool("lut_export", output="lut/acescg.cube", input_space="ACEScct", size=33)
    assert r["mean_8bit"] < 0.8 and r["p99_8bit"] < 8, r
    # Refusals.
    tool("color_manage", ok=False, view="Nope")
    before = tool("color_info")["now"]
    tool("color_manage", ok=False, view="Standard", look="AgX - Punchy")
    tool("color_manage", ok=False, exposure=1, display="Nope")
    assert tool("color_info")["now"] == before
    tool("image_convert", ok=False, path="ramp.exr", output="x.exr", to_space="Nope")
    tool("image_convert", ok=False, path="ramp.exr", output="x.exr")
    tool("image_convert", ok=False, path="ramp.exr", output="ramp.exr", to_space="ACEScg")
    assert not os.path.exists(at("x.exr"))
    os.makedirs(at("evil"), exist_ok=True)
    text = open(at("show_color/ocio/config.ocio")).read()
    for i, bad in enumerate(("search_path: /etc", "search_path: ../..", "search_path: $HOME", "search_path: luts")):
        open(at(f"evil/{i}.ocio"), "w").write(re.sub(r"search_path:.*\n(  - .*\n)*", bad + "\n", text))
        e = tool("image_convert", ok=False, path="ramp.exr", output="x.tif", config=f"evil/{i}.ocio", view="AgX")
        assert ("could not be located" if i == 3 else "outside the workspace") in e and top not in e, (bad, e)

    # Sequences keep their numbers.
    for f in (8, 9, 10):
        shutil.copy(at("ramp.exr"), at(f"seq_{f:04d}.exr"))
    r = tool("image_convert", path="seq_0008.exr", output="dailies/s_0001.png", sequence=True, view="AgX", depth="8")
    assert r["written"] == 3 and sorted(os.listdir(at("dailies"))) == ["s_0008.png", "s_0009.png", "s_0010.png"], r


def group_delivery():
    moving_scene()
    tool("usd_export", output="usd/shot.usda", animation=True)
    tool("usd_compose", output="usd/top.usda", sublayers=["usd/shot.usda"])
    tool("alembic_export", output="abc/box.abc", objects=["Box"])
    tool("layers_render", output="exr/f.exr", frames=[1, 2], engine="cycles", samples=1, width=32, height=18, color_space="ACEScg")
    tool("lut_export", output="lut/show.cube", size=17)
    r = tool("delivery_pack", name="S01_to_comp", files=["usd/top.usda", "abc/box.abc", "exr", "lut/show.cube"], notes="First pass for comp.")
    assert r["folder"] == "deliveries/S01_to_comp/v001" and r["added"][0] == "usd/shot.usda", r
    assert all(x.startswith("usd/textures/") for x in r["added"][1:]), r  # the world's picture comes along
    d = json.load(open(at(r["folder"] + "/delivery.json")))
    assert d["schema"] == "bgmcp.delivery/1" and d["scene"]["fps"] == 25 and d["scene"]["frames"] == [1, 11], d
    by = {f["path"]: f for f in d["files"]}
    assert by["usd/top.usda"]["facts"]["up_axis"] == "Y" and by["exr/f_0001.exr"]["facts"]["color_space"] == "lin_ap1_scene", d["files"]
    readme = open(at(r["folder"] + "/README.txt")).read()
    assert "First pass for comp." in readme and "25" in readme and "ACEScg" in readme and top not in json.dumps(d) + readme, readme
    # The copy opens on its own, away from the workspace it came from.
    away = os.path.join(top, "away")
    shutil.copytree(at(r["folder"]), away)
    assert len(witness("usd", path=os.path.join(away, "usd/top.usda"), frames=[1])["meshes"]) == 2
    assert tool("delivery_check", folder=r["folder"])["verdict"] == "pass"
    # Versions are never replaced, and damage is found.
    r2 = tool("delivery_pack", name="S01_to_comp", files=["abc/box.abc"])
    assert r2["folder"].endswith("v002"), r2
    with open(at(r["folder"] + "/abc/box.abc"), "ab") as f:
        f.write(b"x")
    os.remove(at(r["folder"] + "/lut/show.cube"))
    open(at(r["folder"] + "/extra.txt"), "w").write("?")
    c = tool("delivery_check", folder=r["folder"])
    assert c["verdict"] == "fail" and (c["changed"], c["missing"], c["extra"]) == (["abc/box.abc"], ["lut/show.cube"], ["extra.txt"]), c
    tool("delivery_pack", ok=False, name="S01_to_comp", files=["nope.abc"])
    tool("delivery_pack", ok=False, name="S01_to_comp", files=["../secret"])
    tool("delivery_pack", ok=False, name="S01_to_comp", files=[".bgmcp"])
    open(at("broken.usda"), "w").write('#usda 1.0\ndef Xform "a" (references = @./gone.usda@) {}\n')
    assert "gone.usda" in tool("delivery_pack", ok=False, name="S01_to_comp", files=["broken.usda"])
    assert sorted(os.listdir(at("deliveries/S01_to_comp"))) == ["v001", "v002"]
    tool("delivery_check", ok=False, folder="usd")
    m = json.load(open(at(r2["folder"] + "/delivery.json")))
    m["files"][0]["path"] = "../../../truth.blend"
    json.dump(m, open(at(r2["folder"] + "/delivery.json"), "w"))
    assert "not allowed" in tool("delivery_check", ok=False, folder=r2["folder"])


groups = sys.argv[3:] or ["usd", "layout", "alembic", "odd", "layers", "color", "delivery"]
for g in groups:
    start(g)
    globals()["group_" + g]()
    p.stdin.close()
    p.wait(timeout=60)
    print(f"{g}: passed")
print("interchange: all checks passed")
