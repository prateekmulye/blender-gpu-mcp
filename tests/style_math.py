"""The look ruler, the search and the recipe rules, without rendering anything.

    blender -b --factory-startup --python-exit-code 1 -P tests/style_math.py
or  python3 tests/style_math.py     (any Python with numpy)
"""
# proof: in-blender
import importlib.util
import os
import sys

import numpy as np

here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "addon", "gpu_mcp_bridge")


def load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(here, name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


sm, sd = load("style_math"), load("style_data")
rng = np.random.default_rng(3)
h, w = 240, 360
y, x = np.mgrid[0:h, 0:w]


def scene(sky, ground, line=0, horizon=0.55):
    """A flat landscape with three balls, rows bottom up."""
    img = np.where((y / h > horizon)[..., None], np.array(sky), np.array(ground)).astype(float)
    for i, (cx, cy) in enumerate(((60, 90), (180, 70), (290, 100))):
        d = np.hypot(x - cx, y - cy)
        img[d < 40] = np.array(ground) * (0.5 + 0.2 * i)
        if line:
            img[np.abs(d - 40) < line] = 0.05
    return img


day = scene((.55, .7, .9), (.4, .55, .3))
fp = sm.fingerprint
near = lambda a, b: sm.report(fp(a), fp(b))  # noqa: E731

# Lab against published values (sRGB red and mid grey, D65).
assert np.allclose(sm.lab([1, 0, 0]), [53.24, 80.09, 67.20], atol=0.05), sm.lab([1, 0, 0])
assert np.allclose(sm.lab([.5, .5, .5]), [53.39, 0, 0], atol=0.05)

# Same picture 100, and the same whatever its size.
assert near(day, day)["closeness"] == 100 and near(day, day)["differences"] == []
big = np.repeat(np.repeat(day, 3, 0), 3, 1)
assert near(big, day)["closeness"] > 97, near(big, day)
a, b = fp(day), fp(scene((.2, .2, .3), (.5, .2, .2), 2))
assert sm.gaps(a, b) == sm.gaps(b, a)
assert np.isclose(np.linalg.norm(sm.residual(a, b)), sm.total(sm.gaps(a, b)))

# Each part answers to its own kind of change, and says so in words.
says = lambda r: " ".join(r["differences"])  # noqa: E731
r = near(np.clip(day + 0.12, 0, 1), day)
assert "Too bright" in says(r) and r["parts"]["line"] > r["parts"]["tone"], r
r = near(scene((.55, .7, .9), (.4, .55, .3), 2), day)
assert "Too many thin dark lines" in says(r) and r["parts"]["line"] < 70 and r["parts"]["backdrop"] > 95, r
r = near(np.clip(day + rng.normal(0, .06, day.shape), 0, 1), day)
assert "Too much fine detail" in says(r) and r["parts"]["backdrop"] > 85, r
r = near(day * [1.1, 1, .7], day)
assert "too yellow" in says(r) and r["parts"]["color"] < 70, r
r = near(scene((.9, .5, .4), (.4, .55, .3)), day)
assert "Backdrop" in says(r) and min(r["parts"], key=r["parts"].get) in ("backdrop", "color"), r

# The backdrop is the sky, not the grass along the bottom edge, also when things cover most of the top edge.
sky = (.9, .5, .4)
back = sm.backdrop(scene(sky, (.3, .5, .2)))
assert np.allclose(back["top"], sky, atol=.02) and np.allclose(back["bottom"], sky, atol=.05), back
busy = scene(sky, (.3, .5, .2))
for i in range(6):   # six different trunks up to the top edge, two thirds of its width
    busy[100:, 20 + 58 * i:58 + 58 * i] = np.array([.1, .3, .1]) + .12 * i
back = sm.backdrop(busy)
assert np.allclose(back["top"], sky, atol=.06), back
fade = np.stack([np.interp(y / h, [0, 1], [lo, hi]) for lo, hi in ((.9, .1), (.8, .2), (.6, .5))], -1)
back = sm.backdrop(fade)   # a smooth gradient is followed all the way down
assert np.allclose(back["top"], (.1, .2, .5), atol=.06) and np.allclose(back["bottom"], (.9, .8, .6), atol=.06), back

p = sm.palette(day, 4)
assert p == sm.palette(day, 4) and abs(sum(c["share"] for c in p) - 1) < 0.01
assert min(np.abs(np.array(c["color"]) - [.55, .7, .9]).max() for c in p) < 0.03, p

# Held poses, also for something small and dim.
def clip(hold, size=8, level=.3):
    out = []
    for f in range(24):
        img = np.full((48, 64, 3), .2)
        at = 4 + 2 * (f // hold)
        img[20:20 + size, at:at + size] = level
        out.append(img)
    return out


for hold in (1, 2, 3, 4):
    assert sm.held_frames(clip(hold))[0] == hold, hold
assert sm.held_frames(clip(2, 6, .23))[0] == 2
assert sm.held_frames(clip(100))[0] is None

# The search finds a known answer in a curved, coupled problem, also at the edge of the range, and repeats itself.
goal = np.array([.2, .8, .5, 1.0, .35, .6])
mix = rng.normal(size=(30, 6))


def problem():
    log = []

    def ask(v):
        log.append(v.copy())
        return (mix @ (np.sin(1.4 * v) - np.sin(1.4 * goal)) + .3 * (mix[:, ::-1] @ (v * v - goal * goal))) / 6
    return ask, log


ask, log = problem()
v, res, why = sm.search(ask, np.full(6, .5), .01, lambda: 80 - len(log))
assert why == "target" and np.linalg.norm(ask(v)) <= .01 and len(log) < 40, (why, len(log), v)
ask2, log2 = problem()
sm.search(ask2, np.full(6, .5), .01, lambda: 80 - len(log2))
assert all((a == b).all() for a, b in zip(log, log2)), "two searches must take the same steps"
ask, log = problem()
_, _, why = sm.search(lambda v: ask(v) if len(log) < 5 else None, np.full(6, .5), .01, lambda: 5 - len(log))
assert why == "limit" and len(log) == 5, (why, len(log))
stuck = lambda v: np.array([1.0, .3 * (v[0] - .4)])  # noqa: E731
v, res, why = sm.search(stuck, [.9], .01, lambda: 50)
assert why == "no better setting nearby" and abs(v[0] - .4) < .15, (why, v)

# Recipes: closed list of settings, limits, order, exact round trip.
for look in sd.LOOKS:
    v = sd.build(look=look)
    assert set(v) == set(sd.SETTINGS) and sd.flatten(sd.nest(v)) == v and sd.prompt(v)
    assert sd.build(base=v) == v and sd.digest(v, 1) != sd.digest(v, 2)
for word in sd.WORDS:
    assert any(sd.differences(sd.build(look=k), sd.build(look=k, words=[word])) for k in sd.LOOKS), word
for bad in ({"nope": 1}, {"cel.steps": 2.5}, {"cel.steps": -1}, {"line.width": float("nan")}, {"line.width": True}, {"background.top": [1, 2]}, {"grade.view": "x"}, {"material.palette": "red"}):
    try:
        sd.build(changes=bad)
    except sd.RecipeError:
        continue
    raise SystemExit(f"{bad} should be refused")
print("STYLE MATH PASS")
