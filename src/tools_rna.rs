//! Advanced toolset: type-checked access to all of Blender's data (RNA),
//! node graphs and allowlisted operators, without raw Python. The bridge
//! checks every value against Blender's own property metadata.

use serde_json::{json, Value};

use crate::tools::{name, obj, Tool};

fn target(desc: &str) -> Value {
    json!({"type":"string","minLength":1,"maxLength":1024,"description":desc})
}

fn props(desc: &str) -> Value {
    json!({"type":"object","description":desc})
}

fn soft() -> Value {
    json!({"type":"boolean","description":"Allow whole-number settings (counts, levels, segments) past Blender's normal range. Can exhaust memory."})
}

const ADDR: &str = "Address: scene or a data collection, then names and properties joined by /. Examples: scene/render, scene/cycles, objects/Cube, objects/Cube/modifiers/Bevel, materials/Red/node_tree/nodes/Principled BSDF/inputs/Roughness, objects/Rig/pose/bones/Hand.";
const VALUES: &str = "Values: numbers, true/false, text, enum names, lists for vectors/colors/matrices, lists of names for flag enums, {\"ref\":\"objects/Name\"} for data links, null to clear a link.";

fn node_spec() -> Value {
    json!({"type":"object","additionalProperties":false,"properties":{
        "name":{"type":"string","minLength":1,"maxLength":63,"description":"Node name; links refer to it. Omit type to edit an existing node."},
        "type":{"type":"string","minLength":1,"maxLength":96,"description":"Node type such as ShaderNodeBsdfPrincipled, GeometryNodeSetPosition, CompositorNodeGlare, NodeGroupInput."},
        "label":{"type":"string","maxLength":63},
        "location":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number"}},
        "parent":{"type":"string","maxLength":63,"description":"Frame node name."},
        "props":props("Node settings (e.g. operation, data_type, blend_type)."),
        "inputs":props("Socket name (or index) to default value."),
        "outputs":props("Output socket default values (Value, RGB nodes).")}})
}

