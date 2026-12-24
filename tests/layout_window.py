"""The viewport tile in a Blender with an open window. tests/layout_e2e.py starts it; by hand:

    xvfb-run -a "$BLENDER_PATH" --factory-startup --python tests/layout_window.py -- OUT_DIR

Writes OUT_DIR/window.json, which says whether the picture came from the viewport and whether the view stayed as it was.
"""
import json
import os
import sys
import traceback
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops, ops_review

out = Path(sys.argv[sys.argv.index("--") + 1]).resolve()


def view():
    """Everything about the open 3D views that an artist would notice."""
    got = []
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type == "VIEW_3D":
                s = a.spaces.active
                got.append([[round(v, 5) for r in s.region_3d.view_matrix for v in r], s.region_3d.view_perspective, s.shading.type, s.overlay.show_overlays, s.camera.name if s.camera else None])
    r = bpy.context.scene.render
    return [got, r.resolution_x, r.resolution_y, r.resolution_percentage, r.filepath, r.engine, bpy.context.scene.frame_current, bpy.context.scene.camera.name]


def run():
    said = {}
    try:
        ops.WORKSPACE = str(out)
        before = view()
        r = ops_review.OPS["review_sheet"]({"name": "window", "passes": ["viewport", "clay"], "width": 320, "samples": 4})
        px = ops_review._load(str(out / "review/window/Camera-viewport.png"))
        said = {"evidence": r["evidence"], "same_view": view() == before, "views": len(before[0]), "contrast": float(px[:, :, :3].std())}
    except BaseException:
        said = {"error": traceback.format_exc()}
    (out / "window.json").write_text(json.dumps(said))
    sys.stdout.flush()
    os._exit(0)


bpy.app.timers.register(run, first_interval=2)
