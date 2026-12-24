"""Water you can look into: surfaces that know how deep the bed is, and a material that bends light at them.

Every surface point carries `depth` (metres to the bed of the finished land) and `flow` (metres a second), so a river
and the pond it runs into look the same where they meet. Pure maths but for clear_water, which builds the material."""
import math

import numpy as np

from . import editable_math as M
from . import fall_math as F

VERSION = 1
OVER = np.array([-1.0, -0.93, -0.84, -0.72, -0.55, -0.35, -0.12, 0.12, 0.35, 0.55, 0.72, 0.84, 0.93, 1.0])


def of(spec):
    """Which water a world has. One described before there was a choice keeps the first."""
    return (spec.get("water") or {}).get("look", 0)


def _skirt(w):
    """How far a stream's surface reaches under each bank."""
    return min(0.3, w["bank"] * 0.25)


def _beyond(q, x, y):
    """Distance to where another water's surface ends: negative on it."""
    if q["kind"] == "pond":
        dx, dy = x - q["at"][0], y - q["at"][1]
        if q.get("long"):
            dx, dy = M._round(q, dx, dy)
        return np.hypot(dx, dy) - M.pond_edge(q, np.arctan2(dy, dx)) * _skirted(q)
    return M.shore_of(q, x, y, 1e4)[0] - _skirt(q)


def _skirted(w):
    """How far a pond's surface reaches under its bank, as a share of its radius."""
    return 1 + 0.06 * min(1.0, 12 / w["radius"])


def _dress(out, spec, flow, rough=0.0):
    at = np.array(out["at"], float)
    co = out["co"].astype(float) + at
    bed = M.land(spec, co[:, 0], co[:, 1])["z"]
    out["depth"] = np.clip(co[:, 2] - bed, 0, None).astype(np.float32)
    out["flow"] = np.column_stack([flow, np.zeros(len(flow))]).astype(np.float32)
    out["foam"] = np.maximum(rough, F.white(M.waters(spec), *co.T)).astype(np.float32)
    out["mats"] = ["water.1"]
    return out


def _rapids(w, fall, xy):
    """How white a river is where it runs down steeply. It gathers over a few metres, thins out after, and lies in patches."""
    steep, keep = M.smooth(0.1, 0.4, fall), np.exp(-np.diff(w["s"], prepend=0.0) / (1.5 * w["half"]))
    for i in range(1, len(steep)):
        steep[i] += (steep[i - 1] - steep[i]) * keep[i]
    size = 0.7 * w["half"]
    patch = M.noise(np.repeat(w["s"], len(OVER)) / (2.5 * size), np.tile(OVER * w["half"], len(steep)) / size, w["key"] + 5).reshape(xy.shape[:2])
    return 0.55 * steep[:, None] * np.clip(0.9 + 0.8 * patch, 0.2, 1.4)


def _disc(soup, co, n, rings):
    """Faces for a middle point and rings of n points around it."""
    i = np.arange(n)
    soup.add(co, np.stack([0 * i, 1 + i, 1 + (i + 1) % n], -1))
    r, i = (v.ravel() for v in np.meshgrid(np.arange(rings - 1), i, indexing="ij"))
    q = (i + 1) % n
    soup.loops.append((1 + np.stack([r * n + i, (r + 1) * n + i, (r + 1) * n + q, r * n + q], -1)).ravel())
    soup.sizes.append(np.full(len(r), 4))
    soup.slot.append(np.zeros(len(r), int))
    soup.tint.append(np.ones((len(r), 3)))
    return soup


def _cut_off(w, spec):
    """Whether the edge of the ground runs through a pond."""
    a = np.arange(96) * math.tau / 96
    x, y = np.cos(a) * w["radius"] * w.get("long", 1), np.sin(a) * w["radius"]
    c, s = math.cos(w.get("turn", 0.0)), math.sin(w.get("turn", 0.0))
    x, y = w["at"][0] + x * c - y * s, w["at"][1] + x * s + y * c
    return bool((np.maximum(abs(x - spec["center"][0]), abs(y - spec["center"][1])) > spec["size"] / 2).any())


