//! Dragon toolset: a long wingless dragon that swims through the air from a
//! score, its fire, the far country it lives in (limestone mountains, a great
//! snow mountain, a cave to come out of), water thrown up where it touches a
//! lake, and the cuts of a film that follow all of it.

use serde_json::{json, Value};

use crate::tools::{name, obj, rgba, vec3, Tool};

fn num(lo: f64, hi: f64, what: &str) -> Value {
    json!({"type":"number","minimum":lo,"maximum":hi,"description":what})
}

fn int(lo: i64, hi: i64, what: &str) -> Value {
    json!({"type":"integer","minimum":lo,"maximum":hi,"description":what})
}

fn yes(what: &str) -> Value {
    json!({"type":"boolean","description":what})
}

fn xy(what: &str) -> Value {
    json!({"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":-10000,"maximum":10000},"description":what})
}

fn at_time(what: &str) -> Value {
    num(-3600.0, 36_000.0, what)
}

fn take() -> Value {
    num(0.0, 600.0, "Seconds to get there (default 1).")
}

/// A list of things that each have a shape of their own.
fn list(props: Value, required: &[&str], most: u32, what: &str) -> Value {
    json!({"type":"array","minItems":1,"maxItems":most,"description":what,"items":obj(props, required)})
}

fn path(what: &str) -> Value {
    list(
        json!({"t":at_time("Seconds from the start."),"at":vec3("Meters.")}),
        &["t", "at"],
        400,
        what,
    )
}

fn level(what: &str) -> Value {
    list(
        json!({"t":at_time("Seconds."),"take":take(),"to":num(0.0, 1.0, "0 no, 1 fully.")}),
        &["t", "to"],
        100,
        what,
    )
}

