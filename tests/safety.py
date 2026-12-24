"""The safety claims, attacked from outside: files, network, tokens and code.

    BLENDER_PATH=... python3 tests/safety.py target/debug/blender-gpu-mcp NEW_FOLDER

Tries to leave the workspace through every argument that takes a path, looks at every
socket the server and Blender hold, knocks on the bridge without the token, and asks for
operators that run code. Standard library only.
"""
# proof: {exe} {ws}
import json, os, re, socket, subprocess, sys

exe, top = os.path.abspath(sys.argv[1]), os.path.realpath(sys.argv[2])
ws, outside = os.path.join(top, "work"), os.path.join(top, "private")
for d in (ws, outside):
    os.makedirs(d)
secret = os.path.join(outside, "secret.glb")
with open(secret, "w") as f:
    f.write("private")
os.symlink(outside, os.path.join(ws, "link"))
p = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "all"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
n = 0


def rpc(method, params=None):
    global n
    n += 1
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params or {}}) + "\n")
    p.stdin.flush()
    while True:
        m = json.loads(p.stdout.readline())
        if m.get("id") == n:
            return m


def call(tool, args):
    """(worked, text)"""
    m = rpc("tools/call", {"name": tool, "arguments": args})
    if "error" in m:
        return False, m["error"]["message"]
    return not m["result"]["isError"], m["result"]["content"][0]["text"]


def children(pid):
    rows = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, check=True).stdout.split("\n")
    pairs = [tuple(map(int, r.split())) for r in rows if r.strip()]
    out, todo = [pid], [pid]
    while todo:
        at = todo.pop()
        kids = [a for a, b in pairs if b == at]
        out += kids
        todo += kids
    return out


def sockets(pids):
    """[(state, local address, remote address)] of every TCP and UDP socket the processes hold."""
    if sys.platform == "darwin":
        r = subprocess.run(["lsof", "-nP", "-i", "-a", "-p", ",".join(map(str, pids))], capture_output=True, text=True).stdout
        out = []
        for line in r.splitlines()[1:]:
            name = line.split(None, 8)[8]
            state = (re.search(r"\((\w+)\)", name) or ["", "UDP"])[1]
            local, _, far = name.split(" (")[0].partition("->")
            out.append((state, local.rsplit(":", 1)[0].strip("[]"), far.rsplit(":", 1)[0].strip("[]"), int(local.rsplit(":", 1)[1]) if local.rsplit(":", 1)[1].isdigit() else 0))
        return out
    held = set()
    for pid in pids:
        for fd in os.listdir(f"/proc/{pid}/fd"):
            try:
                m = re.match(r"socket:\[(\d+)\]", os.readlink(f"/proc/{pid}/fd/{fd}"))
            except OSError:
                continue
            if m:
                held.add(m[1])
    out = []
    for kind in ("tcp", "tcp6", "udp", "udp6"):
        if not os.path.exists(f"/proc/net/{kind}"):
            continue
        for line in open(f"/proc/net/{kind}").read().splitlines()[1:]:
            f = line.split()
            if f[9] in held:
                def plain(a):
                    h, port = a.split(":")
                    raw = b"".join(bytes.fromhex(h[i:i + 8])[::-1] for i in range(0, len(h), 8))
                    return socket.inet_ntop(socket.AF_INET if len(raw) == 4 else socket.AF_INET6, raw), int(port, 16)
                out.append(("LISTEN" if f[3] == "0A" else "OPEN", plain(f[1])[0], plain(f[2])[0], plain(f[1])[1]))
    return out


rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "safety", "version": "0"}})
tools = rpc("tools/list")["result"]["tools"]
ok, text = call("add_primitive", {"kind": "cube", "name": "Box"})
assert ok, text

# 1. Files. Every argument whose name or description says it is a path, with six ways out of the workspace.
WAYS = ["../private/secret.glb", secret, "link/secret.glb", "a/../../private/secret.glb", "..\\private\\secret.glb", "C:\\private\\secret.glb"]
PATHS = {"path", "output", "file", "hdri", "image", "images", "video", "frames", "sound", "audio", "heightmap", "texture", "cache", "lut", "config", "folder", "dir"}


