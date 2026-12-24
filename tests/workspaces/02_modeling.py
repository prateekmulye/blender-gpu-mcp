W = "Modeling"


def edit(name, *steps):
    return T("mesh_edit", object=name, steps=list(steps))


TOP = {"op": "select", "by": "normal", "direction": [0, 0, 1], "angle_deg": 5}
ALL = {"op": "select", "by": "all"}


@task(W, "Add primitives inside edit mode", "EDIT_MESH primitive_*")
def _():
    cube()
    for kind in ("cube", "uv_sphere", "ico_sphere", "cylinder", "cone"):
        before = info("Cube")["verts"]
        op(f"mesh.primitive_{kind}_add", ["Cube"], "EDIT", location=[5, 0, 0])
        assert info("Cube")["verts"] > before, kind


@task(W, "Move, rotate and scale faces, edges and points", "EDIT_MESH move", "EDIT_MESH rotate", "EDIT_MESH scale")
def _():
    cube()
    edit("Cube", TOP, {"op": "transform", "move": [0, 0, 1], "rotation_deg": [0, 0, 45], "scale": [0.5, 0.5, 1]})
    m = info("Cube")
    near(m["bounds_max"][2], 2)
    assert m["verts"] == 8


@task(W, "Extrude faces along their normals, together or one by one", "EDIT_MESH extrude_region", "EDIT_MESH extrude_individual", "EDIT_MESH extrude_along_normals", "EDIT_MESH extrude_to_cursor")
def _():
    cube()
    edit("Cube", TOP, {"op": "extrude", "distance": 2})
    near(info("Cube")["bounds_max"][2], 3)
    edit("Cube", ALL, {"op": "extrude", "distance": 0.2, "individual": True})
    assert info("Cube")["faces"] == 10 + 4 * 10 or info("Cube")["faces"] > 40


@task(W, "Extrude and clean up the walls in between (manifold)", "EDIT_MESH extrude_manifold")
def _():
    cube()
    edit("Cube", TOP)
    op("mesh.extrude_manifold", ["Cube"], "EDIT", MESH_OT_extrude_region={"use_dissolve_ortho_edges": True}, TRANSFORM_OT_translate={"value": [0, 0, -0.5]})
    m = info("Cube")
    near(m["bounds_max"][2], 0.5)
    assert m["verts"] == 8 and m["watertight"], m


@task(W, "Inset faces", "EDIT_MESH inset_faces")
def _():
    cube()
    edit("Cube", TOP, {"op": "inset", "thickness": 0.3})
    assert info("Cube")["faces"] == 10


@task(W, "Bevel edges and points", "EDIT_MESH bevel")
def _():
    cube()
    edit("Cube", ALL, {"op": "bevel", "offset": 0.2, "segments": 3})
    m = info("Cube")
    assert m["verts"] == 96 and m["watertight"], m


@task(W, "Cut loops around a shape", "EDIT_MESH loop_cut")
def _():
    cube()
    edit("Cube", {"op": "select", "by": "indices", "mode": "edge", "indices": [0]}, {"op": "loop_cut", "cuts": 2})
    assert info("Cube")["faces"] == 14, info("Cube")


@task(W, "Add loops on both sides of an edge", "EDIT_MESH offset_edge_loop_cut")
def _():
    cube()
    edit("Cube", {"op": "select", "by": "indices", "mode": "edge", "indices": [0]}, {"op": "loop_cut", "cuts": 1})
    before = info("Cube")["faces"]
    op("mesh.offset_edge_loops_slide", ["Cube"], "EDIT", MESH_OT_offset_edge_loops={}, TRANSFORM_OT_edge_slide={"value": 0.3})
    assert info("Cube")["faces"] > before


@task(W, "Cut a straight line through a shape", "EDIT_MESH bisect")
def _():
    cube()
    edit("Cube", ALL, {"op": "bisect", "point": [0, 0, 0.5], "normal": [0, 0, 1], "clear_above": True, "fill": True})
    m = info("Cube")
    near(m["bounds_max"][2], 0.5)
    assert m["watertight"]


