W = "UV Editing"


def uv(name="Cube", i=0):
    return val(f"meshes/{name}/uv_layers/0/data/{i}", "uv")


@task(W, "Unwrap along seams")
def _():
    cube()
    T("mesh_edit", object="Cube", steps=[{"op": "select", "by": "sharp", "mode": "edge", "angle_deg": 30}, {"op": "mark", "what": "seam"}])
    T("uv_unwrap", objects=["Cube"], method="angle_based")
    assert T("uv_info", object="Cube")["islands"] == 6


@task(W, "Unwrap automatically and pack")
def _():
    cube()
    T("uv_unwrap", objects=["Cube"], method="smart", margin=0.02)
    r = T("uv_info", object="Cube")
    assert not r["overlapping"], r


@task(W, "Project from a cube, cylinder, sphere or lightmap")
def _():
    cube()
    seen_uvs = []
    for m in ("cube", "cylinder", "sphere", "lightmap"):
        T("uv_unwrap", objects=["Cube"], method=m)
        seen_uvs.append(uv())
    assert len({str(s) for s in seen_uvs}) == 4, "four ways, four layouts"


@task(W, "Move, rotate and scale UVs", "IMAGE UV move", "IMAGE UV rotate", "IMAGE UV scale")
def _():
    cube()
    T("uv_unwrap", objects=["Cube"], method="smart")
    for step, args in (("translate", {"value": [0.1, 0.2, 0]}), ("rotate", {"value": 0.5}), ("resize", {"value": [0.5, 0.5, 1]})):
        before = uv()
        op("uv.select_all", ["Cube"], "EDIT", "all", action="SELECT")
        in_uv(step, args)
        assert uv() != before, step


def in_uv(step, args):
    T("run_op", op=f"transform.{step}", objects=["Cube"], mode="EDIT", select="all", editor="UV", props=args)


@task(W, "Relax stretched UVs", "IMAGE UV uv_sculpt_relax")
def _():
    T("add_primitive", kind="uv_sphere", name="Cube", size=2)
    T("uv_unwrap", objects=["Cube"], method="sphere")
    before = [uv(i=i) for i in range(40)]
    op("uv.minimize_stretch", ["Cube"], "EDIT", "all", iterations=20)
    assert [uv(i=i) for i in range(40)] != before


@task(W, "Pin, align, straighten and weld UVs")
def _():
    cube()
    T("uv_unwrap", objects=["Cube"], method="smart")
    op("uv.pin", ["Cube"], "EDIT", "all")
    op("uv.align", ["Cube"], "EDIT", "all", axis="ALIGN_X")
    assert len({round(uv(i=i)[0], 4) for i in range(24)}) == 1


@task(W, "Make every island the same texel density")
def _():
    cube("A"), cube("B", size=1, location=[5, 0, 0])
    T("uv_unwrap", objects=["A", "B"], method="smart", texel_density=128, texture_size=1024)
    a, b = (T("uv_info", object=n)["texel_density_px_per_m"] for n in "AB")
    near(a, b, 1)


@task(W, "Check stretching with a checker picture")
def _():
    cube()
    T("uv_unwrap", objects=["Cube"], method="smart")
    T("uv_checker", objects=["Cube"], on=True)
    T("set_camera", location=[0, -6, 0], target=[0, 0, 0])
    T("set_world", color=[1, 1, 1], strength=1)
    assert spread(still()) > 0.2


@task(W, "Keep several UV maps on one mesh")
def _():
    cube()
    T("uv_unwrap", objects=["Cube"], method="smart", layer="UVMap")
    T("uv_unwrap", objects=["Cube"], method="lightmap", layer="Light")
    assert "Light" in T("describe", target="meshes/Cube/uv_layers")["items"]


gap(W, "Tear UV islands apart", "Blender's rip works from the mouse position.", "IMAGE UV rip_region")
gap(W, "Push and pinch UVs with a brush", "Needs a brush stroke in the UV editor.", "IMAGE UV uv_sculpt_grab", "IMAGE UV uv_sculpt_pinch")
gap(W, "Spread islands over several tiles (UDIM)", "No tool makes or paints UDIM pictures.")
later(W, "Tile pictures without visible seams", 88, "surface_tile")
