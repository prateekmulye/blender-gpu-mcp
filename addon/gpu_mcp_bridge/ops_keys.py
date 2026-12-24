"""Change keys that are already there: move, stretch, copy or delete them.

Works on whole objects or on one address, for every kind of key (transforms,
bones, shape keys, lights, materials). Reads and checks everything first, so a
refused call changes nothing, and never touches another object's motion by
accident.
"""

import bpy
from bpy_extras import anim_utils

from .ops import OpError, _choice, _obj, _num, _scene
from .ops_anim import FRAME_LIMIT, _frame
from .ops_rna import _resolve

NEAR = 1e-3
STYLE = ("interpolation", "easing", "amplitude", "period", "back", "handle_left_type", "handle_right_type", "type")


def _where(text):
    """[(data-block, path prefix)] for an object name or an address."""
    if "/" not in text:
        o = _obj(text)
        blocks = [o, o.data, getattr(o.data, "shape_keys", None)]
        return [(b, "") for b in blocks if b is not None]
    owner = _resolve(text)
    if not hasattr(owner, "bl_rna") or isinstance(owner, bpy.types.bpy_prop_collection):
        raise OpError(f"{text} must be a single item")
    if isinstance(owner, bpy.types.ID):
        blocks = [owner, getattr(owner, "node_tree", None), getattr(owner, "data", None), getattr(owner, "shape_keys", None)]
        return [(b, "") for b in blocks if isinstance(b, bpy.types.ID)]
    try:
        return [(owner.id_data, owner.path_from_id())]
    except (ValueError, AttributeError):
        raise OpError(f"{text} cannot hold keys")


def _matches(path, prefix, prop, bones):
    if prefix and path != prefix and not path.startswith((prefix + ".", prefix + "[")):
        return False
    if prop and path != prop and not path.endswith(("." + prop, f'["{prop}"]')):
        return False
    return not bones or any(path.startswith(f'pose.bones["{b}"]') for b in bones)


def _play_in_strips(action):
    return sorted({o.name for o in bpy.data.objects if o.animation_data
                   for t in o.animation_data.nla_tracks for s in t.strips if s.action == action})


