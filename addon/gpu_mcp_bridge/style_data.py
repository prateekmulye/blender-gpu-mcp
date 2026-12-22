"""The vocabulary of a style recipe: every setting with its range, the looks to
start from, and plain words that nudge a recipe. No Blender in here, so the
recipe format can be read and tested anywhere.

Lengths on the picture (line width, brush size, grain) are in thousandths of the
picture's height, so a recipe looks the same at 256 pixels and at 4K. Colours
are sRGB from 0 to 1, as a colour picker shows them.
"""

import hashlib
import json

SCHEMA = "bgmcp.style/1"


class RecipeError(ValueError):
    """A recipe value that does not fit the table."""


def _n(default, lo, hi, says, tune=None):
    """A number. tune = (low, high): the range style_match may move it in."""
    return {"kind": "number", "default": default, "min": lo, "max": hi, "says": says, "tune": tune}


def _i(default, lo, hi, says):
    return {"kind": "integer", "default": default, "min": lo, "max": hi, "says": says, "tune": None}


def _c(default, says):
    return {"kind": "color", "default": list(default), "says": says, "tune": None}


def _e(default, options, says):
    return {"kind": "choice", "default": default, "options": list(options), "says": says, "tune": None}


def _b(default, says):
    return {"kind": "boolean", "default": default, "says": says, "tune": None}


def _p(says):
    return {"kind": "palette", "default": [], "says": says, "tune": None}