fn frame_start() -> Value {
    int(
        -100_000,
        1_000_000,
        "Frame of second 0 (default the scene's first).",
    )
}

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("dragon", n, d, s);
    let group = || name("Name of the mountains made by mountains_new (default Mountains).");
    let clear = |what| num(50.0, 1_000_000.0, what);
    vec![
        t("dragon_new", "Make a long wingless dragon in two colors, ready for close-ups: scales, belly plates, antlers, mane, whiskers, a calm face with lids and a jaw that opens, four clawed legs and a full skeleton. Faces -Y. Then give it a flight with dragon_act.",
          obj(json!({"name":name("Name of its skeleton (default Dragon); body and mane are named after it."),
                     "length":num(0.1, 1000.0, "Meters from nose to tail (default 26)."),
                     "color":rgba("Back and sides (default deep blue)."),"second_color":rgba("Belly, mane and antlers (default gold)."),
                     "detail":num(0.25, 2.0, "Fineness of the body (default 1)."),"location":vec3("Meters."),
                     "air_of":name("Fades into the haze and mist of these mountains, for a dragon far away (Mountains is what mountains_new makes).")}), &[])).timeout(600),
        t("dragon_act", "Fly a dragon from a score in seconds: a path through the air, how it swims, what its head does, bites, blinks and fish it eats. The body follows its own path like a river and leans into turns; the head stays steady. Reports speed, lean, pull in g, how close the mouth comes to each fish and where the water is touched. Call it again to change the whole flight.",
          obj(json!({"dragon":name("From dragon_new."),"seconds":num(0.5, 600.0, "Length (default 10)."),"frame_start":frame_start(),
                     "path":path("Where the chest goes. Must cover second 0 to the end; add a point before and after for a clean start and finish."),
                     "swim":list(json!({"t":at_time("Seconds."),"take":take(),"do":{"type":"string","enum":["cruise","glide","climb","land","float","perch","strike"]}}), &["t","do"], 100,
                                 "How the body moves. float: on water. perch: lies still and breathes. strike: straight at something."),
                     "head":list(json!({"t":at_time("Seconds."),"take":take(),
                                        "do":{"type":"string","enum":["ahead","eat","chew","upright","drink","swallow","track","bite","sun"]},
                                        "at":vec3("track and bite: point in the world."),
                                        "follow":obj(json!({"dragon":name("Another dragon that already has a flight."),"bone":name("Default head."),"offset":vec3("Added, in meters.")}), &["dragon"]),"toward":vec3("sun: direction to face."),
                                        "yaw":num(-90.0, 90.0, "Degrees to its left, for ahead, upright, drink and swallow."),"pitch":num(-80.0, 80.0, "Degrees up."),
                                        "lid":num(0.0, 40.0, "track: how far the lids hang, in degrees."),"jaw":num(0.0, 60.0, "track and bite: jaw opening in degrees.")}), &["t","do"], 200,
                                 "What the head does. eat: down to the hands. track: look at a point. bite: mouth at a point. follow, in place of at, watches or bites another dragon as it moves."),
                     "bites":list(json!({"t":at_time("Second the jaw shuts."),"open":num(0.0, 60.0, "Degrees (default 30)."),"before":num(0.05, 20.0, "Seconds it opens before (default 0.5).")}), &["t"], 200, "Jaw."),
                     "blink":{"type":"array","maxItems":400,"items":{"type":"number"},"description":"Seconds."},
                     "hold":level("Hands together at the chest, to carry food."),"afloat":level("Lies on the water at water_level."),
                     "water_level":num(-1_000_000.0, 1_000_000.0, "Height of the water."),
                     "fish":list(json!({"name":name("Object name."),"length":num(0.01, 100.0, "Meters (default 0.6)."),
                                        "color":{"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":1},"description":"Back of the fish."},
                                        "eaten":{"type":"array","minItems":1,"maxItems":4,"items":{"type":"number"},"description":"Held in the hands and eaten at these seconds, at most four bites."},
                                        "leap":obj(json!({"t":at_time("Second it leaves the water."),"from":vec3("Where."),"at":vec3("Where it is caught."),"caught":at_time("Second."),
                                                          "swallowed":at_time("Second (default 1.5 later)."),"missed":yes("It gets away and falls back.")}), &["t","from","at","caught"])}), &["name"], 30,
                                 "Dinner. Give each eaten or leap; a leap follows gravity.")}), &["dragon","path"])).timeout(1200),
        t("dragon_fire", "Let a dragon breathe fire between two moments: rolling flames from the mouth with their own light. Hangs on the head, so it follows any change of the flight.",
          obj(json!({"dragon":name("From dragon_new."),"from_t":at_time("Second it starts (default 0)."),"to_t":at_time("Second it stops (default 2)."),"fade":num(0.0, 60.0, "Seconds in which it thins out after that (default 0, it tears off at the mouth). For a camera inside the flames, which else clear in an instant."),
                     "reach":num(0.5, 60.0, "Length for a 26 m dragon, in meters (default 9); grows with it."),"wide":num(0.2, 20.0, "Radius at the far end, likewise (default 1.9)."),
                     "light":num(0.0, 100.0, "Strength of its light (default 1)."),"name":name("Object name."),"frame_start":frame_start()}), &["dragon"])).timeout(300),
        t("mountains_new", "Stand a scene in a far country of steep limestone mountains with trees on their ledges and mist between them, as in Chinese ink painting. The ground around the scene goes on without a seam, and the scene itself stays as it is and clear of mist. Can carry a lake on to the horizon.",
          obj(json!({"ground":name("The mesh the scene stands on; it is not changed."),"name":name("Default Mountains."),"seed":int(0, 1_000_000, "Same seed, same mountains."),
                     "count":int(1, 400, "Mountains (default 46)."),"height":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":5,"maximum":5000},"description":"[lowest, highest] in meters (default [90, 260])."},
                     "nearest":num(5.0, 100_000.0, "Distance of the nearest from the scene (default 210)."),"farthest":num(10.0, 100_000.0, "Default 1150."),
                     "detail":num(0.2, 3.0, "Default 1."),"mist":num(0.0, 10.0, "Amount (default 1, 0 none)."),"clear_distance":clear("How far one sees in the air, in meters (default 2600)."),
                     "plants":num(0.0, 1.0, "Bushes on the rock, per square meter."),"land_plants":num(0.0, 1.0, "Bushes on the land, per square meter."),
                     "clear_views":list(json!({"toward":xy("Direction."),"degrees":num(0.0, 180.0, "To each side.")}), &["toward","degrees"], 20, "Ways to look that no mountain may block."),
                     "clear_spots":list(json!({"at":xy("Place."),"radius":num(0.0, 5000.0, "Meters.")}), &["at","radius"], 50, "Places no mountain may stand on."),
                     "lake":obj(json!({"from_y":num(-10_000.0, 10_000.0, "The straight edge of the scene's own water, where this one goes on toward -Y."),"x":xy("[from, to] of that edge."),
                                       "level":num(-10_000.0, 10_000.0, "Height of the water."),"length":num(10.0, 20_000.0, "Meters (default 900)."),"width":num(10.0, 20_000.0, "Meters (default 420)."),
                                       "bend":num(-10_000.0, 10_000.0, "How far it turns to the side at its end."),"material":name("Water material to use.")}), &["from_y","x","level"])}), &["ground"])).timeout(1200),
        t("mountains_peak", "Add one great snow mountain far behind the others, a wide volcano like Fuji with a crater rim, snow down its gullies and forest at its foot.",
          obj(json!({"name":name("Default Snow Mountain."),"at":vec3("Foot of its middle, in meters."),"height":num(10.0, 100_000.0, "Default 1500."),"radius":num(10.0, 1_000_000.0, "Of its foot (default 1.75 x height)."),
                     "rim":num(1.0, 100_000.0, "Radius of the crater."),"clear_distance":clear("How far one sees it (default 9000)."),"mountains":group()}), &["at"])).timeout(600),
        t("mountains_cave", "Add a rock hill with a deep cave in it, glowing from inside: a home for something large to come out of. It stands on the land that mountains_new made.",
          obj(json!({"name":name("Default Cave."),"at":vec3("Middle of the opening."),"facing":xy("Direction the opening looks (default [0, -1])."),"opening":num(0.5, 1000.0, "Radius in meters (default 6.5)."),
                     "glow":num(0.0, 1000.0, "Light inside (default 1, 0 none)."),"plants":num(0.0, 1.0, "Bushes per square meter."),"mountains":group()}), &["at"])).timeout(600),
        t("water_spray", "Throw up water where things meet it: splashes with a crown of drops, the spray of something swimming fast, drips off what comes out. Each drop flies by gravity and air, and any frame can be shown on its own. dragon_act lists where the water is touched. For waves on the water itself use water_surface.",
          obj(json!({"name":name("Object name (default Spray)."),"water_level":num(-10_000.0, 10_000.0, "Height where drops end (default 0)."),"seed":int(0, 2_147_483_647, "Same seed, same drops."),"frame_start":frame_start(),
                     "splashes":list(json!({"t":at_time("Second."),"seconds":num(0.0, 600.0, "Goes on this long (default 0, one splash)."),"kind":{"type":"string","enum":["splash","drip"],"description":"Default splash."},
                                            "at":vec3("Place. Give at or object."),"object":name("Follow this object."),"bone":name("And this bone of it."),"offset":vec3("Added to it."),
                                            "hard":num(0.01, 50.0, "Strength: 1 throws drops about half a meter up."),"width":num(0.001, 200.0, "Radius in meters (default 0.5)."),
                                            "drops":int(1, 50_000, "Default from strength and time."),"drop_size":num(0.0005, 5.0, "Middle radius in meters at hard 1 (default 0.0075); a harder splash throws larger drops. The reply gives the real middle and largest."),
                                            "largest":num(0.0005, 5.0, "No drop has a larger radius, in meters (default for splashes: twice drop_size, a little more for a hard one); while it flies fast it is drawn up to 2.6 times as long. A drop that covers more than two pixels looks like a pebble."),
                                            "haze":num(0.0, 20.0, "Vapour that bursts up with a hard splash, then hangs, drifts and thins out (default 0; under a blue sky 1 is a pale blue-grey veil, 5 a light grey cloud that hides what is behind it). Needs at. Raises the volume bounces of the spray's scenes to 4, or Cycles would draw smoke. Moves with the spray. Made again, it keeps paint and other handwork by its place in this list."),"haze_seconds":num(0.2, 600.0, "Until it is gone (default 5); half is left after 60% of it."),"haze_light":num(0.0, 1000.0, "Own light of the vapour (default 0), which leaves the volume bounces alone and renders faster. About 0.5 makes it whiter in daylight; it would glow at night."),
                                            "carry":num(0.0, 1.0, "drip: share of the object's speed they keep (default 0.75)."),"only_below":num(0.0, 1000.0, "Only while it is less than this high above the water.")}), &["t"], 200, "What touches the water."),
                     "replace":yes("Make this spray again under the same name. Vapour keeps its name and paint; its motion is made anew.")}), &["splashes"])).timeout(600),
        t("plants_clear", "Remove the loose plants of one layer that stand under water or under another surface. Plants above it stay. With ground, the plants go wherever that ground lies under the surface, even if they hang in the air over a lake that was dug later; plants on the banks stay, and settle sets those down that hang over or under a bank that was reshaped. only_count says how many without changing anything. Ask first if an artist placed them.",
          obj(json!({"plants":name("Mesh of loose points that plants grow on."),"under":name("Surface above them, such as the water."),"ground":name("Ground they grew on, to go by its height instead of theirs."),"settle":yes("Set the plants that stay, but are more than 0.1 m off the ground, down on it. Needs ground."),"only_count":yes("Change nothing.")}), &["plants","under"])).timeout(300),
        t("sun_glow", "Put a sun one can look at into the sky, a bright disc with a soft glow, just where a sun lamp shines from. The sky, the lamp and the light in the scene stay as they are.",
          obj(json!({"light":name("The sun lamp."),"name":name("Object name (default Sun Glow)."),"size_deg":num(0.05, 40.0, "Radius of the disc as seen (default 1.1; the real sun is 0.27)."),
                     "glow_deg":num(0.1, 80.0, "Radius of the glow (default 16)."),"strength":num(0.0, 10_000.0, "Default 18."),"color":rgba("Default warm white."),
                     "distance":num(10.0, 1_000_000.0, "Meters (default 9000)."),"seen_from":vec3("Middle of where it is seen from."),
                     "from_t":at_time("Shown from this second (default always)."),"to_t":at_time("Until this second."),"frame_start":frame_start(),
                     "replace":yes("Make it again under the same name.")}), &["light"])).timeout(120),
        t("camera_shots", "Cut a film from several cameras in one call: each shot gets its own camera on a smooth path, standing still or riding along with something that moves, looking at one or more moving things, and the scene switches to it on time. Finish the movement first; call again with replace after changing it. Reports how fast each camera turns.",
          obj(json!({"shots":list(json!({"name":name("Camera name."),"from_t":num(0.0, 36_000.0, "Second it cuts in."),"to_t":num(0.0, 36_000.0, "Second it ends."),
                                         "lens":num(1.0, 1000.0, "Millimeters (default 35)."),"path":path("Where the camera is, or with ride its place beside the ridden thing. One point stands still."),
                                         "ride":obj(json!({"object":name("Object."),"bone":name("Bone."),"toward":name("A bone behind it: the camera then turns with the body, x to its left, -y ahead."),
                                                           "soft":num(0.0, 10.0, "Seconds of smoothing (default 0.5).")}), &["object"]),
                                         "look":list(json!({"t":at_time("Second it starts to turn there."),"take":take(),
                                                            "at":list(json!({"object":name("Object."),"bone":name("Bone."),"point":vec3("A fixed point instead."),"offset":vec3("Added."),
                                                                             "share":num(0.0, 1000.0, "Weight (default 1)."),"soft":num(0.0, 10.0, "Seconds of smoothing (default 0.4).")}), &[], 8, "Looks at the weighted middle of these.")}), &["at"], 40, "What it looks at, one after another."),
                                         "hold_from":num(0.0, 36_000.0, "Stop turning at this second."),
"black_from":num(0.0, 36_000.0, "Go black at this second, for an ending."),
                                         "shake":list(json!({"from_t":at_time("Second."),"to_t":at_time("Second it is strongest."),"size":num(0.0, 100.0, "Default 1.")}), &["from_t","to_t"], 10, "Growing shake. The camera trembles in its direction only, so near and far things move alike in the picture."),
                                         "nearest":num(0.0001, 100.0, "Clipping in meters (default 0.05)."),"farthest":num(1.0, 10_000_000.0, "Default 20000.")}), &["name","to_t","path","look"], 100, "In any order."),
                     "collection":name("Default Cameras."),"frame_start":frame_start(),"replace":yes("Change shots made here before.")}), &["shots"])).timeout(1200),
    ]
}
