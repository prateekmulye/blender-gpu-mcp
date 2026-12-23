//! Animation toolset: armatures, automatic skin weights, bone keys, keys on
//! any typed setting, shape keys, NLA strips, baking to keys for games, and
//! camera turntables. Exports carry skins, actions and morph targets.

use serde_json::{json, Value};

use crate::tools::{name, obj, vec3, Tool};

fn style() -> [(&'static str, Value); 3] {
    [
        (
            "interpolation",
            json!({"type":"string","enum":["CONSTANT","LINEAR","BEZIER","SINE","QUAD","CUBIC","QUART","QUINT","EXPO","CIRC","BACK","BOUNCE","ELASTIC"]}),
        ),
        (
            "easing",
            json!({"type":"string","enum":["AUTO","EASE_IN","EASE_OUT","EASE_IN_OUT"]}),
        ),
        (
            "cycle",
            json!({"type":"boolean","description":"Loop the curves forever (Cycles modifier)."}),
        ),
    ]
}

fn with_style(mut v: Value) -> Value {
    for (k, s) in style() {
        v[k] = s;
    }
    v
}

fn frame(desc: &str) -> Value {
    json!({"type":"number","minimum":-1048574,"maximum":1048574,"description":desc})
}

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("animation", n, d, s);
    let bone = json!({"type":"object","additionalProperties":false,"required":["name","head","tail"],"properties":{
        "name":name("Bone name."),"head":vec3("Start, armature space (meters)."),"tail":vec3("End."),
        "parent":name("A bone listed earlier."),"connect":{"type":"boolean"},
        "roll_deg":{"type":"number","minimum":-360,"maximum":360},"deform":{"type":"boolean","description":"Moves the mesh (default true)."}}});
    let pose_vec = |desc: &str, limit: i32| {
        let mut v = vec3(desc);
        v["items"] = json!({"type":"number","minimum":-limit,"maximum":limit});
        v
    };
    let pose = json!({"type":"object","minProperties":1,"additionalProperties":false,"properties":{
        "rotation_deg":pose_vec("Euler XYZ degrees.",36000),"location":vec3("Offset from rest."),"scale":pose_vec("Scale.",1000)}});
    let key = json!({"type":"object","additionalProperties":false,"required":["frame","bones"],"properties":{
        "frame":frame("Frame."),"bones":{"type":"object","minProperties":1,"description":"Bone name to pose.","additionalProperties":pose}}});
    vec![
        t("armature_new", "Build an armature (skeleton) from a bone list in one call: heads, tails, parents, roll, deform flags.",
          obj(json!({"name":name("Armature object name."),"bones":{"type":"array","minItems":1,"maxItems":256,"items":bone},
                     "location":vec3("Object location."),"show_in_front":{"type":"boolean"}}), &["name","bones"])),
        t("rig_bind", "Skin meshes to an armature with automatic (heat) weights, envelope weights or empty groups. Reports weighted vertices per bone and any vertices left unweighted. Undone if binding fails.",
          obj(json!({"armature":name("Armature."),"meshes":{"type":"array","minItems":1,"maxItems":64,"items":name("Mesh.")},
                     "weights":{"type":"string","enum":["auto","envelope","empty"]}}), &["armature","meshes"])).timeout(900),
        t("pose_keys", "Pose bones and key them on an editable armature: up to 512 poses per call, each a frame plus bone rotations/locations/scales. For a linked active action, opt into a shot-local copy with copy_linked_action. Optional interpolation, easing and looping.",
          obj(with_style(json!({"armature":name("Armature."),"keys":{"type":"array","minItems":1,"maxItems":512,"items":key},
                     "action":name("Name for the action (e.g. Walk)."),
                     "copy_linked_action":{"type":"boolean","description":"Copy an active linked action to this armature, keeping its assigned slot. Defaults to false."}})), &["armature","keys"])),
        t("animate", "Keyframe any animatable setting (object location, light energy, material inputs, shape key values, camera focal length, modifier settings...): [[frame, value], ...] on an addressed target, values checked like set_props.",
          obj(with_style(json!({"target":{"type":"string","minLength":1,"maxLength":1024,"description":"Address as in describe, e.g. objects/Cube, lights/Key, shape_keys/Key/key_blocks/Smile, materials/M/node_tree/nodes/Emission/inputs/Strength."},
                     "prop":{"type":"string","minLength":1,"maxLength":96,"description":"Setting, e.g. location, energy, value, default_value, or a custom property."},
                     "keys":{"type":"array","minItems":1,"maxItems":4096,"items":{"type":"array","minItems":2,"maxItems":2}},
                     "index":{"type":"integer","minimum":0,"maximum":63,"description":"Animate one component of a vector (0 = x)."},
                     "beyond_soft":{"type":"boolean"}})), &["target","prop","keys"])),
        t("shape_key", "Make a shape key (morph target) by moving, or scaling about their centre, the vertices inside a world-space box or vertex group, with a soft falloff. Animate it with animate on the address it returns.",
          obj(json!({"object":name("Mesh."),"name":name("Shape key name."),"offset":vec3("Move by, meters."),
                     "scale":{"type":"number","minimum":0,"maximum":100,"description":"Scale about the region's centre (1 = none)."},
                     "region":{"type":"object","additionalProperties":false,"required":["min","max"],"properties":{"min":vec3("Box min."),"max":vec3("Box max.")}},
                     "vertex_group":name("Use this group's weights."),
                     "falloff":{"type":"number","minimum":0,"maximum":100,"description":"Blend distance outside the box (meters)."},
                     "value":{"type":"number","minimum":0,"maximum":1}}), &["object","name"])),
        t("nla_strip", "Place an action as an NLA strip (repeat, scale, blend, extrapolation) to layer and sequence clips; each action exports as its own glTF animation.",
          obj(json!({"object":name("Object."),"action":name("Action."),"track":name("Track (made if missing)."),"start":frame("Start frame."),
                     "repeat":{"type":"number","minimum":0.1,"maximum":1000},"scale":{"type":"number","minimum":0.01,"maximum":100},
                     "blend":{"type":"string","enum":["REPLACE","COMBINE","ADD","SUBTRACT","MULTIPLY"]},
                     "extrapolation":{"type":"string","enum":["HOLD","HOLD_FORWARD","NOTHING"]},
                     "clear_active":{"type":"boolean","description":"Unassign the action from the object (default true)."}}), &["object","action"])),
        t("bake_anim", "Bake constraints, IK, drivers and NLA into plain keyframes (what game engines can play), for an armature's pose or an object's transform.",
          obj(json!({"object":name("Object or armature."),"start":frame("First frame."),"end":frame("Last frame."),
                     "step":{"type":"integer","minimum":1,"maximum":100},"action":name("Name for the baked action."),
                     "clear_constraints":{"type":"boolean"},"clean":{"type":"boolean","description":"Remove redundant keys (default true)."},
                     "object_too":{"type":"boolean","description":"Armatures: also bake the object transform."}}), &["object"])).timeout(1800),
        t("turntable", "Orbit the camera around an object: parents it to a pivot keyed 0 to 360 degrees, linear and seamlessly looping, and sets the scene frame range.",
          obj(json!({"target":name("Object to orbit."),"camera":name("Camera (default: scene camera)."),"start":frame("First frame."),
                     "frames":{"type":"integer","minimum":2,"maximum":20000},"turns":{"type":"number","minimum":-100,"maximum":100},
                     "loop":{"type":"boolean"}}), &["target"])),
        t("anim_info", "Actions and frame ranges; for an object, its action, channel count, NLA tracks, bones, shape keys and constraints.",
          obj(json!({"object":name("Object.")}), &[])).read_only(),
    ]
}
