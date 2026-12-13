"""Exercise model and atlas ownership through the real Blender bridge."""
import hashlib
import json
import os
from pathlib import Path
import struct


def check_atlas_exports(ws, tool, data):
    root = Path(ws)
    folder = root / "atlas-ownership"
    folder.mkdir()

    def snapshot():
        return {p.name: p.read_bytes() for p in folder.iterdir()}

    def sprites(name, size=32, obj="Box", ok=True):
        return tool("render_sprites", output=f"{folder.name}/{name}.png", objects=[obj],
                    directions=1, samples=1, frame_size=size, ok=ok)

    def check_atlas(size):
        response = data(sprites("hero", size))
        assert response["manifest"] == "atlas-ownership/hero.asset.json"
        m = json.loads((root / response["manifest"]).read_bytes())
        assert m["kind"] == "sprite_atlas" and m["schema"] == "bgmcp.asset/1"
        assert m["files"] == response["asset"]["files"]
        for key, ext in (("image", "png"), ("phaser_atlas", "json")):
            item = m["files"][key]
            assert item["path"] == f"atlas-ownership/hero.{ext}"
            blob = (root / item["path"]).read_bytes()
            assert item["sha256"] == hashlib.sha256(blob).hexdigest() and item["bytes"] == len(blob)
        assert struct.unpack(">II", (folder / "hero.png").read_bytes()[16:24]) == (size, size)
        atlas = json.loads((folder / "hero.json").read_bytes())
        assert atlas["meta"]["image"] == "hero.png" and atlas["meta"]["size"] == {"w": size, "h": size}
        assert m["sprite"]["frame_size"] == size and m["budget"]["pass"]
        assert not any(p.name.startswith(".bgmcp") for p in folder.iterdir())

    tool("reset_scene")
    tool("add_primitive", kind="cube", name="Box")
    model = "atlas-ownership/same.glb"
    tool("export_model", output=model, budget="phone", strict=True)
    before = snapshot()
    # A missing object would fail in Blender. A manifest refusal takes precedence before rendering.
    for obj in ("Box", "Missing"):
        r = sprites("same", obj=obj, ok=False)
        assert "manifest belongs to another asset" in r["content"][0]["text"] and snapshot() == before
    tool("export_model", output=model, budget="phone", strict=True)

    check_atlas(32)
    before = snapshot()
    for obj in ("Box", "Missing"):
        r = tool("export_model", output="atlas-ownership/hero.glb", objects=[obj], ok=False)
        assert "manifest belongs to another asset" in r["content"][0]["text"] and snapshot() == before
    assert "no object named" in sprites("hero", obj="Missing", ok=False)["content"][0]["text"]
    assert snapshot() == before
    check_atlas(48)
    assert all(snapshot()[f"hero.{ext}"] != before[f"hero.{ext}"] for ext in ("png", "json", "asset.json"))

    for filename in ("orphan.json", "unrelated.png", "invalid.asset.json", "hero.json", "hero.png"):
        path = folder / filename
        original = path.read_bytes() if path.exists() else None
        path.write_bytes(b"unrelated user data")
        before = snapshot()
        r = sprites(filename.split(".")[0], obj="Missing", ok=False)
        assert "unrelated" in r["content"][0]["text"] and snapshot() == before, r
        if original is not None:
            path.write_bytes(original)
    if os.name != "nt":
        for name, ext in (("linked", "json"), ("redirect", "asset.json")):
            link = folder / f"{name}.{ext}"
            link.symlink_to(folder / "same.glb")
            before = snapshot()
            sprites(name, ok=False)
            assert link.is_symlink() and snapshot() == before