def _wide_pond(w, spec):
    """The surface of a pond too large for even points, or one that the edge of the ground cuts off: rings around the place that
    matters most (fine), a hand apart there and wider further out. The outer ring lies on the shore, or straight along the cut."""
    mid = np.array(w.get("fine") or w["at"], float)
    n = 560
    a = np.arange(n) * math.tau / n
    way = np.stack([np.cos(a), np.sin(a)], -1)
    lo, hi = (np.array([c + k * spec["size"] / 2 for c in spec["center"]]) for k in (-1, 1))
    with np.errstate(divide="ignore"):
        cut = np.where(way > 0, (hi - mid) / way, np.where(way < 0, (lo - mid) / way, np.inf)).min(1)
    if _beyond(w, *mid[:, None])[0] >= 0 or cut.min() <= 0:
        mid = np.array(w["at"], float)
        cut = np.where(way > 0, (hi - mid) / np.where(way > 0, way, 1), np.where(way < 0, (lo - mid) / np.where(way < 0, way, 1), np.inf)).min(1)
    step = 0.25
    far = np.arange(1, int(2.5 * w["radius"] * max(w.get("long", 1), 1) / step) + 2) * step
    off = _beyond(w, *(mid + way[:, None] * far[None, :, None]).reshape(-1, 2).T).reshape(n, -1)
    k = np.argmax(off >= 0, 1)
    a0, a1 = far[k] - step, far[k].copy()
    for _ in range(24):
        half = (a0 + a1) / 2
        out = _beyond(w, *(mid + way * half[:, None]).T) >= 0
        a0, a1 = np.where(out, a0, half), np.where(out, half, a1)
    edge = np.minimum(a1, cut)
    rings, r, gap = [], 0.0, 0.16
    while r < edge.max():
        gap = 0.16 if r < 14 else min(gap * 1.045, 1.2)
        r += gap
        rings.append(r)
    rings = np.array(rings)
    inner = int((rings <= 14).sum()) if rings[-1] > 17.5 else len(rings)
    core = np.minimum(rings[inner - 1], 0.8 * edge) if inner < len(rings) else edge  # every ray changes its spacing at the same ring
    reach = core * (rings[:inner] / rings[inner - 1])[:, None]
    if inner < len(rings):
        reach = np.vstack([reach, core + (edge - core) * ((rings[inner:] - rings[inner - 1]) / (rings[-1] - rings[inner - 1]))[:, None]])
    at = np.array([*w["at"], w["level"][0]])
    xy = mid - at[:2] + way[None] * reach[..., None]
    co = np.vstack([[[*(mid - at[:2]), 0]], np.concatenate([xy, np.zeros((*reach.shape, 1))], -1).reshape(-1, 3)])
    return co, n, len(rings)


def pond(w, spec, soup):
    far = w["radius"] * w.get("long", 1)
    if w.get("fine") or _cut_off(w, spec):
        co, n, rings = _wide_pond(w, spec)
        return _dress(_disc(soup, co, n, rings).done(True, (*w["at"], w["level"][0])), spec, np.zeros((len(co), 2)))
    n = max(96, min(480, int(math.tau * max(far, w["radius"]) / 0.25)))
    rings = np.concatenate([np.linspace(0, 0.88, max(6, min(64, int(far / 0.25))))[1:], [0.91, 0.94, 0.97, 1.0, 1.03, 1.06]])
    a = np.arange(n) * math.tau / n
    edge = M.pond_edge(w, a)
    x, y = np.outer(rings, np.cos(a) * edge), np.outer(rings, np.sin(a) * edge)
    if w.get("long"):
        c, d = math.cos(w["turn"]), math.sin(w["turn"])
        x, y = x * w["long"] * c - y * d, x * w["long"] * d + y * c
    co = np.vstack([[[0, 0, 0]], np.stack([x, y, 0 * x], -1).reshape(-1, 3)])
    _disc(soup, co, n, len(rings))
    return _dress(soup.done(True, (*w["at"], w["level"][0])), spec, np.zeros((len(co), 2)))


