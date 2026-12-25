"""The plants of an editable world: what each is grown from, how branches cut or
leaves removed by hand come through a change, and the lighter copies that stand
in for a tree far away.

A tree is a mesh of wood with a point for each leaf, so pruning is deleting.
Every vertex has a number that the season and the amount of blossom do not
change. That is how a cut is recognised, and why it stays when more blossom is
asked for."""


import bpy
import numpy as np

from . import editable_math as M
from . import ops_worlds as W
from . import plant_build as B
from . import plant_math as G

TAG = "bgmcp_part"
KEPT = "bgmcp_kept"  # on a collection with the leaf shapes of one tree that was kept as it is
FAR = "bgmcp_far"  # on the copies that stand in for a tree further away: "<world id>/<part id>/<level>"
LEVELS = 3
REACH = (90.0, 520.0)  # a leaf this many times its own length away is about 18, and about 3, points wide in an HD picture


def new(layer):
    """Whether a layer's plants come from this generator. Worlds saved before it keep the plants they have."""
    return bool(layer.get("look")) and layer["kind"] in (*G.TREES, *G.GROUND)


def is_tree(layer):
    return new(layer) and layer["kind"] in G.TREES


def recipe(spec, layer, i):
    """All that decides how plant i of a layer grows."""
    kind = layer["kind"]
    seed = M.stream_key(spec["seed"], layer["id"], i) % 1_000_000 // 4 * 4 + i
    more = {k: layer.get(k) for k in ("age", "trunk")} if kind in G.TREES else {"of": litter_of(spec, layer)} if kind == "litter" else {}
    return {"kind": kind, "size": layer["size"] or M.SIZES[kind], "seed": seed, "season": "summer" if kind == "pine" else spec["season"],
            "bloom": layer["bloom"] if kind == "blossom" and spec["season"] == "spring" else 1.0, **more}


def litter_of(spec, layer):
    """What lies on the ground came from the trees it lies under."""
    host = next((x for x in spec["layers"] if x["id"] == layer.get("under")), None) or next((x for x in spec["layers"] if x["kind"] in G.TREES and x["kind"] not in ("bush", "pine")), None)
    return host["kind"] if host is not None and host["kind"] in G.TREES else "broadleaf"


def key(layer, how):
    return M.digest("plant", layer["look"], how)


def grow(how):
    made = G.plant(**how)
    if how["kind"] in G.TREES:
        made["drawn"] = drawn(made, G.shapes(how["kind"], how["season"]))
    return made


def shape_ids(layer, season):
    """The leaf shapes of a layer: part id, level and place in the row. Blossoms and leaves of a cherry never share an id."""
    rows = G.shapes(layer["kind"], season)
    skip = 4 if layer["kind"] == "blossom" and season != "spring" else 0
    return [(f"{layer['id']}.leaves.{level}{n + skip}", level, n) for level, row in enumerate(rows) for n in range(len(row))]


def crown_of(made):
    """Half the width of a tree's crown, how high it starts and where it ends."""
    leaf = made["leaf"] > 0 if "leaf" in made else np.isin(np.arange(len(made["co"])), made["loops"][np.repeat(made["slot"], made["sizes"]) > 0])
    c = made["co"][leaf] if leaf.any() else made["co"]
    return _crown(c)


def _crown(c):
    return float(np.percentile(np.hypot(c[:, 0], c[:, 1]), 97)), float(np.percentile(c[:, 2], 3)), float(c[:, 2].max())


def crown_of_mesh(o):
    me = o.data
    n = len(me.vertices)
    co = np.empty(n * 3, np.float32)
    me.vertices.foreach_get("co", co)
    on = np.zeros(n, bool)
    if me.attributes.get("leaf"):
        leaf = np.empty(n, np.int32)
        me.attributes["leaf"].data.foreach_get("value", leaf)
        on = leaf > 0
    else:
        slot, sizes, loops = np.empty(len(me.polygons), np.int32), np.empty(len(me.polygons), np.int32), np.empty(len(me.loops), np.int32)
        me.polygons.foreach_get("material_index", slot)
        me.polygons.foreach_get("loop_total", sizes)
        me.loops.foreach_get("vertex_index", loops)
        on[loops[np.repeat(slot, sizes) > 0]] = True
    co = co.reshape(-1, 3)
    return _crown(co[on] if on.any() else co) if n else (0.0, 0.0, 0.0)


