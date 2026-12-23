W = "Animation"


@task(W, "Key any setting and choose how it moves")
def _():
    slide()
    near(x_at(11), 5, 0.01)
    T("animate", target="objects/Cube", prop="location", index=2, keys=[[1, 0], [11, 4]], interpolation="BOUNCE", easing="EASE_OUT")
    assert T("anim_info", object="Cube")


@task(W, "Reshape motion in the graph editor: ease, smooth, clean, flip")
def _():
    slide()
    op("graph.select_all", ["Cube"], action="SELECT")
    op("graph.interpolation_type", ["Cube"], type="LINEAR")
    near(x_at(6), 2.5)
    op("graph.interpolation_type", ["Cube"], type="EXPO")
    assert abs(x_at(6) - 2.5) > 1


@task(W, "Turn a curve into keys on every frame and back")
def _():
    slide()
    op("graph.select_all", ["Cube"], action="SELECT")
    op("graph.bake_keys", ["Cube"])
    act = T("describe", target="actions")["items"][0]
    assert T("anim_info", object="Cube")
    op("graph.decimate", ["Cube"], mode="ERROR", remove_error_margin=0.01)
    near(x_at(11), 5, 0.1)


@task(W, "Retime and copy keys in the dope sheet")
def _():
    slide()
    op("action.select_all", ["Cube"], action="SELECT")
    T("run_op", op="transform.transform", objects=["Cube"], editor="DOPESHEET_EDITOR", props={"mode": "TIME_TRANSLATE", "value": [10, 0, 0, 0]})
    near(x_at(21), 5, 0.01)


@task(W, "Loop, add noise and other curve modifiers")
def _():
    slide()
    op("graph.select_all", ["Cube"], action="SELECT")
    op("graph.fmodifier_add", ["Cube"], type="CYCLES", only_active=False)
    near(x_at(26), x_at(6), 0.01)


@task(W, "Layer and blend whole actions (NLA)")
def _():
    slide()
    act = T("describe", target="actions")["items"][0]
    T("nla_strip", object="Cube", action=act, track="Base", start=1, repeat=2)
    T("nla_strip", object="Cube", action=act, track="Top", start=1, blend="ADD")
    near(x_at(11), 10, 0.1)


@task(W, "Set breakdowns, push and relax a pose in between keys", "POSE breakdowner", "POSE push", "POSE relax")
def _():
    rig()
    T("pose_keys", armature="Rig", keys=[{"frame": 1, "bones": {"Lower": {"rotation_deg": [0, 0, 0]}}}, {"frame": 21, "bones": {"Lower": {"rotation_deg": [80, 0, 0]}}}])
    put("scene", frame_current=11)
    near(val("objects/Rig/pose/bones/Lower", "rotation_euler")[0], math.radians(40), 0.02)
    put("objects/Rig/pose/bones/Lower", rotation_euler=[1, 0, 0])
    for step in ("push", "relax", "breakdown"):
        before = turn()
        op(f"pose.{step}", ["Rig"], "POSE", factor=0.8, prev_frame=1, next_frame=21)
        assert turn() != before, step


def turn():
    b = T("describe", target="objects/Rig/pose/bones/Lower", props=["rotation_euler", "rotation_quaternion"])["props"]
    return b["rotation_euler"]["value"], b["rotation_quaternion"]["value"]


@task(W, "Set breakdowns, push and relax objects", "OBJECT breakdowner", "OBJECT push", "OBJECT relax")
def _():
    slide()
    put("scene", frame_current=11)
    put("objects/Cube", location=[7, 0, 0])
    for step in ("push", "relax", "breakdown"):
        before = val("objects/Cube", "location")
        op(f"pose.{step}", ["Cube"], factor=0.9, prev_frame=1, next_frame=21)
        assert val("objects/Cube", "location") != before, step


@task(W, "Pose bones: move, rotate, scale", "POSE move", "POSE rotate", "POSE scale")
def _():
    rig()
    T("pose_keys", armature="Rig", keys=[{"frame": 1, "bones": {"Upper": {"location": [0.1, 0, 0], "rotation_deg": [30, 0, 0], "scale": [1, 1.2, 1]}}}])
    near(val("objects/Rig/pose/bones/Upper", "scale"), [1, 1.2, 1])


