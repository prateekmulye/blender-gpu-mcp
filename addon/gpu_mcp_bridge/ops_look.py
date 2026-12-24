"""Changes to a material somebody made by hand, without writing any of its nodes.

Each change is one labelled node put in front of one input, holding sliders a person can move: how much, brighter,
more of a tint, times, plus. Taking it out joins the wire again, so the node setup is the one it was. What a slider
was last set to is kept on the material, so a slider moved by hand is noticed, kept, and only asked about when a new
change wants the same one. No eval, no exec, no network.
"""

import json

import bpy

from . import ops
from .editable_math import digest
from .ops import OpError, _name, _obj, _vec
from .ops_editable import _curves, _ident, _same_camera

TAG = "bgmcp_look"  # the change's id, on its node
BOOK = "bgmcp_looks"
HISTORY = 20
MOST = 16
COLOR = {"tint": (1.0, 1.0, 1.0), "brightness": (1.0, 0, 10), "saturation": (1.0, 0, 2), "amount": (1.0, 0, 1)}
VALUE = {"times": (1.0, -100, 100), "add": (0.0, -1000, 1000), "amount": (1.0, 0, 1)}
PLACES = ("crevices", "edges", "up")


def _slider(k):
    return k.capitalize()


# ---------------------------------------------------------------- reading

def _put(n, k, v):
    n.inputs[_slider(k)].default_value = [*v, 1.0] if k == "tint" else v


def _get(n, k):
    v = n.inputs[_slider(k)].default_value
    return [round(x, 6) for x in v[:3]] if k == "tint" else round(v, 6)


def _ours(tree, book):
    """id -> node. A copy a person made of one keeps the tag, and is theirs."""
    out = {}
    for n in tree.nodes:
        i = n.get(TAG)
        if i and n.type == "GROUP" and n.node_tree and "From" in n.inputs and (i not in out or n.name == book["items"].get(i, {}).get("name")):
            out[i] = n
    return out


def _source(sock):
    return sock.links[0].from_socket if sock.links else None


def _below(n):
    """Ids of the changes between a node and the input it changes, nearest to the input last."""
    out = []
    while n.outputs[0].links:
        n = n.outputs[0].links[0].to_node
        if not n.get(TAG):
            break
        out.append(n[TAG])
    return out


def _state(n, item):
    kind = COLOR if "Tint" in n.inputs else VALUE
    s = {"node": item["state"]["node"], "input": item["state"]["input"], "kind": "color" if kind is COLOR else "value",
         "where": item["state"]["where"], "below": _below(n), **{k: _get(n, k) for k in kind}}
    if not n.inputs["From"].links:
        v = n.inputs["From"].default_value
        s["from"] = [round(x, 6) for x in v] if kind is COLOR else round(v, 6)
    return s


def _book(m):
    try:
        return json.loads(m[BOOK])
    except (KeyError, ValueError, TypeError):
        return {"revision": 0, "items": {}, "history": [], "redo": [], "done": [], "all": []}


def _print(tree, seen=()):
    """All of a node setup that changes the picture."""
    rows = []
    for n in sorted(tree.nodes, key=lambda n: n.name):
        row = [n.name, n.bl_idname, n.mute]
        for p in n.bl_rna.properties:
            if p.identifier in ("name", "label", "select", "location", "location_absolute", "width", "height", "dimensions", "show_options", "show_preview", "show_texture", "hide", "color", "warning_propagation"):
                continue
            v = getattr(n, p.identifier, None)
            if p.type in ("INT", "FLOAT", "STRING", "ENUM", "BOOLEAN"):
                row.append([p.identifier, list(v) if getattr(p, "is_array", False) else sorted(v) if isinstance(v, set) else v])
            elif isinstance(v, bpy.types.ColorRamp):
                row.append([v.color_mode, v.interpolation, v.hue_interpolation, [[e.position, *e.color] for e in v.elements]])
            elif isinstance(v, bpy.types.CurveMapping):
                row.append([[[*q.location, q.handle_type] for q in c.points] for c in v.curves])
            elif isinstance(v, bpy.types.NodeTree):
                row.append([v.name, _print(v, (*seen, v)) if v not in seen else None])
            elif isinstance(v, bpy.types.ID):
                row.append(v.name)
        row.append([[s.identifier, list(s.default_value) if s.type in ("RGBA", "VECTOR") else s.default_value] for s in n.inputs if s.type in ("RGBA", "VECTOR", "VALUE", "INT", "BOOLEAN") and hasattr(s, "default_value")])
        rows.append(row)
    wires = sorted([lk.from_node.name, lk.from_socket.identifier, lk.to_node.name, lk.to_socket.identifier] for lk in tree.links)
    return digest(json.dumps([rows, wires], default=str))


