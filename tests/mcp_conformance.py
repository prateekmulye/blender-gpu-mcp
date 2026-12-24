"""Does the server speak MCP the way the protocol's own test suite expects?

Runs the official conformance suite (github.com/modelcontextprotocol/conformance) with the requirements of
revision 2025-11-25, the newest one this server speaks, over Streamable HTTP. Every message the server sends
is also checked against the revision's JSON schema. The scenarios that fail are listed, each with its reason,
in tests/mcp-conformance/expected-failures.yml. Revision 2026-07-28 is not supported yet: this asks for it
too, and prints the score.

    BLENDER_PATH=... python3 tests/mcp_conformance.py target/debug/blender-gpu-mcp NEW_FOLDER

The suite can't send a bearer token, and this server answers nobody without one. So a small relay stands in
front: it adds the token, and puts the server's port in Host and Origin, which the server checks.
Needs Node 20+. Python's standard library only.
"""
# proof: {exe} {ws}
import atexit, json, os, re, socket, subprocess, sys, tempfile, threading
from pathlib import Path

exe, ws = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
here = Path(__file__).resolve().parent / "mcp-conformance"
if not (here / "node_modules").is_dir():
    subprocess.run(["npm", "ci", "--silent"], cwd=here, check=True)

home = tempfile.mkdtemp(prefix="bgmcp-conformance-")
env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"), APPDATA=home)
subprocess.run([exe, "token"], env=env, check=True, capture_output=True)
token = next(p for p in Path(home).rglob("token") if p.is_file()).read_text().strip()
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
server = subprocess.Popen([exe, "serve", "--workspace", ws, "--http-port", str(port)], env=env, stderr=subprocess.PIPE, text=True)
atexit.register(server.terminate)
assert any("MCP endpoint" in line for line in server.stderr), "the server did not start"
threading.Thread(target=server.stderr.read, daemon=True).start()
front = socket.create_server(("127.0.0.1", 0))
relay_port = front.getsockname()[1]
seen = []


def pour(a, b, keep=None):
    try:
        while data := a.recv(65536):
            if keep is not None:
                keep.append(data)
            b.sendall(data)
    except OSError:
        pass
    try:
        b.shutdown(socket.SHUT_WR)
    except OSError:
        pass


def relay(client):
    head = b""
    while b"\r\n\r\n" not in head:
        data = client.recv(65536)
        if not data:
            return client.close()
        head += data
    head, body = head.split(b"\r\n\r\n", 1)
    head = head.replace(b":%d" % relay_port, b":%d" % port) + b"\r\nAuthorization: Bearer " + token.encode()
    with socket.create_connection(("127.0.0.1", port)) as up:
        up.sendall(head + b"\r\n\r\n" + body)
        threading.Thread(target=pour, args=(client, up), daemon=True).start()
        pour(up, client)
    client.close()


def answer():
    while True:
        try:
            client, _ = front.accept()
        except OSError:
            return
        threading.Thread(target=relay, args=(client,), daemon=True).start()


threading.Thread(target=answer, daemon=True).start()


def suite(revision, *more):
    """Exit code, {scenario: [checks]}"""
    out = Path(home) / revision
    r = subprocess.run(["npx", "--no-install", "conformance", "server", "--url", f"http://localhost:{relay_port}/mcp", "--requirements", revision, "-o", str(out), *more],
                       cwd=here, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    r.stdout = re.sub(r"\x1b\[\d+m", "", r.stdout)
    print(r.stdout[r.stdout.index("=== SUMMARY"):], flush=True)
    return r.returncode, {re.sub(r"^server-|-\d{4}-\d\d-\d\dT.*$", "", f.parent.name): json.loads(f.read_text()) for f in out.glob("*/checks.json")}


failed = lambda checks: [c["id"] for c in checks if c["status"] == "FAILURE"]
code, got = suite("2025-11-25", "--expected-failures", str(here / "expected-failures.yml"))
assert code == 0, "a scenario failed that is not on the list, or one on the list passes now"
clean = sorted(name for name, checks in got.items() if not failed(checks))
print("no failure in:", ", ".join(clean))
for name in ("server-initialize", "ping", "tools-list", "resources-list", "prompts-list", "dns-rebinding-protection"):
    assert name in clean, (name, got.get(name))
schema = [c for checks in got.values() for c in checks if c["id"] == "wire-schema-valid"]
wrong = [c for c in schema if c["status"] != "SUCCESS"]
print(f"{len(schema)} scenarios had their messages checked against the schema of 2025-11-25, {len(wrong)} with a mistake")
assert len(schema) >= 25 and wrong == [], wrong
_, newer = suite("2026-07-28")
print(f"2026-07-28, not supported: {sum(not failed(c) for c in newer.values())} of {len(newer)} scenarios without a failure")
front.close()
server.terminate()
server.wait(timeout=60)
print("CONFORMANCE PASS")
