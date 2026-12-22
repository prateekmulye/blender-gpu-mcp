//! Rigging toolset: a control rig in one step, posing by control name, switching
//! without jumps, clips onto controls and back, Rigify, drivers without formulas,
//! custom properties and a pose library.

use serde_json::{json, Value};

use crate::tools::{name, obj, rel, vec3, PathArg, Tool};

fn int(lo: i64, hi: i64, desc: &str) -> Value {
    json!({"type":"integer","minimum":lo,"maximum":hi,"description":desc})
}
fn num(lo: f64, hi: f64, desc: &str) -> Value {
    json!({"type":"number","minimum":lo,"maximum":hi,"description":desc})
}
fn yes(desc: &str) -> Value {
    json!({"type":"boolean","description":desc})
}
fn pick(options: &[&str], desc: &str) -> Value {
    json!({"type":"string","enum":options,"description":desc})
}
fn address(desc: &str) -> Value {
    json!({"type":"string","minLength":1,"maxLength":1024,"description":desc})
}
fn frame(desc: &str) -> Value {
    int(-1_000_000, 1_000_000, desc)
}

/// What one control does on one key.
fn control() -> Value {
    obj(
        json!({"at":vec3("Place in the world, meters."),"object":name("Go to where this object is."),"move":vec3("Meters from its rest place, along its own axes."),
               "turn_deg":vec3("Turn from rest about its own x, y, z. For joints x bends it closed, y twists, z leans."),
               "space":pick(&["root","body","chest","head","limb"], "What it follows. To change it without a jump use rig_switch."),
               "set":{"type":"object","minProperties":1,"maxProperties":32,"additionalProperties":{"type":"number"},"description":"Sliders, e.g. {\"roll\":30} on foot.L or {\"fist\":0.8} on fingers.L."}}),
        &[],
    )
}