def stream(w, spec, soup, seen, still):
    """A river's surface. still: the waters it runs through or into, where it stops exactly at the edge of theirs."""
    line, at, m = w["line"], w["s"], len(OVER)
    d = np.gradient(line, axis=0)
    d /= np.maximum(np.hypot(*d.T), 1e-9)[:, None]
    side = np.stack([-d[:, 1], d[:, 0]], -1)
    half = w.get("halves", w["half"]) * (1 + w["ragged"] * M.noise(at / max(w["half"] * 4, 1), np.full(len(at), 0.5), w["key"]))
    reach = half + _skirt(w)
    for f in w.get("falls", ()):  # at the lip nothing may hang over beside the falling water
        cell = spec["size"] / (spec["resolution"] - 1)
        reach = np.where(at < f["s"] + 0.01, half - 0.03 * half + (reach - 0.97 * half) * M.smooth(1.5 * cell, 4 * cell, f["s"] - at), reach)
    xy = line[:, None] + side[:, None] * (OVER[None] * reach[:, None])[..., None]
    z = np.repeat(w["level"][:, None], m, 1)
    drop = np.clip(-np.diff(w["level"]), 0, None)
    steps = [int(np.searchsorted(at, f["s"] - 1e-6)) for f in w.get("falls", ())]
    drop[steps] = 0  # falling water is a part of its own
    drop = drop / np.maximum(np.diff(at), 1e-9)
    fall = np.clip((np.append(drop, drop[-1]) + np.append(drop[0], drop)) / 2, 0, 1)
    pace = (0.25 + 1.6 * np.sqrt(fall))[:, None] * np.clip(1.15 - OVER[None] ** 2, 0.15, 1)  # slower at the banks
    where = np.arange(z.size).reshape(z.shape)
    for q in still:
        off = _beyond(q, xy[..., 0].ravel(), xy[..., 1].ravel()).reshape(z.shape)
        new = xy.copy()
        for c in range(m):
            wet = off[:, c] < 0
            cuts = np.flatnonzero(wet[:-1] != wet[1:])
            for k in cuts:  # the first point on the other water moves back onto its edge
                t = off[k, c] / (off[k, c] - off[k + 1, c])
                inner = k + 1 if wet[k + 1] else k
                new[inner, c] = xy[k, c] + (xy[k + 1, c] - xy[k, c]) * t
                z[inner, c] = q["level"][0] if q["kind"] == "pond" else w["level"][inner]
            run = np.flatnonzero(wet)
            if len(run):  # every point further in is that same edge point, and its faces go
                edges = [k + 1 if wet[k + 1] else k for k in cuts]
                for i in run:
                    if i not in edges:
                        near = min(edges, key=lambda e: abs(e - i), default=i)
                        where[i, c] = where[near, c]
        xy = new
        pace = pace * M.smooth(0, 1.5, np.clip(off, 0, None))
    pieces = np.arange(len(line) - 1)
    if seen is not None:
        pieces = pieces[seen[:-1] | seen[1:]]
    pieces = np.setdiff1d(pieces, steps)
    r, i = (v.ravel() for v in np.meshgrid(pieces, np.arange(m - 1), indexing="ij"))
    f = where.ravel()[np.stack([(r + 1) * m + i + 1, r * m + i + 1, r * m + i, (r + 1) * m + i], -1)]
    if still:
        mid = xy.reshape(-1, 2)[f].mean(1)
        f = f[np.min([_beyond(q, *mid.T) for q in still], 0) > 1e-4]
    faces = [p for p in (list(dict.fromkeys(q)) for q in f.tolist()) if len(p) > 2]
    co = np.concatenate([xy, z[..., None]], -1).reshape(-1, 3)
    used, back = np.unique(np.concatenate(faces), return_inverse=True) if faces else (np.arange(m), np.zeros(0, int))  # none: all of it lies under a lake
    sizes = np.array([len(p) for p in faces], int)
    soup.co.append(co[used])
    soup.loops.append(back)
    soup.sizes.append(sizes)
    soup.slot.append(np.zeros(len(sizes), int))
    soup.tint.append(np.ones((len(sizes), 3)))
    out = _dress(soup.done(True), spec, (d[:, None] * pace[..., None]).reshape(-1, 2)[used], _rapids(w, fall, xy).ravel()[used])
    out["run"] = np.repeat(at, m)[used].astype(np.float32)
    return out


