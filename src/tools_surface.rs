//! Surface toolset: layered procedural materials, baking to engine textures,
//! tiling pictures, and painting a mesh with images from a diffusion model:
//! control views out, multi-view projection in, and a measured check. The
//! server never calls a model or the network.

use serde_json::{json, Value};

use crate::tools::{name, obj, rel, unit, vec3, PathArg, Tool};

const PICTURES: &[&str] = &[
    ".png", ".jpg", ".jpeg", ".webp", ".exr", ".tif", ".tiff", ".mp4", ".mov", ".mkv", ".webm",
    ".avi",
];
const IMAGES: &[&str] = &[".png", ".jpg", ".jpeg", ".webp", ".exr", ".tif", ".tiff"];

fn num(lo: f64, hi: f64, desc: &str) -> Value {
    json!({"type":"number","minimum":lo,"maximum":hi,"description":desc})
}

fn rgb(desc: &str) -> Value {
    json!({"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":1},"description":desc})
}

fn texture_size(desc: &str) -> Value {
    json!({"type":"integer","enum":[64,128,256,512,1024,2048,4096,8192],"description":desc})
}

fn mask() -> Value {
    json!({"type":"object","additionalProperties":false,
        "description":"Where the layer shows (not on the first layer).",
        "properties":{
            "by":{"type":"string","enum":["all","noise","edges","cavity","up","down","low","high","attribute","image"],
                  "description":"noise patches; edges = worn outside corners; cavity = dirt in corners; up/down = facing that way in the world (snow, dust); low/high = height on the object; attribute = colour attribute or vertex group; image = black and white UV image."},
            "amount":unit("0 shows nothing, 1 everything (default 0.5)."),
            "softness":num(0.001,1.0,"Width of the transition (default 0.08)."),
            "size":num(0.0,1000.0,"Patch size, wear width or corner reach in meters (default from the object's size)."),
            "breakup":unit("Ragged borders (default 0.4 for edges, cavity, up, down, low and high)."),
            "invert":{"type":"boolean"},"attribute":name("Colour attribute or vertex group."),"image":rel("Mask image."),
            "grow":{"type":"object","additionalProperties":false,"required":["frames"],
                    "description":"Animate amount: rust spreads, snow settles.",
                    "properties":{"frames":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":0,"maximum":1048574}},
                                  "from":unit("Start (default 0)."),"to":unit("End (default 1).")}}}})
}

fn layer() -> Value {
    json!({"type":"object","additionalProperties":false,
        "description":"A preset, a picture (image), or a pattern with your own numbers. Any key overrides the preset. Sizes are real meters.",
        "properties":{
            "preset":{"type":"string","enum":["plain","steel","brushed_metal","gold","copper","rust","paint","car_paint","plastic","rubber","ceramic","concrete","plaster","stone","marble","wood","brick","tiles","fabric","leather","skin","scales","sand","dirt","dust","moss","snow","ice","glass","lava"]},
            "pattern":{"type":"string","enum":["solid","noise","cells","cracks","marble","wood","brick","tiles","weave","brushed","speckle","ripples","image"]},
            "color":rgb("Linear RGB."),"color_b":rgb("Second colour of the pattern."),"joint":rgb("Mortar or grout colour."),
            "size":num(0.000001,1000.0,"Feature size in meters; for image, the size of one tile (with mapping uv, tiles per UV square = 1/size)."),
            "depth":num(0.0,10.0,"Relief in meters."),"micro":unit("Fine grain 30 times smaller than the pattern, for close-ups."),
            "roughness":unit("0..1"),"roughness_var":unit("How much the pattern changes roughness."),"metallic":unit("0..1"),
            "coat":unit("Clearcoat."),"sheen":unit("Fabric sheen."),"transmission":unit("Glass."),"subsurface":unit("Skin, wax, snow."),
            "emission":rgb("Glow colour."),"emission_strength":num(0.0,1000.0,"Glow strength."),
            "glow":{"type":"string","enum":["all","low","high"],"description":"Which part of the pattern glows; low = inside cracks."},
            "image":rel("Colour picture, repeated from all sides (or on the UV map)."),"height_image":rel("Height picture for image."),
            "roughness_image":rel("Roughness picture for image."),
            "mapping":{"type":"string","enum":["object","uv"]},
            "evolve":num(0.0,100.0,"Move the pattern through a fourth noise dimension, in units per second, so it churns without sliding. For noise, cells, cracks and speckle."),
            "thickness":num(0.0,10.0,"Raise the layer above those below, in meters (snow, moss)."),
            "opacity":unit("0..1"),"mask":mask()}})
}

