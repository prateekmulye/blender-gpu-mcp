"""Faces as fixed operations: facial controls on any mesh, keyed expressions
and blinks, and lip sync from a voice recording.

face_setup makes named shape keys from a few landmarks, or finds the ones a
character already has (ARKit, VRM, Oculus and Ready Player Me names). The
other tools speak one small vocabulary (CONTROLS) and drive whichever keys are
there. Speech analysis is our own numpy code (motion_math.speech): local, no
model, no network. Same rules as ops.py: bounded arguments, no eval or exec.
"""

import json
import math
import os
import re

import bpy
import mathutils
import numpy as np

from . import motion_math as mm
from .ops import OpError, _choice, _int, _name, _num, _obj, _path, _scene, _vec, progress
from .ops_anim import _armature
from .ops_motion import _curve, _new_action

FACE_KEY = "bgmcp_face"
AUDIO = (".wav", ".flac", ".ogg", ".mp3")
MAX_SECONDS = 600
CONTROLS = ("jaw_open", "mouth_wide", "mouth_narrow", "lips_press", "lip_bite", "teeth", "smile", "frown",
            "blink.L", "blink.R", "eye_wide.L", "eye_wide.R", "brow_up", "brow_down", "brow_sad", "cheek_puff",
            "look_left", "look_right", "look_up", "look_down")
# Each control in the words other face standards use: every listed key moves together.
KNOWN = {
    "jaw_open": (("jawopen",), ("mouthopen",), ("visemeaa",), ("a",), ("aa",), ("mtha",)),
    "mouth_wide": (("mouthstretchleft", "mouthstretchright"), ("visemee",), ("visemeih",), ("i",), ("ih",), ("mthi",)),
    "mouth_narrow": (("mouthpucker",), ("visemeou",), ("visemeu",), ("u",), ("ou",), ("mthu",)),
    "lips_press": (("mouthpressleft", "mouthpressright"), ("mouthclose",), ("visemepp",)),
    "lip_bite": (("mouthrolllower",), ("visemeff",)),
    "teeth": (("mouthshrugupper",), ("visemess",)),
    "smile": (("mouthsmileleft", "mouthsmileright"), ("mouthsmile",), ("smile",), ("happy",), ("joy",)),
    "frown": (("mouthfrownleft", "mouthfrownright"), ("frown",), ("sad",), ("sorrow",)),
    "blink.L": (("eyeblinkleft",), ("blinkleft",), ("blinkl",), ("eyesclosed",), ("blink",)),
    "blink.R": (("eyeblinkright",), ("blinkright",), ("blinkr",), ("eyesclosed",), ("blink",)),
    "eye_wide.L": (("eyewideleft",),), "eye_wide.R": (("eyewideright",),),
    "brow_up": (("browinnerup", "browouterupleft", "browouterupright"), ("browup",)),
    "brow_down": (("browdownleft", "browdownright"), ("browdown",), ("angry",)),
    "brow_sad": (("browinnerup",),), "cheek_puff": (("cheekpuff",),),
    # left and right are the character's own
    "look_left": (("eyelookoutleft", "eyelookinright"), ("lookleft",)), "look_right": (("eyelookinleft", "eyelookoutright"), ("lookright",)),
    "look_up": (("eyelookupleft", "eyelookupright"), ("lookup",)), "look_down": (("eyelookdownleft", "eyelookdownright"), ("lookdown",)),
}
# How each mouth shape is built from the controls at full strength.
SHAPES = {
    "sil": {}, "PP": {"lips_press": 1.0}, "FF": {"lip_bite": 1.0, "jaw_open": 0.08},
    "SS": {"teeth": 0.8, "mouth_wide": 0.35, "jaw_open": 0.08},
    "aa": {"jaw_open": 1.0}, "E": {"jaw_open": 0.5, "mouth_wide": 0.5}, "I": {"jaw_open": 0.22, "mouth_wide": 0.9},
    "O": {"jaw_open": 0.6, "mouth_narrow": 0.6}, "U": {"jaw_open": 0.2, "mouth_narrow": 1.0},
}
EXPRESSIONS = {
    "neutral": {}, "happy": {"smile": 0.85, "brow_up": 0.2}, "sad": {"frown": 0.7, "brow_sad": 0.8},
    "angry": {"brow_down": 0.9, "lips_press": 0.35, "frown": 0.3},
    "surprised": {"brow_up": 0.95, "eye_wide.L": 0.8, "eye_wide.R": 0.8, "jaw_open": 0.45},
    "afraid": {"brow_sad": 0.7, "brow_up": 0.4, "eye_wide.L": 0.7, "eye_wide.R": 0.7, "mouth_wide": 0.4},
    "disgusted": {"brow_down": 0.5, "frown": 0.5, "teeth": 0.5}, "thinking": {"brow_down": 0.35, "mouth_narrow": 0.35},
}


def _face(name):
    o = _obj(name)
    if o.type != "MESH":
        raise OpError(f"{name} is not a mesh")
    return o


