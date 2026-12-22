W = "Texture Paint"


def painted(domain="POINT"):
    cube()
    op("geometry.color_attribute_add", ["Cube"], name="Col", domain=domain, data_type="FLOAT_COLOR", color=[0, 0, 0, 1])


def colors():
    return [val(f"meshes/Cube/color_attributes/Col/data/{i}", "color") for i in range(8)]


@task(W, "Fill a mesh with vertex colour")
def _():
    painted()
    put("scene/tool_settings/vertex_paint/unified_paint_settings", color=[1, 0, 0])
    op("paint.vertex_color_set", ["Cube"], "VERTEX_PAINT")
    near(colors()[0][:3], [1, 0, 0], 0.02)


@task(W, "Darken dents and corners with vertex colour")
def _():
    painted()
    op("paint.vertex_color_invert", ["Cube"], "VERTEX_PAINT")
    before = colors()
    op("paint.vertex_color_dirt", ["Cube"], "VERTEX_PAINT", dirt_angle=0.5)
    assert colors() != before


@task(W, "Smooth, invert and correct vertex colour", "PAINT_VERTEX blur", "PAINT_VERTEX average", "brush VERTEX BLUR", "brush VERTEX AVERAGE")
def _():
    painted("CORNER")
    put("meshes/Cube/color_attributes/Col/data/0", color=[1, 1, 1, 1])
    op("paint.vertex_color_smooth", ["Cube"], "VERTEX_PAINT")
    assert 0 < colors()[0][0] < 1


@task(W, "Bake a material's look into a picture on the model")
def _():
    T("add_primitive", kind="uv_sphere", name="High", size=2)
    T("add_primitive", kind="ico_sphere", name="Low", size=2)
    T("bake_normals", high="High", low="Low", output="n.png", size=64)
    assert (ws / "n.png").exists()


@task(W, "Use a picture as a texture on a model")
def _():
    cube()
    T("set_camera", location=[0, -6, 0], target=[0, 0, 0])
    T("render", output="tex.png", width=64, height=64, engine="workbench")
    T("uv_unwrap", objects=["Cube"], method="smart")
    T("uv_checker", objects=["Cube"], on=True)
    assert T("describe", target="images")["n"] >= 1


gap(W, "Paint on the model with a brush: draw, soften, smear, clone, fill, mask",
    "No brush tool yet. Blender's vertex and weight strokes run with nothing on screen, so one can be built; strokes on a picture still need a test.",
    "PAINT_TEXTURE *", "IMAGE PAINT *", "PAINT_VERTEX brush", "PAINT_VERTEX smear", "brush IMAGE *", "brush VERTEX DRAW", "brush VERTEX SMEAR")
gap(W, "Paint with layers, stencils and textures", "Needs the brush tool first.")
later(W, "Paint a model by projecting pictures from an image model", 88, "surface_project")
later(W, "Add wear, dirt and growth in layers", 88, "surface_material")
later(W, "Bake every map a game engine needs", 88, "surface_bake")
