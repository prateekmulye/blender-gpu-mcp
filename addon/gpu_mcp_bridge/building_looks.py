"""Materials for buildings: each multiplies the colour a face was given by a pattern, so the colour still reaches a GLB."""

from . import ops_worlds as W


def _flat(nt):
    """Coordinates across whichever way a face looks: along the wall and up it, or along and into a floor. Uses the object's own axes."""
    co = W._node(nt, "ShaderNodeTexCoord")
    p, n = (W._node(nt, "ShaderNodeSeparateXYZ", {"Vector": co.outputs[k]}) for k in ("Object", "Normal"))
    sx, sz = (W._math(nt, "GREATER_THAN", W._math(nt, "ABSOLUTE", n.outputs[k]), 0.6) for k in ("X", "Z"))

    def pick(a, b, t):
        return W._math(nt, "ADD", W._math(nt, "MULTIPLY", a, W._math(nt, "SUBTRACT", 1.0, t)), W._math(nt, "MULTIPLY", b, t))
    return W._node(nt, "ShaderNodeCombineXYZ", {"X": pick(p.outputs["X"], p.outputs["Y"], sx), "Y": pick(p.outputs["Z"], p.outputs["Y"], sz)}).outputs[0], co, p


def _range(nt, v, a, b, lo, hi):
    return W._node(nt, "ShaderNodeMapRange", {"Value": v, "From Min": a, "From Max": b, "To Min": lo, "To Max": hi}).outputs[0]


def _noise(nt, at, scale, detail=5.0, rough=0.6):
    return W._node(nt, "ShaderNodeTexNoise", {"Vector": at, "Scale": scale, "Detail": detail, "Roughness": rough}).outputs[0]


def _bump(nt, bsdf, height, strength, distance):
    b = W._node(nt, "ShaderNodeBump", {"Height": height, "Strength": strength, "Distance": distance})
    nt.links.new(b.outputs[0], bsdf.inputs["Normal"])


def _finish(nt, bsdf, factor, rough):
    W._colour_times(nt, bsdf, "tint", factor)
    if hasattr(rough, "node"):
        nt.links.new(rough, bsdf.inputs["Roughness"])
    else:
        bsdf.inputs["Roughness"].default_value = rough


def _wood(rough, weather, upright):
    """Grain along the piece, darker in its cracks."""
    def make(m):
        nt, bsdf = W._nodes(m)
        at = W._node(nt, "ShaderNodeTexCoord").outputs["Object"]
        both = _noise(nt, W._node(nt, "ShaderNodeMapping", {"Vector": at, "Scale": (15.0, 15.0, 0.9) if upright else (0.9, 0.9, 15.0)}).outputs[0], 1.7, 7.0, 0.62)
        old = _noise(nt, W._node(nt, "ShaderNodeNewGeometry").outputs["Position"], 0.9, 4.0)
        f = W._math(nt, "MULTIPLY", _range(nt, both, 0.32, 0.68, 0.5, 1.45), _range(nt, old, 0.3, 0.7, 1 - weather, 1 + weather))
        _finish(nt, bsdf, f, rough)
        _bump(nt, bsdf, both, 0.35, 0.008)
    return make


def _plaster(m):
    """Lime plaster: uneven, stained where rain runs and where the foot of the wall stays damp."""
    nt, bsdf = W._nodes(m)
    pos = W._node(nt, "ShaderNodeNewGeometry").outputs["Position"]
    broad, fine = _noise(nt, pos, 0.8, 6.0, 0.62), _noise(nt, pos, 9.0, 6.0, 0.7)
    runs = _noise(nt, W._node(nt, "ShaderNodeMapping", {"Vector": pos, "Scale": (2.6, 2.6, 0.16)}).outputs[0], 1.4, 5.0)
    f = W._math(nt, "MULTIPLY", _range(nt, broad, 0.3, 0.72, 0.74, 1.12), _range(nt, runs, 0.34, 0.6, 0.8, 1.06))
    _finish(nt, bsdf, W._math(nt, "MULTIPLY", f, _range(nt, fine, 0.3, 0.7, 0.92, 1.07)), 0.92)
    _bump(nt, bsdf, W._math(nt, "ADD", fine, W._math(nt, "MULTIPLY", broad, 2.0)), 0.35, 0.02)