def _plain(s):
    return re.sub(r"[^a-z]", "", s.rsplit(".", 1)[-1].lower() if s.lower().startswith(("fcl", "blendshape")) else s.lower())


def _find(o):
    """Which shape keys answer to each control on this mesh."""
    sk = o.data.shape_keys
    if sk is None:
        return {}
    try:
        saved = json.loads(sk.get(FACE_KEY, "{}"))
    except (TypeError, ValueError):
        saved = {}
    have = {}
    for kb in list(sk.key_blocks)[1:]:
        have.setdefault(_plain(kb.name), kb.name)
        have.setdefault(re.sub(r"^(fclmth|fcleye|fclbrw|vrc|v)", "", _plain(kb.name)), kb.name)
    out = {}
    for c in CONTROLS:
        if c in saved and all(n in sk.key_blocks for n in saved[c]):
            out[c] = saved[c]
        elif c in sk.key_blocks:
            out[c] = [c]
        else:
            for option in KNOWN[c]:
                if all(w in have for w in option):
                    out[c] = [have[w] for w in option]
                    break
    return out


def op_face_setup(args):
    o = _face(_name(args, "object"))
    mapping = args.get("map")
    if mapping is not None:
        sk = o.data.shape_keys
        if sk is None:
            raise OpError(f"{o.name} has no shape keys to map; give landmarks to make some")
        if not isinstance(mapping, dict) or not mapping or set(mapping) - set(CONTROLS):
            raise OpError(f"map takes {', '.join(CONTROLS)}")
        for c, names in mapping.items():
            if not isinstance(names, list) or not 1 <= len(names) <= 8 or any(n not in sk.key_blocks for n in names):
                raise OpError(f"map.{c} must list 1 to 8 shape keys that {o.name} has")
        try:
            saved = json.loads(sk.get(FACE_KEY, "{}"))
        except (TypeError, ValueError):
            saved = {}
        sk[FACE_KEY] = json.dumps({**saved, **mapping})
    made = []
    marks = args.get("landmarks")
    if marks is not None:
        made = _sculpt(o, marks, _num(args, "strength", 1.0, 0.1, 3.0))
    found = _find(o)
    return {"object": o.name, "made": made, "controls": found, "missing": [c for c in CONTROLS if c not in found],
            "lip_sync_ready": "jaw_open" in found, "expressions": sorted(EXPRESSIONS)}