def falling(f, spec, soup):
    """The water of a fall: two thin sheets, one a little in front of the other. Attributes: run, seconds it has been falling; across."""
    at = np.array([*f["at"], f["lip"]])
    base, run, across = 0, [], []
    for sheet in (0, 1):
        co, time, over = F.curtain(f, spec, sheet)
        rows, many = time.shape
        i, j = (v.ravel() for v in np.meshgrid(np.arange(rows - 1), np.arange(many - 1), indexing="ij"))
        soup.co.append(co.reshape(-1, 3) - at)
        soup.loops.append((base + np.stack([i * many + j, (i + 1) * many + j, (i + 1) * many + j + 1, i * many + j + 1], -1)).ravel())
        soup.sizes.append(np.full(len(i), 4))
        soup.slot.append(np.zeros(len(i), int))
        soup.tint.append(np.ones((len(i), 3)))
        base += co.size // 3
        run.append(time.ravel())
        across.append(np.tile(over * f["half"] + 91.7 * sheet, rows))
    out = soup.done(True, [round(float(v), 4) for v in at])
    out["run"], out["across"], out["mats"] = np.concatenate(run).astype(np.float32), np.concatenate(across).astype(np.float32), ["fall.1"]
    return out


def mist(f, soup):
    """A cloud over the pool: a round shape filled with fog that thins to nothing at its edge."""
    high = 0.75 * f["height"] + 0.4
    size = np.array([1.1 * f["pool"] + 0.35 * f["height"], 1.25 * f["half"] + 0.35 * f["height"], high]) * (0.6 + 0.8 * f["mist"])
    u, v = np.linspace(0, math.pi, 9)[1:-1], np.arange(16) * math.tau / 16
    ring = np.stack([np.outer(np.sin(u), np.cos(v)), np.outer(np.sin(u), np.sin(v)), np.outer(np.cos(u), 0 * v + 1)], -1).reshape(-1, 3)
    co = np.vstack([[[0, 0, 1]], ring, [[0, 0, -1]]]) * size
    c, s = f["way"]
    co[:, :2] = np.column_stack([co[:, 0] * c - co[:, 1] * s, co[:, 0] * s + co[:, 1] * c])
    i = np.arange(16)
    q = (i + 1) % 16
    soup.add(co, np.concatenate([np.stack([0 * i, 1 + i, 1 + q], -1), np.stack([0 * i + len(co) - 1, len(co) - 17 + q, len(co) - 17 + i], -1)]))
    r, i = (k.ravel() for k in np.meshgrid(np.arange(6), i, indexing="ij"))
    q = (i + 1) % 16
    soup.loops.append((1 + np.stack([r * 16 + i, (r + 1) * 16 + i, (r + 1) * 16 + q, r * 16 + q], -1)).ravel())
    soup.sizes.append(np.full(len(r), 4))
    soup.slot.append(np.zeros(len(r), int))
    soup.tint.append(np.ones((len(r), 3)))
    out = soup.done(True, [round(float(v), 4) for v in (*(f["land"] + f["way"] * 0.2 * f["pool"]), f["low"] + 0.45 * high)])
    out["mats"] = ["mist.1"]
    return out


