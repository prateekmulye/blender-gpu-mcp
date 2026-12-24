//! Exact edits, part of the editable toolset: one point, handle, place or setting
//! changed by a measured amount. The target is held by what it is and not by its
//! number or name, a plan that no longer fits is refused, and the edit can be
//! taken out alone later, in a saved file too.

use serde_json::{json, Value};

use crate::tools::{name, obj, Tool};

const TARGET: &str = "What to edit: objects/Cable/data/splines/0/bezier_points/2 (add /handle_left or /handle_right for one handle), objects/Rock/data/vertices/7, objects/Lamp for its place, any other address describe takes, or mark:<name>. exact_find gives addresses of points, and of single copies in a scatter.";

fn id(what: &str) -> Value {
    json!({"type":"string","pattern":"^[A-Za-z0-9_-]{1,32}$","description":what})
}

fn xyz(what: &str) -> Value {
    json!({"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":-1e9,"maximum":1e9},"description":what})
}

fn frame() -> Value {
    json!({"type":"integer","minimum":-1048574,"maximum":1048574,"description":"Look at the scene in this frame (default the current one)."})
}

/// A correction of the picture alone.
fn picture() -> Value {
    json!({"type":"object","additionalProperties":false,"description":"Correct only the picture inside a soft circle, in the compositor, and leave the scene alone. The circle follows target through the shot, or stays at pixel.","properties":{
        "exposure":{"type":"number","minimum":-10,"maximum":10,"description":"In stops: 1 is twice as bright."},
        "saturation":{"type":"number","minimum":0,"maximum":2},
        "tint":{"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":4}},
        "softness":{"type":"number","minimum":0,"maximum":1},
        "radius_px":{"type":"number","minimum":0.5,"maximum":65536,"description":"In the picture at the size it renders now, like pixel. Default: around all of an object, or 40. It grows and shrinks with the target."},
        "radius_mm":{"type":"number","minimum":0.000001,"maximum":1e9,"description":"True size around the target instead."},
        "pixel":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":0,"maximum":65536}},
        "follow":{"type":"boolean","description":"false: only where the target is in this frame."}}})
}

/// What changes: shared by a plan and by each version in exact_options.
fn change() -> Value {
    json!({
        "move":{"type":"object","additionalProperties":false,"required":["unit"],"description":"Move a point, a handle or an object. Give by or to.","properties":{
            "by":xyz("Distance along each axis, a true distance in the world however the object is scaled."),
            "to":xyz("The place to move to, in space world or object."),
            "unit":{"type":"string","enum":["um","mm","cm","m"]},
            "space":{"type":"string","enum":["object","world","parent","camera"],"description":"Whose axes (default object, the thing's own; world for to). camera is X right, Y up, Z towards the camera."},
            "axes_of":name("Another object whose axes to use, such as the hull a cable hangs on."),
            "own_units":{"type":"boolean","description":"by is counted in that object's own units, so a hull scaled by 2 doubles it."},
            "camera":name("Camera for space camera (default the scene's).")}},
        "set":{"type":"object","maxProperties":32,"description":"Settings to give a value, such as {\"radius\":1.5}. For one copy of a scatter: turn (degrees), size, hide."},
        "add":{"type":"object","maxProperties":32,"description":"Numbers to add to what is there, such as {\"tilt\":0.1}."},
        "handles":{"type":"string","enum":["follow","stay"],"description":"Whether the handles of a moved bezier point go with it (default follow)."},
        "neighbours":{"type":"string","enum":["show","pin","refuse"],"description":"Automatic handles beside a moved point bend a little too. show names them (default), pin fixes them where they are, refuse stops."},
        "picture":picture(),
        "tolerance_mm":{"type":"number","minimum":0.000001,"maximum":1000000,"description":"How far off the stored move may be (default 1% of it)."},
        "keep":{"type":"array","maxItems":64,"items":{"type":"string","maxLength":400},"description":"Objects, addresses or marks that must not change by a bit. A change to one is a conflict."},
        "resolve":{"type":"object","maxProperties":32,"additionalProperties":{"type":"string","maxLength":400},"description":"Answers to conflicts, by their id."}
    })
}

