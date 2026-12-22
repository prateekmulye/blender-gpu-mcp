//! Motion toolset: motion capture import, retargeting between rigs, procedural
//! gaits and paths, gaze, foot locking, clip edits and reuse, facial controls and lip sync.
//! A clip is a Blender action that remembers its loop, speed and footsteps.

use serde_json::{json, Value};

use crate::tools::{name, obj, rel, vec3, PathArg, Tool};

const CONTROLS: &[&str] = &[
    "jaw_open",
    "mouth_wide",
    "mouth_narrow",
    "lips_press",
    "lip_bite",
    "teeth",
    "smile",
    "frown",
    "blink.L",
    "blink.R",
    "eye_wide.L",
    "eye_wide.R",
    "brow_up",
    "brow_down",
    "brow_sad",
    "cheek_puff",
    "look_left",
    "look_right",
    "look_up",
    "look_down",
];

fn int(lo: i64, hi: i64, desc: &str) -> Value {
    json!({"type":"integer","minimum":lo,"maximum":hi,"description":desc})
}
fn num(lo: f64, hi: f64, desc: &str) -> Value {
    json!({"type":"number","minimum":lo,"maximum":hi,"description":desc})
}
fn yes(desc: &str) -> Value {
    json!({"type":"boolean","description":desc})
}

/// Body part to bone name. The spine is a list from the hips up.
fn body_map() -> Value {
    let mut props = json!({"hips":name("Pelvis bone."),"neck":name("Bone."),"head":name("Bone."),
        "spine":{"type":"array","minItems":1,"maxItems":16,"items":name("Bone."),"description":"From just above the hips to the chest."}});
    for side in ["L", "R"] {
        for part in [
            "shoulder",
            "upper_arm",
            "lower_arm",
            "hand",
            "upper_leg",
            "lower_leg",
            "foot",
            "toe",
        ] {
            props[format!("{part}.{side}")] = json!({"type":"string","minLength":1,"maxLength":63});
        }
    }
    json!({"type":"object","minProperties":1,"additionalProperties":false,"properties":props,"description":"Only the parts to correct, e.g. {\"upper_leg.L\":\"Thigh_Lft\"}."})
}

fn control_map(value: Value) -> Value {
    let mut props = json!({});
    for c in CONTROLS {
        props[*c] = value.clone();
    }
    json!({"type":"object","minProperties":1,"additionalProperties":false,"properties":props})
}

fn tune() -> Value {
    json!({"type":"object","additionalProperties":false,"description":"Overrides. Lengths are fractions of leg length.","properties":{
                        "arm_swing_deg":num(0.0, 90.0, "Each way."),"elbow_deg":num(0.0, 140.0, "Bend."),"lean_deg":num(-20.0, 45.0, "Forward."),
                        "bounce":num(-0.15, 0.15, "Up at mid-step; negative for runs."),"sway":num(0.0, 0.15, "Side to side."),"step_width":num(0.0, 0.5, "Between the feet."),
                        "knee_lift":num(0.0, 0.6, "Extra foot height in the swing."),"crouch":num(0.0, 0.35, "Lower hips."),"hip_yaw_deg":num(0.0, 25.0, "Twist.")}})
}

