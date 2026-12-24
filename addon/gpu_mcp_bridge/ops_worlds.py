"""Worlds: eroded terrain, landforms, roads, cities, rule-based scatter with
instancing, and level of detail.

Everything is computed with numpy from a seed, so the same arguments give the
same world. A terrain is a plain square grid mesh whose vertices stay in row
order; its size and resolution live in custom properties, and masks (slope,
flow, wear, sediment, road) are ordinary point attributes that materials,
scatter rules and Geometry Nodes can read. No eval, no exec, no network.
"""

import heapq
import json
import math
import os
import struct
import zlib

import bpy
import mathutils
import numpy as np
from mathutils.bvhtree import BVHTree

from . import outputs
from .census import Census, made_by_parent
from .ops import OpError, _choice, _int, _name, _num, _obj, _path, _scene, _vec, progress

RESOLUTIONS = (129, 257, 513, 1025, 2049)
MAX_INSTANCES = 5_000_000
MAX_BUILDINGS = 60_000
MAX_CELLS = 64_000_000
LISTED = 20  # rows of a kind in one reply
MEMORY_SHARE = 0.6
# Peak while points are drawn and sifted, measured in tests/scale_blender.py: on its own, and with min_distance.
BYTES_PER_TRY, BYTES_PER_SPACED_TRY = 320, 800
# Rules that throw candidates away, so their number is not yet the number of instances.
THINNING = ("slope", "height", "mask", "clump", "avoid", "near", "min_distance", "center")
LOD_ATTRS = ("lod_d1", "lod_d2", "lod_d3")
# D8 neighbours: row step, column step, distance in cells.
D8 = [(-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
      (-1, -1, math.sqrt(2)), (-1, 1, math.sqrt(2)), (1, -1, math.sqrt(2)), (1, 1, math.sqrt(2))]
PAIRS = [(1, 0, 1.0), (0, 1, 1.0), (1, 1, math.sqrt(2)), (1, -1, math.sqrt(2))]  # each neighbour pair once

# preset: noise shape, default relief as a share of size, default erosion, palette
PRESETS = {
    "mountains": dict(ridge=0.75, gain=0.47, warp=0.35, relief=0.22, wavelength=0.45, erosion=0.6, palette="alpine"),
    "hills": dict(ridge=0.0, gain=0.36, warp=0.25, relief=0.045, wavelength=0.35, erosion=0.12, palette="temperate"),
    "plains": dict(ridge=0.0, gain=0.38, warp=0.2, relief=0.012, wavelength=0.5, erosion=0.1, palette="temperate"),
    "dunes": dict(ridge=0.0, gain=0.35, warp=0.3, relief=0.03, wavelength=0.09, erosion=0.0, palette="desert"),
    "badlands": dict(ridge=0.15, gain=0.42, warp=0.4, relief=0.12, wavelength=0.5, erosion=0.8, palette="canyon"),
    "canyon": dict(ridge=0.0, gain=0.42, warp=0.35, relief=0.12, wavelength=0.55, erosion=0.12, palette="canyon"),
    "mesa": dict(ridge=0.0, gain=0.45, warp=0.35, relief=0.10, wavelength=0.3, erosion=0.25, palette="canyon"),
    "island": dict(ridge=0.45, gain=0.46, warp=0.35, relief=0.12, wavelength=0.35, erosion=0.35, palette="temperate"),
    "volcano": dict(ridge=0.35, gain=0.45, warp=0.2, relief=0.25, wavelength=0.35, erosion=0.5, palette="volcanic"),
    "craters": dict(ridge=0.0, gain=0.42, warp=0.15, relief=0.05, wavelength=0.4, erosion=0.0, palette="lunar"),
    "flat": dict(ridge=0.0, gain=0.4, warp=0.0, relief=0.0, wavelength=0.5, erosion=0.0, palette="temperate"),
}
# low ground, high ground, steep rock, peak, sediment (linear RGB)
PALETTES = {
    "alpine": ((0.055, 0.10, 0.028), (0.13, 0.12, 0.075), (0.115, 0.105, 0.095), (0.82, 0.86, 0.92), (0.19, 0.165, 0.12)),
    "temperate": ((0.075, 0.13, 0.03), (0.12, 0.14, 0.05), (0.15, 0.13, 0.105), (0.20, 0.18, 0.14), (0.27, 0.225, 0.14)),
    "desert": ((0.52, 0.33, 0.16), (0.60, 0.40, 0.21), (0.40, 0.23, 0.11), (0.64, 0.45, 0.25), (0.58, 0.39, 0.2)),
    "canyon": ((0.36, 0.17, 0.075), (0.45, 0.23, 0.11), (0.33, 0.12, 0.05), (0.50, 0.30, 0.16), (0.48, 0.30, 0.17)),
    "arctic": ((0.62, 0.70, 0.78), (0.78, 0.84, 0.90), (0.16, 0.17, 0.19), (0.88, 0.92, 0.96), (0.70, 0.77, 0.84)),
    "volcanic": ((0.05, 0.07, 0.025), (0.045, 0.038, 0.034), (0.03, 0.026, 0.025), (0.12, 0.065, 0.05), (0.075, 0.062, 0.052)),
    "lunar": ((0.13, 0.13, 0.13), (0.20, 0.20, 0.195), (0.10, 0.10, 0.10), (0.25, 0.25, 0.245), (0.17, 0.17, 0.165)),
    "mars": ((0.32, 0.12, 0.05), (0.40, 0.17, 0.08), (0.20, 0.08, 0.045), (0.48, 0.25, 0.14), (0.42, 0.20, 0.10)),
}


# ---------------------------------------------------------------- small helpers

def _bool(args, key, default):
    v = args.get(key, default)
    if not isinstance(v, bool):
        raise OpError(f"{key} must be true or false")
    return v


def _pair(v, label, lo=-1e4, hi=1e4):
    if not isinstance(v, (list, tuple)) or len(v) != 2 or any(
            isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or not lo <= x <= hi for x in v):
        raise OpError(f"{label} must be two numbers between {lo:g} and {hi:g}")
    return [float(v[0]), float(v[1])]


def _points2(args, key, n_min, n_max):
    v = args.get(key)
    if not isinstance(v, list) or not n_min <= len(v) <= n_max:
        raise OpError(f"{key} must list {n_min} to {n_max} [x, y] points")
    pts = np.array([_pair(p, f"{key}[{i}]") for i, p in enumerate(v)])
    if len(pts) > 1 and (np.hypot(*np.diff(pts, axis=0).T) < 1e-3).any():
        raise OpError(f"{key} repeats a point")
    return pts


def _range2(args, key, default, lo, hi):
    a, b = _pair(args.get(key, default), key, lo, hi)
    if a > b:
        raise OpError(f"{key} must be [min, max] with min <= max")
    return a, b


def _new_name(args, key="name", replace=False, extra=()):
    name = _name(args, key)
    for n in (name, *(f"{name}{e}" for e in extra)):
        if len(n) > 63:
            raise OpError(f"{key} is too long; use at most {63 - max(len(e) for e in extra)} characters")
        if n in bpy.data.objects and not replace:
            raise OpError(f"an object named {n!r} already exists; delete it or pick another name")
    return name


def _drop(name):
    """Remove an object made by an earlier call with replace, and data nobody else uses."""
    o = bpy.data.objects.get(name)
    if o is None:
        return
    data = o.data
    bpy.data.objects.remove(o)
    if isinstance(data, bpy.types.Mesh) and data.users == 0:
        bpy.data.meshes.remove(data)


def _build_mesh(name, co, loops, sizes, smooth=False):
    """Mesh from flat numpy arrays (vertex positions, loop vertex indices, corners per face)."""
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(co))
    me.vertices.foreach_set("co", np.asarray(co, dtype=np.float32).ravel())
    if len(sizes):
        sizes = np.asarray(sizes, dtype=np.int32)
        me.loops.add(len(loops))
        me.loops.foreach_set("vertex_index", np.asarray(loops, dtype=np.int32))
        me.polygons.add(len(sizes))
        me.polygons.foreach_set("loop_start", np.concatenate(([0], np.cumsum(sizes)[:-1])).astype(np.int32))
        me.polygons.foreach_set("use_smooth", np.full(len(sizes), smooth))
    me.update(calc_edges=True)
    return me


def _attr(me, name, kind, domain, values, field="value"):
    a = me.attributes.get(name)
    if a is not None and (a.data_type != kind or a.domain != domain):
        me.attributes.remove(a)
        a = None
    if a is None:
        a = me.attributes.new(name, kind, domain)
    a.data.foreach_set(field, np.asarray(values).ravel())


def _tint(me, per_face):
    """The plain colour of each face as the vertex colour "tint": materials start from it, and it is what a GLB can carry."""
    sizes = np.empty(len(me.polygons), dtype=np.int32)
    me.polygons.foreach_get("loop_total", sizes)
    rgba = np.ones((len(sizes), 4), dtype=np.float32)
    rgba[:, :3] = per_face
    _attr(me, "tint", "BYTE_COLOR", "CORNER", np.repeat(rgba, sizes, axis=0), "color")
    me.color_attributes.active_color_name = "tint"
    me.color_attributes.render_color_index = me.color_attributes.find("tint")


def _read(me, name, default=0.0):
    a = me.attributes.get(name)
    if a is None or a.domain != "POINT" or a.data_type != "FLOAT":
        return np.full(len(me.vertices), default, dtype=np.float32)
    out = np.empty(len(me.vertices), dtype=np.float32)
    a.data.foreach_get("value", out)
    return out


def _link(o):
    _scene().collection.objects.link(o)


def _smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a if b != a else 1e-9), 0, 1)
    return t * t * (3 - 2 * t)


# ---------------------------------------------------------------- noise

def _hash(ix, iy, seed):
    h = ix.astype(np.uint32) * np.uint32(0x8DA6B343) ^ iy.astype(np.uint32) * np.uint32(0xD8163841)
    h ^= np.uint32((seed * 0x9E3779B1) & 0xFFFFFFFF)
    h ^= h >> np.uint32(15)
    h *= np.uint32(0x2C1B3C6D)
    h ^= h >> np.uint32(12)
    h *= np.uint32(0x297A2D39)
    h ^= h >> np.uint32(15)
    return h


_GRAD = np.array([(math.cos(i * math.tau / 256), math.sin(i * math.tau / 256)) for i in range(256)], dtype=np.float32)


def _perlin(x, y, seed):
    """Gradient noise, about -1 to 1."""
    fx, fy = np.floor(x), np.floor(y)
    ix, iy = fx.astype(np.int64), fy.astype(np.int64)
    dx, dy = (x - fx).astype(np.float32), (y - fy).astype(np.float32)
    u = dx * dx * dx * (dx * (dx * 6 - 15) + 10)
    v = dy * dy * dy * (dy * (dy * 6 - 15) + 10)

    def corner(cx, cy):
        g = _GRAD[_hash(ix + cx, iy + cy, seed) & np.uint32(255)]
        return g[..., 0] * (dx - cx) + g[..., 1] * (dy - cy)

    a = corner(0, 0)
    a += u * (corner(1, 0) - a)
    b = corner(0, 1)
    b += u * (corner(1, 1) - b)
    return (a + v * (b - a)) * 1.5


def _fbm(x, y, seed, octaves, gain=0.5, ridge=0.0, first=0):
    """Sum of octaves at doubling frequency. ridge blends in sharp crests. first skips the broad octaves."""
    out = np.zeros(x.shape, dtype=np.float64)
    weight = 1.0
    amp, total = 1.0, 0.0
    for i in range(octaves):
        total += amp
        if i >= first:
            f = 2.0 ** i
            n = _perlin(x * f + 17.3 * i, y * f - 9.1 * i, seed + i * 101)
            if ridge > 0:
                r = 1 - np.abs(n)
                r = r * r * 2 - 1
                n = n * (1 - ridge) + r * weight * ridge
                weight = np.clip((r + 1) * 0.5, 0.15, 1)  # detail gathers on the crests
            out += amp * n
        amp *= gain
    return out / total


# ---------------------------------------------------------------- drainage

def _flood(h, seeds):
    """Priority flood: the visiting order from the outlets up, the level each
    cell would fill to, and who it was reached from. Every cell ends up with a
    way down to an outlet."""
    n, m = h.shape
    flat = h.ravel().tolist()
    fill = [0.0] * (n * m)
    parent = [-1] * (n * m)
    seen = bytearray(n * m)
    order = []
    heap = []
    # Water crossing level ground wanders: a hair of noise in the queue, never in the heights.
    stray = (np.random.default_rng(7).random(n * m) * max(float(np.ptp(h)), 1e-9) * 1e-6).tolist()
    for i in seeds:
        i = int(i)
        seen[i] = 1
        fill[i] = flat[i]
        heap.append((flat[i], i))
    heapq.heapify(heap)
    pop, push = heapq.heappop, heapq.heappush
    last = m - 1
    while heap:
        _z, i = pop(heap)
        level = fill[i]
        order.append(i)
        c = i % m
        up, down = i >= m, i < (n - 1) * m
        near = []
        if up:
            near.append(i - m)
            if c:
                near.append(i - m - 1)
            if c < last:
                near.append(i - m + 1)
        if down:
            near.append(i + m)
            if c:
                near.append(i + m - 1)
            if c < last:
                near.append(i + m + 1)
        if c:
            near.append(i - 1)
        if c < last:
            near.append(i + 1)
        for j in near:
            if not seen[j]:
                seen[j] = 1
                parent[j] = i
                v = flat[j]
                if v > level:
                    fill[j] = v
                    push(heap, (v, j))
                else:
                    fill[j] = level
                    push(heap, (level + stray[j], j))
    return np.array(order), np.array(fill).reshape(n, m), np.array(parent)


def _receivers(level, parent=None):
    """Steepest lower D8 neighbour of every cell and its distance; parent where level ground has none."""
    n, m = level.shape
    pad = np.pad(level, 1, constant_values=np.inf)
    best = np.zeros((n, m))
    idx = np.arange(n * m).reshape(n, m)
    rcv = np.full((n, m), -1)
    dist = np.ones((n, m))
    for dr, dc, d in D8:
        drop = (level - pad[1 + dr:n + 1 + dr, 1 + dc:m + 1 + dc]) / d
        better = drop > best
        best[better] = drop[better]
        rcv[better] = (idx + dr * m + dc)[better]
        dist[better] = d
    rcv, dist = rcv.ravel(), dist.ravel()
    if parent is not None:
        lost = rcv < 0
        rcv[lost] = parent[lost]
        ok = lost & (parent >= 0)
        diag = (np.abs(np.arange(n * m) - parent) != 1) & (np.abs(np.arange(n * m) - parent) != m)
        dist[ok & diag] = math.sqrt(2)
    return rcv, dist


def _accumulate(rcv, weight=None):
    """Upstream area of every cell, in cells, by pointer doubling (exact, no loop over cells)."""
    n = len(rcv)
    acc = np.ones(n + 1) if weight is None else np.append(weight, 0.0)
    acc[n] = 0
    ptr = np.append(np.where(rcv < 0, n, rcv), n)
    while (ptr[:n] != n).any():
        acc = acc + np.bincount(ptr, acc, minlength=n + 1)
        acc[n] = 0
        ptr = ptr[ptr]
    return acc[:n]


def _outlets(h, sea):
    """Where water leaves: low points along the border, and everything under the sea."""
    n, m = h.shape
    idx = np.arange(n * m).reshape(n, m)
    ring = np.concatenate([idx[0, :], idx[1:, -1], idx[-1, -2::-1], idx[-2:0:-1, 0]])
    z = h.ravel()[ring]
    low = (z <= np.roll(z, 1)) & (z <= np.roll(z, -1))
    out = ring[low]
    if sea is not None:
        out = np.union1d(out, np.flatnonzero(h.ravel() <= sea))
    return out


# ---------------------------------------------------------------- erosion

def _resample(a, n):
    """Square grid to n x n, Catmull-Rom, ends kept."""
    def axis(a):
        src = a.shape[0]
        t = np.linspace(0, src - 1, n)
        i = np.minimum(t.astype(int), src - 2)
        f = (t - i)[:, None]
        p = np.vstack([2 * a[:1] - a[1:2], a, 2 * a[-1:] - a[-2:-1]])
        p0, p1, p2, p3 = p[i], p[i + 1], p[i + 2], p[i + 3]
        return p1 + 0.5 * f * (p2 - p0 + f * (2 * p0 - 5 * p1 + 4 * p2 - p3 + f * (3 * (p1 - p2) + p3 - p0)))
    return axis(axis(a).T).T


def _fluvial(h, amount, sea, steps=24):
    """Rivers cut valleys: uplift in the starting shape against stream-power
    incision (dh/dt = U - K A^m S, m = 0.5, solved implicitly from the outlets
    up, so any step size is stable). Unit cells; the caller restores relief."""
    lo, hi = float(h.min()), float(h.max())
    span = max(hi - lo, 1e-9)
    base = (h - lo) / span * h.shape[0] * 0.35
    level = None if sea is None else (sea - lo) / span * h.shape[0] * 0.35
    z = base * (1 - 0.55 * amount)
    out = _outlets(base, level)
    fixed = np.zeros(z.size, bool)
    fixed[out] = True
    z.ravel()[out] = base.ravel()[out]
    lift = base.ravel() / steps * (0.55 + 0.75 * amount)
    k = 0.05 + 0.45 * amount
    for s in range(steps):
        order, fill, parent = _flood(z, out)
        rcv, dist = _receivers(fill, parent)
        rcv[out] = -1
        f = k * np.sqrt(_accumulate(rcv)) / dist
        zf = z.ravel()
        up = np.where(fixed, zf, zf + lift).tolist()
        fl, rl = f.tolist(), rcv.tolist()
        for i in order.tolist():
            r = rl[i]
            if r >= 0:
                w = up[r]
                if up[i] > w:
                    g = fl[i]
                    up[i] = (up[i] + g * w) / (1 + g)
        z = np.array(up).reshape(z.shape)
        # Soil creep rounds hilltops a little; the outlets hold.
        lap = np.zeros_like(z)
        lap[1:-1, 1:-1] = z[:-2, 1:-1] + z[2:, 1:-1] + z[1:-1, :-2] + z[1:-1, 2:] - 4 * z[1:-1, 1:-1]
        z += np.where(fixed.reshape(z.shape), 0, 0.03 * lap)
        if s % 6 == 5:
            progress(f"river erosion {s + 1}/{steps}")
    return z / (h.shape[0] * 0.35) * span + lo