@task(W, "Build a skeleton: add, extrude, roll and mirror bones", "EDIT_ARMATURE extrude", "EDIT_ARMATURE extrude_to_cursor", "EDIT_ARMATURE roll")
def _():
    T("armature_new", name="Rig", bones=[{"name": "Arm.L", "head": [0.2, 0, 1], "tail": [0.8, 0, 1]}])
    op("armature.symmetrize", ["Rig"], "EDIT", "all")
    op("armature.extrude_move", ["Rig"], "EDIT", "all", TRANSFORM_OT_translate={"value": [0, 0, 0.5]})
    op("armature.calculate_roll", ["Rig"], "EDIT", "all", type="GLOBAL_POS_Z")
    bones = T("describe", target="armatures/Rig/bones")["items"]
    assert "Arm.R" in bones and len(bones) >= 4, bones


@task(W, "Move, rotate, scale and shear bones at rest", "EDIT_ARMATURE move", "EDIT_ARMATURE rotate", "EDIT_ARMATURE scale", "EDIT_ARMATURE shear")
def _():
    rig()
    args = {"translate": {"value": [0.3, 0.2, 0]}, "rotate": {"value": 0.7, "orient_axis": "X"}, "resize": {"value": [1.5, 1.4, 2]}, "shear": {"angle": 0.5, "orient_axis": "Y", "orient_axis_ortho": "X"}}
    for step, a in args.items():
        before = val("armatures/Rig/bones/Lower", "tail_local")
        op(f"transform.{step}", ["Rig"], "EDIT", "all", **a)
        assert val("armatures/Rig/bones/Lower", "tail_local") != before, step


@task(W, "Set bone thickness and envelopes", "EDIT_ARMATURE bone_envelope", "EDIT_ARMATURE bone_size")
def _():
    rig()
    put("armatures/Rig", display_type="ENVELOPE")
    put("armatures/Rig/bones/Upper", envelope_distance=0.4, bbone_x=0.2, bbone_z=0.2, bbone_segments=8)
    near(val("armatures/Rig/bones/Upper", "envelope_distance"), 0.4)


@task(W, "Skin a mesh to a skeleton")
def _():
    rig()
    T("add_primitive", kind="cylinder", name="Arm", size=0.4, segments=12)
    T("transform", name="Arm", location=[0, 0, 1], scale=[1, 1, 5], apply=True)
    T("mesh_edit", object="Arm", steps=[{"op": "select", "by": "all"}, {"op": "subdivide", "cuts": 4}])
    r = T("rig_bind", armature="Rig", meshes=["Arm"], weights="auto")
    before = info("Arm")["bounds_max"][2]
    T("pose_keys", armature="Rig", keys=[{"frame": 1, "bones": {"Lower": {"rotation_deg": [90, 0, 0]}}}])
    assert T("scene_check")["objects"], (r, before)


@task(W, "Set and blend bone weights: fill, gradient, smooth, normalize, mirror", "PAINT_WEIGHT gradient", "PAINT_WEIGHT blur", "PAINT_WEIGHT average", "brush WEIGHT BLUR", "brush WEIGHT AVERAGE")
def _():
    cube()
    op("object.vertex_group_add", ["Cube"])
    op("object.vertex_group_assign", ["Cube"], "EDIT", "all")
    op("object.vertex_group_levels", ["Cube"], group_select_mode="ACTIVE", offset=-0.5)
    near(val("meshes/Cube/vertices/0/groups/0", "weight"), 0.5)
    op("object.vertex_group_smooth", ["Cube"], "WEIGHT_PAINT", group_select_mode="ACTIVE", factor=0.5)
    op("object.vertex_group_normalize_all", ["Cube"], "WEIGHT_PAINT", lock_active=False)
    op("paint.weight_gradient", ["Cube"], "WEIGHT_PAINT", xstart=0, ystart=0, xend=900, yend=600)


@task(W, "Reach with IK and other constraints")
def _():
    rig()
    op("object.empty_add", location=[0, 1, 1])
    T("constraint", object="Rig", bone="Lower", type="IK", props={"target": {"ref": "objects/Empty"}, "chain_count": 2})
    T("bake_anim", object="Rig", start=1, end=3)
    m = val("objects/Rig/pose/bones/Lower", "tail")
    near(m, [0, 1, 1], 0.05)


