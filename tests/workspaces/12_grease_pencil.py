W = "Grease Pencil"
LINE = [{"points": [[0, 0], [0.5, 0.2], [1, 0]], "radius": 0.02}]


def drawing():
    T("gp_new", name="Ink")
    T("gp_draw", object="Ink", frame=1, strokes=LINE)
    return "grease_pencils/" + T("describe", target="grease_pencils")["items"][0]


def point(data, i=0, what="position", prop="vector"):
    return val(f"{data}/layers/0/frames/0/drawing/attributes/{what}/data/{i}", prop)


@task(W, "Draw lines, boxes, circles, arcs and many-sided shapes", "PAINT_GREASE_PENCIL line", "PAINT_GREASE_PENCIL polyline", "PAINT_GREASE_PENCIL arc",
      "PAINT_GREASE_PENCIL curve", "PAINT_GREASE_PENCIL box", "PAINT_GREASE_PENCIL circle", "PAINT_GREASE_PENCIL brush", "brush GPENCIL DRAW")
def _():
    T("gp_new", name="Ink")
    T("gp_draw", object="Ink", strokes=LINE + [{"shape": s, "center": [0, 0], "size": [1, 1]} for s in ("rect", "ellipse", "polygon", "arc")])
    assert T("gp_info", object="Ink")


@task(W, "Colour and fill drawings", "PAINT_GREASE_PENCIL Fill", "brush GPENCIL FILL")
def _():
    T("gp_new", name="Ink")
    T("gp_material", object="Ink", material="Skin", color=[0, 0, 0], fill=True, fill_color=[1, 0.7, 0.5])
    T("gp_draw", object="Ink", strokes=[{"shape": "ellipse", "center": [0, 0], "size": [1, 1], "material": "Skin", "fill": True}])
    near(val("materials/Skin/grease_pencil", "fill_color")[:3], [1, 0.7, 0.5])
    assert val("materials/Skin/grease_pencil", "show_fill")


@task(W, "Work in layers: order, opacity, blend, tint, hide, lights")
def _():
    drawing()
    T("gp_layer", object="Ink", layer="Colour", order="bottom", opacity=0.5, blend_mode="MULTIPLY", tint_color=[1, 0, 0], tint_factor=0.5)
    assert len(T("gp_info", object="Ink")["layers"]) == 2


@task(W, "Animate frame by frame: copy, move, delete, clear")
def _():
    drawing()
    layer = T("gp_info", object="Ink")["layers"][0]["name"]
    T("gp_frames", object="Ink", layer=layer, action="copy", frame=1, to=5)
    T("gp_frames", object="Ink", layer=layer, action="move", frame=5, to=8)
    T("gp_frames", object="Ink", layer=layer, action="delete", frame=8)
    assert T("gp_info", object="Ink")["layers"][0]["frames"][0]["frame"] == 1 and len(T("gp_info", object="Ink")["layers"][0]["frames"]) == 1


@task(W, "Edit drawn points: move, rotate, scale, shear, round off, width", "EDIT_GREASE_PENCIL move", "EDIT_GREASE_PENCIL rotate", "EDIT_GREASE_PENCIL scale",
      "EDIT_GREASE_PENCIL shear", "EDIT_GREASE_PENCIL to_sphere", "EDIT_GREASE_PENCIL radius")
def _():
    data = drawing()
    for step, args in (("translate", {"value": [0.3, 0, 0]}), ("rotate", {"value": 0.5, "orient_axis": "Y"}), ("resize", {"value": [2, 2, 2]}), ("shear", {"angle": 0.4, "orient_axis": "Y", "orient_axis_ortho": "X"}),
                       ("tosphere", {"value": 1.0})):
        before = [point(data, i) for i in range(3)]
        op(f"transform.{step}", ["Ink"], "EDIT_GREASE_PENCIL", "all", **args)
        assert before != [point(data, i) for i in range(3)], step
    before = point(data, 0, "radius", "value")
    op("transform.transform", ["Ink"], "EDIT_GREASE_PENCIL", "all", mode="CURVE_SHRINKFATTEN", value=[2, 0, 0, 0])
    assert point(data, 0, "radius", "value") != before