def _droplets(h, cell, per_cell, rng, capacity=5.0, erode=0.35, deposit=0.25, evaporate=0.02, steps=56):
    """Rain: drops run downhill in parallel batches, pick up soil where they
    speed up and drop it where they slow. Returns the soil the water carried
    away, in height-cells, so callers can prove nothing was lost."""
    n = h.shape[0]
    flat = h.ravel()
    total = int(per_cell * h.size)
    batch = max(256, h.size // 24)
    gone = 0.0
    done = 0
    while done < total:
        b = min(batch, total - done)
        done += b
        x, y = rng.uniform(0, n - 1.001, b), rng.uniform(0, n - 1.001, b)
        vx = vy = np.zeros(b)
        speed, water, load = np.ones(b), np.ones(b), np.zeros(b)
        for step in range(steps):
            ix, iy = x.astype(np.int64), y.astype(np.int64)
            fx, fy = x - ix, y - iy
            i = iy * n + ix
            a, bb, c, d = flat[i], flat[i + 1], flat[i + n], flat[i + n + 1]
            gx = (bb - a) * (1 - fy) + (d - c) * fy
            gy = (c - a) * (1 - fx) + (d - bb) * fx
            z = a * (1 - fx) * (1 - fy) + bb * fx * (1 - fy) + c * (1 - fx) * fy + d * fx * fy
            vx, vy = vx * 0.1 - gx * 0.9, vy * 0.1 - gy * 0.9
            ln = np.hypot(vx, vy)
            go = ln > 1e-12
            vx, vy = np.where(go, vx / np.maximum(ln, 1e-12), 0), np.where(go, vy / np.maximum(ln, 1e-12), 0)
            nx, ny = x + vx, y + vy
            inside = (nx >= 0) & (ny >= 0) & (nx < n - 1.001) & (ny < n - 1.001)
            jx, jy = np.where(inside, nx, x).astype(np.int64), np.where(inside, ny, y).astype(np.int64)
            tx, ty = np.where(inside, nx, x) - jx, np.where(inside, ny, y) - jy
            j = jy * n + jx
            z2 = flat[j] * (1 - tx) * (1 - ty) + flat[j + 1] * tx * (1 - ty) + flat[j + n] * (1 - tx) * ty + flat[j + n + 1] * tx * ty
            dz = z2 - z
            cap = np.maximum(-dz, 0.002 * cell) * speed * water * capacity * 0.5
            uphill = dz > 0
            drop = np.where(uphill, np.minimum(dz, load), np.maximum(load - cap, 0) * deposit)
            take = np.where(uphill | (load > cap), 0, np.minimum((cap - load) * erode, np.maximum(-dz, 0) * 0.5))
            # Drops that share a cell share its change, or a pit full of them would grow a spike.
            crowd = np.bincount(i, minlength=flat.size)[i]
            drop /= crowd
            take /= crowd
            leave = ~inside
            take[leave] = 0
            drop[leave] = 0
            change = drop - take
            w = np.concatenate([change * (1 - fx) * (1 - fy), change * fx * (1 - fy), change * (1 - fx) * fy, change * fx * fy])
            flat += np.bincount(np.concatenate([i, i + 1, i + n, i + n + 1]), w, minlength=flat.size)
            load = load - change
            gone += float(load[leave].sum())
            speed = np.sqrt(np.clip(speed * speed - dz / cell * 4, 0.01, 16))
            water *= 1 - evaporate
            keep = inside
            if not keep.all():
                x, y, vx, vy = nx[keep], ny[keep], vx[keep], vy[keep]
                speed, water, load = speed[keep], water[keep], load[keep]
            else:
                x, y = nx, ny
            if not len(x):
                break
        gone += float(load.sum())  # still muddy when the rain stops: carried away
        progress(f"rain erosion {min(done, total)}/{total} drops")
    return gone


def _thermal(h, cell, talus, passes):
    """Loose rock slides until no slope is steeper than talus. Moves soil, never makes or loses any."""
    n, m = h.shape
    for p in range(passes):
        worst = 0.0
        change = np.zeros_like(h)
        for dr, dc, d in PAIRS:
            r0, r1 = slice(0, n - dr), slice(dr, n)
            c0, c1 = (slice(0, m - dc), slice(dc, m)) if dc >= 0 else (slice(-dc, m), slice(0, m + dc))
            diff = h[r0, c0] - h[r1, c1]
            over = np.abs(diff) - talus * cell * d
            worst = max(worst, float(over.max()))
            move = np.where(over > 0, np.sign(diff) * over, 0) * 0.12
            change[r0, c0] -= move
            change[r1, c1] += move
        if worst < talus * cell * 0.02:
            return p
        h += change
    return passes


def _slide(h, cell, talus, passes):
    """_thermal, but big slopes settle on coarse grids first: material has far to go, and fine passes move it one cell."""
    n = h.shape[0]
    used = 0
    for f in (16, 8, 4, 2):
        m = (n - 1) // f
        if m < 16:
            continue
        k = m * f
        coarse = h[:k, :k].reshape(m, f, m, f).mean((1, 3))
        was = coarse.copy()
        used += _thermal(coarse, cell * f, talus, 400)
        h[:k, :k] += np.repeat(np.repeat(coarse - was, f, 0), f, 1)
    return used + _thermal(h, cell, talus, passes)


def _over_talus(h, cell, talus):
    """Share of neighbour pairs steeper than talus (2% tolerance)."""
    bad = pairs = 0
    n, m = h.shape
    for dr, dc, d in PAIRS:
        c0, c1 = (slice(0, m - dc), slice(dc, m)) if dc >= 0 else (slice(-dc, m), slice(0, m + dc))
        diff = np.abs(h[:n - dr, c0] - h[dr:, c1])
        bad += int((diff > talus * cell * d * 1.02).sum())
        pairs += diff.size
    return bad / pairs


def _drain(h, sea):
    """Fill closed pits so every cell has a way down to the edge or the sea, with a hair of slope across fills."""
    out = _outlets(h, sea)
    order, fill, parent = _flood(h, out)
    eps = max(float(np.ptp(h)), 1.0) * 1e-7
    fl, par = fill.ravel().tolist(), parent.tolist()
    for i in order.tolist():
        p = par[i]
        if p >= 0 and fl[i] <= fl[p]:
            fl[i] = fl[p] + eps
    return np.array(fl).reshape(h.shape)


def _flow(h, sea=None):
    """Upstream area in cells, routing through closed basins."""
    out = _outlets(h, sea)
    _order, fill, parent = _flood(h, out)
    rcv, _d = _receivers(fill, parent)
    rcv[out] = -1
    return _accumulate(rcv).reshape(h.shape)


# ---------------------------------------------------------------- the terrain object

class Terrain:
    """A terrain mesh as a height grid. Row = y, column = x. Heights are local z."""

    def __init__(self, name):
        o = _obj(name)
        meta = o.get("bgmcp_terrain")
        if o.type != "MESH" or meta is None:
            raise OpError(f"{name} is not a terrain; make one with terrain_new")
        self.o, self.me = o, o.data
        self.n, self.size = int(meta["resolution"]), float(meta["size"])
        self.sea = float(meta["water_level"]) if "water_level" in meta else None
        self.palette = str(meta["palette"])
        self.cell = self.size / (self.n - 1)
        if len(self.me.vertices) != self.n * self.n:
            raise OpError(f"{name} was remeshed or edited; its grid is gone, so terrain tools cannot use it")
        m = o.matrix_world
        if any(abs(m[i][j] - (i == j)) > 1e-6 for i in range(3) for j in range(3)):
            raise OpError(f"{name} is rotated or scaled; terrain tools need it upright at scale 1 (moving it is fine)")
        self.x0, self.y0 = m[0][3] - self.size / 2, m[1][3] - self.size / 2
        self.z0 = m[2][3]
        co = np.empty(self.n * self.n * 3, dtype=np.float32)
        self.me.vertices.foreach_get("co", co)
        self.h = co[2::3].astype(np.float64).reshape(self.n, self.n)

    def inside(self, x, y, margin=0.0):
        return ((x >= self.x0 + margin) & (x <= self.x0 + self.size - margin)
                & (y >= self.y0 + margin) & (y <= self.y0 + self.size - margin))

    def sample(self, x, y, grid=None):
        """Bilinear value at world x, y (heights are world z)."""
        g = self.h if grid is None else grid
        u = np.clip((np.asarray(x, float) - self.x0) / self.cell, 0, self.n - 1)
        v = np.clip((np.asarray(y, float) - self.y0) / self.cell, 0, self.n - 1)
        i, j = np.minimum(u.astype(int), self.n - 2), np.minimum(v.astype(int), self.n - 2)
        fu, fv = u - i, v - j
        z = (g[j, i] * (1 - fu) + g[j, i + 1] * fu) * (1 - fv) + (g[j + 1, i] * (1 - fu) + g[j + 1, i + 1] * fu) * fv
        return z + self.z0 if grid is None else z

    def axes(self):
        t = np.arange(self.n) * self.cell
        return self.x0 + t, self.y0 + t

    def slope(self, h=None):
        gy, gx = np.gradient(self.h if h is None else h, self.cell)
        return np.degrees(np.arctan(np.hypot(gx, gy)))

    def mask(self, name):
        return _read(self.me, name).reshape(self.n, self.n)

    def locked(self):
        return self.mask("road") > 0.5

    def write(self, h, wear=None, sediment=None, road=None):
        """Put new heights and refresh every mask and colour that depends on them."""
        co = np.empty(self.n * self.n * 3, dtype=np.float32)
        self.me.vertices.foreach_get("co", co)
        co[2::3] = h.ravel()
        self.me.vertices.foreach_set("co", co)
        self.h = h
        _paint(self.me, h, self.cell, self.sea, self.palette,
               self.mask("wear") if wear is None else wear,
               self.mask("sediment") if sediment is None else sediment,
               self.mask("road") if road is None else road)
        self.me.update()


def _paint(me, h, cell, sea, palette, wear, sediment, road):
    n = h.shape[0]
    gy, gx = np.gradient(h, cell)
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))
    area = _flow(h, sea)
    flow = np.log(area) / math.log(h.size)
    low, high, rock, peak, soil = (np.array(c) for c in PALETTES[palette])
    lo = float(h.min()) if sea is None else max(float(h.min()), sea)
    t = np.clip((h - lo) / max(float(h.max()) - lo, 1e-6), 0, 1)
    u = np.linspace(0, 1, n)
    x, y = np.meshgrid(u, u)
    jitter = _fbm(x * 24, y * 24, 911, 4)
    t = t + jitter * 0.10
    col = low + (high - low) * _smoothstep(0.15, 0.65, t)[..., None]
    snow = _smoothstep(0.55, 0.70, t) * (1 - _smoothstep(56, 70, slope + jitter * 14))
    col = col + (peak - col) * snow[..., None]
    col = col + (rock - col) * (_smoothstep(33, 47, slope + jitter * 14) * (1 - snow))[..., None]
    fresh = np.maximum(_smoothstep(0.0, 0.004, sediment / max(float(np.ptp(h)), 1e-6)) * 0.5, _smoothstep(0.42, 0.62, flow) * 0.75 * _smoothstep(0.2, 1.5, slope))
    col = col + (soil - col) * (fresh * (1 - _smoothstep(24, 36, slope)) * (1 - snow))[..., None]
    if sea is not None:  # wet sand at the waterline, dark bed below it
        shore = 1 - _smoothstep(0, max(cell * 1.5, 1.5), np.abs(h - sea - 0.5))
        col = col + (soil * 1.25 - col) * (shore * (slope < 25))[..., None]
        col = np.where((h < sea)[..., None], col * 0.55, col)
    col = col * (1 + jitter[..., None] * 0.25)
    rgba = np.ones((n * n, 4), dtype=np.float32)
    rgba[:, :3] = np.clip(col.reshape(-1, 3), 0, 1)
    for name, v in (("slope", slope), ("flow", flow), ("wear", wear), ("sediment", sediment), ("road", road)):
        _attr(me, name, "FLOAT", "POINT", v.astype(np.float32))
    _attr(me, "ground", "FLOAT_COLOR", "POINT", rgba, "color")


def _grid_mesh(name, h, size):
    n = h.shape[0]
    t = np.linspace(-size / 2, size / 2, n)
    x, y = np.meshgrid(t, t)
    i = np.arange(n * n, dtype=np.int32).reshape(n, n)
    quads = np.stack([i[:-1, :-1], i[:-1, 1:], i[1:, 1:], i[1:, :-1]], -1).reshape(-1, 4)
    me = _build_mesh(name, np.stack([x, y, h], -1).reshape(-1, 3), quads.ravel(), np.full(len(quads), 4), smooth=True)
    uv = np.stack([x, y], -1).reshape(-1, 2)[quads.ravel()] / size + 0.5
    me.uv_layers.new(name="UVMap").uv.foreach_set("vector", uv.astype(np.float32).ravel())
    return me


# ---------------------------------------------------------------- materials (plain, readable; replace freely)

def _nodes(mat):
    try:
        if not mat.use_nodes:
            mat.use_nodes = True
    except AttributeError:
        pass  # Blender 5.x: materials always use nodes
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs[0], out.inputs["Surface"])
    return nt, bsdf


def _node(nt, kind, inputs=None, **props):
    """Add a node; inputs maps a socket (name or index) to a value or an output socket."""
    nd = nt.nodes.new(kind)
    for k, v in props.items():
        setattr(nd, k, v)
    for k, v in (inputs or {}).items():
        s = nd.inputs[k]
        if isinstance(v, bpy.types.NodeSocket):
            nt.links.new(v, s)
        else:
            s.default_value = v
    return nd


def _math(nt, op, a, b=None, c=None, kind="ShaderNodeMath"):
    return _node(nt, kind, {i: v for i, v in enumerate((a, b, c)) if v is not None}, operation=op).outputs[0]


def _colour_times(nt, bsdf, attribute, by):
    """Base colour = the mesh's colour attribute x by. The glTF exporter follows just this shape, so the attribute reaches the GLB."""
    mix = _node(nt, "ShaderNodeMix", {0: 1.0}, data_type="RGBA", blend_type="MULTIPLY")
    a, b = [i for i in mix.inputs if i.type == "RGBA"]
    nt.links.new(_node(nt, "ShaderNodeAttribute", attribute_name=attribute).outputs["Color"], a)
    nt.links.new(by, b)
    nt.links.new(next(o for o in mix.outputs if o.type == "RGBA"), bsdf.inputs["Base Color"])


def _ground_material():
    mat = bpy.data.materials.get("World Ground")
    if mat is not None:
        return mat
    mat = bpy.data.materials.new("World Ground")
    nt, bsdf = _nodes(mat)
    pos = _node(nt, "ShaderNodeNewGeometry").outputs["Position"]
    noise = _node(nt, "ShaderNodeTexNoise", {"Vector": pos, "Scale": 0.35, "Detail": 9.0, "Roughness": 0.62})
    shade = _node(nt, "ShaderNodeMapRange", {"Value": noise.outputs[0], "To Min": 0.55, "To Max": 1.45})
    _colour_times(nt, bsdf, "ground", shade.outputs[0])
    bump = _node(nt, "ShaderNodeBump", {"Height": noise.outputs[0], "Strength": 0.5, "Distance": 0.6})
    nt.links.new(bump.outputs[0], bsdf.inputs["Normal"])
    bsdf.inputs["Roughness"].default_value = 0.92
    return mat


def _simple_material(name, color, roughness, noise=0.0):
    """A plain colour. With noise it varies the mesh's "tint" (see _tint) instead."""
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(name)
    nt, bsdf = _nodes(mat)
    bsdf.inputs["Base Color"].default_value = (*color, 1)
    bsdf.inputs["Roughness"].default_value = roughness
    if noise:
        pos = _node(nt, "ShaderNodeNewGeometry").outputs["Position"]
        n = _node(nt, "ShaderNodeTexNoise", {"Vector": pos, "Scale": 0.8, "Detail": 6.0})
        r = _node(nt, "ShaderNodeMapRange", {"Value": n.outputs[0], "To Min": 1 - noise, "To Max": 1 + noise})
        _colour_times(nt, bsdf, "tint", r.outputs[0])
    return mat


def _water_material():
    mat = bpy.data.materials.get("World Water")
    if mat is not None:
        return mat
    mat = bpy.data.materials.new("World Water")
    nt, bsdf = _nodes(mat)
    bsdf.inputs["Base Color"].default_value = (0.012, 0.045, 0.06, 1)
    bsdf.inputs["Roughness"].default_value = 0.08
    pos = _node(nt, "ShaderNodeNewGeometry").outputs["Position"]
    n = _node(nt, "ShaderNodeTexNoise", {"Vector": pos, "Scale": 0.25, "Detail": 4.0})
    b = _node(nt, "ShaderNodeBump", {"Height": n.outputs[0], "Strength": 0.12, "Distance": 0.5})
    nt.links.new(b.outputs[0], bsdf.inputs["Normal"])
    return mat


def _road_material():
    """Asphalt with a dashed centre line and edge lines, from UVs: u across 0-1, v in meters; line width from attribute."""
    mat = bpy.data.materials.get("World Road")
    if mat is not None:
        return mat
    mat = bpy.data.materials.new("World Road")
    nt, bsdf = _nodes(mat)
    uv = _node(nt, "ShaderNodeSeparateXYZ", {0: _node(nt, "ShaderNodeUVMap", uv_map="UVMap").outputs[0]})
    width = _node(nt, "ShaderNodeAttribute", attribute_name="road_width").outputs["Fac"]
    across = _math(nt, "MULTIPLY", uv.outputs[0], width)
    center = _math(nt, "LESS_THAN", _math(nt, "ABSOLUTE", _math(nt, "SUBTRACT", across, _math(nt, "MULTIPLY", width, 0.5))), 0.07)
    dash = _math(nt, "LESS_THAN", _math(nt, "FRACT", _math(nt, "DIVIDE", uv.outputs[1], 9.0)), 0.34)
    left = _math(nt, "LESS_THAN", _math(nt, "ABSOLUTE", _math(nt, "SUBTRACT", across, 0.35)), 0.06)
    right = _math(nt, "LESS_THAN", _math(nt, "ABSOLUTE", _math(nt, "SUBTRACT", _math(nt, "SUBTRACT", width, across), 0.35)), 0.06)
    line = _math(nt, "MAXIMUM", _math(nt, "MULTIPLY", center, dash), _math(nt, "MAXIMUM", left, right))
    line = _math(nt, "MULTIPLY", line, _node(nt, "ShaderNodeAttribute", attribute_name="road_lines").outputs["Fac"])
    _colour_times(nt, bsdf, "tint", _math(nt, "ADD", _math(nt, "MULTIPLY", line, 16.0), 1.0))  # paint is 17 times as bright as asphalt
    bsdf.inputs["Roughness"].default_value = 0.85
    return mat


def _facade_material(lit):
    """Windows from UVs counted in bays and floors; walls take the building tint. lit is the share of glowing windows."""
    name = f"World Facade {round(lit * 100)}"
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(name)
    nt, bsdf = _nodes(mat)
    uvm = _node(nt, "ShaderNodeUVMap", uv_map="UVMap").outputs[0]
    uv = _node(nt, "ShaderNodeSeparateXYZ", {0: uvm})
    fu, fv = _math(nt, "FRACT", uv.outputs[0]), _math(nt, "FRACT", uv.outputs[1])
    window = _math(nt, "MULTIPLY",
                   _math(nt, "LESS_THAN", _math(nt, "ABSOLUTE", _math(nt, "SUBTRACT", fu, 0.5)), 0.33),
                   _math(nt, "LESS_THAN", _math(nt, "ABSOLUTE", _math(nt, "SUBTRACT", fv, 0.54)), 0.29))
    window = _math(nt, "MULTIPLY", window, _math(nt, "GREATER_THAN", uv.outputs[1], 0.0))  # roofs carry v < 0
    cell = _node(nt, "ShaderNodeVectorMath", {0: uvm}, operation="FLOOR").outputs[0]
    rnd = _node(nt, "ShaderNodeTexWhiteNoise", {"Vector": cell}, noise_dimensions="3D")
    mix = _node(nt, "ShaderNodeMix", {0: window}, data_type="RGBA")
    rgba = [s for s in mix.inputs if s.type == "RGBA"]
    rgba[0].default_value, rgba[1].default_value = (1, 1, 1, 1), (0.09, 0.12, 0.16, 1)
    _colour_times(nt, bsdf, "tint", next(s for s in mix.outputs if s.type == "RGBA"))
    rough = _node(nt, "ShaderNodeMapRange", {"Value": window, "To Min": 0.8, "To Max": 0.12})
    nt.links.new(rough.outputs[0], bsdf.inputs["Roughness"])
    if lit > 0:
        glow = _math(nt, "MULTIPLY", window, _math(nt, "LESS_THAN", rnd.outputs["Value"], lit))
        bsdf.inputs["Emission Color"].default_value = (1.0, 0.62, 0.28, 1)
        nt.links.new(_math(nt, "MULTIPLY", glow, 1.5), bsdf.inputs["Emission Strength"])
    return mat


# ---------------------------------------------------------------- terrain tools

