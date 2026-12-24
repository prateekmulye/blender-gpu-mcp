"""Every tool in every mode, checked against its own card. No scene is opened.

  python3 tests/tool_cards.py EXE

The cards (`blender-gpu-mcp catalog`) are the one source of tool help. For every tool this makes a
wrong call through the real server and reads the refusal, fetches the card an agent would read, and
compares it with what the server lists. Then it lists the tools over stdio, HTTP, live mode, a fixed
list and compact mode.
"""
# proof: {exe}
import http.client
import json
import os
import re
import socket
import subprocess
import sys
import tempfile

exe = os.path.abspath(sys.argv[1])
cards = {c["tool"]: c for c in json.loads(subprocess.run([exe, "catalog"], stdout=subprocess.PIPE, check=True, text=True).stdout)}
HELLO = ("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "cards", "version": "1"}})


def ask(flags, requests, env=None):
    """Replies in order, and the notifications in between."""
    with tempfile.TemporaryDirectory() as ws:
        lines = "".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": m, "params": p}) + "\n" for i, (m, p) in enumerate(requests))
        r = subprocess.run([exe, "serve", "--workspace", ws, *flags], input=lines, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, check=True, env=env)
    seen = [json.loads(x) for x in r.stdout.splitlines()]
    return [next(s for s in seen if s.get("id") == i) for i in range(len(requests))], [s["method"] for s in seen if "method" in s]


def call(tool, args):
    return "tools/call", {"name": tool, "arguments": args}


def said(reply):
    if "error" in reply:
        return True, reply["error"]["message"]
    r = reply["result"]
    return bool(r.get("isError")), r["content"][0]["text"]


def names(reply):
    return [t["name"] for t in reply["result"]["tools"]]


# 1. The list, the cards and the notes agree on every tool.
(_, everything), _ = ask(["--toolsets", "all"], [HELLO, ("tools/list", {})])
schemas = {t["name"]: t for t in everything["result"]["tools"]}
assert set(schemas) == set(cards), set(schemas) ^ set(cards)
for t, c in cards.items():
    assert set(c["args"]) == set(schemas[t]["inputSchema"].get("properties", {})), t
    assert schemas[t]["annotations"]["readOnlyHint"] <= (not c["changes_scene"]), t
made, opened = (cards[t]["example"]["name"] for t in ("cutout", "cutout_load"))
assert made == opened, f"the example of cutout makes {made}, the one of cutout_load opens {opened}"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import catalog

with tempfile.TemporaryDirectory() as ran:  # three tools in a row are shown on one and the same thing
    row = [("asset_publish", {"name": "a", "version": 1, "collection": "Rig A"}), ("asset_publish", {"name": "rig", "version": 1})]
    row += [(t, {"name": n, "version": 1}) for t in ("asset_link", "asset_override") for n in ("a", "rig")]
    with open(os.path.join(ran, "x.jsonl"), "w", encoding="utf-8") as f:
        f.writelines(json.dumps({"tool": t, "args": a, "ok": True, "gives": []}) + "\n" for t, a in row)
    shown = catalog.pick(ran, cards)
    assert {c["example"]["name"] for c in shown.values()} == {"rig"}, shown
print(f"{len(cards)} cards match what the server lists")

# 2. A wrong call to each tool is refused before Blender starts, and the refusal names what was wrong.
# (run_tool passes loose settings on to the tool it runs, so it needs one to refuse them.)
wrong = [call(t, {"no_such_setting": 1, **({"tool": "list_objects"} if t == "run_tool" else {})}) for t in cards]
missing = [t for t, s in schemas.items() if s["inputSchema"].get("required")]
replies, _ = ask(["--toolsets", "all"], [HELLO, *wrong, *(call(t, {}) for t in missing)])
silent = [t for t, r in zip(cards, replies[1:]) if not said(r)[0] or "no_such_setting" not in said(r)[1]]
assert not silent, silent
silent = [t for t, r in zip(missing, replies[1 + len(wrong):])
          if not said(r)[0] or not any(k in said(r)[1] for k in schemas[t]["inputSchema"]["required"])]
assert not silent, silent
print(f"{len(wrong)} unknown settings and {len(missing)} missing ones refused by name")

# 3. An agent on the default list can read the card of a tool that is off.
replies, _ = ask([], [HELLO, *(call("guide", {"topic": t}) for t in cards)])
thin = [t for t, r in zip(cards, replies[1:]) if said(r)[0] or not re.search(rf"^{t} \(", said(r)[1]) and t not in ("guide",)]
assert not thin, thin
longest = max(len(said(r)[1]) for r in replies[1:])
assert longest < 24_000, longest
print(f"{len(cards)} cards read through guide, the longest {longest} characters")

# 4. The same default list over stdio, live mode and HTTP; more tools when asked, with a notice.
(_, default, _, more), notes = ask([], [HELLO, ("tools/list", {}), call("toolsets", {"enable": ["animation"]}), ("tools/list", {})])
core = [t for t, c in cards.items() if c["owner"] == "core"]
assert names(default) == core, names(default)
assert set(names(more)) == {t for t, c in cards.items() if c["owner"] in ("core", "animation")}
assert "notifications/tools/list_changed" in notes, notes
default_bytes = len(json.dumps(default["result"]["tools"], separators=(",", ":"), ensure_ascii=False).encode())
assert default_bytes < 25_000, f"the default list grew to {default_bytes} bytes"
(_, live), _ = ask(["--live"], [HELLO, ("tools/list", {})])
assert live["result"] == default["result"]
with tempfile.TemporaryDirectory() as home, socket.socket() as s:
    env = {**os.environ, "HOME": home, "XDG_CONFIG_HOME": os.path.join(home, ".config")}
    subprocess.run([exe, "token"], env=env, check=True, stdout=subprocess.DEVNULL)
    token = next(open(os.path.join(d, "token")).read().strip() for d, _s, f in os.walk(home) if "token" in f)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    server = subprocess.Popen([exe, "serve", "--workspace", home, "--http-port", str(port)], env=env, stderr=subprocess.PIPE, text=True)
    web = []
    try:
        next(line for line in server.stderr if "MCP endpoint" in line)
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        for i, (m, p) in enumerate([HELLO, ("tools/list", {}), call("edit_keys", {"do": "move"}), call("find_tools", {"task": "retime animation"})]):
            c.request("POST", "/mcp", json.dumps({"jsonrpc": "2.0", "id": i, "method": m, "params": p}),
                      {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "Authorization": f"Bearer {token}"})
            body = c.getresponse().read().decode()
            web.append(json.loads(body if body.startswith("{") else body.split("data: ", 1)[1].split("\n")[0]))
    finally:
        server.terminate()
        server.wait()
# HTTP clients may not hear about changes, so they also get run_tool, and may call what is not listed.
assert [t for t in web[1]["result"]["tools"] if t["name"] != "run_tool"] == default["result"]["tools"]
assert "run_tool" in names(web[1]) and "run_tool" in web[0]["result"]["instructions"]
assert said(web[2])[0] and "targets" in said(web[2])[1], said(web[2])  # refused for its arguments, not for being off
assert "edit_keys" in said(web[3])[1] and "(off" not in said(web[3])[1]
print(f"the default list is the same over stdio, live mode and HTTP (plus run_tool): {len(core)} tools, {default_bytes} bytes")

# 5. A fixed list never grows, whatever is asked for. Compact reaches everything through run_tool.
keep = "blender_status,list_objects,find_tools"
(_, fixed, enable, still, off), _ = ask(["--tools", keep], [HELLO, ("tools/list", {}), call("toolsets", {"enable": ["animation"]}), ("tools/list", {}), call("add_primitive", {"kind": "cube", "name": "A"})])
assert set(names(fixed)) == set(names(still)) == set(keep.split(",")), names(still)
assert said(off)[0] and said(enable)[0], said(off)
(_, small, reach, refuse), _ = ask(["--compact"], [HELLO, ("tools/list", {}), call("run_tool", {"tool": "guide", "args": {"topic": "edit_keys"}}), call("run_tool", {"tool": "edit_keys", "args": {"do": "move"}})])
assert len(names(small)) < 8 and not said(reach)[0] and said(refuse)[0] and "targets" in said(refuse)[1]
print(f"a fixed list of {len(names(fixed))} stayed fixed; compact lists {len(names(small))} and reaches the rest")
print("TOOL CARDS OK")
