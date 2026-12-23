"""An artist and an AI take turns on one scene, through the server and in files on disk.

    BLENDER_PATH=... python3 tests/editable_e2e.py target/debug/blender-gpu-mcp OUT_DIR [valley|moor] [--pictures]

Every change by hand is made by tests/editable/hands.py in a Blender that has never seen the add-on, and every result
is read by tests/editable/readback.py in another. The order is the first proof the brief asks for:

  paint the bridge, move the lantern > two widths in one camera > accept one without its light > adjust a railing by
  hand > move the bank, more blossom > undo only that > redo > save > continue in a Blender without the server.

The steps by hand are a script. Nothing here says an artist has tried or liked it.
Writes proof.json with every number it checked. Uses only the standard library.
"""
# proof: {exe} {ws}
import json
import os
import shutil
import subprocess
import sys
import time

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
only = [a for a in sys.argv[3:] if not a.startswith("--")]
pictures = "--pictures" in sys.argv
os.makedirs(ws, exist_ok=True)
here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "editable")
blender = os.environ["BLENDER_PATH"]
n, sent, asked, server = 0, [], [], None


def start():
    global server
    server = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "editable"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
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
    r = rpc("tools/call", {"name": tool_name, "arguments": args})["result"]
    text = r["content"][0]["text"]
    if bool(r.get("isError")) == ok:
        raise SystemExit(f"{tool_name}: expected {'success' if ok else 'a refusal'}, got: {text[:1500]}")
    print(f"{'ok ' if ok else 'err'} {tool_name} {sent[-1][2]:.1f} s: {text.splitlines()[0][:150]}", flush=True)
    return json.loads(text[text.index("{"):]) if ok else text


def stop():
    server.stdin.close()
    server.wait(60)


def alone(script, *args):
    """Blender by itself: factory settings, no add-on, no server."""
    r = subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1", "-P", os.path.join(here, script), "--", *args], capture_output=True, text=True, timeout=600)
    if r.returncode:
        raise SystemExit(f"{script} {args}: {(r.stdout + r.stderr)[-2500:]}")


def read(blend):
    out = os.path.join(ws, os.path.basename(blend) + ".json")
    alone("readback.py", os.path.join(ws, blend), out)
    with open(out) as f:
        return json.load(f)


def answers(conflicts):
    """This artist wants the ground kept under what they placed, and their picture kept clear. Nothing else may be asked."""
    say = {"ground_moves_under": "hold", "hides_your_shot": "clear"}
    assert all(say.get(c["kind"]) in c["choices"] for c in conflicts), conflicts
    asked.extend(c["say"] for c in conflicts)
    assert not any("Koi" in c["say"] for c in conflicts), "a fish does not stand"
    return {c["id"]: say[c["kind"]] for c in conflicts}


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


def same(before, after, names, keys):
    """The named objects are the same in both files, by the reader's own hashes."""
    for q in names:
        for k in keys:
            assert before["objects"][q].get(k) == after["objects"][q].get(k), f"{q} {k} changed"