def _usable(n):
    return [s for s in n.inputs if s.type in ("RGBA", "VALUE") and s.enabled and not s.is_unavailable and hasattr(s, "default_value")]


def _called(n):
    return n.label or n.name


def _shaders(tree):
    """The nodes that make the surface: everything that gives a shader and reaches the output, but not what mixes them."""
    out = tree.get_output_node("ALL") or tree.get_output_node("CYCLES") or tree.get_output_node("EEVEE")
    todo, seen, found = [out] if out else [], set(), []
    while todo:
        n = todo.pop()
        if n.name in seen:
            continue
        seen.add(n.name)
        if n != out and n.type not in ("MIX_SHADER", "ADD_SHADER", "REROUTE"):
            found.append(n)
        todo += [lk.from_node for s in n.inputs if s.type == "SHADER" for lk in s.links]
        if n.type == "REROUTE":
            todo += [lk.from_node for lk in n.inputs[0].links]
    return found


def _target(m, ask):
    tree, want, label = m.node_tree, ask.get("input"), ask["id"]
    if not isinstance(want, str) or not want:
        raise OpError(f"{label} is new, so it needs input: the name of what it changes, such as \"Base Color\" or \"Roughness\"")
    if ask.get("node") is not None:
        nodes = [n for n in tree.nodes if ask["node"] == n.name and not n.get(TAG)] or [n for n in tree.nodes if ask["node"] == n.label and not n.get(TAG)]
        if len(nodes) != 1:
            raise OpError(f"{m.name} has {'no' if not nodes else 'more than one'} node called {ask['node']!r}: give its name, one of {', '.join(sorted(n.name for n in tree.nodes if _usable(n) and not n.get(TAG))[:30])}")
    else:
        nodes = [n for n in _shaders(tree)]
        if not nodes:
            raise OpError(f"nothing reaches the output of {m.name}, so a change would not show")
    hits = [(n, s) for n in nodes for s in _usable(n) if s.name.lower() == want.lower()]
    if not hits:
        raise OpError(f"{label}: no input {want!r} that takes a color or a number. {'; '.join(_called(n) + ' has ' + ', '.join(s.name for s in _usable(n)) for n in nodes[:4])}")
    if len(hits) > 1:
        raise OpError(f"{label}: {m.name} has {len(hits)} inputs called {want!r}, on {', '.join(_called(n) for n, _s in hits)}. Say which with node")
    return hits[0]


def _fed_by(s):
    """What drives an input, nearest first, in the names the artist sees."""
    names, seen, todo = [], set(), [_source(s)]
    while todo and len(names) < 8:
        src = todo.pop(0)
        if src is None or src.node.name in seen:
            continue
        n = src.node
        seen.add(n.name)
        if n.type != "REROUTE":
            names.append(_called(n))
        todo += [_source(q) for q in n.inputs if q.links]
    return ", ".join(names) or None


def _acts(d):
    """Where an ID keeps its actions: itself and its strips."""
    a = d.animation_data
    return [x for x in ([a, *(k for t in a.nla_tracks for k in t.strips)] if a else []) if x.action]


def _moving(m, s):
    """What sets this input over time: keys, a driver or nothing."""
    a = m.node_tree.animation_data
    if a is None or s.links:
        return None
    path = s.path_from_id("default_value")
    if any(d.data_path == path for d in a.drivers):
        return "driver"
    return "keys" if any(c.data_path == path for x in _acts(m.node_tree) for c in _curves(x.action)) else None


def _motion(m):
    """Keys and drivers of a material, to tell whether somebody changed them."""
    out = []
    for d in (m, m.node_tree):
        out += [[c.data_path, c.array_index, [[*k.co, *k.handle_left, *k.handle_right, k.interpolation] for k in c.keyframe_points]] for x in _acts(d) for c in _curves(x.action)]
        out += [[c.data_path, c.array_index, c.driver.type, c.driver.expression, [[v.name, v.type, *(str((t.id, t.data_path, t.transform_type)) for t in v.targets)] for v in c.driver.variables]]
                for c in (d.animation_data.drivers if d.animation_data else ())]
    return out


# ---------------------------------------------------------------- the node

