"""BLENDER_PATH=/path/to/blender python3 tests/sculpt_precision.py target/debug/blender-gpu-mcp NEW_OUT_DIR."""
# proof: {exe} {ws}
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys


def blender_fixture(action, workspace):
    import bpy

    def mesh_object(name, verts, faces, loose_edges=()):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(verts, loose_edges, faces)
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(obj)
        return obj

    def coordinates():
        return {obj.name: [struct.pack("<fff", *vert.co).hex() for vert in obj.data.vertices]
                for obj in bpy.context.scene.objects if obj.type == "MESH"}

    if action == "create":
        bpy.ops.wm.read_factory_settings(use_empty=True)
        # One quad strip folds back close to the seed, plus an independent nearby sheet.
        cols = [(0, 0), (0.04, 0), (-0.01, 0.05), (0.01, 0.02)]
        verts = [(x, y, z) for x, z in cols for y in (0, 0.2)]
        verts += [(x, y, 0.00002) for x in (0, 0.04) for y in (0, 0.2)]
        faces = [(n, n+2, n+3, n+1) for n in (0, 2, 4, 8)]
        # A loose shortcut to the folded tip must not count as a path along faces.
        patch = mesh_object("Patch", verts, faces, [(0, 6)])
        patch.scale = (3, 2, 0.5)
        patch.location.x = 0.1234567
        shared = mesh_object("Shared", verts, faces)
        bpy.context.scene.collection.objects.link(bpy.data.objects.new("Second user", shared.data))
        modified = mesh_object("Modified", verts, faces)
        modified.modifiers.new("Subdivision", "SUBSURF")
        keyed = mesh_object("Keyed", verts, faces)
        keyed.shape_key_add(name="Basis")
        collapsed = mesh_object("Collapsed", verts, faces)
        collapsed.scale.x = 0
        (workspace / "before.json").write_text(json.dumps(coordinates()))
        bpy.ops.wm.save_as_mainfile(filepath=str(workspace / ".bgmcp/autosave.blend"))
        return

    before = json.loads((workspace / "before.json").read_text())
    bpy.ops.wm.open_mainfile(filepath=str(workspace / "preview.blend"))
    assert coordinates() == before, "dry run or refusal changed stored coordinates"
    bpy.ops.wm.open_mainfile(filepath=str(workspace / "result.blend"))
    after = coordinates()
    patch = after.pop("Patch")
    original = before.pop("Patch")
    assert after == before, "another object's coordinates changed"
    assert [i for i, (a, b) in enumerate(zip(original, patch)) if a != b] == [0, 2], (
        "actual changed vertices must exclude the folded tip, loose shortcut and disconnected sheet",
        [i for i, (a, b) in enumerate(zip(original, patch)) if a != b],
    )
    delta = []
    for index, falloff in ((0, 1), (2, 7 / 27)):
        a, b = (struct.unpack("<fff", bytes.fromhex(rows[index])) for rows in (original, patch))
        delta.append(tuple((bv - av) * scale for av, bv, scale in zip(a, b, (3, 2, 0.5))))
        assert all(math.isclose(x, y * falloff, abs_tol=1e-8)
                   for x, y in zip(delta[-1], (0.00003, 0, 0.00004))), delta
    assert round(max(math.hypot(*world_delta) for world_delta in delta) * 1e9) == 50_000, delta
    print("Blender readback: 2 changed vertices, 50000 nm maximum, other coordinates byte-identical")


