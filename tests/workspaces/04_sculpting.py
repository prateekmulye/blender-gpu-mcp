W = "Sculpting"


def ball(segments=48):
    T("add_primitive", kind="uv_sphere", name="Ball", size=2, segments=segments)
    T("sculpt_prepare", name="Ball", method="voxel", voxel_size=0.06)


def sculpt(op_id, **props):
    return op(op_id, ["Ball"], "SCULPT", **props)


def spots(name="Ball"):
    return [val(f"meshes/{name}/vertices/{i}", "co") for i in range(0, 600, 60)]


BRUSHES = {"draw": "DRAW", "clay": "CLAY", "inflate": "INFLATE", "smooth": "SMOOTH", "flatten": "PLANE", "pinch": "PINCH", "crease": "CREASE", "grab": "GRAB"}
for brush, kind in BRUSHES.items():
    def _(brush=brush):
        ball()
        if brush in ("smooth", "flatten"):
            T("sculpt_stroke", name="Ball", strokes=[{"brush": "draw", "path": [[0, 0, 1]], "radius": 0.2, "strength": 1}])
        before = info("Ball")["bounds_max"][2]
        T("sculpt_stroke", name="Ball", strokes=[{"brush": brush, "path": [[0, 0, 1], [0.1, 0, 1]], "radius": 0.4, "strength": 1, **({"offset": [0, 0, 0.5]} if brush == "grab" else {})}])
        after = info("Ball")["bounds_max"][2]
        if brush in ("draw", "clay", "inflate", "grab"):
            assert after > before + 0.01, (before, after)
        if brush in ("smooth", "flatten"):
            assert after < before, (before, after)
    task(W, f"Sculpt with the {brush} brush", f"brush SCULPT {kind}", *(["SCULPT brush"] if brush == "draw" else []))(_)


@task(W, "Sculpt both sides at once")
def _():
    ball()
    T("sculpt_stroke", name="Ball", symmetry=["x"], strokes=[{"brush": "inflate", "path": [[1, 0, 0]], "radius": 0.4, "strength": 1}])
    m = info("Ball")
    near(m["bounds_max"][0], -m["bounds_min"][0], 0.03)
    assert m["bounds_max"][0] > 1.02


@task(W, "Move, rotate and scale while sculpting", "SCULPT move", "SCULPT rotate", "SCULPT scale")
def _():
    ball()
    T("transform", name="Ball", location=[0, 0, 1], scale=[1, 1, 2], apply=True)
    near(info("Ball")["bounds_max"][2], 3, 0.05)


@task(W, "Filter the whole surface: inflate, smooth, relax, sharpen, noise", "SCULPT mesh_filter")
def _():
    for kind in ("INFLATE", "SMOOTH", "RANDOM", "SPHERE", "SCALE"):
        T("reset_scene")
        ball()
        before = spots()
        sculpt("sculpt.mesh_filter", type=kind, strength=0.5)
        assert spots() != before, kind


@task(W, "Mask by dents, flood fill, grow and blur the mask")
def _():
    ball()
    sculpt("sculpt.mask_from_cavity")
    sculpt("sculpt.mask_filter", filter_type="GROW")
    assert ".sculpt_mask" in T("describe", target="meshes/Ball/attributes")["items"]


@task(W, "Split the surface into face sets", "SCULPT face_set_edit")
def _():
    ball()
    sculpt("sculpt.face_sets_init", mode="NORMALS")
    assert ".sculpt_face_set" in T("describe", target="meshes/Ball/attributes")["items"]


@task(W, "Mirror a sculpt onto the other side")
def _():
    ball()
    T("sculpt_stroke", name="Ball", strokes=[{"brush": "inflate", "path": [[-1, 0, 0]], "radius": 0.4, "strength": 1}])
    sculpt("sculpt.symmetrize")
    m = info("Ball")
    near(m["bounds_max"][0], -m["bounds_min"][0], 0.03)


@task(W, "Rebuild an even mesh for more detail")
def _():
    ball()
    before = info("Ball")["verts"]
    T("sculpt_prepare", name="Ball", method="voxel", voxel_size=0.03)
    assert info("Ball")["verts"] > 3 * before and info("Ball")["watertight"]


