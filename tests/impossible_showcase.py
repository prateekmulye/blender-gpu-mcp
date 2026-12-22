"""Render the impossible geometry clips in the README with real tool calls.

    BLENDER_PATH=... python3 tests/impossible_showcase.py target/release/blender-gpu-mcp WORKSPACE [CLIP ...]
Clips: orbit stairs mirror hyper eversion portal. SHOWCASE_DRAFT=1 renders small stills instead.
"""
import json
import os
import subprocess
import sys

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
DRAFT = os.environ.get("SHOWCASE_DRAFT") == "1"
p = subprocess.Popen([exe, "serve", "--no-resume", "--workspace", ws, "--toolsets", "core,impossible,animation,modeling,render,advanced"],
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
seq = 0


def rpc(method, params):
    global seq
    seq += 1
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": seq, "method": method, "params": params}) + "\n")
    p.stdin.flush()
    while True:
        m = json.loads(p.stdout.readline())
        if m.get("id") == seq:
            return m["result"]


def tool(tool_name, **args):
    r = rpc("tools/call", {"name": tool_name, "arguments": args})
    text = r["content"][0]["text"]
    if r["isError"]:
        raise SystemExit(f"{tool_name} failed: {text[:600]}")
    print(f"{tool_name:18} {text[:140]}", flush=True)
    return json.loads(text) if text.startswith("{") else text


def clip(name, end, engine="cycles", samples=16, width=480, height=480):
    if DRAFT:
        tool("render_animation", frames=f"impossible/{name}_", start=1, end=end, step=max(1, end // 5), engine=engine,
             samples=max(1, samples // 2), width=width // 2, height=height // 2)
    else:
        tool("render_animation", video=f"impossible/{name}.mp4", start=1, end=end, engine=engine, samples=samples,
             width=width, height=height)


def start(frames, bg=(0.035, 0.04, 0.06), look="standard"):
    tool("reset_scene")
    tool("set_timeline", frame_start=1, frame_end=frames, fps=24)
    tool("set_world", color=list(bg), strength=1)
    tool("render", output="impossible/look.png", engine="cycles", samples=1, width=32, height=32, look=look)  # the color view stays set for the clip


def orbit():
    """An impossible triangle that stays impossible while the camera moves around it, with a bead that never reaches an end."""
    n = 96
    start(n)
    tool("set_camera", location=[6, -6, 5.5], target=[0, 0, 0], lens_mm=88)
    # There and back in an arc, so the clip loops.
    for f, x, y, z in ((1, 7.5, -4.6, 4.6), (25, 6.2, -6.0, 5.6), (49, 4.6, -7.4, 6.2), (73, 6.2, -6.0, 5.6), (n, 7.48, -4.62, 4.62)):
        tool("keyframe", name="Camera", frame=f, location=[x, y, z])
    tool("add_primitive", kind="uv_sphere", name="Aim", size=0.01)
    tool("constraint", object="Camera", type="TRACK_TO", props={"target": {"ref": "objects/Aim"}, "track_axis": "TRACK_NEGATIVE_Z", "up_axis": "UP_Y"})
    tool("impossible_object", name="Triangle", kind="triangle", size=2.4, width=0.42, frames=[1, n])
    print(tool("impossible_check", object="Triangle"))
    tool("add_primitive", kind="uv_sphere", name="Bead", size=0.82, segments=48)
    tool("shade", name="Bead", mode="smooth")
    tool("set_material", name="Bead", base_color=[0.9, 0.12, 0.08, 1], roughness=0.35, emission_color=[0.9, 0.1, 0.06, 1], emission_strength=0.5)
    tool("add_light", kind="sun", name="Sun", energy=2.5, rotation_deg=[35, 20, 0])
    tool("impossible_travel", object="Triangle", actor="Bead", frames=[1, n], laps=1)
    clip("orbit", n, samples=24)


def stairs():
    """A ball that climbs the same staircase forever."""
    n = 84
    start(n)
    tool("set_camera", location=[7.5, -9, 9], target=[0, 0, -0.5], lens_mm=80)
    tool("impossible_object", name="Stairs", kind="stairs", size=3.4, width=0.8, rise=0.16, depth=1.5, steps=[2, 3, 2, 3],
         colors=[[0.55, 0.27, 0.16], [0.24, 0.11, 0.1], [0.96, 0.8, 0.56]])
    tool("add_primitive", kind="uv_sphere", name="Ball", size=0.42, segments=48)
    tool("shade", name="Ball", mode="smooth")
    tool("set_material", name="Ball", base_color=[0.05, 0.5, 0.75, 1], roughness=0.25, emission_color=[0.03, 0.4, 0.7, 1], emission_strength=0.4)
    tool("add_light", kind="sun", name="Sun", energy=3, rotation_deg=[35, 20, 0])
    tool("impossible_travel", object="Stairs", actor="Ball", frames=[1, n], laps=1)
    print(tool("impossible_check", object="Stairs"))
    clip("stairs", n, samples=24)


def mirror():
    """Turn a round tube halfway: it becomes a diamond, and its reflection becomes round."""
    n = 96
    start(n, (0.5, 0.55, 0.62), "agx")
    tool("set_camera", location=[0, -9.5, 7.6], target=[0, 0.6, 0.7], lens_mm=80)
    tool("ambiguous_object", name="Trick", shape="circle", second_shape="diamond", size=2, height=1.1, mirror_distance=1.7, color=[0.9, 0.3, 0.12])
    tool("add_primitive", kind="plane", name="Table", size=40)
    tool("set_material", name="Table", base_color=[0.72, 0.7, 0.66, 1], roughness=0.8)
    print(tool("impossible_check", object="Trick"))
    for f, a in ((1, 0), (20, 0), (48, 180), (68, 180), (n, 360)):
        tool("animate", target="objects/Trick", prop="rotation_euler", index=2, keys=[[f, a * 3.14159265 / 180]], easing="EASE_IN_OUT")
    tool("add_light", kind="area", name="Key", energy=500, location=[-4, -4, 7], rotation_deg=[40, 0, -45])
    clip("mirror", n, samples=32)


def hyper():
    """A 120-cell and the Hopf fibration turning in four dimensions."""
    n = 96
    start(n, (0.004, 0.005, 0.012), "agx")
    tool("set_camera", location=[0, -7.6, 1.6], target=[0, 0, 0], lens_mm=58)
    tool("hyper_object", name="Cell", kind="24-cell", size=2.3, location=[-1.3, 0, 0], frames=[1, n], turns_xw=0.25, turns_yz=0.25, thickness=0.035, glow=0.5)
    tool("hyper_object", name="Hopf", kind="hopf", size=2.3, location=[1.3, 0, 0], frames=[1, n], turns_xw=1, turns_yz=1, rings=2, fibers=12, thickness=0.028, glow=0.5)
    tool("add_light", kind="area", name="Key", energy=300, location=[-3, -4, 4], rotation_deg=[45, 0, -35])
    clip("hyper", n, engine="cycles", samples=24, width=800, height=450)


def eversion():
    """A sphere turned inside out with no tear and no crease."""
    n = 144
    start(n, (0.02, 0.022, 0.03), "agx")
    tool("set_camera", location=[4.0, -4.0, 4.0], target=[0, 0, 0], lens_mm=78)
    tool("surface_morph", name="Eversion", kind="sphere_eversion", size=2.6, frames=[1, n], detail=96, windows=8, loop=True)
    tool("light_rig", preset="three_point", target="Eversion")
    clip("eversion", n, samples=16)


def portal():
    """Walk through a small door into a place twelve times its size."""
    n = 96
    start(n, (0.45, 0.6, 0.85), "agx")
    tool("add_primitive", kind="plane", name="Ground", size=60)
    tool("set_material", name="Ground", base_color=[0.35, 0.42, 0.3, 1], roughness=0.9)
    tool("add_primitive", kind="cube", name="Shed", size=1, location=[0, 1.31, 1.4], scale=[2.2, 2.5, 2.8])
    tool("set_material", name="Shed", base_color=[0.5, 0.2, 0.12, 1], roughness=0.8)
    # The hall is far away, with its own light.
    tool("add_primitive", kind="plane", name="Hall Floor", size=40, location=[200, 0, 0])
    tool("set_material", name="Hall Floor", base_color=[0.8, 0.62, 0.35, 1], roughness=0.25)
    for i in range(6):
        for x in (-4.5, 4.5):
            nm = f"Column {i} {x}"
            tool("add_primitive", kind="cylinder", name=nm, size=1, location=[200 + x, 4 - 5 * i, 4], scale=[1, 1, 8], segments=48)
            tool("set_material", name=nm, base_color=[0.9, 0.86, 0.78, 1], roughness=0.5)
    tool("add_primitive", kind="uv_sphere", name="Sun Disc", size=6, location=[194, -34, 7], segments=64)
    tool("set_material", name="Sun Disc", base_color=[1, 0.5, 0.2, 1], emission_color=[1, 0.42, 0.12, 1], emission_strength=6)
    tool("portal_pair", name="Door", a_location=[0, 0, 1.1], a_facing=[0, -1, 0], b_location=[200, 8, 3.3], b_facing=[0, -1, 0],
         width=1.1, height=2.1, b_scale=3, rim=0.1)
    tool("add_primitive", kind="uv_sphere", name="Runner", size=0.7, segments=48)
    tool("shade", name="Runner", mode="smooth")
    tool("set_material", name="Runner", base_color=[0.1, 0.35, 0.95, 1], roughness=0.3)
    tool("animate", target="objects/Runner", prop="location", index=1, keys=[[1, -4.0], [n, 6.0]], interpolation="LINEAR")
    tool("animate", target="objects/Runner", prop="location", index=2, keys=[[1, 0.36], [n, 0.36]], interpolation="LINEAR")
    tool("portal_send", object="Runner", portal="Door A", frames=[1, n])
    tool("set_camera", location=[1.3, -6.4, 1.9], target=[0, 0, 1.2], lens_mm=48)
    tool("animate", target="objects/Camera", prop="location", index=1, keys=[[1, -7.2], [n, -4.2]], easing="EASE_IN_OUT")
    tool("add_light", kind="sun", name="Sun", energy=3, rotation_deg=[50, 0, 30])
    clip("portal", n, samples=24)


ALL = {f.__name__: f for f in (orbit, stairs, mirror, hyper, eversion, portal)}
rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "impossible-showcase", "version": "0"}})
for c in sys.argv[3:] or ALL:
    ALL[c]()
p.stdin.close()
p.wait(timeout=60)