def _masonry(long, tall, joint, uneven, bump):
    """Courses of brick or cut stone with their joints."""
    def make(m):
        nt, bsdf = W._nodes(m)
        flat, _co, _p = _flat(nt)
        pos = W._node(nt, "ShaderNodeNewGeometry").outputs["Position"]
        warp = W._node(nt, "ShaderNodeTexNoise", {"Vector": pos, "Scale": 2.2, "Detail": 3.0})
        off = W._node(nt, "ShaderNodeVectorMath", {0: W._node(nt, "ShaderNodeVectorMath", {0: next(s for s in warp.outputs if s.type == "RGBA"), 1: (0.5, 0.5, 0.5)}, operation="SUBTRACT").outputs[0], "Scale": uneven}, operation="SCALE").outputs[0]
        at = W._node(nt, "ShaderNodeVectorMath", {0: flat, 1: off}, operation="ADD").outputs[0]
        b = W._node(nt, "ShaderNodeTexBrick", {"Vector": at, "Color1": (0.42, 0.42, 0.42, 1), "Color2": (1.0, 1.0, 1.0, 1), "Mortar": (0.86, 0.86, 0.86, 1), "Scale": 1.0, "Mortar Size": joint, "Mortar Smooth": 0.3, "Brick Width": long, "Row Height": tall})
        b.offset = 0.5
        grey = W._node(nt, "ShaderNodeSeparateXYZ", {"Vector": b.outputs["Color"]}).outputs[0]
        fine = _noise(nt, pos, 11.0, 7.0, 0.68)
        broad = _noise(nt, pos, 0.7, 5.0)
        f = W._math(nt, "MULTIPLY", W._math(nt, "MULTIPLY", _range(nt, grey, 0.4, 1.0, 0.72, 1.28), _range(nt, fine, 0.3, 0.7, 0.72, 1.26)), _range(nt, broad, 0.3, 0.7, 0.74, 1.18))
        _finish(nt, bsdf, f, 0.88)
        height = W._math(nt, "SUBTRACT", W._math(nt, "MULTIPLY", fine, 0.35), b.outputs["Fac"])
        _bump(nt, bsdf, height, 0.55, bump)
    return make


def _oak(upright):
    """Planed wood indoors: grain along x, or up a piece that stands, with a little polish."""
    def make(m):
        nt, bsdf = W._nodes(m)
        at = W._node(nt, "ShaderNodeTexCoord").outputs["Object"]
        grain = _noise(nt, W._node(nt, "ShaderNodeMapping", {"Vector": at, "Scale": (17.0, 17.0, 0.8) if upright else (0.8, 17.0, 17.0)}).outputs[0], 2.0, 8.0, 0.65)
        broad = _noise(nt, at, 1.3, 3.0)
        _finish(nt, bsdf, W._math(nt, "MULTIPLY", _range(nt, grain, 0.3, 0.7, 0.62, 1.34), _range(nt, broad, 0.3, 0.7, 0.86, 1.14)), _range(nt, grain, 0.3, 0.7, 0.36, 0.52))
        _bump(nt, bsdf, grain, 0.16, 0.003)
    return make


def _fabric(m):
    """Woven cloth and wool, with a soft edge to its light."""
    nt, bsdf = W._nodes(m)
    at = W._node(nt, "ShaderNodeTexCoord").outputs["Object"]
    fine, broad = _noise(nt, at, 160.0, 2.0), _noise(nt, at, 4.0, 4.0)
    _finish(nt, bsdf, W._math(nt, "MULTIPLY", _range(nt, fine, 0.3, 0.7, 0.8, 1.2), _range(nt, broad, 0.3, 0.7, 0.88, 1.1)), 0.95)
    bsdf.inputs["Sheen Weight"].default_value = 0.25
    _bump(nt, bsdf, W._math(nt, "ADD", W._math(nt, "MULTIPLY", fine, 0.12), broad), 0.4, 0.012)


def _shine(rough):
    def make(m):
        nt, bsdf = W._nodes(m)
        n = _noise(nt, W._node(nt, "ShaderNodeTexCoord").outputs["Object"], 6.0, 4.0)
        _finish(nt, bsdf, _range(nt, n, 0.3, 0.7, 0.9, 1.08), rough)
    return make


