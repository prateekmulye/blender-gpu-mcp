//! Interchange toolset: files other studios can open. USD and Alembic in and
//! out, shot files that reference assets, a measured check of a file against the
//! scene, view layers and light groups to multilayer EXR, color management
//! (OpenColorIO, ACES, LUTs, CDL) and checked delivery folders.

use serde_json::{json, Value};

use crate::tools::{name, obj, rel, vec3, PathArg, Tool};

const USD: &[&str] = &[".usd", ".usda", ".usdc", ".usdz"];
const USD_TEXT: &[&str] = &[".usda", ".usd"];
const ABC: &[&str] = &[".abc"];
const EXCHANGE: &[&str] = &[".usd", ".usda", ".usdc", ".usdz", ".abc"];
const IMAGE: &[&str] = &[".exr", ".tif", ".tiff", ".png", ".jpg", ".jpeg", ".dpx"];
const IMAGE_IN: &[&str] = &[
    ".exr", ".tif", ".tiff", ".png", ".jpg", ".jpeg", ".dpx", ".hdr",
];
const LUT: &[&str] = &[".cube", ".3dl", ".csp", ".spi1d", ".spi3d", ".clf"];

fn list(item: Value, max: usize, desc: &str) -> Value {
    json!({"type":"array","minItems":1,"maxItems":max,"items":item,"description":desc})
}

fn frames() -> Value {
    json!({"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":0,"maximum":1048574},"description":"[first, last]. Default: the scene's range."})
}

fn prim(desc: &str) -> Value {
    json!({"type":"string","minLength":2,"maxLength":512,"description":desc})
}

fn space(desc: &str) -> Value {
    json!({"type":"string","minLength":1,"maxLength":96,"description":desc})
}

fn units() -> Value {
    json!({"type":"string","enum":["meters","centimeters","millimeters"],"description":"Scene unit written in the file."})
}

fn up() -> Value {
    json!({"type":"string","enum":["Y","Z"],"description":"Up axis written in the file. Y suits Maya, Houdini and Nuke (default), Z suits Unreal, 3ds Max and Blender."})
}