fn carry() -> Value {
    json!({"type":"object","additionalProperties":false,"required":["kg"],"description":"A load; the body leans to balance it and the arms hold it.","properties":{
        "kg":num(0.0, 100_000.0, "Up to 60% of the body."),"where":{"type":"string","enum":["back","front","left_hand","right_hand","both_hands","head"],"description":"Default back."},
        "body_kg":num(0.01, 100_000.0, "Weight of the character (default from height).")}})
}

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("motion", n, d, s);
    let steps = json!({"type":"array","maxItems":2000,"items":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":1,"maximum":20000}}});
    let mut controls = control_map(json!({"type":"number","minimum":0,"maximum":1}));
    for both in ["blink", "eye_wide"] {
        controls["properties"][both] = json!({"type":"number","minimum":0,"maximum":1});
    }
    controls["description"] = json!("0 to 1 each. blink and eye_wide move both eyes.");
    vec![
        t("biped_new", "Make a ready-to-animate character: a named skeleton, a simple skinned body with fingers, and a head with working jaw, lips, eyes, eyelids and brows. Stands at location, faces -Y. Use it as a stand-in or a retarget target.",
          obj(json!({"name":name("Armature name; meshes become <name>Body and <name>Head."),"height":num(0.2, 20.0, "Meters (default 1.75)."),
                     "build":num(0.5, 2.0, "Slim to heavy (default 1)."),"location":vec3("Feet, in meters."),"heading_deg":num(-360.0, 360.0, "Turn about Z."),
                     "body":yes("Add meshes (default true)."),"face":yes("Add the head with facial controls and eye bones (default true)."),"fingers":yes("Add finger bones (default true).")}), &["name"])),
        t("rig_map", "Show which bones a rig uses for each body part (guessed from Mixamo, Rigify, Unreal, VRM, 3ds Max, CMU and SMPL style names and the hierarchy), and correct it with map. Saved on the rig.",
          obj(json!({"armature":name("Armature."),"map":body_map()}), &["armature"])),
        t("motion_import", "Import motion capture from a .bvh or .fbx file as a clip at the scene's frame rate. Works out the units from the skeleton's height and finds the footsteps. onto puts the motion straight onto your own rig and removes the imported skeleton.",
          obj(json!({"path":rel("Motion file."),"name":name("Clip name (default: file name)."),"onto":name("Armature to retarget to."),
                     "keep_source":yes("With onto: also keep the imported skeleton and its clip."),"scale":num(0.00001, 10000.0, "Meters per file unit (default: automatic for BVH, the file's own units for FBX)."),
                     "up":{"type":"string","enum":["auto","Y","Z"],"description":"BVH up axis (default auto: the skeleton's tall side)."}}), &["path"]))
            .paths(&[PathArg { key: "path", exts: &[".bvh", ".fbx"], output: false }]).timeout(900),
        t("clip_retarget", "Move a clip from one humanoid rig to another with different bone names, rest pose, proportions, scale or facing. Limbs keep their direction, travel scales with leg length and planted feet stay locked. Reports arm direction error and foot slide.",
          obj(json!({"clip":name("Clip on the source rig."),"source":name("Armature the clip was made for."),"target":name("Armature that receives it."),
                     "name":name("New clip name."),"foot_lock":yes("Hold planted feet still (default true)."),
                     "reference_frame":int(-1_048_574, 1_048_574, "A clip frame where the source stands in the target's rest pose. Use when the source rest pose is not a T or A pose.")}), &["clip","source","target"])).timeout(900),
        t("gait_cycle", "Generate a seamless walk, run, sneak, march, tired walk or idle on any mapped biped. Joints follow measurements of real people at that speed and size, the weight balances over the feet, chest and arms counter the legs, and planted feet do not slide. Play it with clip_use. For a walk that starts, turns and stops use walk_path.",
          obj(json!({"armature":name("Armature."),"name":name("Clip name."),"style":{"type":"string","enum":["auto","walk","run","sneak","march","tired","idle"],"description":"auto walks or runs by speed."},
                     "speed":num(0.0, 15.0, "Meters per second (default suits the style and leg length)."),"stride":num(0.02, 20.0, "Meters per two steps (default natural for the speed)."),
                     "in_place":yes("Walk on the spot so the clip can repeat (default true). false moves the hips forward."),"seconds":num(1.0, 30.0, "Idle only: loop length."),
                     "tune":tune(),"carry":carry(),
                     "push":{"type":"object","additionalProperties":false,"minProperties":1,"description":"A steady push the body leans into, as a share of its weight: wind from the front is forward -0.1.","properties":{"forward":num(-0.3, 0.3, "Push ahead."),"left":num(-0.3, 0.3, "Push to the character's left.")}}}), &["armature"])),
        t("walk_path", "Walk or run a route from where the character stands: weight shifts first, then steps, speeds up, leans through turns with the head leading, slows and stops with feet together. Makes one clip that carries its own travel; play it with clip_use at the same place.",
          obj(json!({"armature":name("Armature."),"points":{"type":"array","minItems":1,"maxItems":200,"items":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number"}},"description":"Places to pass, [x, y] in world meters, not counting the start. Corners are rounded."},
                     "style":{"type":"string","enum":["auto","walk","run","sneak","march","tired"],"description":"auto walks or runs by speed."},"speed":num(0.05, 15.0, "Top speed in meters per second."),
                     "stand_before":num(0.3, 20.0, "Seconds standing first (default 0.6)."),"stand_after":num(0.5, 20.0, "Seconds standing at the end (default 1)."),
                     "name":name("Clip name."),"carry":carry(),"tune":tune()}), &["armature","points"])),
        t("look_at", "Make a character look at things: eyes jump first, the head and neck follow, then the eyes hold with tiny shifts, blinks and small face movement. Goes on top of the body's clips, so place those first; call again to replace it.",
          obj(json!({"armature":name("Armature with a head bone."),"targets":{"type":"array","minItems":1,"maxItems":500,"description":"In frame order. Each holds until the next.","items":{"type":"object","additionalProperties":false,"properties":{
                        "frame":int(-100_000, 1_000_000, "Look here from this frame (first: default start)."),"at":vec3("Point in world meters."),"object":name("Follow this object instead."),"bone":name("Bone of that armature."),
                        "ahead":yes("true: straight ahead again."),"head":num(0.0, 1.0, "How much the head joins in (default 1; 0 is eyes only).")}}},
                     "start":int(-100_000, 1_000_000, "Frame (default scene start)."),"end":int(-100_000, 1_000_000, "Frame (default scene end)."),
                     "liveliness":num(0.0, 2.0, "Small movements (default 1, 0 is a statue)."),"blinks_per_minute":num(0.0, 60.0, "Default 17."),"seed":int(0, 1_000_000, "Pattern."),
                     "face":name("Face mesh (default: found on the rig)."),"face_motion":yes("Move brows and mouth a little (default true). false when face_keys or lip_sync own the face."),"name":name("Clip name.")}), &["armature","targets"])),
        t("foot_lock", "Remove foot sliding from a clip: finds when each foot is planted (or takes contacts), pins it with leg IK and lowers the hips if a leg would overstretch. Writes a new clip and reports slide before and after in cm.",
          obj(json!({"armature":name("Armature."),"clip":name("Clip."),"name":name("New clip name."),
                     "contacts":{"type":"object","additionalProperties":false,"minProperties":1,"properties":{"L":steps.clone(),"R":steps},"description":"Planted frames per foot, counted from 1 at the clip's start: {\"L\":[[1,12]],\"R\":[[13,24]]}. Default: detected."},
                     "blend":int(0, 60, "Frames to ease in and out of each plant."),"flat_ground":yes("Also level planted feet to the floor (default true). false for stairs and slopes.")}), &["armature","clip"])).timeout(900),
        t("clip_edit", "Make a new clip from another: trim, change speed, mirror left and right, close it into a loop (auto finds the best cycle), or take out forward travel (in_place) so it can repeat.",
          obj(json!({"armature":name("Armature."),"clip":name("Clip."),"name":name("New clip name."),
                     "trim":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":-1048574,"maximum":1048574},"description":"[first, last] frame."},
                     "speed":num(0.1, 10.0, "2 is twice as fast."),"mirror":yes("Swap left and right."),
                     "loop":{"type":"string","enum":["auto","blend"],"description":"auto searches for the best matching cycle; blend uses the whole range."},
                     "blend":int(1, 240, "Loop cross-fade in frames."),"min_frames":int(4, 20000, "Shortest cycle auto may pick."),
                     "in_place":yes("true removes average travel, false puts it back.")}), &["armature","clip"])).timeout(900),
        t("clip_use", "Play a clip on a rig: start frame, repeats or an end frame, speed, fade from the clip before, and a phase offset so a group does not step in unison. In-place walks also move the rig forward at the matching speed. Call again to continue with the next clip.",
          obj(json!({"armature":name("Armature. Any rig with the same skeleton, at any size."),"clip":name("Clip."),"start":int(-100_000, 1_000_000, "Frame (default scene start)."),
                     "repeat":num(0.1, 1000.0, "Times to play (looping clips)."),"until":int(-100_000, 1_000_000, "Repeat up to this frame instead."),
                     "speed":num(0.1, 10.0, "Playback rate."),"phase":num(0.0, 1.0, "Start part way through the cycle."),"blend_in":int(0, 240, "Fade-in frames."),
                     "travel":yes("Move the rig with the walk (default true for in-place walks)."),"track":name("NLA track name.")}), &["armature","clip"])),
        t("motion_info", "List clips with length, speed and loop flags; for one clip, its footsteps and source, and with armature, whether it fits that rig plus measured foot slide, floor contact and loop seam.",
          obj(json!({"clip":name("Clip."),"armature":name("Armature to measure on.")}), &[])).read_only(),
        t("face_setup", "Give a face the controls that face_keys and lip_sync use. Finds existing shape keys (ARKit, VRM, Oculus names), takes a map for other names, or makes 11 to 16 new ones from landmarks in world space. Lips part only where the mesh has a mouth opening.",
          obj(json!({"object":name("Face mesh."),
                     "landmarks":{"type":"object","additionalProperties":false,"required":["mouth","mouth_width"],"properties":{"mouth":vec3("Centre of the line between the lips."),"mouth_width":num(0.0001, 100.0, "Meters."),
                        "eye_left":vec3("The character's own left eye."),"eye_right":vec3("Right eye."),"eye_width":num(0.0001, 100.0, "Meters."),"chin":vec3("Bottom of the chin.")}},
                     "strength":num(0.1, 3.0, "Scale of the made shapes."),
                     "map":control_map(json!({"type":"array","minItems":1,"maxItems":8,"items":name("Shape key.")}))}), &["object"])),
        t("face_keys", "Key facial expressions over time (happy, sad, angry, surprised, afraid, disgusted, thinking, neutral, or single controls 0 to 1), and add natural random blinks.",
          obj(json!({"object":name("Face mesh."),"keys":{"type":"array","maxItems":512,"items":{"type":"object","additionalProperties":false,"required":["frame"],"properties":{
                        "frame":num(-100_000.0, 1_000_000.0, "Frame, rising."),"expression":{"type":"string","enum":["neutral","happy","sad","angry","surprised","afraid","disgusted","thinking"]},
                        "amount":num(0.0, 1.0, "Expression strength."),"controls":controls}}},
                     "easing":{"type":"string","enum":["smooth","linear","hold"]},
                     "blinks":{"type":"object","additionalProperties":false,"properties":{"start":int(-100_000, 1_000_000, "Frame."),"end":int(-100_000, 1_000_000, "Frame."),"every_seconds":num(0.5, 60.0, "Average gap (default 4)."),"seed":int(0, 2_147_483_647, "Pattern.")}},
                     "action":name("Name for a new face action."),"strict":yes("Refuse if the face lacks a control.")}), &["object"])),
        t("lip_sync", "Move the mouth to a voice recording (WAV, FLAC, OGG, MP3), analysed locally: loudness and vowel shape drive jaw and lips. It hears sounds, not words; for exact timing pass cues. Drives face controls, a jaw bone, or both, and adds the sound to the sequencer.",
          obj(json!({"object":name("Face mesh with controls."),"audio":rel("Voice recording: one clean voice, up to 10 minutes."),
                     "cues":{"type":"array","minItems":1,"maxItems":20000,"items":{"type":"array","minItems":2,"maxItems":2},"description":"[[seconds, shape], ...] with shape sil, PP, FF, SS, aa, E, I, O or U. Replaces the analysis."},
                     "start":int(-100_000, 1_000_000, "Frame where the recording begins."),"strength":num(0.1, 2.0, "Mouth movement."),"smoothing":num(0.0, 1.0, "Crisp to soft (default 0.5)."),
                     "armature":name("Rig with a jaw bone."),"jaw_bone":name("Jaw bone."),"jaw_open_deg":num(-60.0, 60.0, "Jaw swing at full open (default 18; negative reverses it)."),
                     "add_sound":yes("Add the recording to the sequencer (default true)."),"action":name("Name for a new face action.")}), &[]))
            .paths(&[PathArg { key: "audio", exts: &[".wav", ".flac", ".ogg", ".mp3"], output: false }]).timeout(900),
    ]
}
