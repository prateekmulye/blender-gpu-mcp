"""The Assistant tab in Blender's 3D view: the artist answers a proposal where they work.

A plan (world_plan, look_plan, exact_plan) that the assistant asked for waits here until the artist says yes, says
no, leaves a part out, or answers its question. The buttons run the same plan and apply operations as the assistant's
own calls, with the same checks, so a button can't do anything a call can't, and a plan the scene has moved away from
is never applied: it is worked out again and shown. What was decided is told to the assistant with its next reply.

Nothing is written into the file for this, and nothing is worked out while the tab is drawn.
"""

import textwrap
import time

import bpy
from bpy.app.handlers import persistent

from . import bridge, hands, ops, ops_editable, watch

TAB = "Assistant"
KINDS = {"world_plan": "world_apply", "look_plan": "look_apply", "exact_plan": "exact_apply"}
LISTED = 6  # names said one by one

_wait = None   # the proposal: {"op", "args", "result", "out": ids left out, "say": a line for the artist}
_last = None   # the last change that can be taken back: {"op", "args", "what", "back": it is taken back}
_said = ""     # what the last button did, in words


def waiting():
    return _wait


def said():
    return _said


def clear():
    global _wait, _last, _said
    _wait, _last, _said = None, None, ""


@persistent
def _on_load(*_):
    clear()  # a proposal is about the scene it was made for


# ---------------------------------------------------------------- what the assistant does

def heard(req, reply):
    """After each request of the assistant: a plan waits here, and an applied one does not any more."""
    global _wait
    op, args = req.get("op") if isinstance(req, dict) else None, req.get("args") if isinstance(req, dict) else None
    if not reply.get("ok") or not isinstance(op, str) or not isinstance(args, dict):
        return
    res = reply.get("result")
    if op in hands.WHOLE or op == "session_load":
        clear()
    elif op in KINDS and isinstance(res, dict) and res.get("plan"):
        new = _proposal(op, {k: v for k, v in args.items() if k != "plan"}, res, args.get("without") or ())
        if new:
            fresh, _wait = _wait is None, new
            watch.offer(TAB if fresh else None)
    elif op in KINDS.values():
        if _wait and KINDS[_wait["op"]] == op and _wait["result"]["plan"] == args.get("plan"):
            _wait = None
        if res.get("changed"):
            _remember(op, args, res)
    _redraw()


def _proposal(op, args, res, out=(), say=""):
    """None when the plan would change nothing and asks nothing."""
    if not any(res.get(k) for k in ("create", "update", "remove", "changes", "conflicts")) and not any(_moves(r) for r in (res.get("plants") or {}).values()):
        return None
    return {"op": op, "args": args, "result": res, "out": list(out), "say": say}


def _remember(op, args, res):
    global _last
    way = {"world_apply": lambda: {"world": args["world"]}, "look_apply": lambda: {"object": args["object"], "material": res["material"]}, "exact_apply": lambda: None}[op]()
    back = bool(args.get("undo"))
    if op == "exact_apply":
        _last = {"op": op, "undo": {"undo": res["id"]}, "redo": {"redo": res["id"]}, "what": res["id"], "back": back, "revision": None}
    elif args.get("back_to") is None:
        what = _last["what"] if _last and (back or args.get("redo")) and _last["undo"] == {**way, "undo": True} else _names(op, args, res)
        _last = {"op": op, "undo": {**way, "undo": True}, "redo": {**way, "redo": True}, "what": what, "back": back, "revision": res["revision"]}
    else:
        _last = None


# ---------------------------------------------------------------- in words

def _few(names):
    names = [str(n) for n in names]
    return ", ".join(names[:LISTED]) + (f" and {len(names) - LISTED} more" if len(names) > LISTED else "")


def _whole(idents):
    """The things as an artist names them: a bridge, not its deck, frame and rails."""
    return list(dict.fromkeys(str(i).partition(".")[0] for i in idents))


def _moves(row):
    return row.get("added") or row.get("removed") or row.get("resettled")


def _where(args):
    return args.get("world") or args.get("object") or args.get("target") or args.get("undo") or args.get("redo") or "the scene"


