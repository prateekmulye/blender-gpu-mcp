"""How the end to end tests of editable worlds talk to the server and to Blender. Standard library only."""
import json
import os
import subprocess
import time

here = os.path.dirname(os.path.abspath(__file__))
exe = ws = server = None
n, sent, asked, said = 0, [], [], ""  # said: the last answer in full
SAY = {"ground_moves_under": "hold", "hides_your_shot": "clear"}  # this artist wants the ground kept under what they placed, and their picture kept clear


def start(toolsets="editable"):
    global server
    server = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", toolsets], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "proof", "version": "1"}})


def rpc(method, params):
    global n
    n += 1
    line = json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params}) + "\n"
    t = time.perf_counter()
    server.stdin.write(line)
    server.stdin.flush()
    while True:
        m = json.loads(server.stdout.readline())
        if m.get("id") == n:
            sent.append((params.get("name"), len(line), time.perf_counter() - t))
            return m


def tool(tool_name, ok=True, **args):
    global said
    if tool_name == "open_blend" and os.path.basename(exe) == "in_window.py":
        args.setdefault("discard", True)  # a window never drops unsaved work unless it is told to
    r = rpc("tools/call", {"name": tool_name, "arguments": args})["result"]
    text = said = r["content"][0]["text"]
    if bool(r.get("isError")) == ok:
        raise SystemExit(f"{tool_name}: expected {'success' if ok else 'a refusal'}, got: {text[:1500]}")
    print(f"{'ok ' if ok else 'err'} {tool_name} {sent[-1][2]:.1f} s: {text.splitlines()[0][:150]}", flush=True)
    return json.loads(text[text.index("{"):]) if ok else text


def stop():
    server.stdin.close()
    server.wait(60)


def alone(script, *args):
    """Blender by itself: factory settings, no add-on, no server."""
    r = subprocess.run([os.environ["BLENDER_PATH"], "-b", "--factory-startup", "--python-exit-code", "1", "-P", os.path.join(here, script), "--", *args], capture_output=True, text=True, timeout=600)
    if r.returncode:
        raise SystemExit(f"{script} {args}: {(r.stdout + r.stderr)[-2500:]}")


def read(blend, script="readback.py"):
    out = os.path.join(ws, os.path.basename(blend) + ".json")
    alone(script, os.path.join(ws, blend), out)
    with open(out) as f:
        return json.load(f)


def answers(conflicts):
    """Nothing but what this artist has an answer for may be asked."""
    assert all(SAY.get(c["kind"]) in c["choices"] for c in conflicts), conflicts
    asked.extend(c["say"] for c in conflicts)
    return {c["id"]: SAY[c["kind"]] for c in conflicts}


def change(world, **ask):
    """What a client does: look at the plan, pass on its question, then make exactly that."""
    plan = tool("world_plan", world=world, **ask)
    if plan["conflicts"]:
        tool("world_apply", ok=False, world=world, plan=plan["plan"], **ask)  # nothing is written before the answer
        ask["resolve"] = answers(plan["conflicts"])
        plan = tool("world_plan", world=world, **ask)
    assert not plan["conflicts"], plan["conflicts"]
    plan["resolve"] = ask.get("resolve", {})
    return plan, tool("world_apply", world=world, plan=plan["plan"], **ask)