def _group(name, kind, clamp, where):
    g = bpy.data.node_groups.new(name, "ShaderNodeTree")
    face, new, wire = g.interface, g.nodes.new, g.links.new
    socket = "NodeSocketColor" if kind == "color" else "NodeSocketFloat"
    face.new_socket("From", in_out="INPUT", socket_type=socket)
    for k, v in (COLOR if kind == "color" else VALUE).items():
        s = face.new_socket(_slider(k), in_out="INPUT", socket_type="NodeSocketColor" if k == "tint" else "NodeSocketFloat")
        if k == "tint":
            s.default_value = (1, 1, 1, 1)
        else:
            s.default_value, s.min_value, s.max_value = v
            if k == "amount":
                s.subtype = "FACTOR"
    face.new_socket("To", in_out="OUTPUT", socket_type=socket)
    a, z = new("NodeGroupInput"), new("NodeGroupOutput")
    a.location, z.location = (-800, 0), (600, 0)

    def math(op, one, two, x, y, tight=False):
        n = new("ShaderNodeMath")
        n.operation, n.use_clamp, n.location = op, tight, (x, y)
        for s, v in zip(n.inputs, (one, two)):
            if isinstance(v, (int, float)):
                s.default_value = v
            else:
                wire(v, s)
        return n.outputs[0]
    share = a.outputs["Amount"]
    if where:
        if "attribute" in where:
            n = new("ShaderNodeAttribute")
            n.attribute_name = where["attribute"]
            mask = n.outputs["Fac"]
        elif where["on"] == "up":
            n, split = new("ShaderNodeNewGeometry"), new("ShaderNodeSeparateXYZ")
            wire(n.outputs["Normal"], split.inputs[0])
            split.location = (-600, -300)
            mask = math("MAXIMUM", split.outputs["Z"], 0.0, -400, -300)
        else:
            n = new("ShaderNodeAmbientOcclusion")
            n.inside, n.samples = where["on"] == "edges", 8
            n.inputs["Distance"].default_value = where["size"]
            mask = math("SUBTRACT", 1.0, n.outputs["AO"], -600, -300, True)
            mask = math("MULTIPLY", mask, 2.0, -400, -300, True)
        n.location = (-800, -300)
        if where.get("invert"):
            mask = math("SUBTRACT", 1.0, mask, -200, -300, True)
        share = math("MULTIPLY", share, mask, 0, -300, True)
    mix = new("ShaderNodeMix")
    mix.location = (300, 0)
    if kind == "color":
        mix.data_type = "RGBA"
        hue, tint, light = new("ShaderNodeHueSaturation"), new("ShaderNodeVectorMath"), new("ShaderNodeVectorMath")
        tint.operation, light.operation = "MULTIPLY", "SCALE"
        hue.location, tint.location, light.location = (-600, 100), (-300, 100), (0, 100)
        wire(a.outputs["Saturation"], hue.inputs["Saturation"])
        wire(a.outputs["From"], hue.inputs["Color"])
        wire(hue.outputs[0], tint.inputs[0])
        wire(a.outputs["Tint"], tint.inputs[1])
        wire(tint.outputs[0], light.inputs[0])
        wire(a.outputs["Brightness"], light.inputs["Scale"])
        ends = [next(s for s in mix.inputs if s.type == "RGBA" and s.name == q) for q in "AB"]
        made, out = light.outputs[0], next(s for s in mix.outputs if s.type == "RGBA")
    else:
        made = math("ADD", math("MULTIPLY", a.outputs["From"], a.outputs["Times"], -300, 100), a.outputs["Add"], 0, 100, clamp)
        ends = [next(s for s in mix.inputs if s.type == "VALUE" and s.name == q) for q in "AB"]
        out = next(s for s in mix.outputs if s.type == "VALUE")
    wire(share, next(s for s in mix.inputs if s.type == "VALUE" and s.name == "Factor"))
    wire(a.outputs["From"], ends[0])
    wire(made, ends[1])
    wire(out, z.inputs[0])
    return g


def _socket(m, s):
    n = m.node_tree.nodes.get(s["node"])
    return next((q for q in n.inputs if q.identifier == s["input"]), None) if n else None


def _clamp(s):
    return s.type == "VALUE" and s.bl_rna.properties["default_value"].subtype == "FACTOR"


