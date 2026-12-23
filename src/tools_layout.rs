//! Layout toolset: how a scene is put together, where things stand, what each
//! camera sees of what matters, and a sheet to judge the work by. The checks
//! change nothing. The two tools that do change the scene move nothing that was
//! not asked for, and all of a call happens or none of it.

use serde_json::{json, Value};

use crate::tools::{name, obj, rel, vec3, PathArg, Tool};

fn num(lo: f64, hi: f64, what: &str) -> Value {
    json!({"type":"number","minimum":lo,"maximum":hi,"description":what})
}

fn frame() -> Value {
    json!({"type":"integer","minimum":-100000,"maximum":110000})
}

/// Names, `*` patterns or collections.
fn names(max: usize, what: &str) -> Value {
    json!({"type":"array","minItems":1,"maxItems":max,"items":name("Object, collection or pattern such as Beam*."),"description":what})
}

fn list(item: Value, max: usize, what: &str) -> Value {
    json!({"type":"array","minItems":1,"maxItems":max,"items":item,"description":what})
}

fn pick(of: &[&str], max: usize, what: &str) -> Value {
    json!({"type":"array","minItems":1,"maxItems":max,"uniqueItems":true,"items":{"type":"string","enum":of},"description":what})
}

fn word(what: &str) -> Value {
    json!({"type":"string","pattern":"^[A-Za-z0-9_-]{1,48}$","description":what})
}