@task(W, "Follow a path, look at a target, stick to a surface")
def _():
    cube(), cube("Target", location=[5, 5, 0])
    T("curve_new", name="Path", points=[[0, 0, 0], [5, 0, 0], [10, 0, 0]])
    T("constraint", object="Cube", type="FOLLOW_PATH", props={"target": {"ref": "objects/Path"}})
    T("constraint", object="Cube", type="DAMPED_TRACK", props={"target": {"ref": "objects/Target"}})
    put("objects/Cube/constraints/" + T("describe", target="objects/Cube/constraints")["items"][0], use_fixed_location=True, offset_factor=1.0)
    put("scene", frame_current=2)
    m = val("objects/Cube", "matrix_world")
    near([row[3] for row in m[:3]], [10, 0, 0], 0.05)


@task(W, "Make face shapes and drive them with keys")
def _():
    cube()
    T("shape_key", object="Cube", name="Tall", region={"min": [-2, -2, 0], "max": [2, 2, 2]}, offset=[0, 0, 1])
    key = T("describe", target="shape_keys")["items"][0]
    T("animate", target=f"shape_keys/{key}/key_blocks/Tall", prop="value", keys=[[1, 0], [11, 1]])
    put("scene", frame_current=6)
    assert 0.2 < val(f"shape_keys/{key}/key_blocks/Tall", "value") < 0.8


@task(W, "Bake constraints and physics into plain keys")
def _():
    cube(), cube("Lead")
    T("keyframe", name="Lead", frame=1, location=[0, 0, 0])
    T("keyframe", name="Lead", frame=11, location=[4, 0, 0])
    T("constraint", object="Cube", type="COPY_LOCATION", props={"target": {"ref": "objects/Lead"}})
    T("bake_anim", object="Cube", start=1, end=11, clear_constraints=True)
    near(x_at(11), 4)


@task(W, "Mark beats and switch cameras on the timeline")
def _():
    op("object.camera_add"), op("object.camera_add", location=[5, 0, 0])
    T("markers", add=[{"name": "A", "frame": 1, "camera": "Camera"}, {"name": "B", "frame": 20, "camera": "Camera.001"}])
    assert len(T("vse_info")["markers"]) == 2


@task(W, "Show motion paths")
def _():
    slide()
    op("object.paths_calculate", ["Cube"])
    assert T("describe", target="objects/Cube/motion_path")


@task(W, "Drive one setting with others (drivers), with no formula")
def _():
    cube("Door"), cube("Guest", location=[0, 9, 0])
    T("driver", target="objects/Door", prop="rotation_euler", index=2, **{"from": [{"distance": ["Door", "Guest"]}], "map": [[1, 90], [5, 0]]})
    T("transform", name="Guest", location=[0, 3, 0])
    T("bake_anim", object="Door", start=1, end=2)  # what the driver gives, as keys
    near(val("objects/Door", "rotation_euler")[2], 0.7854, 0.01)


@task(W, "Keep and apply a library of poses")
def _():
    rig()
    put("objects/Rig/pose/bones/Lower", rotation_mode="XYZ")
    put("objects/Rig/pose/bones/Lower", rotation_euler=[0.6, 0, 0])
    T("pose_library", action="save", armature="Rig", name="Bent")
    put("objects/Rig/pose/bones/Lower", rotation_euler=[0, 0, 0])
    T("pose_library", action="apply", armature="Rig", name="Bent", amount=0.5)
    near(val("objects/Rig/pose/bones/Lower", "rotation_euler")[0], 0.3, 0.001)


@task(W, "Build a full control rig in one step")
def _():
    T("biped_new", name="Ann", face=False)
    assert T("control_rig", armature="Ann")["rest_moved_mm"] < 0.05
    T("control_keys", armature="Ann", keys=[{"frame": 1, "controls": {"hand.L": {"at": [0.3, -0.4, 1.2]}, "foot.R": {"move": [0, -0.2, 0.2]}}}])
    at = {c["control"]: c for c in T("rig_info", armature="Ann")["controls"]}
    near(at["hand.L"]["at"], [0.3, -0.4, 1.2])
    assert T("rig_switch", armature="Ann", limbs=["arm.L", "leg.R"], to="fk")["body_moved_mm"] < 0.5


@task(W, "Build an animal rig with Rigify")
def _():
    r = T("rigify_rig", name="Horse", kind="horse", height=1.6)
    assert "torso" in r["controls"] and r["moves_the_mesh"] > 40


