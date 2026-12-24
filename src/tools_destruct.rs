//! Destruct toolset: break solids into pieces, bond them, crumble, hit and
//! blast them, simulate to keys, and debris and dust driven by the impacts.

use serde_json::{json, Value};

use crate::tools::{name, obj, unit, vec3, Tool};

fn num(lo: f64, hi: f64, desc: &str) -> Value {
    json!({"type":"number","minimum":lo,"maximum":hi,"description":desc})
}
fn int(lo: i64, hi: i64, desc: &str) -> Value {
    json!({"type":"integer","minimum":lo,"maximum":hi,"description":desc})
}
fn flag(desc: &str) -> Value {
    json!({"type":"boolean","description":desc})
}
fn rgb(desc: &str) -> Value {
    json!({"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":1},"description":desc})
}
fn seed() -> Value {
    int(0, 2_147_483_647, "Another number gives another variation.")
}
fn group() -> Value {
    name("Fracture group (the collection fracture made).")
}

pub fn tools() -> Vec<Tool> {
    let d = |n, about, s| Tool::new("destruct", n, about, s);
    vec![
        d("fracture", "Break a closed solid into real pieces that fit back together exactly: chunks, impact (small near the hit), glass (radial and ring cracks), splinters (along a grain) or bricks (running bond). Pieces are rigid bodies weighed by volume, in a new group; the original is hidden. refine_at breaks the pieces near a point further. remove deletes the group and brings the original back.",
          obj(json!({"object":name("Mesh to break."),"group":name("Group name (default: '<object> pieces')."),
                     "pattern":{"type":"string","enum":["chunks","impact","glass","splinters","bricks"]},
                     "pieces":int(2, 2000, "How many (default 60). With refine_at: per piece (default 6). Bricks use brick_size instead."),
                     "at":{"type":"array","minItems":1,"maxItems":16,"items":vec3("Point."),"description":"World points that get hit (impact, glass)."},
                     "focus":num(0.001, 1000.0, "impact: size in meters of the finely broken zone."),
                     "roughness":unit("Rough break surfaces. 0 is flat (default for glass and bricks), 0.4 suits concrete."),
                     "material":{"type":"string","enum":["concrete","brick","plaster","stone","glass","wood","ice","dirt"],"description":"Sets density, friction and the default bond strength."},
                     "density":num(0.1, 30000.0, "kg per cubic meter."),
                     "grain":{"type":"string","enum":["x","y","z"],"description":"splinters: world axis they run along."},
                     "grain_ratio":num(1.0, 50.0, "splinters: length against width."),
                     "brick_size":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":0.005,"maximum":100},"description":"[length, height] in meters (default 0.22, 0.075)."},
                     "inner_color":rgb("Color of the broken faces."),"inner_material":name("Existing material for the broken faces (default: the object's own)."),
                     "thickness":num(0.0001, 100.0, "Give an open sheet this thickness first."),
                     "refine_at":vec3("Break the group's pieces near this point further."),"refine_radius":num(0.0001, 1000.0, "Default 0.5 m."),
                     "seed":seed(),"replace":flag("Throw away the group of this name and break again."),"remove":flag("Delete the group, show the original.")}), &[]))
            .timeout(1800),
        d("fracture_bond", "Glue touching pieces with breakable bonds. Each bond's strength is its measured contact area times strength_kpa, so it holds a real load and snaps above it at any frame rate. anchor fixes a side in place. clusters makes it break into clumps first.",
          obj(json!({"group":group(),"strength_kpa":num(0.001, 10_000_000.0, "Default from the material (concrete 600, brick 150, glass 1500). Lower breaks more."),
                     "vary":num(0.0, 0.95, "Random weak and strong spots (default 0.2)."),
                     "anchor":{"type":"array","minItems":1,"maxItems":6,"items":{"type":"string","enum":["x","-x","y","-y","z","-z"]},"description":"Sides that stay put: [\"-z\"] stands on its base."},
                     "anchor_depth":num(0.0, 1000.0, "How far in from the side, meters (default 0.01)."),
                     "clusters":int(0, 500, "Number of clumps."),"cluster_strength":num(1.0, 1000.0, "How much stronger bonds inside a clump are (default 6)."),
                     "asleep":flag("Rest until something touches it (default true with an anchor). false lets it sag or fall by itself."),
                     "gap":num(0.0, 1.0, "Bridge gaps up to this many meters (mortar)."),"seed":seed(),"remove":flag("Take the bonds off.")}), &["group"]))
            .timeout(1200),
        d("crumble", "Let a group fall apart in a travelling front instead of at once: pieces stay in place until the front reaches them. Spreads from a point (at) or along a direction, at a speed in m/s. Called again before the bake, it keeps what you leave out.",
          obj(json!({"group":group(),"at":vec3("Point it spreads from."),"direction":vec3("Way the front travels: [0,0,-1] is top down."),
                     "frame":int(1, 1_048_574, "First piece lets go."),"speed":num(0.001, 1000.0, "Front speed, m/s (default 1)."),
                     "ragged":unit("Unevenness of the front (default 0.3)."),"share":num(0.01, 1.0, "Share of pieces that crumble; the rest stays standing."),
                     "keep_bonds":flag("Keep bonds, so chunks hang on until they tear."),"seed":seed()}), &["group"])),
        d("strike", "Hit something. projectile: a new ball or an existing mesh flies from a point, meets `at` on the given frame at a set speed, and then obeys physics. blast: throws a group's pieces away from a point, fastest at the center.",
          obj(json!({"kind":{"type":"string","enum":["projectile","blast"]},"at":vec3("Point of impact, or center of the blast."),"frame":int(1, 1_048_574, "Frame of the hit."),
                     "speed":num(0.01, 1000.0, "m/s (projectile 15, blast 8)."),"radius":num(0.001, 10000.0, "Ball radius (0.25), or reach of the blast (2)."),
                     "from":vec3("projectile: where it comes from."),"object":name("projectile: throw this mesh."),"name":name("projectile: name of the new ball."),
                     "mass":num(0.001, 10_000_000.0, "projectile: kg (a new ball is steel)."),
                     "group":group(),"spin_deg":num(0.0, 5000.0, "blast: tumbling, degrees per second."),"lift":num(0.0, 5.0, "blast: extra upward push (default 0.2)."),"seed":seed()}), &["at"])),
        d("destruct_bake", "Simulate every fracture group and record it: what moved, when, how many bonds tore, the strongest hits. Writes plain location and rotation keys (renders anywhere, exports to engines) and removes the physics; keys false only tries it out. The unbroken original stands in until the first motion.",
          obj(json!({"frames":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":0,"maximum":1048574},"description":"[start, end], at most 2000 frames."},
                     "keys":flag("false: simulate and report only, so you can tune and run again."),"substeps":int(1, 1000, "Physics steps per frame (20). Raise for fast or tiny things."),
                     "solver_iterations":int(1, 1000, "Default 30. Raise if a tall bonded structure sags."),
                     "min_hit_speed":num(0.05, 100.0, "Smallest speed change (m/s) recorded as a hit."),"swap_original":flag("Show the unbroken original until it breaks (default true).")}), &[]))
            .timeout(7200),
        d("impact_debris", "Chips and dust exactly where and when destruct_bake recorded hits and torn bonds, more from stronger ones. Chips fly, bounce and come to rest on the floor; dust is a volume that swells and thins. No cache: any frame can be rendered on its own. Run again with the same name to replace it.",
          obj(json!({"group":group(),"name":name("Collection name."),"chips":int(0, 20000, "Default 1500."),"chip_size":num(0.0005, 10.0, "Largest chip, meters."),
                     "spray":num(0.0, 5.0, "Chip speed against impact speed (default 0.6)."),"dust":int(0, 2000, "Puffs (default 120, 0 for none)."),
                     "dust_size":num(0.005, 100.0, "Puff size, meters."),"dust_density":num(0.0, 1000.0, "Default 15. Lower for a faint haze."),
                     "dust_seconds":num(0.1, 120.0, "How long dust hangs (default 2.5)."),"dust_color":rgb("Dust color. Keep it bright: dark values look like smoke."),"dust_detail":int(16, 400, "Voxels across the cloud (default 96)."),
                     "wind":vec3("Drift, m/s."),"min_speed":num(0.0, 1000.0, "Ignore hits slower than this (default 1)."),
                     "colliders":{"type":"array","minItems":1,"maxItems":64,"items":name("Mesh.")
                         ,"description":"What chips bounce off, as it stands now (default: the passive bodies of the bake)."},
                     "seed":seed(),"remove":flag("Delete this debris.")}), &["group"]))
            .timeout(900),
        d("destruct_info", "Fracture groups with piece count and sizes, mass, bonds and their strength in newtons, keyed frames and recorded events; debris collections.",
          obj(json!({}), &[])).read_only(),
    ]
}
