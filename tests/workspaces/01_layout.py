W = "Layout"


@task(W, "Add primitives: cube, spheres, cylinder, cone, plane, torus", "OBJECT primitive_cube_add", "OBJECT primitive_uv_sphere_add", "OBJECT primitive_ico_sphere_add", "OBJECT primitive_cylinder_add", "OBJECT primitive_cone_add")
def _():
    for kind in ("cube", "uv_sphere", "ico_sphere", "cylinder", "cone", "torus"):
        T("add_primitive", kind=kind, name=kind, size=2)
        assert info(kind)["watertight"], kind


@task(W, "Add a sphere made of quads", "OBJECT primitive_quad_sphere_add")
def _():
    cube("Ball")
    T("modifier", object="Ball", type="SUBSURF", props={"levels": 3}, apply=True)
    T("modifier", object="Ball", type="CAST", props={"factor": 1, "radius": 1, "use_radius_as_size": False, "size": 1}, apply=True)
    m = info("Ball")
    assert m["faces"] == 384 and m["triangles"] == 768, m
    near(m["bounds_max"], [1, 1, 1], 0.05)


@task(W, "Move, rotate and scale by exact numbers", "OBJECT move", "OBJECT rotate", "OBJECT scale", "SHARED transform", "SHARED scale_cage")
def _():
    cube()
    T("transform", name="Cube", location=[1, 2, 3], rotation_deg=[0, 0, 90], scale=[2, 1, 1])
    near(info("Cube")["bounds_max"], [2, 4, 4])


@task(W, "Stand one object on another")
def _():
    cube("Table")
    cube("Cup", size=0.2)
    T("transform", name="Cup", on="Table")
    near(info("Cup")["bounds_min"][2], 1)


@task(W, "Line up objects along an axis")
def _():
    cube("A", location=[0, 0, 0]), cube("B", location=[5, 3, 1])
    op("object.align", ["A", "B"], align_axis=["X"], align_mode="OPT_2", relative_to="OPT_1")
    near(val("objects/B", "location")[0], 0)


@task(W, "Scatter positions and turns at random")
def _():
    cube("A"), cube("B")
    op("object.randomize_transform", ["A", "B"], loc=[4, 4, 0], random_seed=3)
    assert val("objects/A", "location") != val("objects/B", "location")


@task(W, "Mirror an object")
def _():
    cube(location=[2, 0, 0], rotation_deg=[0, 0, 30])
    op("transform.mirror", ["Cube"], constraint_axis=[True, False, False])
    assert val("objects/Cube", "scale")[0] * val("objects/Cube", "scale")[1] < 0


@task(W, "Duplicate, linked or independent")
def _():
    cube()
    op("object.duplicate_move", ["Cube"], OBJECT_OT_duplicate={"linked": True}, TRANSFORM_OT_translate={"value": [5, 0, 0]})
    near(val("objects/Cube.001", "location"), [5, 0, 0])
    assert val("objects/Cube.001", "data") == val("objects/Cube", "data")


@task(W, "Parent objects and keep them in place")
def _():
    cube("Body"), cube("Wheel", location=[3, 0, 0])
    op("object.parent_set", ["Body", "Wheel"], type="OBJECT", keep_transform=True)
    T("transform", name="Body", location=[0, 0, 5])
    near(info("Wheel")["bounds_min"][2], 4)


@task(W, "Move an object's origin")
def _():
    cube(location=[1, 1, 1])
    put("scene/cursor", location=[1, 1, 0])
    op("object.origin_set", ["Cube"], type="ORIGIN_CURSOR")
    near(val("objects/Cube", "location"), [1, 1, 0])
    near(info("Cube")["bounds_max"], [2, 2, 2])


@task(W, "Apply rotation and scale")
def _():
    cube(scale=[2, 1, 1])
    T("transform", name="Cube", apply=True)
    near(val("objects/Cube", "scale"), [1, 1, 1])
    near(info("Cube")["bounds_max"][0], 2)


@task(W, "Sort objects into collections and hide a collection")
def _():
    cube("Tree")
    op("collection.create", ["Tree"], name="Forest")
    put("collections/Forest", hide_render=True)
    assert val("collections/Forest", "hide_render") is True
    assert T("describe", target="collections/Forest/objects")["items"] == ["Tree"]