def _heightmap(path, n):
    img = bpy.data.images.load(path)
    try:
        w, h = img.size
        if w < 2 or h < 2 or w * h > 8192 * 8192:
            raise OpError("heightmap must be 2 to 8192 pixels a side")
        img.colorspace_settings.name = "Non-Color"
        px = np.empty(w * h * img.channels, dtype=np.float32)
        img.pixels.foreach_get(px)
        a = px.reshape(h, w, img.channels)[..., 0].astype(np.float64)
    finally:
        bpy.data.images.remove(img)
    if not np.isfinite(a).all():
        raise OpError("heightmap has pixels that are not finite numbers")
    if a.shape == (n, n):
        return a

    def axis(a):
        t = np.linspace(0, a.shape[0] - 1, n)
        i = np.minimum(t.astype(int), a.shape[0] - 2)
        f = (t - i)[:, None]
        return a[i] * (1 - f) + a[i + 1] * f
    return axis(axis(a).T).T


def _shape(preset, p, n, seed, wavelength, ridge, warp, octaves, first=0):
    """The un-eroded height field, about 0 to 1."""
    t = np.linspace(-0.5, 0.5, n)
    x, y = np.meshgrid(t, t)
    r = np.hypot(x, y)
    f = 1 / wavelength
    wx = _fbm(x * f, y * f, seed + 5001, 4) * warp * wavelength
    wy = _fbm(x * f, y * f, seed + 6007, 4) * warp * wavelength
    u, v = (x + wx) * f + 31.7, (y + wy) * f - 12.9
    if preset == "dunes":
        # Crests across the wind (x): long windward side, short slip face.
        phase = (x + wx * 1.6 + 0.25 * wavelength * _fbm(x * f * 0.4, y * f * 0.4, seed + 7, 3)) * f + 0.35 * _perlin(x * f * 0.5, y * f * 0.22, seed + 3)
        s = phase - np.floor(phase)
        crest = np.where(s < 0.72, _smoothstep(0, 0.72, s), 1 - _smoothstep(0.72, 1.0, s))
        size = 0.55 + 0.45 * _perlin(x * f * 0.35 + 9, y * f * 0.35, seed + 11)
        return crest * np.clip(size, 0.1, 1) + 0.02 * _fbm(x * f * 6, y * f * 6, seed + 13, 4)
    z = _fbm(u, v, seed, octaves, p["gain"], ridge, first)
    if first:
        return z
    if preset == "canyon":  # a plateau cut along the zero lines of a broad noise
        cut = np.abs(_perlin(u * 0.8 + 3.3, v * 0.8, seed + 21) + 0.10 * z)
        return 0.82 * _smoothstep(0.015, 0.30, cut) + 0.22 * z
    if preset in ("mountains", "badlands", "hills", "plains", "flat"):
        z = z * 0.5 + 0.5
        if preset == "mountains":
            z = np.clip(z, 0, None) ** 1.35 * (0.35 + 0.65 * _smoothstep(-0.45, 0.35, _perlin(x * 2.3 + 4, y * 2.3, seed + 77)))
        return z
    if preset == "mesa":
        top = _smoothstep(0.02, 0.10, z) * 0.75 + _smoothstep(0.22, 0.29, z) * 0.25
        return top + z * 0.12
    if preset == "island":
        coast = r + 0.17 * _perlin(x * 2.6 + 8, y * 2.6, seed + 41) + 0.09 * _fbm(x * 7, y * 7 + 5, seed + 43, 5)
        coast = np.maximum(coast, r * 2 - 0.5)  # always sea at the border
        return (z * 0.5 + 0.55) * (1 - _smoothstep(0.08, 0.42, coast))
    if preset == "volcano":
        cone = np.clip(1 - r / 0.42, 0, None) ** 1.7
        cone = np.where(cone > 0.72, 0.72 - (cone - 0.72) * 0.9, cone)  # the caldera
        return cone + z * 0.10 * (0.3 + np.clip(1 - r * 2, 0, 1))
    # craters: impacts of power-law sizes, newest on top
    rng = np.random.default_rng(seed)
    z = z * 0.18
    for _ in range(140):
        cr = min(0.012 * rng.pareto(1.7) + 0.012, 0.16)
        cx, cy = rng.uniform(-0.55, 0.55, 2)
        d = np.hypot(x - cx, y - cy) / cr
        bowl = np.where(d < 1, (d * d - 1) * 0.9 + 0.22 * d ** 4, 0.22 * np.exp(-((np.maximum(d, 1) - 1) * 2.6)))
        z += bowl * cr * 1.6
    return z


