W = "Scripting"


@task(W, "Read and change any setting in the file")
def _():
    cube()
    assert T("describe", target="objects/Cube", detail=True)
    put("objects/Cube", show_name=True)
    assert val("objects/Cube", "show_name")


@task(W, "Look up what an operator or a node does and takes")
def _():
    assert T("describe", op="mesh.bevel") and T("describe", node="ShaderNodeTexNoise")


@task(W, "Run many steps as one, all or nothing")
def _():
    T("batch", atomic=True, steps=[{"tool": "add_primitive", "args": {"kind": "cube", "name": "A"}}, {"tool": "transform", "args": {"name": "A", "location": [1, 0, 0]}}])
    near(names()["A"]["location"][0], 1)


@task(W, "Build a mesh from numbers")
def _():
    T("mesh_from_data", name="Tri", vertices=[[0, 0, 0], [1, 0, 0], [0, 1, 0]], faces=[[0, 1, 2]])
    assert info("Tri")["faces"] == 1


@task(W, "Go back to an earlier state of the file")
def _():
    cube()
    T("checkpoint", action="save", name="before")
    T("delete_object", name="Cube")
    T("checkpoint", action="restore", name="before")
    assert "Cube" in names()


@task(W, "Keep your own data on objects (custom properties)")
def _():
    cube()
    T("custom_props", target="objects/Cube", set=[{"name": "health", "value": 80, "min": 0, "max": 100}, {"name": "loot", "value": "key"}])
    T("animate", target="objects/Cube", prop="health", keys=[[1, 80], [11, 20]], interpolation="LINEAR")
    put("scene", frame_current=6)
    got = {r["name"]: r["value"] for r in T("custom_props", target="objects/Cube")["properties"]}
    near(got["health"], 50, 1)
    assert got["loot"] == "key"


gap(W, "Write and run Python", "Off on purpose: no tool runs code a model wrote. Settings, operators and nodes are open instead.")