def main(exe, workspace):
    blender = os.environ["BLENDER_PATH"]
    (workspace / ".bgmcp").mkdir(parents=True)

    def fixture(action):
        subprocess.run([blender, "-b", "--factory-startup", "--disable-autoexec",
                        "--python-exit-code", "1", "-P", os.environ.get("BGMCP_WITNESS", __file__), "--", action, str(workspace)],
                       check=True, timeout=60)

    fixture("create")
    journal = workspace / ".bgmcp/journal.jsonl"
    with subprocess.Popen([exe, "serve", "--workspace", str(workspace), "--structured"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as server:
        request_id = 0

        def rpc(method, **params):
            nonlocal request_id
            request_id += 1
            request = dict(jsonrpc="2.0", id=request_id, method=method, params=params)
            server.stdin.write(json.dumps(request) + "\n")
            server.stdin.flush()
            for line in server.stdout:
                response = json.loads(line)
                if response.get("id") == request_id:
                    return response["result"]
            raise RuntimeError(f"MCP disconnected during {method}")

        def call(tool, *, error=None, **kwargs):
            result = rpc("tools/call", name=tool, arguments=kwargs)
            message = result["content"][0]["text"]
            if error:
                assert result["isError"] and error in message, (tool, result)
                print(f"MCP {tool} refused: {message}", flush=True)
                return
            assert not result["isError"], (tool, result)
            return result["structuredContent"]

        try:
            rpc("initialize", protocolVersion="2025-06-18", capabilities={},
                clientInfo={"name": "sculpt-precision", "version": "0"})
            call("toolsets", enable=["sculpt"])
            tools = {tool["name"]: tool for tool in rpc("tools/list")["tools"]}
            assert tools["sculpt_probe"]["annotations"]["readOnlyHint"] is True
            assert tools["sculpt_micro_edit"]["annotations"]["readOnlyHint"] is False
            anchor = call("sculpt_probe", name="Patch", world_point=[0.1234567, 0, 0], max_distance=0.0001)
            assert anchor["seed_vertex"] == 0 and anchor["seed_world_nm"] == [123456702, 0, 0], anchor
            assert anchor["backend"] == "CPU", anchor
            call("sculpt_probe", error="within max_distance", name="Patch",
                 world_point=[0.1234567, 0, 0.001], max_distance=0.0001)
            params = dict(name="Patch", seed_vertex=anchor["seed_vertex"],
                          expected_seed_world=[x / 1e9 for x in anchor["seed_world_nm"]],
                          seed_tolerance=1e-8, radius=0.18, offset=[0.00003, 0, 0.00004])
            autosave = workspace / ".bgmcp/autosave.blend"
            autostamp = autosave.stat().st_mtime_ns
            preview = call("sculpt_micro_edit", dry_run=True, **params)
            assert preview == dict(name="Patch", dry_run=True, backend="CPU",
                                   vertex_moves=2, max_displacement_nm=50_000), preview
            call("batch", steps=[{"tool": "sculpt_micro_edit", "args": dict(params, dry_run=True)}])
            unchanged = call("sculpt_micro_edit", **dict(params, offset=[0, 0, 0]))
            assert unchanged == dict(preview, dry_run=False, vertex_moves=0, max_displacement_nm=0), unchanged
            assert autosave.stat().st_mtime_ns == autostamp and not journal.exists(), (
                "probe, dry run, dry-run batch or zero-offset apply journaled or autosaved"
            )
            call("sculpt_micro_edit", error="seed position is stale",
                 **dict(params, expected_seed_world=[0, 0, 0]))
            call("sculpt_micro_edit", error="seed_vertex", **dict(params, seed_vertex=15))
            call("sculpt_micro_edit", error="offset", **dict(params, offset=[0, 0, 2]))
            for name, error in (("Shared", "single-user"), ("Modified", "no modifiers"),
                                ("Keyed", "no modifiers or shape keys"), ("Collapsed", "singular")):
                call("sculpt_micro_edit", error=error, **dict(params, name=name, expected_seed_world=[0, 0, 0]))
            call("save_blend", output="preview.blend")
            applied = call("sculpt_micro_edit", **params)
            assert applied == dict(preview, dry_run=False), (preview, applied)
            print(f"MCP applied: {applied}", flush=True)
            call("sculpt_micro_edit", error="seed position is stale", **params)
            call("save_blend", output="result.blend")
            steps = [json.loads(row) for row in journal.read_text().splitlines()]
            edits = [row for row in steps if row["tool"] == "sculpt_micro_edit"]
            assert len(edits) == 1 and not edits[0]["args"].get("dry_run"), edits
        finally:
            server.stdin.close()
            assert server.wait(timeout=60) == 0
    fixture("verify")


if __name__ == "__main__":
    if "--" in sys.argv:
        action, path = sys.argv[sys.argv.index("--") + 1:]
        blender_fixture(action, Path(path))
    else:
        exe, path = sys.argv[1:]
        main(str(Path(exe).resolve()), Path(path).resolve())
