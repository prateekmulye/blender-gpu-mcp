"""Two people, two projects, two servers: one packs a yard as a kit, the other uses it, redraws it and saves a scene of their own.

    BLENDER_PATH=... python3 tests/kits_e2e.py target/debug/blender-gpu-mcp OUT_DIR

The second server runs where no network can be reached when the system lets us shut it off, and says whether it could.
Uses only the standard library.
"""
# proof: {exe} {ws}
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

exe, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
shutil.rmtree(out, ignore_errors=True)


class Person:
    def __init__(self, name, before=()):
        self.ws, self.n = os.path.join(out, name), 0
        os.makedirs(self.ws)
        self.server = subprocess.Popen([*before, exe, "serve", "--workspace", self.ws, "--toolsets", "studio,editable,grease_pencil"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.name = name

    def __call__(self, tool, ok=True, **args):
        self.n += 1
        t = time.perf_counter()
        self.server.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": "tools/call", "params": {"name": tool, "arguments": args}}) + "\n")
        self.server.stdin.flush()
        while True:
            m = json.loads(self.server.stdout.readline())
            if m.get("id") == self.n:
                break
        r = m.get("result") or {"isError": True, "content": [{"text": json.dumps(m)}]}
        text = r["content"][0]["text"]
        if bool(r.get("isError")) == ok:
            raise SystemExit(f"{self.name} {tool}: expected {'success' if ok else 'a refusal'}, got: {text[:1500]}")
        print(f"{'ok ' if ok else 'err'} {self.name} {tool} {time.perf_counter() - t:.1f} s: {text.splitlines()[0][:150]}", flush=True)
        return json.JSONDecoder().raw_decode(text[text.index("{"):])[0] if ok else text

    def leave(self):
        self.server.stdin.close()
        self.server.wait(60)


def sums(folder):
    got = {}
    for d, _, names in os.walk(folder):
        for f in names:
            with open(os.path.join(d, f), "rb") as g:
                got[os.path.relpath(os.path.join(d, f), folder)] = hashlib.sha256(g.read()).hexdigest()
    return got


RIGHTS = {"license": "CC BY 4.0", "author": "Ann", "source": "made for this test"}
WAY = [[-25, 0], [-8, 5], [8, 5], [25, 0]]

ann = Person("ann")
ann("add_primitive", kind="cone", name="Marker", location=[0, 0, 1], scale=[0.4, 0.4, 1])
ann("set_material", object="Marker", color=[0.9, 0.3, 0.05])
ann("world_apply", world="Yard", change={"size": 60, "resolution": 129, "paths": [{"id": "way", "points": WAY}], "ponds": [{"id": "pool", "at": [10, 18], "radius": 6}],
                                         "layers": [{"id": "markers", "objects": ["Marker"], "count": 24, "spacing": 2}, {"id": "trees", "kind": "birch", "count": 10}]})
ann("gp_new", name="Board", plane="top", layer="path:way")
ann("gp_draw", object="Board", layer="path:way", strokes=[{"shape": "line", "points": WAY}])
ann("gp_draw", object="Board", layer="pond:pool", strokes=[{"shape": "ellipse", "center": [10, 18], "size": [12, 12]}])
assert "license" in ann("kit_save", ok=False, name="yard", version=1, world="Yard")
saved = ann("kit_save", name="yard", version=1, title="Yard with markers", brief="A small yard.", prompt="Lead the way around the pond.", world="Yard", sketch="Board", **RIGHTS)
assert "never written over" in ann("kit_save", ok=False, name="yard", version=1, world="Yard", **RIGHTS)
ann.leave()

# A network of its own with nothing in it but this machine itself, which the server needs to talk to Blender.
ALONE = """import fcntl, os, socket, struct, sys
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
flags = struct.unpack("16sh", fcntl.ioctl(s, 0x8913, struct.pack("16sh14x", b"lo", 0))[:18])[1]
fcntl.ioctl(s, 0x8914, struct.pack("16sh14x", b"lo", flags | 1))
os.execvp(sys.argv[1], sys.argv[1:])"""
cut = ["unshare", "-rn", sys.executable, "-c", ALONE]
offline = bool(shutil.which("unshare")) and subprocess.run([*cut, "true"], capture_output=True).returncode == 0
print("the second server runs", "without any network" if offline else "with the network of this machine, which cannot be shut off here", flush=True)
ben = Person("ben", cut if offline else ())
shutil.copy(os.path.join(ann.ws, saved["zip"]), os.path.join(ben.ws, "from-ann.zip"))
master = sums(ben.ws)["from-ann.zip"]
look = ben("kit_check", kit="from-ann.zip")
assert look["ready"] and look["id"] == saved["id"] and look["license"] == "CC BY 4.0", look
used = ben("kit_use", kit="from-ann.zip", world="Ben yard")
assert used["credits"] and all("Ann" in c for c in used["credits"]), used
kept = sums(os.path.join(ben.ws, used["folder"]))
ben("gp_draw", object=used["sketch"], layer="path:way", replace=True, strokes=[{"shape": "line", "points": [[-25, 0], [-5, -12], [12, -10], [25, -4]]}])
change = ben("world_sketch", sketch=used["sketch"], world="Ben yard")["change"]
assert list(change) == ["paths"], change
plan = ben("world_plan", world="Ben yard", change=change)
ben("world_apply", world="Ben yard", change=change, plan=plan["plan"])
ben("save_blend", path="ben.blend")
assert sums(os.path.join(ben.ws, used["folder"])) == kept and sums(ben.ws)["from-ann.zip"] == master
shutil.rmtree(os.path.join(ben.ws, "kits"))  # what was made stands on its own
ben("open_blend", path="ben.blend")
state = ben("world_state", world="Ben yard")
assert not any(p.get("deleted_by_hand") for p in state["parts"]), state["parts"]
ben("world_apply", world="Ben yard", change={"paths": [{"id": "way", "width": 2}]})

with open(os.path.join(ben.ws, "from-ann.zip"), "rb") as f:
    b = bytearray(f.read())
b[len(b) // 2] ^= 255
with open(os.path.join(ben.ws, "damaged.zip"), "wb") as f:
    f.write(b)
before = ben("world_state", world="Ben yard")
assert "nothing was added" in (said := ben("kit_use", ok=False, kit="damaged.zip", world="Another")) or "cannot be used" in said, said
assert ben("world_state", world="Ben yard") == before
assert "outside" in ben("kit_check", ok=False, kit="../ann/kits/yard/v0001")
ben("kit_check")
ben.leave()
print("KITS PASS")
