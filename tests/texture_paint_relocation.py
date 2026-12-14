"""Exercise a desktop Texture Paint stroke, typed studio publishes, and relocated readback.

BLENDER_PATH=/path/to/Blender python3 tests/texture_paint_relocation.py SERVER NEW_FOLDER
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canvas_state(obj):
    """Check UVs and the actual shader input, then read back the image."""
    assert obj.data.uv_layers.active.name == "Paint UV"
    assert [tuple(item.vector) for item in obj.data.uv_layers.active.uv] == [
        (0, 0), (1, 0), (1, 1), (0, 1)]
    shader = obj.active_material.node_tree.nodes.get("Principled BSDF")
    link, = shader.inputs["Base Color"].links
    assert link.from_socket.name == "Color" and link.from_node.type == "TEX_IMAGE"
    image = link.from_node.image
    assert image.colorspace_settings.name == "sRGB" and tuple(image.size) == (64, 64)
    pixels = bytes(round(channel * 255) for channel in image.pixels)
    center = 4 * (32 * 64 + 32)
    return image, {
        "pixel_sha256": hashlib.sha256(pixels).hexdigest(),
        "center_rgba": list(pixels[center:center + 4]),
        "corner_rgba": list(pixels[:4]),
        "packed_sha256": hashlib.sha256(image.packed_file.data).hexdigest() if image.packed_file else None,
        "uv": obj.data.uv_layers.active.name,
        "colorspace": image.colorspace_settings.name,
    }


def create_canvas(bpy, workspace):
    scene = bpy.context.scene
    for obj in list(scene.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    mesh = bpy.data.meshes.new("Canvas")
    mesh.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [], [(0, 1, 2, 3)])
    mesh.update()
    uv = mesh.uv_layers.new(name="Paint UV")
    for corner, coord in zip(uv.uv, ((0, 0), (1, 0), (1, 1), (0, 1))):
        corner.vector = coord
    obj = bpy.data.objects.new("Canvas", mesh)
    scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    image = bpy.data.images.new("Painted swatch", 64, 64)
    image.generated_color = (0.3, 0.3, 0.3, 1)
    image.filepath_raw = str(workspace / "swatch.png")
    image.file_format = "PNG"
    image.save()
    image.source = "FILE"
    image.reload()
    material = bpy.data.materials.new("Painted material")
    obj.data.materials.append(material)
    material.use_nodes = True
    nodes = material.node_tree.nodes
    texture = nodes.new("ShaderNodeTexImage")
    texture.image = image
    nodes.active = texture
    material.node_tree.links.new(texture.outputs["Color"], nodes["Principled BSDF"].inputs["Base Color"])
    return obj


def artist_handoff(bpy, workspace, ready):
    """Set up the actual Texture Paint workspace, then apply one native brush stroke."""
    from bpy_extras.view3d_utils import location_3d_to_region_2d
    from mathutils import Quaternion, Vector

    window = bpy.context.window
    paint_workspace = bpy.data.workspaces["Texture Paint"]
    if window.workspace != paint_workspace:
        window.workspace = paint_workspace
        return 0.2
    obj = create_canvas(bpy, workspace)
    image, before = canvas_state(obj)
    area = next(area for area in window.screen.areas if area.type == "VIEW_3D")
    region = next(region for region in area.regions if region.type == "WINDOW")
    view = area.spaces.active.region_3d
    view.view_rotation = Quaternion((1, 0, 0, 0))
    view.view_location = (0, 0, 0)
    view.view_perspective = "ORTHO"
    view.view_distance = 4
    with bpy.context.temp_override(window=window, area=area, region=region):
        assert bpy.ops.object.mode_set(mode="TEXTURE_PAINT") == {"FINISHED"}

    def stroke():
        # Wait for the viewport projection and Texture Paint brush to initialize.
        with bpy.context.temp_override(window=window, area=area, region=region):
            assert bpy.context.mode == "PAINT_TEXTURE"
            mode = bpy.context.mode
            brush = bpy.context.tool_settings.image_paint.brush
            assert brush and bpy.ops.paint.image_paint.poll()
            brush.strength = 1
            points = []
            for step in range(9):
                location = Vector((-0.2 + step * 0.05, 0, 0))
                mouse = tuple(location_3d_to_region_2d(region, view, location))
                points.append(dict(name="", mouse=mouse, mouse_event=mouse, location=tuple(location),
                                   pressure=1.0, x_tilt=0.0, y_tilt=0.0, size=35, time=step * 0.025,
                                   is_start=step == 0))
            assert bpy.ops.paint.image_paint(stroke=points, override_location=True) == {"FINISHED"}
            assert image.is_dirty
            assert bpy.ops.object.mode_set(mode="OBJECT") == {"FINISHED"}
        image.save()
        _, after = canvas_state(obj)
        assert after["pixel_sha256"] != before["pixel_sha256"]
        assert after["center_rgba"] != before["center_rgba"]
        assert after["corner_rgba"] == before["corner_rgba"] == [77, 77, 77, 255]
        assert not after["packed_sha256"]
        assert bpy.ops.wm.save_as_mainfile(filepath=str(workspace / "author.blend")) == {"FINISHED"}
        ready({"paint_mode": mode, "brush": brush.name, "before": before, "after": after})

    bpy.app.timers.register(stroke, first_interval=0.5)
    return None


def blender_worker(role, workspace, bridge, port):
    import bpy

    assert not bpy.app.background and bpy.app.version == (5, 3, 0)

    def ready(info):
        if role in {"external", "pack"}:
            sys.path.insert(0, str(bridge.parent))
            from gpu_mcp_bridge import live
            live.start(port, str(workspace))
        info.update(build=bpy.app.build_hash.decode(), background=bpy.app.background)
        print("PAINT_READY", json.dumps(info), flush=True)
        if role in {"artist", "readback"}:
            bpy.app.timers.register(bpy.ops.wm.quit_blender, first_interval=0.1)

    def start():
        if role == "artist":
            return artist_handoff(bpy, workspace, ready)
        obj = bpy.context.scene.objects["Canvas"]
        if role in {"external", "pack"}:
            # The stock paint tool imports a UI-only brush. Remove only that unused
            # linked datablock and its library from this disposable authoring copy.
            brush_dir = Path(bpy.utils.system_resource("DATAFILES")) / "assets" / "brushes"
            for library in list(bpy.data.libraries):
                brush_path = brush_dir / "essentials_brushes-mesh_texture.blend"
                assert Path(bpy.path.abspath(library.filepath)).resolve() == brush_path
                entries = [data for data in bpy.data.user_map() if data.library == library]
                assert entries and all(isinstance(data, bpy.types.Brush) and data.users == 0 for data in entries)
                bpy.data.libraries.remove(library)
        if role == "pack":
            image, external = canvas_state(obj)
            assert not external["packed_sha256"]
            image.pack()
        _, state = canvas_state(obj)
        if role == "readback":
            library = obj.library
            assert library and library.filepath.startswith("//")
            library_path = Path(bpy.path.abspath(library.filepath)).resolve()
            assert library_path == workspace / "studio/assets/canvas/v0001/asset.blend"
            state["library_sha256"] = digest(library_path)
        ready(state)
        return None

    bpy.app.timers.register(start, first_interval=0.2)


class Client:
    """Small stdio MCP driver for this desktop test."""

    def __init__(self, process):
        self.process = process
        self.request_id = 0

    def rpc(self, method, params, notify=False):
        process = self.process
        self.request_id += 1
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            message["id"] = self.request_id
        process.stdin.write(json.dumps(message) + "\n")
        process.stdin.flush()
        if not notify:
            for line in process.stdout:
                response = json.loads(line)
                if response.get("id") == self.request_id:
                    return response["result"]
            raise AssertionError(f"MCP closed while handling {method}")

    def tool(self, name, /, *, error=None, **args):
        result = self.rpc("tools/call", {"name": name, "arguments": args})
        message = result["content"][0]["text"]
        if error:
            assert result["isError"] and error in message, (name, message)
        else:
            assert not result["isError"], (name, message)
            return json.loads(message)


def desktop(binary, blender, base, role, workspace, filepath=None, act=None):
    home = base / f"{role}-profile"
    home.mkdir()
    env = dict(os.environ, HOME=str(home), BLENDER_USER_RESOURCES=str(home / "blender"),
               XDG_CONFIG_HOME=str(home / ".config"), TMPDIR=str(home))
    bridge = Path()
    if act:
        subprocess.run([binary, "token"], env=env, check=True, capture_output=True)
        bridge = Path(subprocess.check_output([binary, "bridge-path"], env=env, text=True).strip())
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    command = [blender, "--factory-startup", "--disable-autoexec"]
    if filepath:
        command.append(filepath)
    command.extend(["--python-exit-code", "1", "--python", Path(__file__).resolve(),
                    "--", "--blender-worker", role, workspace, bridge, str(port)])
    log = base / f"{role}.log"
    with log.open("w") as output, subprocess.Popen(command, env=env, stdout=output, stderr=subprocess.STDOUT) as app:
        try:
            deadline = time.monotonic() + 60
            while app.poll() is None and time.monotonic() < deadline:
                state = next((json.loads(line.removeprefix("PAINT_READY ")) for line in log.read_text().splitlines()
                              if line.startswith("PAINT_READY ")), None)
                if state is not None:
                    break
                time.sleep(0.1)
            else:
                raise AssertionError(log.read_text())
            if act:
                command = [binary, "serve", "--live", "--port", str(port), "--workspace", workspace,
                           "--toolsets", "studio"]
                with subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as server:
                    try:
                        client = Client(server)
                        client.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                                  "clientInfo": {"name": "texture-paint-test", "version": "1"}})
                        client.rpc("notifications/initialized", {}, notify=True)
                        state["mcp"] = act(client)
                    finally:
                        server.stdin.close()
                        assert server.wait(timeout=30) == 0
            return state
        finally:
            if app.poll() is None:
                app.terminate()
                app.wait(timeout=15)


def run_test(binary, base):
    blender = os.environ.get("BLENDER_PATH") or "blender"
    base.mkdir()
    author = base / "author"
    author.mkdir()
    names = {"name": "canvas", "version": 1}

    def reject_unpacked(client):
        client.tool("asset_publish", **names, error="self-contained")
        client.tool("shot_publish", **names, error="unpacked external dependencies")
        assert not (author / "studio").exists()
        return {"asset_publish": "rejected unpacked image", "shot_publish": "rejected unpacked image"}

    def publish(client):
        pin = client.tool("asset_publish", **names)
        client.tool("reset_scene")
        assert client.tool("asset_link", **names) == pin
        shot = client.tool("shot_publish", **names)
        assert shot["assets"] == [pin]
        return {"pin": pin, "shot": shot}

    stroke = desktop(binary, blender, base, "artist", author)
    external = desktop(binary, blender, base, "external", author, author / "author.blend", act=reject_unpacked)
    packed = desktop(binary, blender, base, "pack", author, author / "author.blend", act=publish)
    assert packed["pixel_sha256"] == stroke["after"]["pixel_sha256"] == external["pixel_sha256"]
    assert packed["packed_sha256"] == digest(author / "swatch.png")
    hashes = {str(path.relative_to(author)): digest(path) for path in (author / "studio").rglob("*") if path.is_file()}
    assert len(hashes) == 4
    relocated = base / "relocated"
    shutil.copytree(author / "studio", relocated / "studio")
    author.rename(base / "author-unavailable")
    assert not author.exists() and not (author / "swatch.png").exists()
    assert not any(relocated.rglob("*.png"))
    result = desktop(binary, blender, base, "readback", relocated,
                     relocated / packed["mcp"]["shot"]["blend"]["path"])
    for field in ("pixel_sha256", "center_rgba", "corner_rgba", "packed_sha256", "uv", "colorspace"):
        assert result[field] == packed[field], (field, result, packed)
    assert result["library_sha256"] == packed["mcp"]["pin"]["blend"]["sha256"]
    for path, checksum in hashes.items():
        assert digest(relocated / path) == digest(base / "author-unavailable" / path) == checksum
    evidence = {"binary_sha256": digest(binary), "stroke": stroke, "external": external, "packed": packed,
                "reopened": result, "publish_sha256": hashes}
    (base / "texture-paint-readback.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print("PACKED TEXTURE PAINT REOPEN PASS")


if __name__ == "__main__":
    marker = "--blender-worker"
    if marker in sys.argv:
        role, workspace, bridge, port = sys.argv[sys.argv.index(marker) + 1:]
        blender_worker(role, Path(workspace), Path(bridge), int(port))
    else:
        binary, base = (Path(arg).resolve() for arg in sys.argv[1:])
        run_test(binary, base)
