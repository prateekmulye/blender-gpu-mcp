"""Exercise a production-style two-armature rig through native desktop MCP.

python3 tests/desktop_linked_rig.py SERVER BLENDER NEW_EVIDENCE_FOLDER
Requires the MCP Python SDK and a local Blender desktop session.
"""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

binary, blender, run = (Path(x).resolve() for x in sys.argv[1:])
run.mkdir()
author = run / "author"
author.mkdir()
records = {}
local_author = """
from bpy_extras import anim_utils
for child in tuple(scene.collection.children):
    scene.collection.children.unlink(child)

def make_rig(name, second_bone):
    collection = bpy.data.collections.new(name + " setup")
    scene.collection.children.link(collection)
    data = bpy.data.armatures.new(name + " skeleton")
    rig = bpy.data.objects.new(name, data)
    collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    root = data.edit_bones.new("Root")
    root.head, root.tail = (0, 0, 0), (0, 1, 0)
    tip = data.edit_bones.new(second_bone)
    tip.head, tip.tail, tip.parent = (0, 1, 0), (0, 2, 0), root
    bpy.ops.object.mode_set(mode="OBJECT")
    rig.select_set(False)
    return rig, collection

controls, control_group = make_rig("Controls", "Hand")
deform, deform_group = make_rig("Deform", "Wrist")
wrist = deform.pose.bones["Wrist"]
follow = wrist.constraints.new("COPY_LOCATION")
follow.name = "Follow hand"
follow.target, follow.subtarget = controls, "Hand"
follow.target_space = follow.owner_space = "POSE"
follow.use_y = follow.use_z = False

follow = deform.constraints.new("COPY_SCALE")
follow.name = "Follow control scale"
follow.target = controls

mesh = bpy.data.meshes.new("Skin")
mesh.from_pydata([(0, 1.25, 0), (0.25, 1.5, 0), (0, 1.75, 0)], [], [(0, 1, 2)])
mesh.update()
skin = bpy.data.objects.new("Skinned sleeve", mesh)
deform_group.objects.link(skin)
wgt = skin.vertex_groups.new(name="Wrist")
wgt.add([0, 1, 2], 1.0, "REPLACE")
modifier = skin.modifiers.new(name="Sleeve armature", type="ARMATURE")
modifier.object = deform

action = bpy.data.actions.new("Shared blocking")
for rig, name, axis, end in ((deform, "Wrist", 2, 2.0), (controls, "Hand", 0, 1.0)):
    ad = rig.animation_data_create()
    slot = action.slots.new(id_type="OBJECT", name=rig.name)
    ad.action, ad.action_slot = action, slot
    bone = rig.pose.bones[name]
    for frame, value in [(1, 0.0), (9, end)]:
        bone.location[axis] = value
        bone.keyframe_insert("location", frame=frame, index=axis)
    for curve in anim_utils.action_get_channelbag_for_slot(action, slot).fcurves:
        for key in curve.keyframe_points:
            key.interpolation = "LINEAR"
assert controls.animation_data.action == deform.animation_data.action
assert controls.animation_data.action_slot != deform.animation_data.action_slot
"""
inspect = """
from bpy_extras import anim_utils
rigs = {o.override_library.reference.name: o for o in scene.objects
        if o.type == "ARMATURE" and o.override_library}
assert set(rigs) == {"Controls", "Deform"}
controls, deform = rigs["Controls"], rigs["Deform"]
lib = controls.override_library.reference.library
resolved = Path(bpy.path.abspath(lib.filepath)).resolve()
assert resolved.is_relative_to(Path(bpy.data.filepath).parents[3])
assert lib.filepath.replace(chr(92), "/").startswith("//../../../assets/stunt-rig/v0001/")
source = controls.override_library.reference.animation_data
assert source.action == deform.override_library.reference.animation_data.action
assert source.action.name == "Shared blocking" and source.action.library == lib
assert [slot.identifier for slot in source.action.slots] == ["OBDeform", "OBControls"]
source_bag = anim_utils.action_get_channelbag_for_slot(source.action, source.action_slot)
assert source_bag.fcurves.find('pose.bones["Hand"].location', index=0).evaluate(9) == 1
assert deform.animation_data.action == source.action
assert controls.animation_data.action_slot.identifier == source.action_slot.identifier
assert deform.animation_data.action_slot.identifier != source.action_slot.identifier
assert deform.constraints["Follow control scale"].target == controls
assert deform.pose.bones["Wrist"].constraints["Follow hand"].target == controls
assert deform.pose.bones["Wrist"].constraints["Follow hand"].subtarget == "Hand"
skin, = [o for o in scene.objects if o.type == "MESH" and o.override_library]
assert skin.modifiers["Sleeve armature"].object == deform
samples = []
for frame in (1, 5, 9):
    scene.frame_set(frame)
    evaluated = skin.evaluated_get(bpy.context.evaluated_depsgraph_get())
    samples.append([round(v, 5) for v in evaluated.data.vertices[1].co])
action = controls.animation_data.action
info.update(action=action.name, action_is_local=action.library is None and not action.override_library,
            slots=[controls.animation_data.action_slot.identifier, deform.animation_data.action_slot.identifier],
            constraints=["Follow control scale", "Follow hand"], samples=samples,
            asset_sha256=hashlib.sha256(resolved.read_bytes()).hexdigest())
"""

