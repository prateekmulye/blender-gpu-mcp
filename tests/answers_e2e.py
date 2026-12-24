"""The artist answers in Blender: two Blenders open at once, each with hand work that was never saved.

    BLENDER_PATH=... python3 tests/answers_e2e.py target/debug/blender-gpu-mcp [PICTURES_DIR]

Both hold a world of the same name. The assistant proposes a change in the first, and the artist presses the buttons of
the Assistant tab there (desk.py plays the artist; nobody has tried this by hand here). The second must not notice.
"""
# proof: {exe}
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desk import Desk, screen

PICTURES = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else None
SPEC = {"seed": 7, "size": 40, "resolution": 129, "ground": {"relief": 2.0, "feature_size": 30},
        "streams": [{"id": "brook", "points": [[2, 20], [0, 6], [-2, -20]], "width": 2.5, "depth": 0.6, "bank": 2.5}],
        "bridges": [{"id": "bridge", "from": [-5, 8], "to": [6, 8], "width": 1.6}],
        "layers": [{"id": "stones", "kind": "rock", "density": 0.1, "spacing": 0.9}]}
BOTH = {"bridges": [{"id": "bridge", "width": 2.4}], "layers": [{"id": "stones", "density": 0.2}]}

# Everything about how the artist left Blender, and everything in the scene.
LAYOUT = """
c = bpy.context
said = [[[a.type, a.x, a.y, a.width, a.height, bool(a.type == 'VIEW_3D' and a.spaces.active.show_region_ui)] for a in w.screen.areas] for w in c.window_manager.windows]
"""
STATE = """
c = bpy.context
said = [sorted(o.name for o in c.view_layer.objects if o.select_get()), c.view_layer.objects.active.name if c.view_layer.objects.active else None,
        sorted(o.name for o in c.view_layer.objects if o.hide_get()), c.scene.frame_current, c.mode, [round(v, 4) for v in bpy.data.objects['My lamp'].location]]
"""
SCENE = """
import hashlib
h = hashlib.sha256()
for o in sorted(bpy.data.objects, key=lambda o: o.name):
    h.update(repr((o.name, [round(v, 5) for r in o.matrix_world for v in r])).encode())
    if o.type == 'MESH':
        h.update(repr([tuple(v.co) for v in o.data.vertices]).encode())
for k in sorted(bpy.data.collections, key=lambda c: c.name):
    h.update(repr((k.name, str(dict(k.items())))).encode())
said = h.hexdigest()
"""
WIDE = 2.432  # the deck of a bridge 2.4 m wide, with the edges of its planks
WIDTH = "o = next(o for o in bpy.data.objects if str(o.get('bgmcp_part', '')).endswith('/bridge.deck'))\nys = [v.co.y for v in o.data.vertices]\nsaid = round(max(ys) - min(ys), 3)"
A = "import sys\nA = sys.modules['gpu_mcp_bridge.answers']\n"
T0 = time.time()


def check(what, ok, got=""):
    print(f"{time.time() - T0:4.0f} s " + ("ok   " if ok else "FAIL ") + what + ("" if ok else f": {got}"), flush=True)
    if not ok:
        raise SystemExit(1)


def press(d, name, **args):
    """A button, in the 3D view the artist is in. Returns what Blender says to them."""
    call = ", ".join(f"{k}={v!r}" for k, v in args.items())
    return d.artist(A + f"with bpy.context.temp_override(**view()):\n    try:\n        bpy.ops.bgmcp.{name}('INVOKE_DEFAULT', True{', ' + call if call else ''})\n    except RuntimeError:\n        pass\nsaid = A.said()")


def picture(d, name):
    if PICTURES:
        os.makedirs(PICTURES, exist_ok=True)
        time.sleep(3)  # panels slide into place
        d.artist(f"with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):\n    bpy.ops.screen.screenshot(filepath={os.path.join(PICTURES, name + '.png')!r})")


def plan(s, **more):
    return json.loads((lambda t: t[t.index("{"):])(s.do("world_plan", world="Vale", change=BOTH, **more)).split("\nBy hand")[0])