@task(W, "Smooth, simplify, split, join and reorder strokes")
def _():
    data = drawing()
    before = point(data, 1)
    op("grease_pencil.stroke_smooth", ["Ink"], "EDIT_GREASE_PENCIL", "all", iterations=5)
    assert point(data, 1) != before
    op("grease_pencil.stroke_subdivide", ["Ink"], "EDIT_GREASE_PENCIL", "all", number_cuts=3)
    op("grease_pencil.stroke_simplify", ["Ink"], "EDIT_GREASE_PENCIL", "all")
    op("grease_pencil.cyclical_set", ["Ink"], "EDIT_GREASE_PENCIL", "all")


@task(W, "Fill in the drawings between two key drawings", "PAINT_GREASE_PENCIL interpolate", "EDIT_GREASE_PENCIL interpolate")
def _():
    drawing()
    T("gp_draw", object="Ink", frame=11, strokes=[{"points": [[0, 1], [0.5, 1.2], [1, 1]], "radius": 0.02}])
    put("scene", frame_current=6)
    op("grease_pencil.interpolate_sequence", ["Ink"], "EDIT_GREASE_PENCIL", "all")
    assert T("gp_info", object="Ink")["layers"][0]["frames"][1]["frame"] not in (1, 11)


@task(W, "Delete strokes and redraw a frame")
def _():
    data = drawing()
    op("grease_pencil.delete", ["Ink"], "EDIT_GREASE_PENCIL", "all")
    T("gp_draw", object="Ink", frame=1, replace=True, strokes=LINE)
    near(point(data, 2), [1, 0, 0], 0.01)


@task(W, "Add effects: build, noise, outline, dash, thickness, mirror, array, line art")
def _():
    drawing()
    for kind in ("thickness", "smooth", "noise", "build", "outline", "dash", "simplify", "subdivide", "tint", "offset", "array", "mirror"):
        T("gp_modifier", object="Ink", kind=kind)
    assert T("describe", target="objects/Ink/modifiers")["n"] == 12


@task(W, "Turn a picture or a model into a drawing, and a drawing into curves or mesh")
def _():
    cube()
    op("object.convert", ["Cube"], target="GREASEPENCIL")
    assert "GREASEPENCIL" in {o["type"] for o in names().values()}


@task(W, "Recolour whole strokes")
def _():
    data = drawing()
    put("scene/tool_settings/gpencil_vertex_paint/unified_paint_settings", color=[1, 0, 0])
    op("grease_pencil.vertex_color_set", ["Ink"], "VERTEX_GREASE_PENCIL")
    assert point(data, 0, "vertex_color", "color")[0] > 0.9


@task(W, "Bind a drawing to a skeleton with weights")
def _():
    drawing(), rig()
    T("run_op", op="object.parent_set", objects=["Rig", "Ink"], props={"type": "ARMATURE_AUTO"})
    assert "Rig" in str(val("objects/Ink", "parent"))


def rake(**kw):
    """Three straight lines of 41 points across the front, from x -1 to 1 at z -0.2, 0 and 0.2."""
    T("gp_new", name="Ink")
    T("gp_material", object="Ink", material="Plain", color=[0, 0, 0])
    T("gp_draw", object="Ink", frame=1, strokes=[{"points": [[-1 + i / 20, z] for i in range(41)], "radius": 0.02, "opacity": 0.6, **kw} for z in (-0.2, 0, 0.2)])
    return "grease_pencils/" + T("describe", target="grease_pencils")["items"][0] + "/layers/0/frames/0/drawing/attributes/"


def rub(mode, brush, path, **kw):
    r = T("brush_stroke", object="Ink", mode=mode, brush=brush, radius=0.3, strength=kw.pop("strength", 1), strokes=[{"path": path}], **kw)
    assert "warning" not in r, (brush, r)
    return r


def far_side(before, after, at):
    return max(math.dist(p, q) for p, q, x in zip(before, after, at) if x[0] > 0.6)