pub fn tools() -> Vec<Tool> {
    let s = |n, d, sc| Tool::new("surface", n, d, sc);
    vec![
        s("surface_material", "Build a layered procedural material and assign it: up to 8 layers, bottom first, each a preset (steel, rust, wood, brick, skin, lava...), a picture or your own pattern, laid over the ones below by a mask (worn edges, dirty corners, facing up, noise, height, painted attribute). Real-world sizes, micro detail, animated growth and evolving patterns. No UV map needed. Reusing a material name replaces it everywhere. Bake it with surface_bake before export_model.",
          obj(json!({"objects":{"type":"array","minItems":1,"maxItems":64,"items":name("Mesh object.")},"material":name("Material name."),
                     "layers":{"type":"array","minItems":1,"maxItems":8,"items":layer()},
                     "scale":num(0.0001,10000.0,"Multiply every size and depth (default 1)."),"seed":{"type":"integer","minimum":0,"maximum":10000},
                     "slot":{"type":"integer","minimum":0,"maximum":255,"description":"Material slot (default 0)."},
                     "displacement":{"type":"boolean","description":"Move the real surface in Cycles instead of bump shading. Needs a dense or subdivided mesh."}}), &["objects","material","layers"])),
        s("show_picture", "Put a picture, numbered frames (shot_0001.png, shot_0002.png...) or a movie on a surface: a poster, a photo in a frame, a TV or phone screen that plays. Makes a new flat picture in the right shape, standing up and facing the front (-Y), or covers an object by its UV map. With replaces it swaps one picture of an object's material for another file and keeps the rest.",
          obj(json!({"path":rel("Picture, movie, or the first numbered frame."),"play":{"type":"boolean","description":"Play the numbered frames that follow. Movies always play."},
                     "object":name("Cover this mesh. Leave out for a new flat picture."),"replaces":name("Swap this picture of object's material, named as in list_objects, for path."),"slot":{"type":"integer","minimum":0,"maximum":255,"description":"Material slot of object, such as only the screen (default 0)."},
                     "name":name("Name of the new picture."),"width":num(0.001,10000.0,"Meters (default 1); the height follows the picture."),
                     "location":vec3("Center of the new picture, in meters."),"rotation_deg":vec3("Degrees (default [90,0,0], upright)."),
                     "glow":num(0.0,1000.0,"Light it gives off. 0 is paper lit by the scene; a screen is about 1. Default 0 for a still, 1 for frames and movies."),
                     "start":{"type":"integer","minimum":-100000,"maximum":1000000,"description":"Scene frame where it starts (default the first)."},
                     "frames":{"type":"integer","minimum":1,"maximum":100000,"description":"Stop after this many (default all)."},
                     "loop":{"type":"boolean","description":"Start again at the end. Otherwise it holds the last picture."}}), &["path"]))
            .paths(&[PathArg { key: "path", exts: PICTURES, output: false }]),
        s("missing_files", "Which files does this scene need and not find? Lists lost pictures (pink materials), movie clips, sounds, fonts, volumes, caches and linked files, what uses each, and where a file of the same name is in the workspace. With fix it points the scene to that file. It never chooses between two files of the same name.",
          obj(json!({"fix":{"type":"boolean","description":"Point the scene to the files found. Without it nothing is changed."},
                     "look_in":rel("Folder to look in. Default: the whole workspace.")}), &[]))
            .paths(&[PathArg { key: "look_in", exts: &[], output: false }]),
        s("surface_bake", "Bake any material that ends in one Principled BSDF into textures/<name>/: base_color, orm (occlusion, roughness, metallic in R, G, B), normal, and optionally emission, ao, height and alpha. apply swaps in a plain textured material that export_model can write to GLB. Plain glass and glowing parts keep their own material. from_object bakes a detailed mesh, with its materials, onto a simpler one. Overlapping UV maps are refused; unwrap makes a new map beside the old ones.",
          obj(json!({"object":name("Mesh to bake onto."),"from_object":name("Detailed mesh to bake from (same place)."),"name":name("Texture folder (default the object's name)."),
                     "size":texture_size("Texture size in pixels (default 1024)."),
                     "maps":{"type":"array","minItems":1,"maxItems":7,"uniqueItems":true,"items":{"type":"string","enum":["base_color","orm","normal","emission","ao","height","alpha"]},"description":"Default base_color, orm, normal. alpha goes into base_color's alpha channel."},
                     "uv":name("UV map (default the active one)."),"unwrap":{"type":"boolean","description":"Bake to a new packed UV map."},
                     "samples":{"type":"integer","minimum":1,"maximum":1024,"description":"Default 16."},"ao_samples":{"type":"integer","minimum":1,"maximum":4096,"description":"Default 64."},
                     "cage_extrusion":num(0.0,10.0,"from_object: how far outside to start looking, in meters."),
                     "max_ray_distance":num(0.0,100.0,"from_object: how far to look (0 = no limit)."),
                     "apply":{"type":"boolean","description":"Assign the baked material (default true)."}}), &["object"])).timeout(3600),
        s("surface_tile", "Turn one picture (a photo or an image-model swatch) into a seamless texture set in textures/<name>/: evens out the lighting, hides the seams without losing contrast, and guesses height, normal and roughness from brightness. Reports the seam before and after, and a ready layer for surface_material.",
          obj(json!({"image":rel("Picture."),"name":name("Texture folder."),"size":texture_size("Output size (default 1024)."),
                     "overlap":num(0.02,0.45,"Share of the picture used to hide each seam (default 0.2)."),"flatten_light":unit("Remove slow brightness changes (default 0.7)."),
                     "tile_m":num(0.0001,1000.0,"Real size of the picture in meters (default 1)."),"depth":num(0.0,100.0,"Relief in meters (default 1% of tile_m)."),
                     "roughness":unit("Average roughness (default 0.6).")}), &["image","name"]))
            .paths(&[PathArg { key: "image", exts: IMAGES, output: false }]),
        s("surface_views", "Render control pictures of one mesh from all round it into surface/<name>/, for a depth, normal or edge guided image model: one file per view plus one sheet per control with every view in a grid, so a model can paint all sides in one consistent picture. Replies with words for each side for the prompt. current shows the paint so far and missing marks what no picture has reached, for inpainting.",
          obj(json!({"object":name("Mesh object."),"name":name("Pack name (folder surface/<name>/)."),
                     "views":{"description":"box6 (four sides, top, bottom; default), ring4, ring6, ring8, full10, front, or your own [azimuth, elevation] pairs in degrees (azimuth 0 = front, -Y; 90 = +X side).",
                              "anyOf":[{"type":"string","enum":["box6","ring4","ring6","ring8","full10","front"]},
                                       {"type":"array","minItems":1,"maxItems":16,"items":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":-360,"maximum":360}}}]},
                     "size":{"type":"integer","minimum":128,"maximum":4096,"description":"Pixels per square view, a multiple of 8 (default 1024)."},
                     "controls":{"type":"array","minItems":1,"maxItems":7,"uniqueItems":true,"items":{"type":"string","enum":["depth","normal","edges","clay","mask","current","missing"]},"description":"Default depth, normal, edges, clay."},
                     "sheet":{"type":"boolean","description":"Also write the grid sheets (default true)."},"lens_mm":num(10.0,300.0,"Default 70."),
                     "margin":num(1.0,3.0,"Space around the object (default 1.08).")}), &["object","name"])).timeout(3600),
        s("surface_project", "Paint the mesh with finished pictures of a surface_views pack (single images by view number, or one sheet). Each texel takes the views that really see it, checked against depth; views are matched in exposure; broad colour blends softly while fine detail comes from the best view, so small misalignments do not ghost. Places no view saw get a smooth guess and are reported. mode fill only adds to what is still missing.",
          obj(json!({"pack":name("Pack from surface_views."),
                     "images":{"type":"array","minItems":1,"maxItems":16,"items":{"type":"object","additionalProperties":false,"required":["view","path"],
                               "properties":{"view":{"type":"integer","minimum":1,"maximum":16},"path":rel("Square picture of that view.")}}},
                     "sheet":rel("One picture with every view in the pack's grid."),
                     "size":texture_size("Texture size (default 2048)."),"uv":name("UV map (default the active one)."),"unwrap":{"type":"boolean","description":"Paint on a new packed UV map."},
                     "mode":{"type":"string","enum":["replace","fill"]},"sharpness":num(1.0,32.0,"Higher takes each place from one view; lower blends more (default 6)."),
                     "max_angle_deg":num(20.0,89.0,"Ignore views that see a surface flatter than this (default 78)."),
                     "edge_px":{"type":"integer","minimum":0,"maximum":64,"description":"Skip this many pixels beside outlines, where background can bleed in (default 3)."},
                     "color_match":unit("Even out exposure between views (default 1)."),
                     "keep_material":{"type":"boolean","description":"Only replace the base colour of the current material."},
                     "roughness":unit("New material (default 0.6)."),"metallic":unit("New material (default 0).")}), &["pack"]))
            .paths(&[PathArg { key: "sheet", exts: IMAGES, output: false }]).timeout(3600),
        s("surface_check", "Render the painted mesh from the pack's own cameras and compare with the pictures it was painted from: PSNR and structural similarity per view where that view looks at the surface well, with pass or fail. Low scores mean the pictures disagreed with each other. Writes check.json in the pack.",
          obj(json!({"pack":name("Pack that was projected."),"min_psnr":num(5.0,60.0,"Default 24 dB."),"min_ssim":unit("Default 0.8.")}), &["pack"])).timeout(1800),
    ]
}
