"""Watch what every operation really changes: the scene, files, preferences.

Recovery depends on knowing this. A call that changes the scene must be
repeated or saved after a crash; a call that only wrote a file must not be
repeated. Rather than trust our own list, run any test with this loaded:

    TRACED_BLENDER=/path/to/blender TRACE_OUT=/tmp/trace.jsonl \\
      BLENDER_PATH=tests/trace-blender.sh python3 tests/e2e.py target/debug/blender-gpu-mcp OUT_DIR
    python3 tests/trace_effects.py /tmp/trace.jsonl target/debug/blender-gpu-mcp

The second command compares what was seen with what the server believes
(`blender-gpu-mcp effects`) and fails on any difference that would lose work.
"""
import json
import os
import subprocess
import sys
import time
from itertools import islice

SKIP = {"all_ids", "screens", "workspaces", "window_managers", "libraries", "brushes", "palettes", "paint_curves", "scripts"}
QUIET = {"rna_type", "bl_rna", "session_uid", "users", "select", "is_evaluated", "original", "asset_data", "preview", "tag", "active_index",
         "frame_current", "frame_current_final", "frame_float", "frame_subframe", "filepath", "id_data", "is_updated", "is_updated_data",
         "bound_box", "matrix_world", "depsgraph", "library_weak_reference", "view_layers", "pixels", "active", "tool_settings", "cursor",
         "select_control_point", "select_left_handle", "select_right_handle", "is_dirty", "has_data", "select_get", "statistics"}
# Blender's own caches and our hidden helper materials: they come back by themselves when needed.
CACHES = ("+images/Render Result", ".linear_colorspace_settings.", "materials/bgmcp ", ".orig_width", ".orig_height", ".image_settings.view_settings.",
          ".image_settings.color_mode")
PER_OP = 2  # digests per operation and Blender, so a long test stays quick


def digest():
    import bpy
    import warnings
    out, start = {}, time.monotonic()

    def walk(thing, path, depth, bag):
        rows = 0
        for p in thing.bl_rna.properties:
            k = p.identifier
            if k in QUIET or k.startswith("is_"):
                continue
            try:
                v = getattr(thing, k)
            except Exception:  # noqa: BLE001 - some settings cannot be read outside their editor
                continue
            if p.type == "POINTER":
                if v is None or isinstance(v, bpy.types.ID):
                    # Node trees belong to their owner; other data has its own entry.
                    if isinstance(v, bpy.types.NodeTree) and depth:
                        walk(v, f"{path}.{k}", depth - 1, bag)
                    else:
                        bag.append((f"{path}.{k}", v.name if v else None))
                elif depth:
                    walk(v, f"{path}.{k}", depth - 1, bag)
            elif p.type == "COLLECTION":
                try:
                    n = len(v)
                except TypeError:
                    continue
                bag.append((f"{path}.{k}#", n))
                if depth and n <= 200 and rows < 2000 and time.monotonic() - start < 2:
                    for i, x in enumerate(v):
                        rows += 1
                        if isinstance(x, bpy.types.ID):
                            bag.append((f"{path}.{k}[{i}]", x.name))
                        elif hasattr(x, "bl_rna"):
                            walk(x, f"{path}.{k}[{i}]", depth - 1, bag)
            else:
                bag.append((f"{path}.{k}", tuple(v) if getattr(p, "is_array", False) else v if not isinstance(v, set) else tuple(sorted(v))))

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for coll in bpy.data.bl_rna.properties:
            if coll.type != "COLLECTION" or coll.identifier in SKIP:
                continue
            for item in getattr(bpy.data, coll.identifier):
                bag = []
                if isinstance(item, bpy.types.Mesh):
                    co = [0.0] * (3 * len(item.vertices))
                    item.vertices.foreach_get("co", co)
                    bag.append(("co", hash(tuple(co))))
                    bag.append(("faces", len(item.polygons), len(item.edges)))
                    bag += [("material", m.name if m else None) for m in item.materials]
                    bag += [("attribute", a.name) for a in item.attributes if not a.name.startswith(".")]
                else:
                    try:
                        walk(item, "", 3, bag)
                    except ReferenceError:
                        pass
                    for k in item.keys() if hasattr(item, "keys") else ():
                        bag.append((f"[{k}]", str(item[k])[:200]))
                out[f"{coll.identifier}/{item.name}"] = bag
    return out


