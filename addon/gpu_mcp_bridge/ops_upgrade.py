"""Move a shot to another version of a linked asset and keep what was changed by hand.

Blender itself carries hand changes (library overrides) over to a new file. It does so for a whole value at a time and
says nothing: move a bell sideways in the shot, and a new height from the asset department is lost. Here every changed
value is compared three ways, by axis where that makes sense: as the old version had it, as the new one has it, and as
it stands in the shot. Only when both sides changed the same thing is there a question.
"""

import contextlib
import json
import os
import tempfile
from pathlib import Path

import bpy
from mathutils import Matrix

from . import ops
from .editable_math import digest
from .ops import OpError, _int, _name, _scene
from .ops_studio import _asset, _canonical, _entry, _studio, op_shot_publish

BOOK = "bgmcp_upgrades"
AXES = {"location", "scale", "rotation_euler", "delta_location", "delta_scale", "delta_rotation_euler"}
KINDS = ("objects", "meshes", "curves", "materials", "lights", "cameras", "armatures", "collections", "node_groups", "worlds", "lattices", "shape_keys")
CLOSE = 1e-6
MOST_SHOTS = 50


def _library(name, version=None):
    root, found = _studio() / "assets" / name, []
    for lib in bpy.data.libraries:
        try:
            folder, file = Path(os.path.abspath(bpy.path.abspath(lib.filepath))).relative_to(root).parts
        except ValueError:
            continue
        if file == "asset.blend" and folder[:1] == "v" and folder[1:].isdigit():
            found.append((int(folder[1:]), lib))
    if not found:
        raise OpError(f"this shot does not link the asset {name!r}")
    if version is not None:
        found = [f for f in found if f[0] == version] or [(None, None)]
        if found[0][1] is None:
            raise OpError(f"this shot does not link version {version} of {name!r}")
    if len(found) > 1:
        raise OpError(f"this shot links versions {sorted(v for v, _ in found)} of {name!r}: say which one with from_version")
    return found[0]


def _plain(v):
    """A value that can be compared and written down, or None for what cannot."""
    if isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, bpy.types.ID):
        over = v.override_library
        return {"ref": over.reference.name if over and over.reference else v.name, "own": v.library is None and not over}
    try:
        r = list(v)
    except TypeError:
        return None
    return r if r and all(isinstance(x, (bool, int, float)) for x in r) else None


def _read(idb, path):
    try:
        return _plain(idb.path_resolve(path))
    except (ValueError, KeyError, IndexError, TypeError):
        return None


def _same(a, b):
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return abs(a - b) <= CLOSE * max(1, abs(a), abs(b))
    return a == b


def _ids(lib):
    """Everything that comes from one library, by kind and name."""
    return {(k, x.name): x for k in KINDS for x in getattr(bpy.data, k, ()) if x.library == lib}


def _changed(lib):
    """Values the shot holds in place of the library's: (kind, name, data-block, original, path)."""
    for k in KINDS:
        for x in getattr(bpy.data, k, ()):
            over = x.override_library
            if over is None or over.reference is None or over.reference.library != lib:
                continue
            for p in over.properties:
                ops = {o.operation for o in p.operations}
                if "REPLACE" in ops:
                    yield k, x, over.reference, p.rna_path


def _rows(lib, old, new):
    """Compare every hand-made change with what the new version says."""
    rows = []
    for kind, mine, ref, path in _changed(lib):
        there = new.get((kind, ref.name))
        yours, was = _read(mine, path), _read(ref, path)
        if yours is None or was is None:
            continue
        now = None if there is None else _read(there, path)
        base = {"kind": kind, "item": mine.name, "of": ref.name, "path": path}
        if there is None or now is None:
            rows.append({**base, "id": f"{ref.name}.{path}", "was": was, "asset": None, "yours": yours})
        elif path.rpartition(".")[2] in AXES and isinstance(was, list) and len(was) == len(now) == len(yours):
            for i, axis in enumerate("xyz"[:len(was)]):
                if not (_same(yours[i], was[i]) and _same(now[i], was[i])):
                    rows.append({**base, "id": f"{ref.name}.{path}.{axis}", "index": i, "was": was[i], "asset": now[i], "yours": yours[i]})
        elif not (_same(yours, was) and _same(now, was)):
            rows.append({**base, "id": f"{ref.name}.{path}", "was": was, "asset": now, "yours": yours})
    for r in rows:
        mine, theirs = not _same(r["yours"], r["was"]), r["asset"] is None or not _same(r["asset"], r["was"])
        r["state"] = ("conflict" if r["asset"] is None or not _same(r["asset"], r["yours"]) else "same") if mine and theirs else "yours" if mine else "asset"
    return sorted(rows, key=lambda r: r["id"])