@task(W, "Edit a recorded or made clip by hand on the controls")
def _():
    T("biped_new", name="Ann", face=False)
    T("control_rig", armature="Ann")
    T("gait_cycle", armature="Ann", name="Walk", style="walk")
    assert T("rig_transfer", armature="Ann", to="controls", clip="Walk", name="Mine")["largest_difference"]["mm"] < 1
    T("control_keys", armature="Ann", on_top=True, keys=[{"frame": 1, "controls": {"head": {"turn_deg": [0, 30, 0]}}}])
    r = T("rig_transfer", armature="Ann", to="clip", name="Looking")
    assert r["loop"] and r["slide_cm"] < 0.1


@task(W, "Paint, smear and fade bone weights with a brush", "PAINT_WEIGHT brush", "PAINT_WEIGHT smear", "brush WEIGHT DRAW", "brush WEIGHT SMEAR")
def _():
    op("mesh.primitive_grid_add", x_subdivisions=10, y_subdivisions=10, size=2)
    at = column("meshes/Grid/vertices", "co")

    def paint(b, path, **kw):
        assert "warning" not in T("brush_stroke", object="Grid", mode="weight", group="Upper", brush=b, radius=0.4, strength=1, strokes=[{"path": path}], **kw)

    def weight():
        out = []
        for i in range(len(at)):
            v = f"meshes/Grid/vertices/{i}/groups"
            out.append(val(f"{v}/0", "weight") if T("describe", target=v)["n"] else 0)
        return out

    paint("Set Weight", [[-0.5, 0, 0]], weight=0.8)
    w = weight()
    near(max(w), 0.8, 0.01)
    assert all(p[0] < 0 for p, x in zip(at, w) if x > 0.01)
    paint("Smear", [[-0.5, 0, 0], [0.4, 0, 0]])
    assert max(x for p, x in zip(at, weight()) if p[0] > 0.05) > 0.1
    T("brush_shape", object="Grid", action="weight_gradient", group="Upper", points=[[-1, 0, 0], [1, 0, 0]], view="top", from_weight=1, to_weight=0)
    assert all(abs(x - (1 - p[0]) / 2) < 0.02 for p, x in zip(at, weight()))



@task(W, "Make a finished motion slower or faster, and move it in time")
def _():
    slide()
    was = [x_at(f) for f in (1, 6, 11, 16, 21)]
    T("edit_keys", targets=["Cube"], do="stretch", factor=2)
    near([x_at(f) for f in (1, 11, 21, 31, 41)], was, 0.001)
    T("edit_keys", targets=["Cube"], do="move", by=9)
    near([x_at(f) for f in (10, 20, 30, 40, 50)], was, 0.001)


@task(W, "Delete or copy some keys of a motion and keep the rest")
def _():
    slide()
    T("keyframe", name="Cube", frame=11, location=[0, 0, 3])
    T("edit_keys", targets=["Cube"], do="delete", **{"from": 11, "to": 11})
    near([x_at(1), x_at(21), val("objects/Cube", "location")[2]], [0, 10, 0], 0.001)
    T("edit_keys", targets=["Cube"], do="copy", by=40)
    near([x_at(21), x_at(61)], [10, 10], 0.001)


@task(W, "Go to one frame and leave the range as it is")
def _():
    T("set_timeline", frame_start=5, frame_end=90, fps=25)
    T("set_timeline", frame=40)
    near([val("scene", p) for p in ("frame_current", "frame_start", "frame_end")], [40, 5, 90])

seen(W, "Move keys with sound", "tests/effects_blender.py", 'self.assertLess(float(size[(t < 1.8) | (t > 4.4)].max()), 1.1)', ["sound_keys"])
seen(W, "Animate crowds, herds and flocks", "tests/crowd_blender.py", 'self.assertEqual(hits, 0)', ["crowd_cast", "crowd_new"])
seen(W, "Bring motion capture onto a character", "tests/motion.py", 'assert got["arm_direction_error_deg"] < 1', ["motion_import"])
seen(W, "Walk and run cycles with planted feet", "tests/motion.py", 'assert walk["loop"] and walk["slide_cm"] < 0.1, walk', ["gait_cycle"])
seen(W, "Lip sync and facial expressions", "tests/motion.py", 'assert "jaw_open" in spoken["moved"] and spoken["sound"], spoken', ["lip_sync", "face_keys"])
seen(W, "Walk a character along a path without sliding feet", "tests/motion.py", 'assert route["slide_cm"] < 0.1, route', ["walk_path"])
seen(W, "Make a character look at something with eyes, head and body", "tests/motion.py", 'assert look["eyes"] == "bones" and look["off_target_deg"] < 2, look', ["look_at"])
