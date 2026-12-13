//! Grease Pencil toolset: 2D drawing, layers, frame-by-frame animation,
//! stroke modifiers and line art. Rendering goes through `render` and
//! `render_sprites`, which handle Grease Pencil objects too.

use serde_json::{json, Value};

use crate::tools::{name, obj, unit, vec3, Tool};

fn color(desc: &str) -> Value {
    json!({"type":"array","minItems":3,"maxItems":4,"items":{"type":"number","minimum":0,"maximum":1},"description":desc})
}

fn vec2(desc: &str, lo: f64) -> Value {
    json!({"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":lo,"maximum":10000},"description":desc})
}

fn stroke() -> Value {
    json!({"type":"object","additionalProperties":false,"properties":{
        "shape":{"type":"string","enum":["line","rect","ellipse","polygon","arc"],"description":"line (default) uses points; the others are built from center and size."},
        "points":{"type":"array","minItems":2,"maxItems":2048,"description":"[x, y] on the drawing plane, or local [x, y, z].",
                  "items":{"type":"array","minItems":2,"maxItems":3,"items":{"type":"number","minimum":-10000,"maximum":10000}}},
        "center":vec2("Shape center on the plane.", -10000.0),
        "size":vec2("Shape width and height.", 0.0001),
        "sides":{"type":"integer","minimum":3,"maximum":256},
        "segments":{"type":"integer","minimum":2,"maximum":2047},
        "start_deg":{"type":"number","minimum":-3600,"maximum":3600},
        "end_deg":{"type":"number","minimum":-3600,"maximum":3600},
        "radius":{"type":"number","minimum":0.0005,"maximum":5,"description":"Line half-width in meters (default 0.02)."},
        "radii":{"type":"array","maxItems":2048,"items":{"type":"number","minimum":0.0005,"maximum":5},"description":"One radius per point, for tapered lines."},
        "opacity":unit("0..1"),
        "material":name("Material on this object (default the first)."),
        "cyclic":{"type":"boolean"},
        "fill":{"type":"boolean","description":"Fill the shape (default: when the material has a fill)."},
        "fill_color":color("Per-stroke fill tint, RGB(A) 0..1.")}})
}

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("grease_pencil", n, d, s);
    vec![
        t("gp_new", "Create a Grease Pencil drawing object with one layer and a line material. plane front draws on X/Z (seen by the default sprite camera), top on X/Y. Layers are unlit (flat 2D colors) unless lit is true.",
          obj(json!({"name":name("Unique object name."),"plane":{"type":"string","enum":["front","top"]},"layer":name("First layer (default Ink)."),
                     "color":color("Line color, linear RGB(A)."),"location":vec3("Meters."),"rotation_deg":vec3("Degrees."),"lit":{"type":"boolean"}}), &["name"])),
        t("gp_material", "Add or update a Grease Pencil material on a drawing: line color, and a fill color for closed shapes.",
          obj(json!({"object":name("Drawing object."),"material":name("Material name."),"color":color("Line color."),
                     "fill_color":color("Fill color; turns fill on."),"stroke":{"type":"boolean"},"fill":{"type":"boolean"}}), &["object","material"])),
        t("gp_layer", "Add or change a layer: opacity, blend mode, visibility, lighting, tint, offset and stacking order.",
          obj(json!({"object":name("Drawing object."),"layer":name("Layer name (created if missing)."),"opacity":unit("0..1"),
                     "blend_mode":{"type":"string","enum":["REGULAR","HARDLIGHT","ADD","SUBTRACT","MULTIPLY","DIVIDE"]},
                     "hide":{"type":"boolean"},"use_lights":{"type":"boolean"},"tint_color":color("Tint."),"tint_factor":unit("0..1"),
                     "offset":vec3("Layer offset in meters."),"order":{"type":"string","enum":["top","bottom"]}}), &["object","layer"])),
        t("gp_draw", "Draw up to 256 strokes in one call on a layer at a frame: polylines, rectangles, ellipses, polygons and arcs, with width, taper, opacity, material and fill. Draw on several frames for frame-by-frame animation.",
          obj(json!({"object":name("Drawing object."),"layer":name("Layer (default the first; created if missing)."),
                     "frame":{"type":"integer","minimum":-100000,"maximum":100000},"replace":{"type":"boolean","description":"Clear the frame first."},
                     "strokes":{"type":"array","minItems":1,"maxItems":256,"items":stroke()}}), &["object","strokes"])),
        t("gp_frames", "Copy, move, delete or clear a keyframe of a layer (copy a pose, then redraw part of it, for animation).",
          obj(json!({"object":name("Drawing object."),"layer":name("Layer."),"frame":{"type":"integer","minimum":-100000,"maximum":100000},
                     "action":{"type":"string","enum":["copy","move","delete","clear"]},"to":{"type":"integer","minimum":-100000,"maximum":100000}}), &["object","layer","frame","action"])),
        t("gp_modifier", "Add a stroke modifier: thickness, smooth, noise (hand-drawn wobble), build (draw-on animation), outline, dash, simplify, subdivide, tint, offset, array, mirror, or line_art (ink outlines of a 3D object or the whole scene).",
          obj(json!({"object":name("Drawing object."),"kind":{"type":"string","enum":["thickness","smooth","noise","build","outline","dash","simplify","subdivide","tint","offset","array","mirror","line_art"]},
                     "factor":{"type":"number","minimum":0,"maximum":100},"steps":{"type":"integer","minimum":1,"maximum":10},
                     "scale":{"type":"number","minimum":0,"maximum":100},"seed":{"type":"integer","minimum":0,"maximum":100000},
                     "mode":{"type":"string","enum":["SEQUENTIAL","CONCURRENT","ADDITIVE"]},"transition":{"type":"string","enum":["GROW","SHRINK","FADE"]},
                     "length":{"type":"number","minimum":1,"maximum":10000},"delay":{"type":"number","minimum":0,"maximum":10000},
                     "width":{"type":"integer","minimum":1,"maximum":1000},"subdivisions":{"type":"integer","minimum":0,"maximum":10},
                     "dash":{"type":"integer","minimum":1,"maximum":1000},"gap":{"type":"integer","minimum":0,"maximum":1000},
                     "levels":{"type":"integer","minimum":1,"maximum":5},"color":color("Tint color."),
                     "location":vec3("Offset meters."),"rotation_deg":vec3("Offset degrees."),"scale_xyz":vec3("Offset scale."),
                     "count":{"type":"integer","minimum":1,"maximum":256},"offset":vec3("Array relative offset."),
                     "axis":{"type":"string","enum":["x","y","z"]},"source":name("line_art: object to outline (default the whole scene)."),
                     "layer":name("line_art: target layer."),"radius":{"type":"number","minimum":0.0005,"maximum":1}}), &["object","kind"])),
        t("gp_info", "Layers, keyframes, stroke and point counts, materials and modifiers of a drawing.",
          obj(json!({"object":name("Drawing object.")}), &["object"])).read_only(),
    ]
}