def _leaning(gone):
    """Things of the shot's own that use a part the new version no longer has."""
    out, users = [], bpy.data.user_map(subset=set(gone)) if gone else {}
    for x, by in users.items():
        for u in by:
            if u.library is None and u.override_library is None and not isinstance(u, (bpy.types.Scene, bpy.types.Collection)):
                out.append((x.name, u.name))
    return sorted(set(out))


def _short(v):
    return [round(x, 5) if isinstance(x, float) else x for x in v] if isinstance(v, list) else round(v, 5) if isinstance(v, float) else v


class _Plan:
    pass


def _work(args):
    p = _Plan()
    p.name, p.to = _name(args), _int(args, "version", None, 1, 9999)
    p.answers = dict(args.get("resolve") or {})
    p.start, p.lib = _library(p.name, _int(args, "from_version", None, 1, 9999) if args.get("from_version") is not None else None)
    if p.start == p.to:
        raise OpError(f"this shot already links version {p.to} of {p.name!r}")
    p.old_blend, old = _asset(p.name, p.start)
    p.blend, p.record = _asset(p.name, p.to)
    if old["collection"] != p.record["collection"]:
        raise OpError(f"the asset's collection was renamed from {old['collection']!r} to {p.record['collection']!r}: publish it under its old name")
    if any(Path(os.path.abspath(bpy.path.abspath(x.filepath))) == p.blend for x in bpy.data.libraries):
        raise OpError(f"this shot links version {p.to} of {p.name!r} too: remove one of the two first")
    p.was = _ids(p.lib)
    before = set(bpy.data.libraries)
    with bpy.data.libraries.load(str(p.blend), link=True) as (source, data):
        data.collections = [p.record["collection"]] if p.record["collection"] in source.collections else []
    extra = [x for x in bpy.data.libraries if x not in before]
    if not extra:
        raise OpError("asset collection is missing from the library")
    try:
        new = _ids(extra[0])
        p.rows = _rows(p.lib, p.was, new)
        objects = lambda ids: {n for k, n in ids if k == "objects"}
        p.added, p.removed = sorted(objects(new) - objects(p.was)), sorted(objects(p.was) - objects(new))
        gone = [x for key, x in p.was.items() if key not in new]
        gone += [x for x in bpy.data.objects if x.override_library and x.override_library.reference in gone]
        p.leaning = _leaning(gone)
    finally:
        for x in extra:
            bpy.data.libraries.remove(x)
    ids = {r["id"] for r in p.rows if r["state"] == "conflict"}
    ids |= {f"{part}.used_by.{user}" for part, user in p.leaning}
    for k, v in p.answers.items():
        if k not in ids:
            raise OpError(f"resolve: there is no conflict called {k!r}; there are {sorted(ids)}")
        if v not in ("keep", "take") or (v == "keep" and (".used_by." in k or next(r for r in p.rows if r["id"] == k)["asset"] is None)):
            raise OpError(f"resolve: {k} can be " + ("take, which accepts that the part is gone" if v == "keep" else "keep or take"))
    p.open = sorted(ids - p.answers.keys())
    p.digest = digest(json.dumps([p.name, p.start, p.to, p.record["blend"]["sha256"], p.rows, p.added, p.removed, p.leaning, sorted(p.answers.items())]))
    return p


def _brief(p):
    conflicts = [{"id": r["id"], "item": r["item"], "was": _short(r["was"]), "asset": _short(r["asset"]), "yours": _short(r["yours"]),
                  "why": "the new version no longer has this" if r["asset"] is None else "changed in the asset and in this shot"}
                 for r in p.rows if r["state"] == "conflict"]
    conflicts += [{"id": f"{part}.used_by.{user}", "item": user, "why": f"{user} uses {part}, which the new version no longer has"} for part, user in p.leaning]
    res = {"asset": p.name, "from": p.start, "to": p.to, "plan": p.digest,
           "kept_by_hand": [r["id"] for r in p.rows if r["state"] == "yours"], "from_asset": [r["id"] for r in p.rows if r["state"] == "asset"],
           "added": p.added, "removed": p.removed, "conflicts": conflicts}
    if p.open:
        res["next"] = "Ask the person about: " + ", ".join(p.open) + ". Then send resolve with keep (theirs) or take (the asset's)."
    return res