def op_edit_keys(args):
    do = _choice(args, "do", None, ("move", "stretch", "copy", "delete"))
    needs = {"move": "by", "copy": "by", "stretch": "factor"}
    for key in ("by", "factor", "pivot"):
        if key in args and key != needs.get(do) and not (key == "pivot" and do == "stretch"):
            raise OpError(f"{key} does not belong to {do}")
    if do in needs and needs[do] not in args:
        raise OpError(f"{do} needs {needs[do]}")
    by = _frame(args.get("by", 0), "by")
    if do in ("move", "copy") and by == 0:
        raise OpError("by must not be 0")
    factor = _num(args, "factor", 1, 0.01, 100)
    targets = args.get("targets")
    if not isinstance(targets, list) or not targets or not all(isinstance(t, str) and t for t in targets):
        raise OpError("targets must list object names or addresses")
    prop, bones, index = args.get("prop"), args.get("bones"), args.get("index")
    lo = _frame(args.get("from", -FRAME_LIMIT), "from") - NEAR
    hi = _frame(args.get("to", FRAME_LIMIT), "to") + NEAR
    if lo > hi:
        raise OpError("from must not be after to")
    pick = _choice(args, "pick", "all", ("all", "first", "last"))

    # Find the keys.
    found, seen, empty = [], set(), []
    for text in targets:
        any_here = False
        for block, prefix in _where(text):
            ad = block.animation_data
            if ad is None or ad.action is None or ad.action_slot is None:
                continue
            bag = anim_utils.action_get_channelbag_for_slot(ad.action, ad.action_slot)
            for f in bag.fcurves if bag else ():
                spot = (block, f.data_path, f.array_index)
                if spot in seen or (index is not None and f.array_index != index) or not _matches(f.data_path, prefix, prop, bones):
                    continue
                at = [k.co.x for k in f.keyframe_points if lo <= k.co.x <= hi]
                if at:
                    seen.add(spot)
                    any_here = True
                    found.append((block, f, at))
        if not any_here:
            empty.append(text)
    if empty:
        strips = [t for t in empty if "/" not in t and bpy.data.objects[t].animation_data and bpy.data.objects[t].animation_data.nla_tracks]
        raise OpError(f"no keys match on {', '.join(empty)}. " + (
            f"{strips[0]} plays strips: time those with nla_strip" if strips else "anim_info lists what has keys and at which frames"))
    if pick != "all":
        end = (min if pick == "first" else max)(x for _b, _f, at in found for x in at)
        found = [(b, f, [end]) for b, f, at in found if any(abs(x - end) < NEAR for x in at)]
    first, last = min(min(at) for *_x, at in found), max(max(at) for *_x, at in found)
    pivot = _frame(args.get("pivot", first), "pivot")

    def new(x):
        return pivot + (x - pivot) * factor if do == "stretch" else x + by

    # Check everything before anything moves.
    if do != "delete":
        for x in (first, last):
            if abs(new(x)) > FRAME_LIMIT:
                raise OpError(f"that puts a key at frame {new(x):g}, past Blender's limit")
    plan, others, hits = [], {}, set()
    named = {b for b, _f, _at in found}
    for block, f, at in found:
        act, slot = block.animation_data.action, block.animation_data.action_slot
        if not act.is_editable:
            raise OpError(f"the motion on {block.name} is linked from another file. Copy it to this shot first (pose_keys copy_linked_action)")
        if f.lock:
            raise OpError(f"{f.data_path} on {block.name} is locked, so its keys stay as they are. Unlock it with set_props first")
        users = [u for u in slot.users() if u not in named]
        if users:
            others.setdefault(block, users)
        chosen = {round(x, 3) for x in at}
        land = {round(new(x), 3) for x in at} if do != "delete" else set()
        stay = {round(k.co.x, 3) for k in f.keyframe_points} - (chosen if do != "copy" else set())
        hits |= land & stay
        plan.append([block, f.data_path, f.array_index, chosen, land & stay])
    if hits and not args.get("replace"):
        raise OpError(f"other keys are already at frame {', '.join(f'{x:g}' for x in sorted(hits)[:8])}. "
                      "Pick another distance, include those keys, or give replace true to overwrite them")

    # An action shared with other objects is copied first, so only what was named changes.
    shared, out = bool(args.get("shared")), {}
    strips = sorted({n for a in {b.animation_data.action for b, *_ in plan} for n in _play_in_strips(a)})
    if others and shared:
        out["also_changed"] = sorted({u.name for us in others.values() for u in us})
    elif others:
        copies = {}
        for block in others:
            ad = block.animation_data
            was = (ad.action, ad.action_slot.identifier)
            if was not in copies:
                copies[was] = ad.action.copy()
            ad.action = copies[was]
            ad.action_slot = copies[was].slots[was[1]]
        out["own_motion"] = "this motion was shared, so only the named objects got a changed copy; shared true changes them all"

    count, ends = 0, []
    done = set()
    for block, path, i, chosen, over in plan:
        ad = block.animation_data
        bag = anim_utils.action_get_channelbag_for_slot(ad.action, ad.action_slot)
        f = bag.fcurves.find(path, index=i)
        spot = (ad.action, ad.action_slot.handle, path, i)
        if spot in done:
            continue  # two named objects that share one curve: change it once
        done.add(spot)
        pts = f.keyframe_points
        count += sum(round(k.co.x, 3) in chosen for k in pts)
        saved = [(new(k.co.x), k.co.y, tuple(k.handle_left), tuple(k.handle_right), {s: getattr(k, s) for s in STYLE})
                 for k in pts if do == "copy" and round(k.co.x, 3) in chosen]
        gone = chosen if do == "delete" else over
        for n in reversed(range(len(pts))):  # before anything moves: keys are found by frame
            if round(pts[n].co.x, 3) in gone:
                pts.remove(pts[n], fast=True)
        if do in ("move", "stretch"):
            for k in pts:
                if round(k.co.x, 3) in chosen:
                    x, left, right = k.co.x, k.handle_left.x, k.handle_right.x
                    k.co.x = new(x)
                    k.handle_left.x = new(x) + (left - x) * factor
                    k.handle_right.x = new(x) + (right - x) * factor
        for x, y, left, right, style in saved:
            k = pts.insert(x, y, options={"FAST"})
            for s, v in style.items():
                setattr(k, s, v)
            k.handle_left, k.handle_right = (left[0] + by, left[1]), (right[0] + by, right[1])
        if len(pts) == 0:
            bag.fcurves.remove(f)
            continue
        f.update()
        ends += [pts[0].co.x, pts[-1].co.x]
    _scene().frame_set(_scene().frame_current)
    out = {"do": do, "keys": count, "channels": len(done), "were": [round(first, 3), round(last, 3)],
           "now": None if do == "delete" else [round(new(first), 3), round(new(last), 3)],
           "keys_run": [round(min(ends), 3), round(max(ends), 3)] if ends else None, **out}
    if ends and max(ends) > _scene().frame_end:
        out["note"] = f"the last key is after the timeline's end (frame {_scene().frame_end}); set_timeline frame_end shows it"
    if strips:
        out["also_in_strips"] = strips
    return out


OPS = {"edit_keys": op_edit_keys}