def _sculpt(o, marks, strength):
    """Shape keys from landmarks: soft pushes measured in mouth and eye widths."""
    if not isinstance(marks, dict) or set(marks) - {"mouth", "mouth_width", "eye_left", "eye_right", "eye_width", "chin"} \
            or "mouth" not in marks or "mouth_width" not in marks:
        raise OpError("landmarks needs mouth and mouth_width; eye_left, eye_right, eye_width and chin are optional")
    mouth = np.array(_vec(marks, "mouth", None))
    width = _num(marks, "mouth_width", None, 1e-4, 100)
    eyes = {s: np.array(_vec(marks, k, None)) for s, k in (("L", "eye_left"), ("R", "eye_right")) if k in marks}
    if len(eyes) == 1:
        raise OpError("give both eye_left and eye_right, or neither")
    eye_w = _num(marks, "eye_width", width * 0.6, 1e-4, 100)
    chin = np.array(_vec(marks, "chin", None)) if "chin" in marks else mouth - np.array([0, 0, width * 0.85])
    if chin[2] >= mouth[2]:
        raise OpError("chin must be below the mouth")
    sk = o.data.shape_keys
    wanted = [c for c in CONTROLS if not c.startswith("look_") and (eyes or c.split(".")[0] not in ("blink", "eye_wide", "brow_up", "brow_down", "brow_sad"))]
    clash = [c for c in wanted if sk is not None and c in sk.key_blocks]
    if clash:
        raise OpError(f"{o.name} already has a shape key {clash[0]!r}")
    mw = np.array(o.matrix_world)
    base = np.empty(3 * len(o.data.vertices))
    (sk.reference_key.data if sk else o.data.vertices).foreach_get("co", base)
    base = base.reshape(-1, 3)
    p = base @ mw[:3, :3].T + mw[:3, 3]
    if eyes:  # the face looks at right angles to the line between the eyes
        side = eyes["L"] - eyes["R"]
        side[2] = 0
        if np.linalg.norm(side) < 1e-5:
            raise OpError("eye_left and eye_right are at the same place")
        side = mm.unit(side)
    else:
        side = np.array([1.0, 0, 0])
    front = np.cross(side, mm.UP)
    q = lambda at: np.stack([(p - at) @ side, (p - at) @ front, (p - at) @ mm.UP], -1)
    soft = lambda d: mm.smooth(1 - d)
    m, w, hw = q(mouth), width, width / 2
    near = int(((np.abs(m[:, 0]) < hw * 1.2) & (np.abs(m[:, 1]) < w) & (np.abs(m[:, 2]) < w * 0.5)).sum())
    if near < 12:
        raise OpError(f"only {near} vertices are near the mouth; check the landmarks (world coordinates) or subdivide the face")
    push = {}
    facing = soft(np.maximum(np.abs(m[:, 1]) / (1.6 * w) - 0.2, 0))  # leave the back of the head alone
    across = np.clip(1 - (m[:, 0] / (hw * 1.15)) ** 2, 0, 1)
    drop = float(mouth[2] - chin[2])
    lower = np.where(m[:, 2] < 0, 1.0, 0.0)
    # jaw: the lower lip, chin and jaw swing down and a little back; the lips part between the corners
    down = np.clip(-m[:, 2] / drop, 0, 1)
    reach = soft(np.maximum(-m[:, 2] / drop - 1.1, 0) / 0.8) * soft(np.maximum(np.abs(m[:, 0]) / (1.25 * w) - 0.25, 0))
    jaw = lower * facing * reach * np.maximum(np.sqrt(across), mm.smooth(down * 1.6))
    upper = (1 - lower) * facing * across * soft(m[:, 2] / (0.45 * w))
    push["jaw_open"] = np.stack([0 * jaw, -0.12 * w * jaw, -0.55 * w * jaw + 0.05 * w * upper], -1)
    ring = soft(np.sqrt((m[:, 0] / (1.05 * w)) ** 2 + (m[:, 2] / (0.55 * w)) ** 2)) * facing
    corner = lambda s: soft(np.sqrt(((m[:, 0] - s * hw) / (0.6 * w)) ** 2 + (m[:, 2] / (0.55 * w)) ** 2)) * facing
    cl, cr = corner(1), corner(-1)
    out = cl - cr
    push["mouth_wide"] = np.stack([0.2 * w * out, -0.05 * w * (cl + cr), 0 * out], -1)
    squeeze = np.clip(m[:, 0] / hw, -1, 1)
    push["mouth_narrow"] = np.stack([-0.24 * w * squeeze * ring, 0.17 * w * ring * across, 0 * ring], -1)
    lips = np.clip(1 - np.abs(m[:, 2]) / (0.3 * w), 0, 1) * across * facing
    sign = np.sign(m[:, 2])
    push["lips_press"] = np.stack([0 * lips, -0.05 * w * lips, -0.45 * m[:, 2] * lips], -1)
    push["lip_bite"] = np.stack([0 * lips, -0.09 * w * lips * lower, 0.05 * w * lips * np.where(sign < 0, 1, 0.6)], -1)
    push["teeth"] = np.stack([0 * lips, 0.02 * w * lips, 0.09 * w * lips * sign], -1)
    lift = soft(np.maximum(m[:, 2], 0) / (1.1 * w))
    push["smile"] = np.stack([0.14 * w * out, -0.05 * w * (cl + cr), 0.2 * w * (cl + cr) * lift], -1)
    push["frown"] = np.stack([0.03 * w * out, 0 * out, -0.18 * w * (cl + cr)], -1)
    cheek = sum(soft(np.sqrt(((m[:, 0] - s * 0.95 * w) / (0.75 * w)) ** 2 + ((m[:, 2] - 0.15 * w) / (0.75 * w)) ** 2)) for s in (1, -1)) * facing
    push["cheek_puff"] = np.stack([0.1 * w * np.sign(m[:, 0]) * cheek, 0.1 * w * cheek, 0 * cheek], -1)
    if eyes:
        brow_at = {}
        for s, at in eyes.items():
            e, ew = q(at), eye_w
            face = soft(np.maximum(np.abs(e[:, 1]) / (1.4 * ew) - 0.3, 0))
            lens = np.sqrt(np.clip(1 - (e[:, 0] / (0.62 * ew)) ** 2, 0, 1))
            top = np.clip(1 - np.abs(e[:, 2] / (0.62 * ew)), 0, 1) * lens * face
            # lids travel toward one line a little below the middle of the eye
            to_line = -(e[:, 2] + 0.12 * ew)
            push[f"blink.{s}"] = np.stack([0 * top, 0.06 * ew * top, 0.92 * to_line * mm.smooth(np.minimum(top * 2, 1))], -1)
            push[f"eye_wide.{s}"] = np.stack([0 * top, 0 * top, 0.16 * ew * top * np.sign(e[:, 2])], -1)
            brow_at[s] = soft(np.sqrt((e[:, 0] / (1.0 * ew)) ** 2 + ((e[:, 2] - 0.85 * ew) / (0.6 * ew)) ** 2)) * face, e
        both = sum(b for b, _ in brow_at.values())
        inner = {s: np.clip(0.5 - e[:, 0] / ew * (1 if s == "L" else -1), 0, 1) for s, (_, e) in brow_at.items()}
        zero = 0 * both
        push["brow_up"] = np.stack([zero, zero, 0.32 * eye_w * both], -1)
        push["brow_down"] = np.stack([zero, 0.04 * eye_w * both, -0.26 * eye_w * sum(b * (0.4 + 0.6 * inner[s]) for s, (b, _) in brow_at.items())], -1)
        push["brow_sad"] = np.stack([zero, zero, 0.34 * eye_w * sum(b * (inner[s] * 1.5 - 0.35) for s, (b, _) in brow_at.items())], -1)
    still = [c for c in wanted if not (np.linalg.norm(push[c], axis=-1) > 1e-6 * w).any()]
    if still:
        raise OpError(f"no vertices would move for {still[0]}; check the landmarks (world coordinates)")
    if sk is None:
        o.shape_key_add(name="Basis", from_mix=False)
    axes = np.stack([side, front, mm.UP])
    back = np.linalg.inv(mw[:3, :3])
    for c in wanted:
        kb = o.shape_key_add(name=c, from_mix=False)
        kb.data.foreach_set("co", (base + strength * push[c] @ axes @ back.T).ravel())
        kb.value = 0
    o.data.update()
    return wanted


