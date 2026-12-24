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


def board(size=64, **kw):
    """A square facing the front, 2 m wide, whose picture lies on it without turning."""
    op("mesh.primitive_plane_add", size=2, rotation=[math.pi / 2, 0, 0])
    T("paint_canvas", object="Plane", image="Paint", width=size, color=[0, 0, 0], **kw)


def brush(name, path, picture="Paint", **kw):
    r = T("brush_stroke", object="Plane", mode="image", brush=name, image=picture, radius=kw.pop("radius", 0.3), strength=kw.pop("strength", 1), strokes=[{"path": path, **kw.pop("each", {})}], **kw)
    assert "warning" not in r, (name, r)


def look(picture="Paint"):
    """The picture as saved: rows from the top. x and z from -1 to 1 lie on it left to right and bottom to top."""
    T("paint_canvas", action="save", image=picture, output="look.png")
    rows_ = pixels("look.png")
    n_ = len(rows_)
    return lambda x, z: rows_[min(n_ - 1, int((1 - z) / 2 * n_))][min(n_ - 1, int((x + 1) / 2 * n_))]


@task(W, "Paint, fill and erase on the model", "PAINT_TEXTURE brush", "PAINT_TEXTURE fill", "IMAGE PAINT brush", "IMAGE PAINT fill", "brush IMAGE DRAW", "brush IMAGE FILL")
def _():
    board()
    brush("Paint Hard", [[-0.5, 0, 0.5], [0.5, 0, 0.5]], color=[1, 0, 0])
    at = look()
    near(at(0, 0.5)[:3], [1, 0, 0], 0.02)
    near(at(0, -0.5)[:3], [0, 0, 0], 0.02)
    near(at(0.9, 0.5)[:3], [0, 0, 0], 0.02)
    brush("Fill", [[0, 0, 0]], color=[0, 0, 1])
    at = look()
    near(at(0, -0.5)[:3], [0, 0, 1], 0.02)
    brush("Erase Hard", [[0, 0, -0.5]])
    assert look()(0, -0.5)[3] < 0.02


@task(W, "Soften, smear and clone paint on the model", "PAINT_TEXTURE soften", "PAINT_TEXTURE smear", "PAINT_TEXTURE clone", "IMAGE PAINT soften", "IMAGE PAINT smear", "IMAGE PAINT clone",
      "brush IMAGE SOFTEN", "brush IMAGE SMEAR", "brush IMAGE CLONE")
def _():
    board()
    brush("Paint Hard", [[-0.5, 0, 0]], color=[1, 0, 0])
    row = lambda at: [at(-0.5 + k / 32, 0)[0] for k in range(6, 14)]
    step = lambda r: max(abs(a - b) for a, b in zip(r, r[1:]))
    sharp = look()
    assert sharp(0, 0)[0] < 0.02
    for k in range(4):
        brush("Blur", [[-0.2, 0, -0.1], [-0.2, 0, 0.1]], radius=0.2)
    assert step(row(look())) < 0.9 * step(row(sharp)), (row(sharp), row(look()))
    brush("Smear", [[-0.5, 0, 0], [0.1, 0, 0]])
    assert look()(-0.1, 0)[0] > 0.3
    brush("Clone", [[0.5, 0, 0.6]], each={"clone_from": [-0.5, 0, 0]})
    near(look()(0.5, 0.6)[:3], [1, 0, 0], 0.05)


@task(W, "Paint through a stencil, and paint the stencil itself", "PAINT_TEXTURE mask", "IMAGE PAINT mask", "brush IMAGE MASK")
def _():
    board()
    T("paint_canvas", action="picture", image="Hole", width=64, color=[1, 1, 1])
    brush("Mask", [[0, 0, 0.5]], stencil="Hole", each={"weight": 0, "invert": False})
    s = look("Hole")
    assert abs(s(0, 0.5)[0] - s(0, -0.5)[0]) > 0.5, (s(0, 0.5), s(0, -0.5))
    brush("Paint Hard", [[0, 0, 0.5], [0, 0, -0.5]], color=[0, 1, 0], stencil="Hole")
    at = look()
    assert abs(at(0, 0.5)[1] - at(0, -0.5)[1]) > 0.5, (at(0, 0.5), at(0, -0.5))


