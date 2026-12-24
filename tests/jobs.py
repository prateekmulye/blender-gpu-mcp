"""Long work in the background, two apps on one folder, and clients that go away, in real Blender.

    BLENDER_PATH=... python3 tests/jobs.py target/debug/blender-gpu-mcp OUT_DIR [part ...]

Parts: render (ask, wait, stop, continue), bake (killed in the middle, found again by its id), leave
(the client goes, the job goes on; the next client takes over), cancel (a call taken back), minutes
(a time limit), now (Blender closed at once), two (a second app on the same folder). Linux and macOS."""
# proof: {exe} {ws}
import json
import os
import re
import sys
import time

from faults import Server, top

LAST = 40
CALL = {"frames": "out/f_", "start": 1, "end": LAST, "width": 320, "height": 200, "samples": 16, "engine": "cycles", "device": "cpu"}


def scene(s):
    s.tool("reset_scene")
    s.tool("add_primitive", kind="cube", name="Box", location=[0, 0, 3], size=1)
    s.tool("add_light", kind="sun", name="Sun", energy=3)
    s.tool("keyframe", name="Box", frame=1, location=[-3, 0, 1])
    s.tool("keyframe", name="Box", frame=LAST, location=[3, 0, 1])
    s.tool("set_camera", location=[0, -14, 5], target=[0, 0, 1.5])


def serve(ws):
    return Server(ws, "--toolsets", "all")


def job(s, action, **args):
    return s.data("job", action=action, **args)


def pictures(s):
    d = os.path.join(s.ws, "out")
    return sorted(f for f in os.listdir(d) if f.endswith(".png")) if os.path.isdir(d) else []


def until(what, ready, seconds=120):
    end = time.time() + seconds
    while time.time() < end:
        if ready():
            return
        time.sleep(0.05)
    raise AssertionError(f"never happened: {what}")


def baked(s):
    """The frame a running bake is at. A fast computer passes a given frame between two looks, so compare, never match."""
    at = re.search(r"frame (\d+) of", job(s, "status").get("at", ""))
    return int(at[1]) if at else 0


def result(j):
    return json.loads(j["result"][j["result"].index("{"):])


def finished(s, **args):
    for _ in range(12):
        j = job(s, "wait", seconds=50, **args)
        if j["state"] != "running":
            return j
    raise AssertionError(j)


def render():
    s = serve("render")
    scene(s)
    t = time.time()
    first = job(s, "start", tool="render_animation", args=CALL)
    assert first["state"] == "running" and time.time() - t < 2, first
    until("five pictures", lambda: len(pictures(s)) >= 5)
    t = time.time()
    seen = job(s, "status")
    asked = time.time() - t
    print(f"render: asked while it works, answered in {asked * 1000:.0f} ms: {seen}")
    assert asked < 1 and seen["state"] == "running" and f"of {LAST}" in seen["at"], seen
    assert job(s, "start", tool="render_animation", args=CALL)["job"] == first["job"]
    said = s.tool("transform", ok=False, name="Box", move_by=[1, 0, 0])
    assert "Nothing was done" in said and first["job"] in said, said
    assert "render_animation" in s.tool("guide", topic="render_animation")  # what needs no scene still answers
    stopped = job(s, "stop")
    kept = len(pictures(s))
    print(f"render: stopped with {kept} of {LAST} pictures: {stopped}")
    assert stopped["state"] == "stopped" and 5 <= kept < LAST, stopped
    assert "Box" in s.names()  # the scene is free again
    again = job(s, "continue", job=first["job"])
    assert again["job"] != first["job"], again
    done = finished(s)
    r = result(done)
    print(f"render: continued, {r['written']} rendered and {r.get('kept')} kept")
    assert (r["kept"], r["written"]) == (kept, LAST - kept) and len(pictures(s)) == LAST, done
    s.tool("transform", name="Box", move_by=[0, 0, 1])
    assert "is quick" in s.tool("job", ok=False, action="start", tool="list_objects", args={})
    assert "width" in s.tool("job", ok=False, action="start", tool="render_animation", args={**CALL, "width": 1})
    s.close()


def falling(s):
    s.tool("reset_scene")
    s.tool("add_primitive", kind="plane", name="Ground", size=12)
    s.tool("rigid_body", name="Ground", type="passive")
    s.tool("add_primitive", kind="plane", name="Sheet", location=[0, 0, 3], size=2)
    s.tool("mesh_edit", object="Sheet", steps=[{"op": "subdivide", "cuts": 30}, {"op": "subdivide", "cuts": 1}])
    s.tool("cloth", name="Sheet")


def bake():
    call = {"tool": "bake_physics", "args": {"frames": [1, 60]}}
    s = serve("bake")
    falling(s)
    whole = finished(s, job=job(s, "start", **call)["job"])
    assert whole["state"] == "done", whole
    s.tool("bake_physics", frames=[1, 60], free=True)
    before = s.names()
    mine = job(s, "start", **call)["job"]
    until("a third of the bake", lambda: 15 <= baked(s) < 50)
    s.kill()
    s = serve("bake")
    found = job(s, "status", job=mine)
    print(f"bake: killed, and a new session finds {found}")
    assert found["state"] == "interrupted" and "from its start" in found["next"], found
    assert s.names() == before
    job(s, "continue", job=mine)
    done = finished(s)
    a, b = result(whole)["at_last_frame"], result(done)["at_last_frame"]
    print(f"bake: never stopped {a}, killed and continued {b}")
    assert done["state"] == "done" and a == b, (a, b)
    s.close()