class _Net:
    """Short names for building a material: nodes, sums and labelled numbers an artist can find."""

    def __init__(self, m):
        from . import ops_worlds as W
        self.W, (self.nt, spare) = W, W._nodes(m)
        self.out = next(n for n in self.nt.nodes if n.type == "OUTPUT_MATERIAL")
        self.nt.nodes.remove(spare)

    def node(self, kind, inputs=None, label=None, **props):
        n = self.W._node(self.nt, kind, inputs, **props)
        if label:
            n.label = n.name = label
        return n

    def math(self, op, a, b=None, c=None):
        return self.W._math(self.nt, op, a, b, c)

    def knob(self, label, value):
        n = self.node("ShaderNodeValue", label=label)
        n.outputs[0].default_value = value
        return n.outputs[0]

    def attr(self, name):
        return self.node("ShaderNodeAttribute", attribute_name=name).outputs["Fac"]

    def seconds(self, label):
        frame = self.node("ShaderNodeValue", label="Frame")
        frame.outputs[0].driver_add("default_value").driver.expression = "frame"
        return self.math("MULTIPLY", frame.outputs[0], self.knob(label, 1 / 24))


def white_water(m):
    """Falling water: clear and whole at the lip, torn into white strands as it speeds up. The strands really fall: each point knows how long it has been in the air."""
    n = _Net(m)
    run, across = n.attr("run"), n.attr("across")
    left = n.math("SUBTRACT", run, n.seconds("Falling speed"))  # when this water went over the lip
    place = n.node("ShaderNodeCombineXYZ", {0: n.math("MULTIPLY", across, 5.0), 1: n.math("MULTIPLY", left, 4.0), 2: 0.0}).outputs[0]
    fine = n.node("ShaderNodeCombineXYZ", {0: n.math("MULTIPLY", across, 22.0), 1: n.math("MULTIPLY", left, 11.0), 2: 3.0}).outputs[0]
    big = n.node("ShaderNodeTexNoise", {"Vector": place, "Scale": 1.0, "Detail": 3.0}).outputs[0]
    small = n.node("ShaderNodeTexNoise", {"Vector": fine, "Scale": 1.0, "Detail": 2.0}).outputs[0]
    strands = n.math("ADD", n.math("MULTIPLY", big, 0.65), n.math("MULTIPLY", small, 0.35))
    torn = n.math("MINIMUM", n.math("MULTIPLY", run, n.knob("How soon it turns white", 2.6)), 1.0)
    white = n.node("ShaderNodeMapRange", {0: n.math("ADD", strands, n.math("MULTIPLY", torn, 0.22)), 1: 0.5, 2: 0.72, 3: 0.0, 4: 1.0}, interpolation_type="SMOOTHSTEP").outputs[0]
    bump = n.node("ShaderNodeBump", {"Height": strands, "Strength": 0.5, "Distance": 0.08}).outputs[0]
    foam = n.node("ShaderNodeMixShader", {0: 0.45, 1: n.node("ShaderNodeBsdfDiffuse", {"Color": (0.82, 0.88, 0.9, 1), "Normal": bump}, label="Colour of the white water").outputs[0],
                                          2: n.node("ShaderNodeBsdfTranslucent", {"Color": (0.82, 0.88, 0.9, 1)}).outputs[0]}).outputs[0]
    gloss = n.node("ShaderNodeBsdfAnisotropic", {"Color": (1, 1, 1, 1), "Roughness": 0.08, "Normal": bump}).outputs[0]
    clear = n.node("ShaderNodeMixShader", {0: n.node("ShaderNodeFresnel", {"IOR": 1.333, "Normal": bump}).outputs[0], 1: n.node("ShaderNodeBsdfTransparent", {"Color": (0.86, 0.94, 0.95, 1)}).outputs[0], 2: gloss}).outputs[0]
    n.nt.links.new(n.node("ShaderNodeMixShader", {0: n.math("MULTIPLY", white, 0.92), 1: clear, 2: foam}).outputs[0], n.out.inputs["Surface"])