SETTINGS = {
    # ---- lighting
    "light.mode": _e("keep", ("keep", "rig"), "keep the scene's lights, or replace them with three suns placed from the camera"),
    "light.azimuth": _n(-40, -180, 180, "key light: degrees round the subject, negative = camera left, 180 = behind", (-150, 150)),
    "light.elevation": _n(38, -20, 90, "key light: degrees above the horizon", (5, 80)),
    "light.softness": _n(12, 0, 120, "size of the key light in degrees: 0 = razor shadows, 90 = overcast", (0, 90)),
    "light.key": _n(3.0, 0, 30, "key light strength", (0.2, 9)),
    "light.fill": _n(0.25, 0, 1, "fill light as a share of the key", (0, 0.9)),
    "light.rim": _n(0.3, 0, 3, "light from behind as a share of the key", (0, 1.6)),
    "light.warmth": _n(0.0, -1, 1, "key colour: -1 cold blue, 1 candle", (-0.9, 0.9)),
    "light.ambient": _n(0.35, 0, 10, "light from all around", (0, 2.0)),
    # ---- what the camera sees behind everything
    "background.mode": _e("keep", ("keep", "gradient"), "keep the world, or show a gradient behind the scene"),
    "background.top": _c((0.55, 0.65, 0.78), "gradient colour at the top of the picture"),
    "background.bottom": _c((0.85, 0.86, 0.88), "gradient colour at the bottom of the picture"),
    # ---- materials
    "material.color": _c((0.8, 0.8, 0.8), "colour every surface moves toward"),
    "material.color_mix": _n(0.0, 0, 1, "how far surfaces move to material.color", (0, 1)),
    "material.saturation": _n(1.0, 0, 2, "saturation of the surface colours", (0.2, 1.8)),
    "material.palette": _p("up to 8 colours; each material takes the closest one"),
    "material.palette_mix": _n(0.0, 0, 1, "how far materials move to their palette colour", (0, 1)),
    "material.roughness": _n(0.5, 0, 1, "roughness surfaces move toward", (0.1, 1)),
    "material.roughness_mix": _n(0.0, 0, 1, "how far roughness moves"),
    "material.metal": _n(1.0, 0, 1, "multiplies metallic: 0 turns metal into paint"),
    "material.bump": _n(0.0, 0, 1, "dents and finger marks", (0, 1)),
    "material.bump_size": _n(60, 2, 1000, "size of the dents in thousandths of the scene's size", (15, 200)),
    "material.subsurface": _n(0.0, 0, 1, "light bleeding through, like wax or skin", (0, 0.6)),
    # ---- drawn shading
    "cel.steps": _i(0, 0, 8, "0 = smooth shading, 2-8 = that many flat steps of light"),
    "cel.softness": _n(0.06, 0, 1, "blur between two steps", (0, 0.6)),
    "cel.level": _n(1.0, 0.05, 10, "light that counts as fully lit; lower = more of the picture is lit", (0.25, 3)),
    "cel.shadow": _n(0.35, 0, 1, "brightness of the darkest step", (0.02, 0.9)),
    # ---- lines
    "line.amount": _n(0.0, 0, 1, "strength of drawn lines", (0, 1)),
    "line.width": _n(4.0, 0.3, 40, "line width", (1.5, 12)),
    "line.color": _c((0.05, 0.05, 0.07), "line colour"),
    "line.outline": _n(1.0, 0, 1, "lines where one thing stands in front of another"),
    "line.crease": _n(0.6, 0, 1, "lines at folds and corners", (0, 1)),
    "line.color_edge": _n(0.0, 0, 1, "lines where the surface colour changes"),
    "line.wobble": _n(0.0, 0, 20, "hand-drawn wobble", (0, 6)),
    # ---- brush and paper
    "paint.amount": _n(0.0, 0, 1, "brush strokes", (0, 1)),
    "paint.size": _n(14, 2, 60, "brush size", (5, 34)),
    "paint.sharpness": _n(0.7, 0, 1, "how crisp stroke edges are", (0.1, 1)),
    "paint.variety": _n(0.0, 0, 1, "how much colour changes from stroke to stroke", (0, 0.8)),
    "paint.wobble": _n(0.0, 0, 40, "ragged colour borders, like wet paint", (0, 14)),
    "texture.kind": _e("paper", ("paper", "canvas"), "grain of the sheet"),
    "texture.amount": _n(0.0, 0, 1, "how strongly the sheet shows", (0, 0.8)),
    "texture.size": _n(6, 1, 100, "size of the sheet's grain", (2, 24)),
    "screen.kind": _e("none", ("none", "dots", "hatch"), "print dots or hatching that carry the shadows"),
    "screen.amount": _n(0.6, 0, 1, "strength of the dots or hatching", (0, 1)),
    "screen.size": _n(12, 3, 80, "spacing of the dots or hatching", (6, 30)),
    # ---- colour grade
    "grade.view": _e("agx", ("agx", "standard", "filmic"), "colour view: agx for photographic, standard for drawn looks"),
    "grade.exposure": _n(0.0, -6, 6, "brightness in stops", (-2.5, 2.5)),
    "grade.contrast": _n(1.0, 0.2, 3, "contrast around mid grey", (0.45, 2.2)),
    "grade.saturation": _n(1.0, 0, 3, "colour strength", (0, 2.2)),
    "grade.black": _n(0.0, 0, 0.6, "lifts the darkest tone, like faded film", (0, 0.4)),
    "grade.warmth": _n(0.0, -1, 1, "whole picture: -1 blue, 1 orange", (-0.8, 0.8)),
    "grade.tint": _n(0.0, -1, 1, "whole picture: -1 green, 1 magenta", (-0.6, 0.6)),
    "grade.shadow_warmth": _n(0.0, -1, 1, "dark tones: -1 blue, 1 orange", (-0.8, 0.8)),
    "grade.shadow_tint": _n(0.0, -1, 1, "dark tones: -1 green, 1 magenta", (-0.6, 0.6)),
    "tones.amount": _n(0.0, 0, 1, "recolour by brightness with the three tones below", (0, 1)),
    "tones.dark": _c((0.08, 0.08, 0.12), "colour of the dark tones"),
    "tones.mid": _c((0.5, 0.48, 0.46), "colour of the middle tones"),
    "tones.light": _c((0.95, 0.93, 0.88), "colour of the light tones"),
    # ---- lens
    "lens.bloom": _n(0.0, 0, 1, "glow round bright things", (0, 0.7)),
    "lens.vignette": _n(0.0, 0, 1, "darker corners", (0, 0.8)),
    "lens.grain": _n(0.0, 0, 1, "film grain", (0, 0.6)),
    "lens.grain_size": _n(3.0, 1, 30, "size of a grain"),
    "lens.soften": _n(0.0, 0, 30, "blur of the whole picture", (0, 8)),
    # ---- camera
    "camera.lens_mm": _n(0, 0, 400, "0 = keep; else focal length, and the camera steps back or closer so the subject keeps its size"),
    "camera.fstop": _n(0, 0, 64, "0 = keep; else blur by distance, focused on the subject"),
    # ---- motion
    "motion.hold": _i(1, 1, 12, "each pose is held this many frames: 1 smooth, 2 = on twos like drawn animation, 3-4 = stop motion"),
    "motion.hold_camera": _b(False, "hold the camera too"),
    "motion.boil": _b(False, "redraw wobble, paper and grain with every new pose"),
    "motion.blur": _n(-1, -1, 2, "-1 = keep; else motion blur in frames, 0 = none"),
    "motion.fps": _i(0, 0, 120, "0 = keep; else frames per second"),
}
SECTIONS = tuple(dict.fromkeys(k.split(".")[0] for k in SETTINGS))