@task(W, "Place many copies of a collection as instances")
def _():
    cube("Tree")
    op("collection.create", ["Tree"], name="Forest")
    op("object.empty_add")
    put("objects/Empty", instance_type="COLLECTION", instance_collection={"ref": "collections/Forest"}, location=[10, 0, 0])
    assert val("objects/Empty", "instance_type") == "COLLECTION"


@task(W, "Hide objects from the view or the render")
def _():
    cube()
    put("objects/Cube", hide_render=True, hide_viewport=True)
    assert val("objects/Cube", "hide_render") and val("objects/Cube", "hide_viewport")


@task(W, "Lock an object against moving")
def _():
    cube()
    put("objects/Cube", lock_location=[True, True, True])
    assert val("objects/Cube", "lock_location") == [True, True, True]


@task(W, "Rename objects and data")
def _():
    cube()
    put("objects/Cube", name="Crate")
    assert "Crate" in names()


@task(W, "Add cameras and lights and aim them")
def _():
    cube()
    T("set_camera", location=[0, -8, 0], target=[0, 0, 0])
    T("light_rig", target="Cube", preset="three_point")
    seen = {o["name"]: o for o in T("scene_check", subject="Cube")["objects"]}["Cube"]
    assert seen["material"] == "none" and T("scene_check")["lights"] == 3


@task(W, "Join and separate objects")
def _():
    cube("A"), cube("B", location=[5, 0, 0])
    T("join_objects", names=["A", "B"], into="A")
    op("mesh.separate", ["A"], "EDIT", type="LOOSE")
    assert len(names()) == 2


@task(W, "Save a restore point and go back to it")
def _():
    cube()
    T("checkpoint", action="save", name="before")
    T("delete_object", name="Cube")
    T("checkpoint", action="restore", name="before")
    assert "Cube" in names()


@task(W, "Measure sizes and distances", "SHARED measure")
def _():
    cube("A"), cube("B", location=[5, 0, 0])
    near(info("B")["bounds_min"][0] - info("A")["bounds_max"][0], 3)


@task(W, "Pick things to work on by rule or name instead of pointing", "SHARED select*", "SHARED cursor", "SHARED sample*", "SHARED eyedropper")
def _():
    cube()
    m = T("mesh_edit", object="Cube", steps=[{"op": "select", "by": "normal", "direction": [0, 0, 1], "angle_deg": 5}, {"op": "delete", "what": "faces"}])
    assert info("Cube")["faces"] == 5, m


@task(W, "Publish an asset and reuse it by version")
def _():
    cube("Prop")
    op("collection.create", ["Prop"], name="PropSet")
    T("save_blend", output="authoring.blend")
    T("asset_publish", name="propset", collection="PropSet", version=1)
    T("reset_scene")
    T("asset_link", name="propset", version=1)
    assert names()


gap(W, "Draw notes over the view", "Notes are for people pointing at things on screen. An AI model writes notes with the project tool instead.", "SHARED annotate*", by_hand=True)
gap(W, "Browse and drag assets from Blender's asset library", "Asset operators load other .blend files, so they are off. asset_publish and asset_link cover a studio's own assets.", partly=["asset_publish", "asset_link"], by_hand=True)
gap(W, "Arrange windows, panels and viewport shading", "The tool has no screen. scene_check and render show the scene instead.", partly=["scene_check", "render"], by_hand=True)
seen(W, "Scatter thousands of objects by rule, with no overlaps", "tests/worlds.py", 'self.assertGreater(per, 0.57)', ["scatter"])
seen(W, "Build cities, roads and terrain", "tests/worlds.py", 'self.assertGreater(self.apart(p, polys[j]), -1e-3, "two buildings overlap")', ["terrain_new", "city_new", "road_new"])
seen(W, "Keep one shot's layers apart with view layers", "tests/interchange.py", 'assert o["mean"] < 0.01 and 0.02 < o["front_covers"] < 0.5, o', ["view_layers", "layers_render"])
seen(W, "Bring in and write USD and Alembic scenes", "tests/interchange.py", 'assert gap(mesh(seen, obj)["points"][f], truth[obj][f]) < 1e-4, (name, obj, f)', ["usd_export", "usd_import", "alembic_export", "alembic_import"])