def files(root):
    out = {}
    for d, dirs, names in os.walk(root):
        dirs[:] = [x for x in dirs if x not in (".bgmcp", ".preview")]
        for n in names:
            try:
                s = os.stat(os.path.join(d, n))
            except OSError:
                continue
            out[os.path.relpath(os.path.join(d, n), root)] = (s.st_size, s.st_mtime_ns)
    return out


def preferences():
    import bpy
    a = bpy.context.preferences.addons.get("cycles")
    return a and (a.preferences.compute_device_type, [(d.id, d.use) for d in a.preferences.devices])


def install():
    script = sys.argv[max(i for i, a in enumerate(sys.argv) if a == "--python") + 1]
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(script))))
    from gpu_mcp_bridge import bridge, ops  # noqa: F401 - importing the bridge gathers every operation
    seen = {}

    def wrap(name, fn):
        def run(args):
            if seen.get(name, 0) >= PER_OP or name in ("session_save", "session_load", "ping", "reset_scene"):
                return fn(args)
            a, fa, pa = digest(), files(ops.WORKSPACE), preferences()
            out = fn(args)  # a refused call is not counted: it promises to change nothing, which other tests check
            seen[name] = seen.get(name, 0) + 1
            b, fb, pb = digest(), files(ops.WORKSPACE), preferences()
            what = []
            for k in sorted(set(a) | set(b)):
                if a.get(k) != b.get(k):
                    x, y = a.get(k), b.get(k)
                    if x is None or y is None:
                        what.append(("+" if x is None else "-") + k)
                    else:
                        old = {repr(q) for q in x}
                        now = {repr(q) for q in y}
                        what += [f"{k}{p[0]}" for p in islice((q for q in y if repr(q) not in old), 3)] or [
                            f"{k} lost {p[0]}" for p in islice((q for q in x if repr(q) not in now), 3)]
            with open(os.environ["TRACE_OUT"], "a") as f:
                f.write(json.dumps({"op": name, "scene": what[:12], "files": sorted(k for k in set(fa) | set(fb) if fa.get(k) != fb.get(k))[:12],
                                    "preferences": pa != pb, "told": bool(isinstance(out, dict) and out.get("scene_changed"))}) + "\n")
            return out
        return run

    for name in list(ops.OPS):
        ops.OPS[name] = wrap(name, ops.OPS[name])


def compare(trace, exe):
    """Fail when the server would lose or repeat something the trace saw."""
    believed = json.loads(subprocess.run([exe, "effects"], check=True, capture_output=True, text=True).stdout)
    by_op = {}
    for t in believed:
        by_op.setdefault(t["op"], []).append(t)
    seen, bad = {}, []
    for line in open(trace):
        r = json.loads(line)
        r["scene"] = [k for k in r["scene"] if not any(c in k for c in CACHES)]
        s = seen.setdefault(r["op"], {"scene": set(), "files": set(), "untold": set()})
        s["scene"].update(r["scene"])
        s["files"].update(r["files"])
        if r["scene"] and not r["told"]:
            s["untold"].update(r["scene"])
    for op, s in sorted(seen.items()):
        for t in by_op.get(op, []):
            if s["untold"] and t["scene"] == "no":
                bad.append(f"{t['tool']}: believed to leave the scene alone, but changed {sorted(s['untold'])[:4]}")
            if s["files"] and not t["files"]:
                bad.append(f"{t['tool']}: writes files the server does not know about: {sorted(s['files'])[:4]}")
    print(f"{len(seen)} operations watched, {len(bad)} disagreements")
    print("\n".join(bad))
    return bad


if __name__ == "__main__" and ("bpy" in sys.modules or "--python" in sys.argv):
    install()
elif __name__ == "__main__":
    sys.exit(1 if compare(*sys.argv[1:3]) else 0)