# What style_match may change, by the part of the look it belongs to.
GROUPS = {
    "light": ("light.",), "background": ("background.",), "material": ("material.",), "shading": ("cel.",),
    "line": ("line.",), "brush": ("paint.", "texture.", "screen."), "color": ("grade.", "tones."), "lens": ("lens.",),
}

LOOKS = {
    "photoreal": {"light.mode": "rig", "light.softness": 25, "light.key": 3.4, "light.fill": 0.08, "light.ambient": 0.2,
                  "background.mode": "gradient", "grade.view": "agx", "grade.contrast": 1.05, "lens.vignette": 0.12,
                  "lens.grain": 0.05, "motion.blur": 0.5},
    "cel": {"light.mode": "rig", "light.softness": 1, "light.fill": 0.1, "light.rim": 0.0, "light.ambient": 0.3,
            "background.mode": "gradient", "cel.steps": 3, "cel.softness": 0.05, "cel.shadow": 0.42, "cel.level": 0.9,
            "material.metal": 0.0, "material.roughness": 0.9, "material.roughness_mix": 1.0, "material.saturation": 1.15,
            "line.amount": 1.0, "line.width": 4.5, "grade.view": "standard", "motion.hold": 2, "motion.blur": 0},
    "comic": {"light.mode": "rig", "light.softness": 1, "light.fill": 0.05, "light.rim": 0.0, "light.ambient": 0.2,
              "background.mode": "gradient", "background.top": [0.96, 0.8, 0.3], "background.bottom": [0.98, 0.9, 0.6],
              "cel.steps": 2, "cel.softness": 0.02, "cel.shadow": 0.45, "material.metal": 0.0, "material.roughness": 1.0,
              "material.roughness_mix": 1.0, "material.saturation": 1.4, "line.amount": 1.0, "line.width": 7,
              "screen.kind": "dots", "screen.amount": 0.55, "screen.size": 12, "texture.amount": 0.12,
              "grade.view": "standard", "motion.hold": 2, "motion.blur": 0},
    "painterly": {"light.mode": "rig", "light.softness": 30, "light.warmth": 0.3, "light.fill": 0.1, "light.ambient": 0.3,
                  "background.mode": "gradient", "background.top": [0.42, 0.5, 0.58], "background.bottom": [0.78, 0.68, 0.52],
                  "material.metal": 0.3, "material.roughness": 0.8, "material.roughness_mix": 0.7, "paint.amount": 1.0,
                  "paint.size": 20, "paint.sharpness": 0.9, "paint.variety": 0.4, "paint.wobble": 7, "texture.kind": "canvas",
                  "texture.amount": 0.35, "texture.size": 5, "grade.view": "standard", "grade.exposure": -0.3,
                  "grade.warmth": 0.12, "motion.hold": 2, "motion.boil": True, "motion.blur": 0},
    "watercolor": {"light.mode": "rig", "light.softness": 45, "light.key": 2.6, "light.ambient": 0.9,
                   "background.mode": "gradient", "background.top": [0.93, 0.92, 0.88], "background.bottom": [0.96, 0.95, 0.91],
                   "material.metal": 0.0, "material.roughness": 1.0, "material.roughness_mix": 1.0, "cel.steps": 4,
                   "cel.softness": 0.7, "cel.shadow": 0.55, "paint.amount": 0.8, "paint.size": 12, "paint.sharpness": 0.4,
                   "paint.variety": 0.15, "paint.wobble": 9, "line.amount": 0.35, "line.width": 2.2, "line.color": [0.3, 0.25, 0.25],
                   "line.wobble": 2.5, "texture.amount": 0.16, "texture.size": 7, "grade.view": "standard",
                   "grade.saturation": 0.75, "grade.black": 0.18, "motion.hold": 2, "motion.boil": True, "motion.blur": 0},
    "clay": {"light.mode": "rig", "light.softness": 40, "light.key": 2.8, "light.warmth": 0.15, "light.fill": 0.12, "light.ambient": 0.3,
             "background.mode": "gradient", "background.top": [0.78, 0.74, 0.68], "background.bottom": [0.9, 0.87, 0.82],
             "material.metal": 0.0, "material.roughness": 0.72, "material.roughness_mix": 1.0, "material.bump": 0.55,
             "material.bump_size": 70, "material.subsurface": 0.15, "grade.view": "agx", "grade.contrast": 1.1,
             "motion.hold": 2, "motion.hold_camera": True, "motion.blur": 0},
    "technical": {"light.mode": "rig", "light.softness": 90, "light.key": 1.0, "light.rim": 0.0, "light.ambient": 1.0,
                  "background.mode": "gradient", "background.top": [0.07, 0.2, 0.42], "background.bottom": [0.07, 0.2, 0.42],
                  "material.color": [0.07, 0.2, 0.42], "material.color_mix": 1.0, "material.metal": 0.0,
                  "material.roughness": 1.0, "material.roughness_mix": 1.0, "cel.steps": 2, "cel.shadow": 0.9,
                  "line.amount": 1.0, "line.width": 2.4, "line.color": [0.88, 0.94, 1.0], "line.crease": 1.0,
                  "texture.amount": 0.1, "grade.view": "standard", "motion.blur": 0},
    "ink": {"light.mode": "rig", "light.softness": 2, "light.fill": 0.0, "light.rim": 0.2, "light.ambient": 0.1,
            "background.mode": "gradient", "background.top": [0.94, 0.92, 0.86], "background.bottom": [0.94, 0.92, 0.86],
            "material.metal": 0.0, "material.roughness": 1.0, "material.roughness_mix": 1.0, "line.amount": 1.0,
            "line.width": 3.2, "line.crease": 0.8, "line.wobble": 1.5, "screen.kind": "hatch", "screen.amount": 0.95,
            "screen.size": 9, "cel.steps": 5, "cel.softness": 1.0, "cel.shadow": 0.15, "tones.amount": 1.0,
            "tones.dark": [0.08, 0.07, 0.08], "tones.mid": [0.62, 0.6, 0.55], "tones.light": [0.94, 0.92, 0.86],
            "texture.amount": 0.25, "grade.view": "standard", "motion.hold": 3, "motion.boil": True, "motion.blur": 0},
    "noir": {"light.mode": "rig", "light.azimuth": -100, "light.elevation": 32, "light.softness": 2, "light.key": 5,
             "light.fill": 0.02, "light.rim": 0.5, "light.ambient": 0.03, "background.mode": "gradient",
             "background.top": [0.02, 0.02, 0.03], "background.bottom": [0.16, 0.16, 0.17], "grade.view": "agx",
             "grade.contrast": 1.45, "grade.saturation": 0.0, "lens.vignette": 0.45, "lens.grain": 0.25,
             "lens.bloom": 0.15, "motion.blur": 0.5},
}