# ------------------------------------------------------------- a head that is ready to act

def _head_size(h, build):
    return 0.937 * h, 0.047 * h * build ** 0.5, 0.057 * h * build ** 0.5, 0.068 * h


def _skull(h, build, a, z):
    """A point on the head at height z, a radians round from the front."""
    cz, rx, ry, rz = _head_size(h, build)
    mz, ez, ex = 0.898 * h, 0.941 * h, 0.0185 * h
    t = np.clip((z - cz) / rz, -1, 1)
    r = math.sqrt(max(1 - t * t, 0)) ** (0.8 if t < 0 else 0.95)
    x, y = rx * r * math.sin(a), -ry * r * math.cos(a)
    if t < 0:
        x *= 1 - 0.16 * t * t
    g = lambda px, pz, sx, sz: math.exp(-((x - px) / sx) ** 2 - ((z - pz) / sz) ** 2) if y < 0 else 0.0
    y -= 0.016 * h * g(0, 0.921 * h, 0.0065 * h, 0.009 * h) + 0.006 * h * g(0, 0.934 * h, 0.005 * h, 0.012 * h)  # nose
    y += 0.006 * h * sum(g(s * ex, ez, 0.013 * h, 0.011 * h) for s in (1, -1))  # eye sockets
    y -= 0.0035 * h * g(0, mz, 0.017 * h, 0.006 * h) + 0.005 * h * g(0, 0.878 * h, 0.013 * h, 0.009 * h)  # lips and chin
    return np.array([x, y, z])


def eye_centers(h, build):
    """Where the eyeballs of build_head turn, in armature space."""
    x, z = 0.0185 * h, 0.941 * h
    y = float(_skull(h, build, math.asin(min(x / _head_size(h, build)[1], 0.99)), z)[1]) + 0.55 * 0.0108 * h
    return {"L": np.array([x, y, z]), "R": np.array([-x, y, z])}