def desktop(label, workspace, local_code="", filepath=None, dispatch=None):
    home = run / label
    home.mkdir()
    env = dict(os.environ, HOME=str(home), BLENDER_USER_RESOURCES=str(home / "blender"),
               XDG_CONFIG_HOME=str(home / ".config"))
    subprocess.run([binary, "token"], env=env, check=True, capture_output=True)
    bridge = Path(subprocess.check_output([binary, "bridge-path"], env=env, text=True).strip())
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    entry = home / "start.py"
    entry.write_text(f"""import bpy, hashlib, json, sys
from pathlib import Path
assert bpy.app.version == (5, 3, 0) and not bpy.app.background
info = dict(build=bpy.app.build_hash.decode(), background=bpy.app.background, path=bpy.data.filepath)
scene = bpy.context.scene
{local_code}
def ready():
    if {bool(dispatch)!r}:
        sys.path.insert(0, {str(bridge.parent)!r})
        from gpu_mcp_bridge import live
        live.start({port}, {str(workspace)!r})
    print("READY", json.dumps(info), flush=True)
    return None
bpy.app.timers.register(ready, first_interval=0.2)
""", encoding="utf-8")
    cmd = [str(blender), "--factory-startup", "--disable-autoexec"]
    if filepath:
        cmd.append(str(filepath))
    cmd += ["--python-exit-code", "1", "--python", str(entry)]
    log = run / f"{label}.log"
    with log.open("w") as out:
        process = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT, env=env)
    try:
        deadline = time.monotonic() + 30
        while process.poll() is None and time.monotonic() < deadline:
            line = next((line for line in log.read_text().splitlines() if line.startswith("READY ")), None)
            if line:
                result = records[label] = {"desktop": json.loads(line[6:])}
                if dispatch:
                    result["mcp"] = asyncio.run(mcp_dispatch(dispatch, result["desktop"], port, env, workspace))
                return result
            time.sleep(0.15)
        raise RuntimeError(log.read_text())
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)


async def mcp_dispatch(dispatch, info, port, env, workspace):
    params = StdioServerParameters(command=str(binary), args=["serve", "--live", "--port", str(port),
        "--workspace", str(workspace), "--toolsets", "studio,animation"], env=env)
    async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
        await client.initialize()

        async def call(tool, *, error=None, **args):
            result = await client.call_tool(tool, args)
            if error:
                assert result.isError and error in result.content[0].text, (tool, result.content)
                return None
            assert not result.isError, (tool, result.content)
            return json.loads(result.content[0].text)

        return await dispatch(call, info)


async def create(call, _):
    pin = await call("asset_publish", name="stunt-rig", version=1)
    await call("reset_scene")
    await call("asset_link", name="stunt-rig", version=1)
    await call("save_blend", output="linked.blend")
    return pin


def work(shot, revision, distance=None):
    async def edit(call, _):
        override = await call("asset_override", name="stunt-rig", version=1)
        assert override["asset"] == pin and len(override["armatures"]) == 2
        assert await call("asset_override", name="stunt-rig", version=1) == override
        controls, = [name for name in override["armatures"] if name.startswith("Controls")]
        if distance is not None:
            options = dict(armature=controls, action="Hero pickup", interpolation="LINEAR",
                           keys=[{"frame": 9, "bones": {"Hand": {"location": [distance, 0, 0]}}}])
            await call("pose_keys", error="active action is linked", **options)
            await call("pose_keys", error="no bone named", copy_linked_action=True, **{
                **options, "keys": [{"frame": 9, "bones": {"Missing": {"location": [6, 0, 0]}}}]})
            # The failed request must not localize the active action.
            await call("pose_keys", error="active action is linked", **options)
            result = await call("pose_keys", copy_linked_action=True, **options)
            assert result["action"] == "Hero pickup"
        await call("set_timeline", frame_start=1, frame_end=9)
        result = await call("shot_publish", name=shot, version=revision)
        assert result["assets"] == [pin]
        return result
    return edit


def hashes(root, relatives):
    return {str(path): hashlib.sha256((root / path).read_bytes()).hexdigest() for path in relatives}


pin = desktop("asset-author", author, local_author, dispatch=create)["mcp"]
for shot in ("hero", "sibling"):
    desktop(f"{shot}-author", author, filepath=author / "linked.blend", dispatch=work(shot, 1))
prior = sorted(p.relative_to(author) for p in (author / "studio").rglob("*") if p.is_file())
original = hashes(author, prior)
desktop("hero-revision", author, filepath=author / "studio/shots/hero/v0001/shot.blend",
        dispatch=work("hero", 2, 3.0))
assert hashes(author, prior) == original
clean = run / "relocated"
shutil.copytree(author / "studio", clean / "studio")
author.rename(run / "author-unavailable")
assert not author.exists() and hashes(clean, prior) == original

for shot, version in (("hero", 1), ("hero", 2), ("sibling", 1)):
    path = clean / f"studio/shots/{shot}/v{version:04}/shot.blend"
    readback = desktop(f"{shot}-v{version}-reopen", clean, inspect, path)["desktop"]
    assert readback["asset_sha256"] == pin["blend"]["sha256"]
    assert readback["action_is_local"] == (version == 2)
    assert readback["action"] == ("Hero pickup" if version == 2 else "Shared blocking")
    assert readback["samples"] == (
        [[0.25, 1.5, 0.0], [1.75, 1.5, 1.0], [3.25, 1.5, 2.0]] if version == 2 else
        [[0.25, 1.5, 0.0], [0.75, 1.5, 1.0], [1.25, 1.5, 2.0]]
    ), readback
records["unchanged_sha256"] = original
(run / "rig-readback.json").write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
print("TWO-ARMATURE CONSTRAINED RIG REOPEN PASS")
