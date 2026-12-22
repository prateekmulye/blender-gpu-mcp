"""Session durability, end to end: autosave and resume after a Blender crash
and after a client restart, journal replay, checkpoints, atomic batches,
progress notifications and the live status file.

    BLENDER_PATH=... python3 tests/session_check.py target/debug/blender-gpu-mcp OUT_DIR
(In containers BLENDER_PATH can be tests/fake-blender.sh with BPY_PYTHON set.)
Standard library only. Linux and macOS (uses pgrep to find Blender).
"""
# proof: {exe} {ws}
import json, os, shutil, signal, subprocess, sys, time


def _safe_out(p):
    """Refuse to wipe anything but a fresh folder under the temp dir."""
    import tempfile
    p = os.path.realpath(p)
    tmp = os.path.realpath(tempfile.gettempdir())
    ok = p.startswith(tmp + os.sep) or p.startswith("/tmp/") or p.startswith("/private/tmp/")
    if not ok or p in (tmp, "/tmp", "/private/tmp"):
        sys.exit(f"refusing to use {p!r}: pass a new folder under {tmp}")
    return p


exe, ws = sys.argv[1], _safe_out(sys.argv[2])
shutil.rmtree(ws, ignore_errors=True)
os.makedirs(ws)


class Server:
    def __init__(self, *extra):
        self.p = subprocess.Popen([exe, "serve", "--workspace", ws, *extra], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)
        self.n = 0
        self.notes = []
        self.rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                "clientInfo": {"name": "session-check", "version": "0"}})

    def rpc(self, method, params=None):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method,
                                       "params": params or {}}) + "\n")
        self.p.stdin.flush()
        while True:
            m = json.loads(self.p.stdout.readline())
            if m.get("id") == self.n:
                return m
            self.notes.append(m)

    def tool(self, tool_name, ok=True, progress=None, **args):
        name = tool_name
        params = {"name": name, "arguments": args}
        if progress is not None:
            params["_meta"] = {"progressToken": progress}
        r = self.rpc("tools/call", params)["result"]
        text = r["content"][0]["text"]
        if r["isError"] == ok:
            raise SystemExit(f"{name}: expected {'success' if ok else 'error'}, got: {text[:800]}")
        print(f"{'ok ' if ok else 'err'} {name}: {text.splitlines()[0][:150]}")
        return text

    def objects(self):
        return sorted(o["name"] for o in json.loads(self.tool("list_objects"))["objects"])

    def blender_pid(self):
        out = subprocess.run(["pgrep", "-P", str(self.p.pid)], capture_output=True, text=True).stdout.split()
        assert out, "no Blender child process"
        return int(out[0])

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=60)


t0 = time.time()
s = Server()
# Rust-only tools do not start Blender.
s.tool("project", action="set", fields={"title": "Kite", "format": "short", "logline": "A girl and a kite."})
s.tool("project", action="upsert", kind="shot", item={"id": "S01", "status": "planned", "frames": [1, 48]})
assert "starts on the next scene call" in s.tool("project", action="get")

s.tool("reset_scene")
s.tool("add_primitive", kind="cube", name="Crate", size=1)
s.tool("add_primitive", kind="uv_sphere", name="Ball", size=0.5, location=[2, 0, 0])
assert os.path.isfile(os.path.join(ws, ".bgmcp/autosave.blend")), "no autosave"
assert s.objects() == ["Ball", "Crate"]

# 1. Blender crashes: the next call brings the scene back by itself.
os.kill(s.blender_pid(), signal.SIGKILL)
time.sleep(0.5)
text = s.tool("list_objects")
assert "Blender restarted. Resumed the scene from the autosave" in text, text
assert s.objects() == ["Ball", "Crate"]

# 2. Checkpoints and an atomic batch that fails half way.
s.tool("checkpoint", action="save", name="two-things", note="crate and ball")
err = s.tool("batch", ok=False, atomic=True, steps=[
    {"tool": "add_primitive", "args": {"kind": "cone", "name": "Cone"}},
    {"tool": "transform", "args": {"name": "NoSuchObject", "location": [0, 0, 1]}},
])
assert "rolled back" in err, err
assert s.objects() == ["Ball", "Crate"], "atomic batch left changes behind"
s.tool("delete_object", name="Ball")
s.tool("checkpoint", action="restore", name="two-things")
assert s.objects() == ["Ball", "Crate"]
assert "two-things: step" in s.tool("checkpoint", action="list")
s.tool("checkpoint", ok=False, action="restore", name="../x")

# 3. Progress: a batch reports each step; the status file says what ran.
s.notes.clear()
s.tool("batch", progress="p1", steps=[{"tool": "transform", "args": {"name": "Crate", "location": [0, 0, 1]}},
                                      {"tool": "list_objects"}])
prog = [m for m in s.notes if m.get("method") == "notifications/progress"]
assert len(prog) >= 2 and all(m["params"]["progressToken"] == "p1" for m in prog), s.notes
vals = [m["params"]["progress"] for m in prog]
assert vals == sorted(set(vals)), f"progress must increase: {vals}"
st = json.load(open(os.path.join(ws, ".preview/status.json")))
assert st["tool"] == "batch" and st["state"] == "done", st
s.notes.clear()
s.tool("render", progress="p2", output="renders/still.png", engine="workbench", width=64, height=64)
assert any("rendered frame" in m["params"].get("message", "") for m in s.notes
           if m.get("method") == "notifications/progress"), s.notes
s.close()

