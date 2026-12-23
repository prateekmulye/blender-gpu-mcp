"""The layout toolset through the server: a small courtyard is put together, broken in known ways, and each fault is named.

    BLENDER_PATH=... python3 tests/layout_e2e.py target/debug/blender-gpu-mcp OUT_DIR

The viewport tile needs a window. It runs on the open display or under xvfb-run, and the script fails if there is neither.
Uses only the standard library.
"""
# proof: {exe} {ws}
import base64
import json
import os
import shutil
import struct
import subprocess
import sys

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
here = os.path.dirname(os.path.abspath(__file__))
server = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "layout,advanced"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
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


def tool(tool_name, ok=True, image=False, **args):
    r = rpc("tools/call", {"name": tool_name, "arguments": args})["result"]
    text = r["content"][0]["text"]
    if bool(r.get("isError")) == ok:
        raise SystemExit(f"{tool_name}: expected {'success' if ok else 'a refusal'}, got: {text[:1500]}")
    print(f"{'ok ' if ok else 'err'} {tool_name}: {text.splitlines()[0][:160]}", flush=True)
    if image:
        return json.loads(text[text.index("{"):]), [base64.b64decode(c["data"]) for c in r["content"] if c["type"] == "image"]
    return json.loads(text[text.index("{"):]) if ok and "{" in text else text


def size(png):
    return struct.unpack(">II", png[16:24])


rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "layout", "version": "1"}})
listed = {t["name"] for t in rpc("tools/list", {})["result"]["tools"]}
assert {"scene_tree", "scene_group", "arrange", "layout_check", "frame_check", "review_sheet"} <= listed, listed

# A courtyard: ground, a gate of three parts, falls far behind, a stone.
tool("reset_scene")
tool("add_primitive", kind="plane", name="Ground", size=40)
for name, at, scale in (("Post L", [-1.5, 4, 1.5], [0.3, 0.3, 3]), ("Post R", [1.5, 4, 1.5], [0.3, 0.3, 3]), ("Lintel", [0, 4, 3.1], [4, 0.4, 0.4]), ("Falls", [5, 14, 3], [3, 0.5, 6]), ("Stone", [-3, 0, 0.3], [0.5, 0.5, 0.5])):
    tool("add_primitive", kind="cube", name=name, size=1, location=at, scale=scale)
tool("set_camera", location=[0, -14, 3], target=[1, 6, 2], lens_mm=32)
tool("add_light", kind="sun", name="Sun", energy=3)

# M01: what belongs together
tool("scene_group", action="parent", objects=["Post L", "Post R"], to="Lintel")
tool("scene_group", action="collect", objects=["Lintel", "Post *"], to="Gate")
gate = tool("scene_tree", under="Gate")
where = {o["name"]: o["world_location"] for o in gate["objects"]}
assert where["Post L"] == [-1.5, 4, 1.5] and where["Post R"] == [1.5, 4, 1.5], where
assert "hangs from" in tool("scene_group", ok=False, action="parent", objects=["Lintel"], to="Post L")

# M02: a stone 5 cm up, then set down; a joint that is meant
r = tool("layout_check", allow=[{"a": "Post*", "b": "Lintel"}])
assert [(p["kind"], p["object"], p["distance_m"]) for p in r["problems"]] == [("floating", "Stone", 0.05)], r["problems"]
assert r["allowed_intersections"] == 2, r
assert tool("arrange", action="snap", objects=["Stone"], to="Ground", preview=True)["preview"] is True
assert tool("layout_check", checks=["floating"])["ok"] is False, "a preview moved the stone"
tool("arrange", action="snap", objects=["Stone"], to="Ground")
assert tool("layout_check", allow=[{"a": "Post*", "b": "Lintel"}])["ok"] is True
way = {"name": "through the gate", "points": [[0, -6, 0], [0, 10, 0]], "width": 1.2}
assert tool("layout_check", allow=[{"a": "Post*", "b": "Lintel"}], paths=[way])["paths"][0]["clear"] is True
tool("add_primitive", kind="cube", name="Crate", size=1, location=[0.2, 4, 0.5])
r = tool("layout_check", allow=[{"a": "Post*", "b": "Lintel"}], paths=[way])
assert {p["object"] for p in r["problems"]} == {"Crate"} and r["problems"][0]["kind"] == "blocked", r["problems"]
tool("delete_object", name="Crate")

# C01: three faults told apart, against a layout kept earlier
marks = ["Lintel", "Falls", "Stone"]
kept = tool("frame_check", landmarks=marks, save="layout/court.json")
assert kept["ok"] is True and os.path.exists(os.path.join(ws, "layout/court.json")), kept
tool("transform", name="Stone", location=[-60, 0, 0.25])
tool("set_props", target="objects/Falls", props={"hide_render": True})
tool("add_primitive", kind="cube", name="Wall", size=1, location=[0, 1, 2], scale=[8, 0.2, 4])
r = tool("frame_check", compare="layout/court.json")
status = {x["landmark"]: x["status"] for x in r["pictures"][0]["landmarks"]}
assert status == {"Lintel": "hidden", "Falls": "not_rendered", "Stone": "out_of_frame"}, status
tool("frame_check", ok=False, save="../out.json")
assert not os.path.exists(os.path.join(ws, "../out.json"))
tool("frame_check", ok=False, compare="layout/none.json")
tool("delete_object", name="Wall")
tool("set_props", target="objects/Falls", props={"hide_render": False})
tool("transform", name="Stone", location=[-3, 0, 0.25])
assert tool("frame_check", compare="layout/court.json", landmarks=["Lintel", "Falls"])["ok"] is True

# C02: the sheet, shown and kept
r, shown = tool("review_sheet", image=True, name="court", width=320, samples=4, return_image=True, preview_size=900)
sheet = open(os.path.join(ws, r["sheet"]), "rb").read()
assert list(size(sheet)) == r["sheet_size"] and len(shown) == 1 and max(size(shown[0])) == 900, (r, [size(s) for s in shown])
assert "no viewport was open" in r["evidence"] and r["found"] == [], r
r = tool("review_sheet", name="court2", passes=["viewport"], width=320, samples=4, before="court")
assert r["compared"][0]["changed_share"] < 0.01, r["compared"]
tool("review_sheet", ok=False, name="../court")
tool("review_sheet", ok=False, before="never")

# A restore point brings back what a call moved
tool("checkpoint", action="save", name="before")
tool("arrange", action="align", objects=["Stone", "Falls"], axes=["y"])
assert tool("scene_tree", find="Falls")["objects"][0]["world_location"][1] != 14
tool("checkpoint", action="restore", name="before")
again = {o["name"]: o["world_location"] for o in tool("scene_tree", find="Falls")["objects"]}
assert again["Falls"][1] == 14, again
server.stdin.close()
server.wait(60)

# The same tile from a Blender with a window
start = [] if os.environ.get("DISPLAY") else ["xvfb-run", "-a", "-s", "-screen 0 1280x800x24"]
if start and not shutil.which(start[0]):
    raise SystemExit("NOT TESTED: the viewport tile needs a display or xvfb-run")
subprocess.run([*start, os.environ["BLENDER_PATH"], "--factory-startup", "--python", os.path.join(here, "layout_window.py"), "--", ws], capture_output=True, timeout=180)
window = json.load(open(os.path.join(ws, "window.json")))
print("window:", window)
assert window["evidence"].startswith("Blender's own viewport"), window
assert window["same_view"] is True and window["views"] > 0 and window["contrast"] > 0.01, window
print(json.dumps({"layout_e2e": "passed", "calls": n}))