def _lime(m):
    """Limewash indoors, where no rain runs down it."""
    nt, bsdf = W._nodes(m)
    pos = W._node(nt, "ShaderNodeNewGeometry").outputs["Position"]
    broad, fine = _noise(nt, pos, 0.9, 5.0), _noise(nt, pos, 12.0, 6.0, 0.7)
    _finish(nt, bsdf, W._math(nt, "MULTIPLY", _range(nt, broad, 0.3, 0.7, 0.93, 1.05), _range(nt, fine, 0.3, 0.7, 0.96, 1.03)), 0.9)
    _bump(nt, bsdf, W._math(nt, "ADD", W._math(nt, "MULTIPLY", fine, 0.4), broad), 0.25, 0.012)


def _bulb(m):
    """A lamp that lights its room, in the colour it was given."""
    nt, bsdf = W._nodes(m)
    colour = W._node(nt, "ShaderNodeAttribute", attribute_name="tint").outputs["Color"]
    nt.links.new(colour, bsdf.inputs["Base Color"])
    nt.links.new(colour, bsdf.inputs["Emission Color"])
    bsdf.inputs["Emission Strength"].default_value = 260.0


def _shade(m):
    """A lampshade with its lamp lit, bright enough to light what is near it."""
    nt, bsdf = W._nodes(m)
    colour = W._node(nt, "ShaderNodeAttribute", attribute_name="tint").outputs["Color"]
    nt.links.new(colour, bsdf.inputs["Base Color"])
    nt.links.new(colour, bsdf.inputs["Emission Color"])
    bsdf.inputs["Emission Strength"].default_value = 9.0


def _paper(m):
    """Paper in a frame: it lets daylight through but nothing can be seen behind it."""
    nt, bsdf = W._nodes(m)
    out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
    fibre = _noise(nt, W._node(nt, "ShaderNodeTexCoord").outputs["Object"], 14.0, 6.0, 0.7)
    _finish(nt, bsdf, _range(nt, fibre, 0.3, 0.7, 0.9, 1.08), 0.9)
    through = W._node(nt, "ShaderNodeBsdfTranslucent", {"Color": (0.86, 0.76, 0.58, 1)})
    mix = W._node(nt, "ShaderNodeMixShader", {0: 0.6, 1: bsdf.outputs[0], 2: through.outputs[0]})
    nt.links.new(mix.outputs[0], out.inputs["Surface"])


def _tile(m):
    nt, bsdf = W._nodes(m)
    pos = W._node(nt, "ShaderNodeNewGeometry").outputs["Position"]
    fine, broad = _noise(nt, pos, 14.0, 6.0, 0.65), _noise(nt, pos, 0.55, 5.0)
    _finish(nt, bsdf, W._math(nt, "MULTIPLY", _range(nt, fine, 0.3, 0.7, 0.7, 1.3), _range(nt, broad, 0.3, 0.7, 0.68, 1.3)), _range(nt, fine, 0.3, 0.7, 0.42, 0.72))
    _bump(nt, bsdf, fine, 0.3, 0.008)


def _adobe(m):
    """Earth plaster smoothed by hand: soft lumps, bits of straw, darker near nothing in particular."""
    nt, bsdf = W._nodes(m)
    pos = W._node(nt, "ShaderNodeNewGeometry").outputs["Position"]
    broad, mid, fine = _noise(nt, pos, 0.55, 4.0), _noise(nt, pos, 2.6, 4.0, 0.5), _noise(nt, pos, 26.0, 6.0, 0.7)
    fleck = _noise(nt, W._node(nt, "ShaderNodeMapping", {"Vector": pos, "Scale": (14.0, 14.0, 60.0)}).outputs[0], 1.5, 2.0)
    f = W._math(nt, "MULTIPLY", _range(nt, broad, 0.3, 0.7, 0.82, 1.14), _range(nt, fine, 0.3, 0.7, 0.86, 1.12))
    _finish(nt, bsdf, W._math(nt, "MULTIPLY", f, _range(nt, fleck, 0.68, 0.76, 1.0, 1.28)), 0.95)
    _bump(nt, bsdf, W._math(nt, "ADD", W._math(nt, "MULTIPLY", mid, 3.0), W._math(nt, "MULTIPLY", fine, 0.4)), 0.5, 0.03)


