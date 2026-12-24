"""Adds every building block Blender has, one by one, through the server, and
records which ones an AI model can really use: modifiers, constraints, nodes,
strips, strip modifiers and object types.

    BLENDER_PATH=... python3 tests/blender_parts.py target/debug/blender-gpu-mcp

The lists come from Blender itself (coverage/blender.json). What was refused is
written to coverage/parts.json with Blender's or the tool's own reason.
Standard library only.
"""
# proof: {exe}
import json, subprocess, sys, tempfile, wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HAS = json.loads((ROOT / "coverage" / "blender.json").read_text())
ws = Path(tempfile.mkdtemp(prefix="bgmcp-parts-"))
p = subprocess.Popen([sys.argv[1], "serve", "--workspace", str(ws), "--toolsets", "all"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
n = 0


def call(name, /, **args):
    global n
    n += 1
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": "tools/call", "params": {"name": name, "arguments": args}}) + "\n")
    p.stdin.flush()
    while True:
        m = json.loads(p.stdout.readline())
        if m.get("id") == n:
            break
    text = m["result"]["content"][0]["text"]
    assert "Blender restarted" not in text and "Blender closed" not in text, f"{name} {args}: {text[:300]}"
    return not m["result"]["isError"], text


def must(name, /, **args):
    ok, text = call(name, **args)
    assert ok, f"{name} {args}: {text}"
    return json.loads(text) if text.startswith("{") else text


def first(tries):
    """Empty when one of the calls works, else the last reason."""
    for name, args in tries:
        ok, text = call(name, **args)
        if ok:
            return ""
    return text.split("\n")[0][:160]


refused = {}

# Something of each kind to add things to.
must("reset_scene")
must("add_primitive", kind="cube", name="Mesh")
must("curve_new", name="Curve", points=[[0, 0, 0], [1, 0, 0], [2, 1, 0]])
must("gp_new", name="Drawing")
must("run_op", op="object.volume_add")
must("armature_new", name="Rig", bones=[{"name": "A", "head": [0, 0, 0], "tail": [0, 0, 1]}])
VOLUME = next(o["name"] for o in must("list_objects")["objects"] if o["type"] == "VOLUME")

for kind in HAS["modifiers"]:
    tries = [("modifier", {"object": o, "type": kind, "name": kind}) for o in ("Mesh", "Drawing", "Curve", VOLUME)]
    if kind == "PARTICLE_SYSTEM":
        tries.insert(0, ("particles", {"emitter": "Mesh", "count": 10}))
    refused.setdefault("modifiers", {})[kind] = first(tries)
for kind in HAS["constraints"]:
    refused.setdefault("constraints", {})[kind] = first([("constraint", {"object": "Mesh", "type": kind}), ("constraint", {"object": "Rig", "bone": "A", "type": kind})])

must("node_graph", tree="materials/M", create=True)
for group, tree, create in (("shader_nodes", "node_groups/S", "shader"), ("compositor_nodes", "node_groups/C", "compositor"),
                            ("geometry_nodes", "node_groups/G", "geometry"), ("texture_nodes", "node_groups/T", "texture")):
    for node in HAS[group]:
        refused.setdefault(group, {})[node] = first([("node_graph", {"tree": tree, "create": create, "clear": True, "nodes": [{"name": "n", "type": node}]})])

for kind in HAS["objects"]:
    name = f"New {kind}"
    refused.setdefault("objects", {})[kind] = first({
        "MESH": [("add_primitive", {"kind": "cube", "name": name})],
        "CURVE": [("curve_new", {"name": name, "points": [[0, 0, 0], [1, 0, 0]]})],
        "SURFACE": [("run_op", {"op": "surface.primitive_nurbs_surface_sphere_add"})],
        "META": [("run_op", {"op": "object.metaball_add"})],
        "FONT": [("text_new", {"name": name, "text": "A"})],
        "CURVES": [("run_op", {"op": "object.curves_random_add"}), ("run_op", {"op": "object.curves_empty_hair_add", "objects": ["Mesh"]})],
        "POINTCLOUD": [("run_op", {"op": "object.pointcloud_random_add"})],
        "VOLUME": [("run_op", {"op": "object.volume_add"})],
        "GREASEPENCIL": [("gp_new", {"name": name})],
        "ARMATURE": [("armature_new", {"name": name, "bones": [{"name": "A", "head": [0, 0, 0], "tail": [0, 0, 1]}]})],
        "LATTICE": [("run_op", {"op": "object.add", "props": {"type": "LATTICE"}})],
        "EMPTY": [("run_op", {"op": "object.empty_add"})],
        "LIGHT": [("add_light", {"kind": "area", "name": name})],
        "LIGHT_PROBE": [("run_op", {"op": "object.lightprobe_add", "props": {"type": "SPHERE"}})],
        "CAMERA": [("run_op", {"op": "object.camera_add"})],
        "SPEAKER": [("run_op", {"op": "object.speaker_add"})],
    }[kind])
made = {o["type"] for o in must("list_objects", limit=200)["objects"]}
for kind, why in refused["objects"].items():
    assert why or kind in made, f"{kind}: the tool said yes, but Blender has none"

# Strips. Pictures and sound to put in them first.
must("reset_scene")
must("set_camera", location=[0, -5, 0], target=[0, 0, 0])
must("set_timeline", frame_start=1, frame_end=8)
must("render_animation", frames="f/a_", format="png", engine="workbench", width=64, height=64)
must("render_animation", video="m.mp4", engine="workbench", width=64, height=64)
with wave.open(str(ws / "s.wav"), "wb") as w:
    w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\1" * 4000)
must("clip_load", path="f/a_0001.png", name="Clip")
must("mask", name="Mask", shapes=[{"kind": "circle", "radius": 0.2}])
must("scene_use", name="Edit", create=True)
SOURCES = {"IMAGE": {"kind": "image", "path": "f/a_0001.png"}, "MOVIE": {"kind": "movie", "path": "m.mp4"}, "SOUND": {"kind": "sound", "path": "s.wav"},
           "SCENE": {"kind": "scene", "scene": "Scene"}, "MOVIECLIP": {"kind": "clip", "clip": "Clip"}, "MASK": {"kind": "mask", "mask": "Mask"},
           "COLOR": {"kind": "color", "color": [1, 0, 0]}, "TEXT": {"kind": "text", "text": "Hi"}, "ADJUSTMENT": {"kind": "adjustment"}}
TRANSITIONS = {"CROSS": "cross", "GAMMA_CROSS": "gamma_cross", "WIPE": "wipe"}
ALONE = {"MULTICAM": 0, "GLOW": 1, "GAUSSIAN_BLUR": 1, "SPEED": 1}
for i, (kind, args) in enumerate(SOURCES.items()):
    length = {"length": 8} if kind in ("COLOR", "TEXT", "ADJUSTMENT") else {}
    refused.setdefault("strips", {})[kind] = first([("strip_add", {"name": kind, "channel": i + 1, "start": 1, **length, **args})])
for kind in HAS["strips"]:
    if kind in SOURCES:
        continue
    a, b = f"{kind} a", f"{kind} b"
    must("scene_use", name=f"Edit {kind}", create=True)
    must("strip_add", kind="color", name=a, channel=1, start=1, length=8, color=[1, 0, 0])
    must("strip_add", kind="color", name=b, channel=2, start=1, length=8, color=[0, 0, 1])
    if kind in TRANSITIONS:
        refused["strips"][kind] = first([("transition", {"from": a, "to": b, "kind": TRANSITIONS[kind], "length": 4})])
    else:
        word = {"GAUSSIAN_BLUR": "blur", "COLORMIX": "color_mix"}.get(kind, kind.lower())
        refused["strips"][kind] = first([("strip_add", {"name": kind, "kind": word, "channel": 3, "start": 1, "length": 8, "inputs": [a, b][:ALONE.get(kind, 2)]})])
    types = {s["type"].upper() for s in must("vse_info")["strips"]}
    if not refused["strips"][kind] and kind not in types:
        refused["strips"][kind] = f"the tool said yes, but the edit only has {sorted(types)}"
must("scene_use", name="Edit")
for kind in HAS["strip_modifiers"]:
    sound = kind in ("SOUND_EQUALIZER", "PITCH", "ECHO")
    strip = "SOUND" if sound else "COLOR"
    refused.setdefault("strip_modifiers", {})[kind] = first([("strip_edit", {"name": strip, "modifiers": [{"type": kind.lower()}]})])

p.stdin.close()
p.wait(30)
out = {k: {"of": len(v), "usable": sum(not why for why in v.values()), "refused": {name: why for name, why in v.items() if why}} for k, v in refused.items()}
(ROOT / "coverage" / "parts.json").write_text(json.dumps(out, indent=1) + "\n")
for k, v in out.items():
    print(f"{k}: {v['usable']} of {v['of']}")