def build_head(name, h, build, skin):
    """A stylized head for biped_new, in armature space, with lips that part over
    a real mouth, eyeballs with lids, brows, and every control already made."""
    cz, rx, ry, rz = _head_size(h, build)
    mz, mw, my = 0.898 * h, 0.036 * h, 0.0
    ez, ex, er = 0.941 * h, 0.0185 * h, 0.0108 * h
    skull = lambda a, z: _skull(h, build, a, z)
    balls = {}
    verts, faces, mats = [], [], []

    def add(vs, fs, mat):
        k = len(verts)
        verts.extend(vs)
        faces.extend(tuple(k + i for i in f) for f in fs)
        mats.extend([mat] * len(fs))
        return k

    around = 96
    ang = [2 * math.pi * j / around for j in range(around)]
    heights = sorted({round(cz + rz * math.sin(math.pi * (i / 44 - 0.5)), 6) for i in range(1, 44)}
                     | {round(mz + k * 0.0011 * h, 6) for k in range(-6, 7) if k})
    low = [z for z in heights if z < mz]
    high = [z for z in heights if z > mz]
    front = [j for j in range(around) if ang[j] < 1.2 or ang[j] > 2 * math.pi - 1.2]
    lips = [j for j in front if abs(skull(ang[j], mz)[0]) < mw / 2]
    my = float(skull(0, mz)[1])
    grid = [[skull(a, z) for a in ang] for z in low + [mz - 1e-4 * h, mz + 1e-4 * h] + high]
    seam = len(low)
    ids = lambda r, j: r * around + j % around
    quads = []
    for r in range(len(grid) - 1):
        for j in range(around):
            if r == seam and (j in lips or (j + 1) % around in lips):
                continue  # the mouth opening
            quads.append((ids(r, j), ids(r, j + 1), ids(r + 1, j + 1), ids(r + 1, j)))
    flat = [v for row in grid for v in row] + [np.array([0, 0, cz - rz]), np.array([0, 0, cz + rz])]
    n = len(flat)
    quads += [(n - 2, ids(0, j + 1), ids(0, j)) for j in range(around)]
    quads += [(n - 1, ids(len(grid) - 1, j), ids(len(grid) - 1, j + 1)) for j in range(around)]
    add(flat, quads, 0)
    # inside of the mouth: a pocket hung from both lips
    order = sorted(lips, key=lambda j: skull(ang[j], mz)[0])
    order = [(order[0] - 1) % around] + order + [(order[-1] + 1) % around]
    k = len(order)
    rims = [[grid[row][j] for j in order] for row in (seam, seam + 1)]
    backs = [[v * [0.8, 1, 1] + [0, 0.013 * h, 0] for v in rim] for rim in rims]
    strip = lambda a, b: [(a + i, a + i + 1, b + i + 1, b + i) for i in range(k - 1)]
    add(rims[0] + backs[0] + backs[1] + rims[1], strip(0, k) + strip(k, 2 * k) + strip(2 * k, 3 * k), 3)
    lid, brow = {}, {}
    for s, sx in (("L", 1), ("R", -1)):
        at = eye_centers(h, build)[s]
        ball, fs, iris = [], [], []
        for i in range(17):  # rings around the line of sight
            t = math.pi * i / 16
            for j in range(24):
                u = 2 * math.pi * j / 24
                ball.append(at + er * np.array([math.sin(t) * math.cos(u), -math.cos(t), math.sin(t) * math.sin(u)]))
        for i in range(16):
            for j in range(24):
                f = (i * 24 + j, i * 24 + (j + 1) % 24, (i + 1) * 24 + (j + 1) % 24, (i + 1) * 24 + j)
                (iris if i < 3 else fs).append(f)
        k = add(ball, fs, 1)
        balls[s] = range(k, k + len(ball))
        faces.extend(tuple(k + i for i in f) for f in iris)
        mats.extend([2] * len(iris))

        def shell(top, edge):
            return [at + 1.1 * er * np.array([math.sin(b), -math.cos(b) * math.cos(e), math.cos(b) * math.sin(e)])
                    for v in range(9) for e in [math.radians(top + (edge - top) * v / 8)]
                    for b in [math.radians(-84 + 168 * c / 16) for c in range(17)]]
        sheet = [(v * 17 + c, v * 17 + c + 1, v * 17 + c + 18, v * 17 + c + 17) for v in range(8) for c in range(16)]
        k = add(shell(150, 34), sheet, 0)
        lid[s] = (k, shell(150, -30), shell(150, 58))
        add(shell(-150, -36), [f[::-1] for f in sheet], 0)
        strip, rows = [], 9
        for i in range(rows):
            x = sx * (0.006 + 0.0225 * i / (rows - 1)) * h
            z = ez + (0.0185 + 0.0035 * math.sin(math.pi * i / (rows - 1))) * h
            y = float(skull(math.asin(min(abs(x) / rx, 0.99)), z)[1])
            thick = (0.0024 - 0.0012 * i / (rows - 1)) * h
            strip += [np.array([x, y - 0.0025 * h, z + thick]), np.array([x, y - 0.0025 * h, z - thick]),
                      np.array([x, y + 0.003 * h, z - thick]), np.array([x, y + 0.003 * h, z + thick])]
        fs = [(4 * i + a, 4 * i + (a + 1) % 4, 4 * i + 4 + (a + 1) % 4, 4 * i + 4 + a) for i in range(rows - 1) for a in range(4)]
        brow[s] = (add(strip, fs + [(3, 2, 1, 0), tuple(4 * rows - 4 + a for a in range(4))], 4), rows)
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(map(float, v)) for v in verts], [], faces)
    for label, color in ((None, None), ("Eye", (0.9, 0.9, 0.88, 1)), ("Iris", (0.03, 0.06, 0.1, 1)), ("Mouth", (0.12, 0.012, 0.015, 1)),
                         ("Brow", (0.05, 0.03, 0.02, 1))):
        me.materials.append(skin if label is None else paint(f"{name}{label}", color))
    me.polygons.foreach_set("material_index", mats)
    me.shade_smooth()
    me.update()
    o = bpy.data.objects.new(name, me)
    _scene().collection.objects.link(o)
    bpy.context.view_layer.update()
    _sculpt(o, {"mouth": [0, my, mz], "mouth_width": mw, "chin": [0, my, 0.869 * h]}, 1.0)
    base = np.array(verts, float)

    def key(label, moves):
        co = base.copy()
        for k, new in moves:
            co[k:k + len(new)] = new
        kb = o.shape_key_add(name=label, from_mix=False)
        kb.data.foreach_set("co", co.ravel())
        kb.value = 0
    for s in "LR":
        key(f"blink.{s}", [(lid[s][0], lid[s][1])])
        key(f"eye_wide.{s}", [(lid[s][0], lid[s][2])])
    # brows: how far each end moves, inner then outer, in thousandths of body height
    for label, inner, outer in (("brow_up", 7, 6), ("brow_down", -6, -1.5), ("brow_sad", 6.5, -3)):
        moves = []
        for s in "LR":
            k, rows = brow[s]
            rise = np.repeat(np.linspace(inner, outer, rows), 4)[:, None] * h / 1000
            moves.append((k, base[k:k + 4 * rows] + rise * mm.UP))
        key(label, moves)
    return o, balls


