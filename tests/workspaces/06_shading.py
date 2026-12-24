W = "Shading"


@task(W, "Make metal, glass, skin, cloth and glowing materials")
def _():
    cube()
    for name, look in (("Gold", {"base_color": [1, 0.8, 0.3], "metallic": 1, "roughness": 0.2}), ("Glass", {"transmission": 1, "roughness": 0}),
                       ("Lamp", {"emission_color": [1, 0.5, 0], "emission_strength": 5}), ("Velvet", {"sheen": 1})):
        T("set_material", name="Cube", material=name, **look)
    put("materials/Glass/node_tree/nodes/Principled BSDF/inputs/IOR", default_value=1.45)
    near(val("materials/Gold/node_tree/nodes/Principled BSDF/inputs/Metallic", "default_value"), 1)


@task(W, "Build a node material from scratch", "NODE ALL add_reroute")
def _():
    cube()
    T("node_graph", tree="materials/Rock", create=True, clear=True, nodes=[
        {"name": "Noise", "type": "ShaderNodeTexNoise", "inputs": {"Scale": 8}}, {"name": "Ramp", "type": "ShaderNodeValToRGB"},
        {"name": "Dot", "type": "NodeReroute"}, {"name": "Surface", "type": "ShaderNodeBsdfPrincipled"}, {"name": "Out", "type": "ShaderNodeOutputMaterial"}],
      links=[{"from": ["Noise", 0], "to": ["Ramp", 0]}, {"from": ["Ramp", 0], "to": ["Dot", 0]}, {"from": ["Dot", 0], "to": ["Surface", "Base Color"]}, {"from": ["Surface", 0], "to": ["Out", 0]}])
    assert T("describe", target="materials/Rock/node_tree/links")["n"] == 4


@task(W, "Cut and mute links and nodes", "NODE ALL links_cut", "NODE ALL links_mute")
def _():
    cube()
    T("set_material", name="Cube", material="M")
    tree = "materials/M/node_tree"
    put(f"{tree}/links/0", is_muted=True)
    assert val(f"{tree}/links/0", "is_muted")
    T("node_graph", tree="materials/M", unlink=[{"to": ["Material Output", "Surface"]}])
    assert T("describe", target=f"{tree}/links")["n"] == 0


@task(W, "Group nodes and reuse the group")
def _():
    cube()
    T("set_material", name="Cube", material="M")
    op("node.select_all", ["Cube"], data="materials/M/node_tree", action="SELECT")
    op("node.group_make", ["Cube"], data="materials/M/node_tree")
    assert T("describe", target="node_groups")["n"] == 1


@task(W, "Give parts of one mesh different materials")
def _():
    cube()
    T("set_material", name="Cube", material="A")
    op("object.material_slot_add", ["Cube"])
    put("objects/Cube/material_slots/1", material={"ref": "materials/A"})
    T("mesh_edit", object="Cube", steps=[{"op": "select", "by": "normal", "direction": [0, 0, 1], "angle_deg": 5}, {"op": "material", "index": 1}])
    assert T("describe", target="objects/Cube/material_slots")["n"] == 2


@task(W, "Light a scene with a picture of the sky, a physical sky or a colour")
def _():
    T("world_sky", kind="sky", sun_elevation_deg=20)
    T("world_sky", kind="gradient", top=[0, 0, 1], bottom=[1, 1, 1])
    assert T("describe", target="worlds")["n"] >= 1


@task(W, "Shape light with nodes, colour temperature and light linking")
def _():
    cube()
    T("add_light", kind="area", name="Key", energy=100)
    put("lights/Key", use_temperature=True, temperature=3200)
    op("collection.create", ["Cube"], name="Lit")
    put("objects/Key/light_linking", receiver_collection={"ref": "collections/Lit"})
    near(val("lights/Key", "temperature"), 3200)


@task(W, "Displace and bump surfaces")
def _():
    cube()
    T("node_graph", tree="materials/Bumpy", create=True, nodes=[{"name": "Bump", "type": "ShaderNodeBump"}, {"name": "N", "type": "ShaderNodeTexNoise"}],
      links=[{"from": ["N", 0], "to": ["Bump", "Height"]}, {"from": ["Bump", 0], "to": ["Principled BSDF", "Normal"]}])
    put("materials/Bumpy", displacement_method="BOTH")
    assert val("materials/Bumpy/node_tree/nodes/Principled BSDF/inputs/Normal", "is_linked")
    assert val("materials/Bumpy", "displacement_method") == "BOTH"


@task(W, "Fill a space with fog or smoke shading")
def _():
    cube()
    T("node_graph", tree="materials/Fog", create=True, clear=True, nodes=[{"name": "V", "type": "ShaderNodeVolumePrincipled", "inputs": {"Density": 0.2}}, {"name": "Out", "type": "ShaderNodeOutputMaterial"}],
      links=[{"from": ["V", 0], "to": ["Out", "Volume"]}])
    op("object.material_slot_add", ["Cube"])
    put("objects/Cube/material_slots/0", material={"ref": "materials/Fog"})
    T("set_camera", location=[0, -6, 0], target=[0, 0, 0])
    T("set_world", color=[1, 1, 1], strength=1)
    fog = pixels(still(engine="cycles", samples=8))
    assert fog[24][32] != fog[2][2]


@task(W, "Animate a material")
def _():
    cube()
    T("set_material", name="Cube", material="M")
    at = "materials/M/node_tree/nodes/Principled BSDF/inputs/Roughness"
    T("animate", target=at, prop="default_value", keys=[[1, 0], [21, 1]], interpolation="LINEAR")
    put("scene", frame_current=11)
    near(val(at, "default_value"), 0.5)


@task(W, "Show a picture or numbered pictures on a surface")
def _():
    for k, colour in enumerate(((255, 0, 0), (0, 255, 0), (0, 0, 255)), 1):
        chunk = lambda kind, body: struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
        (ws / f"walk_{k:03}.png").write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", 16, 8, 8, 2, 0, 0, 0))
                                              + chunk(b"IDAT", zlib.compress((b"\0" + bytes(colour) * 16) * 8)) + chunk(b"IEND", b""))
    shown = T("show_picture", path="walk_001.png", play=True, start=10, name="Screen")
    assert (shown["frames"], shown["plays"]) == (3, [10, 12]), shown
    T("set_camera", location=[0, -2, 0], target=[0, 0, 0])
    for frame, want in ((10, 0), (11, 1), (12, 2), (30, 2)):
        put("scene", frame_current=frame)
        T("render", output="look.png", engine="cycles", samples=1, width=16, height=16, look="standard")
        seen_colour = pixels("look.png")[8][8]
        assert seen_colour[want] > 0.5 and sum(c > 0.5 for c in seen_colour[:3]) == 1, (frame, seen_colour)


gap(W, "Write shaders in code (OSL)", "Off on purpose: script nodes run code.")
seen(W, "Ready-made layered materials: rust, moss, snow, dust", "tests/surface.py", 'assert is_red(a[0]["current"][128][128]) and not any(is_red(c) for r in a[1]["current"] for c in r)', ["surface_material"])