def _names(op, args, res):
    got = _whole([*(res.get("create") or []), *(res.get("update") or {}), *(res.get("remove") or [])]) if op.startswith("world") else [c["id"] for c in res.get("changes") or [] if "id" in c]
    return f"{_where(args)}: {_few(got)}" if got else str(_where(args))


def _much(n):
    return f"{n / 1e6:.1f} million" if n >= 1e6 else f"{n:,}"


def _value(v):
    if isinstance(v, dict):
        return ", ".join(f"{k} {_value(q)}" for k, q in v.items())
    if isinstance(v, (list, tuple)):
        return " ".join(_value(q) for q in v)
    return f"{v:.4g}" if isinstance(v, float) else str(v)


def lines():
    """What the waiting proposal would do."""
    if _wait is None:
        return []
    op, args, res = _wait["op"], _wait["args"], _wait["result"]
    out = []
    if op == "world_plan":
        out.append(f"Only the collection {args['world']} changes")
        for k, word in (("create", "New"), ("update", "Changed"), ("remove", "Removed")):
            if res.get(k):
                out.append(f"{word}: {_few(_whole(res[k]))}")
        for name, row in (res.get("plants") or {}).items():
            if _moves(row):
                out.append(f"{name}: {row['added']} new, {row['removed']} gone, {row['resettled'] + row['untouched']} stay")
            elif "added" not in row:
                out.append(f"{name}: {row['instances']} new")
        a, b = res["cost"]["triangles_before"], res["cost"]["triangles_after"]
        out.append(f"Weight: {_much(b)} triangles" + (f" ({(b - a) / a * 100:+.0f}%)" if a and a != b else ", as before" if a else ""))
    elif op == "look_plan":
        out.append(f"The material {res['material']} on {res['object']}" + (f", also on {_few(res['also_on'])}" if res.get("also_on") else ""))
        out += [f"{c['id']}: {c['do']} {c['input']}" + (f", {_value(c['to'])}" if c.get("to") else "") for c in res["changes"][:LISTED]]
    else:
        out.append(str(res.get("target")))
        out += [f"{c['what']}: {_value(c['from'])} to {_value(c['to'])}" for c in res["changes"][:LISTED]]
    return out


def items():
    """The parts of the proposal that can be left out, by the name the request gives them."""
    if _wait is None:
        return []
    args = _wait["args"]
    if _wait["op"] == "look_plan":
        rows = args.get("adjust") or []
    elif _wait["op"] == "world_plan" and isinstance(args.get("change"), dict):
        rows = [x for v in args["change"].values() if isinstance(v, list) for x in v]
    else:
        rows = []
    return list(dict.fromkeys(x["id"] for x in rows if isinstance(x, dict) and isinstance(x.get("id"), str)))


def last():
    return _last["what"] if _last else ""


def whose():
    """World, part and what is protected, of the active object when it is part of an editable world."""
    o = bpy.context.view_layer.objects.active if bpy.context.view_layer else None
    got = ops_editable.part_of(o) if o is not None else None
    return got


# ---------------------------------------------------------------- what the artist does

class _No(Exception):
    """A button that did nothing, with the reason in words."""


def _run(op, args):
    """A look at the scene, as a request does it."""
    r = bridge.handle({"id": None, "op": op, "args": args})
    if not r["ok"]:
        raise _No(r["error"])
    return r["result"]


def _hands_free():
    o = bpy.context.view_layer.objects.active
    if o is not None and o.mode != "OBJECT":
        raise _No(f"{o.name} is still open in {o.mode.replace('_', ' ').title()} Mode. Press Tab to finish it, then press this again")


def _write(op, args, words, seen=True):
    """Change the scene for the artist. The assistant hears of it, and it counts as the artist's own step."""
    began, req = time.monotonic(), {"id": None, "op": op, "args": args}
    reply, call = hands.theirs(lambda: bridge.handle(req), words, seen)
    watch.tell(req, reply, call, time.monotonic() - began)
    if not reply["ok"]:
        raise _No(reply["error"])
    return reply["result"]


def _again(args, out, say=""):
    """Work the proposal out anew, for other wishes or another scene."""
    global _wait
    _wait = _anew(args, out, say)


def _anew(args, out, say=""):
    return _proposal(_wait["op"], args, _run(_wait["op"], args), out, say)


