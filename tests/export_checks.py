"""Real Blender exports of synthetic glTF fixtures. Called by e2e.py."""
import base64
import hashlib
import json
import os
from pathlib import Path
import random
import struct
from urllib.parse import unquote
import zlib


def textured_triangle(root, width):
    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))

    # One incompressible image over the byte cap, one solid image over the dimension cap.
    rng = random.Random(17)
    raw = b"".join(b"\0" + (rng.randbytes(4096) if width == 1024 else b"\xff" * (4 * width))
                   for _ in range(1024))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, 1024, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    (root / "Noise map.png").write_bytes(png)
    mesh = struct.pack("<15f", 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1)
    (root / "tri.gltf").write_text(json.dumps({
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "Patch"}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "material": 0}]}],
        "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
        "textures": [{"source": 0}], "images": [{"uri": "Noise%20map.png"}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
                       "min": [0, 0, 0], "max": [1, 1, 0]},
                      {"bufferView": 1, "componentType": 5126, "count": 3, "type": "VEC2"}],
        "bufferViews": [{"buffer": 0, "byteLength": 36}, {"buffer": 0, "byteOffset": 36, "byteLength": 24}],
        "buffers": [{"uri": "data:application/octet-stream;base64," + base64.b64encode(mesh).decode(),
                     "byteLength": 60}]}))