def _own():
    """The shot's own things, to show that an upgrade leaves them alone."""
    out = {}
    for o in bpy.data.objects:
        if o.library is None and o.override_library is None:
            d = o.data
            out[o.name] = [[x for row in o.matrix_basis for x in row], o.parent.name if o.parent else None, len(o.constraints), len(o.modifiers), d.name if d else None,
                           [getattr(d, k) for k in ("lens", "energy", "sensor_width") if hasattr(d, k)], bool(o.animation_data and o.animation_data.action)]
    return out


def _swap(lib, blend):
    lib.filepath = bpy.path.relpath(str(blend)) if bpy.data.filepath and lib.filepath.startswith("//") else str(blend)
    lib.reload()


def _find(kind, name):
    return next((x for x in getattr(bpy.data, kind) if x.name == name and x.library is None), None)


def _put(r, value):
    x = _find(r["kind"], r["item"])
    if x is None:
        return False
    owner, _, last = r["path"].rpartition(".")
    owner = x.path_resolve(owner) if owner else x
    if isinstance(value, dict):
        kind = owner.bl_rna.properties[last].fixed_type.identifier
        fits = [i for k in KINDS for i in getattr(bpy.data, k) if i.bl_rna.identifier == kind and _plain(i) == value]
        value = next((i for i in fits if i.library is None), fits[0] if fits else None)
    if "index" in r:
        getattr(owner, last)[r["index"]] = value
    else:
        setattr(owner, last, value)
    x.update_tag()
    return True


def _hung(gone):
    """The shot's own objects that hang from a part the new version no longer has, and how they hang."""
    out = []
    for o in bpy.data.objects:
        if o.library is None and o.override_library is None and o.parent and _base(o.parent) in gone:
            out.append({"item": o.name, "parent": _base(o.parent), "type": o.parent_type, "bone": o.parent_bone, "world": [list(r) for r in o.matrix_world],
                        "inverse": [list(r) for r in o.matrix_parent_inverse], "basis": [list(r) for r in o.matrix_basis]})
    return out


def _base(x):
    over = x.override_library
    return over.reference.name if over and over.reference else x.name


def _let_go(hung):
    """They stay where they stood, on their own."""
    for h in hung:
        o = _find("objects", h["item"])
        o.parent, o.matrix_world = None, Matrix(h["world"])


def _hang(hung):
    """Hang them back, unless they were moved or hung elsewhere by hand since. Gives those names."""
    later = []
    bpy.context.view_layer.update()
    for h in hung:
        o = _find("objects", h["item"])
        old = [x for x in bpy.data.objects if _base(x) == h["parent"] and (x.override_library or x.library)]
        old = next((x for x in old if x.override_library), old[0] if old else None)
        if o is None or old is None or o.parent or not all(_same(list(a), b) or all(abs(i - j) < 1e-4 for i, j in zip(a, b)) for a, b in zip(o.matrix_world, h["world"])):
            later.append(h["item"])
            continue
        o.parent, o.parent_type = old, h["type"]
        if h["bone"]:
            o.parent_bone = h["bone"]
        o.matrix_parent_inverse, o.matrix_basis = Matrix(h["inverse"]), Matrix(h["basis"])
    return later


def _value(r):
    x = _find(r["kind"], r["item"])
    v = None if x is None else _read(x, r["path"])
    return v[r["index"]] if v is not None and "index" in r else v


def _books():
    return json.loads(_scene().get(BOOK, "{}"))


def _undo(name):
    books = _books()
    book = books.get(name)
    if not book:
        raise OpError(f"there is no upgrade of {name!r} to take back in this shot")
    version, lib = _library(name)
    if version != book["to"]:
        raise OpError(f"this shot links version {version} of {name!r} now, not the {book['to']} it was upgraded to")
    blend, _ = _asset(name, book["from"])
    now = {r["id"]: _value(r) for r in book["rows"]}
    _swap(lib, blend)
    later = []
    for r in book["rows"]:
        hand = now[r["id"]] is not None and not _same(now[r["id"]], r["wrote"])
        _put(r, now[r["id"]] if hand else r["yours"])
        later += [r["id"]] if hand else []
    later += _hang(book["hung"])
    del books[name]
    _scene()[BOOK] = json.dumps(books)
    bpy.context.view_layer.update()
    return {"asset": name, "from": book["to"], "to": book["from"], "undone": True, "kept_later_hand_changes": later}