def drawn(made, shapes):
    """Triangles of a whole tree near, midway and far."""
    leaf, rank = made["leaf"], made["rank"]
    thick = made["thick"][made["loops"]].reshape(-1, 4).mean(1)
    height = float(made["co"][:, 2].max())
    out = []
    for level in range(LEVELS):
        n = 2 * int((thick >= B.THIN[level] * height).sum())
        if shapes[level]:
            each = np.array([0, *(int((s["sizes"] - 2).sum()) for s in shapes[level])])
            n += int(each[leaf[(leaf > 0) & (rank < B.SHARES[level])]].sum())
        out.append(n)
    return np.array(out, np.int64)


# ---------------------------------------------------------------- where plants grow

BANK = 7.0  # metres over which the wet of the water's edge fades into ordinary ground
FAR_BANK = 30.0  # beyond this water makes no difference at all, so a far wood stays as it is when a stream rises


def wild(layer):
    return bool(layer.get("wild") or layer.get("under"))


def in_order(layers):
    """Trees first, then what grows under them. Worlds that do not use this keep the order they have."""
    if not any(wild(x) for x in layers):
        return layers
    return sorted(layers, key=lambda x: (0 if x["kind"] in G.TREES and x["kind"] != "bush" else 1 if x["kind"] == "bush" else 2))


def stand(p, layer, there):
    """Note where the trees of a layer will stand. Those of earlier layers shade the later ones."""
    if layer["kind"] in G.TREES and any(wild(x) for x in p.spec["layers"]):
        p.canopy += _crowns(layer, next((x.made for x in p.parts if x.id == layer["id"]), None) or _standing(there.get(layer["id"], [None])[0]))


def canopy_now(spec, there):
    return [c for x in spec["layers"] if x["kind"] in G.TREES for c in _crowns(x, _standing(there.get(x["id"], [None])[0]))]


def _standing(o):
    if o is None or o.type != "MESH" or o.data.attributes.get("grow") is None:
        return None
    n = len(o.data.vertices)
    co, grown = np.empty(n * 3, np.float32), np.empty(n, np.float32)
    o.data.vertices.foreach_get("co", co)
    o.data.attributes["grow"].data.foreach_get("value", grown)
    return {"co": co.reshape(-1, 3), "grow": grown}


def _crowns(layer, made):
    if made is None:
        return []
    grown = np.asarray(made["grow"], float)
    return [{"id": layer["id"], "kind": layer["kind"], "co": np.asarray(made["co"], float), "wide": crown_width(layer) * grown, "trunk": 0.03 * (layer["size"] or M.SIZES[layer["kind"]]) * grown}]


def crown_width(layer):
    """Half the width of a full-size crown."""
    return G.species(layer["kind"], layer.get("age"))["wide"] * (layer["size"] or M.SIZES[layer["kind"]])


def canopy_key(p, layer):
    """What a layer that grows by itself depends on besides the land: every tree that stands before it."""
    return [[c["id"], M.digest(c["co"].astype(np.float32), c["wide"].astype(np.float32))] for c in p.canopy] if wild(layer) else []


