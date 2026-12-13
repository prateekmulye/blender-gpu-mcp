//! Handoff toolset: the two-way bridge between Blender and AI image and video
//! models. Out: a shot's conditioning pack (frames, depth, normals, edges,
//! pose, exact camera) with a manifest. In: a generated clip as a frame
//! sequence and movie clip, and a measured continuity check against the pack.
//! The server never calls a model or the network.

use serde_json::json;

use crate::tools::{name, obj, rel, PathArg, Tool};

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("handoff", n, d, s);
    let controls = json!({"type":"array","maxItems":7,"uniqueItems":true,
        "items":{"type":"string","enum":["beauty","clay","depth","normal","edges","pose","camera"]},
        "description":"What to write (default depends on tier). beauty/clay = start and end frames; depth = 16-bit inverse depth (near white); normal = camera-space normals; edges = structure lines from depth and normals; pose = 2D skeleton of every armature (pose.json, optional OpenPose BODY_18); camera = per-frame intrinsics and extrinsics (camera.json)."});
    vec![
        t("handoff_pack", "Render a shot's conditioning pack for AI image and video models into handoff/<shot>/: start and end frames, clay frames, depth, normals, structure edges, a skeleton from armatures and the exact camera per frame, plus handoff.json (SHA-256 per file) with the camera move in words and lens for the prompt. tier draft/standard/hero/cinema sets size, engine and samples. sequence also writes every frame and control videos (beauty.mp4, depth.mp4, normal.mp4, edges.mp4, pose.mp4) for video-to-video and control models. Depth is normalized over the whole shot so control videos do not flicker.",
          obj(json!({"shot":name("Shot name (folder handoff/<shot>/)."),"camera":name("Camera (default scene camera)."),
                     "frames":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":0},"description":"[start, end] scene frames (default the scene range)."},
                     "tier":{"type":"string","enum":["draft","standard","hero","cinema"],"description":"draft 960 px EEVEE 16; standard 1280 px EEVEE 64; hero 1920 px Cycles 128, every control; cinema 3840 px Cycles 512, every control plus metric depth EXR."},
                     "controls":controls,"sequence":{"type":"boolean"},
                     "width":{"type":"integer","minimum":64,"maximum":4096},"height":{"type":"integer","minimum":64,"maximum":4096},
                     "engine":{"type":"string","enum":["cycles","eevee","workbench"],"description":"Beauty engine (default from tier)."},
                     "samples":{"type":"integer","minimum":1,"maximum":4096},"control_samples":{"type":"integer","minimum":1,"maximum":64},
                     "look":{"type":"string","enum":["standard","agx","filmic","neutral"]},
                     "depth_near":{"type":"number","minimum":0.0001},"depth_far":{"type":"number","minimum":0.0001},
                     "openpose_map":{"type":"object","maxProperties":18,"propertyNames":{"enum":["nose","neck","r_shoulder","r_elbow","r_wrist","l_shoulder","l_elbow","l_wrist","r_hip","r_knee","r_ankle","l_hip","l_knee","l_ankle","r_eye","l_eye","r_ear","l_ear"]},
                                     "additionalProperties":{"type":"string","minLength":3,"maxLength":160},
                                     "description":"OpenPose keypoint -> \"Armature/bone\" (its head) or \"Armature/bone:tail\". Adds OpenPose BODY_18 keypoints and draws the pose in OpenPose colours."}}), &["shot"]))
            .timeout(7200),
        t("plate_ingest", "Bring a generated (or filmed) video back: extract it to a numbered PNG sequence in plates/<name>/, load that as a movie clip ready for track_features, solve_camera and the compositor, and by default conform the scene's size, fps and frame range to it. With shot, also compares aspect, fps and duration with that handoff pack.",
          obj(json!({"path":rel("Video file (.mp4, .mov, .mkv, .webm, .avi)."),"name":name("Clip and folder name."),
                     "shot":name("Handoff pack to compare with."),"conform":{"type":"boolean"}}), &["path","name"]))
            .paths(&[PathArg { key: "path", exts: &[".mp4", ".mov", ".mkv", ".webm", ".avi"], output: false }]).timeout(1800),
        t("continuity_check", "Measure how far a generated clip (from plate_ingest) or image drifted from a shot's handoff pack: structure kept (share of the pack's depth and normal edges found in the plate), framing shift (phase correlation), SSIM and colour drift against the beauty frame, and format (aspect, fps, duration). Returns pass/warn/fail per frame, writes handoff/<shot>/check_<clip>.json, and recommends reusing the Blender camera or solving one.",
          obj(json!({"shot":name("Shot with a handoff pack."),"clip":name("Movie clip from plate_ingest."),
                     "image":rel("A single generated image (.png, .jpg, .webp)."),"against":{"type":"string","enum":["start","end"]},
                     "min_structure":{"type":"number","minimum":0,"maximum":1},"max_shift":{"type":"number","minimum":0,"maximum":0.5},
                     "max_color_shift":{"type":"number","minimum":0,"maximum":1}}), &["shot"]))
            .paths(&[PathArg { key: "image", exts: &[".png", ".jpg", ".jpeg", ".webp"], output: false }]).timeout(600),
    ]
}
