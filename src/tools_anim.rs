//! Animation toolset: armatures, automatic skin weights, bone keys, keys on
//! any typed setting, shape keys, NLA strips, baking to keys for games, and
//! camera turntables. Exports carry skins, actions and morph targets.

use serde_json::{json, Value};

use crate::tools::{name, obj, rel, vec3, PathArg, Tool};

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
        t("edit_keys", "Retime motion that exists: move, stretch, copy or delete keys. Works on every key of the named objects, or only some bones, one setting or a span of frames. Never lands on other keys unless you say replace, and changes only what you name even if objects share the motion.",
          obj(json!({"targets":{"type":"array","minItems":1,"maxItems":256,"items":{"type":"string","minLength":1,"maxLength":1024},"description":"Object names, or addresses as in describe for lights, materials and one item (materials/Lava)."},
                     "do":{"type":"string","enum":["move","stretch","copy","delete"]},
                     "by":frame("move, copy: frames later (minus = earlier)."),
                     "factor":{"type":"number","minimum":0.01,"maximum":100,"description":"stretch: 2 takes twice as long, 0.5 half as long."},
                     "pivot":frame("stretch: the frame that stays put (default the first key)."),
                     "from":frame("Only keys from this frame on."),"to":frame("Only keys up to this frame."),
                     "pick":{"type":"string","enum":["all","first","last"],"description":"Of those keys, only the first or last frame."},
                     "prop":{"type":"string","minLength":1,"maxLength":96,"description":"Only this setting, e.g. location, rotation_euler, energy."},
                     "index":{"type":"integer","minimum":0,"maximum":63,"description":"Only one component (0 = x)."},
                     "bones":{"type":"array","minItems":1,"maxItems":256,"items":name("Bone.")},
                     "replace":{"type":"boolean","description":"Overwrite keys already at the new frames."},
                     "shared":{"type":"boolean","description":"Also change other objects that play the same motion."}}), &["targets","do"])),
        t("sound_keys", "Make any setting move with a sound: loudness, or the beats, of the whole recording or one band (bass, voice, treble, or [low, high] Hz) becomes keys on a light, a size, a shape key, a material value. Also finds the beats and tempo and can put a marker on every beat.",
          obj(json!({"audio":rel("Sound file in the workspace (wav, mp3, ogg, flac, m4a)."),"target":{"type":"string","minLength":1,"maxLength":1024,"description":"Address as in describe, e.g. lights/Lamp, objects/Speaker, shape_keys/Key/key_blocks/Open."},
                     "prop":{"type":"string","minLength":1,"maxLength":96,"description":"Setting, e.g. energy, scale, value."},"index":{"type":"integer","minimum":0,"maximum":63,"description":"One component of a vector (2 = z)."},
                     "low":{"description":"Value in silence (default 0): a number, or a list for a vector.","anyOf":[{"type":"number"},{"type":"array","minItems":1,"maxItems":4,"items":{"type":"number"}}]},
                     "high":{"description":"Value at the loudest (default 1).","anyOf":[{"type":"number"},{"type":"array","minItems":1,"maxItems":4,"items":{"type":"number"}}]},
                     "band":{"anyOf":[{"type":"string","enum":["all","bass","mid","treble","voice"]},{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":1,"maximum":48000}}]},
                     "follow":{"type":"string","enum":["level","beats"],"description":"level: loudness (default). beats: jump on each beat, then fall back."},
                     "attack":{"type":"number","minimum":0,"maximum":10,"description":"Seconds to rise (default 0.02)."},"release":{"type":"number","minimum":0,"maximum":10,"description":"Seconds to fall (default 0.15)."},
                     "curve":{"type":"number","minimum":0.1,"maximum":10,"description":"Above 1 only loud parts show."},"markers":{"type":"boolean","description":"Add a timeline marker on every beat."},
                     "start":{"type":"integer","minimum":-100000,"maximum":1000000,"description":"Frame where the sound starts."},"frames":{"type":"integer","minimum":2,"maximum":4000}}), &["audio","target","prop"]))
            .paths(&[PathArg { key: "audio", exts: &[".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aac", ".opus"], output: false }]),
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
        t("anim_info", "Actions and frame ranges; for an object, its action, the frames of every key, channel count, NLA tracks, bones, shape keys and constraints.",
          obj(json!({"object":name("Object.")}), &[])).read_only(),
    ]
}