@task(W, "Paint in layers with opacity and blending")
def _():
    board()
    brush("Fill", [[0, 0, 0]], color=[1, 1, 1])
    T("paint_canvas", action="layer", object="Plane", image="Glaze", opacity=0.5, blend="multiply")
    brush("Paint Hard", [[0, 0, 0]], "Glaze", color=[1, 0, 0], radius=0.5)
    near(look()(0, 0)[:3], [1, 1, 1], 0.02)
    near(look("Glaze")(0, 0)[:3], [1, 0, 0], 0.02)
    mat = T("describe", target="objects/Plane", props=["active_material"])["props"]["active_material"]["value"]
    name = mat["ref"].split("/")[-1] if isinstance(mat, dict) else str(mat).split("/")[-1]
    put(f"materials/{name}/node_tree/nodes/Principled BSDF/inputs/Specular IOR Level", default_value=0)
    T("set_camera", projection="orthographic", location=[0, -5, 0], target=[0, 0, 0], ortho_scale=2)
    T("set_world", color=[1, 1, 1], strength=1)
    T("render", output="glaze.png", width=32, height=32, engine="cycles", samples=16, look="standard")
    px = pixels("glaze.png")
    mid, corner = px[16][16], px[2][2]
    linear = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    near(linear(mid[1]) / linear(corner[1]), 0.5, 0.06)
    near(linear(mid[0]) / linear(corner[0]), 1, 0.06)


@task(W, "Paint with a texture and a shaped brush")
def _():
    board()
    brush("Paint Hard", [[0, 0, 0]], color=[1, 1, 1], radius=0.8, mask_texture={"pattern": "voronoi", "noise_scale": 0.3, "mapping": "brush"})
    at = look()
    row = [at(x / 10, 0)[0] for x in range(-6, 7)]
    assert max(row) - min(row) > 0.2, row


@task(W, "Paint one stroke across several UDIM tiles")
def _():
    cube()
    T("uv_unwrap", objects=["Cube"], method="cube")
    T("udim_layout", objects=["Cube"], tiles=2)
    made = T("paint_canvas", object="Cube", image="Hero", width=64, tiles="auto", color=[0, 0, 0])
    assert made["tiles"] == [1001, 1002]
    T("brush_stroke", object="Cube", mode="image", brush="Paint Hard", radius=0.4, strength=1, color=[1, 0, 0],
      strokes=[{"path": [[-1, 0, 0], [-1, -1, 0], [1, -1, 0], [1, 1, 0], [-1, 1, 0]]}])
    files = T("paint_canvas", action="save", image="Hero", output="hero.png")["files"]
    assert len(files) == 2
    for f in ("hero.1001.png", "hero.1002.png"):
        red = sum(p[0] > 0.9 and p[1] < 0.1 for r in pixels(f) for p in r)
        assert red > 100, (f, red)


@task(W, "Paint and smear vertex colour with a brush", "PAINT_VERTEX brush", "PAINT_VERTEX smear", "brush VERTEX DRAW", "brush VERTEX SMEAR")
def _():
    op("mesh.primitive_grid_add", x_subdivisions=20, y_subdivisions=20, size=2)
    at = column("meshes/Grid/vertices", "co")
    paint = lambda b, path, **kw: T("brush_stroke", object="Grid", mode="vertex", brush=b, radius=0.4, strength=1, strokes=[{"path": path}], **kw)
    paint("Paint Hard", [[-0.5, 0, 0]], color=[1, 0, 0])
    green = lambda: [c[1] for c in column("meshes/Grid/color_attributes/Color/data", "color")]
    g = green()
    assert all((v < 0.05) == (math.dist(p[:2], (-0.5, 0)) < 0.35) for v, p in zip(g, at) if not 0.29 < math.dist(p[:2], (-0.5, 0)) < 0.41)
    paint("Smear", [[-0.5, 0, 0], [0.3, 0, 0]])
    carried = min(v for v, p in zip(green(), at) if p[0] > 0.05)
    assert carried < 0.9, f"the smear carries less colour along: {carried:.2f} of the way back to white, and it should be under 0.90"


seen(W, "Paint a model by projecting pictures from an image model", "tests/surface.py", 'assert min(held) > 26, held', ["surface_views", "surface_project"])
seen(W, "Add wear, dirt and growth in layers", "tests/surface.py", 'assert grown[0] < 0.1 and grown[0] < grown[1] < grown[2] and grown[2] > 0.3, grown', ["surface_material"])
seen(W, "Bake every map a game engine needs", "tests/surface.py", 'assert {"baseColorTexture", "metallicRoughnessTexture"} <= set(pbr) and {"normalTexture", "occlusionTexture", "emissiveTexture"} <= set(m), m', ["surface_bake"])