fn cdl() -> Value {
    let three = |lo: f64, hi: f64| json!({"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":lo,"maximum":hi}});
    let mut v = obj(
        json!({"slope":three(0.0,16.0),"offset":three(-4.0,4.0),"power":three(0.05,16.0),"saturation":{"type":"number","minimum":0,"maximum":4}}),
        &[],
    );
    v["description"] = json!("ASC CDL numbers: slope, offset, power (RGB) and saturation.");
    v
}

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("interchange", n, d, s);
    vec![
        t("usd_export", "Export the scene, or named objects, to USD (.usda text, .usdc binary, .usdz single file) with the up axis and units the other studio uses. Meshes, skeletons, shape keys, cameras, lights, materials and textures. The file is reopened with OpenUSD and validated before it replaces an old one; anything that did not make it in is named.",
          obj(json!({"output":rel("USD file."),"objects":list(name("Object name."),1000,"Only these (default: everything visible)."),"up":up(),"units":units(),
                     "animation":{"type":"boolean","description":"Write every frame (default false: the current frame)."},"frames":frames(),
                     "materials":{"type":"string","enum":["preview","materialx","none"],"description":"preview: UsdPreviewSurface (default). materialx adds a MaterialX network."},
                     "subdivision":{"type":"string","enum":["best_match","tessellate","ignore"],"description":"best_match (default) keeps a subdivision surface live, tessellate bakes it."},
                     "lights":{"type":"boolean","description":"Lights and world (default true)."},"cameras":{"type":"boolean"},"triangulate":{"type":"boolean"},
                     "instancing":{"type":"boolean","description":"Write linked duplicates and scatters as instances."},"custom_properties":{"type":"boolean"},
                     "overwrite":{"type":"boolean","description":"Replace textures of the same name that differ (default false: refuse)."}}), &["output"]))
            .paths(&[PathArg { key: "output", exts: USD, output: true }]).timeout(3600),
        t("usd_import", "Import a USD file, or only some prims of it, into its own collection, converted to meters and Z up. Pick variants on the way in. The timeline is left alone unless set_timeline. Files that link outside the workspace are refused.",
          obj(json!({"path":rel("USD file."),"collection":name("New collection for the objects (default: the file name)."),
                     "prims":list(prim("Prim path, e.g. /root/House."),64,"Only these prims and what is under them."),
                     "variants":list(obj(json!({"prim":prim("Prim that has the variant set."),"set":name("Variant set."),"choice":name("Variant.")}), &["prim","set","choice"]),64,"Variants to pick."),
                     "scale":{"type":"number","minimum":0.0001,"maximum":10000},"materials":{"type":"boolean"},"cameras":{"type":"boolean"},"lights":{"type":"boolean"},
                     "world":{"type":"boolean","description":"Also take the dome light as the world (default false)."},
                     "set_timeline":{"type":"boolean","description":"Take the frame range and fps from the file."}}), &["path"]))
            .paths(&[PathArg { key: "path", exts: USD, output: false }]).timeout(1800),
        t("usd_info", "Look inside a USD file without importing it: up axis, units, fps, frame range, prims, variants, every file it links to, missing files, and problems found by OpenUSD's own validators.",
          obj(json!({"path":rel("USD file."),"under":prim("List prims under this path."),"limit":{"type":"integer","minimum":1,"maximum":500,"description":"Most prims to list (default 60)."}}), &["path"]))
            .paths(&[PathArg { key: "path", exts: USD, output: false }]).timeout(600).read_only(),
        t("usd_compose", "Write a small USD file that puts other files together without copying them: reference or instance assets at positions, stack layers (strongest first), or give an asset a set of variants. Assets in other units or with another up axis are corrected and listed under converted. Links are relative, so the folder can move.",
          obj(json!({"output":rel("Shot or asset file (.usda is readable text)."),"up":up(),"units":units(),"fps":{"type":"number","minimum":1,"maximum":240},"frames":frames(),
                     "sublayers":{"type":"array","minItems":1,"maxItems":64,"items":rel("USD file."),"description":"Layers, strongest first. Up axis, units and timing default to theirs."},
                     "references":list(obj(json!({"prim":prim("Where it goes, e.g. /shot/set/house_01."),"path":rel("Asset file."),"location":vec3("In the file's units and axes."),"rotation_deg":vec3("Degrees, XYZ."),
                         "scale":vec3("Factors."),"instance":{"type":"boolean","description":"Share one copy in memory (many repeats)."},"payload":{"type":"boolean","description":"Load on demand."},
                         "variants":{"type":"object","maxProperties":16,"additionalProperties":name("Variant."),"description":"Variant set to choice, e.g. {\"look\":\"rusty\"}."}}), &["prim","path"]),1000,"Assets to place."),
                     "variants":list(obj(json!({"prim":prim("Asset root, e.g. /Chair."),"set":name("Variant set, e.g. look."),"default":name("Variant shown first."),
                         "options":list(obj(json!({"name":name("Variant."),"path":rel("USD file for it.")}), &["name","path"]),64,"Variants.")}), &["prim","set","options"]),16,"Variant sets to make.")}), &["output"]))
            .paths(&[PathArg { key: "output", exts: USD_TEXT, output: true }]).timeout(600),
        t("alembic_export", "Export baked geometry and cameras to Alembic (.abc), Y up: every frame of simulations, rigs and deformations as plain moving points. No materials or lights. samples_per_frame above 1 keeps curved motion for motion blur.",
          obj(json!({"output":rel(".abc file."),"objects":list(name("Object name."),1000,"Only these (default: everything visible)."),"frames":frames(),
                     "samples_per_frame":{"type":"integer","minimum":1,"maximum":32},"scale":{"type":"number","minimum":0.0001,"maximum":10000,"description":"100 writes centimeters."},
                     "uvs":{"type":"boolean"},"normals":{"type":"boolean"},"colors":{"type":"boolean","description":"Color attributes (default true)."},"face_sets":{"type":"boolean","description":"Material assignments as face sets."},
                     "triangulate":{"type":"boolean"},"flatten":{"type":"boolean","description":"No parent hierarchy, world transforms only."},"subdivide":{"type":"boolean","description":"Bake subdivision surfaces (default true)."}}), &["output"]))
            .paths(&[PathArg { key: "output", exts: ABC, output: true }]).timeout(3600),
        t("alembic_import", "Import an Alembic file into its own collection. Moving objects keep reading the file, so leave it in place. The timeline is left alone unless set_timeline.",
          obj(json!({"path":rel(".abc file."),"collection":name("New collection for the objects (default: the file name)."),"scale":{"type":"number","minimum":0.0001,"maximum":10000,"description":"0.01 for files in centimeters."},
                     "set_timeline":{"type":"boolean","description":"Take the frame range from the file."}}), &["path"]))
            .paths(&[PathArg { key: "path", exts: ABC, output: false }]).timeout(1800),
        t("vdb_import", "Import smoke, clouds or fire saved as OpenVDB (from Houdini, EmberGen or a library), one file or a numbered sequence, with a lit material that reads the file's own density and flames. The scene keeps reading the files.",
          obj(json!({"path":rel(".vdb file; for a sequence, any one of its numbered files."),"name":name("Object name (default: the file name)."),"look":{"type":"string","enum":["smoke","steam","cloud","fire"]},
                     "thickness":{"type":"number","minimum":0.001,"maximum":1000,"description":"Density multiplier (default 1)."},"location":vec3("Place."),"scale":{"type":"number","minimum":0.0001,"maximum":10000},
                     "up":{"type":"string","enum":["z","y"],"description":"The file's up axis (y for many Houdini files)."},"sequence":{"type":"boolean","description":"Play the numbered files (default: when there are more than one)."},
                     "start":{"type":"integer","minimum":-100000,"maximum":1000000,"description":"Frame of the first file."},"after":{"type":"string","enum":["hold","repeat","back_and_forth","hide"],"description":"Beyond the last file."}}), &["path"]))
            .paths(&[PathArg { key: "path", exts: &[".vdb"], output: false }]),
        t("exchange_check", "Measure a USD or Alembic file against the scene: the largest distance in millimeters between each mesh and camera and its copy in the file, on several frames. USD is read with OpenUSD, not Blender's importer. Run it after an export and before sending.",
          obj(json!({"path":rel("USD or .abc file."),"objects":list(name("Object name."),1000,"Only these (default: all that match by name)."),
                     "frames":{"type":"array","minItems":1,"maxItems":12,"items":{"type":"integer","minimum":0,"maximum":1048574},"description":"Frames to compare (default: first, middle, last)."},
                     "tolerance_mm":{"type":"number","minimum":0.0001,"maximum":10000,"description":"Default 0.5."},
                     "scale":{"type":"number","minimum":0.0001,"maximum":10000,"description":"Alembic only: the import scale (0.01 when it was written in centimeters)."}}), &["path"]))
            .paths(&[PathArg { key: "path", exts: EXCHANGE, output: false }]).timeout(1800),
        t("view_layers", "Split a shot into view layers for compositing: which collections each one shows, holds out or keeps only for bounce light and shadows, material and world overrides, samples, passes, custom AOVs, and light groups so each light can be graded later. Group objects into collections in the same call. With no arguments: report the layers.",
          obj(json!({"collections":list(obj(json!({"name":name("Collection, made if missing."),"objects":list(name("Object name."),1000,"Objects to move into it.")}), &["name","objects"]),64,"Collections to fill first."),
                     "layers":list(obj(json!({"name":name("View layer, made if missing."),"include":list(name("Collection."),64,"Collections shown (default for a new layer: all)."),
                         "holdout":list(name("Collection."),64,"Shown as a hole in the alpha."),"indirect_only":list(name("Collection."),64,"Unseen, but still casts shadows and bounces light."),
                         "material_override":name("Material for everything in the layer. None clears it."),"world_override":name("World. None clears it."),"samples":{"type":"integer","minimum":0,"maximum":4096,"description":"0 uses the scene's."},
                         "passes":{"type":"array","maxItems":20,"uniqueItems":true,"items":{"type":"string","enum":["z","mist","normal","position","vector","uv","ao","emit","environment","shadow","object_index","material_index","diffuse_direct","diffuse_indirect","diffuse_color","glossy_direct","glossy_indirect","glossy_color","cryptomatte_object","cryptomatte_material"]},"description":"Exactly these extra passes."},
                         "aovs":list(obj(json!({"name":name("Name used by the shader's AOV Output node."),"type":{"type":"string","enum":["color","value"]}}), &["name"]),16,"Custom passes from shaders."),
                         "render":{"type":"boolean"}}), &["name"]),32,"Layers to make or change."),
                     "light_groups":list(obj(json!({"name":name("Light group."),"lights":list(name("Light, or a mesh with an emissive material."),256,"Lights in it."),"world":{"type":"boolean","description":"Also the world's light."}}), &["name"]),32,"Light groups, added to every rendered layer."),
                     "remove":list(name("View layer."),32,"Layers to delete.")}), &[])),
        t("layers_render", "Render view layers with all their passes and light groups to multilayer EXR, one file per frame or per layer and frame, in a named linear color space that is written in the file. Reads the result back: channels, color space, and whether the light groups add up to the picture. The scene's render settings are put back.",
          obj(json!({"output":rel(".exr path. With frames, numbers are added: shot_0001.exr."),"frames":frames(),"layers":list(name("View layer."),32,"Only these."),
                     "split":{"type":"boolean","description":"One file per layer: shot_<layer>_0001.exr."},
                     "color_space":{"type":"string","enum":["ACEScg","ACES2065-1","Linear Rec.709","Linear Rec.2020"],"description":"Default ACEScg. ACES2065-1 for archive and exchange."},
                     "codec":{"type":"string","enum":["zip","zips","piz","dwaa","dwab","pxr24","none"],"description":"zip (default) and piz are lossless, dwaa is small and lossy."},
                     "full_float":{"type":"boolean","description":"32-bit instead of half."},"engine":{"type":"string","enum":["cycles","eevee","workbench"]},"device":{"type":"string","enum":["auto","gpu","cpu"]},
                     "samples":{"type":"integer","minimum":1,"maximum":4096},"width":{"type":"integer","minimum":16,"maximum":4096},"height":{"type":"integer","minimum":16,"maximum":4096},
                     "transparent":{"type":"boolean"},"denoise":{"type":"boolean","description":"Default false: denoised light groups no longer add up exactly."}}), &["output"]))
            .paths(&[PathArg { key: "output", exts: &[".exr"], output: true }]).timeout(7200),
        t("color_manage", "Set the scene's color management: display, view (AgX, ACES 2.0, ACES 1.3, Filmic, Standard...), look, exposure, gamma, white balance, and the working space (Linear Rec.709, Linear Rec.2020 or ACEScg; existing colors are converted). All or nothing. See color_info for names.",
          obj(json!({"display":space("Display device, e.g. sRGB, Display P3, Rec.1886."),"view":space("View transform."),"look":space("Look, or None."),
                     "exposure":{"type":"number","minimum":-32,"maximum":32},"gamma":{"type":"number","minimum":0.01,"maximum":5},
                     "white_balance":{"anyOf":[{"type":"boolean","enum":[false]},obj(json!({"temperature":{"type":"number","minimum":1800,"maximum":100000},"tint":{"type":"number","minimum":-500,"maximum":500}}), &[])]},
                     "working_space":{"type":"string","enum":["Linear Rec.709","Linear Rec.2020","ACEScg"]}}), &[])),
        t("color_info", "Color settings in use and the names on offer: displays with their views, looks, color spaces (camera logs, ACES, displays), from Blender's OpenColorIO config or another studio's config in the workspace.",
          obj(json!({"find":{"type":"string","minLength":1,"maxLength":64,"description":"Only color spaces and looks containing this."},"config":rel("Another OpenColorIO config (.ocio).")}), &[]))
            .paths(&[PathArg { key: "config", exts: &[".ocio"], output: false }]).read_only(),
        t("image_convert", "Convert an image or numbered sequence with OpenColorIO: between color spaces (to_space), or through a display and view to a finished picture (view). Optionally apply a client's LUT after converting to the space it expects (to_space). EXR, DPX, TIFF, PNG and JPEG. Tells you which source space it used and why.",
          obj(json!({"path":rel("Image, or the first frame of a sequence."),"output":rel("Image to write. For a sequence, numbers follow the source."),"sequence":{"type":"boolean"},
                     "from_space":space("Source space (default: what the file says, else linear for EXR and sRGB for others)."),"to_space":space("Target space, e.g. ACEScg, ACEScct, ARRI LogC4."),
                     "view":space("View to bake in, instead of to_space."),"display":space("Display for view (default sRGB)."),"look":space("Look for view."),"exposure":{"type":"number","minimum":-32,"maximum":32},
                     "lut":rel("LUT file (.cube, .3dl, .csp, .spi1d, .spi3d, .clf)."),"cdl":cdl(),"config":rel("OpenColorIO config to use instead of Blender's."),
                     "part":space("Layer and pass in a multilayer EXR, e.g. front.Combined."),
                     "depth":{"type":"string","enum":["8","10","12","16","half","float"],"description":"Default: half for EXR, 10 for DPX, 16 for TIFF and PNG."}}), &["path","output"]))
            .paths(&[PathArg { key: "path", exts: IMAGE_IN, output: false }, PathArg { key: "output", exts: IMAGE, output: true },
                     PathArg { key: "lut", exts: LUT, output: false }, PathArg { key: "config", exts: &[".ocio"], output: false }]).timeout(3600),
        t("lut_export", "Bake the scene's look (display, view, look, exposure, gamma) into a 3D .cube LUT, so an editor or grading suite shows the same picture as Blender. Input is a log space. The LUT is read back and compared with what Blender writes; the difference is reported in 8-bit steps.",
          obj(json!({"output":rel(".cube file."),"input_space":space("Space the LUT expects (default ACEScct)."),"size":{"type":"integer","enum":[17,33,65],"description":"Default 33. 65 is more exact."},
                     "display":space("Default: the scene's."),"view":space("Default: the scene's."),"look":space("Default: the scene's."),
                     "scene_exposure":{"type":"boolean","description":"Include the scene's exposure and gamma (default true)."},"config":rel("OpenColorIO config to use instead of Blender's.")}), &["output"]))
            .paths(&[PathArg { key: "output", exts: &[".cube"], output: true }, PathArg { key: "config", exts: &[".ocio"], output: false }]),
        t("color_config", "Make a color folder for a show: an OpenColorIO config with the client's LUTs and CDL grades added as views and looks, set up as a Blender project so scenes saved in it open with those names. Other OpenColorIO tools load ocio/config.ocio. save_scene puts a copy of the current scene in it.",
          obj(json!({"folder":rel("New folder."),"name":name("Show name."),"overwrite":{"type":"boolean"},"save_scene":name("Scene file name, e.g. shot.blend."),
                     "grades":list(obj(json!({"name":name("Name shown in menus."),"kind":{"type":"string","enum":["view","look"],"description":"view: the LUT makes the finished picture for a display. look: it returns the same log space it takes."},
                         "space":space("Space the LUT or CDL works in, e.g. ACEScct."),"lut":rel("LUT file."),"cdl":cdl(),"display":space("Display for a view (default sRGB).")}), &["name","kind"]),64,"LUTs and grades to add.")}), &["folder","name"]))
            .paths(&[PathArg { key: "folder", exts: &[], output: true }]),
        t("delivery_pack", "Copy finished files into deliveries/<name>/v001 (then v002...) with everything the USD files link to, a manifest with checksums, frame rate, units and color spaces, and a README for the person who receives it. Versions are never overwritten. Refuses a USD with missing links.",
          obj(json!({"name":name("Delivery name, e.g. S01_to_comp."),"files":{"type":"array","minItems":1,"maxItems":256,"items":rel("File or folder.")},
                     "notes":{"type":"string","maxLength":4000,"description":"Message for the README."}}), &["name","files"])).timeout(3600),
        t("delivery_check", "Check a delivery folder against its manifest: changed, missing and extra files. Run it on what you received or before sending.",
          obj(json!({"folder":rel("Folder with delivery.json.")}), &["folder"]))
            .paths(&[PathArg { key: "folder", exts: &[], output: false }]).timeout(1800).read_only(),
    ]
}