for title, name, kind in (("Grab part of a line and pull it", "Grab", "GRAB"), ("Push lines along the stroke", "Pull", "PUSH"), ("Pinch lines together", "Pinch", "PINCH"),
                          ("Twist lines around a point", "Twist", "TWIST"), ("Shake lines at random", "Randomize", "RANDOMIZE")):
    def _(name=name):
        d = rake()
        before = column(d + "position/data", "vector")
        for _ in range(1 if name in ("Grab", "Pull", "Randomize") else 5):
            rub("gp_sculpt", name, {"Grab": [[-0.3, 0, 0], [-0.3, 0, 0.2]], "Pull": [[-0.3, 0, 0], [-0.3, 0, 0.2]], "Randomize": [[-0.4, 0, 0], [-0.2, 0, 0]]}.get(name, [[-0.3, 0, 0.02]]))
        after = column(d + "position/data", "vector")
        near_ = [i for i, p in enumerate(before) if math.dist(p, (-0.3, 0, 0)) < 0.25]
        assert max(math.dist(before[i], after[i]) for i in near_) > 0.005 and far_side(before, after, before) == 0
        spread_ = lambda ps: max(ps[i][2] for i in near_) - min(ps[i][2] for i in near_)
        if name in ("Grab", "Pull"):
            assert sum(after[i][2] - before[i][2] for i in near_) / len(near_) > 0.02
        if name == "Pinch":
            assert spread_(after) < spread_(before)
        if name == "Twist":
            left, right = [[after[i][2] - before[i][2] for i in near_ if before[i][2] == 0 and (before[i][0] < -0.35) == s and before[i][0] != -0.3] for s in (True, False)]
            assert sum(left) * sum(right) < 0, (left, right)
        if name == "Randomize":
            assert len({round(after[i][2] - before[i][2], 3) for i in near_}) > 5
    task(W, title, f"brush GPENCIL_SCULPT {kind}", *(["SCULPT_GREASE_PENCIL brush"] if name == "Grab" else []))(_)


@task(W, "Smooth a shaky line with a brush", "brush GPENCIL_SCULPT SMOOTH")
def _():
    T("gp_new", name="Ink")
    T("gp_draw", object="Ink", frame=1, strokes=[{"points": [[-1 + i / 20, 0.03 * (i % 2)] for i in range(41)]}])
    d = "grease_pencils/" + T("describe", target="grease_pencils")["items"][0] + "/layers/0/frames/0/drawing/attributes/"

    def shake():
        z = [v[2] for v in column(d + "position/data", "vector")]
        return [abs(a - b) for a, b in zip(z, z[1:])]

    before = shake()
    for _ in range(4):
        rub("gp_sculpt", "Smooth", [[-0.4, 0, 0], [0.1, 0, 0]])
    after = shake()
    assert after[16] < 0.4 * before[16] and after[-1] == before[-1], (before[16], after[16])


@task(W, "Thicken lines and strengthen their ink with a brush", "brush GPENCIL_SCULPT THICKNESS", "brush GPENCIL_SCULPT STRENGTH")
def _():
    d = rake()
    for name, what in (("Thickness", "radius"), ("Strength", "opacity")):
        before = column(d + f"{what}/data", "value")
        rub("gp_sculpt", name, [[-0.5, 0, 0], [0, 0, 0]])
        after = column(d + f"{what}/data", "value")
        assert after[41 + 15] > before[41 + 15] and after[41 + 40] == before[41 + 40], name


@task(W, "Stamp copies of a drawing with a brush", "SCULPT_GREASE_PENCIL clone", "brush GPENCIL_SCULPT CLONE")
def _():
    d = rake()
    T("brush_stroke", object="Ink", mode="gp_sculpt", brush="Clone", radius=0.3, strokes=[{"path": [[0, 0, 1.5]], "clone_from": [0, 0, 0]}])
    p = column(d + "position/data", "vector")
    assert len(p) == 6 * 41
    near(sum(v[2] for v in p[123:]) / 123, 1.5, 0.02)


@task(W, "Paint, replace, blur, average and smear colour along lines", "VERTEX_GREASE_PENCIL *", "brush GPENCIL_VERTEX *", "brush GPENCIL TINT")
def _():
    d = rake()
    colour = lambda: column(d + "vertex_color/data", "color")[41:82]
    rub("gp_vertex", "Paint", [[-0.5, 0, 0]], color=[1, 0, 0])
    c = colour()
    near(c[10][:3], [1, 0, 0], 0.05)
    assert c[40][3] == 0 and c[10][3] > 0.9
    rub("gp_vertex", "Smear", [[-0.4, 0, 0], [0.2, 0, 0]])
    assert colour()[20][3] > c[20][3]
    rub("gp_vertex", "Replace", [[-0.5, 0, 0]], color=[0, 0, 1])
    near(colour()[10][:3], [0, 0, 1], 0.05)
    rough = lambda c_: max(abs(a[3] - b[3]) + abs(a[2] - b[2]) for a, b in zip(c_[9:24], c_[10:25]))
    before = rough(colour())
    for _ in range(3):
        rub("gp_vertex", "Blur", [[-0.5, 0, 0], [0.3, 0, 0]])
    assert rough(colour()) < before
    before = colour()
    rub("gp_vertex", "Average", [[-0.25, 0, 0], [-0.15, 0, 0]])
    var = lambda c_: max(x[3] for x in c_[13:20]) - min(x[3] for x in c_[13:20])
    assert var(colour()) <= var(before) and colour() != before
    rub("gp_draw", "Tint", [[0.6, 0, 0]], color=[0, 1, 0])
    c = colour()[32]
    assert c[1] > 0.5 > c[0]


