W = "Physics and hair"
E2E = "tests/e2e.py"
seen(W, "Drop, collide, stack and join rigid bodies", E2E, 'tool("rigid_connect", a="CrateA", b="CrateB", type="fixed", break_threshold=5)', ["rigid_body", "rigid_connect", "bake_physics"])
seen(W, "Cloth that hangs and folds", E2E, 'cl = data(tool("cloth", object="Banner", preset="silk"', ["cloth", "collision"])
seen(W, "Open sea with waves and foam", E2E, 'tool("ocean", object="Sea"', ["ocean"])
seen(W, "Turn a simulation into plain keys for games", E2E, 'sk = data(tool("sim_to_keys", objects=["CrateA", "CrateB", "Banner"]', ["sim_to_keys"])


@task(W, "Jelly and rubber (soft bodies)")
def _():
    cube()
    T("soft_body", object="Cube", goal=0.5, stiffness=0.5)
    T("collision", objects=[cube("Floor", size=1, location=[0, 0, -4])])
    before = val("objects/Cube/modifiers/" + T("describe", target="objects/Cube/modifiers")["items"][0], "type")
    assert before == "SOFT_BODY"


@task(W, "Rain, sparks and dust (particles)")
def _():
    cube()
    T("particles", emitter="Cube", count=50, emit_frames=[1, 10], lifetime=30)
    put("scene", frame_current=5)
    assert T("physics_info")


@task(W, "Wind, vortex, turbulence and other forces")
def _():
    for kind in ("wind", "vortex", "turbulence", "drag", "harmonic", "magnetic", "charge"):
        T("force_field", kind=kind, name=kind, strength=5)
    assert len(names()) == 7


@task(W, "Wet paint, waves and trails (dynamic paint)")
def _():
    cube()
    T("modifier", object="Cube", type="DYNAMIC_PAINT", name="Paint")
    op("dpaint.type_toggle", ["Cube"], type="CANVAS")
    assert T("describe", target="objects/Cube/modifiers/Paint/canvas_settings")


@task(W, "Grow hair or grass on a model")
def _():
    cube()
    T("particles", emitter="Cube", kind="hair", count=100, hair_length=0.3)
    op("object.curves_empty_hair_add", ["Cube"])
    assert "CURVES" in {o["type"] for o in names().values()}


@task(W, "Edit hair curves as points: move, turn, scale, thickness", "EDIT_CURVES move", "EDIT_CURVES rotate", "EDIT_CURVES scale", "EDIT_CURVES radius", "EDIT_CURVES tilt")
def _():
    op("object.curves_random_add")
    name = next(k for k, o in names().items() if o["type"] == "CURVES")
    data = "hair_curves/" + T("describe", target="hair_curves")["items"][0]
    for step, args in (("translate", {"value": [1, 0, 0]}), ("rotate", {"value": 1.0}), ("resize", {"value": [2, 2, 2]})):
        before = val(f"{data}/points/3", "position")
        op(f"transform.{step}", [name], "EDIT", "all", **args)
        assert val(f"{data}/points/3", "position") != before, step
    before = val(f"{data}/points/3", "radius")
    op("transform.transform", [name], "EDIT", "all", mode="CURVE_SHRINKFATTEN", value=[3, 0, 0, 0])
    assert val(f"{data}/points/3", "radius") != before
    op("transform.tilt", [name], "EDIT", "all", value=0.5)


def fur(length=0.3):
    """Hair combed straight out over the front of a ball."""
    T("add_primitive", kind="uv_sphere", name="Skin", size=2)
    T("uv_unwrap", objects=["Skin"], method="smart")
    op("object.curves_empty_hair_add", ["Skin"])
    name = next(n_ for n_, o in names().items() if o["type"] == "CURVES")
    groom(name, "Add", [[-0.2, -1, 0], [0.2, -1, 0]], settings={"curve_length": length, "points_per_curve": 8, "add_amount": 8})
    return name


def groom(name, brush, path, radius=0.25, strength=1, **kw):
    r = T("brush_stroke", object=name, mode="hair", brush=brush, radius=radius, strength=strength, strokes=[{"path": path}], **kw)
    assert "warning" not in r, (brush, r)
    return r


def strands(name):
    data = T("describe", target=f"objects/{name}", props=["data"])["props"]["data"]["value"]
    data = data["ref"] if isinstance(data, dict) else f"hair_curves/{data.split('/')[-1]}"
    p, starts = column(f"{data}/points", "position"), column(f"{data}/curves", "first_point_index")
    return [p[a:b] for a, b in zip(starts, starts[1:] + [len(p)])]


def lengths(ss):
    return [sum(math.dist(a, b) for a, b in zip(s, s[1:])) for s in ss]


mean = lambda xs: sum(xs) / len(xs)


@task(W, "Plant hair with a brush, thin it out and delete it", "SCULPT_CURVES add", "SCULPT_CURVES delete", "SCULPT_CURVES density",
      "brush CURVES_SCULPT ADD", "brush CURVES_SCULPT DELETE", "brush CURVES_SCULPT DENSITY")