def check_exports(ws, tool, data):
    root = Path(ws)

    def export(output, **kwargs):
        return data(tool("export_model", output=output, budget="phone", **kwargs))["asset"]

    def rejected(output, reason):
        r = tool("export_model", output=output, budget="phone", strict=True, ok=False)
        assert reason in r["content"][0]["text"], r

    def snapshot(folder):
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (root / folder).iterdir()}

    # Two nodes share a cube mesh. Both instances count toward the draw budget.
    tool("reset_scene")
    tool("add_primitive", kind="cube", name="Box")
    export("seed.gltf")
    seed = json.loads((root / "seed.gltf").read_bytes())
    seed["nodes"].append({"mesh": 0, "name": "Linked", "translation": [2, 0, 0]})
    seed["scenes"][0]["nodes"].append(1)
    (root / "linked.gltf").write_text(json.dumps(seed))
    tool("reset_scene")
    tool("import_model", path="linked.gltf")
    assert export("linked/boxes.gltf", strict=True)["stats"]["triangles"] == 24
    boxes = json.loads((root / "linked/boxes.gltf").read_bytes())
    assert len(boxes["meshes"]) == 1 and [n["mesh"] for n in boxes["nodes"]] == [0, 0]

    # Blender tessellates fonts and beveled curves, but exports a bare path as an empty node.
    tool("toolsets", enable=["modeling"])
    tool("reset_scene")
    tool("curve_new", name="Path", points=[[30, 0, 0], [40, 0, 0]])
    empty = export("geometry/empty.gltf", strict=True)["stats"]
    assert empty["triangles"] == empty["materials"] == 0 and empty["objects"] == [], empty
    tool("add_primitive", kind="cube", name="Box")
    tool("text_new", name="Title", text="Simplify the design", extrude=0.03, bevel_depth=0.01)
    tool("curve_new", name="Cable", points=[[0, 0, 4], [1, 0, 4]], bevel_depth=0.1)
    tool("set_material", name="Title")
    tool("set_material", name="Cable")
    for out in ("geometry/packed.glb", "geometry/split.gltf"):
        asset = export(out)
        raw = (root / out).read_bytes()
        doc = json.loads(raw[20:20 + struct.unpack_from("<I", raw, 12)[0]] if out.endswith(".glb") else raw)
        triangles = sum(doc["accessors"][p["indices"]]["count"] for m in doc["meshes"]
                        for p in m["primitives"]) // 3
        stats = asset["stats"]
        assert stats["triangles"] == triangles > 15000, (stats, triangles)
        assert stats["materials"] == len(doc["materials"]) == 2, stats
        assert set(stats["objects"]) == {"Title", "Cable", "Box"}, stats
        assert 3 < stats["bounds_max"][0] < 5 and stats["bounds_max"][1] > 4, stats
        problem = f"{triangles} triangles, budget 15000 (phone)"
        assert not asset["budget"]["pass"] and problem in asset["budget"]["problems"], asset
        before = snapshot("geometry")
        rejected(out, problem)
        assert snapshot("geometry") == before

    tool("reset_scene")
    for i in range(8):
        tool("add_primitive", kind="cube", name=f"Box{i}")
        tool("set_material", name=f"Box{i}")
    tool("text_new", name="Label", text="I")
    tool("set_material", name="Label")
    rejected("geometry/materials.glb", "9 materials, budget 8 (phone)")
    tool("toolsets", disable=["modeling"])

    tool("reset_scene")
    tool("add_primitive", kind="cube", name="Box")
    assert export("swap/pass.glb", strict=True)["budget"]["pass"]
    before = snapshot("swap")
    assert set(before) == {"pass.glb", "pass.asset.json"}
    rejected("swap/pass.gltf", "manifest belongs to another asset")
    assert snapshot("swap") == before
    tool("add_primitive", kind="uv_sphere", name="Heavy", segments=128)
    rejected("swap/pass.glb", "triangles, budget 15000 (phone)")
    assert snapshot("swap") == before, "strict rejection damaged the previous GLB or manifest"

    tool("reset_scene")
    textured_triangle(root, 1024)
    tool("import_model", path="tri.gltf")
    rejected("reject/new.gltf", "bytes, budget 3145728 (phone)")
    assert not snapshot("reject"), "rejected split export leaked files"
    (root / "copy").mkdir()
    for out in ("split/model.gltf", "single/model.glb"):
        asset = export(out)
        assert not asset["budget"]["pass"] and asset["stats"]["textures"] == [[1024, 1024]], asset
        files = asset["files"]
        assert files == json.loads((root / out).with_suffix(".asset.json").read_text())["files"]
        entries = [files["model"], *files["extra"]]
        expected = {root / out}
        if out.endswith(".gltf"):
            doc = json.loads((root / out).read_bytes())
            assert "%20" in doc["images"][0]["uri"], doc
            expected.update((root / out).parent / unquote(item["uri"]) for item in doc["buffers"] + doc["images"])
        assert len(entries) == len(expected) and {root / e["path"] for e in entries} == expected, entries
        total = 0
        for entry in entries:
            path = root / entry["path"]
            blob = path.read_bytes()
            assert entry["sha256"] == hashlib.sha256(blob).hexdigest() and entry["bytes"] == len(blob)
            total += len(blob)
            (root / "copy" / path.name).write_bytes(blob)
        assert total > 3145728 and asset["budget"]["problems"] == [f"{total} bytes, budget 3145728 (phone)"]
    # Two owners of identical PNG bytes would let a later update silently corrupt the other asset.
    assert data(tool("export_model", output="split/model.gltf", budget="web", strict=True))["asset"]["budget"]["pass"]
    before = snapshot("split")
    r = tool("export_model", output="split/another.gltf", budget="web", strict=True, ok=False)
    assert "unrelated file" in r["content"][0]["text"] and snapshot("split") == before
    tool("reset_scene")
    assert data(tool("import_model", path="copy/model.gltf"))["imported"] == ["Patch"]
    assert export("copy/rebuilt.glb")["stats"]["textures"] == [[1024, 1024]]

    tool("reset_scene")
    textured_triangle(root, 2048)
    tool("import_model", path="tri.gltf")
    auto = export("wide/auto.gltf", texture_format="AUTO")
    assert auto["stats"]["textures"] == [[2048, 1024]]
    assert auto["budget"]["problems"] == ["texture 2048x1024, budget 1024 (phone)"]
    none = export("wide/none.gltf", texture_format="NONE", strict=True)
    doc = json.loads((root / "wide/none.gltf").read_bytes())
    assert not doc.get("images") and not doc.get("textures")
    assert none["budget"]["pass"] and none["stats"]["textures"] == []
    assert [e["path"] for e in none["files"]["extra"]] == ["wide/none.bin"]
    before = snapshot("split")
    rejected("split/model.gltf", "texture 2048x1024, budget 1024 (phone)")
    assert snapshot("split") == before, "strict rejection damaged the previous split export"
    # Same-stem GLB and glTF would overwrite the same manifest. Use a distinct stem for the GLB control.
    wide_before = snapshot("wide")
    r = tool("export_model", output="wide/none.glb", texture_format="NONE", strict=True, ok=False)
    assert "manifest belongs to another asset" in r["content"][0]["text"] and snapshot("wide") == wide_before
    assert export("wide/single.glb", texture_format="NONE", strict=True)["stats"]["textures"] == []
    # The model's own previous image can change. A same-named image beside another model cannot.
    replacement = data(tool("export_model", output="split/model.gltf", budget="web", strict=True))["asset"]
    image = root / "split/Noise map.png"
    assert replacement["budget"]["pass"] and snapshot("split")[image.name] != before[image.name]
    assert struct.unpack(">II", image.read_bytes()[16:24]) == (2048, 1024)
    (root / "other").mkdir()
    (root / "other/Noise map.png").write_bytes(b"leave me alone")
    before = snapshot("other")
    r = tool("export_model", output="other/model.gltf", ok=False)
    assert "unrelated file" in r["content"][0]["text"] and snapshot("other") == before
    if os.name != "nt":
        (root / "other/model.asset.json").symlink_to(image)
        before = snapshot("other")
        tool("export_model", output="other/model.glb", ok=False)
        assert snapshot("other") == before and (root / "other/model.asset.json").is_symlink()

    def glb_doc(path):
        blob = path.read_bytes()
        length, = struct.unpack_from("<I", blob, 12)
        return json.loads(blob[20:20 + length])

    def optional_webp(doc):
        assert "EXT_texture_webp" in doc["extensionsUsed"]
        assert "EXT_texture_webp" not in doc.get("extensionsRequired", []), doc["textures"]
        texture, = doc["textures"]
        webp = doc["images"][texture["extensions"]["EXT_texture_webp"]["source"]]
        fallback = doc["images"][texture["source"]]
        assert webp["mimeType"] == "image/webp" and fallback["mimeType"] == "image/png"
        return webp, fallback

    def check_webp(out):
        asset = data(tool("export_model", output=out, texture_format="WEBP", budget="web", strict=True))["asset"]
        assert asset["budget"]["pass"] and asset["stats"]["textures"] == [[1024, 1024], [1024, 1024]]
        path = root / out
        expected = {path}
        doc = glb_doc(path) if path.suffix == ".glb" else json.loads(path.read_bytes())
        webp, fallback = optional_webp(doc)
        if path.suffix == ".gltf":
            expected.update(path.parent / unquote(item["uri"]) for item in doc["buffers"] + doc["images"])
            assert (path.parent / unquote(webp["uri"])).read_bytes()[8:12] == b"WEBP"
            assert (path.parent / unquote(fallback["uri"])).read_bytes().startswith(b"\x89PNG")
        files = asset["files"]
        assert files == json.loads(path.with_suffix(".asset.json").read_text())["files"]
        entries = [files["model"], *files["extra"]]
        assert {root / e["path"]: e["bytes"] for e in entries} == {p: p.stat().st_size for p in expected}
        # The noisy PNG alone exceeds the phone budget. The rejection must count both copies.
        total = sum(p.stat().st_size for p in expected)
        r = tool("export_model", output=out, texture_format="WEBP", budget="phone", strict=True, ok=False)
        assert total > 3145728 and f"{total} bytes, budget 3145728 (phone)" in r["content"][0]["text"], r
        return doc, webp

    tool("reset_scene")
    tool("import_model", path="copy/model.gltf")
    check_webp("portable/packed.glb")
    doc, webp = check_webp("portable/split.gltf")

    # Re-import the actual WebP as the only available source, as in a WebP-only input asset.
    doc["extensionsRequired"] = ["EXT_texture_webp"]
    doc["images"] = [webp]
    texture, = doc["textures"]
    del texture["source"]
    texture["extensions"]["EXT_texture_webp"]["source"] = 0
    (root / "portable/input.gltf").write_text(json.dumps(doc))
    tool("reset_scene")
    tool("import_model", path="portable/input.gltf")
    export("portable/auto.glb", texture_format="AUTO")
    optional_webp(glb_doc(root / "portable/auto.glb"))
    assert export("portable/none.glb", texture_format="NONE", strict=True)["stats"]["textures"] == []
    none = glb_doc(root / "portable/none.glb")
    assert not none.get("images") and not none.get("textures") and "EXT_texture_webp" not in none.get("extensionsUsed", [])
