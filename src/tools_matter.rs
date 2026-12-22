//! Matter toolset: what things are made of and how that makes them move. One
//! set of forces for the whole scene, one solver for solids, cloth, soft
//! bodies, strands, plants and grains, and a gyroscope that measures motion.

use serde_json::{json, Value};

use crate::tools::{name, obj, vec3, Tool};

/// The rows of addon/gpu_mcp_bridge/matter_table.py (tests/matter.py keeps the two equal).
const MATERIALS: &[&str] = &[
    "steel",
    "aluminium",
    "copper",
    "gold",
    "lead",
    "glass",
    "ceramic",
    "stone",
    "marble",
    "concrete",
    "brick",
    "ice",
    "plastic",
    "rubber",
    "foam",
    "balloon",
    "wood",
    "cork",
    "bone",
    "fruit",
    "dry_leaf",
    "feather",
    "muscle",
    "flesh",
    "fat",
    "jelly",
    "soft_rubber",
    "sponge",
    "silk",
    "cotton",
    "wool",
    "denim",
    "leather",
    "paper",
    "rubber_sheet",
    "plastic_film",
    "hair",
    "rope",
    "wire",
    "cable",
    "grass",
    "stem",
    "tree",
    "sand",
    "gravel",
    "soil",
    "snow",
    "grain",
];

fn num(lo: f64, hi: f64, desc: &str) -> Value {
    json!({"type":"number","minimum":lo,"maximum":hi,"description":desc})
}

fn int(lo: i64, hi: i64, desc: &str) -> Value {
    json!({"type":"integer","minimum":lo,"maximum":hi,"description":desc})
}

fn frames(desc: &str) -> Value {
    json!({"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":0,"maximum":1048574},"description":desc})
}