def _():
    name = fur()
    s = strands(name)
    assert len(s) > 50
    near(mean(lengths(s)), 0.3, 0.01)
    assert all(abs(math.dist(x[0], (0, 0, 0)) - 1) < 0.02 for x in s), "roots sit on the skin"
    groom(name, "Delete", [[0.2, -1, 0]], radius=0.15)
    left = strands(name)
    assert 0 < len(left) < len(s) and not any(math.dist(x[0], (0.2, -0.98, 0)) < 0.1 for x in left)
    groom(name, "Density", [[0.2, -1, 0]], radius=0.2, settings={"minimum_distance": 0.03, "curve_length": 0.3, "density_mode": "ADD"})
    assert len(strands(name)) > len(left)


@task(W, "Comb, puff, pinch, smooth, pull and slide hair with a brush", "SCULPT_CURVES brush", "brush CURVES_SCULPT COMB", "brush CURVES_SCULPT PUFF", "brush CURVES_SCULPT PINCH",
      "brush CURVES_SCULPT SMOOTH", "brush CURVES_SCULPT SNAKE_HOOK", "brush CURVES_SCULPT SLIDE")
def _():
    name = fur()
    s = strands(name)
    groom(name, "Comb", [[-0.3, -1.2, 0], [0.1, -1.2, -0.4]], radius=0.4)
    c = strands(name)
    assert mean([x[-1][2] - y[-1][2] for x, y in zip(c, s)]) < -0.05, "tips go down"
    assert max(math.dist(x[0], y[0]) for x, y in zip(c, s)) < 1e-3, "roots stay"
    near(mean(lengths(c)), mean(lengths(s)), 0.01)
    out = lambda ss: mean([math.dist(x[-1], (0, 0, 0)) for x in ss])
    for _ in range(4):
        groom(name, "Puff", [[-0.2, -1, 0], [0.2, -1, 0]], radius=0.5)
    assert out(strands(name)) > out(c)
    wide = lambda ss: mean([math.dist(x[-1], [mean([y[-1][k] for y in ss]) for k in range(3)]) for x in ss])
    before = strands(name)
    for _ in range(5):
        groom(name, "Pinch", [[0, -1.25, 0]], radius=0.5)
    assert wide(strands(name)) < wide(before)
    for brush, path in (("Pull Tips", [[0, -1.3, 0], [0.3, -1.3, 0]]), ("Smooth", [[-0.2, -1.2, 0], [0.2, -1.2, 0]])):
        before = strands(name)
        groom(name, brush, path, radius=0.5)
        assert strands(name) != before, brush
    before = strands(name)
    groom(name, "Slide", [[0, -1, 0], [0.2, -1, 0]], radius=0.4)
    after = strands(name)
    assert mean([x[0][0] - y[0][0] for x, y in zip(after, before)]) > 0.01, "roots slide along"
    assert all(abs(math.dist(x[0], (0, 0, 0)) - 1) < 0.02 for x in after), "and stay on the skin"


@task(W, "Cut hair and let it grow with a brush", "brush CURVES_SCULPT CUT", "brush CURVES_SCULPT GROW_SHRINK")
def _():
    name = fur()
    before = strands(name)
    groom(name, "Cut", [[-0.4, -1.3, 0], [0.4, -1.3, 0]], radius=0.2)
    cut = strands(name)
    assert mean(lengths(cut)) < 0.8 * mean(lengths(before))
    groom(name, "Grow/Shrink", [[-0.3, -1.05, 0], [0.3, -1.05, 0]], radius=0.3)
    assert mean(lengths(strands(name))) > mean(lengths(cut)) + 0.005


@task(W, "Brush only the hair you picked", "brush CURVES_SCULPT SELECTION_PAINT")
def _():
    name = fur()
    s = strands(name)
    r = groom(name, "Select", [[0.3, -1, 0]], radius=0.2)
    assert r["changed"]


gap(W, "Groom the old particle hair with a brush, and draw or pen curves freehand", "Blender's newer hair is brushed instead, and curves are made from points with curve_new. The old particle hair and the freehand pens need a moving mouse.",
    "PARTICLE *", "EDIT_CURVES draw", "EDIT_CURVES pen", partly=["curve_new"], by_hand=True)
gap(W, "Smoke, fire and liquids inside this proof run", "The fluid tool exists, but the Blender used here cannot simulate fluids. It is checked in the full app only.", untested=["gas_sim"])
seen(W, "Water, fog, wet looks and light through water", "tests/fluids_blender.py", 'self.assertAlmostEqual(bent, want, delta=0.2)', ["water_surface", "fog", "wet_surface", "caustics", "optic_material"])
seen(W, "Break things apart", "tests/destruct_blender.py", 'self.assertLess(abs(got - total) / total, 1e-3)', ["fracture", "fracture_bond", "destruct_bake"])
