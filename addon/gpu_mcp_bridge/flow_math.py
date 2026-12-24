"""How water runs over a grid of heights: which way each cell drains, how much
land lies above it, and where hollows fill. Used by the terrain tools and by
editable worlds. Plain functions of their input; nothing here touches Blender."""

import heapq
import math

import numpy as np

# D8 neighbours: row step, column step, distance in cells.
D8 = [(-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
      (-1, -1, math.sqrt(2)), (-1, 1, math.sqrt(2)), (1, -1, math.sqrt(2)), (1, 1, math.sqrt(2))]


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
