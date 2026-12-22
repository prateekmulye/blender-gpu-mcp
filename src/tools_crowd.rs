//! Crowds toolset: ready animals, crowd casts baked from animation clips,
//! walking crowds, herds and flocks whose members avoid each other, and full
//! characters taken out of a crowd for close-ups.

use serde_json::{json, Value};

use crate::tools::{name, obj, rgba, vec3, Tool};

fn int(lo: i64, hi: i64, desc: &str) -> Value {
    json!({"type":"integer","minimum":lo,"maximum":hi,"description":desc})
}
fn num(lo: f64, hi: f64, desc: &str) -> Value {
    json!({"type":"number","minimum":lo,"maximum":hi,"description":desc})
}
fn yes(desc: &str) -> Value {
    json!({"type":"boolean","description":desc})
}

/// A disc or box (a ball or box for flocks): center plus radius or size.
fn area(desc: &str) -> Value {
    json!({"type":"object","additionalProperties":false,"description":desc,"properties":{
        "center":vec3("Default [0, 0, 0]."),"radius":num(0.01, 5000.0, "Round area, in meters."),"size":vec3("Box, in meters. Give radius or size.")}})
}

fn near() -> Value {
    json!({"type":"object","additionalProperties":false,"description":"The agents nearest to a point or an object, such as the camera.","properties":{
        "point":vec3("Give point or object."),"object":name("Object."),"frame":int(-100_000, 1_000_000, "Frame to look at (default current)."),
        "count":int(1, 100, "How many (default 5; crowd_promote takes up to 24).")}})
}

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("crowds", n, d, s);
    vec![
        t("creature_new", "Make a ready animal for herds and flocks: a rig, a simple skinned body and looping clips. quadruped gets <name>Graze, Walk, Trot and Gallop with hooves that hold the ground; bird gets Flap and Glide; fish gets Swim. Faces -Y. A stand-in: use your own rigged model and clips for close-ups.",
          obj(json!({"kind":{"type":"string","enum":["quadruped","bird","fish"]},"name":name("Armature name; the mesh becomes <name>Body and its material <name>Coat."),
                     "size":num(0.02, 20.0, "Meters: shoulder height (default 1), wingspan (0.7) or length (0.3)."),"location":vec3("Meters."),"color":rgba("Coat color.")}), &["kind","name"])),
        t("crowd_cast", "Prepare who can appear in a crowd: bakes looping clips of 1 to 16 rigged characters (or still meshes) into light pose copies, plus steps between gaits, and lets materials vary in color per agent. A mapped biped without clips gets idle, walks and runs made for it. The originals stay as they are. Then call crowd_new.",
          obj(json!({"name":name("Cast name, up to 50 characters."),
                     "members":{"type":"array","minItems":1,"maxItems":16,"items":{"type":"object","additionalProperties":false,"required":["object"],"properties":{
                        "object":name("Armature with a skinned mesh, or a mesh that has no clips."),
                        "clips":{"type":"array","minItems":1,"maxItems":12,"items":name("Clip."),"description":"Looping in-place clips from gait_cycle, clip_edit or creature_new. Include a standing one and several speeds."},
                        "weight":num(0.01, 1000.0, "Share of the crowd (default 1).")}}},
                     "poses":int(8, 256, "Poses per clip (default 64). More is smoother and heavier."),
                     "max_vertices":int(100, 100_000, "Thin each body to about this many vertices (default 2500)."),
                     "colors":{"type":"array","maxItems":16,"items":{"type":"object","additionalProperties":false,"required":["material","choices"],"properties":{
                        "material":name("A material of a member."),"choices":{"type":"array","minItems":2,"maxItems":16,"items":rgba("Color."),"description":"Each agent gets one."}}}}}), &["name","members"])).timeout(900),
        t("crowd_new", "Fill the scene with up to 5000 agents of a cast. walk: people follow routes and step around each other and obstacles. herd: animals move together over the ground. flock: birds or fish in 3D. They run from threats, change clip with speed, and never share a phase. The whole path is worked out now, so any frame renders alone. Reports the closest gap and foot slide.",
          obj(json!({"name":name("Crowd name, up to 45 characters."),"cast":name("From crowd_cast."),
                     "kind":{"type":"string","enum":["walk","herd","flock"],"description":"Default walk."},
                     "groups":{"type":"array","minItems":1,"maxItems":16,"items":{"type":"object","additionalProperties":false,"required":["count","start"],"properties":{
                        "count":int(1, 5000, "Agents."),"start":area("Where they start, well spread."),
                        "route":{"type":"array","maxItems":32,"items":vec3("Point."),"description":"Points to pass in order; they find the way around obstacles and stop at the last. A walk crowd is on its way from the first frame. Empty: they stand, graze or circle."},
                        "repeat":yes("Go round the route again and again."),"speed":num(0.01, 60.0, "Meters per second (default suits the clips)."),
                        "facing_deg":num(-360.0, 360.0, "Way they face at the start: 0 is +X, 90 is +Y (default mixed).")}}},
                     "start":int(-100_000, 1_000_000, "First frame (default scene start)."),"frames":int(2, 5000, "Length (default to the scene end). At most 3 million agents x frames."),
                     "seed":int(0, 2_147_483_647, "Same seed, same crowd."),"spacing":num(0.4, 10.0, "Personal space (default 1, just enough not to touch)."),
                     "size_range":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":0.05,"maximum":20},"description":"[smallest, largest] scale (default [0.92, 1.08])."},
                     "ground":name("Terrain mesh to walk on; flocks stay above it."),"max_slope_deg":num(1.0, 89.0, "Too steep to walk (default 40)."),
                     "obstacles":{"type":"array","maxItems":64,"items":name("Object."),"description":"Objects to keep out of. Each counts as its convex outline, standing still."},
                     "threats":{"type":"array","maxItems":8,"items":{"type":"object","additionalProperties":false,"required":["object"],"properties":{"object":name("Object to flee from; may be animated."),"radius":num(0.05, 5000.0, "Meters.")}}},
                     "follow":name("Animated object to go after, instead of routes."),"bounds":area("Flocks only: space to stay in."),
                     "tune":{"type":"object","additionalProperties":false,"description":"Herds and flocks, 1 is normal.","properties":{"cohesion":num(0.0, 5.0, "Stay close."),"alignment":num(0.0, 5.0, "Move alike."),"separation":num(0.0, 5.0, "Flocks: keep apart.")}},
                     "replace":yes("Make this crowd again under the same name.")}), &["name","cast","groups"])).timeout(1800),
        t("crowd_info", "List crowds and casts; for one crowd, its measured speed, closest gap, frames with contact, share of each clip and foot slide in cm. near finds agent numbers for crowd_promote.",
          obj(json!({"crowd":name("Crowd."),"near":near()}), &[])).read_only().timeout(300),
        t("crowd_promote", "Turn chosen agents into full rigged characters for close-ups, posing or GLB export. Each keeps its path, timing, size and colors, its planted feet are pinned to the ground, and its copy in the crowd is hidden.",
          obj(json!({"crowd":name("Crowd."),"agents":{"type":"array","minItems":1,"maxItems":24,"uniqueItems":true,"items":{"type":"integer","minimum":0,"maximum":4999},"description":"Agent numbers. Give agents or near."},
                     "near":near(),"prefix":name("New names start with this (default the crowd's name).")}), &["crowd"])).timeout(900),
    ]
}