def op_asset_compare(args):
    return _brief(_work(args))


def op_asset_upgrade(args):
    if args.get("undo"):
        return _undo(_name(args))
    p = _work(args)
    want = args.get("plan")
    if p.open:
        raise OpError("both sides changed the same thing: " + ", ".join(p.open) + ". Nothing was changed. Ask the person, then send resolve")
    if want != p.digest:
        raise OpError("the plan is out of date: the shot or the request changed since asset_compare. Nothing was changed. Compare again")
    path, hung = p.lib.filepath, _hung(p.removed)
    loose = {h["item"] for h in hung}
    own = {k: v for k, v in _own().items() if k not in loose}
    for r in p.rows:
        r["wrote"] = r["asset"] if r["state"] == "asset" or p.answers.get(r["id"]) == "take" else r["yours"]
    rows = [r for r in p.rows if r["asset"] is not None]
    try:
        _swap(p.lib, p.blend)
        for r in rows:
            if not _put(r, r["wrote"]):
                raise OpError(f"{r['id']} is missing after the upgrade")
        _let_go(hung)
        bpy.context.view_layer.update()
        left = _own()
        wrong = [r["id"] for r in rows if not _same(_value(r), r["wrote"])] + [k for k, v in own.items() if left.get(k) != v]
        if wrong:
            raise OpError("the upgrade would change " + ", ".join(wrong[:6]))
    except Exception as e:
        p.lib.filepath = path
        p.lib.reload()
        for r in rows:
            _put(r, r["yours"])
        _let_go(hung)
        _hang(hung)
        bpy.context.view_layer.update()
        raise OpError(f"{e}. The shot was put back to version {p.start}") from e
    books = _books()
    books[p.name] = {"from": p.start, "to": p.to, "hung": hung, "rows": [{k: r[k] for k in ("id", "kind", "item", "path", "yours", "wrote", "index") if k in r} for r in p.rows]}
    _scene()[BOOK] = json.dumps(books)
    res = _brief(p)
    res.update(applied=True, own_objects_unchanged=len(own))
    if hung:
        res["let_go"] = sorted(loose)
    return res


def _versions(d):
    return sorted(int(v.name[1:]) for v in d.glob("v[0-9][0-9][0-9][0-9]") if (v / "publish.json").is_file())


@contextlib.contextmanager
def _set_aside():
    """Keep the open scene, saved or not, while other files are opened."""
    private = os.path.join(ops.WORKSPACE, ".bgmcp")
    os.makedirs(private, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="aside-", dir=private) as d:
        keep = os.path.join(d, "scene.blend")
        bpy.ops.wm.save_as_mainfile(filepath=keep, copy=True, compress=False, check_existing=False)
        try:
            yield
        finally:
            bpy.ops.wm.open_mainfile(filepath=keep, load_ui=False, use_scripts=False)


def _open_shot(name, version):
    """Open one published shot after checking that it is the file that was published."""
    d = _studio() / "shots" / name / f"v{version:04d}"
    blend = _canonical(d / "shot.blend")
    record = json.loads(_canonical(d / "publish.json").read_text(encoding="utf-8"))
    if not blend.is_file() or record["blend"] != _entry(blend):
        raise OpError("the published file is not the one that was published")
    bpy.ops.wm.open_mainfile(filepath=str(blend), load_ui=False, use_scripts=False)