def mist_look(m):
    """Spray hanging in the air, thickest low in the middle and drifting."""
    n = _Net(m)
    at = n.node("ShaderNodeTexCoord").outputs["Generated"]
    off = n.node("ShaderNodeVectorMath", {0: at, 1: (0.5, 0.5, 0.4)}, operation="SUBTRACT").outputs[0]
    far = n.math("MULTIPLY", n.node("ShaderNodeVectorMath", {0: off}, operation="LENGTH").outputs["Value"], 2.0)
    body = n.math("POWER", n.math("MAXIMUM", n.math("SUBTRACT", 1.0, n.math("MULTIPLY", far, far)), 0.0), 2.0)
    time = n.seconds("Drift speed")
    drift = n.node("ShaderNodeVectorMath", {0: n.node("ShaderNodeNewGeometry").outputs["Position"], 1: n.node("ShaderNodeCombineXYZ", {2: n.math("MULTIPLY", time, -0.35)}).outputs[0]}, operation="ADD").outputs[0]
    puffs = n.node("ShaderNodeTexNoise", {"Vector": drift, "W": n.math("MULTIPLY", time, 0.15), "Scale": 1.1, "Detail": 3.0}, noise_dimensions="4D").outputs[0]
    puffs = n.math("MAXIMUM", n.math("MULTIPLY", n.math("SUBTRACT", puffs, 0.3), 2.5), 0.0)
    dense = n.math("MULTIPLY", n.math("MULTIPLY", body, puffs), n.knob("Thickness of the mist", 0.35))
    n.nt.links.new(n.node("ShaderNodeVolumeScatter", {"Color": (0.96, 0.98, 1, 1), "Density": dense, "Anisotropy": 0.35}).outputs[0], n.out.inputs["Volume"])


