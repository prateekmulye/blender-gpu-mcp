"""Every call leaves a receipt a program can rely on, in the same words for every tool.

    BLENDER_PATH=... python3 tests/receipts.py target/debug/blender-gpu-mcp OUT_DIR

With --structured the server sends it beside the answer, under _meta. What it says is
compared with what really happened: the files on disk, and the scene as Blender reports it.
tests/whole_files.py compares the files of every tool with what the disk saw. Standard library only."""
# proof: {exe} {ws}
import json
import os

from faults import Server

SHOT = {"frames": "shot/a_", "start": 1, "end": 3, "width": 64, "height": 64, "samples": 1, "engine": "cycles", "device": "cpu"}


def disk(ws):
    out = {}
    for d, dirs, names in os.walk(ws):
        dirs[:] = [x for x in dirs if not x.startswith(".")]
        for n in names:
            p = os.path.join(d, n)
            s = os.stat(p)
            out[os.path.relpath(p, ws)] = (s.st_size, s.st_mtime_ns, s.st_ino)
    return out


KINDS = {bool: "boolean", int: "number", float: "number", str: "string", list: "array", dict: "object", type(None): "null"}


def breaks(value, schema, at="answer"):
    """Where a value breaks a JSON schema, or None. Knows the words the server uses in outputSchema."""
    types = schema.get("type", KINDS[type(value)])
    if KINDS[type(value)] not in ([types] if isinstance(types, str) else types):
        return f"{at} is {KINDS[type(value)]}, not {types}"
    inside = [(v, schema.get("properties", {}).get(k, {}), f"{at}.{k}") for k, v in value.items()] if isinstance(value, dict) else \
             [(v, schema.get("items", {}), f"{at}[]") for v in value] if isinstance(value, list) else []
    return next((b for b in (breaks(*x) for x in inside) if b), None)


class Watched(Server):
    """Makes a call and compares its receipt with the disk."""

    def ask(self, want, tool, **args):
        before = disk(self.ws)
        r = self.send("tools/call", {"name": tool, "arguments": args})["result"]
        got, after = r["_meta"]["blender-gpu-mcp/receipt"], disk(self.ws)
        new = {p: after[p][0] for p in after if after[p] != before.get(p)}
        files = got.get("files", {"count": 0, "bytes": 0, "list": []})
        assert r["isError"] != ("structuredContent" in r), r
        if not r["isError"]:  # what a client that checks answers against the schema would see
            assert not breaks(r["structuredContent"], self.formats[tool]), (tool, breaks(r["structuredContent"], self.formats[tool]))
        said = {f["path"]: f["bytes"] for f in files["list"]}
        print(f"{tool}: {got['outcome']}, {files['count']} files")
        assert got["outcome"] == want, (got, r["content"][0]["text"][:300])
        assert said == new, (tool, said, new)
        assert (files["count"], files["bytes"]) == (len(new), sum(new.values())), got
        self.last = r
        return got


def main():
    s = Watched("receipts", "--toolsets", "all", "--structured")
    s.formats = {t["name"]: t["outputSchema"] for t in s.send("tools/list", {})["result"]["tools"]}
    assert breaks({"files": [1]}, s.formats["render_animation"]) == "answer.files[] is number, not ['null', 'string']"  # the check can fail
    s.ask("applied", "reset_scene")
    a = s.ask("applied", "add_primitive", kind="cube", name="A", size=1)
    assert a["scene"][1] == a["scene"][0] + 1, a
    assert s.ask("read", "list_objects")["scene"] == [a["scene"][1]] * 2
    # Turned away before Blender was asked: also right after a call that did something.
    assert "scene" not in s.ask("refused", "transform", name="A", sideways=1)
    s.ask("applied", "transform", name="A", location=[0, 0, 1])
    s.ask("failed", "transform", name="Zed", location=[0, 0, 1])
    s.ask("applied", "set_camera", location=[0, -8, 3], target=[0, 0, 1])
    s.ask("files", "save_blend", output="a.blend")
    s.ask("files", "render", output="r/a.png", width=64, height=64, samples=1, engine="cycles", device="cpu")
    s.ask("files", "export_model", output="x/a.gltf")
    s.ask("files", "render_animation", **SHOT)
    s.ask("applied", "precise_model", code="p = box(20, 10, 2)")
    s.ask("files", "precise_export", output="x/p.stl")
    # A batch that stops half way says so, and one step back takes back what it did.
    half = s.ask("partial", "batch", steps=[{"tool": "transform", "args": {"name": "A", "location": [4, 0, 1]}},
                                            {"tool": "transform", "args": {"name": "Zed", "location": [0, 0, 0]}}])
    assert half["scene"][1] == half["scene"][0] + 1, half
    s.ask("applied", "checkpoint", action="undo")
    at = next(o for o in s.data("list_objects")["objects"] if o["name"] == "A")["location"]
    assert at == [0, 0, 1], at

    # The same request sent twice, for example because an answer got lost, is done once.
    ask = {"action": "start", "tool": "render_animation", "args": {**SHOT, "frames": "job/b_"}, "key": "shot 12, take 3"}
    first = s.data("job", **ask)["job"]
    done = s.data("job", action="wait", seconds=50)
    assert (done["state"], done["receipt"]["outcome"], done["receipt"]["files"]["count"]) == ("done", "files", 3), done
    made = disk(s.ws)
    twice = s.data("job", **ask)
    assert twice["job"] == first and disk(s.ws) == made, twice
    assert "already belongs" in s.tool("job", ok=False, **{**ask, "args": {**SHOT, "samples": 2}})
    s.close()
    # It is on disk, so the next session knows it too, and which version did it.
    s = Watched("receipts", "--toolsets", "all", "--structured")
    assert s.data("job", **ask)["job"] == first and disk(s.ws) == made
    row = json.load(open(os.path.join(s.ws, ".bgmcp", "jobs.json")))[0]
    assert row["key"] == ask["key"] and row["version"] and row["receipt"] == done["receipt"], row
    # Without --structured an answer is as it always was.
    s.close()
    s = Server("plain")
    assert set(s.send("tools/call", {"name": "list_objects", "arguments": {}})["result"]) == {"content", "isError"}
    assert not any("outputSchema" in t for t in s.send("tools/list", {})["result"]["tools"])
    s.close()
    print("receipts: OK")


if __name__ == "__main__":
    main()
