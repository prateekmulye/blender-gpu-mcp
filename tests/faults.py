"""Faults that lost or damaged work, checked the way an AI app meets them: over MCP, in real Blender.

    BLENDER_PATH=... python3 tests/faults.py target/debug/blender-gpu-mcp OUT_DIR [part ...]

Parts: skill (the terrain guide runs as written), sizes (the 1 MiB request limit), many (400 quick
edits, then a crash), both (tools that change the scene and write files), kills (stopped at random),
saves (stopped inside a save), atomic (stopped inside a batch), files (what a restore says about files).
Standard library only. Linux and macOS."""
# proof: {exe} {ws}
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from threading import Thread, Timer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
exe, top = os.path.abspath(sys.argv[1]), os.path.realpath(sys.argv[2])
parts = sys.argv[3:]
tmp = os.path.realpath(tempfile.gettempdir())
if not (top.startswith((tmp + os.sep, "/tmp/", "/private/tmp/")) and top != tmp):
    sys.exit(f"refusing to use {top!r}: pass a new folder under {tmp}")
shutil.rmtree(top, ignore_errors=True)
os.makedirs(top)


class Server:
    def __init__(self, ws, *extra, **env):
        self.ws = os.path.join(top, ws)
        os.makedirs(self.ws, exist_ok=True)
        self.p = subprocess.Popen([exe, "serve", "--workspace", self.ws, *extra], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, env={**os.environ, **env})
        self.n = 0
        self.send("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "faults", "version": "0"}})

    def send(self, method, params, rid=None):
        self.n += 1
        rid = self.n if rid is None else rid
        try:
            self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}) + "\n")
            self.p.stdin.flush()
        except BrokenPipeError:
            return None
        while True:
            line = self.p.stdout.readline()
            if not line:
                return None  # the server is gone, which some tests arrange
            m = json.loads(line)
            if m.get("id") == rid:
                return m

    def try_tool(self, name, /, **args):
        m = self.send("tools/call", {"name": name, "arguments": args})
        if m is None:
            return None, "the server stopped"
        r = m["result"]
        return not r["isError"], r["content"][0]["text"]

    def tool(self, name, /, ok=True, **args):
        good, text = self.try_tool(name, **args)
        assert good == ok, f"{name}: expected {'success' if ok else 'refusal'}, got {text[:900]}"
        return text

    def data(self, name, /, **args):
        text = self.tool(name, **args)
        return json.loads(text[text.index("{"):])

    def names(self):
        return sorted(o["name"] for o in self.data("list_objects", limit=500)["objects"])

    def blender(self):
        return int(subprocess.run(["pgrep", "-P", str(self.p.pid)], capture_output=True, text=True).stdout.split()[0])

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=60)

    def kill(self):
        """The client, the server and Blender all stop at once."""
        kids = subprocess.run(["pgrep", "-P", str(self.p.pid)], capture_output=True, text=True).stdout.split()
        self.p.kill()
        self.p.wait()
        for k in kids:
            try:
                os.kill(int(k), signal.SIGKILL)
            except ProcessLookupError:
                pass

    def state(self):
        return json.load(open(os.path.join(self.ws, ".bgmcp/state.json")))


# ------------------------------------------------- R05: the terrain guide works as written

def skill():
    text = open(os.path.join(ROOT, "skills/procedural-environment/SKILL.md")).read()
    examples = [json.loads(raw) for name, raw in re.findall(r"```json tool=([a-z_]+)\n(.*?)```", text, re.S) if name == "batch"]
    assert len(examples) == 2, len(examples)
    s = Server("skill", "--toolsets", "advanced,modeling")
    s.tool("reset_scene")
    for batch, name in zip(examples, ("Hills", "Terrain")):
        s.tool("batch", **batch)
        flat = s.data("mesh_info", object=name)
        s.tool("run_op", op="object.duplicate", objects=[name])
        copy = next(n for n in s.names() if n.startswith(name + "."))
        s.tool("run_op", op="object.convert", props={"target": "MESH"}, objects=[copy])  # the surface as an engine gets it
        shaped = s.data("mesh_info", object=copy)
        rise = shaped["bounds_max"][2] - shaped["bounds_min"][2]
        print(f"{name}: {shaped['verts']} vertices, {rise:.2f} m between the lowest and highest point")
        assert shaped["verts"] > 10000, shaped
        assert rise > 3, rise
        assert flat["bounds_max"][0] - flat["bounds_min"][0] == 100, flat
    # A graph with a mistake leaves the good one alone.
    before = s.tool("describe", target="node_groups/TerrainGN", detail=True)
    s.tool("node_graph", ok=False, tree="node_groups/TerrainGN", nodes=[{"name": "Extra", "type": "ShaderNodeMath"}],
           links=[{"from": ["Extra", "No such socket"], "to": ["Out", "Geometry"]}])
    after = s.tool("describe", target="node_groups/TerrainGN", detail=True)
    assert after == before, "a refused graph changed the terrain"
    s.close()


