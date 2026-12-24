"""Water you can look into: surfaces that know how deep the bed is, and a material that bends light at them.

Every surface point carries `depth` (metres to the bed of the finished land) and `flow` (metres a second), so a river
and the pond it runs into look the same where they meet. Pure maths but for clear_water, which builds the material."""
import math

import numpy as np

from . import editable_math as M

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
        return np.hypot(dx, dy) - _rim(q, np.arctan2(dy, dx)) * 1.06
    return M.shore_of(q, x, y, 1e4)[0] - _skirt(q)


def _rim(w, a):
    return w["radius"] * (1 + w["ragged"] * 0.6 * M.noise(np.cos(a) * 1.7 + 40, np.sin(a) * 1.7 + 40, w["key"]))


def _dress(out, spec, flow):
    at = np.array(out["at"], float)
    co = out["co"].astype(float) + at
    bed = M.land(spec, co[:, 0], co[:, 1])["z"]
    out["depth"] = np.clip(co[:, 2] - bed, 0, None).astype(np.float32)
    out["flow"] = np.column_stack([flow, np.zeros(len(flow))]).astype(np.float32)
    out["mats"] = ["water.1"]
    return out


def pond(w, spec, soup):
    far = w["radius"] * w.get("long", 1)
    n = max(96, min(480, int(math.tau * max(far, w["radius"]) / 0.25)))
    rings = np.concatenate([np.linspace(0, 0.88, max(6, min(64, int(far / 0.25))))[1:], [0.91, 0.94, 0.97, 1.0, 1.03, 1.06]])
    a = np.arange(n) * math.tau / n
    edge = _rim(w, a)
    x, y = np.outer(rings, np.cos(a) * edge), np.outer(rings, np.sin(a) * edge)
    if w.get("long"):
        c, d = math.cos(w["turn"]), math.sin(w["turn"])
        x, y = x * w["long"] * c - y * d, x * w["long"] * d + y * c
    co = np.vstack([[[0, 0, 0]], np.stack([x, y, 0 * x], -1).reshape(-1, 3)])
    i = np.arange(n)
    soup.add(co, np.stack([0 * i, 1 + i, 1 + (i + 1) % n], -1))
    r, i = (v.ravel() for v in np.meshgrid(np.arange(len(rings) - 1), i, indexing="ij"))
    q = (i + 1) % n
    soup.loops.append((1 + np.stack([r * n + i, (r + 1) * n + i, (r + 1) * n + q, r * n + q], -1)).ravel())
    soup.sizes.append(np.full(len(r), 4))
    soup.slot.append(np.zeros(len(r), int))
    soup.tint.append(np.ones((len(r), 3)))
    return _dress(soup.done(True, (*w["at"], w["level"][0])), spec, np.zeros((len(co), 2)))


def stream(w, spec, soup, seen, still):
    """A river's surface. still: the waters it runs through or into, where it stops exactly at the edge of theirs."""
    line, at, m = w["line"], w["s"], len(OVER)
    d = np.gradient(line, axis=0)
    d /= np.maximum(np.hypot(*d.T), 1e-9)[:, None]
    side = np.stack([-d[:, 1], d[:, 0]], -1)
    half = w.get("halves", w["half"]) * (1 + w["ragged"] * M.noise(at / max(w["half"] * 4, 1), np.full(len(at), 0.5), w["key"]))
    reach = half + _skirt(w)
    xy = line[:, None] + side[:, None] * (OVER[None] * reach[:, None])[..., None]
    z = np.repeat(w["level"][:, None], m, 1)
    fall = np.clip(-np.gradient(w["level"], at), 0, 1)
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
    out = _dress(soup.done(True), spec, (d[:, None] * pace[..., None]).reshape(-1, 2)[used])
    out["run"] = np.repeat(at, m)[used].astype(np.float32)
    return out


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
    heights = []
    for turn in (0.0, 0.5):
        phase = math_("FRACT", math_("ADD", math_("MULTIPLY", time, 0.4), turn))
        back = node("ShaderNodeVectorMath", {0: flow, "Scale": math_("MULTIPLY", math_("SUBTRACT", phase, 0.5), -2.5)}, operation="SCALE").outputs[0]
        at = node("ShaderNodeVectorMath", {0: node("ShaderNodeVectorMath", {0: geo.outputs["Position"], 1: back}, operation="ADD").outputs[0], 1: (turn * 37, 0, 0)}, operation="ADD").outputs[0]
        ripple = node("ShaderNodeTexNoise", {"Vector": at, "W": math_("MULTIPLY", time, 0.25), "Scale": 2.2, "Detail": 3.0, "Distortion": 0.6}, noise_dimensions="4D").outputs[0]
        heights.append((ripple, math_("SUBTRACT", 1.0, math_("ABSOLUTE", math_("SUBTRACT", math_("MULTIPLY", phase, 2.0), 1.0)))))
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
    # Sun and sky reach the bed straight through the surface: bent light would need far more samples than a picture has.
    path = node("ShaderNodeLightPath")
    straight = node("ShaderNodeBsdfTransparent", {"Color": colour}).outputs[0]
    through = math_("MAXIMUM", path.outputs["Is Shadow Ray"], path.outputs["Is Diffuse Ray"])
    nt.links.new(node("ShaderNodeMixShader", {0: through, 1: seen, 2: straight}).outputs[0], out.inputs["Surface"])
    for k in ("use_raytrace_refraction", "use_transparent_shadow"):
        if hasattr(m, k):
            setattr(m, k, True)
