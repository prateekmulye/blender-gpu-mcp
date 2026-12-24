"""Exercise versioned studio publishes through real Blender MCP.

BLENDER_PATH=/path/to/Blender python3 tests/studio_publish.py SERVER NEW_FOLDER
"""
# proof: {exe} {ws}/publish
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

server = Path(sys.argv[1]).resolve()
base = Path(sys.argv[2]).resolve()
base.mkdir()
author = base / "author"
blender = os.environ.get("BLENDER_PATH") or "blender"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest(path, kind, id_, version):
    data = json.loads((author / path).read_text())
    assert [data["schema"], data["kind"], data["name"], data["version"]] == [
        "bgmcp.studio/1", kind, id_, version], data
    blend = (author / path).with_name(f"{kind}.blend")
    assert data["blend"] == {"path": blend.relative_to(author).as_posix(),
                             "bytes": blend.stat().st_size, "sha256": digest(blend)}, data
    return data


p = subprocess.Popen([str(server), "serve", "--workspace", str(author), "--toolsets", "studio,render,animation"],
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
seq = 0


def rpc(method, params):
    global seq
    seq += 1
    p.stdin.write(json.dumps(dict(jsonrpc="2.0", id=seq, method=method, params=params)) + "\n")
    p.stdin.flush()
    for line in p.stdout:
        msg = json.loads(line)
        if msg.get("id") == seq:
            return msg["result"]
    raise RuntimeError("MCP closed")


def tool(name, /, error=None, **args):
    res = rpc("tools/call", dict(name=name, arguments=args))
    message = res["content"][0]["text"]
    if error:
        assert res["isError"] and error in message, (name, message)
    else:
        assert not res["isError"], (name, message)
        return json.loads(message)


try:
    rpc("initialize", dict(protocolVersion="2025-06-18", capabilities={},
                           clientInfo={"name": "studio-publish-test", "version": "1"}))
    names = {t["name"] for t in rpc("tools/list", {})["tools"]}
    assert {"asset_publish", "asset_link", "asset_override", "shot_publish"} <= names
    for version in (1, 2):
        tool("reset_scene")
        tool("add_primitive", name=f"Beacon Revision {version}", kind="cube", size=1.25)
        tool("set_material", name=f"Beacon Revision {version}", base_color=(.7, .18, .04, 1))
        tool("asset_publish", name="beacon", version=version)
    tool("asset_publish", name="beacon", version=1, error="already exists")
    asset_v1 = manifest("studio/assets/beacon/v0001/publish.json", "asset", "beacon", 1)
    asset_v2 = manifest("studio/assets/beacon/v0002/publish.json", "asset", "beacon", 2)
    assert asset_v1["blend"]["sha256"] != asset_v2["blend"]["sha256"]
    tool("asset_link", name="beacon", version=3, error="not published")
    tool("asset_publish", name="con", version=1, error="portable lowercase")
    tool("reset_scene")
    tool("asset_override", name="beacon", version=1, error="link the asset")
    tool("asset_link", name="beacon", version=1)
    tool("asset_override", name="beacon", version=1, error="no armatures")
    assert [o["name"] for o in tool("list_objects")["objects"]] == ["Beacon Revision 1"]
    tool("batch", atomic=True, steps=[{"tool": "shot_publish", "args": {"name": "never", "version": 1}}],
         error="scene-rollback batch")
    assert not (author / "studio/shots/never").exists()
    originals = {}
    for shot, lens in [("closeup", 55), ("establish", 35)]:
        tool("reset_scene")
        tool("asset_link", name="beacon", version=1)
        tool("set_camera", location=[2, -4, 2], target=[0, 0, 0], lens_mm=lens)
        tool("add_light", kind="point", name="Key", energy=250, location=[0, -2, 3])
        tool("set_timeline", fps=24, frame_start=1, frame_end=6)
        tool("render", output=f"{shot}-reference.png", engine="cycles", device="cpu",
             samples=1, width=128, height=64, return_image=False)
        tool("shot_publish", name=shot, version=1)
        relative = f"studio/shots/{shot}/v0001/publish.json"
        record = manifest(relative, "shot", shot, 1)
        assert record["assets"] == [asset_v1] and record["frames"] == [1, 6], record
        for f in (author / relative, author / record["blend"]["path"]):
            originals[f] = digest(f)
    canonical = "studio/shots/establish/v0001/shot.blend"
    tool("save_blend", output=canonical, error="reserved for publish tools")
    tool("save_blend", output=canonical.replace("studio", "STUDIO", 1), error="reserved for publish tools")
    if os.name != "nt":
        (author / "alias").symlink_to(author / "studio", target_is_directory=True)
        tool("save_blend", output=canonical.replace("studio", "alias", 1), error="reserved for publish tools")
    tool("shot_publish", name="establish", version=1, error="already exists")
    # Edited-by-hand content must fail its old pin, even if it is a readable Blender file.
    asset_blend = author / asset_v1["blend"]["path"]
    original_asset = asset_blend.read_bytes()
    shutil.copyfile(author / asset_v2["blend"]["path"], asset_blend)
    try:
        tool("shot_publish", name="establish", version=3, error="checksum mismatch")
        tool("asset_link", name="beacon", version=1, error="checksum mismatch")
        tool("asset_override", name="beacon", version=1, error="checksum mismatch")
    finally:
        asset_blend.write_bytes(original_asset)
    tool("reset_scene")
    tool("armature_new", name="Shared Rig", bones=[
        {"name": "Root", "head": [0, 0, 0], "tail": [0, 1, 0]},
    ])
    rig_asset = tool("asset_publish", name="rig", version=1)
    tool("pose_keys", armature="Shared Rig", action="Pinned Source Pose", keys=[
        {"frame": 1, "bones": {"Root": {"location": [4, 0, 0]}}},
    ])
    animated_asset = tool("asset_publish", name="animated-rig", version=1)
    before = digest(author / animated_asset["blend"]["path"])
    tool("reset_scene")
    tool("asset_link", name="animated-rig", version=1)
    tool("pose_keys", armature="Shared Rig", error="editable local armature", keys=[
        {"frame": 1, "bones": {"Root": {"location": [2, 0, 0]}}},
    ])
    animated_override = tool("asset_override", name="animated-rig", version=1)
    tool("pose_keys", armature=animated_override["armatures"][0], error="active action is linked",
         action="Do Not Rename", keys=[{"frame": 1, "bones": {"Root": {"location": [2, 0, 0]}}}])
    assert digest(author / animated_asset["blend"]["path"]) == before
    assert tool("shot_publish", name="animated", version=1)["assets"] == [animated_asset]
    tool("reset_scene")
    tool("asset_link", name="rig", version=1)
    override = tool("asset_override", name="rig", version=1)
    assert override["asset"] == rig_asset and len(override["armatures"]) == 1, override
    assert tool("asset_override", name="rig", version=1) == override
    assert tool("asset_link", name="rig", version=1) == rig_asset
    armature, = override["armatures"]
    assert [o["name"] for o in tool("list_objects")["objects"]] == [armature]
    tool("pose_keys", armature=armature, action="Local Shot Pose", keys=[
        {"frame": 1, "bones": {"Root": {"location": [2, 0, 0]}}},
    ])
    assert tool("shot_publish", name="posed", version=1)["assets"] == [rig_asset]
finally:
    p.stdin.close()
    assert p.wait(timeout=30) == 0

profile = base / "clean-profile"
profile.mkdir()
env = dict(os.environ, HOME=str(profile), BLENDER_USER_RESOURCES=str(profile / "blender"))
work = author / "work"
work.mkdir()
revision = f"""
import bpy, sys
sys.path.insert(0, {str(Path(__file__).resolve().parents[1] / "addon")!r})
from gpu_mcp_bridge import bridge, ops_studio
from pathlib import Path
from unittest.mock import patch
bridge.configure({str(author)!r})
bpy.ops.wm.save_as_mainfile(filepath={str(work / "establish.blend")!r}, relative_remap=True)
assert bpy.context.scene.camera.data.lens == 35
author_file = bpy.data.filepath
# Link after saving the author file, so Blender starts with an absolute path.
bpy.data.libraries.remove(bpy.data.libraries[0])
response = bridge.handle({{"op":"asset_link", "args":{{"name":"beacon", "version":1}}}})
assert response["ok"], response
library = bpy.data.libraries[0]
path = library.filepath
assert Path(path).is_absolute(), path
if sys.platform != "win32":
    alias = Path({str(work / "alias.blend")!r})
    alias.symlink_to(Path(bpy.path.abspath(path)).resolve())
    library.filepath = str(alias)
    response = bridge.handle({{"op":"shot_publish", "args":{{"name":"aliased", "version":1}}}})
    assert not response["ok"] and "pinned studio asset" in response["error"], response
    library.filepath = path

# Force the real save to fail after link paths have been set for the copy.
def fail_save(_target, _record, write_blend):
    write_blend(Path(author_file) / "shot.blend")

with patch.object(ops_studio, "_publish", fail_save):
    response = bridge.handle({{"op":"shot_publish", "args":{{"name":"failed", "version":1}}}})
    assert not response["ok"], response
assert bpy.data.filepath == author_file and library.filepath == path, library.filepath

for op, args in [
    ("set_camera", {{"location":[2,-4,2], "target":[0,0,0], "lens_mm":42}}),
    ("shot_publish", {{"name":"establish", "version":2}}),
]:
    response = bridge.handle({{"op":op, "args":args}})
    assert response["ok"], response
assert bpy.data.filepath == author_file and library.filepath == path, library.filepath
"""


def open_blender(path, script):
    # Both Blender and the bpy-wheel runner accept script files.
    with tempfile.TemporaryDirectory(dir=base) as folder:
        launcher = Path(folder) / "reopen.py"
        launcher.write_text(
            f"import bpy\n"
            f"assert bpy.ops.wm.open_mainfile(filepath={str(path)!r}, use_scripts=False) == {{'FINISHED'}}\n"
            + script, encoding="utf-8")
        return subprocess.run(
            [blender, "--background", "--factory-startup", "--disable-autoexec",
             "--python-exit-code", "1", "-P", str(launcher)],
            env=env, check=True, text=True, capture_output=True, timeout=60)


try:
    open_blender(author / canonical, revision)
except subprocess.CalledProcessError as exc:
    print(exc.stdout, exc.stderr, file=sys.stderr)
    raise
revised = manifest("studio/shots/establish/v0002/publish.json", "shot", "establish", 2)
assert revised["assets"] == [asset_v1] and revised["blend"]["sha256"] != originals[author / canonical]
assert all(digest(path) == old for path, old in originals.items())

clean = base / "clean"
clean.mkdir()
shutil.copytree(author / "studio", clean / "studio")
author.rename(base / "author-unavailable")
assert not author.exists()
verify = """
import bpy, json
assert len(bpy.data.libraries) == 1
library = bpy.data.libraries[0]
assert library.filepath.replace('\\\\','/').startswith('//../../../assets/beacon/v0001/')
beacon = bpy.context.scene.objects['Beacon Revision 1']
assert beacon.library == library and len(beacon.data.vertices) == 8
assert 'Beacon Revision 2' not in bpy.context.scene.objects
print('STUDIO_RESULT', json.dumps([bpy.context.scene.camera.data.lens,
                                  bpy.context.scene.frame_start, bpy.context.scene.frame_end]))
"""
for shot, version, expected_lens in [("closeup", 1, 55), ("establish", 1, 35), ("establish", 2, 42)]:
    path = clean / "studio" / "shots" / shot / f"v{version:04d}" / "shot.blend"
    reopened = open_blender(path, verify)
    result, = [line.removeprefix("STUDIO_RESULT ") for line in reopened.stdout.splitlines()
               if line.startswith("STUDIO_RESULT ")]
    assert json.loads(result) == [expected_lens, 1, 6], reopened.stdout
    print(f"reopened {shot} v{version:04d}: lens {expected_lens}, shared beacon v0001, frames 1–6")
print("verified both pinned asset versions, immutable original shots, and isolated revision")

rig_reopened = open_blender(clean / "studio/shots/posed/v0001/shot.blend", f"""
import sys
sys.path.insert(0, {str(Path(__file__).resolve().parents[1] / "addon")!r})
from gpu_mcp_bridge import bridge
bridge.configure({str(clean)!r})
scene = bpy.context.scene
rig, = scene.objects
linked_name = rig.override_library.hierarchy_root.override_library.reference.name
assert linked_name == "rig"
overrides = [c for c in scene.collection.children if c.override_library is not None]
result = bridge.handle({{"op":"asset_override", "args":{{"name":"rig", "version":1}}}})
assert result["ok"] and result["result"]["armatures"] == [rig.name], result
assert [c for c in scene.collection.children if c.override_library is not None] == overrides
assert rig.library is None and rig.override_library.reference.library
assert rig.override_library.reference.animation_data is None
action = rig.animation_data.action
assert action.name == 'Local Shot Pose' and action.library is None
bpy.context.scene.frame_set(1)
assert rig.pose.bones['Root'].location.x == 2
print('STUDIO OVERRIDE REOPEN PASS')
""")
assert "STUDIO OVERRIDE REOPEN PASS" in rig_reopened.stdout, rig_reopened.stdout
print("typed rig override reused one local hierarchy and reopened a pinned, posed shot")

animated_reopened = open_blender(clean / "studio/shots/animated/v0001/shot.blend", """
rig, = bpy.context.scene.objects
action = rig.animation_data.action
assert action.name == 'Pinned Source Pose' and action.library is not None
bpy.context.scene.frame_set(1)
assert rig.pose.bones['Root'].location.x == 4
print('STUDIO LINKED ACTION UNCHANGED')
""")
assert "STUDIO LINKED ACTION UNCHANGED" in animated_reopened.stdout, animated_reopened.stdout
print("refused pose keys on linked action; reopened publish with original action and pose")
