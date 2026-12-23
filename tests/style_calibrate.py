"""Is the look ruler any good? Measures it, and prints the scales style_math.py uses.

    blender -b --factory-startup --python-exit-code 1 -P tests/style_calibrate.py

Renders nine looks of three unrelated scenes and asks:
- which scale makes a gap of 1 the typical gap between two looks of one scene
  (must agree with SCALE in style_math.py within 15%),
- given a picture of one scene, does the ruler find the same look among pictures of the
  other two scenes (chance: 1 in 9),
- does a picture score the same small and large.
"""
# proof: in-blender
import itertools
import os
import statistics
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import style_scenes as scenes  # noqa: E402
import bpy  # noqa: E402
import numpy as np  # noqa: E402
from gpu_mcp_bridge import ops, ops_style as st, style_data as sd, style_math as sm  # noqa: E402

ops.WORKSPACE = tempfile.mkdtemp()
path = os.path.join(ops.WORKSPACE, "p.png")
prints, big = {}, {}
for scene in scenes.NAMES:
    scenes.build(scene)
    sc = bpy.context.scene
    for look, seed in itertools.product(sd.LOOKS, (1,)):
        v = sd.build(look=look)
        st._apply(sc, v, seed)
        prints[scene, look] = sm.fingerprint(st._shoot(sc, path, st._size_for(sc, v), 8, seed))
        if scene == "desk":
            big[look] = sm.fingerprint(st._shoot(sc, path, (864, 576), 8, seed))

pairs = [(prints[s, a], prints[s, b]) for s in scenes.NAMES for a, b in itertools.combinations(sd.LOOKS, 2)]
scale = {k: round(statistics.median(float(np.linalg.norm(a[k] - b[k])) for a, b in pairs), 3) for k in sm.PARTS}
print("measured SCALE =", scale)
ready = all(abs(scale[k] / sm.SCALE[k] - 1) < 0.15 for k in sm.PARTS)
if not ready:
    sm.SCALE.update(scale)

gap = lambda a, b: sm.total(sm.gaps(a, b))  # noqa: E731
hits = tries = 0
for (s, look), fp in prints.items():
    others = [(gap(fp, p), k) for (s2, k), p in prints.items() if s2 != s]
    best = min(others)[1]
    hits, tries = hits + (best == look), tries + 1
    if best != look:
        print(f"  {s} {look} looks more like {best}")
same = [gap(prints[a, k], prints[b, k]) for k in sd.LOOKS for a, b in itertools.combinations(scenes.NAMES, 2)]
size = [100 * sm.closeness(gap(prints["desk", k], big[k])) for k in sd.LOOKS]
print(f"found the same look in another scene: {hits} of {tries} (chance {tries / len(sd.LOOKS):.0f})")
print(f"same look, other scene: {100 * sm.closeness(statistics.median(same)):.0f}% close; other look, same scene: "
      f"{100 * sm.closeness(statistics.median(gap(a, b) for a, b in pairs)):.0f}%")
print("small against large picture:", {k: round(x) for k, x in zip(sd.LOOKS, size)})
assert ready, "SCALE in style_math.py is out of date: paste the measured one"
assert hits >= 0.75 * tries, (hits, tries)
assert min(size) >= 75, size
print("STYLE CALIBRATION PASS")