# ------------------------------------------------- R07: the request limit, by itself

def sizes():
    limit, vertex = 1 << 20, [-10000, -10000, -10000]
    each = len("[-10000,-10000,-10000],")

    def send(s, count, name):
        """Whether it was sent, and the size the server gives when it refuses."""
        good, text = s.try_tool("mesh_from_data", name=name, vertices=[vertex] * count)
        found = re.search(r"make the bridge request (\d+) bytes", text)
        assert good or found, text[:300]
        return good, int(found.group(1)) if found else None

    def boundary(s, label):
        count = limit // each + 1
        good, size = send(s, count, "A")
        assert not good, "a request over 1 MiB must be refused"
        drop = -(-(size - limit) // each)
        pad = limit - (size - drop * each)
        assert 0 <= pad < each, pad
        before = s.names()
        exact, over = "A" * (1 + pad), "A" * (2 + pad)
        assert send(s, count - drop, over) == (False, limit + 1), "one byte more must be refused"
        assert s.names() == before, "a refused request changed the scene"
        assert send(s, count - drop, exact) == (True, None), "a request of exactly 1 MiB must be accepted"
        assert s.names() == sorted(before + [exact])
        s.tool("delete_object", name=exact)
        print(f"{label}: {limit} bytes accepted, {limit + 1} refused")

    s = Server("sizes", "--toolsets", "modeling")
    s.tool("reset_scene")
    boundary(s, "a new session, one-digit request numbers")
    for _ in range(1000):
        s.tool("blender_status")
    boundary(s, "a long session, four-digit request numbers")
    s.tool("add_primitive", kind="cube", name="Keep")
    s.kill()
    s = Server("sizes", "--toolsets", "modeling")
    assert "Resumed" in s.tool("list_objects")
    boundary(s, "a resumed session")
    s.close()


# ------------------------------------------------- R09: stop it anywhere, nothing is lost or done twice

def slow_scene(s):
    """A scene whose save takes long enough that the server spaces its saves out and leans on its journal."""
    s.tool("reset_scene")
    s.tool("add_primitive", kind="ico_sphere", name="Heavy", segments=96, location=[0, 0, -50])
    for i in range(4):
        s.tool("run_op", op="object.duplicate", objects=["Heavy"])
    s.tool("run_op", op="object.modifier_add", props={"type": "SUBSURF"}, objects=["Heavy"])
    s.tool("set_props", target="objects/Heavy/modifiers/Subdivision", props={"levels": 3})
    s.tool("run_op", op="object.modifier_apply", props={"modifier": "Subdivision"}, objects=["Heavy"])


def unsaved(s):
    last = json.loads(open(os.path.join(s.ws, ".bgmcp/journal.jsonl")).readlines()[-1])["seq"]
    return last - s.state()["autosave_seq"]


def many():
    # Four hundred quick edits, then everything stops. The session must open again with all of them.
    s = Server("many", "--toolsets", "advanced")
    slow_scene(s)
    s.tool("add_primitive", kind="cube", name="Counter")
    most = 0
    for i in range(1, 401):
        s.tool("transform", name="Counter", location=[i, 0, 0])
        most = max(most, unsaved(s))
    s.tool("add_primitive", kind="cube", name="Last")
    s.kill()
    s = Server("many", "--toolsets", "advanced")
    text = s.tool("list_objects")
    assert "Resumed" in text, text
    assert s.data("describe", target="objects/Counter", props=["location"])["props"]["location"]["value"][0] == 400
    assert s.names().count("Last") == 1 and "Last.001" not in s.names()
    print(f"400 edits kept; at most {most} waited for a save")
    assert most <= 50, most
    s.close()


def both():
    # Tools that change the scene as well as writing a file, or that were once taken for file writers.
    s = Server("camera", "--toolsets", "advanced,animation,video,sculpt")
    slow_scene(s)
    s.tool("add_primitive", kind="cube", name="Hero")
    s.tool("add_primitive", kind="uv_sphere", name="Fine", size=1.2)
    s.tool("set_camera", location=[4, -4, 3], target=[0, 0, 0])
    s.tool("transform", name="Hero", location=[0, 0, 0])
    s.tool("turntable", target="Hero", frames=48)
    s.tool("storyboard", shots=[{"name": "Wide", "length": 24}, {"name": "Close", "length": 24}])
    s.tool("bake_normals", high="Fine", low="Hero", output="maps/hero.png", size=64)
    baked = os.stat(os.path.join(s.ws, "maps/hero.png")).st_mtime_ns
    waiting = unsaved(s)
    s.kill()
    s = Server("camera", "--toolsets", "advanced,animation,video,sculpt")
    s.tool("list_objects")
    have = s.names()
    assert {"HeroTurntable", "Wide cam", "Close cam"} <= set(have), have
    mats = next(o for o in s.data("list_objects", limit=500)["objects"] if o["name"] == "Hero")["materials"]
    assert mats == ["Hero_mat"], mats
    assert os.stat(os.path.join(s.ws, "maps/hero.png")).st_mtime_ns == baked, "the bake ran a second time"
    print(f"turntable, storyboard and baked map kept ({waiting} step(s) waited for a save)")
    s.close()


def kills():
    # Killed at random moments: every edit the client was told about is there once, and nothing else but the one in flight.
    rng = random.Random(9)
    told, lost, rounds = [], 0, 14
    for k in range(rounds):
        s = Server("random", "--toolsets", "advanced")
        if k:
            text = s.tool("list_objects")
            have = s.names()
            assert set(told) <= set(have), (k, sorted(set(told) - set(have)))
            extra = set(have) - set(told)
            assert len(extra) <= 1 and not any("." in n for n in have), (k, extra)
            if "did not finish" in text:
                lost += 1
                assert "add_primitive" in text, text
            told = have
        else:
            s.tool("reset_scene")
        i = 0
        t = Timer(rng.uniform(0.02, 0.25), s.kill)
        s.tool("list_objects")  # Blender is up before the clock starts
        t.start()
        while True:
            name = f"R{k}N{i}"
            good, _ = s.try_tool("add_primitive", kind="cube", name=name)
            if not good:
                break
            told.append(name)
            i += 1
        t.join()
    print(f"killed {rounds} times at random: {len(told)} edits, none lost, none doubled, {lost} reported as unfinished")
    assert len(told) > rounds


def saves():
    # The save itself, stopped between its steps.
    s = Server("save", "--toolsets", "advanced")
    s.tool("reset_scene")
    s.tool("add_primitive", kind="cube", name="One")
    own = os.path.join(s.ws, ".bgmcp")
    files = ("autosave.blend", "state.json", "journal.jsonl")
    before = {f: open(os.path.join(own, f), "rb").read() for f in files}
    s.tool("add_primitive", kind="cube", name="Two")
    s.close()
    after = {f: open(os.path.join(own, f), "rb").read() for f in files}
    n = json.loads(after["state.json"])["autosave_seq"]
    intent = json.dumps({**json.loads(before["state.json"]), "next_seq": n}).encode()
    stages = {
        "journal written, nothing saved": {"autosave.blend": before, "state.json": before},
        "new save written beside the old one": {"autosave.blend": before, "state.json": before, "autosave.next.blend": after["autosave.blend"]},
        "new save announced": {"autosave.blend": before, "state.json": intent, "autosave.next.blend": after["autosave.blend"]},
        "new save in place, not yet noted": {"autosave.blend": after, "state.json": intent},
    }
    for label, put in stages.items():
        for f in ("autosave.next.blend", "inflight.json"):
            if os.path.exists(os.path.join(own, f)):
                os.remove(os.path.join(own, f))
        for f, body in {**{"journal.jsonl": after}, **put}.items():
            with open(os.path.join(own, f), "wb") as out:
                out.write(body[f] if isinstance(body, dict) else body)
        s = Server("save", "--toolsets", "advanced")
        s.tool("list_objects")
        assert s.names() == ["One", "Two"], (label, s.names())
        s.close()
        print(f"stopped with the {label}: One and Two, once each")


def atomic():
    # All or nothing holds even when everything stops in the middle of the batch.
    s = Server("atomic")
    s.tool("reset_scene")
    s.tool("add_primitive", kind="cube", name="Before")
    s.tool("set_camera", location=[4, -4, 3], target=[0, 0, 0])
    slow = {"tool": "render", "args": {"output": "slow.png", "engine": "cycles", "device": "cpu", "samples": 4096, "width": 1024, "height": 1024, "denoise": False}}
    s.tool("render", output="slow.png", engine="workbench", width=64, height=64)
    good_picture = open(os.path.join(s.ws, "slow.png"), "rb").read()
    done = Thread(target=lambda: s.try_tool("batch", atomic=True, steps=[
        {"tool": "add_primitive", "args": {"kind": "cube", "name": "Half"}}, slow]))
    done.start()
    journal = os.path.join(s.ws, ".bgmcp/journal.jsonl")
    while '"Half"' not in open(journal).read():
        time.sleep(0.01)
    time.sleep(1)
    s.kill()
    done.join()
    s = Server("atomic")
    text = s.tool("list_objects")
    assert "did not finish: batch" in text and "Half" not in s.names() and "Before" in s.names(), text
    assert "slow.png" in text, text
    assert open(os.path.join(s.ws, "slow.png"), "rb").read() == good_picture, "the unfinished render damaged the earlier picture"
    s.close()
    s = Server("atomic")  # and it stays undone the next time
    s.tool("list_objects")
    assert "Half" not in s.names()
    s.close()
    print("a stopped all-or-nothing batch left nothing behind, and the earlier picture is intact")


def files():
    s = Server("files", "--toolsets", "advanced,interchange")
    slow_scene(s)
    s.tool("checkpoint", action="save", name="start")
    s.tool("add_primitive", kind="cube", name="Prop", size=2)
    s.tool("export_model", output="out/prop.glb", objects=["Prop"])
    s.tool("render", output="out/prop.png", engine="workbench", width=64, height=64)
    text = s.tool("checkpoint", action="restore", name="start")
    assert "out/prop.glb" in text and "out/prop.png" in text and "still on disk" in text, text
    assert "Prop" not in s.names() and os.path.exists(os.path.join(s.ws, "out/prop.glb"))
    s.kill()
    s = Server("files", "--toolsets", "advanced,interchange")
    s.tool("list_objects")
    assert "Prop" not in s.names(), "the restore came undone"

    text = s.tool("batch", ok=False, atomic=True, steps=[
        {"tool": "add_primitive", "args": {"kind": "cube", "name": "Gone"}},
        {"tool": "export_model", "args": {"output": "out/gone.glb", "objects": ["Gone"]}},
        {"tool": "transform", "args": {"name": "Nobody", "location": [0, 0, 0]}}])
    assert "rolled back" in text and "out/gone.glb" in text and "still on disk" in text, text

    # A file that may only be written once must not stop the session from opening again.
    s.tool("add_primitive", kind="cube", name="Set", size=2)
    s.tool("usd_export", output="out/set.usda", objects=["Set"])
    s.kill()
    s = Server("files", "--toolsets", "advanced,interchange")
    s.tool("list_objects")
    assert "Set" in s.names()
    s.close()


PARTS = {f.__name__: f for f in (skill, sizes, many, both, kills, saves, atomic, files)}
if __name__ == "__main__":
    for part in parts or PARTS:
        t = time.time()
        PARTS[part]()
        print(f"PASS {part} in {time.time() - t:.1f} s", flush=True)