@task(W, "Work in levels of detail (multires)")
def _():
    cube("Ball")
    T("modifier", object="Ball", type="MULTIRES", name="Multires")
    op("object.multires_subdivide", ["Ball"], modifier="Multires")
    op("object.multires_subdivide", ["Ball"], modifier="Multires")
    assert val("objects/Ball/modifiers/Multires", "total_levels") == 2


@task(W, "Add procedural skin, rock or fabric detail")
def _():
    ball()
    before = spots()
    T("sculpt_detail", name="Ball", texture="clouds", scale=0.2, strength=0.1)
    assert spots() != before


@task(W, "Add base shapes to a sculpt", "SCULPT primitive_*")
def _():
    ball()
    T("add_primitive", kind="cone", name="Horn", size=0.5, location=[0, 0, 1])
    T("join_objects", names=["Ball", "Horn"], into="Ball")
    T("sculpt_prepare", name="Ball", method="voxel", voxel_size=0.05)
    assert info("Ball")["watertight"]


@task(W, "Bake sculpted detail into a normal map")
def _():
    ball()
    T("sculpt_lowpoly", name="Ball", into="Low", triangles=400)
    T("bake_normals", high="Ball", low="Low", output="n.png", size=64)
    assert (ws / "n.png").stat().st_size > 500


def coarse(name="Ball"):
    T("add_primitive", kind="uv_sphere", name=name, size=2, segments=60)


def points_of(name="Ball"):
    """Every vertex of a small mesh, read back from Blender."""
    return column(f"meshes/{name}/vertices", "co")


def volume(name="Ball"):
    """Exact for flat faces: the sum of the pyramids from the middle to each face."""
    p, total = points_of(name), 0
    for f in column(f"meshes/{name}/polygons", "vertices"):
        for b, c in zip(f[1:], f[2:]):
            (x, y, z), (u, v, w), (r, s, t) = p[f[0]], p[b], p[c]
            total += (x * (v * t - w * s) - y * (u * t - w * r) + z * (u * s - v * r)) / 6
    return total


def attribute(name, prop="value", mesh="Ball"):
    return column(f"meshes/{mesh}/attributes/{name}/data", prop)


def stroke(brush, path, name="Ball", **kw):
    r = T("brush_stroke", object=name, mode="sculpt", brush=brush, radius=kw.pop("radius", 0.4), strokes=[{"path": path}], **kw)
    assert "warning" not in r, (brush, r)
    return r


def moves(a, b):
    """How far each vertex went outward (from the middle) and in any direction."""
    size = lambda v: math.sqrt(sum(x * x for x in v))
    return [size(q) - size(p) for p, q in zip(a, b)], [size([y - x for x, y in zip(p, q)]) for p, q in zip(a, b)]


SWEEP = [[-0.3, -1, 0], [0, -1, 0], [0.3, -1, 0]]
PULL = [[0, -1, 0], [0.3, -1, 0.1]]
TURN = [[0, -1, 0]] + [[0.15 * math.cos(t / 4), -1, 0.15 * math.sin(t / 4)] for t in range(12)]
for title, brush, kind, way, path in (
        ("Build up clay in strips", "Clay Strips", "CLAY_STRIPS", 1, SWEEP), ("Push clay like a thumb", "Clay Thumb", "CLAY_THUMB", 1, SWEEP),
        ("Swell a rounded ridge", "Blob", "BLOB", 1, SWEEP), ("Raise an even layer", "Layer", "LAYER", 1, SWEEP),
        ("Cut a sharp groove", "Draw Sharp", "DRAW_SHARP", -1, SWEEP), ("Scrape two flat sides with an edge between", "Scrape Multiplane", "MULTIPLANE_SCRAPE", -1, SWEEP),
        ("Pull out a horn or tentacle", "Snake Hook", "SNAKE_HOOK", 0, PULL), ("Smudge the surface with a thumb", "Thumb", "THUMB", 0, PULL),
        ("Nudge the surface sideways", "Nudge", "NUDGE", 0, PULL), ("Pull as if it were rubber", "Elastic Grab", "ELASTIC_DEFORM", 0, PULL),
        ("Bend a limb around a joint", "Pose", "POSE", 0, PULL), ("Twist a part around", "Twist", "ROTATE", 0, TURN),
        ("Drag a surface like cloth, with folds", "Drag Cloth", "CLOTH", 0, PULL), ("Slide points along the surface and keep the shape", "Relax Slide", "TOPOLOGY", None, SWEEP)):
    def _(brush=brush, way=way, path=path):
        coarse()
        if brush == "Scrape Multiplane":
            stroke("Draw", path, strength=1)
        before = points_of()
        for _ in range(4 if brush == "Scrape Multiplane" else 1):
            stroke(brush, path)
        out, far = moves(before, points_of())
        front = [i for i, v in enumerate(before) if v[1] < 0.01]
        assert max(far) > 0.005, (brush, max(far))
        if way:
            assert max(o * way for o in out) > 0.01 and max(o * way for o in out) > 2 * max(-o * way for o in out), (brush, min(out), max(out))
        if way is None:
            assert max(map(abs, out)) < 0.6 * max(far), (max(map(abs, out)), max(far))
        assert brush in ("Pose", "Drag Cloth", "Elastic Grab") or max(far[i] for i in range(len(far)) if i not in front) < 1e-5, brush
    task(W, title, f"brush SCULPT {kind}")(_)