def _add(m, ident, s, dead):
    """Put a change in front of its input, or back at its old place between others."""
    tree, end = m.node_tree, _socket(m, s)
    if end is None:
        raise OpError(f"{ident} changed {s['node']}, which is no longer in {m.name}")
    base = end
    while base.links and base.links[0].from_node.get(TAG) in s.get("below", []):
        base = base.links[0].from_node.inputs["From"]
    src = _source(base)
    n = tree.nodes.new("ShaderNodeGroup")
    n.node_tree = _group(f"{ident} ({m.name})"[:60], s["kind"], _clamp(end), s["where"])
    n.name, n.label, n[TAG], n.width = ident, ident, ident, 160
    n.location = end.node.location_absolute if hasattr(end.node, "location_absolute") else end.node.location
    n.location.x -= 200 * (len(_chain(end)) + 1)
    n.inputs["From"].default_value = s["from"] if "from" in s and src is None else base.default_value
    if src is not None:
        tree.links.new(src, n.inputs["From"])
    tree.links.new(n.outputs[0], base)
    for k in COLOR if s["kind"] == "color" else VALUE:
        _put(n, k, s[k])
    return n


def _chain(end):
    out = []
    while end.links and end.links[0].from_node.get(TAG):
        out.append(end.links[0].from_node)
        end = out[-1].inputs["From"]
    return out


def _take_out(m, n, dead, born=None):
    tree, src = m.node_tree, _source(n.inputs["From"])
    ends = [lk.to_socket for lk in n.outputs[0].links]
    hand = born is not None and not n.inputs["From"].links and [round(x, 6) for x in n.inputs["From"].default_value] != born if n.inputs["From"].type == "RGBA" else \
        born is not None and not n.inputs["From"].links and round(n.inputs["From"].default_value, 6) != born
    for e in ends:
        if src is not None:
            tree.links.new(src, e)
        elif hand or e.node.get(TAG):
            e.default_value = n.inputs["From"].default_value
    dead.append(n.node_tree)
    tree.nodes.remove(n)


def _shift(m, n, a, b, dead):
    """Turn one state into another on the same node."""
    if a["where"] != b["where"]:
        tree, src, ends = m.node_tree, _source(n.inputs["From"]), [lk.to_socket for lk in n.outputs[0].links]
        start = n.inputs["From"].default_value[:] if n.inputs["From"].type == "RGBA" else n.inputs["From"].default_value
        end = _socket(m, b)
        dead.append(n.node_tree)
        n.node_tree = _group(n.node_tree.name, b["kind"], end is not None and _clamp(end), b["where"])
        n.inputs["From"].default_value = start
        if src is not None:
            tree.links.new(src, n.inputs["From"])
        for e in ends:
            tree.links.new(n.outputs[0], e)
        for k in COLOR if b["kind"] == "color" else VALUE:
            _put(n, k, b[k])
    for k in COLOR if b["kind"] == "color" else VALUE:
        if a[k] != b[k]:
            _put(n, k, b[k])


# ---------------------------------------------------------------- planning

def _where(v, label, o):
    if v is None:
        return None
    if not isinstance(v, dict) or set(v) - {"on", "size", "attribute", "invert"} or ("on" in v) == ("attribute" in v) or not isinstance(v.get("invert", False), bool):
        raise OpError(f"{label}: where is {{\"on\": \"crevices\", \"edges\" or \"up\"}} or {{\"attribute\": a painted mask}}, with invert if you want the rest")
    if "attribute" in v:
        have = [a.name for a in o.data.attributes if a.data_type in ("FLOAT", "FLOAT_COLOR", "BYTE_COLOR", "FLOAT2", "FLOAT_VECTOR", "BOOLEAN", "INT") and not a.name.startswith(".")] if o.type == "MESH" else []
        if v["attribute"] not in have:
            raise OpError(f"{label}: {o.name} has no painted attribute {v['attribute']!r}. It has {', '.join(have) or 'none'}")
        return {"attribute": v["attribute"], "invert": v.get("invert", False)}
    if v["on"] not in PLACES:
        raise OpError(f"{label}: on is crevices, edges or up")
    if v["on"] == "up" and "size" in v:
        raise OpError(f"{label}: up has no size")
    return {"on": v["on"], "invert": v.get("invert", False), **({} if v["on"] == "up" else {"size": ops._num(v, "size", round(max(o.dimensions) * .03, 4) or .01, 1e-4, 100)})}


