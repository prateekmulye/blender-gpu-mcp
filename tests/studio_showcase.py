"""Prove the bgmcp plugin's film and game recipes with real tool calls over MCP stdio.

    BLENDER_PATH=... python3 tests/studio_showcase.py target/release/blender-gpu-mcp WORKSPACE

Runs the same steps the skills teach (film-pipeline, cinematography, lighting-and-color,
environment-and-sets, characters-and-consistency, ai-video-handoff, game-level-design) and
writes everything under WORKSPACE/studio/. STUDIO_DRAFT=1 renders small and fast.
STUDIO_ONLY=film,level runs a subset. Standard library only.
"""
import json, os, subprocess, sys, time

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
out = os.path.join(ws, "studio")
os.makedirs(out, exist_ok=True)
log = open(os.path.join(out, "calls.jsonl"), "w")
p = subprocess.Popen([exe, "serve", "--workspace", ws], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
DRAFT = os.environ.get("STUDIO_DRAFT") == "1"
QUICK = os.environ.get("STUDIO_QUICK") == "1"  # look-dev loop: one small frame per shot
ONLY = set(filter(None, os.environ.get("STUDIO_ONLY", "").split(",")))
seq = 0
part = "setup"


def rpc(method, params=None, notify=False):
    global seq
    msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if not notify:
        seq += 1
        msg["id"] = seq
    p.stdin.write(json.dumps(msg) + "\n")
    p.stdin.flush()
    if notify:
        return None
    while True:
        m = json.loads(p.stdout.readline())
        if "id" in m:
            return m


def tool(tool_name, **args):
    name = tool_name
    t = time.time()
    r = rpc("tools/call", {"name": name, "arguments": args})["result"]
    text = r["content"][0]["text"]
    log.write(json.dumps({"part": part, "tool": name, "s": round(time.time() - t, 2), "error": r["isError"]}) + "\n")
    log.flush()
    if r["isError"]:
        raise SystemExit(f"[{part}] {name} failed: {text[:500]}")
    print(f"{part:9} {name:18} {round(time.time() - t, 1):6}s {text.splitlines()[0][:110]}")
    return json.loads(text) if text.startswith("{") else text


def batch(steps):
    return tool("batch", steps=[{"tool": t, "args": a} for t, a in steps])


def size(w, h):
    return (w // 2, h // 2) if DRAFT else (w, h)


rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "studio", "version": "0"}})
rpc("notifications/initialized", notify=True)
tool("toolsets", enable=["modeling", "sculpt", "animation", "render", "vfx", "video", "advanced"])

# The shot list a director writes (skills/film-pipeline/shotlist.md format), 24 fps, 2.39:1.
SHOTLIST = {
    "title": "The Last Kite", "logline": "An old kite-maker on a windswept hill flies his last kite at sunset.",
    "fps": 24, "aspect": "2.39:1",
    "shots": [
        {"name": "S01 Establish", "size": "EWS", "lens_mm": 24, "length": 72, "location": [-14, -22, 3.2], "target": [0, 0, 2.0],
         "move": {"kind": "push", "to": [-12.5, -19.5, 3.0]}, "shift": [0, 0.07], "caption": "A lone house on the hill. Sunset."},
        {"name": "S02 Keeper", "size": "MS", "lens_mm": 50, "length": 48, "location": [2.3, -4.3, 1.5], "target": [0.6, -1.0, 1.4], "shift": [0.15, 0],
         "caption": "The keeper ties the last knot."},
        {"name": "S03 Eyes", "size": "CU", "lens_mm": 85, "length": 48, "location": [1.7, -3.35, 1.7], "target": [0.6, -1.0, 1.62],
         "move": {"kind": "push", "to": [1.57, -3.08, 1.69]}, "shift": [-0.15, -0.04], "caption": "He looks up. Wind."},
        {"name": "S04 Release", "size": "WS", "lens_mm": 18, "length": 72, "location": [-1.3, -5.4, 0.45], "target": [0.9, 0.2, 3.2],
         "move": {"kind": "crane", "to": [-1.1, -5.2, 1.1]}, "shift": [0.08, -0.06], "caption": "Low angle. The kite climbs into the sun."},
    ],
}


