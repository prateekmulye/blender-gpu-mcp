"""Asks Blender what it can do, so coverage is counted against Blender's own
lists and not against a list we chose.

    BLENDER_PATH --background --python scripts/blender_survey.py -- coverage/blender.json

Run it again only for a new Blender version.
"""
import json, os, sys

import bpy
from bl_ui import space_toolsystem_toolbar as bars
from bl_ui.space_toolsystem_common import ToolDef

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "addon"))
from gpu_mcp_bridge import ops_rna  # noqa: E402

T = bpy.types


def enum(owner, prop):
    return [i.identifier for i in owner.bl_rna.properties[prop].enum_items]


def flat(tools):
    for t in tools:
        if isinstance(t, ToolDef):
            yield t.idname
        elif isinstance(t, (tuple, list)):
            yield from flat(t)
        elif callable(t):
            yield from flat(t(bpy.context) or ())


# Toolbar buttons, by editor and mode. Pointing at things (select, cursor,
# eyedropper), notes and rulers are the same in every mode, so they are listed
# once, under SHARED.
SHARED = ("select", "cursor", "annotate", "measure", "sample", "eyedropper", "transform", "scale_cage")
tools, shared = set(), set()
for name in dir(bars):
    panel = getattr(bars, name)
    if isinstance(getattr(panel, "_tools", None), dict) and name != "ToolSelectPanelHelper":
        space = name.split("_")[0]
        for mode, found in panel._tools.items():
            for tool in flat(found):
                short = tool.split(".", 1)[1]
                if short.startswith(SHARED):
                    shared.add(f"SHARED {short}")
                else:
                    tools.add(f"{mode if space == 'VIEW3D' else space + ' ' + (mode or 'ALL')} {short}")

# Brushes, by what they paint on.
brushes = [f"{p.identifier.removesuffix('_brush_type').upper()} {i.identifier}"
           for p in T.Brush.bl_rna.properties if p.identifier.endswith("_brush_type") for i in p.enum_items]


def nodes(prefix):
    out = []
    for n in dir(T):
        if n.startswith(prefix) and n != prefix and not getattr(T, n).__subclasses__():
            tree = {"ShaderNode": "ShaderNodeTree", "CompositorNode": "CompositorNodeTree", "TextureNode": "TextureNodeTree"}.get(prefix, "GeometryNodeTree")
            group = bpy.data.node_groups.new("t", tree)
            try:
                group.nodes.new(n)
                out.append(n)
            except RuntimeError:
                pass  # a base class or a socket helper, not a node people can add
            bpy.data.node_groups.remove(group)
    return out


ops, allowed = [], []
for cat in dir(bpy.ops):
    for name in dir(getattr(bpy.ops, cat)):
        ops.append(f"{cat}.{name}")
        if ops_rna._op_allowed(ops[-1])[0]:
            allowed.append(ops[-1])

out = {
    "blender": bpy.app.version_string,
    "tools": sorted(tools | shared),
    "brushes": sorted(brushes),
    "modifiers": enum(T.Modifier, "type"),
    "constraints": enum(T.Constraint, "type"),
    "shader_nodes": nodes("ShaderNode"),
    "compositor_nodes": nodes("CompositorNode"),
    "geometry_nodes": nodes("GeometryNode") + nodes("FunctionNode"),
    "texture_nodes": nodes("TextureNode"),
    "strips": enum(T.Strip, "type"),
    "strip_modifiers": enum(T.StripModifier, "type"),
    "objects": enum(T.Object, "type"),
    "modes": [m for m in enum(T.Context, "mode") if not m.endswith("_GPENCIL")],  # those five are leftovers of the old Grease Pencil
    "operators": len(ops),
    "operators_allowed": len(allowed),
}
path = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else sys.argv[-1]
with open(path, "w") as f:
    json.dump(out, f, indent=1)
    f.write("\n")
print({k: len(v) if isinstance(v, list) else v for k, v in out.items()})
