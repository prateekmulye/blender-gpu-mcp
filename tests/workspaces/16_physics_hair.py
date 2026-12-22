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


gap(W, "Comb, cut, grow, puff and place hair with a brush", "No brush tool yet for hair.", "SCULPT_CURVES *", "brush CURVES_SCULPT *", "PARTICLE *", "EDIT_CURVES draw", "EDIT_CURVES pen")
gap(W, "Smoke, fire and liquids inside this proof run", "The fluid tool exists, but the Blender used here cannot simulate fluids. It is checked in the full app only.")
later(W, "Water, fog, wet looks and light through water", 92, "fluid_presets")
later(W, "Break things apart", 90, "fracture")