def leave():
    s = serve("leave")
    scene(s)
    mine = job(s, "start", tool="render_animation", args=CALL)["job"]
    until("three pictures", lambda: len(pictures(s)) >= 3)
    s.p.stdin.close()  # the client hangs up; the job goes on
    n = len(pictures(s))
    until("more pictures without a client", lambda: len(pictures(s)) >= n + 4)
    nxt = serve("leave")
    found = job(nxt, "status", job=mine)
    kept = len(pictures(nxt))
    print(f"leave: {n} pictures when the client left, {kept} when the next one took over: {found}")
    assert found["state"] == "stopped" and n + 4 <= kept < LAST, found
    assert s.p.wait(timeout=30) == 0
    job(nxt, "continue")
    done = finished(nxt)
    assert (result(done)["kept"], result(done)["written"]) == (kept, LAST - kept), done
    # Nobody comes: it is finished anyway, and found later.
    nxt.tool("transform", name="Box", scale=[1, 1, 2])
    last = job(nxt, "start", tool="render_animation", args=CALL)["job"]
    nxt.p.stdin.close()
    nxt.p.wait(timeout=600)  # it stays until all the pictures are there, which takes minutes on a busy computer
    s = serve("leave")
    found = job(s, "status", job=last)
    assert found["state"] == "done" and result(found)["written"] == LAST, found
    s.close()


def cancel():
    s = serve("cancel")
    scene(s)
    def say(m):
        s.p.stdin.write(json.dumps({"jsonrpc": "2.0", **m}) + "\n")
        s.p.stdin.flush()
    say({"id": "long", "method": "tools/call", "params": {"name": "render_animation", "arguments": CALL}})
    until("three pictures", lambda: len(pictures(s)) >= 3)
    t = time.time()
    assert s.send("ping", {}, "alive")["result"] == {}
    alive = time.time() - t
    say({"method": "notifications/cancelled", "params": {"requestId": "other"}})  # not this call
    n = len(pictures(s))
    until("two more", lambda: len(pictures(s)) >= n + 2)
    say({"method": "notifications/cancelled", "params": {"requestId": "long"}})
    while True:
        m = json.loads(s.p.stdout.readline())
        if m.get("id") == "long":
            break
    kept = len(pictures(s))
    print(f"cancel: a ping took {alive * 1000:.0f} ms during the render; taken back after {kept} pictures: {m['result']['content'][0]['text']}")
    assert alive < 1 and m["result"]["isError"] and kept < LAST, m
    assert s.data("render_animation", **CALL)["kept"] == kept
    s.close()


def minutes():
    s = serve("minutes")
    scene(s)
    slow = {**CALL, "end": 2000, "samples": 64}
    job(s, "start", tool="render_animation", args=slow, minutes=1)
    done = finished(s)
    print(f"minutes: {done['state']} after {done['seconds']} s with {len(pictures(s))} of 2000 pictures")
    assert done["state"] == "stopped" and 59 <= done["seconds"] <= 75, done
    s.close()


def now():
    s = serve("now")
    falling(s)
    s.tool("transform", name="Sheet", move_by=[0.25, 0, 0])
    before = s.data("list_objects", limit=50)["objects"]
    job(s, "start", tool="bake_physics", args={"frames": [1, 2000]})
    until("a bake under way", lambda: baked(s) >= 10)
    t = time.time()
    gone = job(s, "stop", now=True)
    after = s.data("list_objects", limit=50)["objects"]
    print(f"now: {gone['state']} in {time.time() - t:.1f} s, the scene is as before: {after == before}")
    assert gone["state"] == "stopped" and after == before, (gone, before, after)
    s.close()


def two():
    a = serve("two")
    a.tool("reset_scene")
    a.tool("add_primitive", kind="cube", name="FromA")
    b = serve("two")
    said = b.tool("add_primitive", ok=False, kind="cube", name="FromB")
    print(f"two: the second app is told: {said}")
    assert "faults" in said and str(a.p.pid) in said, said
    assert "render_animation" in b.tool("guide", topic="render_animation")
    a.tool("set_camera", location=[0, -8, 3], target=[0, 0, 0])
    # Long enough for a fast computer: the refusal below waits 3 s for the folder, and 40 pictures can be done by then.
    mine = job(a, "start", tool="render_animation", args={**CALL, "end": 400})["job"]
    seen = job(b, "status")  # it may look, but not stop it
    assert (seen["job"], seen["state"]) == (mine, "running"), seen
    assert "already working" in b.tool("job", ok=False, action="stop")
    assert job(a, "stop")["state"] == "stopped"
    a.tool("add_primitive", kind="cube", name="FromA2")
    a.close()
    assert b.names() == ["Camera", "FromA", "FromA2"]  # its turn now, with everything the first one did
    b.tool("add_primitive", kind="cube", name="FromB")
    b.close()
    c = serve("two")
    assert c.names() == ["Camera", "FromA", "FromA2", "FromB"]
    c.close()


if __name__ == "__main__":
    for part in sys.argv[3:] or ["render", "bake", "leave", "cancel", "minutes", "now", "two"]:
        globals()[part]()
        print("ok", part)