def op_terrain_new(args):
    replace = _bool(args, "replace", False)
    name = _new_name(args, replace=replace, extra=(" Water",))
    preset = _choice(args, "preset", "mountains", PRESETS)
    p = PRESETS[preset]
    size = _num(args, "size", 2000, 10, 16000)
    n = _int(args, "resolution", 513, RESOLUTIONS[0], RESOLUTIONS[-1])
    if n not in RESOLUTIONS:
        raise OpError(f"resolution must be one of: {', '.join(map(str, RESOLUTIONS))}")
    seed = _int(args, "seed", 1, 0, 1_000_000)
    height = _num(args, "height", size * p["relief"], 0, 8000)
    wavelength = _num(args, "feature_size", size * p["wavelength"], size / 200, size * 4) / size
    ridge = _num(args, "ridge", p["ridge"], 0, 1)
    warp = _num(args, "warp", p["warp"], 0, 1)
    erosion = _num(args, "erosion", p["erosion"], 0, 1)
    terraces = _int(args, "terraces", 7 if preset == "canyon" else 0, 0, 40)
    talus = _num(args, "talus_deg", 34 if preset == "dunes" else 30 if preset in ("hills", "plains") else 48 if preset in ("mountains", "volcano", "island") else 70, 5, 89)
    palette = _choice(args, "palette", p["palette"], PALETTES)
    loc = _vec(args, "location", [0, 0, 0])
    sea = _num(args, "water_level", 0, -8000, 8000) if "water_level" in args or preset == "island" else None
    if preset == "island" and "water_level" not in args:
        sea = height * 0.06
    old = bpy.data.objects.get(name)
    if old is not None and old.get("bgmcp_terrain") is None:
        raise OpError(f"{name!r} is not a terrain, so replace will not remove it")
    source = _path(args, "heightmap", (".png", ".exr", ".tif", ".tiff"), must_exist=True) if "heightmap" in args else None

    octaves = max(1, min(12, int(math.log2(wavelength * n / 2.5)) + 1))
    cell = size / (n - 1)
    gone = 0.0
    if source:
        h = _heightmap(source, n) * height
        if "erosion" not in args:
            erosion = 0.0
    elif height == 0:
        h = np.zeros((n, n))
    else:
        progress("shaping")
        h = _shape(preset, p, n, seed, wavelength, ridge, warp, octaves)
        h = (h - h.min()) / max(np.ptp(h), 1e-9) * height
    if erosion > 0 and np.ptp(h) > 0:
        # Rivers on a coarse grid carve the big valleys, then the fine noise goes back on top.
        k = min(n, 257)
        coarse = h[:: (n - 1) // (k - 1), :: (n - 1) // (k - 1)]
        cut = _fluvial(coarse, erosion, sea)
        cut = (cut - cut.min()) / max(np.ptp(cut), 1e-9) * np.ptp(coarse) + coarse.min()
        if n > k:
            broad = _resample(coarse, n)
            h = _resample(cut, n) + (h - broad) * (0.75 - 0.35 * erosion)
        else:
            h = cut
    if terraces:
        step = max(np.ptp(h), 1e-9) / terraces
        q = (h - h.min()) / step
        fl = np.floor(q)
        h = (fl + _smoothstep(0.55, 0.95, q - fl) * 0.85 + (q - fl) * 0.15) * step + h.min()
    before = h.copy()
    if erosion > 0 and np.ptp(h) > 0:
        gone = _droplets(h, cell, 0.15 + 0.5 * erosion, np.random.default_rng(seed + 1))
    if np.ptp(h) > 0 and not source or erosion > 0:
        _slide(h, cell, math.tan(math.radians(talus)), 60)
    delta = h - before
    keep_relief = height > 0 and not source
    if keep_relief:  # the promised relief, bottom at 0
        h = (h - h.min()) / max(np.ptp(h), 1e-9) * height
    if erosion > 0:
        h = _drain(h, sea)
        if keep_relief and sea is None:  # draining can lift the lowest pit; stretching keeps every slope's direction
            h = (h - h.min()) / max(np.ptp(h), 1e-9) * height

    if old is not None:
        _drop(name)
        _drop(f"{name} Water")
    me = _grid_mesh(name, h, size)
    zero = np.zeros((n, n))
    progress("painting masks")
    _paint(me, h, cell, sea, palette, np.maximum(-delta, 0), np.maximum(delta, 0), zero)
    me.materials.append(_ground_material())
    o = bpy.data.objects.new(name, me)
    o.location = loc
    meta = {"resolution": n, "size": size, "palette": palette, "preset": preset, "seed": seed}
    if sea is not None:
        meta["water_level"] = sea
    o["bgmcp_terrain"] = meta
    _link(o)
    res = {"name": o.name, "vertices": n * n, "cell_size": cell, "seed": seed,
           "height_range": [loc[2] + float(h.min()), loc[2] + float(h.max())],
           "slope_deg": {"median": float(np.median(_read(me, "slope"))), "max": float(_read(me, "slope").max())},
           "masks": ["slope", "flow", "wear", "sediment", "road"], "eroded": erosion > 0,
           "soil_carried_off_m3": gone * cell * cell}
    if sea is not None:
        res["water"] = _water_plane(o, name, size, sea, loc)
        res["under_water"] = float((h <= sea).mean())
    bpy.context.view_layer.update()
    return res


def _water_plane(o, name, size, sea, loc):
    s = size / 2
    me = _build_mesh(f"{name} Water", [[-s, -s, 0], [s, -s, 0], [s, s, 0], [-s, s, 0]], [0, 1, 2, 3], [4])
    me.materials.append(_water_material())
    w = bpy.data.objects.new(f"{name} Water", me)
    w.location = (loc[0], loc[1], loc[2] + sea)
    _link(w)
    return w.name


def op_terrain_erode(args):
    t = Terrain(_name(args, "terrain"))
    rivers = _num(args, "rivers", 0, 0, 1)
    rain = _num(args, "rain", 0, 0, 2)
    talus = _num(args, "talus_deg", 45, 5, 89) if "talus_deg" in args else None
    seed = _int(args, "seed", 1, 0, 1_000_000)
    if not rivers and not rain and talus is None:
        raise OpError("set rivers, rain or talus_deg to choose what erodes")
    lock = t.locked()
    start = t.h.copy()
    h = t.h.copy()
    res = {"terrain": t.o.name}
    if np.ptp(h) <= 0:
        raise OpError("the terrain is flat, so nothing can erode")
    if rivers:
        k = min(t.n, 257)
        st = (t.n - 1) // (k - 1)
        coarse = h[::st, ::st]
        cut = _fluvial(coarse, rivers, t.sea)
        cut = (cut - cut.min()) / max(np.ptp(cut), 1e-9) * np.ptp(coarse) + coarse.min()
        h = _resample(cut, t.n) + (h - _resample(coarse, t.n)) * (0.75 - 0.35 * rivers) if st > 1 else cut
    before = h.copy()
    if rain:
        gone = _droplets(h, t.cell, rain * 0.6, np.random.default_rng(seed))
        d = h - before
        vol = t.cell ** 2
        res["rain"] = {"dug_m3": float(-d[d < 0].sum()) * vol, "settled_m3": float(d[d > 0].sum()) * vol, "carried_off_m3": gone * vol,
                       "balance_error": abs(float(d.sum()) + gone) / max(float(np.abs(d).sum()), 1e-12)}
    if talus is not None:
        k = math.tan(math.radians(talus))
        was = _over_talus(h, t.cell, k)
        mass = float(h.sum())
        passes = _slide(h, t.cell, k, 600)
        res["slides"] = {"steeper_before": was, "steeper_after": _over_talus(h, t.cell, k), "passes": passes,
                         "balance_error": abs(float(h.sum()) - mass) / max(abs(mass), 1e-12)}
    delta = h - before
    if rivers:
        h = _drain(h, t.sea)
    h = np.where(lock, start, h)
    t.write(h, t.mask("wear") + np.maximum(-delta, 0), t.mask("sediment") + np.maximum(delta, 0))
    res["height_range"] = [t.z0 + float(h.min()), t.z0 + float(h.max())]
    if lock.any():
        res["kept"] = "ground under roads and cities did not move"
    return res


def _to_path(t, pts, reach):
    """For grid points within reach of a polyline: flat indices, distance, and arc length at the nearest point."""
    xs, ys = t.axes()
    seg = np.hypot(*np.diff(pts[:, :2], axis=0).T)
    arc = np.concatenate(([0], np.cumsum(seg)))
    dist = np.full(t.n * t.n, np.inf)
    along = np.zeros(t.n * t.n)
    for i, ln in enumerate(seg):
        a, b = pts[i, :2], pts[i + 1, :2]
        lo, hi = np.minimum(a, b) - reach, np.maximum(a, b) + reach
        c0, c1 = np.searchsorted(xs, lo[0]), np.searchsorted(xs, hi[0], "right")
        r0, r1 = np.searchsorted(ys, lo[1]), np.searchsorted(ys, hi[1], "right")
        if c0 >= c1 or r0 >= r1:
            continue
        gx, gy = np.meshgrid(xs[c0:c1], ys[r0:r1])
        d = (b - a) / max(ln, 1e-9)
        s = np.clip((gx - a[0]) * d[0] + (gy - a[1]) * d[1], 0, ln)
        q = np.hypot(gx - a[0] - d[0] * s, gy - a[1] - d[1] * s)
        idx = (np.arange(r0, r1)[:, None] * t.n + np.arange(c0, c1)).ravel()
        q, s = q.ravel(), s.ravel()
        near = q < dist[idx]
        dist[idx[near]] = q[near]
        along[idx[near]] = arc[i] + s[near]
    hit = np.flatnonzero(dist <= reach)
    return hit, dist[hit], along[hit], arc


def _smooth_path(pts, spacing, closed=False):
    """Catmull-Rom through the points, resampled at even spacing."""
    if len(pts) > 2:
        p = np.vstack([2 * pts[0] - pts[1], pts, 2 * pts[-1] - pts[-2]])
        out = []
        for i in range(1, len(p) - 2):
            # Centripetal parameters: no loops or cusps when the points are uneven.
            k = [0.0]
            for j in range(3):
                k.append(k[-1] + max(math.dist(p[i - 1 + j], p[i + j]), 1e-6) ** 0.5)
            steps = max(2, int(math.dist(p[i], p[i + 1]) / spacing * 2))
            u = np.linspace(k[1], k[2], steps, endpoint=False)[:, None]
            a1 = (k[1] - u) / (k[1] - k[0]) * p[i - 1] + (u - k[0]) / (k[1] - k[0]) * p[i]
            a2 = (k[2] - u) / (k[2] - k[1]) * p[i] + (u - k[1]) / (k[2] - k[1]) * p[i + 1]
            a3 = (k[3] - u) / (k[3] - k[2]) * p[i + 1] + (u - k[2]) / (k[3] - k[2]) * p[i + 2]
            b1 = (k[2] - u) / (k[2] - k[0]) * a1 + (u - k[0]) / (k[2] - k[0]) * a2
            b2 = (k[3] - u) / (k[3] - k[1]) * a2 + (u - k[1]) / (k[3] - k[1]) * a3
            out.append((k[2] - u) / (k[2] - k[1]) * b1 + (u - k[1]) / (k[2] - k[1]) * b2)
        pts = np.vstack(out + [pts[-1:]])
    arc = np.concatenate(([0], np.cumsum(np.hypot(*np.diff(pts, axis=0).T))))
    count = max(2, int(math.ceil(arc[-1] / spacing)) + 1)
    s = np.linspace(0, arc[-1], count)
    out = np.stack([np.interp(s, arc, pts[:, 0]), np.interp(s, arc, pts[:, 1])], -1)
    return out, np.concatenate(([0], np.cumsum(np.hypot(*np.diff(out, axis=0).T))))


FEATURES = ("hill", "ridge", "flatten", "river", "crater")


def op_terrain_shape(args):
    t = Terrain(_name(args, "terrain"))
    feats = args.get("features")
    if not isinstance(feats, list) or not 1 <= len(feats) <= 64:
        raise OpError("features must list 1 to 64 items")
    h = t.h.copy()
    lock = t.locked()
    done, rivers = [], []
    allowed = {"hill": {"radius", "height"}, "ridge": {"radius", "height"}, "flatten": {"radius", "blend", "level"},
               "river": {"width", "depth", "banks", "water"}, "crater": {"radius", "depth"}}
    for i, f in enumerate(feats):
        label = f"features[{i}]"
        if not isinstance(f, dict):
            raise OpError(f"{label} must be an object")
        kind = _choice(f, "kind", None, FEATURES)
        extra = set(f) - allowed[kind] - {"kind", "points"}
        if extra:
            raise OpError(f"{label}: {kind} does not take {', '.join(sorted(extra))}")
        line = kind in ("ridge", "river")
        pts = _points2(f, "points", 2 if line else 1, 256)
        if not t.inside(pts[:, 0], pts[:, 1]).all():
            raise OpError(f"{label}: every point must lie on the terrain")
        if kind == "river":
            width = _num(f, "width", 12, 0.1, 2000)
            depth = _num(f, "depth", max(1.0, width * 0.15), 0.01, 1000)
            banks = _num(f, "banks", width * 1.5, 0, 4000)
            half = max(width / 2, t.cell * 0.75)
            path, s = _smooth_path(pts, max(t.cell * 0.5, width * 0.25))
            ground = t.sample(path[:, 0], path[:, 1], h)
            if ground[0] < ground[-1]:
                raise OpError(f"{label}: the river's first point is lower than its last; list the points from source to mouth")
            bed = np.minimum.accumulate(ground) - depth
            bed -= s / max(s[-1], 1e-9) * min(0.02 * depth, 0.05)  # never quite level
            reach = half + max(banks, t.cell) + (ground - bed).max() * 1.2
            hit, d, a, _arc = _to_path(t, path, reach)
            floor = np.interp(a, s, bed)
            z = h.ravel()[hit]
            rise = np.clip((d - half) / max(banks, t.cell), 0, None)
            # The bank climbs from the bed; ground already lower than the bank stays.
            cut = np.minimum(z, floor + rise * rise * np.maximum(z - floor, 0) + np.maximum(rise - 1, 0) * 1e9)
            cut = np.where(d <= half, floor, cut)
            keep = lock.ravel()[hit]
            h.ravel()[hit] = np.where(keep, z, cut)
            if _bool(f, "water", True):
                rivers.append((path, s, bed + depth * 0.55, half + max(banks, t.cell) * 0.72))
            done.append({"kind": kind, "length": float(s[-1]), "fall": float(bed[0] - bed[-1])})
            continue
        radius = _num(f, "radius", t.size * 0.08, t.cell, t.size * 2)
        if kind == "ridge":
            path, s = _smooth_path(pts, max(t.cell, radius * 0.1))
            hit, d, a, _arc = _to_path(t, path, radius)
            peak = _num(f, "height", radius * 0.5, -8000, 8000)
            ends = np.minimum(1, np.minimum(a, s[-1] - a) / max(radius, 1e-6) * 0.6 + 0.4)
            add = peak * (1 - d / radius) ** 1.4 * ends
            h.ravel()[hit] += np.where(lock.ravel()[hit], 0, add)
            done.append({"kind": kind, "length": float(s[-1])})
            continue
        for q in pts:
            blend = _num(f, "blend", radius * 0.6, 0, t.size) if kind == "flatten" else radius * 1.2 if kind == "crater" else 0
            hit, d, _a, _arc = _to_path(t, np.array([q, q + [1e-6, 0]]), radius + blend)
            z = h.ravel()[hit]
            if kind == "hill":
                new = z + _num(f, "height", radius * 0.4, -8000, 8000) * (1 - _smoothstep(0, 1, d / radius))
            elif kind == "crater":
                k = d / radius
                deep = _num(f, "depth", radius * 0.35, 0.01, 4000)
                new = z + deep * np.where(k < 1, (k * k - 1) + 0.25 * k ** 4, 0.25 * np.exp(-(np.maximum(k, 1) - 1) * 3.5) * np.clip((2.2 - k) / 1.2, 0, 1))
            else:
                core = z[d <= radius]
                if not len(core):
                    raise OpError(f"{label}: radius is smaller than one terrain cell ({t.cell:.2f} m)")
                level = _num(f, "level", 0, -8000, 8000) - t.z0 if "level" in f else float(core.mean())
                w = 1 - _smoothstep(radius, radius + max(blend, 1e-6), d)
                new = z + (level - z) * w
                done.append({"kind": kind, "at": q.tolist(), "level": level + t.z0})
            h.ravel()[hit] = np.where(lock.ravel()[hit], z, new)
            if kind != "flatten":
                done.append({"kind": kind, "at": q.tolist()})
    if not np.isfinite(h).all():
        raise OpError("the features produced heights that are not finite")
    t.write(h)
    made = []
    for path, _s, level, half in rivers:
        made.append(_ribbon(f"{t.o.name} River"[:59], path, level + t.z0, half, None, _water_material(), 0))
    res = {"terrain": t.o.name, "features": done, "height_range": [t.z0 + float(h.min()), t.z0 + float(h.max())]}
    if made:
        res["water"] = made
    if lock.any():
        res["kept"] = "ground under roads and cities did not move"
    return res


def op_terrain_query(args):
    t = Terrain(_name(args, "terrain"))
    slope = t.slope()
    res = {"terrain": t.o.name, "bounds": [[t.x0, t.y0], [t.x0 + t.size, t.y0 + t.size]], "cell_size": t.cell,
           "height_range": [t.z0 + float(t.h.min()), t.z0 + float(t.h.max())], "median_slope_deg": float(np.median(slope))}
    if t.sea is not None:
        res["water_level"] = t.z0 + t.sea
        res["under_water"] = float((t.h <= t.sea).mean())
    if "points" in args:
        pts = _points2(args, "points", 1, 256)
        ok = t.inside(pts[:, 0], pts[:, 1])
        z, s, w = t.sample(pts[:, 0], pts[:, 1]), t.sample(pts[:, 0], pts[:, 1], slope), t.sample(pts[:, 0], pts[:, 1], t.mask("flow"))
        res["points"] = [{"at": [*p.tolist(), float(z[i])], "slope_deg": float(s[i]), "flow": float(w[i])} if ok[i]
                         else {"at": p.tolist(), "outside": True} for i, p in enumerate(pts)]
    want = _int(args, "find", 0, 0, 32)
    if want:
        radius = _num(args, "radius", t.size * 0.05, t.cell, t.size / 2)
        k = max(1, int(round(radius / t.cell)))
        # Box sums over the footprint, from an integral image.
        def box(a):
            c = np.pad(a, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
            q = 2 * k + 1
            return (c[q:, q:] - c[:-q, q:] - c[q:, :-q] + c[:-q, :-q]) / (q * q)
        if 2 * k + 1 > t.n:
            raise OpError("radius is too large for this terrain")
        mean = box(t.h)
        rough = np.sqrt(np.maximum(box(t.h * t.h) - mean * mean, 0))
        bad = box((t.locked() | (t.h <= (t.sea if t.sea is not None else -np.inf))).astype(float)) > 0
        xs, ys = t.axes()
        xs, ys = xs[k:t.n - k], ys[k:t.n - k]
        xx, yy = np.meshgrid(xs, ys)

        def pick(score):
            score = score.copy()
            out = []
            while len(out) < want:
                i = int(np.argmin(score))
                if not np.isfinite(score.flat[i]):
                    break
                r, c = divmod(i, score.shape[1])
                out.append((r, c))
                score[np.hypot(xx - xs[c], yy - ys[r]) < radius * 2] = np.inf
            return out
        inner = t.h[k:t.n - k, k:t.n - k]
        res["peaks"] = [[float(xs[c]), float(ys[r]), t.z0 + float(inner[r, c])] for r, c in pick(-inner)]
        res["flat_spots"] = [{"at": [float(xs[c]), float(ys[r]), t.z0 + float(mean[r, c])], "unevenness": float(rough[r, c])}
                             for r, c in pick(np.where(bad, np.inf, rough))]
    return res


def _write_png16(path, a):
    """16-bit gray PNG; row 0 of a is the bottom row."""
    rows = np.flipud(a).astype(">u2")
    raw = b"".join(b"\0" + r.tobytes() for r in rows)

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    tmp = f"{path}.part"
    try:
        with open(tmp, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", a.shape[1], a.shape[0], 16, 0, 0, 0, 0))
                    + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
        outputs.move(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def op_terrain_heightmap(args):
    t = Terrain(_name(args, "terrain"))
    out = _path(args, "output", (".png",))
    what = _choice(args, "mask", "height", ("height", "slope", "flow", "wear", "sediment", "road"))
    a = t.h if what == "height" else t.mask(what).astype(np.float64)
    lo, hi = float(a.min()), float(a.max())
    _write_png16(out, np.rint((a - lo) / max(hi - lo, 1e-12) * 65535))
    return {"output": out, "pixels": t.n, "bits": 16, "black_is": lo, "white_is": hi, "meters_per_pixel": t.cell,
            "north_up": True}


def op_terrain_tiles(args):
    t = Terrain(_name(args, "terrain"))
    tiles = _int(args, "tiles", 4, 1, 32)
    lods = _int(args, "lods", 3, 1, 6)
    q = (t.n - 1) // tiles
    if tiles & (tiles - 1) or q >> (lods - 1) < 2:
        raise OpError(f"tiles must be a power of two, and tiles x 2^(lods - 1) at most {(t.n - 1) // 2} for this terrain")
    cname = _name(args, "collection", required=False) or f"{t.o.name} Tiles"[:63]
    if bpy.data.collections.get(cname):
        raise OpError(f"a collection named {cname!r} exists")
    if tiles * tiles * lods > 3072:
        raise OpError("more than 3072 tile objects; use fewer tiles or lods")
    prefix = t.o.name[:44]
    skirt = _num(args, "skirt", 0, 0, 1000) if "skirt" in args else None
    # The error of each level: what a tile loses against the full grid, at every full-grid point.
    errors = []
    for k in range(lods):
        st = 1 << k
        errors.append(float(np.abs(_linear_up(t.h[::st, ::st], t.n) - t.h).max()) if k else 0.0)
    drop = max(errors) * 2 + 0.01 * t.cell if skirt is None else skirt
    col = bpy.data.collections.new(cname)
    _scene().collection.children.link(col)
    colors = np.empty(t.n * t.n * 4, dtype=np.float32)
    t.me.attributes["ground"].data.foreach_get("color", colors)
    colors = colors.reshape(t.n, t.n, 4)
    xs, ys = np.linspace(0, t.size, t.n), np.linspace(0, t.size, t.n)
    tris = [0] * lods
    for r in range(tiles):
        for c in range(tiles):
            ox, oy = xs[c * q] + q * t.cell / 2, ys[r * q] + q * t.cell / 2
            for k in range(lods):
                st = 1 << k
                rr, cc = slice(r * q, (r + 1) * q + 1, st), slice(c * q, (c + 1) * q + 1, st)
                z = t.h[rr, cc]
                m = z.shape[0]
                x, y = np.meshgrid(xs[cc] - ox, ys[rr] - oy)
                co = np.stack([x, y, z], -1).reshape(-1, 3)
                i = np.arange(m * m).reshape(m, m)
                quads = np.stack([i[:-1, :-1], i[:-1, 1:], i[1:, 1:], i[1:, :-1]], -1).reshape(-1, 4)
                rgba = colors[rr, cc].reshape(-1, 4)
                if drop > 0:
                    ring = np.concatenate([i[0, :-1], i[:-1, -1], i[-1, :0:-1], i[:0:-1, 0]])
                    low = co[ring] - [0, 0, drop]
                    j = np.arange(len(ring)) + m * m
                    side = np.stack([np.roll(ring, -1), ring, j, np.roll(j, -1)], -1)
                    co, quads, rgba = np.vstack([co, low]), np.vstack([quads, side]), np.vstack([rgba, rgba[ring]])
                name = f"{prefix} x{c:02d} y{r:02d} LOD{k}"
                me = _build_mesh(name, co, quads.ravel(), np.full(len(quads), 4), smooth=True)
                me.uv_layers.new(name="UVMap").uv.foreach_set("vector", ((co[quads.ravel(), :2] + [ox, oy]) / t.size).astype(np.float32).ravel())
                _attr(me, "ground", "FLOAT_COLOR", "POINT", rgba, "color")
                for mat in t.me.materials:
                    me.materials.append(mat)
                o = bpy.data.objects.new(name, me)
                o.location = (t.x0 + ox, t.y0 + oy, t.z0)
                o["lod"] = k
                if k:
                    o.hide_render = True
                    o.hide_viewport = True
                col.objects.link(o)
                tris[k] += len(quads) * 2
        progress(f"tiles row {r + 1}/{tiles}")
    return {"collection": col.name, "tiles": tiles * tiles, "tile_size": q * t.cell, "skirt": drop, "names": f"{prefix} x00 y00 LOD0",
            "levels": [{"lod": k, "triangles": tris[k], "max_error": errors[k]} for k in range(lods)],
            "note": "LOD1 and up are hidden. The source terrain is still there; hide or delete it before rendering the tiles."}


def _linear_up(a, n):
    """Bilinear, back to the full grid."""
    def axis(a):
        t = np.linspace(0, a.shape[0] - 1, n)
        i = np.minimum(t.astype(int), a.shape[0] - 2)
        f = (t - i)[:, None]
        return a[i] * (1 - f) + a[i + 1] * f
    return axis(axis(a).T).T


# ---------------------------------------------------------------- roads

def _ribbon(name, path, z, half, skirt, material, lines):
    """A strip along a path. With a skirt it also gets sides that reach into the ground."""
    d = np.gradient(path, axis=0)
    d /= np.maximum(np.hypot(*d.T), 1e-9)[:, None]
    side = np.stack([-d[:, 1], d[:, 0]], -1) * half
    z = np.asarray(z, float)
    left, right = np.column_stack([path + side, z]), np.column_stack([path - side, z])
    rows = [left, right] if skirt is None else [left - [0, 0, skirt], left, right, right - [0, 0, skirt]]
    k, n = len(rows), len(path)
    co = np.stack(rows, 1).reshape(-1, 3)
    i = np.arange(n * k).reshape(n, k)
    quads = np.stack([i[:-1, :-1], i[:-1, 1:], i[1:, 1:], i[1:, :-1]], -1).reshape(-1, 4)
    me = _build_mesh(name, co, quads.ravel(), np.full(len(quads), 4), smooth=skirt is None)
    arc = np.concatenate(([0], np.cumsum(np.hypot(*np.diff(path, axis=0).T))))
    u = np.array([0.0, 1.0] if k == 2 else [0.0, 0.0, 1.0, 1.0])
    uv = np.stack([np.tile(u, n), np.repeat(arc, k)], -1)
    me.uv_layers.new(name="UVMap").uv.foreach_set("vector", uv[quads.ravel()].astype(np.float32).ravel())
    _attr(me, "road_width", "FLOAT", "POINT", np.full(n * k, half * 2, np.float32))
    _attr(me, "road_lines", "FLOAT", "POINT", np.full(n * k, lines, np.float32))
    if skirt is not None:
        _tint(me, (0.035, 0.035, 0.038))
    me.materials.append(material)
    o = bpy.data.objects.new(name, me)
    o["bgmcp_ribbon"] = k
    _link(o)
    return o.name


def _route(t, a, b, max_grade, width):
    """A* over the terrain on a grid of at most 257 a side: short, but it would rather go around than climb past max_grade."""
    st = max(1, (t.n - 1) // 256)
    h = t.h[::st, ::st]
    n, cell = h.shape[0], t.cell * st
    flat = h.ravel().tolist()
    sea = -math.inf if t.sea is None else t.sea
    taken = t.locked()[::st, ::st].ravel().tolist()

    def node(p):
        return (int(round(min(max((p[1] - t.y0) / cell, 0), n - 1))) * n + int(round(min(max((p[0] - t.x0) / cell, 0), n - 1))))
    start, goal = node(a), node(b)
    rim = min(int(math.ceil(width / cell)) + 2, n // 8)  # stay off the border, where a curve could swing out
    gr, gc = divmod(goal, n)
    cost = {start: 0.0}
    came = {}
    heap = [(0.0, start)]
    closed = set()
    while heap:
        _f, i = heapq.heappop(heap)
        if i == goal:
            break
        if i in closed:
            continue
        closed.add(i)
        r, c = divmod(i, n)
        for dr, dc, d in D8:
            r2, c2 = r + dr, c + dc
            if not (0 <= r2 < n and 0 <= c2 < n):
                continue
            j = r2 * n + c2
            if j in closed:
                continue
            edge = min(r2, c2, n - 1 - r2, n - 1 - c2) < rim
            run = d * cell
            g = abs(flat[j] - flat[i]) / run / max_grade
            step = run * (1 + g * g * 1.5 + (25 * (g - 1) if g > 1 else 0))
            if flat[j] <= sea or taken[j]:  # over water, or through a city or along another road
                step *= 40
            if edge:
                step *= 40
            new = cost[i] + step
            if new < cost.get(j, math.inf):
                cost[j] = new
                came[j] = i
                heapq.heappush(heap, (new + math.hypot(r2 - gr, c2 - gc) * cell, j))
    cells = [goal]
    while cells[-1] != start:
        cells.append(came[cells[-1]])
    cells.reverse()
    pts = np.array([(t.x0 + (i % n) * cell, t.y0 + (i // n) * cell) for i in cells])
    if len(pts) > 4:  # round off the grid's zigzag, ends fixed
        for _ in range(6):
            pts[1:-1] = (pts[:-2] + 2 * pts[1:-1] + pts[2:]) / 4
        pts = np.vstack([pts[:1], pts[2:-2:3], pts[-1:]])
    if len(pts) < 2:
        return np.array([a, b])
    pts[0], pts[-1] = a, b
    keep = np.concatenate(([True], np.hypot(*np.diff(pts, axis=0).T) > 1e-3))
    return pts[keep]


def _grade_limit(z, s, g, pins):
    """Closest smooth profile that never climbs faster than g, passing through the pinned heights."""
    def envelope(v, sign):
        v = (v * sign).tolist()
        ds = (np.diff(s) * g).tolist()
        for i in range(1, len(v)):
            v[i] = min(v[i], v[i - 1] + ds[i - 1])
        for i in range(len(v) - 2, -1, -1):
            v[i] = min(v[i], v[i + 1] + ds[i])
        return np.array(v) * sign
    if pins.any():
        # Bounds every pin allows; pins steeper than g between themselves are averaged by the envelopes.
        hi = envelope(np.where(pins, z, 1e12), 1)
        lo = envelope(np.where(pins, z, -1e12), -1)
        z = np.clip(z, np.minimum(lo, hi), np.maximum(lo, hi))
    return (envelope(z, 1) + envelope(z, -1)) / 2


def _city_blocks():
    out = []
    for o in _scene().objects:
        if o.get("bgmcp_city") and o.type == "MESH" and len(o.data.polygons):
            m = o.matrix_world
            out.append((o.name, BVHTree.FromPolygons([(v.co.x + m[0][3], v.co.y + m[1][3], 0) for v in o.data.vertices],
                                                     [p.vertices[:] for p in o.data.polygons if p.normal.z > 0.5])))
    return out


def _windows(t, path, reach):
    """For each path point: the grid window around it and which of its vertices lie within reach."""
    xs, ys = t.axes()
    k = int(math.ceil(reach / t.cell)) + 1
    for i, (x, y) in enumerate(path):
        c, r = int(round((x - t.x0) / t.cell)), int(round((y - t.y0) / t.cell))
        rows, cols = slice(max(r - k, 0), r + k + 1), slice(max(c - k, 0), c + k + 1)
        yield i, (rows, cols), (xs[cols] - x) ** 2 + (ys[rows, None] - y) ** 2 <= reach * reach


def _under_path(t, path, reach, grid):
    """For each path point, the highest grid value within reach (-inf when there is none)."""
    out = np.full(len(path), -np.inf)
    for i, w, near in _windows(t, path, reach):
        out[i] = np.max(grid[w][near], initial=-np.inf)
    return out


def _over_path(t, path, reach, z):
    """For each grid vertex, the lowest path height within reach (inf when there is none)."""
    out = np.full((t.n, t.n), np.inf)
    for i, w, near in _windows(t, path, reach):
        out[w] = np.where(near, np.minimum(out[w], z[i]), out[w])
    return out


def op_road_new(args):
    t = Terrain(_name(args, "terrain"))
    name = _new_name(args)
    pts = _points2(args, "points", 2, 256)
    width = _num(args, "width", 8, 1, 100)
    grade = _num(args, "max_grade", 8, 0.5, 40) / 100
    route = _bool(args, "route", False)
    lines = 1.0 if _bool(args, "markings", True) else 0.0
    if not t.inside(pts[:, 0], pts[:, 1], width / 2).all():
        raise OpError("every road point must lie on the terrain, at least half the road's width from its edge")
    if route:
        legs = [_route(t, pts[i], pts[i + 1], grade, width) for i in range(len(pts) - 1)]
        pts = np.vstack([legs[0]] + [leg[1:] for leg in legs[1:]])
    path, s = _smooth_path(pts, min(max(width / 3, t.cell / 2), 10))
    if len(path) > 40_000:
        raise OpError("the road is too long for its width; split it")
    if not t.inside(path[:, 0], path[:, 1], width / 2).all():
        raise OpError("the road's curve leaves the terrain; move the points inward or add more")
    for cname, tree in _city_blocks():
        for x, y in path[:: max(1, int(width / max(s[1], 1e-6) / 2))]:
            hit = tree.find_nearest((x, y, 0), width / 2)
            if hit[0] is not None:
                raise OpError(f"the road runs into a block of {cname} at [{x:.0f}, {y:.0f}]; end it at one of the city's gates")
    lock = t.locked()
    half = width / 2 + t.cell * 1.5
    held = _under_path(t, path, half, np.where(lock, t.h, -np.inf))  # highest fixed ground the road has to clear
    pinned = np.isfinite(held)
    clear = 0.06 + grade * t.cell * 0.75
    ground = t.sample(path[:, 0], path[:, 1]) - t.z0
    # Smooth the ground the road follows over a few widths, so it does not mirror every bump.
    k = max(1, int(width * 1.5 / max(s[1], 1e-6)))
    pad = np.pad(ground, k, mode="edge")
    soft = np.convolve(pad, np.ones(2 * k + 1) / (2 * k + 1), "valid")
    target = np.where(pinned, held, soft)
    if t.sea is not None:
        target = np.maximum(target, t.sea + 1.0)
    z = _grade_limit(target + clear, s, grade, pinned)
    # Ground: level with the road across its width plus one cell, then banks out to the old surface.
    gap = np.abs(z - clear - ground).max()
    reach = half + max(width, gap * 1.6, t.cell * 2)
    hit, d, a, _arc = _to_path(t, path, reach)
    h = t.h.copy()
    old = h.ravel()[hit]
    want = np.interp(a, s, z) - clear
    # Where the road bends back on itself the ground stays under its lowest part.
    want = np.minimum(want, _over_path(t, path, half, z).ravel()[hit] - clear)
    # Banks are as wide as the cut or fill is tall, times 1.6.
    bank = np.maximum(np.abs(want - old) * 1.6, max(width * 0.5, t.cell * 1.5))
    new = old + (want - old) * (1 - _smoothstep(0, 1, (d - half) / bank))
    keep = lock.ravel()[hit]
    new = np.where(keep, old, new)
    h.ravel()[hit] = new
    road = t.mask("road").astype(np.float64)
    road.ravel()[hit[d <= half]] = 1
    vol = t.cell ** 2
    move = new - old
    t.write(h, road=road)
    count = sum(1 for o in _scene().objects if o.get("bgmcp_ribbon") == 4)
    lift = t.z0 + 0.012 * (count % 8)  # crossing roads must not flicker
    d2 = np.gradient(path, axis=0)
    d2 /= np.maximum(np.hypot(*d2.T), 1e-9)[:, None]
    edge = np.stack([-d2[:, 1], d2[:, 0]], -1) * width / 2
    under = np.minimum(t.sample(*(path + edge).T), t.sample(*(path - edge).T)) - t.z0
    _ribbon(name, path, z + lift, width / 2, float((z - under).max()) + 0.5 + 0.012 * 8 + grade * t.cell, _road_material(), lines)
    slope = np.abs(np.diff(z)) / np.diff(s)
    res = {"name": name, "length": float(s[-1]), "max_grade_pct": float(slope.max() * 100), "height_range": [float(z.min()) + lift, float(z.max()) + lift],
           "cut_m3": float(-move[move < 0].sum()) * vol, "fill_m3": float(move[move > 0].sum()) * vol,
           "deepest_cut": float(-min(move.min(), 0)), "highest_fill": float(max(move.max(), 0)), "joins_existing": bool(pinned.any())}
    if pinned.any():
        miss = float(np.abs(z - held - clear)[pinned].max())
        if miss > 0.25:
            res["warning"] = f"the road misses an existing road or city by {miss:.1f} m in height; raise max_grade or lengthen the approach"
    return res


# ---------------------------------------------------------------- cities

CITY_STYLES = {
    "downtown": dict(floors=(5, 55), lot=1100, setback=2.0, hip=False, tiers=True, park=0.05, block=110, street=14, avenue=26,
                     tints=((0.32, 0.31, 0.29), (0.20, 0.215, 0.23), (0.42, 0.37, 0.30), (0.12, 0.14, 0.165), (0.5, 0.48, 0.44)), lit=0.05),
    "megacity": dict(floors=(18, 160), lot=1900, setback=3.0, hip=False, tiers=True, park=0.02, block=140, street=16, avenue=34,
                     tints=((0.10, 0.115, 0.14), (0.16, 0.165, 0.18), (0.21, 0.20, 0.20), (0.07, 0.085, 0.11)), lit=0.2),
    "oldtown": dict(floors=(2, 5), lot=170, setback=0.0, hip=True, tiers=False, park=0.05, block=62, street=8, avenue=14,
                    tints=((0.62, 0.48, 0.32), (0.66, 0.58, 0.45), (0.52, 0.30, 0.20), (0.70, 0.64, 0.54), (0.50, 0.42, 0.33)), lit=0.03),
    "suburb": dict(floors=(1, 2), lot=560, setback=5.0, hip=True, tiers=False, park=0.08, block=120, street=10, avenue=16,
                   tints=((0.68, 0.64, 0.56), (0.50, 0.52, 0.52), (0.60, 0.50, 0.38), (0.40, 0.44, 0.40)), lit=0.03),
    "industrial": dict(floors=(2, 4), lot=4200, setback=6.0, hip=False, tiers=False, park=0.0, block=190, street=16, avenue=24,
                       tints=((0.36, 0.37, 0.38), (0.28, 0.31, 0.34), (0.42, 0.36, 0.28)), lit=0.02),
}
ROOFS = ((0.24, 0.085, 0.05), (0.17, 0.075, 0.05), (0.085, 0.08, 0.085), (0.20, 0.12, 0.075))
FLOOR = 3.3


def _area(p):
    return sum(p[i - 1][0] * p[i][1] - p[i][0] * p[i - 1][1] for i in range(len(p))) / 2


def _clip(p, qx, qy, nx, ny):
    """The part of a convex polygon on the side of a line that its normal points to."""
    out = []
    d = [(x - qx) * nx + (y - qy) * ny for x, y in p]
    for i in range(len(p)):
        j = i - 1
        if (d[i] >= 0) != (d[j] >= 0):
            f = d[j] / (d[j] - d[i])
            out.append((p[j][0] + (p[i][0] - p[j][0]) * f, p[j][1] + (p[i][1] - p[j][1]) * f))
        if d[i] >= 0:
            out.append(p[i])
    # Drop slivers of edges that clipping leaves behind.
    return [q for i, q in enumerate(out) if math.dist(q, out[i - 1]) > 1e-4]


def _inset(p, w):
    """A convex counter-clockwise polygon pulled in by w on every side ([] when nothing is left)."""
    out = p
    for i in range(len(p)):
        (ax, ay), (bx, by) = p[i - 1], p[i]
        ln = math.hypot(bx - ax, by - ay)
        nx, ny = -(by - ay) / ln, (bx - ax) / ln
        out = _clip(out, ax + nx * w, ay + ny * w, nx, ny)
        if len(out) < 3:
            return []
    return out if _area(out) > 0.01 else []


def _split(p, rng, gap, bend, off):
    """Cut across the longest side. Returns the two halves with a street of width gap between them, and the cut's ends."""
    i = max(range(len(p)), key=lambda k: math.dist(p[k - 1], p[k]))
    (ax, ay), (bx, by) = p[i - 1], p[i]
    f = 0.5 + rng.uniform(-off, off)
    a = math.atan2(by - ay, bx - ax) + rng.normal(0, bend) if bend else math.atan2(by - ay, bx - ax)
    nx, ny = math.cos(a), math.sin(a)
    # Through the middle of the shape's extent along the side, so triangles split evenly too.
    ext = [(x - ax) * nx + (y - ay) * ny for x, y in p]
    m = min(ext) + (max(ext) - min(ext)) * f
    qx, qy = ax + nx * m, ay + ny * m
    one = _clip(p, qx + nx * gap / 2, qy + ny * gap / 2, nx, ny)
    two = _clip(p, qx - nx * gap / 2, qy - ny * gap / 2, -nx, -ny)
    ends = []
    for k in range(len(p)):
        (cx, cy), (dx, dy) = p[k - 1], p[k]
        u, v = (cx - qx) * nx + (cy - qy) * ny, (dx - qx) * nx + (dy - qy) * ny
        if (u >= 0) != (v >= 0):
            g = u / (u - v)
            ends.append((cx + (dx - cx) * g, cy + (dy - cy) * g))
    return one, two, ends


def _wide(p, w):
    """True when the polygon has room for a w by w building."""
    return len(p) >= 3 and _area(p) >= w * w and len(_inset(p, w * 0.45)) >= 3


class _Soup:
    """Collects faces with a colour, UVs and a building number."""

    def __init__(self):
        self.co, self.loops, self.sizes, self.uv, self.tint, self.bid = [], [], [], [], [], []

    def face(self, pts, uvs, tint, bid):
        k = len(self.co)
        self.co.extend(pts)
        self.loops.extend(range(k, k + len(pts)))
        self.sizes.append(len(pts))
        self.uv.extend(uvs)
        self.tint.append(tint)
        self.bid.append(bid)

    def prism(self, p, z0, z1, tint, bid, top=None, u0=0, v0=None, v1=None):
        """Walls and a lid. v0/v1 number the floors (None: no windows)."""
        for i in range(len(p)):
            a, b = p[i - 1], p[i]
            if v0 is None:
                uv = [(0, -1)] * 4
            else:
                bays = u0 + max(1, round(math.dist(a, b) / 3.2))
                uv = [(u0, v0), (bays, v0), (bays, v1), (u0, v1)]
            self.face([(*a, z0), (*b, z0), (*b, z1), (*a, z1)], uv, tint, bid)
        self.face([(x, y, z1) for x, y in p], [(0, -1)] * len(p), top or tint, bid)

    def hip(self, p, z, rise, tint, bid):
        """A pitched roof: a ridge over four-sided plans, a point over the rest."""
        def tri(*q):
            self.face(list(q), [(0, -1)] * len(q), tint, bid)
        v = [(x, y, z) for x, y in p]
        if len(p) == 4:
            if math.dist(p[0], p[1]) < math.dist(p[1], p[2]):
                v = v[1:] + v[:1]
            a, b, c, d = v
            m1, m2 = [(b[k] + c[k]) / 2 for k in (0, 1)], [(d[k] + a[k]) / 2 for k in (0, 1)]
            ln = math.dist(m1, m2)
            pull = min(math.dist(b[:2], c[:2]) * 0.35 / max(ln, 1e-6), 0.45)
            r1 = (m1[0] + (m2[0] - m1[0]) * pull, m1[1] + (m2[1] - m1[1]) * pull, z + rise)
            r2 = (m2[0] + (m1[0] - m2[0]) * pull, m2[1] + (m1[1] - m2[1]) * pull, z + rise)
            tri(a, b, r1, r2)
            tri(b, c, r1)
            tri(c, d, r2, r1)
            tri(d, a, r2)
        else:
            top = (sum(x for x, _ in p) / len(p), sum(y for _, y in p) / len(p), z + rise)
            for i in range(len(v)):
                tri(v[i - 1], v[i], top)

    def build(self, name, material, loc):
        me = _build_mesh(name, np.array(self.co).reshape(-1, 3), self.loops, self.sizes)
        if self.sizes:
            me.uv_layers.new(name="UVMap").uv.foreach_set("vector", np.array(self.uv, dtype=np.float32).ravel())
            _tint(me, self.tint)
            _attr(me, "building", "INT", "FACE", np.array(self.bid, dtype=np.int32))
        me.materials.append(material)
        o = bpy.data.objects.new(name, me)
        o.location = loc
        _link(o)
        return o


def _tint_material(name, roughness):
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        nt, bsdf = _nodes(mat)
        nt.links.new(_node(nt, "ShaderNodeAttribute", attribute_name="tint").outputs["Color"], bsdf.inputs["Base Color"])
        bsdf.inputs["Roughness"].default_value = roughness
    return mat


def op_city_new(args):
    parts = (" Buildings", " Blocks", " Streets", " Parks", " Kerbs")
    name = _new_name(args, extra=parts)
    style = CITY_STYLES[_choice(args, "style", "downtown", CITY_STYLES)]
    layout = _choice(args, "layout", "grid", ("grid", "organic", "radial"))
    sx, sy = _pair(args.get("size", [1000, 1000]), "size", 60, 10000)
    cx, cy = _pair(args.get("center", [0, 0]), "center")
    rot = math.radians(_num(args, "rotation_deg", 0, -360, 360))
    seed = _int(args, "seed", 1, 0, 1_000_000)
    block = _num(args, "block_size", style["block"], 25, 1000)
    street = _num(args, "street_width", style["street"], 3, 100)
    avenue = _num(args, "avenue_width", max(style["avenue"], street), 3, 150)
    lot = _num(args, "lot_area", style["lot"], 60, 50000)
    f_lo, f_hi = _range2(args, "floors", list(style["floors"]), 1, 300)
    parks = _num(args, "parks", style["park"], 0, 1)
    core = _num(args, "core_falloff", 1.0, 0, 5)
    lit = _num(args, "lit_windows", style["lit"], 0, 1)
    t = Terrain(_name(args, "terrain")) if "terrain" in args else None
    if t is not None and "level" in args:
        raise OpError("level is for cities without a terrain; on a terrain the ground sets it")
    if street > block * 0.6:
        raise OpError("street_width must be under 60% of block_size")
    expect = sx * sy * (0.785 if layout == "radial" else 1) * 0.6 / lot
    if expect > MAX_BUILDINGS:
        raise OpError(f"about {int(expect)} buildings, over the limit of {MAX_BUILDINGS}; make the city smaller or lot_area larger")
    rng = np.random.default_rng(seed)

    # The plan, in city space: x, y around the center, counter-clockwise polygons.
    gates, blocks = [], []
    if layout == "radial":
        radius = min(sx, sy) / 2
        outer = [(radius * math.cos(a), radius * math.sin(a)) for a in np.linspace(0, math.tau, 64, endpoint=False)]
        r, k = block * 0.6, 6
        plaza = [(r * math.cos(a), r * math.sin(a)) for a in np.linspace(0, math.tau, k, endpoint=False)]
        blocks.append((_inset(plaza, street / 2), True))
        limit = radius - street / 2
        while r + block * 0.5 < limit:
            r2 = min(r + block, limit)
            if limit - r2 < block * 0.5:
                r2 = limit
            if math.tau * r2 / k > block * 1.7:
                k *= 2
            for j in range(k):
                a, b = math.tau * j / k, math.tau * (j + 1) / k
                cell = [(r * math.cos(a), r * math.sin(a)), (r2 * math.cos(a), r2 * math.sin(a)),
                        (r2 * math.cos(b), r2 * math.sin(b)), (r * math.cos(b), r * math.sin(b))]
                blocks.append((_inset(cell, street / 2), False))
            r = r2
        gates = [(radius * math.cos(math.tau * j / 6), radius * math.sin(math.tau * j / 6)) for j in range(6)]
    else:
        outer = [(-sx / 2, -sy / 2), (sx / 2, -sy / 2), (sx / 2, sy / 2), (-sx / 2, sy / 2)]
        bend, off = (math.radians(7), 0.09) if layout == "organic" else (0, 0)
        first = _inset(outer, street)
        todo = [(first, 0)]
        while todo:
            p, depth = todo.pop()
            long = max(math.dist(p[i - 1], p[i]) for i in range(len(p)))
            if _area(p) <= block * block * 1.5 and long <= block * 2.2:
                blocks.append((p, False))
                continue
            one, two, ends = _split(p, rng, avenue if depth < 2 else street, bend, off)
            if len(one) < 3 or len(two) < 3:
                blocks.append((p, False))
                continue
            for q in ends:  # a street that meets the ring road is a way into town
                for i, (nx, ny) in enumerate(((0, -1), (1, 0), (0, 1), (-1, 0))):
                    if abs(q[0] * nx + q[1] * ny - ((sx if nx else sy) / 2 - street)) < 1e-3 and depth < 4:
                        gates.append((q[0] + nx * street, q[1] + ny * street))
            todo += [(one, depth + 1), (two, depth + 1)]
    blocks = [(p, plaza) for p, plaza in blocks if len(p) >= 3 and _area(p) > 60]
    if not blocks:
        raise OpError("no block fits; make the city larger or block_size smaller")

    ca, sa = math.cos(rot), math.sin(rot)

    def world(q):
        return (q[0] * ca - q[1] * sa + cx, q[0] * sa + q[1] * ca + cy)
    level = _num(args, "level", 0, -8000, 8000)
    pad = {}
    if t is not None:
        ring = np.array([world(q) for q in outer])
        if not t.inside(ring[:, 0], ring[:, 1]).all():
            raise OpError("the city must fit on the terrain")
        xs, ys = t.axes()
        gx, gy = np.meshgrid(xs, ys)
        inside = np.ones(gx.shape, bool)
        for i in range(len(ring)):
            (ax, ay), (bx, by) = ring[i - 1], ring[i]
            inside &= (bx - ax) * (gy - ay) - (by - ay) * (gx - ax) >= 0
        if not inside.any():
            raise OpError("the city is smaller than one terrain cell")
        level = float(t.h[inside].mean())
        if t.sea is not None:
            level = max(level, t.sea + 2)
        gap = float(np.abs(t.h[inside] - level).max())
        blend = max(gap * 2, t.cell * 4, street)
        hit, d, _a, _arc = _to_path(t, np.vstack([ring, ring[:1]]), blend + t.cell * 1.5)
        dist = np.full(t.n * t.n, np.inf)
        dist[hit] = d
        dist[inside.ravel()] = 0
        near = np.isfinite(dist)
        lock = t.locked().ravel()
        if (lock & (dist <= t.cell * 1.5)).any():
            raise OpError("a road or another city is already on this ground; build the city first, then lead roads to its gates")
        h = t.h.copy()
        old = h.ravel()[near]
        w = 1 - _smoothstep(0, 1, (dist[near] - t.cell * 1.5) / blend)
        h.ravel()[near] = np.where(lock[near], old, old + (level - old) * w)
        road = t.mask("road").astype(np.float64)
        road.ravel()[dist <= t.cell * 1.5] = 1
        t.write(h, road=road)
        level += t.z0
        pad = {"leveled_m3": float(np.abs(h.ravel()[near] - old).sum()) * t.cell ** 2, "biggest_height_change": float(np.abs(h.ravel()[near] - old).max())}

    base = level + 0.2  # sidewalk height
    soup, slabs, green = _Soup(), _Soup(), _Soup()
    kerb_co, kerb_edges = [], []
    reach = max(sx, sy) / 2
    walk = min(3.0, street * 0.3)
    n_build = n_park = 0
    floors_total = 0
    tallest = 0.0
    footprint = 0.0
    for p, plaza in blocks:
        p = [world(q) for q in p]
        slabs.prism(p, level - 0.5, base, (0.30, 0.295, 0.285), -1)
        k = len(kerb_co)
        line = _inset(p, 0.7)
        kerb_co += [(*q, base) for q in line]
        kerb_edges += [(k + i, k + (i + 1) % len(line)) for i in range(len(line))]
        yard = _inset(p, walk)
        if not yard:
            continue
        if plaza or rng.random() < parks:
            green.face([(*q, base + 0.03) for q in yard], [(0, -1)] * len(yard), (0.06, 0.12, 0.025), -1)
            n_park += 1
            continue
        lots = [yard]
        while lots:
            q = lots.pop()
            if _area(q) > lot * rng.uniform(1.1, 1.9):
                one, two, _ends = _split(q, rng, 0.0, 0.0, 0.12)
                if _wide(one, 5) and _wide(two, 5):
                    lots += [one, two]
                    continue
            foot = _inset(q, style["setback"]) if style["setback"] else _inset(q, 0.02)
            if not _wide(foot, 4.5):
                green.face([(*c, base + 0.03) for c in q], [(0, -1)] * len(q), (0.075, 0.12, 0.035), -1)
                continue
            mx, my = sum(c[0] for c in foot) / len(foot) - cx, sum(c[1] for c in foot) / len(foot) - cy
            near = math.exp(-core * 2.2 * (math.hypot(mx, my) / reach) ** 2)
            floors = int(round(f_lo + (f_hi - f_lo) * near * rng.random() ** 1.7))
            # A tower needs a footprint to stand on: at most 9 times as tall as it is wide.
            floors = max(1, min(floors, int(9 * math.sqrt(_area(foot)) / FLOOR)))
            tint = tuple(c * rng.uniform(0.85, 1.12) for c in style["tints"][int(rng.integers(len(style["tints"])))])
            grey = tuple(c * 0.55 + 0.05 for c in tint)
            u0, v0 = int(rng.integers(4096)), int(rng.integers(1, 512))
            z0 = base - 0.4
            z1 = base + floors * FLOOR
            if style["setback"] >= 4:
                green.face([(*c, base + 0.03) for c in q], [(0, -1)] * len(q), (0.075, 0.12, 0.035), n_build)
            shape, start = foot, 0
            cuts = [floors]
            if style["tiers"] and floors > 12:
                cuts = sorted({max(3, int(floors * rng.uniform(0.18, 0.4))), max(6, int(floors * rng.uniform(0.6, 0.85))), floors})
            for level_i, stop in enumerate(cuts):
                if level_i:
                    smaller = _inset(shape, rng.uniform(1.5, 4.0))
                    if not _wide(smaller, 8):
                        # Too slim to step in again: this tier runs to the top.
                        smaller = shape
                    shape = smaller
                lo = z0 if start == 0 else base + start * FLOOR
                soup.prism(shape, lo, base + stop * FLOOR, tint, n_build, grey, u0, v0 + start - (0.4 / FLOOR if start == 0 else 0), v0 + stop)
                start = stop
            if style["hip"]:
                soup.hip(shape, z1, min(math.sqrt(_area(shape)) * 0.32, 5.0), ROOFS[int(rng.integers(len(ROOFS)))], n_build)
            else:
                box = _inset(shape, math.sqrt(_area(shape)) * 0.3)
                if len(box) >= 3 and _area(box) > 4:
                    soup.prism(box, z1, z1 + rng.uniform(2, 4.5), grey, n_build)
            n_build += 1
            floors_total += floors
            footprint += _area(foot)
            tallest = max(tallest, z1 - base)
        if n_build > MAX_BUILDINGS:
            raise OpError(f"more than {MAX_BUILDINGS} buildings; make the city smaller or lot_area larger")

    zero = (0, 0, 0)
    made = [soup.build(f"{name} Buildings", _facade_material(lit), zero), slabs.build(f"{name} Blocks", _tint_material("World Paving", 0.9), zero)]
    made[1]["bgmcp_city"] = True
    if green.sizes:
        made.append(green.build(f"{name} Parks", _tint_material("World Lawn", 0.95), zero))
    flat = _Soup()
    flat.face([(*world(q), level + 0.05) for q in outer], [(0, -1)] * len(outer), (0.04, 0.04, 0.043), -1)
    made.append(flat.build(f"{name} Streets", _simple_material("World Asphalt", (0.045, 0.045, 0.048), 0.88, 0.25), zero))
    me = bpy.data.meshes.new(f"{name} Kerbs")
    me.from_pydata(kerb_co, kerb_edges, [])
    kerbs = bpy.data.objects.new(f"{name} Kerbs", me)
    _link(kerbs)
    seen, doors = [], []
    for g in sorted(gates, key=lambda g: abs(g[0]) + abs(g[1])):
        if all(math.dist(g, s) > block for s in seen) and len(seen) < 12:
            seen.append(g)
            w = world(g)
            doors.append([w[0], w[1], level])
    return {"name": name, "objects": [o.name for o in made] + [kerbs.name], "blocks": len(blocks), "buildings": n_build, "parks": n_park,
            "floors": floors_total, "tallest": tallest, "built_share": footprint / (_area(outer)), "street_level": level,
            "gates": doors, "triangles": sum(max(0, s - 2) for q in (soup, slabs, green) for s in q.sizes), **pad}


# ---------------------------------------------------------------- level of detail

def _tri_mesh(o, limit=None):
    """An evaluated object as local vertex and triangle arrays."""
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    try:
        co = np.empty(len(me.vertices) * 3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        me.calc_loop_triangles()
        tri = np.empty(len(me.loop_triangles) * 3, dtype=np.int32)
        me.loop_triangles.foreach_get("vertices", tri)
    finally:
        ev.to_mesh_clear()
    return co.reshape(-1, 3).astype(np.float64), tri.reshape(-1, 3)


def _surface_points(co, tri, count, rng):
    """Vertices plus even samples over the triangles."""
    a, b, c = co[tri[:, 0]], co[tri[:, 1]], co[tri[:, 2]]
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    if area.sum() <= 0:
        return co
    i = np.searchsorted(np.cumsum(area) / area.sum(), rng.random(count)).clip(0, len(tri) - 1)
    u, v = rng.random(count), rng.random(count)
    flip = u + v > 1
    u[flip], v[flip] = 1 - u[flip], 1 - v[flip]
    pts = a[i] + (b[i] - a[i]) * u[:, None] + (c[i] - a[i]) * v[:, None]
    verts = co if len(co) <= count else co[rng.choice(len(co), count, replace=False)]
    return np.vstack([verts, pts])


def _deviation(full, low, rng):
    """Largest distance between two surfaces, both ways, at up to 8000 sample points a side."""
    worst = 0.0
    for (co, tri), (co2, tri2) in ((full, low), (low, full)):
        tree = BVHTree.FromPolygons(co2.tolist(), tri2.tolist())
        for p in _surface_points(co, tri, 4000, rng):
            hit = tree.find_nearest(p)
            if hit[3] is not None:
                worst = max(worst, hit[3])
    return worst


def _focal_pixels():
    """Pixels per unit of tangent for the scene camera: size on screen = size / distance x this."""
    sc = _scene()
    r = sc.render
    w, h = r.resolution_x * r.resolution_percentage / 100, r.resolution_y * r.resolution_percentage / 100
    cam = sc.camera
    if cam is None or cam.type != "CAMERA" or cam.data.type != "PERSP":
        return max(w, h) * 50 / 36
    d = cam.data
    if d.sensor_fit == "VERTICAL":
        return h * d.lens / d.sensor_height
    fit = max(w, h) if d.sensor_fit == "AUTO" else w
    return fit * d.lens / d.sensor_width


def _lod_chain(o):
    """[(object, error in local units)] from full to coarsest."""
    chain = [(o, 0.0)]
    for item in json.loads(o.get("bgmcp_lods", "[]")):
        lod = bpy.data.objects.get(item["object"])
        if lod is not None:
            chain.append((lod, float(item["error"])))
    return chain


def _hide(o):
    o.hide_render = True
    o.hide_viewport = True


def op_lod_make(args):
    o = _obj(_name(args, "object"))
    if o.type != "MESH":
        raise OpError(f"{o.name} is not a mesh")
    ratios = args.get("ratios", [0.4, 0.12, 0.03])
    if not isinstance(ratios, list) or not 1 <= len(ratios) <= 3 or any(
            isinstance(r, bool) or not isinstance(r, (int, float)) or not 0.001 <= r < 1 for r in ratios) or sorted(ratios, reverse=True) != ratios or len(set(ratios)) != len(ratios):
        raise OpError("ratios must be 1 to 3 falling numbers between 0.001 and 1")
    names = [f"{o.name} LOD{i + 1}" for i in range(len(ratios))]
    if len(names[-1]) > 63:
        raise OpError("the object's name is too long to add LOD names")
    old = {i["object"] for i in json.loads(o.get("bgmcp_lods", "[]"))}
    for n in names:
        if n in bpy.data.objects and n not in old:
            raise OpError(f"an object named {n!r} already exists")
    full = _tri_mesh(o)
    if len(full[1]) < 8:
        raise OpError(f"{o.name} has {len(full[1])} triangles; there is nothing to simplify")
    for n in old:
        _drop(n)
    rng = np.random.default_rng(1)
    out, levels = [], [{"lod": 0, "object": o.name, "triangles": len(full[1])}]
    fp = _focal_pixels()
    scale = max(abs(s) for s in o.matrix_world.to_scale())
    for n, ratio in zip(names, ratios):
        md = o.modifiers.new("bgmcp LOD", "DECIMATE")
        try:
            md.ratio = ratio
            md.use_collapse_triangulate = True
            dg = bpy.context.evaluated_depsgraph_get()
            me = bpy.data.meshes.new_from_object(o.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
        finally:
            o.modifiers.remove(md)
        me.name = n
        lod = bpy.data.objects.new(n, me)
        _link(lod)
        lod.matrix_world = o.matrix_world
        bpy.context.view_layer.update()
        low = _tri_mesh(lod)
        err = _deviation(full, low, rng)
        _hide(lod)
        out.append({"object": n, "error": err})
        levels.append({"lod": len(out), "object": n, "triangles": len(low[1]), "max_error": err * scale, "one_pixel_beyond": err * scale * fp})
    o["bgmcp_lods"] = json.dumps(out)
    return {"object": o.name, "levels": levels,
            "note": "Hidden copies. scatter switches to them by camera distance on its own; one_pixel_beyond is the distance where the error drops under a pixel for the scene camera."}


# ---------------------------------------------------------------- ready-made props

PROPS = ("pine", "broadleaf", "bush", "grass", "rock", "lamp")


def _tube(co, faces, mats, pts, radii, sides, mat):
    """Tapered tube through points."""
    base = len(co)
    pts = np.asarray(pts, float)
    d = np.gradient(pts, axis=0)
    d /= np.linalg.norm(d, axis=1)[:, None]
    for i, (p, r) in enumerate(zip(pts, radii)):
        a = np.cross(d[i], [0.31, 0.95, 0.02])
        a /= np.linalg.norm(a)
        b = np.cross(d[i], a)
        for s in range(sides):
            w = math.tau * s / sides
            co.append(p + (a * math.cos(w) + b * math.sin(w)) * r)
    for i in range(len(pts) - 1):
        for s in range(sides):
            q = (s + 1) % sides
            faces.append((base + i * sides + s, base + i * sides + q, base + (i + 1) * sides + q, base + (i + 1) * sides + s))
            mats.append(mat)


def _leaves(co, faces, mats, at, out, size, mat, rng):
    """One bent quad per point, facing roughly along out."""
    n = len(at)
    out = out / np.maximum(np.linalg.norm(out, axis=1), 1e-9)[:, None]
    side = np.cross(out, rng.normal(size=(n, 3)))
    side /= np.maximum(np.linalg.norm(side, axis=1), 1e-9)[:, None]
    up = np.cross(side, out)
    for i in range(n):
        s = size[i]
        k = len(co)
        tip = out[i] * s
        co.extend([at[i] - side[i] * s * 0.32, at[i] + side[i] * s * 0.32,
                   at[i] + tip + side[i] * s * 0.26 - up[i] * s * 0.2, at[i] + tip - side[i] * s * 0.26 - up[i] * s * 0.2])
        faces.append((k, k + 1, k + 2, k + 3))
        mats.append(mat)


def _prop_geometry(kind, height, seed, keep):
    """Vertices, faces, face material slots. keep (0-1] is the share of leaves: the ones left grow to cover for the rest."""
    rng = np.random.default_rng(seed)
    co, faces, mats = [], [], []
    grow = keep ** -0.5
    sides = 7 if keep > 0.5 else 5 if keep > 0.1 else 3
    if kind == "pine":
        lean = rng.normal(0, 0.012, 2) * height
        trunk = [(lean[0] * k * k, lean[1] * k * k, height * k) for k in np.linspace(0, 0.97, 6)]
        _tube(co, faces, mats, trunk, [height * 0.019 * (1 - 0.93 * k) for k in np.linspace(0, 1, 6)], sides, 0)
        n = 8000
        k = rng.random(n) ** 0.72  # 0 at the bottom ring, 1 at the tip: fuller below
        whorl = np.round(k * 26) / 26
        reach = (1 - whorl) ** 0.9 * height * 0.2 * (0.82 + 0.3 * rng.random(n)) + height * 0.008
        ang = rng.integers(0, 9, n) * math.tau / 9 + whorl * 26 * 1.7 + rng.normal(0, 0.10, n)
        r = reach * np.sqrt(rng.random(n))
        z = height * (0.13 + 0.86 * whorl) - r * 0.42 + rng.normal(0, 0.004, n) * height
        at = np.stack([np.cos(ang) * r, np.sin(ang) * r, z], -1)
        out = np.stack([np.cos(ang + rng.normal(0, 0.7, n)), np.sin(ang + rng.normal(0, 0.7, n)), np.full(n, -0.35)], -1)
        size = height * 0.021 * (0.7 + 0.6 * rng.random(n)) * (1 - 0.45 * k)
        m = max(24, int(n * keep))
        _leaves(co, faces, mats, at[:m], out[:m], size[:m] * grow, 1, rng)
    elif kind in ("broadleaf", "bush"):
        bush = kind == "bush"
        tips = []

        def branch(p, d, length, radius, depth):
            q = p + d * length
            if radius > height * (0.003 if keep > 0.5 else 0.008):
                mid = (p + q) / 2 + rng.normal(0, 0.05, 3) * length
                _tube(co, faces, mats, [p, mid, q], [radius, radius * 0.85, radius * 0.7], sides if depth < 2 else 4 if keep > 0.5 else 3, 0)
            else:
                rng.normal(0, 1, 3)  # the same draws at every level, so the crown keeps its shape
            if depth == (3 if bush else 4):
                tips.append(q)
                return
            for i in range(3):
                a = math.tau * (i + rng.random() * 0.6) / 3
                side = np.cross(d, [math.cos(a), math.sin(a), 0.1])
                side /= max(np.linalg.norm(side), 1e-9)
                e = d * rng.uniform(0.62, 0.85) + side * rng.uniform(0.55, 0.85) + np.array([0, 0, 0.10])
                branch(q, e / np.linalg.norm(e), length * rng.uniform(0.62, 0.8), radius * 0.62, depth + 1)
        if bush:
            for i in range(5):
                a = math.tau * i / 5 + rng.random()
                d = np.array([math.cos(a) * 0.6, math.sin(a) * 0.6, 0.8])
                branch(np.zeros(3), d / np.linalg.norm(d), height * 0.33, height * 0.018, 1)
        else:
            branch(np.zeros(3), np.array([0.0, 0.0, 1.0]), height * 0.30, height * 0.026, 0)
        tips = np.array(tips)
        center = tips.mean(0)
        n = 9000
        at = tips[rng.integers(0, len(tips), n)] + rng.normal(0, height * (0.085 if bush else 0.052), (n, 3))
        out = (at - center) + rng.normal(0, height * 0.14, (n, 3))
        size = height * (0.045 if bush else 0.026) * (0.7 + 0.6 * rng.random(n))
        at[:, 2] = np.maximum(at[:, 2], size)
        m = max(24, int(n * keep))
        _leaves(co, faces, mats, at[:m], out[:m], size[:m] * grow, 1, rng)
    elif kind == "grass":
        n = max(5, int(46 * keep))
        for i in range(n):
            a, r = rng.random() * math.tau, height * 0.32 * math.sqrt(rng.random())
            p = np.array([math.cos(a) * r, math.sin(a) * r, 0])
            b = rng.random() * math.tau
            lean = np.array([math.cos(b), math.sin(b), 0]) * height * rng.uniform(0.12, 0.5)
            side = np.array([-math.sin(b), math.cos(b), 0]) * height * 0.016 * grow
            top = height * rng.uniform(0.6, 1.0)
            k = len(co)
            m = p + lean * 0.3 + [0, 0, top * 0.6]
            co.extend([p - side, p + side, m + side * 0.75, m - side * 0.75, p + lean + [0, 0, top]])
            faces += [(k, k + 1, k + 2, k + 3), (k + 3, k + 2, k + 4)]
            mats += [0, 0]
    elif kind == "rock":
        rows = 26 if keep > 0.5 else 12 if keep > 0.1 else 6
        cols = rows * 2
        th = np.linspace(0, math.pi, rows + 1)[1:-1]
        ph = np.linspace(0, math.tau, cols, endpoint=False)
        d = np.stack([np.outer(np.sin(th), np.cos(ph)), np.outer(np.sin(th), np.sin(ph)), np.repeat(np.cos(th)[:, None], cols, 1)], -1).reshape(-1, 3)
        d = np.vstack([d, [[0, 0, 1], [0, 0, -1]]])
        r = np.ones(len(d))
        for _ in range(16):  # flat faces chipped off a ball
            v = rng.normal(size=3)
            v /= np.linalg.norm(v)
            c = rng.uniform(0.62, 0.95)
            dot = d @ v
            r = np.where(dot * r > c, c / np.maximum(dot, 1e-6), r)
        r += 0.03 * _fbm(d[:, 0] * 3 + d[:, 2] * 2.1 + seed, d[:, 1] * 3 - d[:, 2] * 1.7, seed, 4)
        v = d * r[:, None] * rng.uniform([0.75, 0.6, 0.5], [1.0, 0.85, 0.7])
        v[:, 2] -= v[:, 2].min()
        v *= height / v[:, 2].max()
        v[:, 2] -= height * 0.12
        co = list(v)
        m = rows - 1
        for i in range(m - 1):
            for j in range(cols):
                q = (j + 1) % cols
                faces.append((i * cols + j, (i + 1) * cols + j, (i + 1) * cols + q, i * cols + q))
        for j in range(cols):
            q = (j + 1) % cols
            faces += [(m * cols, j, q), (m * cols + 1, (m - 1) * cols + q, (m - 1) * cols + j)]
        mats = [0] * len(faces)
    else:
        _tube(co, faces, mats, [(0, 0, 0), (0, 0, height * 0.06), (0, 0, height * 0.07), (0, 0, height)],
              [height * 0.02, height * 0.02, height * 0.011, height * 0.008], sides + 1, 0)
        _tube(co, faces, mats, [(0, 0, height * 0.985), (height * 0.1, 0, height), (height * 0.2, 0, height)], [height * 0.007] * 3, sides, 0)
        k = len(co)
        a, b, c, d = height * 0.13, height * 0.27, height * 0.025, height * 0.014
        co.extend([(x, y, z) for z in (height * 1.002 - d, height * 1.002 + d) for x, y in ((a, -c), (b, -c), (b, c), (a, c))])
        faces += [(k + 3, k + 2, k + 1, k), (k + 4, k + 5, k + 6, k + 7)] + [(k + i, k + (i + 1) % 4, k + 4 + (i + 1) % 4, k + 4 + i) for i in range(4)]
        mats += [1, 0, 0, 0, 0, 0]
    return np.array(co, float), faces, mats


PROP_COLORS = {"bark": (0.075, 0.05, 0.034), "rock": (0.17, 0.16, 0.145), "metal": (0.05, 0.055, 0.06), "glow": (1, 0.8, 0.5),
               "pine": (0.022, 0.055, 0.02), "broadleaf": (0.06, 0.115, 0.022), "bush": (0.05, 0.085, 0.025), "grass": (0.105, 0.155, 0.035)}


def _prop_materials(kind):
    """Materials and the plain colour behind each."""
    c = PROP_COLORS
    if kind == "rock":
        return [(_simple_material("World Rock", c["rock"], 0.92, 0.35), c["rock"])]
    if kind == "lamp":
        glow = bpy.data.materials.get("World Lamp Glow")
        if glow is None:
            glow = _simple_material("World Lamp Glow", c["glow"], 0.5)
            b = next(n for n in glow.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
            b.inputs["Emission Color"].default_value = (1, 0.66, 0.32, 1)
            b.inputs["Emission Strength"].default_value = 20
        return [(_simple_material("World Lamp Metal", c["metal"], 0.45), (1, 1, 1)), (glow, (1, 1, 1))]  # set in the material itself
    leaf = bpy.data.materials.get("World Leaves")
    if leaf is None:  # every copy its own shade of green
        leaf = bpy.data.materials.new("World Leaves")
        nt, bsdf = _nodes(leaf)
        rnd = _node(nt, "ShaderNodeObjectInfo").outputs["Random"]
        value = _node(nt, "ShaderNodeMapRange", {"Value": _math(nt, "FRACT", _math(nt, "MULTIPLY", rnd, 7.31)), "To Min": 0.65, "To Max": 1.4}).outputs[0]
        warm = _node(nt, "ShaderNodeMapRange", {"Value": rnd, "To Min": 1.3, "To Max": 0.85}).outputs[0]
        shade = _node(nt, "ShaderNodeCombineColor", {0: _math(nt, "MULTIPLY", value, warm), 1: value, 2: value})
        _colour_times(nt, bsdf, "tint", shade.outputs[0])
        bsdf.inputs["Roughness"].default_value = 0.65
    leaves = (leaf, c[kind])
    return [leaves] if kind == "grass" else [(_simple_material("World Bark", c["bark"], 0.95, 0.3), c["bark"]), leaves]


def op_prop_new(args):
    kind = _choice(args, "kind", None, PROPS)
    height = _num(args, "height", {"pine": 18, "broadleaf": 12, "bush": 1.6, "grass": 0.45, "rock": 1.2, "lamp": 7}[kind], 0.02, 200)
    seed = _int(args, "seed", 1, 0, 1_000_000)
    lods = _int(args, "lods", 2, 0, 3)
    name = _new_name(args, extra=tuple(f" LOD{i}" for i in range(1, lods + 1)))
    loc = _vec(args, "location", [0, 0, 0])
    objs = []
    for keep in (1.0, 0.2, 0.04, 0.012)[:lods + 1]:
        co, faces, mats = _prop_geometry(kind, height, seed, keep)
        n = name if not objs else f"{name} LOD{len(objs)}"
        me = _build_mesh(n, co, np.concatenate([np.array(f) for f in faces]), [len(f) for f in faces], smooth=kind != "lamp")
        looks = _prop_materials(kind)
        for m, _ in looks:
            me.materials.append(m)
        me.polygons.foreach_set("material_index", np.array(mats, dtype=np.int32))
        _tint(me, np.array([c for _, c in looks])[np.array(mats)])
        o = bpy.data.objects.new(n, me)
        o.location = loc
        _link(o)
        objs.append(o)
    bpy.context.view_layer.update()
    full = _tri_mesh(objs[0])
    rng = np.random.default_rng(1)
    chain, levels = [], [{"lod": 0, "object": name, "triangles": len(full[1])}]
    for i, o in enumerate(objs[1:], 1):
        low = _tri_mesh(o)
        err = _deviation(full, low, rng)
        chain.append({"object": o.name, "error": err})
        levels.append({"lod": i, "object": o.name, "triangles": len(low[1]), "max_error": err})
        _hide(o)
    if chain:
        objs[0]["bgmcp_lods"] = json.dumps(chain)
    return {"name": name, "kind": kind, "levels": levels, "height": float(full[0][:, 2].max())}


# ---------------------------------------------------------------- scatter

def _spread(x, y, d):
    """Indices of a subset where no two points are closer than d on the map, packed until nothing more fits.
    A point goes before those that come after it in the list.

    Cells are d/sqrt(2) wide, so each holds at most one winner, and only the 5 x 5
    cells around a point can clash with it. Every round, the lowest-ranked live
    candidate in its neighbourhood wins; clashing ones drop out."""
    c = d / math.sqrt(2)
    ix, iy = ((x - x.min()) / c).astype(np.int64), ((y - y.min()) / c).astype(np.int64)
    w, hgt = int(ix.max()) + 5, int(iy.max()) + 5
    if w * hgt > MAX_CELLS:
        raise OpError(f"min_distance {d:g} is too fine for an area this large; scatter a smaller region (near, center + radius) or raise it")
    cell = (iy + 2) * w + ix + 2
    rank = np.arange(len(x))
    winner = np.full(w * hgt, -1, dtype=np.int64)
    alive = np.arange(len(x))
    around = [dy * w + dx for dy in range(-2, 3) for dx in range(-2, 3) if (dx or dy) and abs(dx) + abs(dy) < 4 or (abs(dx) == 2 and abs(dy) == 2)]
    big = np.iinfo(np.int64).max
    while len(alive):
        # Candidates that clash with a winner are out.
        ok = winner[cell[alive]] < 0
        alive = alive[ok]
        for off in around:
            q = winner[cell[alive] + off]
            hit = q >= 0
            clash = np.zeros(len(alive), bool)
            clash[hit] = (x[alive[hit]] - x[q[hit]]) ** 2 + (y[alive[hit]] - y[q[hit]]) ** 2 < d * d
            alive = alive[~clash]
        if not len(alive):
            break
        # One champion per cell (alive is in rank order), then champions that beat all their neighbours win.
        champ_cells, first = np.unique(cell[alive], return_index=True)
        champ = alive[first]
        best = np.full(w * hgt, -1, dtype=np.int64)
        best[champ_cells] = champ
        win = np.ones(len(champ), bool)
        for off in around:
            q = best[champ_cells + off]
            hit = q >= 0
            near = np.zeros(len(champ), bool)
            near[hit] = (x[champ[hit]] - x[q[hit]]) ** 2 + (y[champ[hit]] - y[q[hit]]) ** 2 < d * d
            other = np.where(hit, rank[np.maximum(q, 0)], big)
            win &= ~(near & (other < rank[champ]))
        winner[champ_cells[win]] = champ[win]
    return np.sort(winner[winner >= 0])


def _footprint_tree(o):
    """The object's faces (or bare edges) flattened onto the map, for distance checks."""
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    try:
        me = ev.to_mesh()
    except RuntimeError:
        me = None
    if me is None:
        raise OpError(f"{o.name} has no shape to measure distance to")
    try:
        co = np.empty(len(me.vertices) * 3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        m = np.array(o.matrix_world)
        co = co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
        co[:, 2] = 0
        me.calc_loop_triangles()
        tri = np.empty(len(me.loop_triangles) * 3, dtype=np.int32)
        me.loop_triangles.foreach_get("vertices", tri)
        tri = tri.reshape(-1, 3)
        if not len(tri):
            e = np.empty(len(me.edges) * 2, dtype=np.int32)
            me.edges.foreach_get("vertices", e)
            e = e.reshape(-1, 2)
            tri = np.column_stack([e, e[:, 1]])
    finally:
        ev.to_mesh_clear()
    if not len(tri):
        raise OpError(f"{o.name} has no shape to measure distance to")
    return BVHTree.FromPolygons(co.tolist(), tri.tolist()), co[:, :2].min(0), co[:, :2].max(0)


def _within(tree, lo, hi, x, y, d):
    """Which points lie within d of a flattened object."""
    out = np.zeros(len(x), bool)
    maybe = np.flatnonzero((x >= lo[0] - d) & (x <= hi[0] + d) & (y >= lo[1] - d) & (y <= hi[1] + d))
    find = tree.find_nearest
    for i, px, py in zip(maybe.tolist(), x[maybe].tolist(), y[maybe].tolist()):
        if find((px, py, 0), max(d, 1e-4))[0] is not None:
            out[i] = True
    return out


def _dist_rules(args, key, dkey):
    v = args.get(key, [])
    if not isinstance(v, list) or len(v) > 16:
        raise OpError(f"{key} must list at most 16 items")
    out = []
    for i, r in enumerate(v):
        if not isinstance(r, dict) or set(r) - {"object", dkey}:
            raise OpError(f"{key}[{i}] takes object and {dkey}")
        out.append((_footprint_tree(_obj(_name(r, "object"))), _num(r, dkey, 2.0, 0, 5000)))
    return out


def _candidates(o, count, draw):
    """Even random points over an object's surface: world position, normal, and the triangle's point masks.
    Asking for more points gives the same ones first."""
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    try:
        co = np.empty(len(me.vertices) * 3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        m = np.array(o.matrix_world)
        co = co.reshape(-1, 3).astype(np.float64) @ m[:3, :3].T + m[:3, 3]
        me.calc_loop_triangles()
        tri = np.empty(len(me.loop_triangles) * 3, dtype=np.int32)
        me.loop_triangles.foreach_get("vertices", tri)
        tri = tri.reshape(-1, 3)
        masks = {a.name: _read(me, a.name) for a in me.attributes if a.domain == "POINT" and a.data_type == "FLOAT"}
    finally:
        ev.to_mesh_clear()
    if not len(tri):
        raise OpError(f"{o.name} has no faces to scatter on")
    a, b, c = co[tri[:, 0]], co[tri[:, 1]], co[tri[:, 2]]
    cross = np.cross(b - a, c - a)
    if np.linalg.det(m[:3, :3]) < 0:
        cross = -cross
    area = np.linalg.norm(cross, axis=1) / 2
    total = float(area.sum())
    n = count(total)
    cum = np.cumsum(area)
    i = np.searchsorted(cum, draw("face", n) * cum[-1]).clip(0, len(tri) - 1)
    u, v = draw("u", n), draw("v", n)
    flip = u + v > 1
    u[flip], v[flip] = 1 - u[flip], 1 - v[flip]
    pos = a[i] + (b[i] - a[i]) * u[:, None] + (c[i] - a[i]) * v[:, None]
    nor = cross[i] / np.maximum(area[i] * 2, 1e-12)[:, None]

    def mask(name):
        if name not in masks:
            raise OpError(f"{o.name} has no point mask {name!r}; it has: {', '.join(sorted(masks)) or 'none'}")
        w = masks[name]
        return w[tri[i, 0]] * (1 - u - v) + w[tri[i, 1]] * u + w[tri[i, 2]] * v
    return pos, nor, mask, total


def _along(o, spacing, offset, both):
    """Evenly spaced points along a road's middle, a curve, or a mesh's edges, with their heading."""
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    try:
        me = ev.to_mesh()
    except RuntimeError:
        me = None
    if me is None:
        raise OpError(f"{o.name} has no line to follow")
    try:
        co = np.empty(len(me.vertices) * 3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        m = np.array(o.matrix_world)
        co = co.reshape(-1, 3).astype(np.float64) @ m[:3, :3].T + m[:3, 3]
        k = o.get("bgmcp_ribbon")
        if k:
            rows = co.reshape(-1, int(k), 3)
            co = (rows[:, int(k) // 2 - 1] + rows[:, int(k) // 2]) / 2
            edges = np.column_stack([np.arange(len(co) - 1), np.arange(1, len(co))])
        else:
            edges = np.empty(len(me.edges) * 2, dtype=np.int32)
            me.edges.foreach_get("vertices", edges)
            edges = edges.reshape(-1, 2)
    finally:
        ev.to_mesh_clear()
    if not len(edges):
        raise OpError(f"{o.name} has no line to follow")
    pos, head, carry, prev = [], [], 0.0, None
    for i, j in edges.tolist():
        a, b = co[i], co[j]
        ln = float(np.linalg.norm(b - a))
        if ln < 1e-9:
            continue
        if prev != i:
            carry = 0.0
        d = (b - a) / ln
        s = np.arange(carry, ln, spacing)
        if len(s):
            pos.append(a + d * s[:, None])
            head.append(np.tile(d, (len(s), 1)))
            carry = float(s[-1]) + spacing - ln
        else:
            carry -= ln
        prev = j
        if sum(map(len, pos)) > MAX_INSTANCES:
            raise OpError(f"more than {MAX_INSTANCES} instances; raise spacing")
    pos, head = np.vstack(pos), np.vstack(head)
    left = np.column_stack([-head[:, 1], head[:, 0], np.zeros(len(head))])
    left /= np.maximum(np.linalg.norm(left, axis=1), 1e-9)[:, None]
    if both:
        return np.vstack([pos + left * offset, pos - left * offset]), np.vstack([-left, left])
    return pos + left * offset, -left if offset > 0 else left


def _quats(nor, yaw, align, tilt, lean):
    """Turn by yaw around z, then lean toward the surface normal by align, plus a tilt of up to tilt degrees
    by lean, two random numbers from 0 to 1 per point."""
    n = len(yaw)
    up = np.zeros((n, 3))
    up[:, 2] = 1
    aim = up + (nor - up) * align if align else up.copy()
    if tilt:
        aim /= np.linalg.norm(aim, axis=1)[:, None]
        a, r = lean[0] * math.tau, np.tan(np.radians(tilt)) * np.sqrt(lean[1])
        aim[:, 0] += np.cos(a) * r
        aim[:, 1] += np.sin(a) * r
    aim /= np.maximum(np.linalg.norm(aim, axis=1), 1e-9)[:, None]
    # Shortest turn from z to aim, times the yaw about z.
    w = 1 + aim[:, 2]
    flat = w < 1e-6
    q = np.stack([w, -aim[:, 1], aim[:, 0], np.zeros(n)], -1)
    q[flat] = [0, 1, 0, 0]
    q /= np.linalg.norm(q, axis=1)[:, None]
    c, s = np.cos(yaw / 2), np.sin(yaw / 2)
    return np.stack([q[:, 0] * c - q[:, 3] * s, q[:, 1] * c + q[:, 2] * s, q[:, 2] * c - q[:, 1] * s, q[:, 3] * c + q[:, 0] * s], -1)


def _layer_tree(name, col, levels, cull, camera_cull):
    """Geometry nodes: pick each point's variant and level of detail from the live camera, and instance it."""
    nt = bpy.data.node_groups.new(name, "GeometryNodeTree")
    nt.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    for label, value, hi in (("LOD Scale", 1.0, 1000.0), ("Cull Distance", cull, 1e9)):
        s = nt.interface.new_socket(label, in_out="INPUT", socket_type="NodeSocketFloat")
        s.default_value, s.min_value, s.max_value = value, 0.0, hi
    nt.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    gin, gout = nt.nodes.new("NodeGroupInput"), nt.nodes.new("NodeGroupOutput")

    def attr(n, kind="FLOAT"):
        nd = nt.nodes.new("GeometryNodeInputNamedAttribute")
        nd.data_type = kind
        nd.inputs["Name"].default_value = n
        return next(s for s in nd.outputs if s.enabled and s.name == "Attribute")
    cam = _node(nt, "GeometryNodeObjectInfo", {"Object": nt.nodes.new("GeometryNodeInputActiveCamera").outputs[0]}, transform_space="RELATIVE")
    away = _node(nt, "ShaderNodeVectorMath", {0: nt.nodes.new("GeometryNodeInputPosition").outputs[0], 1: cam.outputs["Location"]}, operation="SUBTRACT").outputs[0]
    dist = _node(nt, "ShaderNodeVectorMath", {0: away}, operation="LENGTH").outputs["Value"]
    index = _math(nt, "MULTIPLY", attr("variant", "INT"), float(levels))
    for k in range(1, levels):
        edge = _math(nt, "MULTIPLY", attr(LOD_ATTRS[k - 1]), gin.outputs["LOD Scale"])
        index = _math(nt, "ADD", index, _math(nt, "GREATER_THAN", dist, edge))
    keep = _math(nt, "LESS_THAN", dist, gin.outputs["Cull Distance"])
    if camera_cull is not None:
        cosine, near = camera_cull
        fwd = _node(nt, "FunctionNodeRotateVector", {"Vector": (0, 0, -1), "Rotation": cam.outputs["Rotation"]}).outputs[0]
        ahead = _node(nt, "ShaderNodeVectorMath", {0: away, 1: fwd}, operation="DOT_PRODUCT").outputs["Value"]
        seen = _math(nt, "MAXIMUM", _math(nt, "GREATER_THAN", ahead, _math(nt, "MULTIPLY", dist, cosine)), _math(nt, "LESS_THAN", dist, near))
        keep = _math(nt, "MULTIPLY", keep, seen)
    src = _node(nt, "GeometryNodeCollectionInfo", {"Collection": col, "Separate Children": True, "Reset Children": False})
    inst = nt.nodes.new("GeometryNodeInstanceOnPoints")
    inst.inputs["Pick Instance"].default_value = True
    links = nt.links
    links.new(gin.outputs["Geometry"], inst.inputs["Points"])
    links.new(keep, inst.inputs["Selection"])
    links.new(src.outputs[0], inst.inputs["Instance"])
    links.new(_math(nt, "ADD", index, 0.25), inst.inputs["Instance Index"])  # floats to ints round down
    links.new(attr("turn", "QUATERNION"), inst.inputs["Rotation"])
    links.new(attr("grow"), inst.inputs["Scale"])
    links.new(inst.outputs[0], gout.inputs[0])
    return nt


def _clear_layer(name):
    o = bpy.data.objects.get(name)
    if o is None:
        return
    md = o.modifiers.get("World Scatter")
    nt = md.node_group if md else None
    col = bpy.data.collections.get(o.get("bgmcp_set", ""))
    _drop(name)
    if nt is not None and nt.users == 0:
        bpy.data.node_groups.remove(nt)
    if col is not None:
        for c in list(col.objects):
            bpy.data.objects.remove(c)
        bpy.data.collections.remove(col)


def _memory():
    """Bytes of memory in this computer, or None where the system won't say."""
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (AttributeError, ValueError, OSError):
        return None


def _room_for(n, what, each):
    """Refuse before allocating, when the arrays alone would fill most of this computer's memory."""
    have = _memory()
    if have and n * each > have * MEMORY_SHARE:
        raise OpError(f"{n} {what} need about {n * each / 1e9:.1f} GB of the {have / 1e9:.1f} GB in this computer, so nothing was made; "
                      "ask for fewer, or cover a smaller area with center and radius")


DRAWS = ("face", "u", "v", "height", "clump", "variant", "size", "yaw", "lean", "lean far")


def op_scatter(args, oversample=6):
    """Every candidate point keeps its own random numbers, whatever happens to the others. So a changed rule
    takes away or adds the points it is about, and the rest stay as they are."""
    replace = _bool(args, "replace", False)
    name = _new_name(args, replace=replace)
    if len(name) > 50:
        raise OpError("name must be at most 50 characters")
    old = bpy.data.objects.get(name)
    if old is not None and old.get("bgmcp_scatter") is None:
        raise OpError(f"{name!r} is not a scatter layer, so replace will not remove it")
    names = args.get("objects")
    if not isinstance(names, list) or not 1 <= len(names) <= 32 or len(set(map(str, names))) != len(names):
        raise OpError("objects must list 1 to 32 different objects")
    sources = [_obj(_name({"objects": x}, "objects")) for x in names]
    if any(s.type not in ("MESH", "CURVE", "FONT", "SURFACE", "META") for s in sources):
        raise OpError("objects must be things with a surface (mesh, curve, text)")
    if old in sources:
        raise OpError("a layer cannot scatter itself")
    weights = args.get("weights", [1] * len(sources))
    if not isinstance(weights, list) or len(weights) != len(sources) or any(
            isinstance(w, bool) or not isinstance(w, (int, float)) or not 0 <= w <= 1e6 for w in weights) or sum(weights) <= 0:
        raise OpError("weights must give one number per object, not all zero")
    line, surface = _name(args, "along", False), _name(args, "surface", False)
    if (line is None) == (surface is None):
        raise OpError("give surface (to cover an area) or along (to follow a line), not both")
    seed = _int(args, "seed", 1, 0, 1_000_000)

    def draw(what, n):
        return np.random.default_rng([seed, DRAWS.index(what)]).random(n)
    s_lo, s_hi = _range2(args, "scale", [0.8, 1.2], 0.001, 1000)
    align = _num(args, "align", 0, 0, 1)
    tilt = _num(args, "tilt_deg", 0, 0, 80)
    sink = _num(args, "sink", 0, -1000, 1000)
    limit = _int(args, "max", 1_000_000, 1, MAX_INSTANCES)
    pixels = _num(args, "lod_pixels", 1.0, 0.05, 100)
    cull = _num(args, "cull_distance", 1e8, 0.1, 1e8)
    use_lods = _bool(args, "lods", True)
    cam_cull = _bool(args, "camera_cull", False)
    gap = _num(args, "min_distance", 0, 0, 10000)
    dropped = {}
    base = _obj(line or surface)
    area = None
    if line:
        for k in ("density", "count", "min_distance", "slope", "height", "clump", "mask"):
            if k in args:
                raise OpError(f"{k} works with surface, not with along")
        pos, face = _along(base, _num(args, "spacing", 20, 0.05, 10000), _num(args, "offset", 0, 0, 1000), _bool(args, "both_sides", False))
        nor = np.tile([0.0, 0, 1], (len(pos), 1))
        mask = None
    else:
        for k in ("spacing", "offset", "both_sides"):
            if k in args:
                raise OpError(f"{k} works with along, not with surface")
        want = _int(args, "count", 0, 1, MAX_INSTANCES) if "count" in args else None
        if want and want > limit:
            if "max" in args:
                raise OpError(f"count {want} is over max {limit}, so nothing was made; lower count or raise max")
            limit = want  # an exact count is its own permission
        density = _num(args, "density", 0, 1e-7, 10000) if "density" in args else None
        if density is None and want is None and not gap:
            raise OpError("give density (per square meter), count or min_distance")

        def how_many(total):
            if density is not None:
                n = density * total
            elif want:
                n = max(min(want * oversample, MAX_INSTANCES * (2 if oversample <= 6 else 4)), 1000, min(10 * total / (gap * gap), MAX_INSTANCES * 4) if gap else 0)
            else:
                n = 10 * total / (gap * gap)  # enough tries to pack to about 85% of the most that random placing can fit
            if n > MAX_INSTANCES * 4 or (density is not None and not gap and n > MAX_INSTANCES * 2):
                raise OpError(f"that is about {n:.3g} candidate points over {total:.4g} square meters; lower density, raise min_distance, "
                              "or scatter around the camera with center and radius")
            n = max(1, int(n))
            if density is not None and n > limit and not any(k in args for k in THINNING):
                raise OpError(f"density {density:g} over {total:.4g} square meters is {n} instances, over max {limit}, so nothing was made; "
                              f"raise max (up to {MAX_INSTANCES}) or lower the density")
            _room_for(n, "candidate points", BYTES_PER_SPACED_TRY if gap else BYTES_PER_TRY)
            return n
        if ("center" in args) != ("radius" in args):
            raise OpError("center and radius go together")
        patch = (_pair(args["center"], "center"), _num(args, "radius", 0, 0.1, 10000)) if "center" in args else None
        progress("placing points")
        if patch and base.get("bgmcp_terrain") is not None:
            pos, nor, mask, area = _patch_candidates(Terrain(base.name), patch, how_many, draw)
        else:
            pos, nor, mask, area = _candidates(base, how_many, draw)
        face = None

        def cut(label, ok):
            nonlocal alive
            was = int(alive.sum())
            alive &= ok
            dropped[label] = was - int(alive.sum())
        alive = np.ones(len(pos), bool)
        if patch:
            alive &= np.hypot(pos[:, 0] - patch[0][0], pos[:, 1] - patch[0][1]) <= patch[1]
        if "slope" in args:
            lo, hi = _range2(args, "slope", None, 0, 180)
            deg = np.degrees(np.arccos(np.clip(nor[:, 2], -1, 1)))
            cut("slope", (deg >= lo) & (deg <= hi))
        if "height" in args:
            lo, hi = _range2(args, "height", None, -1e4, 1e4)
            edge = _num(args, "height_blend", 0, 0, 2000)
            z = pos[:, 2] + (draw("height", len(pos)) - 0.5) * 2 * edge
            cut("height", (z >= lo) & (z <= hi))
        if "mask" in args:
            m = args["mask"]
            if not isinstance(m, dict) or set(m) - {"name", "min", "max"}:
                raise OpError("mask takes name, min and max")
            v = mask(_name(m, "name"))
            cut("mask", (v >= _num(m, "min", -1e9, -1e9, 1e9)) & (v <= _num(m, "max", 1e9, -1e9, 1e9)))
        if "clump" in args:
            c = args["clump"]
            if not isinstance(c, dict) or set(c) - {"size", "cover"}:
                raise OpError("clump takes size and cover")
            size, cover = _num(c, "size", 40, 0.05, 10000), _num(c, "cover", 0.5, 0.01, 1)
            v = _fbm(pos[:, 0] / size, pos[:, 1] / size, seed + 31, 4)
            level = np.quantile(v, 1 - cover) if len(v) else 0
            cut("clump", v + (draw("clump", len(v)) - 0.5) * 0.17 >= level)
        who = np.flatnonzero(alive)
        pos, nor = pos[who], nor[who]
    tries = len(alive) if surface else len(pos)
    if line:
        who = np.arange(tries)
    avoid, near = _dist_rules(args, "avoid", "distance"), _dist_rules(args, "near", "distance")
    ok = np.ones(len(pos), bool)
    for (tree, lo, hi), d in avoid:
        ok[ok] &= ~_within(tree, lo, hi, pos[ok, 0], pos[ok, 1], d)
    if avoid:
        dropped["avoid"] = int((~ok).sum())
    if near:
        was = int(ok.sum())
        hit = np.zeros(len(pos), bool)
        for (tree, lo, hi), d in near:
            hit |= _within(tree, lo, hi, pos[:, 0], pos[:, 1], d)
        ok &= hit
        dropped["near"] = was - int(ok.sum())
    keep = np.flatnonzero(ok)
    pos, nor, who = pos[keep], nor[keep], who[keep]
    if face is not None:
        face = face[keep]
    if gap and len(pos):
        keep = _spread(pos[:, 0], pos[:, 1], gap)
        dropped["min_distance"] = len(pos) - len(keep)
        pos, nor, who = pos[keep], nor[keep], who[keep]
    n = len(pos)
    if not line and want and n < want and not gap and oversample < 3000 and want * oversample * 2 < MAX_INSTANCES * 4:
        # Strict rules threw most tries away: go again with more, before calling it a shortage.
        return op_scatter(args, min(oversample * max(2.0, want / max(n, 0.05 * want) * 1.4), MAX_INSTANCES * 3.9 / want))
    if not n:
        raise OpError(f"no point passed the rules (dropped: {dropped}); loosen the one that dropped the most")
    short = None
    if not line and want:
        if n > want:
            pos, nor, who, n = pos[:want], nor[:want], who[:want], want  # they come in random order already
        elif n < want:
            short = f"only {n} of {want} fit the rules"
    if n > limit:
        raise OpError(f"{n} instances, over max {limit}, so nothing was made; raise max (up to {MAX_INSTANCES}) or " + ("raise spacing" if line else "lower the density"))

    mine = lambda what: draw(what, tries)[who]
    share = np.cumsum(np.array(weights, float) / sum(weights))
    variant = np.searchsorted(share, mine("variant") * share[-1], side="right")
    size = s_lo + (s_hi - s_lo) * mine("size")
    if face is not None:
        yaw = np.arctan2(face[:, 1], face[:, 0]) + math.radians(_num(args, "turn_deg", 0, -360, 360))
    else:
        yaw = mine("yaw") * math.tau if _bool(args, "random_turn", True) else np.zeros(n)
    turn = _quats(nor, yaw, align, tilt, (mine("lean"), mine("lean far")) if tilt else None)
    chains = [_lod_chain(s) if use_lods else [(s, 0.0)] for s in sources]
    levels = min(max(len(c) for c in chains), len(LOD_ATTRS) + 1)
    fp = _focal_pixels()
    # Each level takes over where its error, seen by the scene camera, is under lod_pixels.
    reach = np.full((len(sources), max(levels - 1, 1)), 1e9)
    for i, chain in enumerate(chains):
        grow = max(abs(s) for s in sources[i].matrix_world.to_scale())
        for k in range(1, min(levels, len(chain))):
            reach[i, k - 1] = chain[k][1] * grow * fp / pixels
        reach[i] = np.maximum.accumulate(reach[i])

    if old is not None:
        _clear_layer(name)
    col = bpy.data.collections.new(f"{name} Set")
    col.use_fake_user = False
    bpy.context.view_layer.update()
    for i, chain in enumerate(chains):
        s = sources[i]
        m = s.matrix_world.to_3x3()
        co, _t = _tri_mesh(s)
        lowest = float((co @ np.array(m).T)[:, 2].min()) if len(co) and _bool(args, "ground", True) else 0.0
        for k in range(levels):
            part = chain[min(k, len(chain) - 1)][0]
            c = part.copy()  # shares the mesh; a named copy keeps the order of instances fixed
            c.name = f"{name}.{i:02d}.{k}"
            c.animation_data_clear()
            c.parent = None
            c.hide_render = c.hide_viewport = False
            for key in ("bgmcp_lods",):
                c.pop(key, None)
            c.matrix_world = mathutils.Matrix.Translation((0, 0, -lowest)) @ m.to_4x4()
            col.objects.link(c)
    pos = pos.copy()
    pos[:, 2] -= sink * size
    me = bpy.data.meshes.new(name)
    me.vertices.add(n)
    me.vertices.foreach_set("co", pos.astype(np.float32).ravel())
    _attr(me, "variant", "INT", "POINT", variant.astype(np.int32))
    _attr(me, "grow", "FLOAT", "POINT", size.astype(np.float32))
    _attr(me, "turn", "QUATERNION", "POINT", turn.astype(np.float32))
    for k in range(levels - 1):
        _attr(me, LOD_ATTRS[k], "FLOAT", "POINT", (reach[variant, k] * size).astype(np.float32))
    me.update()
    o = bpy.data.objects.new(name, me)
    frustum = None
    if cam_cull:
        r = _scene().render
        w, h = r.resolution_x, r.resolution_y
        half = math.atan(math.hypot(w, h) * r.resolution_percentage / 200 / fp)
        frustum = (math.cos(min(half + math.radians(8), math.pi)), max(30.0, 2 * s_hi * max(max(s.dimensions) for s in sources)))
    tree = _layer_tree(name, col, levels, cull, frustum)
    md = o.modifiers.new("World Scatter", "NODES")
    md.node_group = tree
    o["bgmcp_scatter"] = {"levels": levels, "cull": cull, "camera_cull": list(frustum) if frustum else []}
    o["bgmcp_set"] = col.name
    _link(o)
    res = {"layer": o.name, "instances": n, "per_object": {s.name: int(c) for s, c in zip(sources, np.bincount(variant, minlength=len(sources)))},
           "dropped": dropped, "lod_levels": levels}
    if area is not None:
        res["area_m2"] = area
        res["per_m2"] = n / max(area, 1e-9)
    if short:
        res["warning"] = short
    if levels > 1:
        res["lod_switch_at_scale_1"] = {s.name: [float(d) for d in reach[i] if d < 1e8] for i, s in enumerate(sources)}
        if _scene().camera is None:
            res["note"] = "no scene camera yet, so distances assume a 50 mm lens; scatter again with replace after set_camera"
    return res


def _patch_candidates(t, patch, how_many, draw):
    """Points on the part of a terrain around a center: only that window of the grid is looked at."""
    (cx, cy), radius = patch
    xs, ys = t.axes()
    c0, c1 = max(int(np.searchsorted(xs, cx - radius)) - 1, 0), min(int(np.searchsorted(xs, cx + radius)) + 1, t.n)
    r0, r1 = max(int(np.searchsorted(ys, cy - radius)) - 1, 0), min(int(np.searchsorted(ys, cy + radius)) + 1, t.n)
    if c1 - c0 < 2 or r1 - r0 < 2:
        raise OpError("center and radius miss the terrain")
    i = np.arange(t.n * t.n).reshape(t.n, t.n)[r0:r1, c0:c1]
    me = bpy.data.meshes.new("bgmcp patch")
    try:
        gx, gy = np.meshgrid(xs[c0:c1], ys[r0:r1])
        k = np.arange(i.size).reshape(i.shape)
        quads = np.stack([k[:-1, :-1], k[:-1, 1:], k[1:, 1:], k[1:, :-1]], -1).reshape(-1, 4)
        me2 = _build_mesh("bgmcp patch", np.stack([gx, gy, t.h[r0:r1, c0:c1] + t.z0], -1).reshape(-1, 3), quads.ravel(), np.full(len(quads), 4))
        for a in ("slope", "flow", "wear", "sediment", "road"):
            _attr(me2, a, "FLOAT", "POINT", t.mask(a)[r0:r1, c0:c1])
        o = bpy.data.objects.new("bgmcp patch", me2)
        _link(o)
        try:
            bpy.context.view_layer.update()
            return _candidates(o, how_many, draw)
        finally:
            bpy.data.objects.remove(o)
            bpy.data.meshes.remove(me2)
    finally:
        bpy.data.meshes.remove(me)


def _layer(name):
    o = _obj(name)
    if o.get("bgmcp_scatter") is None:
        raise OpError(f"{name} is not a scatter layer")
    return o


def _layer_arrays(o):
    me = o.data
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    m = np.array(o.matrix_world)
    pos = co.reshape(-1, 3).astype(np.float64) @ m[:3, :3].T + m[:3, 3]
    variant = np.empty(n, dtype=np.int32)
    me.attributes["variant"].data.foreach_get("value", variant)
    turn = np.empty(n * 4, dtype=np.float32)
    me.attributes["turn"].data.foreach_get("value", turn)
    return pos, variant, _read(me, "grow"), turn.reshape(-1, 4)


def op_scatter_to_objects(args):
    o = _layer(_name(args, "layer"))
    limit = _int(args, "max", 2000, 1, 20000)
    lod = _int(args, "lod", 0, 0, 3)
    cname = _name(args, "collection", required=False) or f"{o.name} Objects"[:63]
    if bpy.data.collections.get(cname):
        raise OpError(f"a collection named {cname!r} exists")
    pos, variant, grow, turn = _layer_arrays(o)
    pick = np.arange(len(pos))
    if ("center" in args) != ("radius" in args):
        raise OpError("center and radius go together")
    if "center" in args:
        c, r = _pair(args["center"], "center"), _num(args, "radius", 0, 0.01, 10000)
        pick = np.flatnonzero(np.hypot(pos[:, 0] - c[0], pos[:, 1] - c[1]) <= r)
    if not len(pick):
        raise OpError("no instance there")
    if len(pick) > limit:
        raise OpError(f"{len(pick)} instances, over max {limit}; raise max (up to 20000) or give center and radius")
    levels = int(o["bgmcp_scatter"]["levels"])
    col = bpy.data.collections.new(cname)
    _scene().collection.children.link(col)
    for j, i in enumerate(pick.tolist()):
        src = bpy.data.objects[f"{o.name}.{variant[i]:02d}.{min(lod, levels - 1)}"]
        c = src.copy()
        c.name = f"{o.name[:50]} {j:05d}"
        c.matrix_world = mathutils.Matrix.LocRotScale(pos[i], mathutils.Quaternion(turn[i]), [float(grow[i])] * 3) @ src.matrix_basis
        col.objects.link(c)
    hide = _bool(args, "hide_layer", True)
    if hide and len(pick) == len(pos):
        _hide(o)
    return {"collection": col.name, "objects": len(pick), "meshes": len({c.data.name for c in col.objects}),
            "layer_hidden": hide and len(pick) == len(pos)}


def op_world_report(args):
    """Counts from the evaluated scene. Copies are multiplied, not walked one by one."""
    sc = _scene()
    cam = sc.camera
    bpy.context.view_layer.update()
    eye = np.array(cam.matrix_world.translation) if cam else None
    census = Census()
    layers, makers = [], []
    parts = {}
    total = shown = full = drawn = plain = sources = 0
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for o in sc.objects:
        if o.hide_render or made_by_parent(o):
            continue
        info = o.get("bgmcp_scatter")
        if info is None:
            c = census.object(o)
            if not c.pieces:
                continue
            sources += 1
            parts.update(c.parts)
            if c.sized:
                box = _corners(c.lo, c.hi) @ np.array(o.matrix_world)[:3, :3].T + np.array(o.matrix_world)[:3, 3]
                lo, hi = np.minimum(lo, box.min(0)), np.maximum(hi, box.max(0))
            if not c.copies:
                plain += c.tris
                continue
            own = c.own_tris
            plain += own
            makers.append({"object": o.name, "instances": c.copies, "nested_levels": c.depth, "distinct_meshes": len(c.parts) - (1 if own else 0),
                           "triangles_drawn": c.tris - own, "triangles_stored": sum(c.parts.values()) - own})
            total += c.copies
            shown += c.copies
            full += c.tris - own
            drawn += c.tris - own
            continue
        sources += 1
        levels = int(info["levels"])
        pos, variant, grow, _turn = _layer_arrays(o)
        d = np.linalg.norm(pos - eye, axis=1) if cam else np.zeros(len(pos))
        inputs = _layer_inputs(o)
        lod = np.zeros(len(pos), dtype=np.int64)
        for k in range(levels - 1):
            lod += d > _read(o.data, LOD_ATTRS[k]) * inputs["LOD Scale"]
        on = d < inputs["Cull Distance"]
        if len(info["camera_cull"]) and cam:
            cosine, near = info["camera_cull"]
            fwd = np.array(cam.matrix_world.to_3x3() @ mathutils.Vector((0, 0, -1)))
            on &= ((pos - eye) @ fwd > d * cosine) | (d < near)
        count = int(variant.max()) + 1
        tris, reach = np.zeros((count, levels), dtype=np.int64), np.zeros(count)
        for i in range(count):
            for k in range(levels):
                src = bpy.data.objects.get(f"{o.name}.{i:02d}.{k}")
                if src is None:
                    census.missing(o.name, "triangles", f"its object {o.name}.{i:02d}.{k} is gone")
                    continue
                c = census.object(src)
                parts.update(c.parts)
                tris[i, k] = c.tris
                if c.sized:
                    m = np.array(src.matrix_basis)
                    reach[i] = max(reach[i], np.linalg.norm(_corners(c.lo, c.hi) @ m[:3, :3].T + m[:3, 3], axis=1).max())
        # A ball around each copy, so the bounds hold whichever way it is turned.
        ball = (reach[variant] * grow)[:, None]
        lo, hi = np.minimum(lo, (pos - ball).min(0)), np.maximum(hi, (pos + ball).max(0))
        used = int(tris[variant[on], lod[on]].sum())
        whole = int(tris[variant, 0].sum())
        layers.append({"layer": o.name, "instances": len(pos), "drawn": int(on.sum()), "by_lod": np.bincount(lod[on], minlength=levels).tolist(),
                       "triangles_drawn": used, "triangles_without_lod": whole})
        made = _drawn_now(o)
        if made is not None and made != int(on.sum()):
            census.missing(o.name, "copies", f"Blender draws {made} now; the layer's own rules say {int(on.sum())}. Somebody may have changed its nodes")
        total += len(pos)
        shown += int(on.sum())
        full += whole
        drawn += used
    stored = sum(parts.values())
    res = {"layers": layers, "source_objects": sources, "instances": total, "instances_drawn": shown, "other_triangles": plain,
           "triangles_on_screen_side": plain + drawn, "triangles_without_lod": plain + full, "triangles_stored": stored}
    if makers:
        makers.sort(key=lambda r: -r["triangles_drawn"])
        res["other_instancers"] = makers[:LISTED]
        if len(makers) > LISTED:
            res["other_instancers_not_listed"] = len(makers) - LISTED
    res["complete"] = not census.unknown
    if census.unknown:
        # An unknown must not pass for a number in someone's cost estimate.
        what = " ".join(u["what"] for u in census.unknown)
        everything = "everything" in what or "render detail" in what
        doubt = [k for k in ("instances", "instances_drawn") if everything or "copies" in what]
        if everything or "triangles" in what or "copies" in what:
            doubt += ["other_triangles", "triangles_on_screen_side", "triangles_without_lod", "triangles_stored"]
        for k in doubt:
            res[f"{k}_counted"] = res[k]
            res[k] = None
        res["not_counted"] = census.unknown[:LISTED]
        if len(census.unknown) > LISTED:
            res["not_counted_more"] = len(census.unknown) - LISTED
        if doubt:
            res["how_to_read"] = "null means not known; the _counted number beside it holds only what could be measured"
    if np.isfinite(lo).all():
        res["bounds"] = [lo.tolist(), hi.tolist()]
        if cam and cam.type == "CAMERA":
            far = float(np.linalg.norm(_corners(lo, hi) - eye, axis=1).max())
            res["farthest_from_camera"] = far
            if far > cam.data.clip_end:
                res["warning"] = f"the camera stops drawing at {cam.data.clip_end:g} m (clip_end); the world reaches {far:.0f} m. Raise it with set_props on cameras/{cam.data.name}"
    if not cam and layers:
        res["note"] = "no scene camera, so everything counts as full detail"
    return res


def _corners(lo, hi):
    return np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])


def _drawn_now(o):
    """How many copies Blender itself makes for a layer right now, or None when it can't be asked."""
    try:
        made = o.evaluated_get(bpy.context.evaluated_depsgraph_get()).evaluated_geometry()  # owns the cloud
        cloud = made.instances_pointcloud()
    except (RuntimeError, TypeError, ValueError):
        return None
    return len(cloud.points) if cloud is not None else 0


def _layer_inputs(o):
    """Current values of the layer's modifier inputs."""
    md = o.modifiers["World Scatter"]
    out = {}
    for it in md.node_group.interface.items_tree:
        if it.item_type == "SOCKET" and it.in_out == "INPUT" and it.socket_type == "NodeSocketFloat":
            try:  # Blender 5.3 moved these from item access to properties.inputs
                out[it.name] = float(getattr(md.properties.inputs, it.identifier).value)
            except AttributeError:
                try:
                    out[it.name] = float(md[it.identifier])
                except (KeyError, TypeError):
                    out[it.name] = float(it.default_value)
    return out


OPS = {
    "terrain_new": op_terrain_new,
    "terrain_erode": op_terrain_erode,
    "terrain_shape": op_terrain_shape,
    "terrain_query": op_terrain_query,
    "terrain_heightmap": op_terrain_heightmap,
    "terrain_tiles": op_terrain_tiles,
    "road_new": op_road_new,
    "city_new": op_city_new,
    "prop_new": op_prop_new,
    "lod_make": op_lod_make,
    "scatter": op_scatter,
    "scatter_to_objects": op_scatter_to_objects,
    "world_report": op_world_report,
}
