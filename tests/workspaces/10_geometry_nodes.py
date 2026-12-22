W = "Geometry Nodes"


@task(W, "Build a node tree and put it on an object")
def _():
    cube()
    T("node_graph", tree="node_groups/Grow", create="geometry", clear=True,
      interface=[{"name": "Geometry", "in_out": "INPUT", "socket_type": "NodeSocketGeometry"}, {"name": "Size", "in_out": "INPUT", "socket_type": "NodeSocketFloat", "default_value": 1.0},
                 {"name": "Geometry", "in_out": "OUTPUT", "socket_type": "NodeSocketGeometry"}],
      nodes=[{"name": "In", "type": "NodeGroupInput"}, {"name": "Sub", "type": "GeometryNodeSubdivideMesh", "inputs": {"Level": 2}}, {"name": "Out", "type": "NodeGroupOutput"}],
      links=[{"from": ["In", 0], "to": ["Sub", 0]}, {"from": ["Sub", 0], "to": ["Out", 0]}])
    T("modifier", object="Cube", type="NODES", name="Grow", props={"node_group": {"ref": "node_groups/Grow"}})
    T("convert", object="Cube", to="mesh")
    assert info("Cube")["verts"] == 98, info("Cube")


@task(W, "Scatter copies over a surface")
def _():
    T("add_primitive", kind="plane", name="Ground", size=10)
    cube("Rock", size=0.2)
    T("node_graph", tree="node_groups/Scatter", create="geometry", clear=True,
      interface=[{"name": "Geometry", "in_out": "INPUT", "socket_type": "NodeSocketGeometry"}, {"name": "Geometry", "in_out": "OUTPUT", "socket_type": "NodeSocketGeometry"}],
      nodes=[{"name": "In", "type": "NodeGroupInput"}, {"name": "Points", "type": "GeometryNodeDistributePointsOnFaces", "inputs": {"Density": 1}},
             {"name": "Rock", "type": "GeometryNodeObjectInfo", "inputs": {"Object": {"ref": "objects/Rock"}}},
             {"name": "Copy", "type": "GeometryNodeInstanceOnPoints"}, {"name": "Real", "type": "GeometryNodeRealizeInstances"}, {"name": "Out", "type": "NodeGroupOutput"}],
      links=[{"from": ["In", 0], "to": ["Points", 0]}, {"from": ["Points", 0], "to": ["Copy", 0]}, {"from": ["Rock", "Geometry"], "to": ["Copy", "Instance"]},
             {"from": ["Copy", 0], "to": ["Real", 0]}, {"from": ["Real", 0], "to": ["Out", 0]}])
    T("modifier", object="Ground", type="NODES", name="S", props={"node_group": {"ref": "node_groups/Scatter"}})
    T("convert", object="Ground", to="mesh")
    assert info("Ground")["verts"] > 200, info("Ground")


@task(W, "Run a simulation inside a node tree")
def _():
    cube()
    op("node.new_geometry_nodes_modifier", ["Cube"])
    tree = T("describe", target="node_groups")["items"][0]
    op("node.add_zone", ["Cube"], data=f"node_groups/{tree}", input_node_type="GeometryNodeSimulationInput", output_node_type="GeometryNodeSimulationOutput", add_default_geometry_link=True)
    assert T("describe", target=f"node_groups/{tree}/nodes")["n"] >= 4


@task(W, "Repeat a step many times inside a node tree")
def _():
    cube()
    op("node.new_geometry_nodes_modifier", ["Cube"])
    tree = T("describe", target="node_groups")["items"][0]
    op("node.add_zone", ["Cube"], data=f"node_groups/{tree}", input_node_type="GeometryNodeRepeatInput", output_node_type="GeometryNodeRepeatOutput")
    assert T("describe", target=f"node_groups/{tree}/nodes")["n"] >= 4


@task(W, "Give each copy of a node effect its own settings, and animate them")
def _():
    cube()
    T("node_graph", tree="node_groups/N", create="geometry", interface=[{"name": "Amount", "in_out": "INPUT", "socket_type": "NodeSocketFloat"}])
    T("modifier", object="Cube", type="NODES", name="N", props={"node_group": {"ref": "node_groups/N"}}, inputs={"Amount": 0.7})
    key = val("node_groups/N/interface/items_tree/Amount", "identifier")
    at = f"objects/Cube/modifiers/N/properties/inputs/{key}"
    near(val(at, "value"), 0.7)
    T("animate", target=at, prop="value", keys=[[1, 0], [11, 1]], interpolation="LINEAR")
    put("scene", frame_current=6)
    near(val(at, "value"), 0.5)


@task(W, "Bake a node effect into plain geometry")
def _():
    cube()
    T("modifier", object="Cube", type="ARRAY", name="A")
    T("convert", object="Cube", to="mesh")
    assert info("Cube")["verts"] == 16


seen(W, "Use every geometry node Blender has, except the seven that read files", "tests/blender_parts.py", '("geometry_nodes", "node_groups/G", "geometry")', ["node_graph"])
gap(W, "Read files from a node tree", "Off on purpose: the import nodes would read outside the project folder.")