/// One thing a driver reads.
fn source() -> Value {
    let pair = |d: &str| json!({"type":"array","minItems":2,"maxItems":2,"items":{"type":"string","minLength":1,"maxLength":128},"description":d});
    obj(
        json!({"target":address("Read a setting: its address."),"prop":name("With target: setting or custom property."),"index":int(0, 31, "With target: which part of a vector."),
               "object":name("Read an object's or bone's movement."),"bone":name("With object."),
               "channel":pick(&["LOC_X","LOC_Y","LOC_Z","ROT_X","ROT_Y","ROT_Z","SCALE_X","SCALE_Y","SCALE_Z","SCALE_AVG"], "With object."),
               "space":pick(&["local","world"], "With object (default local)."),
               "distance":pair("Meters between two objects, or bones as Rig/bone."),"angle":pair("Degrees between two objects or bones.")}),
        &[],
    )
}

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("rigging", n, d, s);
    let names = |n: usize, d: &str| json!({"type":"array","minItems":1,"maxItems":n,"items":name("Name."),"description":d});
    vec![
        t("control_rig", "Build a full control rig on a biped skeleton in one step: root, body, hips, spine, neck, head, shoulders, IK and FK arms and legs, foot roll, finger sliders, eyes and jaw, with human joint limits. The skeleton, its skin and its clips stay as they are. Needs a rig that rig_map understands. remove takes it off again.",
          obj(json!({"armature":name("Armature."),"limits":yes("Joints stop where human joints stop (default true)."),"face":yes("Add eye and jaw controls (default true)."),"remove":yes("Remove the control rig.")}), &["armature"])),
        t("control_keys", "Pose and key a control rig by control name: hand.L, foot.R, body, hips, head, elbow.L, fingers.L, lower_arm.L... Places are in world meters. Hands told only where to go get a natural elbow and wrist. Switches a limb to IK or FK as needed and reports what is out of reach or beyond a joint. rig_info lists the controls.",
          obj(json!({"armature":name("Armature with a control rig."),
                     "keys":{"type":"array","minItems":1,"maxItems":512,"items":obj(json!({"frame":frame("Frame."),"controls":{"type":"object","minProperties":1,"maxProperties":128,"additionalProperties":control(),"description":"Control name to what it does."}}), &["frame","controls"]),"description":"In frame order."},
                     "on_top":yes("Add to motion that is there, such as a copied walk, instead of replacing keys: move, turn_deg are extra, and the change holds before the first and after the last key."),
                     "easing":pick(&["smooth","linear","hold"], "Between keys (default smooth).")}), &["armature","keys"])).timeout(300),
        t("rig_switch", "Switch a control rig without a jump: limbs between IK and FK, what a control follows (its space), joint limits, or the whole rig between controls and plain clips. The pose is matched and keyed. Reports how far the body moved.",
          obj(json!({"armature":name("Armature with a control rig."),"controls":yes("true: controls move the body. false: clips do."),"limits":yes("Joint limits on or off."),
                     "limbs":{"type":"array","minItems":1,"maxItems":4,"items":{"type":"string","enum":["arm.L","arm.R","leg.L","leg.R"]}},"to":pick(&["ik","fk"], "With limbs. ik: place the hand or foot. fk: turn each joint."),
                     "control":name("Control whose space changes, e.g. hand.L."),"space":pick(&["root","body","chest","head","limb"], "With control: what it follows from now on."),
                     "frame":frame("When (default: current)."),"key":yes("Key the switch (default true).")}), &["armature"])),
        t("rig_transfer", "Copy a clip (motion capture, walk cycle) onto the controls so it can be edited by hand, or turn control animation back into a clip that plays on any rig with the same skeleton. Reports the largest difference in mm and degrees.",
          obj(json!({"armature":name("Armature with a control rig."),"to":pick(&["controls","clip"], "Direction."),"clip":name("To controls: the clip (default: whatever plays now, over start to end)."),
                     "name":name("Name of the result."),"start":frame("First frame."),"end":frame("Last frame."),"arms":pick(&["ik","fk"], "To controls: how arms are driven (default fk)."),
                     "legs":pick(&["ik","fk"], "To controls: how legs are driven (default ik)."),"simplify_mm":num(0.0, 50.0, "To controls: keep only the keys needed to stay about this close (default 0: every frame)."),
                     "limits":yes("To controls: false turns joint limits off for an exact copy.")}), &["armature","to"])).timeout(900),
        t("rig_info", "A control rig's controls with place, sliders and spaces, its settings, which limbs are IK or FK, and joints asked to go beyond their limits.",
          obj(json!({"armature":name("Armature with a control rig.")}), &["armature"])).read_only(),
        t("rigify_rig", "Generate a complete Rigify rig (Blender's own rig builder) for a human, horse, cat, wolf, bird, shark or other animal, sized and placed to fit, and optionally skin meshes to it. For a biped that must play motion clips use control_rig.",
          obj(json!({"name":name("Name of the new rig."),"kind":pick(&["human","basic_human","basic_quadruped","horse","cat","wolf","bird","shark"], "Default human (with face and fingers)."),
                     "height":num(0.01, 1000.0, "Meters (default: the meshes' height)."),"location":vec3("Where it stands (default: under the meshes)."),"heading_deg":num(-360.0, 360.0, "Turn about Z."),
                     "meshes":names(64, "Meshes to skin with automatic weights.")}), &["name"])).timeout(600),
        t("driver", "Make one setting follow others with no formula: read settings, custom properties, an object's or bone's movement, a distance or an angle, combine them (average, sum, min, max) and map the result through [in, out] points. Works on objects, bones, lights, materials, shape keys and modifiers.",
          obj(json!({"action":pick(&["add","remove","list"], "Default add."),"target":address("What is driven: address as in describe, e.g. objects/Door, objects/Rig/pose/bones/Hand."),
                     "prop":name("Setting or custom property, e.g. rotation_euler."),"index":int(0, 31, "Which part of a vector (0 = x)."),
                     "from":{"type":"array","minItems":1,"maxItems":16,"items":source(),"description":"What to read. Each item has one of target, object, distance or angle."},
                     "combine":pick(&["average","sum","min","max"], "Default average."),
                     "map":{"type":"array","minItems":2,"maxItems":64,"items":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number"}},"description":"[in, out] points, in rising. Degrees for turns, meters for places. Holds the end values outside. Default: passed on as it is."},
                     "between":pick(&["straight","smooth"], "Between map points (default straight)."),"replace":yes("Swap a driver that is there.")}), &["target"])),
        t("custom_props", "Read, set or remove your own data on an object, bone, mesh, material, collection or scene: numbers with limits, yes/no, text, colors, vectors, choices. Drivers and animate can use them, and export_model writes an object's as extras for game engines.",
          obj(json!({"target":address("Address as in describe, e.g. objects/Door."),
                     "set":{"type":"array","minItems":1,"maxItems":64,"items":obj(json!({"name":name("Property name."),"value":{"description":"Number, true or false, text, list of numbers, or one of options."},
                         "kind":pick(&["number","whole","yes_no","text","color","vector","choice"], "Default: from the value."),"min":num(-1e9, 1e9, "Lowest."),"max":num(-1e9, 1e9, "Highest."),
                         "options":{"type":"array","minItems":2,"maxItems":64,"items":{"type":"string","minLength":1,"maxLength":63}},"description":{"type":"string","maxLength":200}}), &["name","value"])},
                     "remove":names(64, "Property names.")}), &["target"])),
        t("pose_library", "Save poses and use them again: whole body or some bones, mirrored left to right, blended in by amount, on any rig with the same bone names at any size. Poses are Blender pose assets, and export and import carry them between projects.",
          obj(json!({"action":pick(&["save","apply","list","delete","export","import"], "What to do."),"armature":name("With save and apply."),"name":name("Pose name."),
                     "bones":names(512, "Only these bones (default: all controls, or the skeleton when controls are off)."),"description":{"type":"string","maxLength":200},
                     "frame":frame("Save: take the pose at this frame. Apply: key it here."),"replace":yes("Save over a pose."),"amount":num(0.0, 1.0, "Apply: 0 to 1, how much of the pose (default 1)."),
                     "mirror":yes("Apply: swap left and right."),"export_to":rel("Export all poses to this .json file."),"import_from":rel("Import poses from this .json file.")}), &["action"]))
            .paths(&[PathArg { key: "export_to", exts: &[".json"], output: true }, PathArg { key: "import_from", exts: &[".json"], output: false }]),
    ]
}
