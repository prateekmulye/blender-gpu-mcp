//! Tracking toolset: footage as movie clips, feature detection and tracking,
//! cleaning, tracks to moving empties, camera solving (libmv), solving a moving object, masks
//! that can follow tracks, and cut-outs from a segmentation model on the user's
//! own machine (scripts/localcut.py runs it, not this server). Composite with the render toolset's compositor.

use serde_json::{json, Value};

use crate::tools::{name, obj, rel, PathArg, Tool};

fn uv() -> Value {
    json!({"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":-2,"maximum":3},"description":"[u, v], 0-1 across the frame from the bottom left."})
}

fn shape() -> Value {
    json!({"type":"object","description":"One mask shape on its own layer: circle (center, radius as a share of the frame's longer side), rect (center, size [w, h]) or polygon (points). mode add/subtract/lighten/darken/difference, invert, follow {clip, track} to move with a track: draw the shape where it belongs on the current frame.",
           "properties":{"kind":{"type":"string","enum":["circle","rect","polygon"]},"center":uv(),"radius":{"type":"number","minimum":0.001,"maximum":5},
                         "size":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":0.001,"maximum":5}},
                         "points":{"type":"array","minItems":3,"maxItems":512,"items":uv()},
                         "mode":{"type":"string","enum":["add","subtract","lighten","darken","difference"]},"invert":{"type":"boolean"},
                         "follow":{"type":"object","properties":{"clip":name("Movie clip."),"track":name("Track name."),"object":name("Tracked object the track belongs to.")}}}})
}

fn frame_box(desc: &str) -> Value {
    json!({"type":"array","minItems":4,"maxItems":4,"items":{"type":"number","minimum":0,"maximum":1},"description":desc})
}

fn thing() -> Value {
    name("Tracked object (leave out for the camera's own tracks).")
}