shown = screen("1600x900")
one, two = Desk(sys.argv[1]), Desk(sys.argv[1])
try:
    s1, s2 = one.server(), two.server()
    for s, d in ((s1, one), (s2, two)):
        s.do("list_objects")
        # Without a graphics card, materials in four 3D views take more than 16 GB. This is what a heavy scene does anyway.
        d.artist("import sys\nw = sys.modules['gpu_mcp_bridge.watch']\nw.HEAVY = (1, 1)\nview()['area'].spaces.active.shading.type = 'SOLID'")
        s.do("world_apply", world="Vale", change=SPEC)
    waits = A + "said = A.waiting() is not None"
    tab = "v = view()\nr = next(r for r in v['area'].regions if r.type == 'UI')\nsaid = [v['area'].spaces.active.show_region_ui, r.active_panel_category if r.width > 1 else None]"

    # In the window the server opened, the tab opens by itself when there is something to answer.
    check("no side bar before there is a question", one.artist(tab)[0] is False)
    plan(s1)
    until = time.time() + 15
    while one.artist(tab) != [True, "Assistant"] and time.time() < until:
        time.sleep(0.2)
    check("the Assistant tab opens with the proposal", one.artist(tab) == [True, "Assistant"], one.artist(tab))
    picture(one, "proposal")
    press(one, "no")

    # The artist goes back to Blender's own layout, opens a second window with another set of editors, and works by hand.
    for d in (one, two):
        d.artist("with bpy.context.temp_override(**view()):\n    bpy.ops.screen.back_to_previous()")
        d.artist("bpy.ops.wm.window_new()")
        d.artist("w = bpy.context.window_manager.windows[1]\nw.screen.areas[0].type = 'NODE_EDITOR'")
        d.artist("with bpy.context.temp_override(**view()):\n    bpy.ops.object.light_add(type='POINT', location=(3, 3, 4))\no = bpy.context.object\no.name = 'My lamp'\n"
                 "o.location.z = 5\nbpy.context.scene.frame_set(12)\nnext(o for o in bpy.data.objects if str(o.get('bgmcp_part', '')).rpartition('/')[2].startswith('brook')).hide_set(True)")
    time.sleep(1)
    s1.do("list_objects")
    layout, state, width = one.artist(LAYOUT), one.artist(STATE), one.artist(WIDTH)
    check("two windows with different editors", len(layout) == 2 and layout[0] != layout[1], layout)
    others = two.artist(SCENE), two.artist(LAYOUT), two.artist(STATE)

    p = plan(s1)
    check("the proposal waits where it was asked", one.artist(waits) and not two.artist(waits))
    check("the artist's own layout is left as it is", one.artist(LAYOUT) == layout, one.artist(LAYOUT))
    press(two, "yes")
    check("yes in the other Blender does nothing there", two.artist(SCENE) == others[0])
    press(one, "leave_out", part="stones")
    said = press(one, "yes")
    check("yes makes it", said.startswith("Done") and one.artist(WIDTH) == WIDE, (said, one.artist(WIDTH)))
    check("the hand work that was never saved, the selection, what is hidden, the frame and the mode are kept", one.artist(STATE) == state, (state, one.artist(STATE)))
    check("and so are both windows", one.artist(LAYOUT) == layout, one.artist(LAYOUT))
    check("the other Blender is untouched", (two.artist(SCENE), two.artist(LAYOUT), two.artist(STATE)) == others)
    t = s1.do("list_objects")
    check("the assistant is told, once", "said yes in Blender" in t and "without stones" in t and "said yes" not in s1.do("list_objects"), t[:400])
    t = s1.no("world_apply", world="Vale", change=BOTH, plan=p["plan"])
    check("and can't make the part that was left out with its old plan", one.artist(WIDTH) == WIDE, t)

    # Going back: with the button, with Blender's own undo, and with the assistant's.
    press(one, "take_back")
    check("the button takes it back and leaves the hand work", one.artist(WIDTH) == width and one.artist(STATE) == state, one.artist(WIDTH))
    press(one, "make_again")
    check("and makes it again", one.artist(WIDTH) == WIDE)
    one.artist("v = view()\nr = v['region']\nfor k in ('PRESS', 'RELEASE'):\n    v['window'].event_simulate('Z', k, ctrl=True, x=r.x + r.width // 2, y=r.y + r.height // 2)")
    time.sleep(1)
    check("Ctrl Z in Blender takes the button's work back too", one.artist(WIDTH) == width and one.artist(STATE)[5] == state[5], one.artist(WIDTH))
    said = press(one, "take_back")
    check("after that the button does not take back something else", one.artist(WIDTH) == width, said)
    s1.do("list_objects")

    # Something changes between the proposal and the answer.
    plan(s1)
    one.artist("o = next(o for o in bpy.data.objects if str(o.get('bgmcp_part', '')).endswith('/bridge.deck'))\nfor v in o.data.vertices:\n    v.co.z += 0.5 * (v.co.x > 0)\no.data.update()")
    said = press(one, "yes")
    check("a proposal the scene has moved away from is shown again, not made", "changed since" in said and one.artist(WIDTH) == width, said)
    check("with the question it brings now", one.artist(A + "said = [c['choices'] for c in A.waiting()['result']['conflicts']]") == [["keep", "take"]], one.artist(A + "said = A.waiting()['result']['conflicts']"))
    picture(one, "question")
    press(one, "no")
    s1.do("list_objects")

    # The file changes while the assistant is away.
    p = plan(s1)
    s1.quit()
    one.artist(f"bpy.ops.wm.save_as_mainfile(filepath={str(one.ws / 'mine.blend')!r}, copy=True)")
    one.artist(f"bpy.app.timers.register(lambda: bpy.ops.wm.open_mainfile(filepath={str(one.ws / 'mine.blend')!r}) and None, first_interval=0.1)")
    time.sleep(3)
    one.artist("next(o for o in bpy.data.objects if str(o.get('bgmcp_part', '')).endswith('/bridge.deck')).location.z += 0.2")
    s1 = one.server()
    check("a proposal does not outlive the file it was for", not one.artist(waits))
    s1.do("list_objects")
    t = s1.no("world_apply", world="Vale", change=BOTH, plan=p["plan"])
    check("and its old plan is refused after connecting again", "changed since" in t and one.artist(WIDTH) == width, t)
    p = plan(s1, resolve={"bridge.deck:shape": "take"})
    check("a fresh one waits again", one.artist(waits))
    check("yes makes that one", press(one, "yes").startswith("Done") and one.artist(WIDTH) == WIDE, one.artist(A + "said = A.said()"))
    check("the other Blender never noticed", (two.artist(SCENE), two.artist(LAYOUT), two.artist(STATE)) == others)
    one.artist("o = next(o for o in bpy.data.objects if str(o.get('bgmcp_part', '')).endswith('/bridge.deck'))\nbpy.context.view_layer.objects.active = o")
    picture(one, "after")

    # Where is it: in the live view, and in an ordinary 3D view once the live view is closed.
    far = "said = [round(v, 2) for v in (view()['area'].spaces.active.region_3d.view_distance, *view()['area'].spaces.active.region_3d.view_location)]"
    two.artist("import sys\nsys.modules['gpu_mcp_bridge.watch'].close()")
    was, state = two.artist(far), two.artist(STATE)
    t = s2.do("world_plan", world="Vale", change={"bridges": BOTH["bridges"]})
    said = press(two, "show")
    check("show me where turns the view and marks it, and selects nothing", "bridge" in said and two.artist(far) != was and two.artist(STATE) == state, (said, was, two.artist(far)))
    picture(two, "show")
    time.sleep(7)
    check("the marks go away", two.artist("import sys\nw = sys.modules['gpu_mcp_bridge.watch']\nsaid = [len(w._pointed), len(w._pointed_draw)]") == [0, 0])
    s1.quit()
    s2.quit()
    print("all passed")
finally:
    one.close()
    two.close()
    if shown:
        shown.terminate()