VALLEY = {
    "world": "Vale", "plants": "cherry",
    "change": {"seed": 11, "size": 150, "resolution": 513, "season": "spring", "ground": {"relief": 5, "feature_size": 34},
               "hills": [{"id": "back", "at": [-20, 52], "radius": 40, "height": 15}, {"id": "right", "at": [46, 22], "radius": 34, "height": 11}, {"id": "left", "at": [-52, 6], "radius": 32, "height": 10}],
               "streams": [{"id": "brook", "points": [[10, 76], [6, 40], [2, 20], [-3, 9], [1, -3], [-1, -14], [-8, -36], [-12, -76]], "width": 3.4, "depth": 0.7, "bank": 3.4}],
               "bridges": [{"id": "bridge", "from": [-5.6, -3.2], "to": [6.4, -3.2], "width": 2.0, "rise": 1.1}],
               "paths": [{"id": "walk", "points": [[-24, -12], [-12, -5], [-5.6, -3.2]], "width": 1.5}, {"id": "on", "points": [[6.4, -3.2], [14, -1], [26, 6]], "width": 1.5}],
               "light": {"elevation": 32, "direction": 140, "strength": 3.2, "warmth": 0.25},
               "layers": [{"id": "cherry", "kind": "blossom", "density": 0.015, "spacing": 5.5, "shore": [3.4, 60], "size": 6.5},
                          {"id": "rocks", "kind": "rock", "density": 1.7, "spacing": 0.5, "shore": [-0.5, 0.6], "scale": [0.35, 1.5]},
                          {"id": "reeds", "kind": "reed", "density": 1.8, "spacing": 0.42, "shore": [-0.25, 0.9], "clump": 0.4},
                          {"id": "grass", "kind": "grass", "density": 9, "spacing": 0.2, "shore": [0.3, 20], "scale": [0.35, 0.85]}]},
    "lantern": ("-7.2,-5.4", "-7.6,-1.2", "8.4,-5.6"), "camera": "-9,-21,3.4,1,4,1.5",
    "widths": {"slim": 1.5, "wide": 2.6}, "more": {"id": "cherry", "bloom": 2, "density": 0.018},
}
MOOR = {
    "world": "Moor", "plants": "birches",
    "change": {"seed": 407, "size": 90, "resolution": 257, "season": "autumn", "ground": {"relief": 9, "feature_size": 22},
               "hills": [{"id": "tor", "at": [24, 26], "radius": 24, "height": 12}],
               "streams": [{"id": "beck", "points": [[-46, 14], [-20, 6], [-4, 2], [10, -6], [46, -12]], "width": 2.4, "depth": 0.5, "bank": 2.6}],
               "bridges": [{"id": "crossing", "from": [-3.5, -3.5], "to": [-1.0, 7.2], "width": 1.4, "rise": 0.5}],
               "paths": [{"id": "track", "points": [[-14, -26], [-6, -14], [-3.5, -3.5]], "width": 1.1}],
               "light": {"elevation": 21, "direction": -60, "strength": 2.4, "warmth": 0.4},
               "layers": [{"id": "birches", "kind": "broadleaf", "density": 0.03, "spacing": 3, "shore": [2.5, 40], "size": 5},
                          {"id": "stones", "kind": "rock", "density": 0.5, "spacing": 0.8, "shore": [-0.4, 6], "scale": [0.4, 1.8]},
                          {"id": "tussocks", "kind": "grass", "density": 6, "spacing": 0.25, "shore": [0.3, 25], "scale": [0.5, 1.1]}]},
    "lantern": ("-5.6,-5.0", "-0.9,-5.4", "1.8,8.6"), "camera": "-14,-9,4.0,-2,2,0.8",
    "widths": {"narrow": 1.1, "broad": 2.0}, "more": {"id": "birches", "density": 0.06},
}


FAULTS = ("railing", "paint", "key", "lantern", "camera", "twin", "view")