def paint(name, color, rough=0.6):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.diffuse_color = color
    node = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    node.inputs["Base Color"].default_value = color
    node.inputs["Roughness"].default_value = rough
    return m


# ------------------------------------------------------------- keys

def _key_bag(o, action):
    sk = o.data.shape_keys
    ad = sk.animation_data or sk.animation_data_create()
    if ad.action is None:
        act, slot, bag = _new_action(action or f"{o.name[:50]}Face", "KEY", sk.name)
        ad.action, ad.action_slot = act, slot
        return act, bag
    from bpy_extras import anim_utils
    return ad.action, anim_utils.action_ensure_channelbag_for_slot(ad.action, ad.action_slot)


def _put(o, tracks, frames, action, over=None):
    """Write value curves for controls. Keys already on those shape keys inside
    the range are replaced; keys outside it stay."""
    found = _find(o)
    act, bag = _key_bag(o, action)
    total = {}
    for c, v in tracks.items():
        for n in found[c]:
            total[n] = np.maximum(total[n], v) if n in total else v
    keys = 0
    lo, hi = over or (float(frames[0]), float(frames[-1]))
    for n, v in total.items():
        path = f'key_blocks["{bpy.utils.escape_identifier(n)}"].value'
        v = np.clip(v, 0, 1)
        use = mm.thin(np.asarray(frames, float), v, 0.012) if len(v) > 2 else range(len(v))
        t, v = [float(frames[i]) for i in use], [float(v[i]) for i in use]
        old = bag.fcurves.find(path)
        if old is not None:
            kept = [(k.co.x, k.co.y) for k in old.keyframe_points if k.co.x < lo - 1e-3 or k.co.x > hi + 1e-3]
            bag.fcurves.remove(old)
            rows = sorted(kept + list(zip(t, v)))
            t, v = [r[0] for r in rows], [r[1] for r in rows]
        _curve(bag, path, 0, "Face", np.array(t), np.array(v))
        keys += len(use)
    return act, keys, sorted(total)


def _weights(entry, where):
    out = {}
    exp = entry.get("expression")
    if exp is not None:
        if exp not in EXPRESSIONS:
            raise OpError(f"{where}.expression must be one of: {', '.join(EXPRESSIONS)}")
        k = _num(entry, "amount", 1.0, 0, 1)
        out = {c: v * k for c, v in EXPRESSIONS[exp].items()}
    extra = entry.get("controls", {})
    if not isinstance(extra, dict):
        raise OpError(f"{where}.controls must be an object")
    for c in extra:
        names = [f"{c}.L", f"{c}.R"] if c in ("blink", "eye_wide") else [c]
        if any(n not in CONTROLS for n in names):
            raise OpError(f"{where}.controls: {c!r} is not a control")
        for n in names:
            out[n] = _num(extra, c, 0, 0, 1)
    if exp is None and not extra:
        raise OpError(f"{where} needs an expression or controls")
    return out