@task(W, "Paint, blur, average and smear weights along lines", "WEIGHT_GREASE_PENCIL *", "brush GPENCIL_WEIGHT *")
def _():
    rake()
    r = rub("gp_weight", "Paint", [[-0.5, 0, 0]], group="Hold", weight=1)
    near(r["largest_change"], 1, 0.02)
    assert "Hold" in T("describe", target="objects/Ink/vertex_groups")["items"]
    near(rub("gp_weight", "Smear", [[-0.4, 0, 0], [0.2, 0, 0]], group="Hold")["largest_change"], 0.6, 0.4)
    assert rub("gp_weight", "Blur", [[-0.3, 0, 0], [0.2, 0, 0]], group="Hold")["largest_change"] > 0.01
    assert rub("gp_weight", "Average", [[-0.2, 0, 0]], group="Hold")["largest_change"] > 0.01


@task(W, "Rub out part of a line", "PAINT_GREASE_PENCIL Erase", "brush GPENCIL ERASE")
def _():
    d = rake()
    rub("gp_draw", "Eraser Hard", [[0, 0, -0.1], [0, 0, 0.1]])
    p = column(d + "position/data", "vector")
    assert not any(math.dist(v, (0, 0, 0)) < 0.25 for v in p) and any(abs(v[0]) > 0.5 for v in p)
    near(max(v[0] for v in p), 1, 1e-3)
    T("brush_shape", object="Ink", action="erase", shape="box", points=[[0.4, 0, -1], [2, 0, 1]])
    assert max(v[0] for v in column(d + "position/data", "vector")) < 0.42


@task(W, "Trim or carve lines where they cross", "PAINT_GREASE_PENCIL trim", "PAINT_GREASE_PENCIL carver")
def _():
    for action in ("trim_lines", "carve_lines"):
        T("reset_scene")
        T("gp_new", name="Ink")
        T("gp_draw", object="Ink", frame=1, strokes=[{"points": [[-1 + i / 10, 0] for i in range(21)]}, {"points": [[0.45, -1 + i / 10] for i in range(21)]}])
        d = "grease_pencils/" + T("describe", target="grease_pencils")["items"][0] + "/layers/0/frames/0/drawing/attributes/position/data"
        T("brush_shape", object="Ink", action=action, shape="lasso", points=[[0.7, 0, -0.1], [0.9, 0, -0.1], [0.9, 0, 0.1], [0.7, 0, 0.1]])
        p = column(d, "vector")
        flat = [v[0] for v in p if abs(v[2]) < 1e-4 and abs(v[0] - 0.45) > 1e-3]
        assert min(flat) < -0.99, action
        if action == "trim_lines":
            assert max(flat) < 0.46, "the piece beyond the crossing should go"
        else:
            ends = sorted(x for x in flat if x > 0.65)
            assert any(b - a > 0.05 and abs(b - a - 0.1) > 0.01 and 0.7 < a < b < 0.9 for a, b in zip(ends, ends[1:])), ends


@task(W, "Turn and place a fill's texture along a line", "EDIT_GREASE_PENCIL texture_gradient")
def _():
    T("gp_new", name="Ink")
    T("gp_material", object="Ink", material="Fill", color=[0, 0, 0], fill_color=[1, 0, 0])
    T("gp_draw", object="Ink", frame=1, strokes=[{"shape": "rect", "center": [0, 0], "size": [1, 1], "material": "Fill", "fill": True}])
    r = T("brush_shape", object="Ink", action="texture_gradient", points=[[-0.5, 0, -0.5], [0.5, 0, 0.5]])
    assert r["changed"], r


gap(W, "Bend drawings, and edit curve handles with the pen", "These need a mouse drag; no tool stands in for one yet.", "EDIT_GREASE_PENCIL bend", "EDIT_GREASE_PENCIL pen", by_hand=True)