def _asked(args, out):
    """The request less what was left out."""
    args = {k: v for k, v in args.items() if k != "without"}
    return {**args, "without": list(out)} if out else args


def _need():
    if _wait is None:
        raise _No("Nothing is waiting for an answer")
    return _wait


def yes():
    global _wait
    p = _need()
    if p["result"]["conflicts"]:
        raise _No("First answer the question")
    _hands_free()
    if _run(p["op"], p["args"])["plan"] != p["result"]["plan"]:
        _again(p["args"], p["out"], "The scene has changed since this was proposed. This is what it would do now")
        raise _No("The scene has changed since this was proposed, so nothing was done. Look at it again")
    picked = p["args"].get("resolve")
    words = f"said yes in Blender to {p['op']} for {_where(p['args'])}" + (f", without {_few(p['out'])}" if p["out"] else "") + \
        (f", and chose {', '.join(f'{v} for {k}' for k, v in picked.items())}" if picked else "") + ". It is done, do not do it again"
    args = {**p["args"], "plan": p["result"]["plan"]}
    res = _write(KINDS[p["op"]], args, words)
    _remember(KINDS[p["op"]], args, res)
    _wait = None
    return "Done. You can take it back below"


def no():
    global _wait
    p = _need()
    hands.say(f"said no in Blender to {p['op']} for {_where(p['args'])}. Nothing was changed")
    _wait = None
    return "Nothing was changed"


def leave_out(part, back=False):
    global _wait
    p = _need()
    out = [i for i in p["out"] if i != part] + ([] if back else [part])
    if part not in items():
        raise _No(f"{part} is not in this proposal")
    new = _anew(_asked(p["args"], out), out)
    if new is None:  # nothing else was asked for
        return no()
    _wait = new
    return f"{part} is {'in it again' if back else 'left out'}"


def answer(question, choice):
    p = _need()
    c = next((c for c in p["result"]["conflicts"] if c["id"] == question), None)
    if c is None or choice not in c["choices"]:
        raise _No("That question is not open any more")
    _again({**p["args"], "resolve": {**(p["args"].get("resolve") or {}), question: choice}}, p["out"])
    return "Answered"


def turn(way):
    """Take the last change back, or make it again. A question it brings up waits like any other proposal."""
    global _wait, _last
    if _last is None or _last["back"] != (way == "redo"):
        raise _No("There is nothing to take back" if way == "undo" else "There is nothing to make again")
    _hands_free()
    last_, plan = _last, next(k for k, v in KINDS.items() if v == _last["op"])
    args = dict(last_[way])
    res = _run(plan, args)
    if res.get("revision") != last_["revision"]:  # Ctrl Z in Blender, or a change that did not come through here
        _last = None
        raise _No(f"{last_['what']} is not the last change any more, so nothing was done")
    if res["conflicts"]:
        _wait = _proposal(plan, args, res, (), "You worked on this by hand since, so there is a question first")
        return "There is a question first"
    args["plan"] = res["plan"]
    done = _write(last_["op"], args, f"{'took back' if way == 'undo' else 'made again'} in Blender the change of {last_['what']}", seen=False)
    last_["back"], last_["revision"] = way == "undo", done.get("revision")
    if last_["op"] == "look_apply" and done["material"] != args["material"]:  # the object has its first material again, which knows nothing of this change
        _last = None
    if _wait is not None:
        _again(_wait["args"], _wait["out"], _wait["say"])
    return "Taken back" if way == "undo" else "Made again"


def mine(action):
    got = whose()
    if got is None:
        raise _No("Select a part of an editable world first")
    _hands_free()
    world, part = got[:2]
    o = bpy.context.view_layer.objects.active
    if action != "detach" and ops_editable.is_copy(o):
        raise _No(f"{o.name} is your own copy. The assistant leaves it alone already")
    did = {"protect": "keeps for themselves", "release": "gives back to you", "detach": "took out of the world, as their own object,"}[action]
    _write("world_own", {"world": world, "id": part, "action": action, **({"object": o.name} if action == "detach" else {})}, f"{did} {o.name if action == 'detach' else part} of {world}")
    if _wait is not None:
        _again(_wait["args"], _wait["out"], _wait["say"])
    return {"protect": f"{part} is yours. The assistant has to ask first", "release": "The assistant may change it again", "detach": "It is an object of your own now"}[action]