def _fields(x, kind, label, o):
    """The sliders a request names, checked."""
    have, out = COLOR if kind == "color" else VALUE, {}
    extra = set(x) - {"id", "input", "node", "where"} - set(have)
    if extra:
        raise OpError(f"{label}: {', '.join(sorted(extra))} does not fit a {'color' if kind == 'color' else 'number'}, which takes {', '.join(have)} and where")
    for k in have:
        if k in x:
            v = _vec(x, "tint", None, 0, 1) if k == "tint" else ops._num(x, k, None, *have[k][1:])
            out[k] = [round(q, 6) for q in v] if k == "tint" else round(float(v), 6)
    if "where" in x:
        out["where"] = _where(x["where"], label, o)
    return out


def _slot(o, want):
    if o.library:
        raise OpError(f"{o.name} is linked from another file. Change it there, or make a library override of it first")
    rows = [(i, s.material) for i, s in enumerate(o.material_slots) if s.material]
    if want is not None:
        rows = [r for r in rows if r[1].name == want]
    if len({r[1] for r in rows}) != 1:
        raise OpError(f"{o.name} has {'no material' + (f' {want!r}' if want else '') if not rows else 'several materials, so say which with material'}: {', '.join(dict.fromkeys(s.material.name for s in o.material_slots if s.material)) or 'none'}")
    if rows[0][1].node_tree is None:
        raise OpError(f"{rows[0][1].name} has no nodes")
    return rows


class Look:
    pass