fn spots(desc: &str) -> Value {
    json!({"type":"array","minItems":1,"maxItems":64,"items":uv(),"description":desc})
}

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("tracking", n, d, s);
    vec![
        t("clip_load", "Load footage from the workspace as a movie clip: an image sequence (give its first frame) or a video. By default sets the scene's frame range and resolution to match.",
          obj(json!({"path":rel("First image of a sequence, or a video."),"name":name("Clip name."),"start_frame":{"type":"integer","minimum":0},
                     "fps":{"type":"integer","minimum":1,"maximum":240},"set_scene":{"type":"boolean"}}), &["path"]))
            .paths(&[PathArg { key: "path", exts: &[".png", ".jpg", ".jpeg", ".exr", ".webp", ".tif", ".tiff", ".mp4", ".mov", ".mkv", ".webm", ".avi"], output: false }]),
        t("track_features", "Track points through an image-sequence clip: detect up to count corners on the first frame, or follow the points you give; normalized cross-correlation with motion prediction, then a fit that lets the patch turn and stretch, so tracks do not drift. Tracks stop when correlation drops below min_correlation. Written as Blender tracks; reports how far each moved.",
          obj(json!({"clip":name("Movie clip."),"frames":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":1},"description":"Clip frames [start, end], 1 = first image."},
                     "count":{"type":"integer","minimum":1,"maximum":500},"points":{"type":"array","minItems":1,"maxItems":500,"items":uv()},
                     "pattern_size":{"type":"integer","minimum":7,"maximum":63},"search_size":{"type":"integer","minimum":15,"maximum":255},
                     "min_correlation":{"type":"number","minimum":0,"maximum":1},"prefix":name("Track name prefix."),
                     "object":name("Track a moving thing: its points are kept apart from the camera's, for solve_object. Made if missing."),
                     "region":frame_box("Find points only in this part of the first frame: [left, bottom, right, top], 0-1."),
                     "inside":name("Keep points on this loaded cutout, on every frame."),"outside":name("Keep points off this loaded cutout, so a moving subject cannot spoil the camera solve."),
                     "refill":{"type":"boolean","description":"Find new points as old ones are lost: for things that turn, and for long shots."}}), &["clip"])).timeout(3600),
        t("clean_tracks", "Disable tracks shorter than min_frames (their markers are muted and hidden, so the solver ignores them).",
          obj(json!({"clip":name("Movie clip."),"min_frames":{"type":"integer","minimum":2,"maximum":2000},"object":thing()}), &["clip"])),
        t("track_info", "Tracks of a clip with their frame ranges, start and end positions, and the camera solve error when solved.",
          obj(json!({"clip":name("Movie clip."),"object":thing()}), &["clip"])).read_only(),
        t("track_to_empty", "A moving empty that follows a 2D track at a distance in front of the camera: attach CG, particles or text to something in the footage.",
          obj(json!({"clip":name("Movie clip."),"track":name("Track name."),"name":name("Empty name."),"camera":name("Camera (default scene camera)."),
                     "distance":{"type":"number","minimum":0.01,"maximum":100000},"object":thing()}), &["clip","track"])),
        t("solve_camera", "Solve the 3D camera motion from the tracks with Blender's libmv solver (needs 8+ tracks over 10+ frames and some parallax), then set up the scene: camera follows the solve, ground and light added. Refuses a shot whose camera hardly travels, because any depth would fit it, and a solve that covers under half the frames. Reports the reprojection error in pixels: under 1 is good. If it is higher, or for any real footage, pass max_track_error_px.",
          obj(json!({"clip":name("Movie clip."),"focal_mm":{"type":"number","minimum":1,"maximum":5000},"sensor_mm":{"type":"number","minimum":1,"maximum":100},
                     "keyframes":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":1},"description":"Two clip frames to start the solve from (default: chosen automatically)."},
                     "max_track_error_px":{"type":"number","minimum":0.1,"maximum":100,"description":"Switch off tracks that miss by more than this, worst first, and solve again until none do (2 is a good start). Every frame keeps at least 10 tracks."},
                     "tripod":{"type":"boolean","description":"The camera stood still and only turned: solve the turning alone, without depth."},
                     "overlay":rel("PNG to write with the tracks drawn over a frame: green fits, red misses by more than 2 px, yellow is unsolved."),
                     "setup_scene":{"type":"boolean"}}), &["clip"]))
            .paths(&[PathArg { key: "overlay", exts: &[".png"], output: true }]).timeout(1800),
        t("solve_object", "Follow a moving rigid thing in footage in 3D: where it is and how it turns on every frame, as a keyed empty. Attach CG to it and it sticks. Needs 8+ tracks on the thing, better 30+ (track_features with object and refill). Tracks that do not move with the others are dropped. If the camera moved too, solve_camera first. Checks itself by looking through the scene camera and reports the miss in pixels.",
          obj(json!({"clip":name("Movie clip."),"object":name("The tracked object."),"empty":name("Name for the moving empty (default: <object> motion)."),
                     "attach":{"type":"array","maxItems":64,"items":name("Object."),"description":"Objects that ride along, keeping the place they have now on the first solved frame."},
                     "focal_mm":{"type":"number","minimum":1,"maximum":5000,"description":"Lens that filmed it. Needed unless the camera is solved."},"sensor_mm":{"type":"number","minimum":1,"maximum":100},
                     "size":obj(json!({"tracks":{"type":"array","minItems":2,"maxItems":2,"items":name("Track.")},"meters":{"type":"number","minimum":0.0001,"maximum":100000}}), &["tracks","meters"]),
                     "distance_m":{"type":"number","minimum":0.001,"maximum":100000,"description":"How far in front of the camera the thing is on the first frame. One camera cannot tell size from distance, so give this or size."},
                     "max_error_px":{"type":"number","minimum":0.1,"maximum":100,"description":"Drop points that miss by more than this (default 1.5)."}}), &["clip","object"])).timeout(1800),
        t("cutout", "Cut a person or thing out of footage by itself (AI roto): say where it is once, with points on it, a box around it or words for it. Writes a job for a segmentation model (SAM 2.1) that runs on the user's own machine, free, through scripts/localcut.py. fix true adds a hint on a frame that came out wrong. Then cutout_load.",
          obj(json!({"name":name("Cutout name."),"clip":name("Movie clip (an image sequence)."),"words":{"type":"string","minLength":1,"maxLength":120,"description":"What to find, for example red car."},
                     "points":spots("Points on the subject."),"avoid":spots("Points on things that are not the subject."),
                     "box":frame_box("Box around the subject: [left, bottom, right, top], 0-1."),
                     "frame":{"type":"integer","minimum":1,"description":"Clip frame the hint is for (default: the first)."},
                     "frames":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":1},"description":"Clip frames [start, end] (default: all)."},
                     "edges":{"type":"string","enum":["hard","soft","fine"],"description":"soft (default); fine runs a second model on the edge, for hair, fur and motion blur; hard is on or off."},
                     "fix":{"type":"boolean"},"replace":{"type":"boolean"}}), &["name"])),
        t("cutout_load", "Bring a finished cutout into Blender: checks every matte, lists the frames that look wrong, saves a picture of the result, and makes a matte clip for the compositor effects cutout and in_front. outline also makes an editable mask with its shape keyed over time. Waits for the helper if it is still working.",
          obj(json!({"name":name("Cutout name."),"wait_s":{"type":"integer","minimum":0,"maximum":3000,"description":"Longest wait for the model (default 45)."},
                     "outline":name("Also make a mask with this name."),"outline_points":{"type":"integer","minimum":8,"maximum":256},
                     "key_every":{"type":"integer","minimum":1,"maximum":50,"description":"Key the outline every so many frames; fewer keys are easier to edit."},"replace":{"type":"boolean"}}), &["name"])).timeout(3600),
        t("mask", "Draw a mask (rotoscoping): circles, rectangles and polygons, each added, subtracted or combined, optionally following a track. Apply it with the compositor's mask effect.",
          obj(json!({"name":name("Mask name."),"shapes":{"type":"array","minItems":1,"maxItems":64,"items":shape()},"replace":{"type":"boolean"}}), &["name","shapes"])),
    ]
}