fn percent_box(what: &str) -> Value {
    json!({"type":"array","minItems":4,"maxItems":4,"items":{"type":"number","minimum":0,"maximum":100},"description":what})
}

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("layout", n, d, s);
    vec![
        t("scene_tree", "How the scene is put together: parents and children, collections, view layers, copies, shared data, linked files, units, real sizes and places in the world, and why something is not seen. Narrow it with find, under, types or only. find also looks inside collection instances, however deep, where list_objects cannot. Example: {\"find\":\"lantern\",\"only\":[\"hidden\"]}.",
          obj(json!({"find":name("Part of a name, or a pattern with *."),"under":name("Only what hangs from this object, or is in this collection."),
                     "types":pick(&["MESH","CURVE","SURFACE","META","FONT","CURVES","POINTCLOUD","VOLUME","GREASEPENCIL","ARMATURE","LATTICE","EMPTY","LIGHT","LIGHT_PROBE","CAMERA","SPEAKER"], 16, "Only these types."),
                     "only":pick(&["hidden","shared","instancers","linked","top","animated"], 6, "Only objects that are all of these. top has no parent."),
                     "view_layer":name("Judge visibility in this one (default the current)."),"detail":{"type":"boolean","description":"Also rotation, scale, box, origin, constraints and modifiers."},
                     "offset":{"type":"integer","minimum":0,"maximum":2147483647},"limit":{"type":"integer","minimum":1,"maximum":500,"description":"Default 60."}}), &[]))
            .read_only(),
        t("scene_group", "Change what belongs together, without moving anything. parent hangs objects from another (or from a bone) and unparent takes them off: places, keys and drivers stay as they are, or nothing happens. collect puts objects in a collection, uncollect takes them out. isolate shows only these in one view layer and leaves the other layers alone; show_all undoes that. Example: {\"action\":\"parent\",\"objects\":[\"Lantern\"],\"to\":\"Gate\"}.",
          obj(json!({"action":{"type":"string","enum":["parent","unparent","collect","uncollect","isolate","show_all"]},"objects":names(256, "What to change."),
                     "to":name("The new parent, or the collection (made if missing)."),"bone":name("Bone of the parent armature."),
                     "move":{"type":"boolean","description":"collect: take them out of their other collections."},"view_layer":name("For isolate and show_all (default the current).")}), &["action"])),
        t("arrange", "Place objects by how they relate. snap sets things on a surface, also a tilted or bumpy one: they stay upright unless lean is given. align lines them up, distribute spaces them evenly, origin moves a mesh's origin and leaves the mesh where it is. Children come along. Locked, linked and keyed objects are refused by name. preview shows the moves first. Example: {\"action\":\"snap\",\"objects\":[\"House\"],\"to\":\"Hillside\"}.",
          obj(json!({"action":{"type":"string","enum":["snap","align","distribute","origin"]},"objects":names(256, "What to place."),
                     "to":{"description":"snap: the surface, by name. align: an object to line up with, or a place [x, y, z] (default the first object).","anyOf":[name("Name."),vec3("Place.")]},
                     "direction":{"description":"snap: which way to go (default down).","anyOf":[{"type":"string","enum":["down","up"]},vec3("Direction.")]},
                     "contact":{"type":"string","enum":["no_gap","touch","middle"],"description":"snap: no_gap sinks the low side until no air is left under it (default), touch rests on the highest point, middle goes by the middle of its base."},
                     "lean":num(0.0, 1.0, "snap: 0 upright (default), 1 square to the surface."),"clearance":num(-100.0, 100.0, "snap: metres to stay off the surface; negative sinks it in."),
                     "axes":pick(&["x","y","z"], 3, "align: one or more. distribute: one. Default x."),"side":{"type":"string","enum":["min","center","max","origin"],"description":"align: which side of each (default center)."},
                     "gap":num(-1000.0, 10000.0, "distribute: metres between neighbours (default: spread between the outer two)."),
                     "at":{"description":"origin: where (default base, the middle of the underside).","anyOf":[{"type":"string","enum":["base","center"]},vec3("Place.")]},
                     "preview":{"type":"boolean","description":"Only say what would move."}}), &["action","objects"])),
        t("layout_check", "Find what stands wrong, by name and distance: things that float, cut into each other or sit inside each other, are too close, stick out of what should hold them, or block a path (steps, headroom, width, holes). Measured on the finished surfaces, copies included. Joints you meant go in allow. For what a camera sees use frame_check. Example: {\"allow\":[{\"a\":\"Beam*\",\"b\":\"Post*\"}],\"paths\":[{\"points\":[[0,-4,0],[0,6,3]],\"width\":0.8}]}.",
          obj(json!({"objects":names(256, "Only problems of these (default everything that renders)."),"checks":pick(&["floating","intersections"], 2, "Default both."),
                     "tolerance":num(0.0, 10.0, "Metres that still count as touching (default 0.01)."),
                     "allow":list(obj(json!({"a":name("Name or pattern."),"b":name("Name or pattern."),"max_depth":num(0.0, 1000.0, "Up to this many metres (default any).")}), &["a","b"]), 64, "Pairs that may cut into each other."),
                     "may_float":list(name("Name or pattern."), 64, "Things that hang in the air on purpose. Animated ones are never reported."),
                     "ignore":list(name("Name, pattern or collection."), 64, "Leave these out altogether, such as water or fog."),
                     "clearance":list(obj(json!({"a":name("Name or pattern."),"b":name("Name or pattern."),"min":num(0.0, 10000.0, "Metres.")}), &["a","b","min"]), 32, "Least distance between surfaces."),
                     "inside":list(obj(json!({"object":name("Name or pattern."),"of":name("Container.")}), &["object","of"]), 32, "What must stay within what."),
                     "paths":list(obj(json!({"name":name("For the reply."),"points":list(vec3("Place on the floor."), 256, "From start to end."),"along":name("A curve, instead of points."),
                         "width":num(0.05, 100.0, "Default 0.6."),"height":num(0.1, 100.0, "Default 1.9."),"step":num(0.0, 10.0, "Highest step (default 0.2)."),"slope_deg":num(0.0, 89.0, "Steepest floor (default 45).")}), &[]), 16, "Ways someone must be able to walk."),
                     "limit":{"type":"integer","minimum":1,"maximum":500,"description":"Problems listed (default 40)."}}), &[]))
            .read_only().timeout(1200),
        t("frame_check", "What each camera sees of the things that matter: out of the frame, hidden and by what, behind something see-through, cut by the clipping range, cut off, too small, not rendered and why, or floating. For several cameras and frames at once. Hold a shot to a layout: save it, then compare after changes, or say what you expect. Example: {\"cameras\":[\"*\"],\"landmarks\":[\"Bridge\",\"Gate\",\"Falls\"],\"save\":\"layout/valley.json\"}.",
          obj(json!({"cameras":names(24, "Default the scene's. [\"*\"] is all of them."),"landmarks":names(32, "Objects with their children, or collections (default the largest in the picture)."),
                     "frames":{"type":"array","minItems":1,"maxItems":48,"uniqueItems":true,"items":frame(),"description":"Default the current one."},
                     "expect":list(obj(json!({"landmark":name("Which."),"visible":num(0.0, 1.0, "Least share of it that can be seen."),"box_percent":percent_box("It must lie inside [left, top, right, bottom]."),
                         "share_of_picture":num(0.0, 1.0, "Least share of the picture it fills.")}), &["landmark"]), 32, "What the shot needs."),
                     "save":rel("Keep this layout as a .json file."),"compare":rel("A layout kept earlier: says what moved, shrank, got hidden or went farther away."),
                     "contact":{"type":"boolean","description":"Also look for landmarks that float (default true)."},
                     "width":{"type":"integer","minimum":64,"maximum":1024,"description":"Pixels measured across (default 384). More for small or thin things."}}), &[]))
            .paths(&[PathArg { key: "save", exts: &[".json"], output: true }, PathArg { key: "compare", exts: &[".json"], output: false }]).timeout(1800),
        t("review_sheet", "One labelled sheet to judge the work by, from fixed cameras: finished, clay, wire, normals (inside-out faces in red), UV checker, materials in plain light, crops beside an earlier review, and a strip of an animation. The reply names inside-out faces, missing pictures, missing UVs, and a loop that jumps, with the bone. Clean tiles are kept in review/<name>/. It is for judging: make the final picture with render. Example: {\"name\":\"v2\",\"before\":\"v1\",\"crops\":[{\"box_percent\":[40,30,60,60]}],\"strip\":{\"loop\":true}}.",
          obj(json!({"name":word("Folder under review/ (default review)."),"cameras":names(12, "Default the scene's."),
                     "passes":pick(&["picture","clay","wire","normals","uv","material","viewport"], 7, "Default the first five. viewport needs an open Blender window, else a labelled stand-in is drawn."),
                     "frame":frame(),"width":{"type":"integer","minimum":64,"maximum":2048,"description":"Of each tile (default 480)."},"samples":{"type":"integer","minimum":1,"maximum":1024,"description":"Default 32."},
                     "before":word("Name of an earlier review to compare with."),
                     "crops":list(obj(json!({"box_percent":percent_box("[left, top, right, bottom] of the picture."),"name":name("Label.")}), &["box_percent"]), 12, "Parts to enlarge: before, now and the difference."),
                     "strip":obj(json!({"start":frame(),"end":frame(),"count":{"type":"integer","minimum":2,"maximum":24,"description":"Pictures (default 8)."},"pass":{"type":"string","enum":["clay","picture","material"]},
                         "loop":{"type":"boolean","description":"Measure whether the last frame runs on into the first."}}), &[]),
                     "find":{"type":"boolean","description":"Look for faults (default true)."},"return_image":{"type":"boolean","description":"Show the sheet to you."},
                     "preview_size":{"type":"integer","minimum":32,"maximum":1024,"description":"Longest side of the image you are shown (default 1024)."}}), &[]))
            .timeout(3600),
    ]
}