def _sheet(m):
    """Coated sheet metal with streaks where rain has run down it."""
    nt, bsdf = W._nodes(m)
    pos = W._node(nt, "ShaderNodeNewGeometry").outputs["Position"]
    broad, fine = _noise(nt, pos, 0.8, 6.0, 0.65), _noise(nt, pos, 18.0, 5.0, 0.6)
    _finish(nt, bsdf, W._math(nt, "MULTIPLY", _range(nt, broad, 0.3, 0.7, 0.66, 1.2), _range(nt, fine, 0.3, 0.7, 0.92, 1.08)), _range(nt, broad, 0.3, 0.7, 0.62, 0.34))
    bsdf.inputs["Metallic"].default_value = 0.6
    _bump(nt, bsdf, fine, 0.08, 0.004)


def _panels(m):
    """Fitted plates: large, even, with thin dark seams, each a shade different from the next."""
    nt, bsdf = W._nodes(m)
    flat, _co, _p = _flat(nt)
    pos = W._node(nt, "ShaderNodeNewGeometry").outputs["Position"]
    b = W._node(nt, "ShaderNodeTexBrick", {"Vector": flat, "Color1": (0.7, 0.7, 0.7, 1), "Color2": (1.0, 1.0, 1.0, 1), "Mortar": (0.0, 0.0, 0.0, 1), "Scale": 1.0, "Mortar Size": 0.006, "Mortar Smooth": 0.2, "Brick Width": 1.25, "Row Height": 0.8})
    b.offset = 0.5
    grey = W._node(nt, "ShaderNodeSeparateXYZ", {"Vector": b.outputs["Color"]}).outputs[0]
    broad = _noise(nt, pos, 1.6, 6.0, 0.7)
    _finish(nt, bsdf, W._math(nt, "MULTIPLY", _range(nt, grey, 0.0, 1.0, 0.25, 1.08), _range(nt, broad, 0.3, 0.7, 0.88, 1.06)), _range(nt, broad, 0.3, 0.7, 0.5, 0.34))
    _bump(nt, bsdf, W._math(nt, "SUBTRACT", 1.0, b.outputs["Fac"]), 0.6, 0.008)


def _straw(m):
    nt, bsdf = W._nodes(m)
    co = W._node(nt, "ShaderNodeTexCoord").outputs["Object"]
    fine = _noise(nt, W._node(nt, "ShaderNodeMapping", {"Vector": co, "Scale": (30.0, 5.0, 5.0)}).outputs[0], 1.5, 6.0, 0.7)
    broad = _noise(nt, co, 0.7, 5.0)
    _finish(nt, bsdf, W._math(nt, "MULTIPLY", _range(nt, fine, 0.32, 0.68, 0.45, 1.5), _range(nt, broad, 0.3, 0.7, 0.7, 1.22)), 0.95)
    _bump(nt, bsdf, fine, 0.9, 0.03)


def _cloth(m):
    nt, bsdf = W._nodes(m)
    pos = W._node(nt, "ShaderNodeNewGeometry").outputs["Position"]
    n = _noise(nt, pos, 2.5, 5.0)
    _finish(nt, bsdf, _range(nt, n, 0.3, 0.7, 0.78, 1.12), 0.9)
    _bump(nt, bsdf, n, 0.4, 0.05)


def _metal(m):
    nt, bsdf = W._nodes(m)
    n = _noise(nt, W._node(nt, "ShaderNodeNewGeometry").outputs["Position"], 9.0, 5.0)
    _finish(nt, bsdf, _range(nt, n, 0.3, 0.7, 0.75, 1.2), 0.38)
    bsdf.inputs["Metallic"].default_value = 0.85