@task(W, "Bend the open edge of a sheet", "brush SCULPT BOUNDARY")
def _():
    op("mesh.primitive_grid_add", x_subdivisions=16, y_subdivisions=16, size=2)
    stroke("Boundary", [[1, 0, 0], [1, 0, 0.4]], "Grid", radius=0.6)
    p = points_of("Grid")
    assert max(abs(v[2]) for v in p if v[0] > 0.5) > 0.05
    assert max(abs(v[2]) for v in p if v[0] < 0) < 1e-4


@task(W, "Paint a mask that protects parts, and erase it", "SCULPT mask", "brush SCULPT MASK")
def _():
    coarse()
    stroke("Mask", SWEEP, strength=1)
    before = points_of()
    m = attribute(".sculpt_mask")
    full = [i for i, x in enumerate(m) if x == 1]
    assert full and all(before[i][1] < 0 for i in full)
    stroke("Draw", SWEEP, strength=1)
    far = moves(before, points_of())[1]
    assert max(far[i] for i in full) < 0.01 * max(far), "masked points moved"
    T("brush_stroke", object="Ball", mode="sculpt", brush="Mask", radius=0.8, strength=1, strokes=[{"path": SWEEP, "invert": True}])
    assert max(attribute(".sculpt_mask")) < max(m)


@task(W, "Paint groups of faces (face sets)", "SCULPT draw_face_sets", "brush SCULPT DRAW_FACE_SETS")
def _():
    coarse()
    stroke("Face Set Paint", SWEEP)
    sets = attribute(".sculpt_face_set")
    assert len(set(sets)) == 2


@task(W, "Paint, blur and smear colour while sculpting", "SCULPT paint", "brush SCULPT PAINT", "brush SCULPT BLUR", "brush SCULPT SMEAR")
def _():
    coarse()
    stroke("Paint Hard", [[0, -1, 0]], color=[1, 0, 0], strength=1)
    red = [c[1] for c in attribute("Color", "color")]
    assert min(red) < 0.05 and max(red) > 0.95
    stroke("Smear", [[0, -1, 0], [0.6, -0.8, 0]], strength=1)
    smeared = [c[1] for c in attribute("Color", "color")]
    assert smeared != red
    stroke("Blur", SWEEP, strength=1)
    assert [c[1] for c in attribute("Color", "color")] != smeared


@task(W, "Add and remove detail only where you brush", "brush SCULPT SIMPLIFY")
def _():
    coarse()
    before = info("Ball")["verts"]
    stroke("Density", SWEEP, detail=25)
    assert info("Ball")["verts"] > before + 100


@task(W, "Press a sculpt onto another object", "brush SCULPT SCENE_PROJECT")
def _():
    coarse()
    cube("Wall", size=1, location=[0, -1.6, 0])
    stroke("Scene Project", SWEEP, onto=["Wall"], strength=1)
    assert min(v[1] for v in points_of()) < -1.02


@task(W, "Smear and wipe off fine detail in a multires sculpt", "SCULPT displacement_*", "brush SCULPT DISPLACEMENT_ERASER", "brush SCULPT DISPLACEMENT_SMEAR")
def _():
    T("add_primitive", kind="uv_sphere", name="Ball", size=2, segments=16)
    T("modifier", object="Ball", type="MULTIRES", name="Multires")
    for _ in range(2):
        op("object.multires_subdivide", ["Ball"], modifier="Multires")
    front = lambda: -info("Ball")["bounds_min"][1]
    smooth = front()
    stroke("Draw", [[0, -1, 0]], strength=1)
    raised = front()
    assert raised > smooth + 0.02
    stroke("Smear Multires Displacement", PULL, strength=1)
    for _ in range(4):
        stroke("Erase Multires Displacement", SWEEP, strength=1, radius=0.7)
    assert front() < smooth + 0.3 * (raised - smooth), (smooth, raised, front())