def op_shots_upgrade(args):
    """One asset version for many published shots. Each shot gets a new version, and none that was published changes."""
    if not bpy.app.background:
        raise OpError("this opens one shot after another, so it does not run in a Blender window somebody works in. Use asset_upgrade in the open shot")
    asset, to, resolve = _name(args, "asset"), _int(args, "version", None, 1, 9999), args.get("resolve") or {}
    _asset(asset, to)
    root, linked = _studio() / "shots", {}
    for d in sorted(root.iterdir()) if root.is_dir() else ():
        have = _versions(d) if d.is_dir() and not d.is_symlink() else []
        if have:
            pins = json.loads((d / f"v{have[-1]:04d}" / "publish.json").read_text(encoding="utf-8"))["assets"]
            linked[d.name] = (have[-1], {a["version"] for a in pins if a["name"] == asset})
    names = args.get("shots") or [n for n, (_, pins) in linked.items() if pins]
    for n in [*names, *resolve]:
        if n not in linked:
            raise OpError(f"there is no published shot called {n!r}")
        if not linked[n][1]:
            raise OpError(f"shot {n!r} does not link the asset {asset!r}")
        if n not in names:
            raise OpError(f"resolve: {n!r} is not one of the shots asked for")
    current = [n for n in names if to in linked[n][1]]
    names = [n for n in dict.fromkeys(names) if n not in current]
    if not names:
        raise OpError(f"every shot already links version {to} of {asset!r}" if current else f"no published shot links the asset {asset!r}")
    if len(names) > MOST_SHOTS:
        raise OpError(f"{len(names)} shots link it: name at most {MOST_SHOTS} in shots, and send the rest after")
    ask = lambda n: {"name": asset, "version": to, "resolve": resolve.get(n) or {}}
    rows = []
    with _set_aside():
        for i, n in enumerate(names):
            ops.progress(f"comparing shot {n} ({i + 1} of {len(names)})")
            try:
                _open_shot(n, linked[n][0])
                brief = op_asset_compare(ask(n))
            except OpError as e:
                raise OpError(f"{n}: {e}. Nothing was published. Leave this shot out with shots, or put it right first") from None
            brief.pop("next", None)
            left = [c["id"] for c in brief["conflicts"] if c["id"] not in ask(n)["resolve"]]
            rows.append({"shot": n, "from_shot_version": linked[n][0], "state": "asks" if left else "ready", **({"open": left} if left else {}), **{k: v for k, v in brief.items() if k not in ("asset", "to")}})
        plan = digest(json.dumps([asset, to, [[r["shot"], r["from_shot_version"], r["plan"]] for r in rows]]))
        res = {"asset": asset, "to": to, "applied": False, "plan": plan, "shots": rows, **({"already_there": current} if current else {})}
        waiting = [f"{r['shot']}: {', '.join(r['open'])}" for r in rows if r["state"] == "asks"]
        want = args.get("plan")
        if want is None:
            if waiting:
                res["next"] = "Ask the person about " + "; ".join(waiting) + ". Then send resolve, by shot, with keep (theirs) or take (the asset's), or name only the other shots in shots."
            return res
        if waiting:
            raise OpError("both sides changed the same thing in " + "; ".join(waiting) + ". Nothing was published. Ask the person, then send resolve, or leave the shot out")
        if want != plan:
            raise OpError("the plan is out of date: a shot, the asset or the request changed. Nothing was published. Ask again without plan")
        done = []
        for i, r in enumerate(rows):
            n = r["shot"]
            ops.progress(f"publishing shot {n} ({i + 1} of {len(rows)})")
            try:
                _open_shot(n, r["from_shot_version"])
                op_asset_upgrade({**ask(n), "plan": r["plan"]})
                op_shot_publish({"name": n, "version": r["from_shot_version"] + 1})
            except OpError as e:
                raise OpError(f"{n}: {e}. Published before it stopped: {', '.join(done) or 'nothing'}. Every older version is as it was") from None
            r.update(state="published", published=r["from_shot_version"] + 1)
            done.append(f"{n} v{r['published']}")
    res["applied"] = True
    return res


def op_shot_list(args):
    """Every published shot at its newest version, with what it links and what has a newer version."""
    root, newest, shots = _studio(), {}, []
    if (root / "assets").is_dir():
        newest = {d.name: max(_versions(d), default=0) for d in (root / "assets").iterdir() if d.is_dir()}
    want = args.get("asset")
    for d in sorted((root / "shots").iterdir()) if (root / "shots").is_dir() else ():
        have = _versions(d) if d.is_dir() and not d.is_symlink() else []
        if not have:
            continue
        r = json.loads((d / f"v{have[-1]:04d}" / "publish.json").read_text(encoding="utf-8"))
        pins = [{"name": a["name"], "version": a["version"], **({"newest": newest[a["name"]]} if newest.get(a["name"], 0) > a["version"] else {}), "license": a.get("rights", {}).get("license")} for a in r["assets"]]
        if want and not any(a["name"] == want for a in pins):
            continue
        shots.append({"shot": d.name, "version": have[-1], "frames": r["frames"], **({"setup": r["setup"]} if "setup" in r else {}), "assets": pins, "behind": any("newest" in a for a in pins), "license_missing": sorted({a["name"] for a in pins if not a["license"]})})
    return {"shots": shots[:200], **({"left_out": len(shots) - 200} if len(shots) > 200 else {})}


OPS = {"asset_compare": op_asset_compare, "asset_upgrade": op_asset_upgrade, "shots_upgrade": op_shots_upgrade, "shot_list": op_shot_list}