def op_face_keys(args):
    o = _face(_name(args, "object"))
    found = _find(o)
    if not found:
        raise OpError(f"{o.name} has no facial controls; run face_setup first")
    poses = args.get("keys", [])
    if not isinstance(poses, list) or len(poses) > 512:
        raise OpError("keys must list up to 512 poses")
    blink = args.get("blinks")
    if not poses and not blink:
        raise OpError("give keys, blinks or both")
    plan, last = [], None
    for i, k in enumerate(poses):
        if not isinstance(k, dict):
            raise OpError(f"keys[{i}] must be an object")
        f = _num(k, "frame", None, -100_000, 1_000_000)
        if last is not None and f <= last:
            raise OpError(f"keys[{i}].frame must come after the one before it")
        plan.append((f, _weights(k, f"keys[{i}]")))
        last = f
    used = sorted({c for _, w in plan for c in w})
    lost = [c for c in used if c not in found]
    if lost and args.get("strict"):
        raise OpError(f"{o.name} has no {', '.join(lost)}")
    used = [c for c in used if c in found]
    if plan and not used and lost:
        raise OpError(f"{o.name} has none of the controls these poses use ({', '.join(lost)})")
    blinks = None
    if blink is not None:
        if not isinstance(blink, dict) or set(blink) - {"start", "end", "every_seconds", "seed"}:
            raise OpError("blinks takes start, end, every_seconds and seed")
        a = _int(blink, "start", _scene().frame_start, -100_000, 1_000_000)
        b = _int(blink, "end", _scene().frame_end, -100_000, 1_000_000)
        gap = _num(blink, "every_seconds", 4.0, 0.5, 60)
        seed = _int(blink, "seed", 0, 0, 2 ** 31 - 1)
        if b <= a or b - a > 500_000:
            raise OpError("blinks.end must be after start")
        if "blink.L" not in found or "blink.R" not in found:
            raise OpError(f"{o.name} has no blink controls")
        blinks = (a, b, gap, seed)
    out = {"object": o.name}
    keys, act = 0, None
    if plan and used:
        frames = [f for f, _ in plan]
        ease = args.get("easing", "smooth")
        if ease not in ("smooth", "linear", "hold"):
            raise OpError("easing must be smooth, linear or hold")
        tracks = {c: np.array([w.get(c, 0.0) for _, w in plan]) for c in used}
        grid = np.array(frames)
        if len(frames) > 1 and ease != "linear":  # dense enough to carry the easing as straight lines
            grid = np.unique(np.concatenate([frames] + [np.linspace(p, q, min(max(int(q - p), 1), 24) + 1) for p, q in zip(frames, frames[1:])]
                                            + ([np.array(frames[1:]) - 0.01] if ease == "hold" else [])))
            seg = np.clip(np.searchsorted(frames, grid, "right") - 1, 0, len(frames) - 2)
            fr = np.array(frames)
            u = (grid - fr[seg]) / (fr[seg + 1] - fr[seg])
            u = mm.smooth(u) if ease == "smooth" else np.where(u >= 1, 1.0, 0.0)
            tracks = {c: v[seg] + (v[seg + 1] - v[seg]) * u for c, v in tracks.items()}
        act, n, names = _put(o, tracks, grid, args.get("action") and _name(args, "action"))
        keys += n
        out.update(frames=[frames[0], frames[-1]], moved=names)
    if blinks:
        a, b, gap, seed = blinks
        fps = _scene().render.fps / _scene().render.fps_base
        rng = np.random.default_rng(seed)
        times, t = [], a + fps * gap * rng.uniform(0.2, 0.8)
        while t < b - 0.35 * fps:
            times.append(t)
            t += fps * max(0.45, gap * rng.uniform(0.5, 1.5)) if rng.random() > 0.12 else fps * 0.45  # sometimes a double blink
        shut, hold, opened = 0.07 * fps, 0.04 * fps, 0.15 * fps  # about a quarter of a second in all
        tt = [float(a)] + [x for t in times for x in (t, t + shut, t + shut + hold, t + shut + hold + opened)] + [float(b)]
        vv = [0.0] + [x for _ in times for x in (0, 1, 1, 0)] + [0.0]
        act, n, names = _put(o, {"blink.L": np.array(vv, float), "blink.R": np.array(vv, float)}, np.array(tt),
                             args.get("action") and _name(args, "action"))
        keys += n
        out["blinks"] = len(times)
        out["moved"] = sorted(set(out.get("moved", []) + names))
    out.update(action=act.name, keys=keys)
    if lost:
        out["skipped"] = lost
    return out


# ------------------------------------------------------------- lip sync

def _load_audio(path):
    import aud
    try:
        snd = aud.Sound(path)
        rate, chans = snd.specs
        length = snd.length
        if rate <= 0 or length <= 0:
            raise OpError("the audio file is empty or damaged")
        if length / rate > MAX_SECONDS:
            raise OpError(f"the recording is longer than {MAX_SECONDS // 60} minutes; split it")
        x = np.asarray(snd.data(), float)
    except aud.error as e:
        raise OpError(f"could not read the audio: {str(e)[:200]}")
    if x.ndim == 2:
        x = x.mean(1)
    if len(x) < rate * 0.05 or not np.isfinite(x).all():
        raise OpError("the audio file is too short or damaged")
    return x, float(rate)


def _cues(args, seconds):
    cues = args.get("cues")
    if cues is None:
        return None
    if not isinstance(cues, list) or not 1 <= len(cues) <= 20_000:
        raise OpError("cues must list 1 to 20000 [seconds, shape] pairs")
    last = -1.0
    for i, c in enumerate(cues):
        if (not isinstance(c, list) or len(c) != 2 or isinstance(c[0], bool) or not isinstance(c[0], (int, float))
                or not math.isfinite(c[0]) or not last < c[0] <= MAX_SECONDS):
            raise OpError(f"cues[{i}] must be [seconds, shape] with rising times")
        if c[1] not in SHAPES:
            raise OpError(f"cues[{i}]: shape must be one of {', '.join(SHAPES)}")
        last = float(c[0])
    n = int(max(seconds or 0, last + 0.2) * 100)
    w = {v: np.zeros(n) for v in mm.VISEMES}
    for i, (t, v) in enumerate(cues):
        end = cues[i + 1][0] if i + 1 < len(cues) else n / 100
        w[v][int(round(t * 100)):int(round(end * 100))] = 1
    return np.ones(n), w