pub fn tools() -> Vec<Tool> {
    let m = |n, d, sc| Tool::new("matter", n, d, sc);
    vec![
        m("forces", "Set the forces the whole scene shares: gravity (a planet, a direction, or changing over time), air, wind with gusts, a spinning room or station (outward pull and curved throws), and still water at a level. matter_bake feels all of it; Blender's own gravity and a wind field are set to match, so rigid bodies, particles and smoke agree. Only what you give changes.",
          obj(json!({"place":{"type":"string","enum":["earth","moon","mars","venus","titan","jupiter","orbit","vacuum"],"description":"Real gravity and air density of that place. orbit = weightless with air."},
                     "gravity":vec3("m/s2, for example [0,0,-9.80665]."),
                     "gravity_keys":{"type":"array","minItems":1,"maxItems":64,"items":{"type":"object","additionalProperties":false,"required":["frame","gravity"],
                                     "properties":{"frame":int(0,1048574,"Frame."),"gravity":vec3("m/s2.")}},"description":"Gravity that changes, straight lines between keys."},
                     "air":num(0.0,100.0,"Air density, kg/m3 (1.204 at sea level, 0 = vacuum)."),
                     "wind":vec3("Where the wind blows to, m/s. 3 stirs leaves, 8 moves branches, 20 is a gale."),
                     "gust":num(0.0,1.0,"Gust strength as a share of the wind (0.15 open sea, 0.4 between houses)."),
                     "gust_size":num(0.05,1000.0,"Size of the gusts in meters (default 5)."),"seed":int(0,2147483647,"Another seed, other gusts."),
                     "spin_rpm":vec3("Turns per minute of the room everything is in, about x, y, z. The reply says at which radius it feels like 1 g."),
                     "spin_at":vec3("A point on that axis."),
                     "water_level":{"type":["number","null"],"minimum":-10000,"maximum":10000,"description":"Height of still water; solids float or sink. null = none. A water surface made by the fluids toolset is found by itself."},
                     "water_density":num(1.0,20000.0,"kg/m3 (default 998; sea water 1025, mercury 13534)."),
                     "clear":{"type":"boolean","description":"Back to plain Earth gravity and still air."}}), &[])),
        m("matter", "Say what objects are made of. The material brings real density, stiffness, friction, bounce, inner damping and a matching look, and decides how it moves: solid (metal, stone, wood), soft all through (flesh, jelly), sheet (cloth, paper, leather), strand (hair, rope, wire), plant (grass, trees), grains (the mesh is filled with sand, gravel, snow), or still (floors, walls, or anything animated that others should touch). Set it on everything that moves or gets touched, then run matter_bake. Work in real meters.",
          obj(json!({"objects":{"type":"array","minItems":1,"maxItems":256,"items":name("Mesh object.")},
                     "material":{"type":"string","enum":MATERIALS},
                     "behaves":{"type":"string","enum":["solid","soft","sheet","strand","plant","grains","still"],"description":"Default: what the material usually does."},
                     "velocity":vec3("Starting speed, m/s."),"spin_dps":vec3("Starting spin about world x, y, z, degrees per second."),
                     "release":int(0,1048574,"Solids: follow the object's own keys until this frame, then let go with the speed it has. For throws and drops from a hand."),
                     "pivot":vec3("Solids: world point it swings from, like a hinge pin or a hook."),"pivot_to":name("What the pivot is fixed to (default the world)."),
                     "hold":{"type":"string","minLength":1,"maxLength":63,"description":"Sheets, soft things, strands: what stays fixed. top, bottom, x, -x, y, -y, a vertex group, root or both_ends (strands), or none. Default none; root for strands; top when on is given."},
                     "hold_depth":num(0.0001,1.0,"Share of the object's size counted as that side (default 0.03)."),
                     "on":name("Object the held part is fixed to and moves with: hair on a head, a flag on a pole, a cape on shoulders."),
                     "density":num(0.1,30000.0,"kg/m3."),"friction":num(0.0,2.0,"0 ice-smooth, 0.5 wood, 1 rubber. Two surfaces meet in between."),
                     "bounce":num(0.0,1.0,"Share of the speed kept in a hit."),"rolling":num(0.0,1.0,"Rolling resistance (0.001 steel ball, 0.15 sand)."),
                     "stiffness":num(0.001,1000.0,"Times the material's own stiffness (default 1)."),"damping":num(0.0,1000.0,"How fast inner wobble dies, 1/s."),
                     "thickness":num(0.00001,10.0,"Meters: thickness of a sheet or leaf, diameter of a strand, shell of an open solid."),
                     "grain_size":num(0.0002,10.0,"Diameter of one grain in meters. At most 5000 grains, so small heaps for fine sand."),
                     "grain_shape":name("Mesh to draw for each grain (default a rounded or rough pebble)."),
                     "leaves":{"type":"boolean","description":"Plants: small loose parts ride on the trunk or branch they touch (default true)."},
                     "detail":int(3,24,"Pieces per strand (default 10) or cells across a soft body (default 8)."),"seed":int(0,2147483647,"For grains."),
                     "look":{"type":"boolean","description":"true gives it the material's look, false never does. Default: only if it has no material yet."},
                     "remove":{"type":"boolean","description":"Take matter off these objects and undo their bake."}}), &["objects","material"])),
        m("matter_bake", "Simulate every object with matter together under the scene's forces and write plain keys: solids get location and rotation keys, sheets, soft things, strands and plants get shape keys, grains become points with a pebble on each. The same scene gives the same motion every time (see fingerprint). Starts from the objects' own places; baking again starts over. Reports mass, first hit, top speed, whether each came to rest, and warnings to fix. Try keys false on a short range first.",
          obj(json!({"frames":frames("[first, last], at most 1000 apart (default the scene's range)."),
                     "quality":num(0.25,4.0,"Steps per second relative to 480 (default 1). Raise it for fast or very stiff things."),
                     "keys":{"type":"boolean","description":"false only measures and writes no keys. An earlier bake is taken off first either way."},
                     "max_seconds":num(5.0,3400.0,"Give up after this long without writing keys (default 1500)."),
                     "clear":{"type":"boolean","description":"Remove every bake and put things back where they started."}}), &[])).timeout(3600),
        m("gyroscope", "Measure how any animated object or bone moves, like an instrument strapped to it: g-force felt (most, least, average), spin, how far the felt down is from its own down, and whether a jump or fall follows gravity, with the frame count that would. make adds an empty that rides along: level always stays upright (a camera gimbal, a ship's lamp), felt points along the felt gravity (how a drink, a hanging lamp or a leaning body should tilt).",
          obj(json!({"object":name("Object to measure."),"bone":name("Bone of an armature."),"frames":frames("[first, last] (default the scene's range)."),
                     "airborne":frames("Frames of a jump or fall to check. Default: the longest free fall it finds."),
                     "make":{"type":"string","enum":["nothing","level","felt"]}}), &["object"])),
        m("matter_info", "What has matter in this scene, the forces in play, the list of materials (library true) or every number of one material.",
          obj(json!({"library":{"type":"boolean"},"material":{"type":"string","enum":MATERIALS}}), &[])).read_only(),
    ]
}
