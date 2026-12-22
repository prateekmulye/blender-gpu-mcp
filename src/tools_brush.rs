//! Brushes toolset: Blender's own brushes along a path, shapes drawn over the
//! view, pictures and UDIM tiles to paint on, and UV brushes.

use serde_json::{json, Value};

use crate::tools::{name, obj, rel, unit, vec3, PathArg, Tool};

fn num(lo: f64, hi: f64, desc: &str) -> Value {
    json!({"type":"number","minimum":lo,"maximum":hi,"description":desc})
}

fn color(desc: &str) -> Value {
    json!({"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":1},"description":desc})
}

fn points(least: u32, desc: &str) -> Value {
    json!({"type":"array","minItems":least,"maxItems":512,"items":vec3("World point in meters."),"description":desc})
}

fn view() -> Value {
    json!({"anyOf":[{"type":"string","enum":["front","back","left","right","top","bottom"]},
                    {"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":-10000,"maximum":10000}}],
           "description":"Side you look from, or the direction you look in."})
}

fn symmetry() -> Value {
    json!({"type":"array","maxItems":3,"items":{"type":"string","enum":["x","y","z"]},"description":"Repeat mirrored across these axes."})
}

fn settings() -> Value {
    json!({"type":"object","description":"Any other brush setting by name (brush_info lists them)."})
}

fn texture(desc: &str, maps: &[&str]) -> Value {
    json!({"type":"object","additionalProperties":false,"description":desc,"properties":{
        "pattern":{"type":"string","enum":["image","clouds","voronoi","wood","marble","magic","stucci","noise"]},
        "image":name("Picture in the scene."),"mapping":{"type":"string","enum":maps},
        "scale":num(0.001, 1000.0, "Size."),"angle_deg":num(0.0, 360.0, "Turn."),"noise_scale":num(0.001, 100.0, "Pattern grain.")}})
}

fn stroke() -> Value {
    json!({"type":"object","additionalProperties":false,"required":["path"],"properties":{
        "path":points(1, "Where the brush goes. One point is one dab. Grab-type brushes take hold at the first point and pull to the last."),
        "pressure":{"anyOf":[{"type":"number","minimum":0,"maximum":1},{"type":"array","minItems":1,"maxItems":512,"items":{"type":"number","minimum":0,"maximum":1}}],
                    "description":"Pen pressure: one number, or one per path point."},
        "brush":name("Brush for this stroke."),"radius":num(0.0001, 1000.0, "Meters."),"strength":num(0.0, 10.0, "Brush strength."),
        "weight":unit("Weight to paint."),"color":color("Linear RGB."),"invert":{"type":"boolean","description":"Ctrl: dig instead of raise, erase the mask."},
        "settings":settings(),"clone_from":vec3("Clone brushes: the world point to copy from."),
        "texture":texture("Colour from a picture or pattern.", &["tiled","brush","random","stencil","3d"]),
        "mask_texture":texture("Brush shape from a picture or pattern (alpha).", &["tiled","brush","random","stencil"])}})
}

