//! Sculpt toolset: dense remesh, brush strokes, procedural surface detail,
//! game low-poly copies and normal-map baking (high to low).

use serde_json::{json, Value};

use crate::tools::{name, obj, rel, unit, vec3, PathArg, Tool};

fn stroke() -> Value {
    json!({"type":"object","additionalProperties":false,"required":["path"],"properties":{
        "brush":{"type":"string","enum":["draw","clay","inflate","smooth","flatten","pinch","crease","grab"],
                 "description":"draw raises along the surface, clay builds up flat layers, inflate swells, smooth relaxes, flatten levels, pinch pulls together, crease cuts a sharp groove, grab moves by offset."},
        "path":{"type":"array","minItems":1,"maxItems":256,"description":"World points in meters; snapped to the surface unless snap is false.",
                "items":vec3("x, y, z")},
        "radius":{"type":"number","minimum":0.001,"maximum":100,"description":"Brush radius in meters (default 0.1)."},
        "strength":unit("0..1 (default 0.5)."),
        "falloff":{"type":"string","enum":["smooth","sphere","sharp","linear","constant"]},
        "invert":{"type":"boolean","description":"Dig instead of raise."},
        "spacing":{"type":"number","minimum":0.05,"maximum":2,"description":"Dab spacing as a fraction of radius (default 0.25)."},
        "offset":vec3("grab: how far to move, in meters.")}})
}

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("sculpt", n, d, s);
    vec![
        t("sculpt_prepare", "Make a mesh dense enough to sculpt: voxel remesh (even, watertight), subdivide, or quadriflow (clean quads). Capped at 2 million vertices.",
          obj(json!({"name":name("Mesh object."),"method":{"type":"string","enum":["voxel","subdivide","quadriflow"]},
                     "voxel_size":{"type":"number","minimum":0.001,"maximum":10,"description":"Meters (default 0.02). Smaller is denser."},
                     "levels":{"type":"integer","minimum":1,"maximum":6},"faces":{"type":"integer","minimum":100,"maximum":500000}}), &["name"])).timeout(900),
        t("sculpt_stroke", "Sculpt with up to 64 brush strokes in one call (draw, clay, inflate, smooth, flatten, pinch, crease, grab), with optional x/y/z symmetry. Works headless and live, the same way.",
          obj(json!({"name":name("Mesh object (run sculpt_prepare first)."),"strokes":{"type":"array","minItems":1,"maxItems":64,"items":stroke()},
                     "symmetry":{"type":"array","maxItems":3,"items":{"type":"string","enum":["x","y","z"]}},
                     "snap":{"type":"boolean","description":"Snap path points to the surface (default true)."}}), &["name","strokes"])).timeout(900),
        t("sculpt_detail", "Add procedural surface detail (clouds, voronoi, noise, marble, stucci, wood, distorted noise) as a displacement, applied by default.",
          obj(json!({"name":name("Mesh object."),"texture":{"type":"string","enum":["clouds","voronoi","noise","marble","stucci","wood","distorted_noise"]},
                     "strength":{"type":"number","minimum":-10,"maximum":10,"description":"Meters (default 0.05)."},
                     "scale":{"type":"number","minimum":0.001,"maximum":100},"apply":{"type":"boolean"}}), &["name"])).timeout(600),
        t("sculpt_lowpoly", "Make a game-ready low-poly copy of a sculpt at a triangle budget (modifiers baked in, source kept). Pair with bake_normals.",
          obj(json!({"name":name("Source mesh."),"into":name("New object name."),"triangles":{"type":"integer","minimum":12,"maximum":1000000}}), &["name","into"])).timeout(600),
        t("bake_normals", "Bake the high-poly sculpt's detail into a tangent-space normal map PNG for the low-poly mesh (Cycles, GPU when available), unwrapping it if it has no UVs, and wire the map into its material so export_model carries it.",
          obj(json!({"high":name("High-poly sculpt."),"low":name("Low-poly mesh, overlapping the high one."),"output":rel("PNG path."),
                     "size":{"type":"integer","enum":[64,128,256,512,1024,2048,4096]},
                     "cage_extrusion":{"type":"number","minimum":0,"maximum":10,"description":"Meters (default 0.02)."}}), &["high","low","output"]))
            .paths(&[PathArg { key: "output", exts: &[".png"], output: true }]).timeout(1800),
    ]
}
