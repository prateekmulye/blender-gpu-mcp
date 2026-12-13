//! Tracking toolset: footage as movie clips, feature detection and tracking,
//! cleaning, tracks to moving empties, camera solving (libmv), and masks that
//! can follow tracks. Composite with the render toolset's compositor.

use serde_json::{json, Value};

use crate::tools::{name, obj, rel, PathArg, Tool};

fn uv() -> Value {
    json!({"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":-2,"maximum":3},"description":"[u, v], 0-1 across the frame from the bottom left."})
}

fn shape() -> Value {
    json!({"type":"object","description":"One mask shape on its own layer: circle (center, radius), rect (center, size [w, h]) or polygon (points). mode add/subtract/lighten/darken/difference, invert, follow {clip, track} to move with a track.",
           "properties":{"kind":{"type":"string","enum":["circle","rect","polygon"]},"center":uv(),"radius":{"type":"number","minimum":0.001,"maximum":5},
                         "size":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":0.001,"maximum":5}},
                         "points":{"type":"array","minItems":3,"maxItems":512,"items":uv()},
                         "mode":{"type":"string","enum":["add","subtract","lighten","darken","difference"]},"invert":{"type":"boolean"},
                         "follow":{"type":"object","properties":{"clip":name("Movie clip."),"track":name("Track name.")}}}})
}

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("tracking", n, d, s);
    vec![
        t("clip_load", "Load footage from the workspace as a movie clip: an image sequence (give its first frame) or a video. By default sets the scene's frame range and resolution to match.",
          obj(json!({"path":rel("First image of a sequence, or a video."),"name":name("Clip name."),"start_frame":{"type":"integer","minimum":0},
                     "fps":{"type":"integer","minimum":1,"maximum":240},"set_scene":{"type":"boolean"}}), &["path"]))
            .paths(&[PathArg { key: "path", exts: &[".png", ".jpg", ".jpeg", ".exr", ".webp", ".tif", ".tiff", ".mp4", ".mov", ".mkv", ".webm", ".avi"], output: false }]),
        t("track_features", "Track points through an image-sequence clip: detect up to count corners on the first frame, or follow the points you give; normalized cross-correlation with sub-pixel refinement and motion prediction. Tracks stop when correlation drops below min_correlation. Written as Blender tracks; reports how far each moved.",
          obj(json!({"clip":name("Movie clip."),"frames":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":1},"description":"Clip frames [start, end], 1 = first image."},
                     "count":{"type":"integer","minimum":1,"maximum":500},"points":{"type":"array","minItems":1,"maxItems":500,"items":uv()},
                     "pattern_size":{"type":"integer","minimum":7,"maximum":63},"search_size":{"type":"integer","minimum":15,"maximum":255},
                     "min_correlation":{"type":"number","minimum":0,"maximum":1},"prefix":name("Track name prefix.")}), &["clip"])).timeout(3600),
        t("clean_tracks", "Disable tracks shorter than min_frames (their markers are muted and hidden, so the solver ignores them).",
          obj(json!({"clip":name("Movie clip."),"min_frames":{"type":"integer","minimum":2,"maximum":2000}}), &["clip"])),
        t("track_info", "Tracks of a clip with their frame ranges, start and end positions, and the camera solve error when solved.",
          obj(json!({"clip":name("Movie clip.")}), &["clip"])).read_only(),
        t("track_to_empty", "A moving empty that follows a 2D track at a distance in front of the camera: attach CG, particles or text to something in the footage.",
          obj(json!({"clip":name("Movie clip."),"track":name("Track name."),"name":name("Empty name."),"camera":name("Camera (default scene camera)."),
                     "distance":{"type":"number","minimum":0.01,"maximum":100000}}), &["clip","track"])),
        t("solve_camera", "Solve the 3D camera motion from the tracks with Blender's libmv solver (needs 8+ tracks over 10+ frames and some parallax), then set up the scene: camera follows the solve, ground and light added. Reports the reprojection error in pixels.",
          obj(json!({"clip":name("Movie clip."),"focal_mm":{"type":"number","minimum":1,"maximum":5000},"sensor_mm":{"type":"number","minimum":1,"maximum":100},
                     "keyframes":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":1},"description":"Two clip frames to start the solve from (default: chosen automatically)."},
                     "setup_scene":{"type":"boolean"}}), &["clip"])).timeout(1800),
        t("mask", "Draw a mask (rotoscoping): circles, rectangles and polygons, each added, subtracted or combined, optionally following a track. Apply it with the compositor's mask effect.",
          obj(json!({"name":name("Mask name."),"shapes":{"type":"array","minItems":1,"maxItems":64,"items":shape()},"replace":{"type":"boolean"}}), &["name","shapes"])),
    ]
}