const MODES: &[&str] = &[
    "sculpt",
    "image",
    "vertex",
    "weight",
    "hair",
    "gp_draw",
    "gp_sculpt",
    "gp_vertex",
    "gp_weight",
];

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("brushes", n, d, s);
    vec![
        t("brush_stroke", "Stroke any of Blender's own brushes along world points: sculpt (clay strips, pose, cloth, snake hook, mask, face sets...), paint pictures, vertex colours and weights, comb, cut and grow hair, and draw, erase, sculpt and tint Grease Pencil. The path snaps to the surface. Says how much changed. Repeats give the same result, except cloth, snake hook and density brushes, which vary a little. brush_info lists the brushes.",
          obj(json!({"object":name("What to brush."),
                     "mode":{"type":"string","enum":MODES,"description":"image paints a picture (see paint_canvas), vertex colours, weight a vertex group. hair needs a hair (Curves) object."},
                     "brush":name("Brush name or type, for example Clay Strips."),
                     "strokes":{"type":"array","minItems":1,"maxItems":64,"items":stroke()},
                     "radius":num(0.0001, 1000.0, "Default for all strokes, meters (0.1)."),"strength":num(0.0, 10.0, "Default for all strokes."),
                     "weight":unit("Default for all strokes."),"color":color("Default for all strokes, linear RGB."),"settings":settings(),
                     "texture":texture("Default for all strokes.", &["tiled","brush","random","stencil","3d"]),
                     "mask_texture":texture("Default for all strokes.", &["tiled","brush","random","stencil"]),
                     "symmetry":symmetry(),"snap":{"type":"boolean","description":"Pull the path onto the surface (default true)."},
                     "view":view(),"onto":{"type":"array","maxItems":16,"items":name("Object name."),"description":"Objects the Scene Project brush presses onto."},
                     "image":name("image: picture to paint (default the material's)."),"stencil":name("image: picture that masks the paint; brush type mask paints the stencil."),
                     "invert_stencil":{"type":"boolean"},"group":name("weight, gp_weight: vertex group (created if missing)."),
                     "detail":num(0.1, 5000.0, "Density brush: dots per meter."),"layer":name("Grease Pencil layer."),
                     "seed":{"type":"integer","minimum":0,"maximum":2147483647}}), &["object","mode","strokes"])).timeout(900),
        t("brush_shape", "Draw a box, lasso, polygon or line over an object, as seen from view, and act on all it covers, straight through: mask, hide, face_set, trim (cut away), add or join (fill in a solid), flatten to a line, weight_gradient, or on Grease Pencil erase, trim_lines, carve_lines and texture_gradient.",
          obj(json!({"object":name("Mesh or Grease Pencil drawing."),
                     "action":{"type":"string","enum":["mask","unmask","mask_invert","hide","hide_outside","show","face_set","trim","add","join","flatten","weight_gradient","erase","trim_lines","carve_lines","texture_gradient"]},
                     "shape":{"type":"string","enum":["box","lasso","polygon","line"]},
                     "points":points(2, "World points: 2 opposite corners of a box, 2 ends of a line, or the outline."),
                     "view":view(),"side":vec3("line: a point on the side to act on."),"within_ends":{"type":"boolean","description":"line: stop at its ends."},
                     "front_only":{"type":"boolean","description":"Only what faces you."},"value":unit("mask: strength."),
                     "solver":{"type":"string","enum":["exact","manifold","float"]},"symmetry":symmetry(),"group":name("weight_gradient: vertex group."),
                     "radial":{"type":"boolean","description":"weight_gradient: outward from the first point."},
                     "from_weight":unit("Default 1."),"to_weight":unit("Default 0.")}), &["object","action","points"])),
        t("sculpt_filter", "Change the vertex colours of the whole unmasked mesh at once (fill, hue, saturation, contrast, smooth...), or mask everything of one colour.",
          obj(json!({"object":name("Mesh with vertex colours."),"filter":{"type":"string","enum":["color","mask_by_color"]},
                     "type":{"type":"string","enum":["fill","hue","saturation","value","brightness","contrast","smooth","red","green","blue"]},
                     "strength":num(-10.0, 10.0, "Default 1."),"steps":{"type":"integer","minimum":1,"maximum":100},"color":color("fill: linear RGB."),
                     "at":vec3("mask_by_color: a world point on the colour."),"view":view(),"threshold":unit("mask_by_color: how close a colour must be (0.35)."),
                     "contiguous":{"type":"boolean","description":"mask_by_color: only the connected patch."},"invert":{"type":"boolean"},
                     "keep_mask":{"type":"boolean","description":"Add to the mask that is there."}}), &["object","filter"])),
        t("paint_canvas", "Make a picture to paint on. new: a picture wired into the object's material (and a UV map if it has none). layer: a see-through layer over it with opacity and blend. picture: a loose picture, for stencils and brush textures. save: write it to PNG or EXR, one file per UDIM tile.",
          obj(json!({"action":{"type":"string","enum":["new","layer","picture","save"]},"image":name("Picture name."),"object":name("Mesh to paint."),
                     "channel":{"type":"string","enum":["color","roughness","metallic","alpha","emission"]},
                     "width":{"type":"integer","minimum":16,"maximum":16384},"height":{"type":"integer","minimum":16,"maximum":16384},
                     "color":color("Starting colour, linear RGB."),"float":{"type":"boolean","description":"32-bit, for HDR."},
                     "tiles":{"anyOf":[{"type":"integer","minimum":1,"maximum":100},{"type":"string","enum":["auto"]}],"description":"UDIM tiles from 1001 on; auto takes those the UVs use."},
                     "opacity":unit("layer."),"blend":{"type":"string","enum":["mix","multiply","add","overlay","screen","darken","lighten","soft_light","difference","color"]},
                     "output":rel("save: .png or .exr path.")}), &["image"]))
            .paths(&[PathArg { key: "output", exts: &[".png", ".exr"], output: true }]),
        t("udim_layout", "Spread meshes' UV islands over several UDIM tiles and pack each tile, for more texture detail than one picture holds. Shares by surface area, material or object.",
          obj(json!({"objects":{"type":"array","minItems":1,"maxItems":64,"items":name("Mesh with a UV map.")},"tiles":{"type":"integer","minimum":1,"maximum":100},
                     "by":{"type":"string","enum":["area","material","object"]},"margin":num(0.0, 0.2, "Gap between islands (0.005)."),"rotate":{"type":"boolean"}}), &["objects"])),
        t("uv_brush", "Push UVs around by hand along [u, v] points: grab, pinch, relax (even out inside an island) or rip (tear along the path).",
          obj(json!({"object":name("Mesh with a UV map."),"brush":{"type":"string","enum":["grab","pinch","relax","rip"]},
                     "path":{"type":"array","minItems":1,"maxItems":512,"items":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":-100,"maximum":100}}},
                     "radius":num(0.0001, 10.0, "In UV units (0.1)."),"strength":unit("0..1"),"invert":{"type":"boolean","description":"pinch: spread instead."},
                     "gap":num(0.0001, 1.0, "rip: width of the tear.")}), &["object","brush","path"])),
        t("brush_info", "List Blender's brushes by mode, or one brush's settings with their ranges and choices.",
          obj(json!({"mode":{"type":"string","enum":MODES},"brush":name("Brush to look into."),"find":name("Only settings with this word.")}), &[])).read_only(),
    ]
}