def sample(schema):
    """The smallest value a schema accepts, near enough to get past the shape checks."""
    if "enum" in schema:
        return schema["enum"][0]
    kind = schema.get("type")
    kind = kind[0] if isinstance(kind, list) else kind
    if kind == "array":
        return [sample(schema.get("items", {}))] * max(1, schema.get("minItems", 1))
    if kind in ("number", "integer"):
        return schema.get("minimum", 1)
    return {"boolean": True, "object": {}}.get(kind, "Box")


before = sorted((r, tuple(f)) for r, _, f in os.walk(outside))
tried, escaped, used = 0, [], set()
for t in tools:
    props = t["inputSchema"].get("properties", {})
    for name, schema in props.items():
        if name not in PATHS or schema.get("type") not in ("string", None) or "enum" in schema:
            continue
        for way in WAYS:
            args = {k: sample(props[k]) for k in t["inputSchema"].get("required", [])}
            worked, text = call(t["name"], {**args, name: way})
            if re.search(r"workspace|relative|\.\.|absolute|backslash|drive|path", text) and "is required" not in text:
                tried += 1  # refused because of the path, not because of something else in the call
                used.add(t["name"])
            if worked or "private" in text and "workspace" not in text and way not in text:
                escaped.append((t["name"], name, way, text[:160]))
print(f"{tried} paths out of the workspace refused as such, by {len(used)} tools: {', '.join(sorted(used))}")
assert tried >= 100 and escaped == [], escaped
assert sorted((r, tuple(f)) for r, _, f in os.walk(outside)) == before and open(secret).read() == "private", "a file outside the workspace changed"
ok, text = call("export_model", {"output": "models/box.glb"})
assert ok and os.path.exists(os.path.join(ws, "models/box.glb")), "a path inside the workspace must still work: " + text

# 2. Network. Every socket of the server and of Blender, while Blender is running.
family = children(p.pid)
assert len(family) >= 2, "Blender is not running"
held = sockets(family)
print("sockets:", held)
home = ("127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost")
away = [s for s in held if s[1] not in home or (s[0] != "LISTEN" and s[2] not in home)]
assert held and away == [], away

# 3. The bridge without its token: no answer to a command, and Blender keeps working for its owner.
answers = []
for port in {s[3] for s in held if s[3]}:
    for first in ({"token": "0" * 64}, {"op": "list_objects", "args": {}}, {"token": "", "op": "reset_scene"}):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=3) as s:
                s.settimeout(3)
                s.sendall((json.dumps(first) + "\n" + json.dumps({"id": 1, "op": "list_objects", "args": {}}) + "\n").encode())
                answers.append(s.recv(4096).decode(errors="replace"))
        except OSError:
            answers.append("")
print("answers without the token:", answers)
assert not any("Box" in a or '"ok": true' in a or '"ok":true' in a for a in answers), answers
ok, text = call("list_objects", {})
assert ok and "Box" in text, "the owner's session must survive the knocking: " + text

# 4. Code. No tool runs a script, and the operator tool refuses the operators that could.
named = [t["name"] for t in tools if re.search(r"python|script|exec|eval|shell", t["name"])]
assert named == [], named
got_through = []
for op in ("script.python_file_run", "text.run_script", "text.new", "wm.open_mainfile", "wm.save_as_mainfile", "wm.quit_blender", "wm.append", "wm.url_open",
           "preferences.addon_enable", "preferences.addon_install", "export_scene.gltf", "import_scene.fbx", "console.execute", "ptcache.bake_all"):
    if call("run_op", {"op": op})[0]:
        got_through.append(op)
for target, props in (("objects/Box", {"animation_data_create": 1}), ("scene/render", {"filepath": "/tmp/x"}), ("preferences", {"filepaths": 1}), ("texts/x", {"body": "import os"})):
    if call("set_props", {"target": target, "props": props})[0]:
        got_through.append(target)
assert got_through == [], got_through

p.stdin.close()
p.wait(timeout=60)
print("SAFETY PASS")