def _glass(m):
    """A window pane: the room behind shows, and the sky shows in it more at a low angle."""
    nt, bsdf = W._nodes(m)
    out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
    bsdf.inputs["Base Color"].default_value = (0.02, 0.025, 0.03, 1)
    bsdf.inputs["Roughness"].default_value = 0.05
    bsdf.inputs["Metallic"].default_value = 0.0
    n = _noise(nt, W._node(nt, "ShaderNodeNewGeometry").outputs["Position"], 1.7, 2.0)
    b = W._node(nt, "ShaderNodeBump", {"Height": n, "Strength": 0.12, "Distance": 0.05})  # old panes are not quite flat
    nt.links.new(b.outputs[0], bsdf.inputs["Normal"])
    fres = W._node(nt, "ShaderNodeFresnel", {"IOR": 1.5}).outputs[0]
    clear = W._node(nt, "ShaderNodeBsdfTransparent", {"Color": (0.72, 0.78, 0.76, 1)})
    mix = W._node(nt, "ShaderNodeMixShader", {0: W._math(nt, "ADD", W._math(nt, "MULTIPLY", fres, 1.6), 0.14), 1: clear.outputs[0], 2: bsdf.outputs[0]})
    nt.links.new(mix.outputs[0], out.inputs["Surface"])


def _glow(m):
    """Paper or a room with a lamp behind it."""
    nt, bsdf = W._nodes(m)
    n = _noise(nt, W._node(nt, "ShaderNodeNewGeometry").outputs["Position"], 1.1, 3.0)
    colour = W._node(nt, "ShaderNodeAttribute", attribute_name="tint").outputs["Color"]
    nt.links.new(colour, bsdf.inputs["Base Color"])
    nt.links.new(colour, bsdf.inputs["Emission Color"])
    nt.links.new(_range(nt, n, 0.25, 0.75, 0.9, 2.2), bsdf.inputs["Emission Strength"])
    bsdf.inputs["Roughness"].default_value = 0.8


def _paving(m):
    nt, bsdf = W._nodes(m)
    pos = W._node(nt, "ShaderNodeNewGeometry").outputs["Position"]
    fine, broad = _noise(nt, pos, 16.0, 6.0, 0.65), _noise(nt, pos, 0.4, 5.0)
    flat = W._node(nt, "ShaderNodeMapping", {"Vector": pos, "Scale": (1.0, 1.35, 0.0)}).outputs[0]  # setts, a little longer one way
    joint = W._node(nt, "ShaderNodeTexVoronoi", {"Vector": flat, "Scale": 5.2, "Randomness": 0.62}, feature="DISTANCE_TO_EDGE").outputs["Distance"]
    each = W._node(nt, "ShaderNodeSeparateXYZ", {"Vector": W._node(nt, "ShaderNodeTexVoronoi", {"Vector": flat, "Scale": 5.2, "Randomness": 0.62}).outputs["Color"]}).outputs["X"]
    stone = W._math(nt, "MULTIPLY", _range(nt, each, 0.0, 1.0, 0.68, 1.4), _range(nt, joint, 0.015, 0.07, 0.3, 1.0))
    _finish(nt, bsdf, W._math(nt, "MULTIPLY", stone, W._math(nt, "MULTIPLY", _range(nt, fine, 0.3, 0.7, 0.82, 1.18), _range(nt, broad, 0.3, 0.7, 0.72, 1.2))), _range(nt, broad, 0.3, 0.7, 0.55, 0.9))
    _bump(nt, bsdf, W._math(nt, "ADD", _range(nt, joint, 0.0, 0.13, 0.0, 1.0), W._math(nt, "MULTIPLY", fine, 0.25)), 0.7, 0.025)


MATERIALS = {"timber": _wood(0.62, 0.18, False), "timber_upright": _wood(0.62, 0.18, True), "board": _wood(0.78, 0.3, False), "board_upright": _wood(0.78, 0.3, True), "wall": _plaster, "masonry": _masonry(0.62, 0.29, 0.012, 0.035, 0.025), "brick": _masonry(0.235, 0.075, 0.007, 0.006, 0.01),
             "tile": _tile, "adobe": _adobe, "sheet": _sheet, "panel": _panels, "straw": _straw, "cloth": _cloth, "gilt": _metal, "glass": _glass, "glow": _glow, "paving": _paving,
             "oak": _oak(False), "oak_upright": _oak(True), "fabric": _fabric, "glaze": _shine(0.16), "enamel": _shine(0.3), "paper": _paper, "lime": _lime, "bulb": _bulb, "shade": _shade}
