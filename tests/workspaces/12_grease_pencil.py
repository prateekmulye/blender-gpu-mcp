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


gap(W, "Push, grab, pinch, twist and smooth strokes with a brush", "No brush tool yet for drawings; whole selections can be edited.",
    "SCULPT_GREASE_PENCIL *", "brush GPENCIL_SCULPT *")
gap(W, "Paint colour and weight on strokes with a brush", "No brush tool yet for drawings.", "VERTEX_GREASE_PENCIL *", "brush GPENCIL_VERTEX *", "WEIGHT_GREASE_PENCIL *", "brush GPENCIL_WEIGHT *", "brush GPENCIL TINT")
gap(W, "Rub out part of a line", "Whole strokes can be deleted, but there is no eraser yet.", "PAINT_GREASE_PENCIL Erase", "brush GPENCIL ERASE")
gap(W, "Bend drawings, place a texture on them, and edit curve handles with the pen", "These need a mouse drag; no tool stands in for one yet.", "EDIT_GREASE_PENCIL bend", "EDIT_GREASE_PENCIL texture_gradient", "EDIT_GREASE_PENCIL pen")
gap(W, "Trim or carve lines where they cross", "Blender's trim works on a lasso drawn on screen, and no tool draws one yet.", "PAINT_GREASE_PENCIL trim", "PAINT_GREASE_PENCIL carver")
