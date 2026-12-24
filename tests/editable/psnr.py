"""How alike two pictures are: blender -b -P tests/editable/psnr.py -- A.png B.png OUT.json"""
import json
import sys

import bpy
import numpy as np

one, two, out = sys.argv[sys.argv.index("--") + 1:]


def pixels(p):
    im = bpy.data.images.load(p)
    a = np.empty(len(im.pixels), np.float32)
    im.pixels.foreach_get(a)
    return a


with open(out, "w") as f:
    json.dump({"psnr": round(float(-10 * np.log10(max(np.mean((pixels(one) - pixels(two)) ** 2), 1e-12))), 1)}, f)