# Words nudge the recipe. Each entry is setting -> ("set", v), ("add", v) or ("times", v).
WORDS = {
    "warm": {"grade.warmth": ("add", 0.25), "light.warmth": ("add", 0.25)},
    "cool": {"grade.warmth": ("add", -0.25), "light.warmth": ("add", -0.2)},
    "bright": {"grade.exposure": ("add", 0.6)},
    "dark": {"grade.exposure": ("add", -0.9)},
    "high_contrast": {"grade.contrast": ("times", 1.3), "light.fill": ("times", 0.5)},
    "low_contrast": {"grade.contrast": ("times", 0.75), "light.fill": ("add", 0.25)},
    "faded": {"grade.black": ("add", 0.15), "grade.saturation": ("times", 0.75)},
    "saturated": {"grade.saturation": ("times", 1.35)},
    "muted": {"grade.saturation": ("times", 0.6)},
    "pastel": {"grade.saturation": ("times", 0.65), "grade.black": ("add", 0.2), "grade.exposure": ("add", 0.35)},
    "monochrome": {"grade.saturation": ("set", 0.0)},
    "teal_orange": {"grade.shadow_warmth": ("add", -0.4), "grade.warmth": ("add", 0.2)},
    "soft_light": {"light.mode": ("set", "rig"), "light.softness": ("set", 70), "light.fill": ("add", 0.2)},
    "hard_light": {"light.mode": ("set", "rig"), "light.softness": ("set", 1)},
    "side_lit": {"light.mode": ("set", "rig"), "light.azimuth": ("set", -90)},
    "back_lit": {"light.mode": ("set", "rig"), "light.azimuth": ("set", 160), "light.rim": ("add", 0.5)},
    "low_sun": {"light.mode": ("set", "rig"), "light.elevation": ("set", 10), "light.warmth": ("add", 0.4)},
    "flat": {"cel.steps": ("set", 2), "cel.shadow": ("set", 0.7), "grade.view": ("set", "standard")},
    "outlined": {"line.amount": ("set", 1.0)},
    "no_lines": {"line.amount": ("set", 0.0)},
    "thick_lines": {"line.amount": ("set", 1.0), "line.width": ("set", 9)},
    "thin_lines": {"line.amount": ("set", 1.0), "line.width": ("set", 2)},
    "sketchy": {"line.amount": ("set", 0.9), "line.wobble": ("set", 3.5), "motion.boil": ("set", True)},
    "brushy": {"paint.amount": ("set", 1.0), "paint.size": ("times", 1.3), "paint.wobble": ("add", 4)},
    "textured": {"texture.amount": ("add", 0.3)},
    "dotted": {"screen.kind": ("set", "dots")},
    "hatched": {"screen.kind": ("set", "hatch")},
    "grainy": {"lens.grain": ("add", 0.3)},
    "dreamy": {"lens.bloom": ("add", 0.4), "lens.soften": ("add", 1.5)},
    "crisp": {"lens.soften": ("set", 0.0), "lens.bloom": ("set", 0.0)},
    "vignette": {"lens.vignette": ("add", 0.35)},
    "matte": {"material.roughness": ("set", 0.95), "material.roughness_mix": ("set", 1.0)},
    "glossy": {"material.roughness": ("set", 0.15), "material.roughness_mix": ("set", 0.8)},
    "waxy": {"material.subsurface": ("set", 0.35)},
    "handmade": {"material.bump": ("add", 0.4)},
    "telephoto": {"camera.lens_mm": ("set", 110)},
    "wide_angle": {"camera.lens_mm": ("set", 24)},
    "shallow_focus": {"camera.fstop": ("set", 1.8)},
    "stop_motion": {"motion.hold": ("set", 2), "motion.hold_camera": ("set", True), "motion.blur": ("set", 0)},
    "smooth_motion": {"motion.hold": ("set", 1), "motion.boil": ("set", False)},
    "boiling": {"motion.boil": ("set", True), "motion.hold": ("set", 2)},
}