fn with(mut a: Value, b: Value) -> Value {
    if let (Some(a), Value::Object(b)) = (a.as_object_mut(), b) {
        a.extend(b);
    }
    a
}

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("editable", n, d, s);
    let target = || json!({"type":"string","minLength":1,"maxLength":400,"description":TARGET});
    let camera = || name("Camera to measure in (default the scene's).");
    let request = with(
        json!({
            "id":id("Your name for this edit. The same id again is another version of it, counted from how things were before."),
            "target":target(),
            "frame":frame(),
            "camera":camera(),
            "undo":id("Take this edit out again and leave everything done since."),
            "redo":id("Put an edit that was taken out back in.")
        }),
        change(),
    );
    let apply = with(
        request.clone(),
        json!({"plan":{"type":"string","minLength":8,"maxLength":128,"description":"The plan value from exact_plan for this same request."}}),
    );
    vec![
        t("exact_find", "Find the point a person means, on a curve, cable, mesh, lattice or hair: the last point, the selected one, the one near a place, or the one under a pixel of the camera picture. Each comes with its address, its place, whether something hides it, and sure, which is false when more than one fits: then show them with exact_options and ask which one. Example: {\"object\":\"Antenna\",\"which\":\"last\"}.",
          obj(json!({
            "object":name("Look only at this object (default everything visible)."),
            "which":{"type":"string","enum":["any","ends","first","last","selected"],"description":"selected is what the artist selected in Blender."},
            "spline":{"type":"integer","minimum":0,"maximum":1000000,"description":"Only this spline of a curve, counted from 0."},
            "copies":{"type":"boolean","description":"Find one copy of a Geometry Nodes scatter instead of a point, by near or pixel. An edit of it leaves all other copies alone."},
            "near":xyz("A place in the world, in Blender units."),
            "within_mm":{"type":"number","minimum":0.000001,"maximum":1e9,"description":"How far from near (default 1000)."},
            "pixel":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":0,"maximum":65536},"description":"[x, y] in the full-size picture, from its top left."},
            "within_pixels":{"type":"number","minimum":0.1,"maximum":10000,"description":"How far from pixel (default 12)."},
            "camera":camera(),"frame":frame(),
            "limit":{"type":"integer","minimum":1,"maximum":50,"description":"How many to list (default 6)."}}), &[]))
            .read_only().timeout(300),
        t("exact_plan", "Look at what one exact edit would do before it is made: move a single control point, handle, vertex or object by a millimetre, or change one setting. Tells what the distance means in the world, what Blender can really store, which handles, surfaces and other objects change with it, how many pixels it is in the picture, and what has to be asked first. With picture instead of a change, only the picture is corrected (brighter, less colour, a tint) in a soft circle that follows the target, and nothing in the scene moves. The scene stays as it is. Then call exact_apply with the same request and the plan value. With no arguments it lists the edits and marks in the file. Example: {\"id\":\"tip\",\"target\":\"objects/Antenna/data/splines/0/bezier_points/3\",\"move\":{\"by\":[1,0,0],\"unit\":\"mm\",\"axes_of\":\"Hull\"}}.",
          obj(request, &[])).read_only().timeout(300),
        t("exact_apply", "Make one exact edit that was planned, or take it out again (undo) and leave all work done since, also after a rename, a reversed curve, or a file that was saved and reopened. If the thing or anything the plan depends on has changed, nothing is written: the reply says what is different, where the point is now, and what the same wish would do. The same plan sent twice happens once.",
          obj(apply, &["plan"])).timeout(300),
        t("exact_options", "Close-up pictures for one exact edit. show makes a numbered close-up of each of up to six candidates, one picture of where they all are, one sheet with everything, and the question to ask once, with words for where each one is. options renders up to six versions of an edit beside the scene as it is, each with a plan value for exact_apply. Example: {\"id\":\"tip\",\"target\":\"mark:tip\",\"options\":[{\"name\":\"one\",\"move\":{\"by\":[1,0,0],\"unit\":\"mm\"}},{\"name\":\"three\",\"move\":{\"by\":[3,0,0],\"unit\":\"mm\"}}]}.",
          obj(json!({
            "show":{"type":"array","minItems":1,"maxItems":6,"items":{"type":"string","minLength":1,"maxLength":400},"description":"Addresses of points to look at."},
            "id":id("The edit, as in exact_plan."),"target":target(),
            "options":{"type":"array","minItems":1,"maxItems":6,"items":{"type":"object","additionalProperties":false,"required":["name"],"properties":with(json!({"name":id("Name of this version.")}), json!({
                "move":{"type":"object","description":"As in exact_plan."},"set":{"type":"object","maxProperties":32},"add":{"type":"object","maxProperties":32},
                "picture":{"type":"object","description":"As in exact_plan."},
                "handles":{"type":"string","enum":["follow","stay"]},"neighbours":{"type":"string","enum":["show","pin","refuse"]},"tolerance_mm":{"type":"number","minimum":0.000001,"maximum":1000000},
                "keep":{"type":"array","maxItems":64,"items":{"type":"string","maxLength":400}},"resolve":{"type":"object","maxProperties":32,"additionalProperties":{"type":"string","maxLength":400}}}))}},
            "camera":camera(),"frame":frame(),
            "close_up_mm":{"type":"number","minimum":0.01,"maximum":1e7,"description":"Width of the picture at the point (default 20 times the move)."},
            "folder":{"type":"string","pattern":"^[A-Za-z0-9_-]{1,32}$","description":"Pictures go to options/<folder>/ (default last)."},
            "engine":{"type":"string","enum":["eevee","cycles","workbench"]},"width":{"type":"integer","minimum":64,"maximum":2048},"samples":{"type":"integer","minimum":1,"maximum":1024}}), &[]))
            .timeout(3600),
        t("exact_mark", "Name a point, handle, object or setting, so that mark:<name> still finds it after renames, reversals and added points. The name is kept in the .blend. remove takes a mark away, or forgets an edit and leaves its change in the scene for good.",
          obj(json!({"name":id("Name of the mark, or of the edit to forget."),"target":target(),"remove":{"type":"boolean"}}), &["name"])),
    ]
}