def _work(args):
    p = Look()
    allowed = {"object", "material", "adjust", "remove", "without", "resolve", "undo", "redo", "only_selected", "plan"}
    if set(args) - allowed:
        raise OpError(f"unknown: {', '.join(sorted(set(args) - allowed))}")
    o = p.o = _obj(_name(args, "object"))
    if args.get("only_selected") and not o.select_get():
        raise OpError(f"{o.name} is not selected in Blender, so nothing was planned for it")
    rows = _slot(o, args.get("material"))
    m = p.m = rows[0][1]
    p.slots, p.book, p.notes, p.conflicts, p.rows = [i for i, _m in rows], _book(m), [], [], []
    p.now = _ours(m.node_tree, p.book)
    items, resolve = p.book["items"], args.get("resolve") or {}
    ask, gone, without = args.get("adjust") or [], args.get("remove") or [], args.get("without") or []
    if not isinstance(resolve, dict) or not all(isinstance(q, list) and len(q) <= MOST for q in (ask, gone, without)) or not all(isinstance(x, dict) for x in ask):
        raise OpError(f"adjust, remove and without are lists of up to {MOST}, and resolve is an object")
    ways = [k for k in ("undo", "redo") if args.get(k)]
    if len(ways) > 1 or ways and (ask or gone):
        raise OpError("undo and redo each go alone")
    p.way = ways[0] if ways else "change"
    states = {i: _state(n, items[i]) for i, n in p.now.items() if i in items}

    def clash(i, say, choices=("keep", "take")):
        got = resolve.get(i)
        if got is None:
            p.conflicts.append({"id": i, "say": say, "choices": list(choices)})
        elif got not in choices:
            raise OpError(f"{i}: choose {' or '.join(choices)}")
        return got
    if ways:
        stack = p.book["history"] if p.way == "undo" else p.book["redo"]
        if not stack:
            raise OpError(f"there is nothing to {p.way} on {m.name}")
        for r in stack[-1]["rows"]:
            i, a, b = r["id"], r["after"], r["before"]
            if p.way == "redo":
                a, b = b, a
            now = states.get(i)
            tuned = now is not None and a is not None and any(now[k] != a[k] for k in now if k not in ("below", "from") and k in a)
            if a is None and now is None or b is not None and a is not None and now is not None:
                to = dict(b) if a is None else {**now, **{k: b[k] for k in b if k != "below" and a.get(k) != b[k] and now.get(k) == a.get(k)}}
                left = [] if a is None else [k for k in b if k not in ("below", "from") and a.get(k) != b[k] and now.get(k) != a.get(k)]
                if left:
                    p.notes.append(f"{i}: {', '.join(left)} was set by hand since, and stays")
                p.rows.append((i, now, to, r["made_before"] if p.way == "undo" else r["made_after"]))
            elif b is None and now is not None:
                if tuned and clash(i, f"{i} was tuned by hand since it was made, and {p.way} would take it out") != "take":
                    continue
                p.rows.append((i, now, None, None))
            elif b is not None and now is None:
                p.notes.append(f"{i} was deleted by hand, and stays out")
    ids = [_ident(x.get("id"), "each change") for x in ask]
    if len(set(ids + gone)) != len(ids + gone):
        raise OpError("the same id twice")
    unknown = [i for i in without if i not in ids and i not in gone]
    if unknown:
        raise OpError(f"without names {', '.join(map(str, unknown))}, which is not in this change")
    for i in gone:
        if i not in items:
            raise OpError(f"there is no change {i!r} on {m.name}. It has {', '.join(items) or 'none'}")
        if i not in without:
            if i in states:
                p.rows.append((i, states[i], None, None))
            else:
                p.notes.append(f"{i} was already deleted by hand")
    for i, x in zip(ids, ask):
        if i in without:
            continue
        if i in items:
            made, now = items[i]["state"], states.get(i)
            if "input" in x or "node" in x:
                n, s = _target(m, {**x, "input": x.get("input", next((q.name for q in [_socket(m, made)] if q), None))})
                if (n.name, s.identifier) != (made["node"], made["input"]):
                    raise OpError(f"{i} changes {made['node']} already. Give a change of another input an id of its own")
            new = _fields(x, made["kind"], i, o)
            if now is None:
                if clash(i, f"{i} was deleted by hand. keep leaves it out, take makes it again") == "take":
                    p.rows.append((i, None, {**made, **new}, {**made, **new}))
                continue
            to, note = dict(now), dict(made)
            for k, v in new.items():
                if k != "where" and now[k] != made[k] and now[k] != v and clash(f"{i}:{k}", f"{k} of {i} was set to {now[k]} by hand; this change wants {v}") != "take":
                    continue
                to[k] = note[k] = v
            p.rows.append((i, now, to, note))
            continue
        n, s = _target(m, x)
        if i in m.node_tree.nodes:
            raise OpError(f"{m.name} has a node called {i} already, so choose another id")
        by = _moving(m, s)
        if by:
            raise OpError(f"{s.name} on {_called(n)} is {'driven' if by == 'driver' else 'animated'}, and a node in front of it would hide its {by}. Change the {by} instead")
        kind = "color" if s.type == "RGBA" else "value"
        new = _fields(x, kind, i, o)
        if not new:
            raise OpError(f"{i} says nothing to change: give {', '.join(COLOR if kind == 'color' else VALUE)}")
        to = {"node": n.name, "input": s.identifier, "kind": kind, "where": None, "below": [], **{k: list(v) if k == "tint" else v[0] for k, v in (COLOR if kind == "color" else VALUE).items()}, **new}
        if not s.links:
            to["from"] = [round(q, 6) for q in s.default_value] if kind == "color" else round(s.default_value, 6)
        p.rows.append((i, None, to, to))
    p.empty = all(a == b for _i, a, b, _n in p.rows)
    # who else wears it
    others = [q for q in bpy.data.objects if q != o and any(z.material == m for z in q.material_slots)]
    p.others, p.own = sorted(q.name for q in others), False
    if m.library or others and set(p.others) - set(p.book["all"]) and not ways:
        choices = ("own",) if m.library else ("all", "own")
        if not p.empty or p.conflicts:
            say = f"{m.name} is linked from another file; own gives {o.name} a copy" if m.library else \
                f"{m.name} is also on {', '.join(p.others[:6])}{f' and {len(p.others) - 6} more' if len(p.others) > 6 else ''}. all changes every one of them, own gives {o.name} a copy of its own"
            p.own = clash("shared", say, choices) == "own"
    known = {c["id"] for c in p.conflicts} | {"shared"} | {c for i in items for c in (i, *(f"{i}:{k}" for k in (*COLOR, *VALUE)))}
    if set(resolve) - known:
        raise OpError(f"resolve answers {', '.join(sorted(set(resolve) - known))}, which was not asked")
    request = {k: args.get(k) for k in sorted(allowed - {"plan"})}
    p.digest = digest(json.dumps([request, p.book["revision"], _print(m.node_tree), p.others, o.name, m.name]))
    return p


# ---------------------------------------------------------------- writing

def _write(p, m):
    """Make the plan's rows true on a material, its own or a copy for a picture."""
    dead, now = [], _ours(m.node_tree, p.book)
    names = {}
    for i, a, b, _note in p.rows:
        if a is None and b is not None:
            names[i] = _add(m, i, b, dead).name
        elif b is None:
            _take_out(m, now[i], dead, (p.book["items"].get(i) or {}).get("state", {}).get("from"))
        elif a != b:
            _shift(m, now[i], a, b, dead)
    return dead, names


