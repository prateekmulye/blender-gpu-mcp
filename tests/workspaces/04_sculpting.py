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


SCULPT_MISSING = [b for b in json.loads((ROOT / "coverage" / "blender.json").read_text())["brushes"] if b.startswith("SCULPT ") and b.split()[1] not in BRUSHES.values()]
gap(W, "Use Blender's other sculpt brushes: clay strips, snake hook, pose, cloth, layer, scrape, elastic and 17 more",
    "The tool has its own eight brushes. Blender's own strokes do run with nothing on screen once an undo step exists, so a brush tool can be built.",
    *(f"brush {b}" for b in SCULPT_MISSING), "SCULPT paint", "SCULPT mask", "SCULPT draw_face_sets", "SCULPT displacement_*")
gap(W, "Mask, hide, trim or group with a box, lasso or line", "Needs a shape drawn over the view.",
    *(f"SCULPT {shape}_*" for shape in ("box", "lasso", "line", "polyline")))
gap(W, "Filter cloth or colour over the whole sculpt", "Not tried with a result we could measure yet.", "SCULPT cloth_filter", "SCULPT color_filter", "SCULPT mask_by_color")