fn link() -> Value {
    json!({"type":"object","additionalProperties":false,"required":["from","to"],"properties":{
        "from":{"type":"array","minItems":2,"maxItems":2,"description":"[node, output name or index]"},
        "to":{"type":"array","minItems":2,"maxItems":2,"description":"[node, input name or index]"}}})
}

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("advanced", n, d, s);
    vec![
        t("describe", "Inspect anything in Blender: a target's settings and values; with props or detail, their types, ranges and enum options. A list with props (meshes/Cube/vertices, co) gives that setting of every item. Or list types (modifier, constraint, strip_modifier, shader_node, geometry_node, compositor_node, texture_node, function_node, socket, roots, operators, operators:<category>), a node type's sockets (node), or an operator's settings (op). Numbers asked for by name come with every digit Blender keeps, and an address that was read is held to what it named then.",
          obj(json!({"target":target(ADDR),"props":{"type":"array","maxItems":128,"items":{"type":"string","maxLength":96}},
                     "detail":{"type":"boolean","description":"Include type, range, enum options and description for every setting."},
                     "types":{"type":"string","maxLength":64},"filter":{"type":"string","maxLength":64,"description":"Substring filter for types."},
                     "node":{"type":"string","maxLength":96},"op":{"type":"string","maxLength":96}}), &[])).read_only(),
        t("set_props", "Set any of Blender's settings on an addressed target, all or nothing, checked against Blender's types, ranges and enum names. The reply lists what changed, what was not stored exactly, and which handles moved along. An address read earlier that names something else now (after a rename or a reversed curve) is refused. File paths and driver expressions cannot be set.",
          obj(json!({"target":target(ADDR),"props":props(&format!("{VALUES} A name with dots steps into a block of the target: data.energy, render.fps.")),"expect":{"type":"object","maxProperties":128,"description":"Only write if these settings still have these values."},"beyond_soft":soft()}), &["target","props"])),
        t("modifier", "Add any of Blender's modifiers (BEVEL, BOOLEAN, NODES, SKIN, REMESH, SHRINKWRAP, CLOTH, FLUID, OCEAN, ...) with settings; NODES takes a node_group ref and named inputs. Removed again if anything fails. apply bakes it.",
          obj(json!({"object":name("Object."),"type":{"type":"string","minLength":2,"maxLength":48},"name":{"type":"string","minLength":1,"maxLength":63},
                     "props":props(VALUES),"inputs":props("NODES only: group input name to value, or {\"attribute\":\"name\"}."),
                     "index":{"type":"integer","minimum":0,"maximum":255,"description":"Position in the stack."},
                     "apply":{"type":"boolean"},"beyond_soft":soft()}), &["object","type"])),
        t("constraint", "Add any object or bone constraint (COPY_LOCATION, TRACK_TO, CHILD_OF, IK, DAMPED_TRACK, LIMIT_ROTATION, FOLLOW_PATH, ...) with settings, e.g. target {\"ref\":\"objects/Empty\"}.",
          obj(json!({"object":name("Object (armature for bones)."),"bone":{"type":"string","minLength":1,"maxLength":63},
                     "type":{"type":"string","minLength":2,"maxLength":48},"name":name("Constraint name."),"props":props(VALUES),"beyond_soft":soft()}), &["object","type"])),
        t("node_graph", "Build or edit a node graph in one call: material, world, light, node group (geometry, shader, compositor, texture) or the scene compositor. Adds nodes with settings and input values, links sockets, adds group sockets. Built on a copy and swapped in only if every step works. Nodes that run scripts or touch files are refused.",
          obj(json!({"tree":{"type":"string","minLength":1,"maxLength":256,"description":"compositor, materials/<name>, worlds/<name>, lights/<name> or node_groups/<name>."},
                     "create":{"description":"Make it if missing: true for a material/world, or geometry/shader/compositor/texture for a node group."},
                     "clear":{"type":"boolean","description":"Remove every node first."},
                     "remove":{"type":"array","maxItems":512,"items":{"type":"string","maxLength":63}},
                     "interface":{"type":"array","maxItems":64,"description":"Group sockets: {name, in_out INPUT|OUTPUT, socket_type e.g. NodeSocketFloat, plus settings like default_value, min_value}.",
                                  "items":{"type":"object"}},
                     "nodes":{"type":"array","maxItems":512,"items":node_spec()},
                     "links":{"type":"array","maxItems":1024,"items":link()},
                     "unlink":{"type":"array","maxItems":256,"description":"Cut what goes into an input: {to: [node, input]}.","items":{"type":"object"}},
                     "beyond_soft":soft()}), &["tree"])).timeout(600),
        t("run_op", "Run one of Blender's operators (mesh, object, uv, curve, armature, pose, anim, sculpt, paint, particle, rigidbody, ptcache, sequencer, clip, mask, node, transform, ...), e.g. mesh.bevel, mesh.extrude_region_move, uv.smart_project. objects are selected (first is active); mode enters EDIT/SCULPT/POSE/... for the call and returns to object mode. Meshes are restored if it fails. Operators of the graph, dope sheet, NLA, UV, video, clip, mask and node editors work too, with nothing on screen. File, script, preference and window operators are refused.",
          obj(json!({"op":{"type":"string","minLength":3,"maxLength":96},"props":props("Operator settings; macro steps take an object, e.g. {\"TRANSFORM_OT_translate\":{\"value\":[0,0,1]}}."),
                     "objects":{"type":"array","maxItems":256,"items":name("Object.")},
                     "mode":{"type":"string","enum":["OBJECT","EDIT","SCULPT","POSE","VERTEX_PAINT","WEIGHT_PAINT","TEXTURE_PAINT","PARTICLE_EDIT","PAINT_GREASE_PENCIL","EDIT_GREASE_PENCIL","SCULPT_GREASE_PENCIL","WEIGHT_GREASE_PENCIL","VERTEX_GREASE_PENCIL","SCULPT_CURVES"]},
                     "editor":{"type":"string","enum":["VIEW_3D","UV","GRAPH_EDITOR","DOPESHEET_EDITOR","NLA_EDITOR","NODE_EDITOR","CLIP_EDITOR","SEQUENCE_EDITOR"],"description":"Run it in this editor, for operators several editors share: transform.rotate in UV turns UVs. Usually found by itself."},
                     "data":{"type":"string","maxLength":256,"description":"What the operator's editor should show: movieclips/<name>, masks/<name>, images/<name>, or a node tree such as materials/<name>/node_tree or node_groups/<name>."},
                     "select":{"type":"string","enum":["all","none"],"description":"EDIT mode: select everything or nothing first."},
                     "beyond_soft":soft()}), &["op"])).timeout(900),
    ]
}