def proof(case):
    w, bridge, stream, plants = case["world"], case["change"]["bridges"][0]["id"], case["change"]["streams"][0]["id"], case["plants"]
    low = w.lower()
    asked.clear()
    fact = {"world": w, "made_by": "a script standing in for an artist"}
    start()
    tool("reset_scene")
    change(w, change=case["change"])
    tool("save_blend", output=f"{low}/0-made.blend")
    stop()

    def by_hand(src, dst, *steps):
        alone("hands.py", os.path.join(ws, low, src), os.path.join(ws, low, dst), *steps)

    # 1. The artist furnishes, paints and moves things in their own Blender, and saves.
    by_hand("0-made.blend", "1-artist.blend", f"furnish:{case['lantern'][0]}:{case['camera']}", "paint", f"lantern:{case['lantern'][1]}")
    artist = read(f"{low}/1-artist.blend")
    names = artist["objects"]
    own = [q for q in names if "Lantern" in q or q.startswith("Koi") or q == "Shot Camera"]
    assert len(own) == 6, own
    deck, left = (next(q for q in names if q.endswith(t)) for t in ("deck", "rail left"))
    everything = ("place", "keys", "shape", "materials", "paint", "light", "lens")
    start()
    opened = tool("open_blend", path=f"{low}/1-artist.blend")
    assert opened["worlds_you_can_edit"] == [w] and opened["camera"] == "Shot Camera"

    # 2. Two widths, each with a light of its own, from the artist's camera. Nothing changes.
    dusk = {"elevation": 5, "strength": 1.6, "warmth": 0.95}
    options = {k: {"bridges": [{"id": bridge, "width": v}], "light": dusk} for k, v in case["widths"].items()}
    rows = [{"name": k, "change": v} for k, v in options.items()]
    for row in rows:
        row["resolve"] = answers(tool("world_plan", world=w, change=row["change"])["conflicts"])
    shown = tool("world_options", world=w, folder=low, width=960 if pictures else 480, engine="cycles", samples=16 if pictures else 6, options=rows)
    assert shown["camera"] == "Shot Camera" and not any(o.get("conflicts") for o in shown["options"])
    looks = [open(os.path.join(ws, o["image"]), "rb").read() for o in shown["options"]]
    assert len(set(looks)) == 3
    tool("save_blend", output=f"{low}/2-after-options.blend")
    untouched = read(f"{low}/2-after-options.blend")
    assert untouched["objects"] == artist["objects"] and untouched["plants"] == artist["plants"] and untouched["sky"] == artist["sky"], "showing options changed the scene"

    # 3. Take the wider one, turn its light down.
    pick = list(options)[-1]
    plan, _ = change(w, change=options[pick], without=["light"])
    assert not any("light" in q for q in [*plan["update"], *plan["create"]]), plan["update"]
    tool("save_blend", output=f"{low}/3-accepted.blend")
    accepted = read(f"{low}/3-accepted.blend")
    same(artist, accepted, own, everything)
    same(artist, accepted, [q for q in names if q.endswith("sun")], everything)
    assert accepted["sky"] == artist["sky"]
    got = accepted["objects"][deck]["across"]
    fact["bridge_deck_m"] = [artist["objects"][deck]["across"], got]
    want = case["widths"][pick] - case["change"]["bridges"][0]["width"]
    assert abs(got - artist["objects"][deck]["across"] - want) < 0.02, f"deck {got}"
    assert accepted["objects"][deck]["materials"] == artist["objects"][deck]["materials"], "the paint was lost"
    stop()

    # 4. The artist adjusts one railing, and raises a mound.
    by_hand("3-accepted.blend", "4-railing.blend", "railing", f"sculpt:{case['lantern'][2]}")
    railing = read(f"{low}/4-railing.blend")
    start()
    tool("open_blend", path=f"{low}/4-railing.blend")

    # 5. The bank moves, and there is more blossom, or in the second scene more trees. The railing, paint, lantern, camera and koi stay.
    move = {"streams": [{"id": stream, "shift": [-0.5, 0.1]}], "layers": [case["more"]]}
    plan, _ = change(w, change=move)
    stats = plan["plants"][plants]
    fact["trees"], fact["notes"] = stats, plan["notes"]
    tool("save_blend", output=f"{low}/5-moved.blend")
    moved = read(f"{low}/5-moved.blend")

    def kept(after):
        """All of it the artist's: nothing of theirs differs, no id twice, and the bridge shows as much as before."""
        same(railing, after, [*own, left], everything)
        assert after["objects"][deck]["materials"] == railing["objects"][deck]["materials"], "paint changed"
        assert after["ids_repeated"] == 0, "an id is there twice"
        view = [round(sum(r["seen"].get(q, 0) for q in spans), 4) for r in (artist, railing, after)]
        assert view[0] > 0.01 and view[2] > 0.8 * view[1], f"the bridge is hidden {view}"
        return view

    spans = [q for q in names if f" {bridge} " in q]
    fact["bridge_share_of_picture"] = kept(moved)  # the camera may be where it was, and yet not show what it did
    fact["faults_caught"] = {}
    for fault in FAULTS if case is VALLEY else ():
        by_hand("5-moved.blend", f"fault-{fault}.blend", f"fault:{fault}")
        try:
            kept(read(f"{low}/fault-{fault}.blend"))
        except AssertionError as e:
            fact["faults_caught"][fault] = str(e)
        else:
            raise SystemExit(f"the checks did not notice the fault {fault}")
    ground = next(q for q in names if q.endswith("ground"))
    assert moved["objects"][ground]["shape"] != railing["objects"][ground]["shape"], "the bank did not move"
    assert stats["added"] > 0, stats
    fact["tree_vertices"] = [sum(v for q, v in r["stored"].items() if f" {plants} " in q) for r in (railing, moved)]
    if "bloom" in case["more"]:
        fact["blossoms_and_leaves"] = [sum(v for q, v in r["leaves"].items() if f" {plants} " in q) for r in (railing, moved)]
        assert fact["blossoms_and_leaves"][1] > 1.5 * fact["blossoms_and_leaves"][0], fact["blossoms_and_leaves"]
    tool("world_apply", ok=False, world=w, plan="0" * 16, change={"seed": 5})  # a plan that is not this one
    again = tool("world_apply", world=w, plan=plan["plan"], change=move, resolve=plan["resolve"])  # the same call twice
    assert again.get("already_applied"), again

    # 6. Undo only that, then make it again.
    plan, _ = change(w, undo=True)
    assert not plan["resolve"], "undo asked about something"
    tool("save_blend", output=f"{low}/6-undone.blend")
    undone = read(f"{low}/6-undone.blend")
    differ = [q for q in railing["objects"] if undone["objects"].get(q) != railing["objects"][q]]
    fact["objects_different_after_undo"] = differ
    assert not differ and set(undone["objects"]) == set(railing["objects"]) and undone["plants"] == railing["plants"], differ
    change(w, redo=True)
    tool("save_blend", output=f"{low}/7-redone.blend")
    redone = read(f"{low}/7-redone.blend")
    differ = [q for q in moved["objects"] if redone["objects"].get(q) != moved["objects"][q]]
    fact["objects_different_after_redo"] = differ
    assert not differ and redone["plants"] == moved["plants"], differ
    stop()

    # 7. The AI is gone. The file is moved to another folder and someone else carries on in plain Blender.
    away = os.path.join(ws, low, "handed-over")
    os.makedirs(away, exist_ok=True)
    shutil.copy(os.path.join(ws, low, "7-redone.blend"), os.path.join(away, "scene.blend"))
    alone("hands.py", os.path.join(away, "scene.blend"), os.path.join(away, "scene-2.blend"), f"after:{case['lantern'][2]}")
    second = read(f"{low}/handed-over/scene-2.blend")
    assert "Second Lantern" in second["objects"] and second["objects"]["Koi 2"]["keys"] != redone["objects"]["Koi 2"]["keys"]
    assert second["ids_repeated"] == 0 and all(q["ids_unique"] and q["drawn"] == len(q["at"] or [0] * q["drawn"]) for q in second["plants"].values())
    start()
    tool("open_blend", path=f"{low}/handed-over/scene-2.blend")
    plan = tool("world_plan", world=w, change={})
    assert not plan["update"] and not plan["create"] and not plan["conflicts"], "the second artist's work would be written over"
    state = tool("world_state", world=w)
    assert next(q for q in state["parts"] if q["id"] == f"{bridge}.rail_left")["edited"], state["parts"]
    tool("world_own", world=w, action="protect", id=f"{bridge}.rail_right")
    plan = tool("world_plan", world=w, change={"bridges": [{"id": bridge, "times": {"width": 1.1}}]})
    assert f"{bridge}.rail_right:shape" in {q["id"] for q in plan["conflicts"]}, plan["conflicts"]
    tool("world_own", ok=False, world=w, action="protect", id="nothing")
    tool("open_blend", ok=False, path=f"{low}/not-there.blend")
    stop()
    fact.update(questions=sorted(set(asked)), objects_kept=[*own, left], plants={k: v["drawn"] for k, v in second["plants"].items()}, options=[o.get("image") for o in shown["options"]])
    return fact


results = [proof(c) for c in (VALLEY, MOOR) if not only or c["world"].lower() in only or ("valley" if c is VALLEY else "moor") in only]
edits = [(b, s) for name, b, s in sent if name in ("world_plan", "world_apply")]
report = {"scenes": results, "calls": [{"tool": a, "bytes": b, "seconds": round(s, 3)} for a, b, s in sent if a], "largest_request_bytes": max(b for b, _ in edits)}
with open(os.path.join(ws, "proof.json"), "w") as f:
    json.dump(report, f, indent=1)
print(json.dumps(results, indent=1))
print("ALL OK")