# 4. The client restarts: a new server process continues the same scene.
s = Server()
text = s.tool("list_objects")
assert "Continuing the previous session" in text, text
before_restart = s.objects()
assert {"Ball", "Crate"} <= set(before_restart), before_restart
summary = s.tool("project", action="get")
assert "S01 [planned]" in summary and "two-things" in summary and "recent steps" in summary, summary
s.close()

# 5. Journal replay: big scenes autosave less often, and the steps after the
# last autosave are replayed from the journal. Simulate an autosave that is
# two steps old.
auto = os.path.join(ws, ".bgmcp/autosave.blend")
st_path = os.path.join(ws, ".bgmcp/state.json")
shutil.copy(auto, auto + ".old")
old_seq = json.load(open(st_path))["autosave_seq"]
s = Server()
s.tool("add_primitive", kind="cone", name="Cone", location=[0, 3, 0])
s.tool("set_material", name="Cone", material="Red", base_color=[1, 0, 0, 1])
s.close()
os.replace(auto + ".old", auto)
state = json.load(open(st_path))
state["autosave_seq"] = old_seq
json.dump(state, open(st_path, "w"))
# A fixed catalog cannot replay these two edits. Preserve the original files.
before_replay = [open(path, "rb").read() for path in (auto, st_path)]
s = Server("--tools", "list_objects")
text = s.tool("list_objects", ok=False)
assert "Saved state was preserved" in text, text
s.close()
assert [open(path, "rb").read() for path in (auto, st_path)] == before_replay
s = Server()
text = s.tool("list_objects")
assert "Replayed 2 later step(s)" in text, text
assert s.objects() == sorted(before_restart + ["Cone"]), s.objects()
s.close()

# A completed batch must advance the saved watermark, including multiple batches.
s = Server()
for start in (0, 51):
    s.tool("batch", atomic=True, steps=[
        {"tool": "add_primitive", "args": {"kind": "cube", "name": f"Replay {i}"}}
        for i in range(start, start + 51)
    ])
s.close()
last_seq = json.loads(open(os.path.join(ws, ".bgmcp/journal.jsonl")).readlines()[-1])["seq"]
assert json.load(open(st_path))["autosave_seq"] == last_seq
s = Server()
s.tool("list_objects")  # The first reply includes the resume notice.
recovered = json.loads(s.tool("list_objects", limit=500))["objects"]
assert sum(obj["name"].startswith("Replay ") for obj in recovered) == 102
s.close()

# A corrupt autosave or partial journal must never leave a writable factory scene.
journal = os.path.join(ws, ".bgmcp/journal.jsonl")
for path, damage in ((auto, "truncate"), (journal, "tail"), (journal, "newline")):
    prior = open(path, "rb").read()
    broken = prior[:32] if damage == "truncate" else (prior[:-1] if damage == "newline" else prior + b'{"seq":')
    with open(path, "wb") as f:
        f.write(broken)
    before = open(st_path, "rb").read()
    s = Server()
    for _ in range(2):
        assert "Saved state was preserved" in s.tool("list_objects", ok=False)
    s.tool("add_primitive", ok=False, kind="cube", name="MustNotRun")
    s.close()
    assert open(path, "rb").read() == broken and open(st_path, "rb").read() == before
    with open(path, "wb") as f:
        f.write(prior)

# 6. --no-resume starts empty and does not replay the old session.
s = Server("--no-resume")
text = s.tool("list_objects")
assert "Resumed" not in text and "Replayed" not in text, text
s.close()
# 7. Streamable HTTP: the same session over http://127.0.0.1/mcp, with a
# bearer token, SSE progress, and a server that keeps Blender across clients.
import http.client, socket, tempfile
home = tempfile.mkdtemp()
env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"))
subprocess.run([exe, "token"], env=env, check=True, capture_output=True)
cfg = os.path.join(home, "Library/Application Support/blender-gpu-mcp/token") if sys.platform == "darwin" \
    else os.path.join(home, ".config/blender-gpu-mcp/token")
tok = open(cfg).read().strip()
with socket.socket() as so:
    so.bind(("127.0.0.1", 0)); hport = so.getsockname()[1]
hp = subprocess.Popen([exe, "serve", "--workspace", ws, "--http-port", str(hport)], env=env,
                      stderr=subprocess.PIPE, text=True)
for line in hp.stderr:
    if "MCP endpoint" in line:
        break

def hcall(i, method, params=None, sse=False, token=tok):
    c = http.client.HTTPConnection("127.0.0.1", hport, timeout=600)
    h = {"Content-Type": "application/json", "Authorization": f"Bearer {token}",
         "Accept": "application/json, text/event-stream" if sse else "application/json"}
    c.request("POST", "/mcp", json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}}), h)
    r = c.getresponse()
    return r.status, r.getheader("Content-Type"), r.read().decode()

assert hcall(1, "tools/list", token="x" * 64)[0] == 401
code, ctype, body = hcall(2, "initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                            "clientInfo": {"name": "h", "version": "0"}})
assert code == 200 and "application/json" in ctype, body
code, ctype, body = hcall(3, "tools/call", {"name": "add_primitive", "arguments": {"kind": "torus", "name": "Ring"}})
assert '"isError":false' in body, body
code, ctype, body = hcall(4, "tools/call", {"name": "render", "_meta": {"progressToken": "h1"},
                          "arguments": {"output": "renders/http.png", "engine": "workbench", "width": 64, "height": 64}}, sse=True)
assert "text/event-stream" in ctype and "notifications/progress" in body and '"id":4' in body, body
code, ctype, body = hcall(5, "tools/call", {"name": "list_objects", "arguments": {}})
assert "Ring" in body, body
hp.terminate(); hp.wait(timeout=30)
print(f"SESSION CHECK PASS in {time.time() - t0:.1f} s")