def film():
    global part
    part = "set"
    W, H = size(1920, 800)  # 2.4:1 scope, even sizes for H.264
    tool("reset_scene")
    tool("set_props", target="scene/render", props={"resolution_x": W, "resolution_y": H, "fps": 24})
    # Environment: hero hill, mid ground house, background ridge (three depth layers).
    batch([
        ("add_primitive", {"kind": "plane", "name": "Hill", "size": 80}),
        ("mesh_edit", {"object": "Hill", "steps": [{"op": "select", "by": "all"}, {"op": "subdivide", "cuts": 32}, {"op": "subdivide", "cuts": 1}]}),
        ("sculpt_detail", {"name": "Hill", "texture": "clouds", "scale": 9, "strength": 2.2}),
        ("shade", {"name": "Hill", "mode": "smooth"}),
        ("set_material", {"name": "Hill", "base_color": [0.16, 0.22, 0.07, 1], "roughness": 0.9}),
        ("add_primitive", {"kind": "plane", "name": "Ridge", "size": 160, "location": [0, 70, -2]}),
        ("mesh_edit", {"object": "Ridge", "steps": [{"op": "select", "by": "all"}, {"op": "subdivide", "cuts": 32}]}),
        ("sculpt_detail", {"name": "Ridge", "texture": "clouds", "scale": 22, "strength": 9}),
        ("shade", {"name": "Ridge", "mode": "smooth"}),
        ("set_material", {"name": "Ridge", "base_color": [0.12, 0.13, 0.16, 1], "roughness": 1}),
        ("add_primitive", {"kind": "cube", "name": "House", "size": 3, "location": [6, 6, 1.6], "scale": [1.3, 1, 0.8]}),
        ("mesh_edit", {"object": "House", "steps": [
            {"op": "select", "by": "normal", "direction": [0, 0, 1], "angle_deg": 5},
            {"op": "extrude", "distance": 1.2}, {"op": "merge", "at": "collapse"}]}),
        ("set_material", {"name": "House", "base_color": [0.55, 0.48, 0.4, 1], "roughness": 0.8}),
        ("add_primitive", {"kind": "cube", "name": "Window", "size": 0.5, "location": [4.98, 4.5, 1.7], "scale": [0.06, 1, 1.2]}),
        ("set_material", {"name": "Window", "base_color": [1, 0.7, 0.35, 1], "emission_color": [1, 0.62, 0.28, 1], "emission_strength": 6}),
        ("add_primitive", {"kind": "ico_sphere", "name": "Rock", "size": 0.35, "location": [0, 0, -50]}),
        ("set_material", {"name": "Rock", "base_color": [0.3, 0.29, 0.27, 1], "roughness": 0.85}),
    ])
    # Scatter rocks on the hill and freeze them so they export and render the same everywhere.
    tool("particles", emitter="Hill", kind="hair", count=140, hair_length=0.6, size=1.0, size_random=0.6, render="object", instance="Rock", name="Rocks")
    tool("particles_to_objects", emitter="Hill", collection="Rocks", max=140)
    tool("particles", emitter="Hill", name="Rocks", remove=True)

    part = "character"
    # Character blockout: proportions first (1.75 m, head about 1/7.5 of height), one readable silhouette.
    batch([
        ("add_primitive", {"kind": "cylinder", "name": "Keeper Body", "size": 1, "segments": 48, "location": [0.6, -1, 0.75], "scale": [0.42, 0.3, 1.5]}),
        ("set_material", {"name": "Keeper Body", "material": "Coat", "base_color": [0.32, 0.06, 0.04, 1], "roughness": 0.7}),
        ("add_primitive", {"kind": "uv_sphere", "name": "Keeper Head", "size": 0.24, "segments": 48, "location": [0.6, -1, 1.62]}),
        ("shade", {"name": "Keeper Head", "mode": "smooth"}),
        ("set_material", {"name": "Keeper Head", "material": "Skin", "base_color": [0.62, 0.42, 0.32, 1], "roughness": 0.5, "sheen": 0.3}),
        ("add_primitive", {"kind": "cone", "name": "Keeper Hat", "size": 0.4, "segments": 48, "location": [0.6, -1, 1.76], "scale": [1, 1, 0.3]}),
        ("set_material", {"name": "Keeper Hat", "material": "Felt", "base_color": [0.08, 0.07, 0.06, 1], "roughness": 0.9}),
        ("add_primitive", {"kind": "plane", "name": "Kite", "size": 1.3, "location": [1.0, 0.5, 4.5], "rotation_deg": [70, 0, 45]}),
        ("set_material", {"name": "Kite", "base_color": [0.9, 0.12, 0.08, 1], "roughness": 0.6, "emission_color": [1, 0.2, 0.1, 1], "emission_strength": 0.4}),
        ("curve_new", {"name": "Kite String", "points": [[0.78, -0.95, 1.1], [0.9, -0.2, 2.6], [1.0, 0.5, 4.5]], "bevel_depth": 0.004}),
    ])
    tool("animate", target="objects/Kite", prop="location", keys=[[1, [1.0, 0.5, 2.2]], [72, [1.0, 0.5, 2.6]], [192, [1.2, 2.0, 4.6]], [240, [1.4, 3.0, 6.0]]], easing="EASE_IN_OUT")

    part = "light"
    # Golden hour: low warm sun behind the subject (rim), cool sky fill, haze for depth, filmic contrast.
    tool("world_sky", kind="sky", sun_elevation_deg=4, rotation_deg=180, dust=3, strength=0.05)
    tool("add_light", kind="sun", name="Sun", energy=5, color=[1, 0.55, 0.28], rotation_deg=[-82, 0, -25])
    tool("add_light", kind="area", name="Sky Fill", energy=40, color=[0.6, 0.72, 1], location=[3, -6, 3], rotation_deg=[60, 0, 25])
    # Atmospheric perspective: a fog box with a volume material (a world volume renders black in EEVEE).
    tool("add_primitive", kind="cube", name="Fog", size=1, location=[0, 30, 12], scale=[160, 160, 40])
    tool("node_graph", tree="materials/Fog", create=True, clear=True,
         nodes=[{"name": "Volume", "type": "ShaderNodeVolumePrincipled", "inputs": {"Density": 0.005, "Color": [1, 0.85, 0.7, 1]}},
                {"name": "Out", "type": "ShaderNodeOutputMaterial"}],
         links=[{"from": ["Volume", "Volume"], "to": ["Out", "Volume"]}])
    tool("set_props", target="objects/Fog", props={"active_material": {"ref": "materials/Fog"}})
    tool("render_settings", contrast="medium_high")
    tool("compositor", effects=[{"effect": "glare", "type": "bloom", "threshold": 0.8, "strength": 0.25},
                                {"effect": "color_balance", "lift": [0.98, 1.0, 1.05], "gain": [1.06, 1.0, 0.92]},
                                {"effect": "vignette", "strength": 0.25, "size": 1.4, "softness": 1}])

    part = "sheet"
    # Character turnaround: after the lights (so it matches the film), before the shot cameras exist (set_camera moves
    # the scene camera). Hide the set and add a soft front key so the sheet reads as a clean model reference.
    SET = ["Hill", "Ridge", "House", "Window", "Kite", "Kite String", "Fog"]
    if not QUICK:
        tool("batch", steps=[{"tool": "set_props", "args": {"target": f"objects/{n}", "props": {"hide_render": True}}} for n in SET]
             + [{"tool": "set_props", "args": {"target": "collections/Rocks", "props": {"hide_render": True}}}])
        tool("add_light", kind="area", name="Sheet Key", energy=150, location=[2.5, -5.5, 3], rotation_deg=[60, 0, 25])
    for ang, loc in () if QUICK else (("front", [0.6, -5.0, 1.2]), ("three_quarter", [3.4, -3.8, 1.2]), ("side", [4.6, -1.0, 1.2]), ("back", [0.6, 3.0, 1.2])):
        tool("set_camera", location=loc, target=[0.6, -1, 1.0], lens_mm=60)
        tool("render", output=f"studio/frames/keeper_{ang}.png", engine="eevee", samples=16, width=640, height=900, transparent=True)
    if not QUICK:
        tool("batch", steps=[{"tool": "set_props", "args": {"target": f"objects/{n}", "props": {"hide_render": False}}} for n in SET]
             + [{"tool": "set_props", "args": {"target": "collections/Rocks", "props": {"hide_render": False}}},
                {"tool": "set_props", "args": {"target": "objects/Sheet Key", "props": {"hide_render": True}}}])

    part = "previs"
    # storyboard copies the scene's size and fps into the animatic, so set them right before it.
    tool("set_props", target="scene/render", props={"resolution_x": W, "resolution_y": H, "fps": 24})
    sb = tool("storyboard", shots=[{k: s[k] for k in ("name", "length", "location", "target", "lens_mm", "caption")} for s in SHOTLIST["shots"]],
              animatic="Animatic", crossfade=0)
    for s, made in zip(SHOTLIST["shots"], sb["shots"]):
        cam, (f0, f1) = made["camera"], made["frames"]
        if "move" in s:  # push-in / crane: key the camera, keep it aimed with a Track To on the subject point
            tool("animate", target=f"objects/{cam}", prop="location", keys=[[f0, s["location"]], [f1, s["move"]["to"]]], easing="EASE_IN_OUT")
        aim = {"S01": "House", "S02": "Keeper Head", "S03": "Keeper Head", "S04": "Kite"}[s["name"][:3]]
        tool("constraint", object=cam, type="TRACK_TO", props={"target": {"ref": f"objects/{aim}"}, "track_axis": "TRACK_NEGATIVE_Z", "up_axis": "UP_Y"})
    for s, made in zip(SHOTLIST["shots"], sb["shots"]):  # Track To centres the subject; lens shift puts it on a third
        if "shift" in s:
            tool("camera_lens", camera=made["camera"], shift=s["shift"])
    tool("camera_lens", camera="S02 Keeper cam", dof={"focus_object": "Keeper Head", "fstop": 2.0})
    tool("camera_lens", camera="S03 Eyes cam", dof={"focus_object": "Keeper Head", "fstop": 1.8})

    part = "frames"
    # Hero frames: first and last frame of every shot, lit, plus a clay frame and depth/normal passes.
    os.makedirs(os.path.join(out, "frames"), exist_ok=True)
    for made in sb["shots"]:
        tag = made["shot"].split()[0]
        tool("set_props", target="scene", props={"camera": {"ref": f"objects/{made['camera']}"}})
        for which, fr in (("start", made["frames"][0]), ("end", made["frames"][1]))[: 1 if QUICK else 2]:
            tool("set_props", target="scene", props={"frame_current": fr})
            tool("render", output=f"studio/frames/{tag}_{which}.png", engine="eevee", samples=16 if DRAFT else 64, width=W, height=H,
                 look="agx", return_image=False)
        if QUICK:
            continue
        tool("render", output=f"studio/frames/{tag}_clay.png", engine="workbench", width=W // 2, height=H // 2)
        tool("render_passes", output=f"studio/frames/{tag}_passes.exr", passes=["mist", "normal"], engine="cycles",
             samples=4, width=W // 2, height=H // 2, mist_depth=120)

    if QUICK:
        return
    part = "animatic"
    tool("set_props", target="objects/Fog", props={"hide_render": True})  # Workbench draws a volume box as a solid wall
    tool("scene_use", name="Animatic")
    tool("vse_info")
    tool("render_animation", video="studio/animatic.mp4", engine="workbench", width=W // 2, height=H // 2,
         step=2 if DRAFT else 1)
    tool("scene_use", name="Scene")
    tool("set_props", target="objects/Fog", props={"hide_render": False})
    tool("save_blend", output="studio/the_last_kite_previs.blend")


def level():
    global part
    part = "level"
    tool("reset_scene")
    # Gray-box arena on a 1 m grid: player 1.8 m, doors 2.2 m, jumpable ledges 0.9 m, cover 1.2 m.
    steps = [("add_primitive", {"kind": "plane", "name": "Floor", "size": 32}),
             ("set_material", {"name": "Floor", "material": "Grid Floor", "base_color": [0.42, 0.42, 0.44, 1], "roughness": 0.9})]
    walls = [("Wall N", [0, 16, 2], [32, 0.5, 4]), ("Wall S", [0, -16, 2], [32, 0.5, 4]),
             ("Wall E", [16, 0, 2], [0.5, 32, 4]), ("Wall W", [-16, 0, 2], [0.5, 32, 4])]
    for n, loc, sc in walls:
        steps += [("add_primitive", {"kind": "cube", "name": n, "size": 1, "location": loc, "scale": sc}),
                  ("set_material", {"name": n, "material": "Gray Wall", "base_color": [0.6, 0.6, 0.62, 1]}) if n == "Wall N" else
                  ("set_props", {"target": f"objects/{n}", "props": {"active_material": {"ref": "materials/Gray Wall"}}})]
    covers = [(-6, -4), (6, 4), (-6, 6), (6, -6), (0, 0)]
    for i, (x, y) in enumerate(covers):
        steps += [("add_primitive", {"kind": "cube", "name": f"Cover {i}", "size": 1, "location": [x, y, 0.6], "scale": [2, 1, 1.2]}),
                  ("set_material", {"name": f"Cover {i}", "material": "Cover Orange", "base_color": [0.9, 0.45, 0.1, 1]}) if i == 0 else
                  ("set_props", {"target": f"objects/Cover {i}", "props": {"active_material": {"ref": "materials/Cover Orange"}}})]
    steps += [("add_primitive", {"kind": "cube", "name": "Platform", "size": 1, "location": [0, 11, 1.5], "scale": [10, 6, 3]}),
              ("set_props", {"target": "objects/Platform", "props": {"active_material": {"ref": "materials/Gray Wall"}}}),
              ("add_primitive", {"kind": "cube", "name": "Ramp", "size": 1, "location": [0, 5.5, 0.75], "scale": [4, 5, 1.5]}),
              ("mesh_edit", {"object": "Ramp", "steps": [{"op": "select", "by": "region", "min": [-3, 2.9, 1.4], "max": [3, 3.1, 1.6], "mode": "vert"},
                                                       {"op": "transform", "move": [0, 0, -1.5]}, {"op": "select", "by": "all"},
                                                       {"op": "merge", "distance": 0.001}]}),
              ("set_props", {"target": "objects/Ramp", "props": {"active_material": {"ref": "materials/Cover Orange"}}}),
              ("add_primitive", {"kind": "cylinder", "name": "Landmark", "size": 1.2, "location": [0, 11, 6], "scale": [1, 1, 3]}),
              ("set_material", {"name": "Landmark", "material": "Landmark Cyan", "base_color": [0.1, 0.8, 1, 1], "emission_color": [0.1, 0.8, 1, 1], "emission_strength": 3}),
              ("add_primitive", {"kind": "cylinder", "name": "Spawn A", "size": 1, "location": [-12, -12, 0.05], "scale": [1, 1, 0.05]}),
              ("set_material", {"name": "Spawn A", "material": "Spawn Green", "base_color": [0.2, 0.9, 0.3, 1]}),
              ("add_primitive", {"kind": "cylinder", "name": "Spawn B", "size": 1, "location": [12, -12, 0.05], "scale": [1, 1, 0.05]}),
              ("set_props", {"target": "objects/Spawn B", "props": {"active_material": {"ref": "materials/Spawn Green"}}}),
              ("add_primitive", {"kind": "cylinder", "name": "Player Scale", "size": 0.5, "location": [-12, -10, 0.9], "scale": [1, 1, 1.8]}),
              ("set_material", {"name": "Player Scale", "material": "Ref Magenta", "base_color": [1, 0.1, 0.8, 1]})]
    batch(steps)
    tool("mesh_info", object="Ramp")
    tool("light_rig", preset="outdoor", target="Floor", power=0.5)
    tool("world_sky", kind="gradient", top=[0.35, 0.5, 0.8], bottom=[0.8, 0.82, 0.85], strength=0.4)
    W, H = size(1280, 720)
    tool("set_camera", location=[0, 0, 60], target=[0, 0, 0], projection="orthographic", ortho_scale=36)
    tool("render", output="studio/level_topdown.png", engine="eevee", samples=8, width=H, height=H)
    tool("set_camera", location=[-20, -24, 14], target=[0, 2, 1], projection="perspective", lens_mm=28)
    tool("render", output="studio/level_overview.png", engine="eevee", samples=16, width=W, height=H)
    geo = ["Floor", "Platform", "Ramp", "Landmark"] + [w[0] for w in walls] + [f"Cover {i}" for i in range(len(covers))]
    tool("export_model", output="studio/arena.glb", objects=geo, budget="web", collider="trimesh")


try:
    if not ONLY or "film" in ONLY:
        film()
    if not ONLY or "level" in ONLY:
        level()
finally:
    p.stdin.close()
    p.wait(timeout=60)
print("studio showcase done:", out)