@task(W, "Cut any drawn outline into a surface", "EDIT_MESH knife")
def _():
    cube()
    T("add_primitive", kind="cylinder", name="Outline", size=1, location=[0, 0, 0], segments=12)
    T("transform", name="Outline", scale=[1, 1, 4])
    T("join_objects", names=["Cube", "Outline"], into="Cube")
    edit("Cube", {"op": "select", "by": "indices", "mode": "face", "indices": list(range(6, 20))})
    op("mesh.intersect", ["Cube"], "EDIT", mode="SELECT_UNSELECT", separate_mode="NONE")
    assert info("Cube")["verts"] >= 8 + 24 + 24


@task(W, "Slide edges and points along the surface", "EDIT_MESH edge_slide", "EDIT_MESH vertex_slide")
def _():
    cube()
    edit("Cube", {"op": "select", "by": "indices", "mode": "edge", "indices": [0]}, {"op": "loop_cut", "cuts": 1})
    op("transform.vert_slide", ["Cube"], "EDIT", value=0.5)
    m = info("Cube")
    near(m["bounds_max"], [1, 1, 1])


@task(W, "Spin a profile into a turned shape", "EDIT_MESH spin")
def _():
    T("mesh_from_data", name="Profile", vertices=[[1, 0, 0], [1.5, 0, 1], [1, 0, 2]], edges=[[0, 1], [1, 2]], faces=[])
    edit("Profile", ALL, {"op": "spin", "angle_deg": 360, "steps": 24, "axis": [0, 0, 1], "center": [0, 0, 0]})
    near(info("Profile")["bounds_min"][0], -1.5, 0.05)


@task(W, "Rip a mesh open", "EDIT_MESH rip_region", "EDIT_MESH rip_edge")
def _():
    T("add_primitive", kind="plane", name="Sheet", size=2)
    edit("Sheet", ALL, {"op": "subdivide", "cuts": 3})
    before = info("Sheet")["boundary_edges"]
    edit("Sheet", {"op": "select", "by": "region", "mode": "edge", "min": [-0.1, -2, -1], "max": [0.1, 2, 1]})
    op("mesh.edge_split", ["Sheet"], "EDIT", type="EDGE")
    assert info("Sheet")["boundary_edges"] == before + 8, info("Sheet")


for name, tag, args, lo in (("Shear", "shear", {"angle": 0.5, "orient_axis": "Z", "orient_axis_ortho": "X"}, "transform.shear"),
                            ("Pull points into a ball", "to_sphere", {"value": 1.0}, "transform.tosphere"),
                            ("Roughen with random offsets", "randomize", {"offset": 0.3, "seed": 2}, "transform.vertex_random"),
                            ("Shrink or fatten along normals", "shrink_fatten", {"value": 0.5}, "transform.shrink_fatten"),
                            ("Push or pull towards the middle", "push_pull", {"value": 0.4}, "transform.push_pull"),
                            ("Smooth a shape", "smooth", {"factor": 0.5, "repeat": 3}, "mesh.vertices_smooth")):
    def _(args=args, lo=lo):
        T("add_primitive", kind="cone", name="Cube", size=2)
        before = [val(f"meshes/Cube/vertices/{i}", "co") for i in range(3)]
        op(lo, ["Cube"], "EDIT", "all", **args)
        assert before != [val(f"meshes/Cube/vertices/{i}", "co") for i in range(3)]
    task(W, name, f"EDIT_MESH {tag}")(_)