def _clear(dead):
    for g in dead:
        if g.users == 0:
            bpy.data.node_groups.remove(g)


def _give(o, slots, m):
    """Another material for one object only."""
    was = [(i, o.material_slots[i].link, o.material_slots[i].material) for i in slots]
    alone = o.data.users == 1 and not o.data.library
    for i in slots:
        if not alone:
            o.material_slots[i].link = "OBJECT"
        o.material_slots[i].material = m
    return was


def _copy(m):
    c = m.copy()
    c.use_fake_user = False
    for n in c.node_tree.nodes:
        if n.get(TAG) and n.node_tree:
            n.node_tree = n.node_tree.copy()
    return c


def _own_keys(m):
    """Blender lets a copied material share its keys; editing one would then move the other."""
    mine = {}
    for d in (m, m.node_tree):
        for x in _acts(d):
            was, slot = x.action, x.action_slot.identifier if x.action_slot else None
            if was not in mine:
                mine[was] = was.copy()
            x.action = mine[was]
            if slot:
                x.action_slot = x.action.slots[slot]


def _drop(m):
    groups = [n.node_tree for n in m.node_tree.nodes if n.get(TAG) and n.node_tree]
    acts = {x.action for d in (m, m.node_tree) for x in _acts(d)}
    bpy.data.materials.remove(m)
    for a in acts:
        if not a.users:
            bpy.data.actions.remove(a)
    _clear(groups)


def _commit(p, why):
    m, o, book = p.m, p.o, p.book
    if p.own:
        m = _copy(p.m)
        _own_keys(m)
        was = _give(o, p.slots, m)
        m.name = f"{o.name} {p.m.name}"[:63]
    spare = m.copy()  # if anything fails, the material is this one again
    try:
        dead, names = _write(p, m)
        step = {"why": why, "rows": []}
        now = _ours(m.node_tree, book)
        for i, a, b, note in p.rows:
            old = book["items"].get(i)
            step["rows"].append({"id": i, "before": a, "after": b, "made_before": old["state"] if old else None, "made_after": note})
            if b is None:
                book["items"].pop(i, None)
            else:
                book["items"][i] = {"state": note or b, "name": names.get(i) or now[i].name}
        if p.way == "change":
            if p.own:
                step["own"] = [[i, link] for i, link, _m in was]
                m["bgmcp_looks_from"] = p.m
                book["all"] = []
            elif p.others:
                book["all"] = p.others
            book["history"], book["redo"] = (book["history"] + [step])[-HISTORY:], []
        else:
            a, b = ("history", "redo") if p.way == "undo" else ("redo", "history")
            step = book[a].pop()
            book[b].append(step)
        book["revision"] += 1
        book["done"] = (book["done"] + [[p.digest, book["revision"]]])[-HISTORY:]
        m[BOOK] = json.dumps(book)
    except BaseException:
        name = m.name
        m.user_remap(spare)
        if p.own:
            for i, link, old in was:
                o.material_slots[i].material = old if link == o.material_slots[i].link else None
                o.material_slots[i].link = link
            bpy.data.materials.remove(spare)
            _drop(m)
        else:
            spare.use_fake_user = m.use_fake_user
            bpy.data.materials.remove(m)
            spare.name = name
        raise
    bpy.data.materials.remove(spare)
    _clear(dead)
    if p.way == "undo" and "own" in step and isinstance(m.get("bgmcp_looks_from"), bpy.types.Material):
        first = m["bgmcp_looks_from"]
        if first.node_tree and _print(first.node_tree) == _print(m.node_tree) and _motion(first) == _motion(m):
            for i, link in step["own"]:
                if o.material_slots[i].link != link:
                    o.material_slots[i].material = None
                    o.material_slots[i].link = link
                o.material_slots[i].material = first
            if m.users == 0:
                _drop(m)
            p.notes.append(f"{o.name} has {first.name} again")
            return first
        p.notes.append(f"{m.name} was changed by hand since, so {o.name} keeps its own copy")
    return m