def clear_water(m):
    """Bends light by its index of refraction, takes colour with depth, reflects more at a low angle, and its ripples move with the flow."""
    from . import ops_worlds as W
    nt, spare = W._nodes(m)
    out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
    nt.nodes.remove(spare)

    def node(kind, inputs=None, label=None, **props):
        n = W._node(nt, kind, inputs, **props)
        if label:
            n.label = n.name = label
        return n

    def math_(op, a, b=None, c=None):
        return W._math(nt, op, a, b, c)

    def knob(label, value):
        n = node("ShaderNodeValue", label=label)
        n.outputs[0].default_value = value
        return n.outputs[0]
    ior, waves, clear, murk = knob("Refraction index", 1.333), knob("Ripple height", 0.35), knob("Colour with depth", 1.0), knob("Murk", 0.22)
    frame = node("ShaderNodeValue", label="Frame")
    frame.outputs[0].driver_add("default_value").driver.expression = "frame"
    time = math_("MULTIPLY", frame.outputs[0], knob("Ripple speed", 1 / 24))
    geo = node("ShaderNodeNewGeometry")
    flow = node("ShaderNodeAttribute", attribute_name="flow").outputs["Vector"]
    # Ripples ride the current in two turns that take over from each other, so the pattern never stretches.
    heights, rides = [], []
    for turn in (0.0, 0.5):
        phase = math_("FRACT", math_("ADD", math_("MULTIPLY", time, 0.4), turn))
        back = node("ShaderNodeVectorMath", {0: flow, "Scale": math_("MULTIPLY", math_("SUBTRACT", phase, 0.5), -2.5)}, operation="SCALE").outputs[0]
        at = node("ShaderNodeVectorMath", {0: node("ShaderNodeVectorMath", {0: geo.outputs["Position"], 1: back}, operation="ADD").outputs[0], 1: (turn * 37, 0, 0)}, operation="ADD").outputs[0]
        ripple = node("ShaderNodeTexNoise", {"Vector": at, "W": math_("MULTIPLY", time, 0.25), "Scale": 2.2, "Detail": 3.0, "Distortion": 0.6}, noise_dimensions="4D").outputs[0]
        weight = math_("SUBTRACT", 1.0, math_("ABSOLUTE", math_("SUBTRACT", math_("MULTIPLY", phase, 2.0), 1.0)))
        heights.append((ripple, weight))
        rides.append((at, weight))
    height = math_("ADD", *(math_("MULTIPLY", h, w) for h, w in heights))
    nor = node("ShaderNodeBump", {"Height": height, "Strength": waves, "Distance": 0.05}).outputs[0]
    # The way light goes down to the bed and up to the eye through the water, by Snell's law.
    cos_in = math_("ABSOLUTE", node("ShaderNodeVectorMath", {0: geo.outputs["Incoming"], 1: geo.outputs["True Normal"]}, operation="DOT_PRODUCT").outputs["Value"])
    sin_sq = math_("DIVIDE", math_("SUBTRACT", 1.0, math_("MULTIPLY", cos_in, cos_in)), math_("MULTIPLY", ior, ior))
    slant = math_("DIVIDE", 1.0, math_("SQRT", math_("MAXIMUM", math_("SUBTRACT", 1.0, sin_sq), 0.05)))
    way = math_("MULTIPLY", node("ShaderNodeAttribute", attribute_name="depth").outputs["Fac"], math_("ADD", slant, 1.0))
    dim = [math_("EXPONENT", math_("MULTIPLY", math_("MULTIPLY", way, clear), -k)) for k in (0.36, 0.075, 0.10)]
    colour = node("ShaderNodeCombineColor", dict(enumerate(dim))).outputs[0]
    cloud = math_("SUBTRACT", 1.0, math_("EXPONENT", math_("MULTIPLY", math_("MULTIPLY", way, murk), -1.0)))
    bent = node("ShaderNodeBsdfRefraction", {"Color": colour, "Roughness": 0.0, "IOR": ior, "Normal": nor}).outputs[0]
    silt = node("ShaderNodeBsdfDiffuse", {"Color": (0.022, 0.062, 0.05, 1)}, label="Colour of the murk").outputs[0]
    under = node("ShaderNodeMixShader", {0: cloud, 1: bent, 2: silt}).outputs[0]
    mirror = node("ShaderNodeBsdfAnisotropic", {"Color": (1, 1, 1, 1), "Roughness": 0.03, "Normal": nor}).outputs[0]
    seen = node("ShaderNodeMixShader", {0: node("ShaderNodeFresnel", {"IOR": ior, "Normal": nor}).outputs[0], 1: under, 2: mirror}).outputs[0]
    # Foam rides the same two turns of the current; it is thick where the water is churned and breaks into flecks further on.
    flecks = math_("ADD", *(math_("MULTIPLY", node("ShaderNodeTexNoise", {"Vector": at, "W": math_("MULTIPLY", time, 0.4), "Scale": 5.5, "Detail": 5.0, "Roughness": 0.65, "Distortion": 0.8}, noise_dimensions="4D").outputs[0], w) for at, w in rides))
    churn = math_("MULTIPLY", node("ShaderNodeAttribute", attribute_name="foam").outputs["Fac"], knob("Foam", 1.0))
    white = node("ShaderNodeMapRange", {0: math_("ADD", flecks, math_("MULTIPLY", churn, 0.5)), 1: 0.66, 2: 0.9, 3: 0.0, 4: 1.0}, interpolation_type="SMOOTHSTEP").outputs[0]
    white = math_("MULTIPLY", white, math_("MINIMUM", math_("MULTIPLY", churn, 6.0), 1.0))
    suds = node("ShaderNodeBsdfDiffuse", {"Color": (0.8, 0.86, 0.88, 1), "Normal": node("ShaderNodeBump", {"Height": flecks, "Strength": 0.7, "Distance": 0.06}).outputs[0]}, label="Colour of the foam").outputs[0]
    seen = node("ShaderNodeMixShader", {0: white, 1: seen, 2: suds}).outputs[0]
    # Sun and sky reach the bed straight through the surface: bent light would need far more samples than a picture has.
    path = node("ShaderNodeLightPath")
    straight = node("ShaderNodeBsdfTransparent", {"Color": colour}).outputs[0]
    through = math_("MAXIMUM", path.outputs["Is Shadow Ray"], path.outputs["Is Diffuse Ray"])
    nt.links.new(node("ShaderNodeMixShader", {0: through, 1: seen, 2: straight}).outputs[0], out.inputs["Surface"])
    for k in ("use_raytrace_refraction", "use_transparent_shadow"):
        if hasattr(m, k):
            setattr(m, k, True)