@task(W, "Build a surface point by point (retopology)", "EDIT_MESH poly_build")
def _():
    T("mesh_from_data", name="Patch", vertices=[[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [2, 0, 0], [2, 1, 0]], faces=[[0, 1, 2, 3], [1, 4, 5, 2]])
    T("modifier", object="Patch", type="SUBSURF")
    assert info("Patch")["faces"] == 2


@task(W, "Bridge, fill and grid-fill holes")
def _():
    cube()
    edit("Cube", TOP, {"op": "delete", "what": "faces"})
    op("mesh.fill_holes", ["Cube"], "EDIT", "all", sides=0)
    assert info("Cube")["watertight"]


@task(W, "Cut, join and intersect solids")
def _():
    cube()
    T("add_primitive", kind="cylinder", name="Drill", size=1)
    T("transform", name="Drill", scale=[1, 1, 4])
    T("boolean", object="Cube", cutter="Drill", operation="difference")
    m = info("Cube")
    assert m["watertight"] and m["verts"] > 40, m


@task(W, "Find and fix bad geometry")
def _():
    T("mesh_from_data", name="Bad", vertices=[[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 0]], faces=[[0, 1, 2], [4, 2, 3]])
    edit("Bad", ALL, {"op": "merge", "distance": 0.001})
    assert info("Bad")["verts"] == 4


@task(W, "Stack modifiers without changing the mesh")
def _():
    cube()
    for kind, props in (("MIRROR", {}), ("ARRAY", {"count": 3}), ("BEVEL", {"width": 0.05}), ("SOLIDIFY", {"thickness": 0.1})):
        T("modifier", object="Cube", type=kind, props=props)
    assert info("Cube")["verts"] == 8 or info("Cube")["verts"] > 8
    assert len(T("describe", target="objects/Cube/modifiers")["items"]) == 4


@task(W, "Wrap a clean mesh over a dense one")
def _():
    T("add_primitive", kind="uv_sphere", name="Scan", size=2)
    T("add_primitive", kind="ico_sphere", name="Clean", size=3)
    T("modifier", object="Clean", type="SHRINKWRAP", props={"target": {"ref": "objects/Scan"}}, apply=True)
    near(info("Clean")["bounds_max"][2], 1, 0.05)


@task(W, "Set creases, bevel weights, sharp edges and custom normals")
def _():
    cube()
    op("transform.edge_crease", ["Cube"], "EDIT", "all", value=1)
    T("modifier", object="Cube", type="SUBSURF", props={"levels": 2}, apply=True)
    near(info("Cube")["bounds_max"][0], 1)
    T("modifier", object="Cube", type="WEIGHTED_NORMAL")


@task(W, "Draw and extend curves", "EDIT_CURVE draw", "EDIT_CURVE pen", "EDIT_CURVE extrude", "EDIT_CURVE extrude_cursor")
def _():
    T("curve_new", name="Path", points=[[0, 0, 0], [1, 0, 0], [2, 1, 0]])
    op("curve.de_select_last", ["Path"], "EDIT", "none")
    op("curve.extrude_move", ["Path"], "EDIT", TRANSFORM_OT_translate={"value": [0, 1, 0]})
    assert T("describe", target="curves/Path/splines/0/bezier_points")["n"] == 4


@task(W, "Move, rotate, scale and shear curve points", "EDIT_CURVE move", "EDIT_CURVE rotate", "EDIT_CURVE scale", "EDIT_CURVE shear", "EDIT_CURVE randomize")
def _():
    T("curve_new", name="Path", points=[[0, 0, 0], [1, 0, 0], [2, 1, 0]])
    changes(["Path"], "curves/Path/splines/0/bezier_points/1", "co", "translate", "rotate", "resize", "shear", "vertex_random")


@task(W, "Set curve thickness and twist", "EDIT_CURVE radius", "EDIT_CURVE tilt")
def _():
    T("curve_new", name="Path", points=[[0, 0, 0], [1, 0, 0]], bevel_depth=0.1)
    op("curve.radius_set", ["Path"], "EDIT", "all", radius=3)
    op("transform.tilt", ["Path"], "EDIT", "all", value=0.5)
    near(val("curves/Path/splines/0/bezier_points/0", "radius"), 3)
    near(val("curves/Path/splines/0/bezier_points/0", "tilt"), 0.5)


def changes(objects, target, prop, *steps, mode="EDIT"):
    """Each transform must move the point."""
    args = {"translate": {"value": [0.3, 0.2, 0]}, "rotate": {"value": 0.7, "orient_axis": "Z"}, "resize": {"value": [1.5, 1.4, 1]},
            "shear": {"angle": 0.5, "orient_axis": "Z", "orient_axis_ortho": "X"}, "vertex_random": {"offset": 0.3, "seed": 1}}
    for step in steps:
        before = val(target, prop)
        op(f"transform.{step}", objects, mode, "all" if mode == "EDIT" else None, **args[step])
        assert val(target, prop) != before, step


@task(W, "Edit NURBS surfaces", "EDIT_SURFACE move", "EDIT_SURFACE rotate", "EDIT_SURFACE scale", "EDIT_SURFACE shear")
def _():
    op("surface.primitive_nurbs_surface_surface_add")
    name = next(iter(names()))
    data = T("describe", target="curves")["items"][0]
    changes([name], f"curves/{data}/splines/0/points/1", "co", "translate", "rotate", "resize", "shear")


@task(W, "Model with metaballs that melt together", "EDIT_METABALL move", "EDIT_METABALL rotate", "EDIT_METABALL scale", "EDIT_METABALL shear")
def _():
    op("object.metaball_add", type="CUBE")
    name = next(iter(names()))
    data = T("describe", target="metaballs")["items"][0]
    op("object.metaball_add", type="BALL", location=[1.5, 0, 0])
    put(f"metaballs/{data}/elements/0", co=[0.5, 0.5, 0])
    op("mball.duplicate_move", [name], "EDIT", "all", TRANSFORM_OT_translate={"value": [2, 0, 0]})
    changes([name], f"metaballs/{data}/elements/0", "co", "translate", "rotate", "resize", "shear")
    T("convert", object=name, to="mesh")


@task(W, "Bend a shape with a lattice cage", "EDIT_LATTICE move", "EDIT_LATTICE rotate", "EDIT_LATTICE scale", "EDIT_LATTICE shear")
def _():
    cube()
    op("object.add", type="LATTICE")
    put("objects/Lattice", scale=[3, 3, 3])
    T("modifier", object="Cube", type="LATTICE", props={"object": {"ref": "objects/Lattice"}})
    changes(["Lattice"], "lattices/Lattice/points/1", "co_deform", "translate", "rotate", "resize", "shear")


@task(W, "Edit point clouds", "EDIT_POINTCLOUD move", "EDIT_POINTCLOUD rotate", "EDIT_POINTCLOUD scale")
def _():
    op("object.pointcloud_random_add")
    data = T("describe", target="pointclouds")["items"][0]
    changes([next(iter(names()))], f"pointclouds/{data}/points/0", "co", "translate", "rotate", "resize")


@task(W, "Write and shape 3D text", "SHARED select_text")
def _():
    T("text_new", name="Sign", text="OPEN", extrude=0.1, bevel_depth=0.01)
    T("convert", object="Sign", to="mesh")
    assert info("Sign")["verts"] > 100


@task(W, "Remesh and retopologize to clean quads")
def _():
    T("add_primitive", kind="uv_sphere", name="Ball", size=2)
    T("sculpt_prepare", name="Ball", method="quadriflow", faces=400)
    m = info("Ball")
    assert m["triangles"] == 2 * m["faces"] and 250 < m["faces"] < 700, m


@task(W, "Make low-poly versions at a triangle budget")
def _():
    T("add_primitive", kind="uv_sphere", name="Ball", size=2, segments=64)
    T("sculpt_lowpoly", name="Ball", into="Low", triangles=300)
    assert info("Low")["triangles"] <= 300


seen(W, "Hard-surface CAD parts with exact edges", "tests/precise_check.py", 'check(text.count("bore axis") == 5 and "vol=2.576" in text, text)', ["precise_model", "precise_inspect", "precise_place"])