def _brief(p):
    items = []
    for i, a, b, _n in p.rows:
        s = b or a
        end = _socket(p.m, s)
        row = {"id": i, "do": "add" if a is None else "remove" if b is None else "change", "input": f"{_called(end.node)}: {end.name}" if end else s["node"], "fed_by": _fed_by(end) if end else None}
        if a is not None and b is not None:
            row["from"], row["to"] = ({k: q[k] for k in b if k != "below" and a.get(k) != b[k]} for q in (a, b))
            if not row["to"]:
                continue
        elif b is not None:
            row["to"] = {k: b[k] for k in (*COLOR, *VALUE, "where") if k in b}
        items.append(row)
    res = {"object": p.o.name, "material": p.m.name, "revision": p.book["revision"], "plan": p.digest, "changes": items, "conflicts": p.conflicts, "notes": list(p.notes)}
    if p.others:
        res["also_on"] = p.others[:20]
    new = [b for _i, a, b, _n in p.rows if b is not None]
    if any((b["where"] or {}).get("on") in ("crevices", "edges") for b in new):
        res["notes"].append("crevices and edges are found by tracing around each point, which makes renders slower")
    if p.conflicts:
        c = p.conflicts[0]
        res["ask"] = f"{c['say']}. Choose for {c['id']}: {', '.join(c['choices'])}"
    if not p.rows and p.way == "change":  # nothing asked: say what is there
        res["inputs"] = {_called(n): {s.name: _fed_by(s) or ([round(v, 3) for v in s.default_value] if s.type == "RGBA" else round(s.default_value, 3)) for s in _usable(n)} for n in _shaders(p.m.node_tree)[:8]}
        res["adjustments"] = {i: {**{k: v for k, v in _state(p.now[i], x).items() if k in (*COLOR, *VALUE, "where")}, "by_hand": [k for k in {**COLOR, **VALUE} if k in x["state"] and _get(p.now[i], k) != x["state"][k]]} if i in p.now else "deleted by hand"
                              for i, x in p.book["items"].items()}
        res["history"] = [h["why"] for h in p.book["history"]]
    return res


def op_look_plan(args):
    return _brief(_work({k: v for k, v in args.items() if k != "plan"}))


def op_look_apply(args):
    want = args.get("plan")
    if not isinstance(want, str) or not want:
        raise OpError("call look_plan with the same request first and pass its plan value")
    o = _obj(_name(args, "object"))
    for s in o.material_slots:
        for d, rev in _book(s.material)["done"] if s.material else []:
            if d == want:
                return {"object": o.name, "material": s.material.name, "already_applied": True, "applied_as": rev}
    p = _work(args)
    if p.digest != want:
        raise OpError("the material or the request has changed since this plan was made, so nothing was written. Call look_plan again and look at what is different")
    if p.conflicts:
        raise OpError("nothing was written; first answer: " + "; ".join(f"{c['id']} ({c['say']}) choices: {', '.join(c['choices'])}" for c in p.conflicts[:6]))
    res = _brief(p)
    if p.empty and p.way == "change":
        return {**res, "changed": False}
    ids = {k: [i for i, a, b, _n in p.rows if (a is None, b is None) == q and a != b] for k, q in (("added", (True, False)), ("changed_ids", (False, False)), ("removed", (False, True)))}
    m = _commit(p, p.way if p.way != "change" else ", ".join(i for i, *_x in p.rows))
    return {**res, "material": m.name, "notes": list(dict.fromkeys(res["notes"] + p.notes)), "revision": _book(m)["revision"], **ids, "changed": True}


def op_look_options(args):
    """Pictures of up to six versions from one camera. Each is made on a copy of the material, so the material itself is never written."""
    base = {k: args[k] for k in ("object", "material") if k in args}

    def make(row, shoot):
        p = _work({**base, **row})
        res = {k: v for k, v in _brief(p).items() if k in ("plan", "changes", "conflicts", "notes", "ask")}
        if not p.conflicts:
            c, keep = _copy(p.m), p.m.use_fake_user
            dead = []
            try:
                dead, _names = _write(p, c)
                if p.own:
                    was = _give(p.o, p.slots, c)
                else:
                    p.m.user_remap(c)
                shoot()
            finally:
                if p.own:
                    for i, link, old in was:
                        if p.o.material_slots[i].link != link:
                            p.o.material_slots[i].material = None
                            p.o.material_slots[i].link = link
                        p.o.material_slots[i].material = old
                else:
                    c.user_remap(p.m)
                p.m.use_fake_user = keep
                _drop(c)
                _clear(dead)
            res["image"] = True
        return res
    return {"object": _name(args, "object"), **_same_camera(args, {"adjust", "remove", "without", "resolve"}, make), "scene_changed": False}


OPS = {"look_plan": op_look_plan, "look_apply": op_look_apply, "look_options": op_look_options}