def op_lip_sync(args):
    o = _face(_name(args, "object")) if "object" in args else None
    rig = _armature(_name(args, "armature")) if "armature" in args else None
    jaw = args.get("jaw_bone")
    if o is None and rig is None:
        raise OpError("give object (a face with shape keys), or armature with jaw_bone")
    if (rig is None) != (jaw is None):
        raise OpError("armature and jaw_bone go together")
    if rig is not None and jaw not in rig.pose.bones:
        raise OpError(f"{rig.name} has no bone {jaw!r}")
    found = _find(o) if o is not None else {}
    if o is not None and "jaw_open" not in found and rig is None:
        raise OpError(f"{o.name} has no mouth controls; run face_setup first")
    start = _int(args, "start", _scene().frame_start, -100_000, 1_000_000)
    amount = _num(args, "strength", 1.0, 0.1, 2.0)
    smoothing = _num(args, "smoothing", 0.5, 0, 1)
    angle = _num(args, "jaw_open_deg", 18, -60, 60)
    path = _path(args, "audio", AUDIO, must_exist=True) if "audio" in args else None
    if path is None and "cues" not in args:
        raise OpError("give audio, cues or both")
    x = rate = None
    if path:
        progress("reading the recording")
        x, rate = _load_audio(path)
    seconds = len(x) / rate if path else None
    given = _cues(args, seconds)
    loud, w = given or mm.speech(x, rate)
    if not given and loud.max() <= 0:
        raise OpError("the recording is silent")
    fps = _scene().render.fps / _scene().render.fps_base
    sigma = 1.0 + 5.0 * smoothing  # hundredths of a second
    energy = mm.smooth(mm.gaussian(loud, 2.0) * 1.15) * 0.55 + 0.45 if not given else loud
    tracks = {}
    for shape, parts in SHAPES.items():
        for c, k in parts.items():
            vowel = shape in mm.VOWELS
            tracks[c] = tracks.get(c, 0) + w[shape] * k * (energy if vowel else 1.0)
    n = len(loud)
    lead = 0.03  # mouths move a moment before the sound
    frames = np.arange(0, int(math.ceil(n / 100 * fps)) + 1)
    at = frames / fps + lead
    curves = {}
    for c, v in tracks.items():
        v = mm.gaussian(np.asarray(v, float), sigma * (0.6 if c in ("lips_press", "lip_bite") else 1.0))
        curves[c] = np.clip(np.interp(at, (np.arange(n) + 0.5) / 100, v, left=0, right=0) * amount, 0, 1)
        curves[c][-1] = 0
    curves["jaw_open"] = curves["jaw_open"] * (1 - 0.85 * curves["lips_press"])  # closed lips stay closed
    out = {"seconds": round(n / 100, 2), "frames": [start, start + int(frames[-1])],
           "from": "cues" if given else "audio",
           "shapes": {v: round(float(w[v].mean()), 3) for v in mm.VISEMES}}
    if o is not None and found:
        use = {c: v for c, v in curves.items() if c in found}
        act, keys, names = _put(o, use, start + frames, args.get("action") and _name(args, "action"))
        out.update(object=o.name, action=act.name, keys=keys, moved=names)
        gone = [c for c in curves if c not in found]
        if gone:
            out["skipped"] = gone
    if rig is not None:
        out.update(_jaw(rig, jaw, start + frames, curves["jaw_open"] * math.radians(angle)))
    if path and args.get("add_sound", True) is not False:
        sc = _scene()
        ed = sc.sequence_editor or sc.sequence_editor_create()
        busy = {s.channel for s in ed.strips if s.frame_final_start < start + frames[-1] and s.frame_final_end > start}
        chan = next(c for c in range(1, 129) if c not in busy or c == 128)
        s = ed.strips.new_sound(os.path.splitext(os.path.basename(path))[0][:60], path, chan, start)
        out["sound"] = {"strip": s.name, "channel": s.channel}
    return out


def _jaw(rig, jaw, frames, turn):
    """Hinge the jaw bone about the head's left-right axis, on top of its rest pose."""
    from bpy_extras import anim_utils
    b, pb = rig.data.bones[jaw], rig.pose.bones[jaw]
    d = mathutils.Vector((0, 0, 1)).cross(b.tail_local - b.head_local)
    side = d.normalized() if d.length > 1e-5 else mathutils.Vector((1, 0, 0))
    axis = b.matrix_local.to_3x3().inverted() @ side  # positive turns the bone's tip down
    ad = rig.animation_data or rig.animation_data_create()
    if ad.action is None:
        act, slot, bag = _new_action(f"{rig.name[:50]}Jaw", "OBJECT", rig.name)
        ad.action, ad.action_slot = act, slot
    else:
        bag = anim_utils.action_ensure_channelbag_for_slot(ad.action, ad.action_slot)
    path = f'pose.bones["{bpy.utils.escape_identifier(jaw)}"].'
    quats = [mathutils.Quaternion(axis, float(a)) for a in turn]
    if len(pb.rotation_mode) == 3:
        kind, rows = "rotation_euler", [q.to_euler(pb.rotation_mode)[:] for q in quats]
    else:
        pb.rotation_mode = "QUATERNION"
        kind, rows = "rotation_quaternion", [q[:] for q in quats]
    rows = np.array(rows)
    for i in range(rows.shape[1]):
        old = bag.fcurves.find(path + kind, index=i)
        if old is not None:
            bag.fcurves.remove(old)
        _curve(bag, path + kind, i, jaw, frames, rows[:, i])
    return {"armature": rig.name, "jaw_bone": jaw, "jaw_action": ad.action.name}


OPS = {
    "face_setup": op_face_setup,
    "face_keys": op_face_keys,
    "lip_sync": op_lip_sync,
}