def about():
    """The objects a waiting proposal is about that are in the scene now."""
    if _wait is None:
        return []
    op, args, res = _wait["op"], _wait["args"], _wait["result"]
    if op == "world_plan":
        ids = [*(res.get("update") or {}), *(res.get("remove") or []), *(k for k, r in (res.get("plants") or {}).items() if _moves(r)), *(i for c in res["conflicts"] for i in c.get("about", []))]
        return ops_editable.objects_of(args["world"], [i for i in ids if i != "ground"] or ids)  # a bridge changes the ground a little, but it is about the bridge
    names = [res.get("object"), *(res.get("also_on") or [])] if op == "look_plan" else str(res.get("target")).split("/")[1:2]
    return [bpy.data.objects[n] for n in names if n in bpy.data.objects]


def show(context):
    found = about()
    if not found:
        raise _No("What it would make is not there yet, so there is nothing to show")
    watch.point_at(context, found)
    return f"Marked: {_few(o.name for o in found)}"


# ---------------------------------------------------------------- in Blender

def _redraw():
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type == "VIEW_3D":
                a.tag_redraw()


class _Button:
    bl_options = {"INTERNAL"}

    def execute(self, context):
        global _said
        try:
            _said = self.press(context)
        except _No as e:
            _said = str(e)
            self.report({"WARNING"}, _said)
            return {"CANCELLED"}
        finally:
            _redraw()
        self.report({"INFO"}, _said)
        return {"FINISHED"}


class _Writes(_Button):
    bl_options = {"INTERNAL", "UNDO"}


class BGMCP_OT_yes(_Writes, bpy.types.Operator):
    bl_idname = "bgmcp.yes"
    bl_label = "Yes, make it"
    bl_description = "Make this change. You can take it back afterwards"

    def press(self, _context):
        return yes()


class BGMCP_OT_no(_Button, bpy.types.Operator):
    bl_idname = "bgmcp.no"
    bl_label = "No, thanks"
    bl_description = "Change nothing. The assistant is told"

    def press(self, _context):
        return no()


class BGMCP_OT_leave_out(_Button, bpy.types.Operator):
    bl_idname = "bgmcp.leave_out"
    bl_label = "Leave out"
    bl_description = "Leave this part out of the change, or take it in again"
    part: bpy.props.StringProperty()
    back: bpy.props.BoolProperty()

    def press(self, _context):
        return leave_out(self.part, self.back)


class BGMCP_OT_answer(_Button, bpy.types.Operator):
    bl_idname = "bgmcp.answer"
    bl_label = "Answer"
    bl_description = "Answer the question. Nothing is changed until you say yes"
    question: bpy.props.StringProperty()
    choice: bpy.props.StringProperty()

    def press(self, _context):
        return answer(self.question, self.choice)


class BGMCP_OT_show(_Button, bpy.types.Operator):
    bl_idname = "bgmcp.show"
    bl_label = "Show me where"
    bl_description = "Turn this view to what would change and mark it for a few seconds. Your selection stays"

    def press(self, context):
        return show(context)


class BGMCP_OT_take_back(_Writes, bpy.types.Operator):
    bl_idname = "bgmcp.take_back"
    bl_label = "Take it back"
    bl_description = "Undo only this change. What you did by hand stays"

    def press(self, _context):
        return turn("undo")


class BGMCP_OT_make_again(_Writes, bpy.types.Operator):
    bl_idname = "bgmcp.make_again"
    bl_label = "Make it again"
    bl_description = "Bring back the change that was taken back"

    def press(self, _context):
        return turn("redo")


class BGMCP_OT_mine(_Writes, bpy.types.Operator):
    bl_idname = "bgmcp.mine"
    bl_label = "Whose it is"
    bl_description = "Say who may change this part"
    action: bpy.props.EnumProperty(items=[("protect", "Leave this to me", "The assistant has to ask before it changes this part"),
                                          ("release", "The assistant may change it", "Give the part back to the assistant"),
                                          ("detach", "Make it my own object", "Take it out of the world for good. The world makes no new one in its place")])

    def press(self, _context):
        return mine(self.action)