OUTLINE = [[-0.5, -2, -0.5], [0.5, -2, -0.5], [0.5, -2, 0.5], [-0.5, -2, 0.5]]
for shape, pts in (("box", [OUTLINE[0], OUTLINE[2]]), ("lasso", OUTLINE), ("polygon", OUTLINE), ("line", [[-3, 0, 0], [3, 0, 0]])):
    def _(shape=shape, pts=pts):
        inside = (lambda v: v[2] > 0.1) if shape == "line" else (lambda v: abs(v[0]) < 0.45 and abs(v[2]) < 0.45)
        outside = (lambda v: v[2] < -0.1) if shape == "line" else (lambda v: abs(v[0]) > 0.55 or abs(v[2]) > 0.55)
        kw = {"object": "Ball", "shape": shape, "points": pts, "view": "front", **({"side": [0, 0, 1]} if shape == "line" else {})}
        coarse()
        p = points_of()
        T("brush_shape", action="mask", **kw)
        m = attribute(".sculpt_mask")
        assert all(m[i] == 1 for i, v in enumerate(p) if inside(v)) and all(m[i] == 0 for i, v in enumerate(p) if outside(v))
        # A mask protects what it covers from face sets too, so it comes off first.
        T("brush_shape", action="unmask", object="Ball", shape="box", points=[[-9, -2, -9], [9, -2, 9]], view="front")
        T("brush_shape", action="face_set", **kw)
        sets, corners = attribute(".sculpt_face_set"), column("meshes/Ball/polygons", "vertices")
        new = {s for s, c in zip(sets, corners) if all(inside(p[i]) for i in c)}
        assert len(new) == 1 and new.isdisjoint(s for s, c in zip(sets, corners) if all(outside(p[i]) for i in c)), new
        T("brush_shape", action="hide", **kw)
        h = column("meshes/Ball/vertices", "hide")
        assert all(h[i] for i, v in enumerate(p) if inside(v)) and not any(h[i] for i, v in enumerate(p) if outside(v))
        T("reset_scene")
        cube("Ball")
        T("brush_shape", action="trim", **kw)
        assert info("Ball")["watertight"]
        near(volume(), 4 if shape == "line" else 6, 0.05)
    task(W, f"Mask, group, hide and cut away with a {shape}", f"SCULPT {'polyline' if shape == 'polygon' else shape}_*")(_)


@task(W, "Flatten everything beyond a line")
def _():
    coarse()
    T("brush_shape", object="Ball", action="flatten", points=[[-2, 0, 0.5], [2, 0, 0.5]], view="front", side=[0, 0, 1])
    m = info("Ball")
    near(m["bounds_max"][2], 0.5, 0.02)
    near(m["bounds_min"][2], -1, 0.001)


@task(W, "Change the colours of the whole sculpt, and mask one colour", "SCULPT color_filter", "SCULPT mask_by_color")
def _():
    coarse()
    stroke("Paint Hard", [[0, -1, 0]], color=[1, 0, 0], strength=1)
    T("sculpt_filter", object="Ball", filter="mask_by_color", at=[0, -1, 0])
    m, c = attribute(".sculpt_mask"), attribute("Color", "color")
    assert any(m) and all(x[1] < 0.6 for x, k in zip(c, m) if k > 0.9)
    T("sculpt_filter", object="Ball", filter="color", type="fill", color=[0, 0, 1])
    after = attribute("Color", "color")
    assert all(near(a[:3], b[:3], 0.02) is None for a, b, k in zip(c, after, m) if k == 1)
    near(after[m.index(0)][:3], [0, 0, 1], 0.02)


gap(W, "Let the whole sculpt fall or swell like cloth in one go", "Blender only runs its cloth filter under a moving mouse. The cloth brushes and the cloth tool do work.", "SCULPT cloth_filter", partly=["sculpt_stroke", "cloth"], by_hand=True)