def close(x, y, tx, ty, reach, each=None, most=None):
    """Every pair of a place and a tree that are within reach of each other, and how far apart they are. each: how far each
    tree reaches, where that differs. More pairs than most are refused before they fill the memory."""
    if not len(x) or not len(tx):
        return np.zeros(0, int), np.zeros(0, int), np.zeros(0)
    x0, y0 = min(x.min(), tx.min()), min(y.min(), ty.min())
    cx, cy = ((v - o) // reach for v, o in ((x, x0), (y, y0)))
    ux, uy = ((v - o) // reach for v, o in ((tx, x0), (ty, y0)))
    wide = max(cy.max(), uy.max()) + 3
    home = (ux + 1) * wide + uy + 1
    by = np.argsort(home, kind="stable")
    home = home[by]
    first, second, far, found = [], [], [], 0
    for a in (-1, 0, 1):
        for b in (-1, 0, 1):
            cell = (cx + 1 + a) * wide + cy + 1 + b
            lo, hi = np.searchsorted(home, cell, "left"), np.searchsorted(home, cell, "right")
            many = hi - lo
            part = np.cumsum(many) // 4_000_000  # so many at a time
            for k in np.split(np.arange(len(x)), np.flatnonzero(np.diff(part)) + 1):
                n = many[k]
                i = np.repeat(k, n)
                j = by[np.arange(len(i)) - np.repeat(np.cumsum(n) - n, n) + np.repeat(lo[k], n)]
                d = np.hypot(x[i] - tx[j], y[i] - ty[j])
                ok = d < (reach if each is None else each[j])
                first.append(i[ok])
                second.append(j[ok])
                far.append(d[ok])
                found += len(first[-1])
                if most is not None and found > most:
                    raise ValueError("the plants stand too close together for this much land")
    return np.concatenate(first), np.concatenate(second), np.concatenate(far)


def shade(canopy, x, y):
    """The share of the sky that crowns take away, 0 to 1, and how close the nearest trunk is, in its own widths."""
    left, trunk = np.ones(len(x)), np.full(len(x), np.inf)
    for c in canopy:
        if not len(c["co"]):
            continue
        for part in range(0, len(x), 200_000):
            at = slice(part, part + 200_000)
            i, j, d = close(x[at], y[at], c["co"][:, 0], c["co"][:, 1], float(c["wide"].max()) * 1.25)
            t = np.clip(1.25 - d / c["wide"][j], 0, 1) / 0.6
            np.multiply.at(left[at], i, 1 - 0.8 * np.minimum(t, 1))
            np.minimum.at(trunk[at], i, d / c["trunk"][j])
    return 1 - left, trunk


def land_at(land, layer, x, y, z, nor):
    """What the land offers: wet, warm and deep, each 0 to 1."""
    if land is None:
        flat = nor[:, 2] if nor is not None else np.ones(len(x))
        return {"wet": np.full(len(x), 0.4), "warm": np.full(len(x), 0.6), "deep": np.clip(1.6 * flat - 0.6, 0, 1)}
    shore, slope = land.at(land.shore, x, y), land.at(land.slope, x, y)
    n = land.normal(x, y)
    from_water = np.where(shore < FAR_BANK, np.exp(-np.maximum(shore, 0) / BANK), 0.0)
    south = -n[:, 1]  # up to about 0.7 on a steep slope that faces the sun of the north
    wet = 0.33 + 0.67 * from_water - 0.0035 * slope - 0.18 * south
    return {"wet": np.clip(wet, 0, 1), "warm": np.clip(0.6 - 0.0065 * z / 10 + 0.35 * south, 0, 1), "deep": np.clip(1 - slope / 45, 0, 1), "shore": shore}


def fit(p, land, layer, x, y, z, nor):
    """For each place: how well this kind does there, and whether something already stands in the way."""
    over = [c for c in p.canopy if not layer.get("under") or c["id"] == layer["under"]]
    dark, trunk = shade(over, x, y)
    tree = layer["kind"] in G.TREES and layer["kind"] != "bush"
    q = land_at(land, layer, x, y, z, nor)
    if layer["kind"] in G.LIKES:
        good = G.suits(layer["kind"], q["wet"], q["warm"], q["deep"], np.ones(len(x)) if tree else 1 - dark)
    else:
        good = np.ones(len(x))
    return good, dark, trunk


def room(p, layer, x, y, grown, order):
    """Trees keep their crowns apart, of whatever layer the other is, and the ones that come first win. Indexes that stay."""
    wide = crown_width(layer) * grown
    mine = G.LIKES[layer["kind"]]["crowns"]
    ok = np.ones(len(x), bool)
    for c in p.canopy:
        if c["kind"] == "bush" or not len(c["co"]):
            continue
        i, j, d = close(x, y, c["co"][:, 0], c["co"][:, 1], float(wide.max(initial=0) + c["wide"].max()))
        share = 1 - (mine + G.LIKES[c["kind"]]["crowns"]) / 2
        ok[i[d < share * (wide[i] + c["wide"][j])]] = False
    order = order[ok[order]]
    reach = 2 * float(wide.max(initial=0)) or 1.0
    i, j, d = close(x, y, x, y, reach)
    hit = (i != j) & (d < (1 - mine) * (wide[i] + wide[j]))
    i, j = i[hit], j[hit]
    by = np.argsort(i, kind="stable")
    i, j = i[by], j[by]
    lo, hi = np.searchsorted(i, np.arange(len(x)), "left"), np.searchsorted(i, np.arange(len(x)), "right")
    free, keep = np.ones(len(x), bool), []
    for k in order.tolist():
        if free[k]:
            keep.append(k)
            free[j[lo[k]:hi[k]]] = False
    return np.array(keep, int)


SHADED = 0.15  # the share of the sky that crowns take, from which a place counts as under trees
HABITATS = ("water's edge", "damp bank", "under trees", "slope", "open ground")


def habitat(land, canopy, x, y, z):
    """The name of the place each plant stands in."""
    q = land_at(land, None, x, y, z, None)
    dark, _t = shade(canopy, x, y)
    steep = land.at(land.slope, x, y)
    return np.select([q["shore"] < 1.0, q["shore"] < 6.0, dark > SHADED, steep > 18], [0, 1, 2, 3], 4)


# ---------------------------------------------------------------- work done by hand

def by_hand(me, was):
    """What was changed on a tree since `was` was made: the leaves gone, moved and added, and how far each vertex of the
    wood is from where it grew (not a number where it was cut). None if this is not a tree of ours."""
    if any(me.attributes.get(k) is None for k in ("number", "leaf")):
        return None
    n = len(me.vertices)
    number, leaf = np.empty(n, np.int32), np.empty(n, np.int32)
    me.attributes["number"].data.foreach_get("value", number)
    me.attributes["leaf"].data.foreach_get("value", leaf)
    co = np.empty(n * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    wood = was["wood"]
    at = number.astype(np.int64) + 2 ** 30
    grew = np.flatnonzero((leaf == 0) & (at >= 0) & (at < wood))
    away = np.full((wood, 3), np.nan)
    away[at[grew][::-1]] = (co[grew] - was["co"][at[grew]])[::-1]  # of a vertex and its copy, the first counts
    old, first = was["number"][wood:], was["co"][wood:]
    order = np.argsort(old)
    here = np.flatnonzero(leaf > 0)
    spot = np.searchsorted(old[order], number[here]).clip(0, max(len(old) - 1, 0))
    known = old[order][spot] == number[here] if len(old) else np.zeros(len(here), bool)
    twin = np.zeros(len(here), bool)
    _u, one = np.unique(number[here], return_index=True)
    twin[:] = True
    twin[one] = False
    moved = np.zeros(len(here), bool)
    if len(old):
        moved = known & ~twin & (np.abs(co[here] - first[order][spot]).max(1) > 1e-6)
    gone = np.setdiff1d(old, number[here])
    before = np.array(me.get("cut", []), np.int32)
    return {"away": away, "gone": np.union1d(gone, before[~np.isin(before, number[here])]).astype(np.int32), "moved": {k: here[moved] if k == "at" else number[here[moved]] for k in ("at", "number")},
            "added": here[~known | twin], "co": co, "leaf": leaf, "number": number}


def as_stored(now, made):
    """Is this what a mesh gives back after the made colours were written on it, and not one step more? It keeps 256 steps of each,
    and only Blender knows which one it rounds to, so both are written on a mesh of their own and compared there."""
    if np.size(now) != np.size(made):
        return False
    me = bpy.data.meshes.new("steps")
    try:
        me.vertices.add(np.size(now) // 4)
        kept = me.attributes.new("steps", "BYTE_COLOR", "POINT").data

        def steps(v):
            out = np.empty(np.size(v), np.float32)
            kept.foreach_set("color", np.asarray(v, np.float32).ravel())
            kept.foreach_get("color_srgb", out)
            return np.rint(out * 255)
        return np.array_equal(steps(now), steps(made))
    finally:
        bpy.data.meshes.remove(me)


def with_cuts(me, was, made):
    """The tree as it would be made now, with what was done to it by hand still done. None where that cannot be told,
    because its wood would be another shape."""
    n = was["wood"]
    if me.shape_keys or n != made["wood"] or not np.array_equal(was["co"][:n], made["co"][:n]) or not np.array_equal(was["loops"], made["loops"]):
        return None
    hand = by_hand(me, was)
    if hand is None:
        return None
    fresh = {k: made[k][n:].copy() for k in ("co", *G.POINT)}
    keep = ~np.isin(fresh["number"], hand["gone"])
    # A leaf goes with the wood next to it: cut away with it, or moved along.
    away = hand["away"]
    touched = np.isnan(away[:, 0]) | (np.abs(np.nan_to_num(away)).max(1) > 1e-6)
    if touched.any():
        branch = made["branch"][:n]
        order = np.argsort(branch, kind="stable")
        for b in np.unique(branch[touched]):
            own = np.flatnonzero(fresh["branch"] == b)
            if not len(own):
                continue
            row = order[np.searchsorted(branch[order], b, "left"):np.searchsorted(branch[order], b, "right")]
            near = row[((fresh["co"][own][:, None] - made["co"][row][None]) ** 2).sum(-1).argmin(1)]
            step = away[near]
            keep[own[np.isnan(step[:, 0])]] = False
            fresh["co"][own] += np.nan_to_num(step).astype(np.float32)
    for i, m in zip(hand["moved"]["at"].tolist(), hand["moved"]["number"].tolist()):
        fresh["co"][fresh["number"] == m] = hand["co"][i]
    fresh = {k: v[keep] for k, v in fresh.items()}
    now = np.flatnonzero(hand["leaf"] > 0)
    now = now[~np.isin(now, hand["added"])]
    same = len(now) == len(fresh["co"])
    shade = np.empty(len(me.vertices) * 4, np.float32)
    coat = me.attributes.get("shade")
    odd = coat is not None and (coat.data_type, coat.domain) != (G.POINT["shade"][0], "POINT")  # stored another way by hand: that cannot be compared
    coat = None if odd else coat
    if coat is not None:
        coat.data.foreach_get("color", shade)
    old = np.argsort(was["number"][n:], kind="stable")
    painted = odd or coat is not None and len(now) and not as_stored(shade.reshape(-1, 4)[now], was["shade"][n:][old][np.searchsorted(was["number"][n:][old], hand["number"][now])])
    if coat is None:
        same = False
    if same:
        a, b = np.argsort(hand["number"][now], kind="stable"), np.argsort(fresh["number"], kind="stable")
        same = (np.array_equal(hand["number"][now][a], fresh["number"][b]) and np.array_equal(hand["leaf"][now][a], fresh["leaf"][b]) and np.allclose(hand["co"][now][a], fresh["co"][b], atol=1e-6)
                and as_stored(shade.reshape(-1, 4)[now][a], fresh["shade"][b]))
    return {**made, "fresh": fresh, "drop": now, "more": len(hand["added"]), "cut": hand["gone"], "still": bool(same), "painted": bool(painted), "touched": bool(touched.any() or len(hand["gone"]) or len(hand["moved"]["at"]) or len(hand["added"])), "leaf_shapes": int(made["leaf"].max(initial=0))}


def regrow(me, made, name):
    """A copy of the artist's own mesh with its old leaves taken off and the new ones put on. All else on it stays."""
    import bmesh
    out = me.copy()
    out.name = name
    bm = bmesh.new()
    bm.from_mesh(out)
    bm.verts.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.verts[i] for i in made["drop"].tolist()], context="VERTS")
    bm.to_mesh(out)
    bm.free()
    fresh, n = made["fresh"], len(out.vertices)
    if made["leaf_shapes"]:
        a = np.empty(n, np.int32)
        out.attributes["leaf"].data.foreach_get("value", a)  # leaves the artist added: of the shapes there are now
        out.attributes["leaf"].data.foreach_set("value", np.minimum(a, made["leaf_shapes"]))
    out.vertices.add(len(fresh["co"]))
    for k, (_kind, field, size) in {"position": (None, "vector", 3), **G.POINT}.items():
        a = np.empty((n + len(fresh["co"])) * size, np.int32 if _kind == "INT" else np.float32)
        have = out.attributes.get(k)
        if _kind and (have is None or (have.data_type, have.domain) != (_kind, "POINT")):  # deleted by hand
            if have is not None:
                out.attributes.remove(have)
            out.attributes.new(k, _kind, "POINT")
            if k == "shade" and len(fresh["co"]):
                out.attributes[k].data.foreach_set(field, np.tile(fresh[k].mean(0), n + len(fresh["co"])).astype(np.float32))
        out.attributes[k].data.foreach_get(field, a)
        a[n * size:] = fresh["co" if k == "position" else k].ravel()
        out.attributes[k].data.foreach_set(field, a)
    out["cut"] = made["cut"].tolist()
    out.update()
    return out


# ---------------------------------------------------------------- what follows once the parts are written

def leaves_of(o):
    md = o.modifiers.get("Leaves")
    return md if md is not None and md.type == "NODES" and md.node_group is not None and md.node_group.get("bgmcp_leaves") else None


def shapes_in(o):
    """The collection a tree takes its leaves from."""
    md = leaves_of(o)
    if md is None:
        return None
    own, k, _path = B.setting(md, "Shapes")
    return own.value if k == "value" else own.get(k[2:-2])


def own_shapes(o):
    """Give a tree that leaves the world leaves of its own, so that they stay when the layer goes or the season turns."""
    old = shapes_in(o)
    if old is None:
        return None
    md = leaves_of(o)
    own, k, _path = B.setting(md, "Shapes per Level")
    per = own.value if k == "value" else own[k[2:-2]]
    c = bpy.data.collections.new(f"{o.name} leaves"[:63])
    for s in sorted(old.objects, key=lambda s: s.name)[:per]:
        q = s.copy()
        q.data = s.data.copy()
        if TAG in q:
            del q[TAG]
        q.name = f"{o.name} leaf {len(c.objects):02}"[:63]
        c.objects.link(q)
    B.put(md, "Shapes", c)
    return c


def keep_shapes(p, o, tag):
    """Copies of the leaf shapes a tree shows, near and far, for one that stays as it is while its layer gets others."""
    old = shapes_in(o)
    if old is None or not old.get(TAG) or old[TAG] == tag:
        return  # it has some of its own
    _put(p, leaves_of(o), "Shapes", _copied(p, o, old, tag))


def _copied(p, o, old, tag):
    c = bpy.data.collections.new(f"{o.name} kept leaves"[:63])
    p.born.append(("collections", c))
    c[TAG], c[KEPT] = tag, True
    for s in sorted(old.objects, key=lambda s: s.name):
        q = s.copy()
        q.data = s.data.copy()
        p.born += [("meshes", q.data), ("objects", q)]
        if TAG in q:
            del q[TAG]
        q.name = f"{o.name} kept leaf {len(c.objects):02}"[:63]
        c.objects.link(q)
    return c


def note_shapes(o):
    """The kept leaf shapes a tree shows, and how many of them are for one distance."""
    c, md = shapes_in(o), leaves_of(o)
    if c is None or not c.get(KEPT):
        return None, 0
    own, k, _path = B.setting(md, "Shapes per Level")
    return c, int(own.value if k == "value" else own[k[2:-2]])


def give_back_shapes(p, o, c, per):
    """The leaves a tree showed then. A step back that can be taken again gives a copy, so that what you do to them now stays out of it."""
    md = leaves_of(o)
    if md is not None and isinstance(c, bpy.types.Collection):
        _put(p, md, "Shapes", c if p.way == "undo" else _copied(p, o, c, c[TAG]))
        _put(p, md, "Shapes per Level", per)


def drop_shapes(c):
    for s in list(c.objects) if c else ():
        me = s.data
        bpy.data.objects.remove(s)
        bpy.data.meshes.remove(me)
    if c:
        bpy.data.collections.remove(c)


def _put(p, md, name, value):
    own, k, _path = B.setting(md, name)
    was = own.value if k == "value" else own.get(k[2:-2])
    if was != value:
        p.back.append(lambda: B.put(md, name, was))
        B.put(md, name, value)


def _note(p, o, k, value):
    if k in o and list(o[k]) == list(value):
        return
    was = list(o[k]) if k in o else None

    def undo():
        if was is None:
            del o[k]
        else:
            o[k] = was
    p.back.append(undo)
    o[k] = value


def finish(p, book, there):
    """Leaves on the trees, their stand-ins further away, and how far each plant shows which. Part of every change, so
    it can be taken back like the rest."""
    wanted = set()
    for layer in p.spec["layers"]:
        o = there.get(layer["id"], [None])[0]
        tree = is_tree(layer)
        if tree:
            wanted |= _trees(p, book, there, layer)
        if o is not None and o.type == "MESH":
            _levels(p, there, layer, o, LEVELS if tree else 1)
    going = {x for store, x in p.drop if store == "objects"}
    used = {shapes_in(x) for x in bpy.data.objects if x not in going and FAR not in x}
    spare = {c for c in bpy.data.collections if c.get(KEPT) and str(c.get(TAG, "")).startswith(p.wid + "/leaves.") and c not in used}
    others = bpy.data.user_map(subset=spare) if spare else {}
    for c in spare:
        if all(x in going or isinstance(x, bpy.types.Object) and FAR in x for x in others.get(c, ())):  # an undo may need it, and somebody may have put it elsewhere
            shared = [x for x in c.objects if len(x.users_collection) > 1]  # somebody uses these elsewhere too: only our hold on them goes
            p.drop += [("objects", x) for x in c.objects if x not in shared] or [("collections", c)]
            p.last += [lambda c=c, x=x: c.objects.unlink(x) for x in shared]
    for x in bpy.data.objects:
        if str(x.get(FAR, "")).startswith(p.wid + "/") and x[FAR] not in wanted:
            going = {y for store, y in p.drop if store == "objects"}
            if any(y.data is x.data and FAR not in y and y not in going for c in x.users_collection for y in c.objects):
                continue  # the tree was taken out of the world but still stands for its layer
            p.drop.append(("objects", x))


def _trees(p, book, there, layer):
    ident, wanted = layer["id"], set()
    shapes = next((c for c in bpy.data.collections if c.get(TAG) == f"{p.wid}/leaves.{ident}"), None)
    rows = shape_ids(layer, p.spec["season"])
    per = max(sum(1 for _i, level, _n in rows if level == 0), 1)
    for part in p.parts:
        if getattr(part, "grown", None) != ident:
            continue
        o = there.get(part.id, [None])[0]
        if o is None or o.type != "MESH" or o.data.attributes.get("leaf") is None:
            continue
        rec, height = book["parts"][part.id], layer["size"] or M.SIZES[layer["kind"]]
        md = leaves_of(o)
        if md is None and not rec.get("dressed"):
            md = B.dress(o, shapes, per, 0, height)
            p.back.append(lambda o=o, md=md: o.modifiers.remove(md))
        rec["dressed"] = True
        if md is None:
            continue  # the artist took the leaves off
        mine = shapes_in(o)
        if (mine is None or mine.get(TAG)) and not (mine is not None and mine.get(KEPT) and "grown" in rec):
            _put(p, md, "Shapes", shapes)
            _put(p, md, "Shapes per Level", per)
        own, k, _path = B.setting(md, "Shapes per Level")
        many = own.value if k == "value" else own[k[2:-2]]
        if part.write and part.made is not None and "drawn" in part.made:
            _note(p, o, "bgmcp_drawn", part.made["drawn"].tolist())
            _note(p, o, "bgmcp_leaf", [float(part.made["span"])])
        for level in range(1, LEVELS):
            tag = f"{p.wid}/{part.id}/{level}"
            wanted.add(tag)
            far = next((x for x in bpy.data.objects if x.get(FAR) == tag), None)
            if far is None:
                far = bpy.data.objects.new(f"{o.name} level {level}"[:63], o.data)
                p.born.append(("objects", far))
                far[FAR] = tag
                for c in o.users_collection:
                    c.objects.link(far)
                B.dress(far, shapes, per, level, height, near=o)
            was = far.data, far.matrix_basis.copy()
            p.back.append(lambda far=far, was=was: (setattr(far, "data", was[0]), setattr(far, "matrix_basis", was[1])))
            far.data, far.matrix_basis = o.data, o.matrix_basis
            m = leaves_of(far)
            _put(p, m, "Shapes", shapes_in(o))
            _put(p, m, "Shapes per Level", many)
            _put(p, m, "Thinnest Wood", B.THIN[level] * height)
    return wanted


def reach(span):
    return [k * span for k in REACH]


def _levels(p, there, layer, o, levels):
    """The scatter modifier picks by distance once there is something to pick from."""
    md, note = o.modifiers.get("World Scatter"), o.get("bgmcp_scatter")
    if md is None or note is None or md.node_group is None:
        return
    if note["levels"] != levels:
        old, col = md.node_group, bpy.data.collections.get(o.get("bgmcp_set", ""))
        if col is None:
            return
        kept = [B.setting(md, name) for name in ("LOD Scale", "Cull Distance")]
        kept = [own.value if k == "value" else own.get(k[2:-2]) for own, k, _path in kept]
        tree = W._layer_tree(o.name, col, levels, note["cull"], None)
        p.born.append(("node_groups", tree))
        before = int(note["levels"])

        def undo():
            md.node_group = old
            for name, v in zip(("LOD Scale", "Cull Distance"), kept):
                if v is not None:
                    B.put(md, name, v)
            o["bgmcp_scatter"]["levels"] = before
        p.back.append(undo)
        md.node_group = tree
        for name, v in zip(("LOD Scale", "Cull Distance"), kept):
            if v is not None:
                B.put(md, name, v)
        note["levels"] = levels
        p.drop.append(("node_groups", old))
    if levels == 1:
        return
    me = o.data
    n = len(me.vertices)
    near = [o_["bgmcp_leaf"][0] for i in range(16) for o_ in there.get(f"{layer['id']}.{i}", [])[:1] if "bgmcp_leaf" in o_]
    grown = np.empty(n, np.float32)
    me.attributes["grow"].data.foreach_get("value", grown)
    for name, far in zip(W.LOD_ATTRS, reach(max(near, default=0.05))):
        want, a = grown * np.float32(far), me.attributes.get(name)
        was = None
        if a is not None:
            was = np.empty(n, np.float32)
            a.data.foreach_get("value", was)
            if np.array_equal(was, want):
                continue

        def undo(name=name, was=was):
            if was is None:
                me.attributes.remove(me.attributes[name])
            else:
                me.attributes[name].data.foreach_set("value", was)
        p.back.append(undo)
        W._attr(me, name, "FLOAT", "POINT", want)


def shown(co, grown, span, at):
    """The level each plant shows from a place."""
    d = np.linalg.norm(co - np.asarray(at, float)[None], axis=1)
    a, b = reach(span)
    return (d > a * grown).astype(int) + (d > b * grown)


def borrowed(p):
    """Leaf collections that something outside the world still takes its leaves from: a tree you kept or copied."""
    going = {o for _i, o, choice in p.remove if o is not None and choice != "keep"}
    kept = {o for _i, o, choice in p.remove if o is not None and choice == "keep"}
    out = set()
    for o in bpy.data.objects:
        if o.type != "MESH" or o in going or FAR in o or o.get(TAG) and o not in kept:
            continue
        c = shapes_in(o)
        if c is not None and str(c.get(TAG, "")).startswith(p.wid + "/leaves."):
            out.add(c)
    return out