def _tell(layout, words, context, icon="NONE"):
    """Blender does not break lines by itself."""
    room = max(18, int(context.region.width / (7.2 * context.preferences.system.ui_scale)) - (6 if icon != "NONE" else 3))
    col = layout.column(align=True)
    for i, row in enumerate(textwrap.wrap(words, room) or [""]):
        col.label(text=row, icon=icon if i == 0 else "BLANK1" if icon != "NONE" else "NONE")


CHOICES = {"keep": "Keep mine", "take": "Use the new one", "carry": "Move mine along", "allow": "Do it anyway"}


class BGMCP_PT_answers(bpy.types.Panel):
    """One panel: several would slide over each other whenever a proposal comes or goes."""
    bl_label = "The assistant proposes"
    bl_idname = "BGMCP_PT_answers"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = TAB
    bl_order = 0

    def draw(self, context):
        _draw_proposal(self.layout, context)
        if _last is not None:
            box = self.layout.box()
            _tell(box, f"The last change: {_last['what']}", context)
            if _last["back"]:
                box.operator("bgmcp.make_again", icon="LOOP_FORWARDS")
            else:
                box.operator("bgmcp.take_back", icon="LOOP_BACK")
        got = whose()
        if got is not None:
            box, (world, _part, kept), o = self.layout.box(), got, context.view_layer.objects.active
            mine_ = ops_editable.is_copy(o)
            _tell(box, f"Selected: {o.name}, " + (f"your copy of a part of {world}. The assistant leaves it alone." if mine_ else f"part of {world}. " + ("The assistant has to ask before it changes this." if kept else "The assistant may change this.")), context)
            for action in ("detach",) if mine_ else ("release" if kept else "protect", "detach"):
                box.operator("bgmcp.mine", text=BGMCP_OT_mine.words[action]).action = action


def _draw_proposal(lay, context):
    p = _wait
    if p is None:
        _tell(lay, "Nothing is waiting for your answer.", context)
    else:
        if p["say"]:
            _tell(lay, p["say"], context, "INFO")
        col = lay.column(align=True)
        for row in lines():
            _tell(col, row, context)
        found = p["result"]["conflicts"]
        for c in found[:1]:
            box = lay.box()
            _tell(box, c["say"], context, "QUESTION")
            for choice in c["choices"]:
                b = box.operator("bgmcp.answer", text=CHOICES.get(choice) or choice.replace("_", " ").capitalize())
                b.question, b.choice = c["id"], choice
            if not c["choices"]:
                _tell(box, "Ask the assistant for something a little different.", context)
        every = items()
        if len(every) > 1:
            col = lay.column(align=True)
            for i in every[:12]:
                out = i in p["out"]
                b = col.operator("bgmcp.leave_out", text=i, icon="CHECKBOX_DEHLT" if out else "CHECKBOX_HLT", depress=not out)
                b.part, b.back = i, out
        lay.operator("bgmcp.show", icon="VIEWZOOM")
        row = lay.row(align=True)
        row.scale_y = 1.4
        sub = row.row(align=True)
        sub.enabled = not found
        sub.operator("bgmcp.yes", icon="CHECKMARK")
        row.operator("bgmcp.no", icon="X")
    if _said and not (p and p["say"]):
        _tell(lay, _said, context)


BGMCP_OT_mine.words = {"protect": "Leave this to me", "release": "The assistant may change it", "detach": "Make it my own object"}

CLASSES = (BGMCP_OT_yes, BGMCP_OT_no, BGMCP_OT_leave_out, BGMCP_OT_answer, BGMCP_OT_show, BGMCP_OT_take_back, BGMCP_OT_make_again, BGMCP_OT_mine,
           BGMCP_PT_answers)


def register():
    if not BGMCP_PT_answers.is_registered:
        for c in CLASSES:
            bpy.utils.register_class(c)
        bpy.app.handlers.load_post.append(_on_load)


def unregister():
    clear()
    if BGMCP_PT_answers.is_registered:
        bpy.app.handlers.load_post.remove(_on_load)
        for c in reversed(CLASSES):
            bpy.utils.unregister_class(c)