# ---------------------------------------------------------------- values

def _real(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf")


def _rgb(v):
    return isinstance(v, (list, tuple)) and len(v) == 3 and all(_real(x) and 0 <= x <= 1 for x in v)


def clean(key, v):
    """The value in its canonical form, or RecipeError with the fix in the message."""
    s = SETTINGS.get(key)
    if s is None:
        section, _, leaf = key.partition(".")
        near = [k for k in SETTINGS if k.split(".")[0] == section] or [k for k in SETTINGS if k.split(".")[-1] == (leaf or section)]
        raise RecipeError(f"{key!r} is not a recipe setting. " + (f"Did you mean {', '.join(near)}?" if near else f"Sections: {', '.join(SECTIONS)}."))
    kind = s["kind"]
    if kind in ("number", "integer"):
        if not _real(v) or (kind == "integer" and v != int(v)):
            raise RecipeError(f"{key} must be a {'whole ' if kind == 'integer' else ''}number")
        if not s["min"] <= v <= s["max"]:
            raise RecipeError(f"{key} must be between {s['min']} and {s['max']} ({s['says']})")
        return int(v) if kind == "integer" else round(float(v), 5)
    if kind == "color":
        if not _rgb(v):
            raise RecipeError(f"{key} must be [red, green, blue], each 0 to 1")
        return [round(float(x), 4) for x in v]
    if kind == "palette":
        if not isinstance(v, (list, tuple)) or len(v) > 8 or not all(_rgb(x) for x in v):
            raise RecipeError(f"{key} must be a list of at most 8 colours, each [red, green, blue] from 0 to 1")
        return [[round(float(x), 4) for x in c] for c in v]
    if kind == "boolean":
        if not isinstance(v, bool):
            raise RecipeError(f"{key} must be true or false")
        return v
    if v not in s["options"]:
        raise RecipeError(f"{key} must be one of: {', '.join(s['options'])}")
    return v


def clamp(key, v):
    s = SETTINGS[key]
    return clean(key, min(max(v, s["min"]), s["max"]))


def defaults():
    return {k: clean(k, s["default"]) for k, s in SETTINGS.items()}


def build(base=None, look=None, words=(), changes=None):
    """One full set of values: base or defaults, then the look, the words in order, then changes."""
    v = dict(base) if base else defaults()
    if look:
        if look not in LOOKS:
            raise RecipeError(f"look must be one of: {', '.join(LOOKS)}")
        v = {**defaults(), **{k: clean(k, x) for k, x in LOOKS[look].items()}}
    for w in words or ():
        if w not in WORDS:
            raise RecipeError(f"unknown word {w!r}. Words: {', '.join(WORDS)}")
        for k, (how, x) in WORDS[w].items():
            v[k] = clean(k, x) if how == "set" else clamp(k, v[k] + x if how == "add" else v[k] * x)
    for k, x in (changes or {}).items():
        v[k] = clean(k, x)
    return v


def nest(values):
    out = {}
    for k in SETTINGS:
        a, b = k.split(".")
        out.setdefault(a, {})[b] = values[k]
    return out


def flatten(nested):
    if not isinstance(nested, dict) or not all(isinstance(x, dict) for x in nested.values()):
        raise RecipeError("the recipe's values must be sections of settings")
    flat = {f"{a}.{b}": x for a, sec in nested.items() for b, x in sec.items()}
    return build(changes=flat)


def digest(values, seed):
    """Same settings and seed, same id."""
    text = json.dumps([SCHEMA, seed, nest(values)], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def differences(a, b):
    return {k: [a[k], b[k]] for k in SETTINGS if a[k] != b[k]}


def tunable(values, groups):
    """Settings style_match may move: in the chosen groups, and with an effect in this recipe."""
    on = []
    for k, s in SETTINGS.items():
        if s["tune"] is None or not any(k.startswith(p) for g in groups for p in GROUPS[g]):
            continue
        sec, leaf = k.split(".")
        gate = {"light": values["light.mode"] == "rig", "cel": values["cel.steps"] > 0,
                "screen": values["screen.kind"] != "none",
                "line": leaf == "amount" or values["line.amount"] > 0.05,
                "paint": leaf == "amount" or values["paint.amount"] > 0.05,
                "texture": leaf == "amount" or values["texture.amount"] > 0.05}.get(sec, True)
        gate = gate and {"material.palette_mix": bool(values["material.palette"]),
                         "material.roughness": values["material.roughness_mix"] > 0,
                         "material.bump_size": values["material.bump"] > 0.05}.get(k, True)
        if gate:
            on.append(k)
    return on


# ---------------------------------------------------------------- words for an image model

def prompt(values, look=None):
    """The recipe in words an image or video model understands. Same recipe, same words."""
    v, out = values, []
    if v["screen.kind"] == "dots":
        out.append("comic book print with halftone dots")
    elif v["screen.kind"] == "hatch":
        out.append("ink illustration with fine hatching")
    elif v["paint.amount"] > 0.3:
        soft = v["paint.sharpness"] < 0.55
        out.append("watercolour painting on paper, wet edges" if soft else "oil painting, visible brush strokes")
    elif v["cel.steps"]:
        out.append("technical line drawing" if v["material.color_mix"] > 0.6 else f"cel-shaded animation frame, {v['cel.steps']} flat tones of light")
    elif v["material.bump"] > 0.25:
        out.append("stop-motion clay miniature, soft dents and finger marks")
    else:
        out.append("photograph, realistic materials")
    if v["line.amount"] > 0.2:
        dark = sum(v["line.color"]) < 1.5
        width = "thick" if v["line.width"] > 6 else "thin" if v["line.width"] < 3 else "even"
        out.append(f"{width} {'dark' if dark else 'light'} outlines" + (", slightly wobbly" if v["line.wobble"] > 1.5 else ""))
    if v["light.mode"] == "rig":
        az = v["light.azimuth"]
        side = "from behind" if abs(az) > 125 else f"from the {'left' if az < 0 else 'right'}" if abs(az) > 20 else "from the front"
        out.append(f"{'soft' if v['light.softness'] > 25 else 'hard'} {'low ' if v['light.elevation'] < 18 else ''}key light {side}")
        if v["light.fill"] < 0.08 and v["light.ambient"] < 0.15:
            out.append("deep black shadows")
    warmth = v["grade.warmth"] + 0.5 * v["light.warmth"]
    if v["grade.saturation"] < 0.08:
        out.append("black and white")
    else:
        if warmth > 0.15:
            out.append("warm colours")
        elif warmth < -0.15:
            out.append("cool colours")
        if v["grade.saturation"] < 0.7:
            out.append("muted palette")
        elif v["grade.saturation"] * v["material.saturation"] > 1.25:
            out.append("vivid palette")
    if v["grade.contrast"] > 1.25:
        out.append("high contrast")
    elif v["grade.contrast"] < 0.8:
        out.append("low contrast")
    for key, low, text in (("texture.amount", 0.2, f"{v['texture.kind']} texture"), ("lens.grain", 0.15, "film grain"),
                           ("lens.bloom", 0.2, "glowing highlights"), ("lens.vignette", 0.25, "dark corners"),
                           ("grade.black", 0.12, "faded blacks")):
        if v[key] > low:
            out.append(text)
    if v["camera.fstop"] and v["camera.fstop"] < 4:
        out.append("shallow depth of field")
    return ", ".join(out)
