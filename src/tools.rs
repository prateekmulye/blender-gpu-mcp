//! MCP tools: schemas, workspace path checks, budgets and asset manifests.

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use base64::Engine as _;
use serde_json::{json, Map, Value};

use crate::bridge::{sha256_hex, Bridge};
use crate::schema;

pub const VERSION: &str = env!("CARGO_PKG_VERSION");

pub(crate) fn vec3(desc: &str) -> Value {
    json!({"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":-10000,"maximum":10000},"description":desc})
}
pub(crate) fn rgba(desc: &str) -> Value {
    json!({"type":["array","string"],"minItems":4,"maxItems":4,"items":{"type":"number","minimum":0,"maximum":1},"description":desc})
}
pub(crate) fn name(desc: &str) -> Value {
    json!({"type":"string","minLength":1,"maxLength":63,"description":desc})
}
pub(crate) fn rel(desc: &str) -> Value {
    json!({"type":"string","minLength":1,"maxLength":240,"description":format!("{desc} Relative to the workspace folder.")})
}
pub(crate) fn unit(desc: &str) -> Value {
    json!({"type":"number","minimum":0,"maximum":1,"description":desc})
}
fn look() -> Value {
    json!({"type":"string","enum":["standard","agx","filmic","neutral"],"description":"Color view. standard keeps flat 2D colors exact; agx is Blender's default for 3D."})
}
pub(crate) fn isolated() -> Value {
    json!({"type":"boolean","description":"false keeps what you gave on the scene. Default: only for this picture. true also removes a camera it added."})
}
pub(crate) fn obj(props: Value, required: &[&str]) -> Value {
    json!({"type":"object","additionalProperties":false,"properties":props,"required":required})
}

/// A path argument the server resolves inside the workspace before Blender sees it.
pub struct PathArg {
    pub key: &'static str,
    pub exts: &'static [&'static str],
    pub output: bool,
}

pub struct Tool {
    pub name: &'static str,
    pub description: &'static str,
    pub schema: Value,
    pub read_only: bool,
    /// Group used for dynamic toolset selection.
    pub toolset: &'static str,
    /// Bridge operation for generic dispatch ("" = handled in Rust).
    pub op: &'static str,
    pub paths: &'static [PathArg],
    pub timeout_s: u64,
}

impl Tool {
    pub fn new(
        toolset: &'static str,
        name: &'static str,
        description: &'static str,
        schema: Value,
    ) -> Tool {
        Tool {
            name,
            description,
            schema,
            read_only: false,
            toolset,
            op: name,
            paths: &[],
            timeout_s: 300,
        }
    }
    pub fn read_only(mut self) -> Tool {
        self.read_only = true;
        self
    }
    pub fn op(mut self, op: &'static str) -> Tool {
        self.op = op;
        self
    }
    pub fn paths(mut self, paths: &'static [PathArg]) -> Tool {
        self.paths = paths;
        self
    }
    pub fn timeout(mut self, secs: u64) -> Tool {
        self.timeout_s = secs;
        self
    }
}

pub const TOOLSETS: &[(&str, &str)] = &[
    ("core", "Scene, mesh primitives, materials, modifiers, lights, camera, keyframes, render, glTF and sprite export."),
    ("compact", "One generic caller, for models with little context: find a tool with find_tools, then run it by name. On by itself with serve --compact."),
    ("sculpt", "Sculpting: voxel/quad remesh, brush strokes with symmetry, procedural detail, game low-poly copies and normal-map baking."),
    ("brushes", "Blender's own brushes along a path: sculpt, texture, vertex and weight paint, hair and Grease Pencil; box, lasso and line masks and trims; paint layers, UDIM tiles, UV brushes."),
    ("advanced", "All of Blender, type-checked: inspect and set any setting, any modifier or constraint, any node graph (shader, geometry, compositor), allowlisted operators."),
    ("precision", "Precision hard-surface/CAD modeling in the server (milliseconds, no Blender start): exact booleans, bevels, shells, hole patterns, revolve, sweeps, lint, instant previews, STEP/3MF/STL export, then place in Blender."),
    ("modeling", "Modeling: select by rule and run batched edit steps (extrude, inset, bevel, loop cut, spin, bisect, bridge, boolean...), meshes from data, curves, text, mesh health."),
    ("uv", "UV editing: unwrap (smart, angle based, conformal, cube, cylinder, sphere, lightmap), seams, packing, texel density, checker preview."),
    ("render", "Rendering and compositing: animation to MP4/WebM/ProRes or image sequences, render passes to multilayer EXR, camera lens and depth of field, light rigs, sky/HDRI worlds, render settings, compositor effects."),
    ("vfx", "Physics and effects: rigid bodies and joints, particles and hair, force fields, cloth, clothes cut to a character, soft bodies, collisions, footprints and tracks, smoke/fire/liquid, ocean, baking, simulations to keys and shape keys for engines."),
    ("surface", "Surfaces: layered procedural materials with wear, dirt and growth, baking any material to engine textures, tiling pictures, and painting a mesh with images from a diffusion model (control views out, multi-view projection in, measured check)."),
    ("destruct", "Destruction: fracture solids into real pieces, bonds that carry a load and snap above it, crumbling, impacts and blasts, simulate to keys, debris and dust where things hit or tear."),
    ("fluids", "Liquids, gases and light: water that reacts to bodies, pouring and splashing, smoke and fire, fog, wet surfaces and puddles, caustics, and substances with measured reflection and refraction."),
    ("style", "Styles: a look as a saved recipe that repeats exactly (photoreal, cel, comic, painterly, watercolor, clay, technical, ink, noir or your own), measured closeness to reference pictures, and a loop that matches them step by step."),
    ("matter", "Natural motion: say what things are made of (metal, stone, flesh, cloth, hair, plants, sand...) and simulate all of it together under shared gravity, wind, spin and water, with real physical values; a gyroscope that measures g-force and checks jumps."),
    ("vehicles", "Cars, vans and trucks: rig a vehicle, drive it along a road or over terrain with wheels that roll and steer and a body on springs, and fill a city or a road with traffic."),
    ("tracking", "Motion tracking and masking: footage as clips, feature tracking, tracks to empties, camera solving, moving objects followed in 3D, automatic cut-outs of a subject (a free model on your own machine), masks that follow tracks (composite with the render toolset)."),
    ("video", "Video editing and storyboarding: scenes, sequencer strips (movie, image, sound, scene, colour, text, adjustment), trims, splits, fades, transitions, markers, storyboards and animatics."),
    ("editorial", "Edits to and from Premiere, DaVinci Resolve, Avid and others: timeline files (OTIO, EDL) out and in, checked frame by frame, and subtitle files (SRT, WebVTT)."),
    ("animation", "Rigging and animation: armatures, automatic skin weights, bone keys, keys on any setting, shape keys, NLA strips, baking for games, turntables."),
    ("impossible", "Impossible geometry: Penrose loops and endless stairs that survive a moving camera, objects that change shape in a mirror, 4D polytopes, sphere eversion, portals, and a check that measures each illusion."),
    ("motion", "Character motion and faces: BVH/FBX motion capture, retargeting, walk/run cycles, foot locking, clip edits and reuse, facial controls, lip sync from audio, a ready character."),
    ("crowds", "Crowds, herds and flocks: people and animals that avoid each other, walls and threats and vary their clips, ready animals, close-up characters taken from a crowd."),
    ("dragon", "Dragons and their country: a long wingless dragon flown from a score (swims through the air, eats, drinks, catches fish, breathes fire), limestone mountains in mist, a great snow mountain, a cave, splashes, and the camera cuts of a film."),
    ("micro", "Microscopic worlds: cells, tissue, dividing embryos, viruses, DNA, crystals and atoms, snowflakes, fibres and cloth, neurons and vessels, reaction-diffusion patterns, swarms, microscope looks, endless zooms."),
    ("rigging", "Character rigging: a full control rig in one step, posing by control name, IK/FK switching, clips onto controls and back, Rigify, drivers without formulas, custom properties, a pose library."),
    ("studio", "Publish immutable shared Blender collections and shot versions. Link explicit asset versions."),
    ("handoff", "Two-way AI video handoff: conditioning packs out (frames, depth, normals, edges, pose, exact camera), generated plates in, measured continuity check. No network: generation happens in the tool you choose."),
    ("worlds", "Large worlds: eroded terrain, rivers and landforms, graded roads, cities, ready-made trees and rocks, rule-based scatter of up to 5 million instances with camera-driven level of detail, terrain tiles and heightmaps for engines."),
    ("editable", "Worlds that stay editable: streams, bridges, trees and flowers from a short description, changed later in one line while everything an artist moved, reshaped, painted or animated by hand stays. Also adjusts hand-made materials, and moves single points exactly."),
    ("buildings", "Buildings and small towns by rules: temples, houses, workshops, market squares, villages and farms from one short line, changed later while hand edits stay, and a check that walks to every door."),
    ("space", "Planets and beyond at true size: exact positions from a nanometer to light years, nested places (star, planet, port, ship), orbits, the shot's origin kept near the camera, flights from orbit to the ground."),
    ("layout", "Layout and framing: what hangs from what, placing things on surfaces and in line, what floats, collides or blocks a path, what each camera sees of the things that matter, and review sheets."),
    ("interchange", "Studio file exchange: USD and Alembic in and out, shot files that reference assets, a measured check against the scene, view layers and light groups to EXR, color management (OpenColorIO, ACES, LUTs), checked delivery folders."),
    ("grease_pencil", "2D drawing and animation: shapes and lines with fills, layers, frame-by-frame keys, stroke modifiers, line art. Render with render or render_sprites."),
];

/// Every tool definition, built once: per-call lookups must not rebuild ~110 JSON schemas.
pub fn tool_defs() -> &'static [Tool] {
    static DEFS: std::sync::OnceLock<Vec<Tool>> = std::sync::OnceLock::new();
    DEFS.get_or_init(all_tools)
}

/// Every tool, in every toolset.
pub fn all_tools() -> Vec<Tool> {
    let mut v = core_tools();
    v.extend(crate::tools_gp::tools());
    v.extend(crate::tools_sculpt::tools());
    v.extend(crate::tools_brush::tools());
    v.extend(crate::tools_rna::tools());
    v.extend(crate::tools_anim::tools());
    v.extend(crate::tools_model::tools());
    v.extend(crate::tools_motion::tools());
    v.extend(crate::tools_crowd::tools());
    v.extend(crate::tools_dragon::tools());
    v.extend(crate::tools_precise::tools());
    v.extend(crate::tools_render::tools());
    v.extend(crate::tools_rig::tools());
    v.extend(crate::tools_vfx::tools());
    v.extend(crate::tools_surface::tools());
    v.extend(crate::tools_destruct::tools());
    v.extend(crate::tools_fluids::tools());
    v.extend(crate::tools_style::tools());
    v.extend(crate::tools_matter::tools());
    v.extend(crate::tools_vehicle::tools());
    v.extend(crate::tools_track::tools());
    v.extend(crate::tools_video::tools());
    v.extend(crate::tools_editorial::tools());
    v.extend(crate::tools_handoff::tools());
    v.extend(crate::tools_impossible::tools());
    v.extend(crate::tools_worlds::tools());
    v.extend(crate::tools_editable::tools());
    v.extend(crate::tools_exact::tools());
    v.extend(crate::tools_building::tools());
    v.extend(crate::tools_layout::tools());
    v.extend(crate::tools_space::tools());
    v.extend(crate::tools_interchange::tools());
    v.extend(crate::tools_micro::tools());
    v.extend(studio_tools());
    v.extend(session_tools());
    v.extend(crate::session::tools());
    v
}

fn studio_tools() -> Vec<Tool> {
    let reference = || {
        json!({
            "name": name("Portable lowercase identifier (1 to 48 characters)."),
            "version": {"type":"integer","minimum":1,"maximum":9999}
        })
    };
    let upgrade = || {
        let mut v = reference();
        v["version"]["description"] = json!("The version to move to.");
        v["from_version"] = json!({"type":"integer","minimum":1,"maximum":9999,"description":"Only when the shot links two versions."});
        v["resolve"] = json!({"type":"object","maxProperties":200,"additionalProperties":{"enum":["keep","take"]},"description":"Answers to conflicts, by their id. keep is this shot's value, take is the asset's."});
        v
    };
    let mut asset = reference();
    asset["collection"] =
        name("Local Blender collection. Default publishes the active scene's collection tree.");
    let words = |d: &str| json!({"type":"string","minLength":1,"maxLength":240,"description":d});
    asset["rights"] = json!({"type":"object","additionalProperties":false,"required":["license"],"properties":{
        "license": words("For example CC0, CC BY 4.0, in-house."), "author": words("Who made it."), "source": words("Where it came from.")},
        "description":"Who may use it. Goes into every shot that links it; shot_list names assets without it."});
    let kit = || json!({"type":"string","minLength":1,"maxLength":240,"description":"Folder or .zip in the project, or the name of an installed kit."});
    let without = || json!({"type":"array","maxItems":5,"uniqueItems":true,"items":{"type":"string","enum":["model","image","style","world","sketch"]},"description":"Leave out these kinds of parts."});
    vec![
        Tool::new("studio", "asset_publish", "Publish a write-once Blender collection version from a self-contained authoring file. Pack media before publishing.", obj(asset, &["name","version"])),
        Tool::new("studio", "asset_link", "Link an exact published asset version into the active scene after checking its manifest and Blender file hash.", obj(reference(), &["name","version"])),
        Tool::new("studio", "asset_override", "Create or reuse an editable linked rig hierarchy from a verified studio asset already linked in the active scene. Replaces its linked scene root and returns local armature names for pose_keys. The published asset remains linked and unchanged.", obj(reference(), &["name","version"])),
        Tool::new("studio", "shot_publish", "Save a write-once Blender shot version and record exact shared asset pins and file checksums. Pack media before publishing.", obj(reference(), &["name","version"])),
        Tool::new("studio", "asset_compare", "See what another version of a linked asset would do to this shot, without touching it: hand changes that stay, values that come from the new version, parts added or gone, and conflicts where both sides changed the same thing. Compared by axis. Gives the plan value for asset_upgrade.", obj(upgrade(), &["name","version"])).read_only(),
        Tool::new("studio", "asset_upgrade", "Move this shot, and only this shot, to another version of a linked asset, newer or older. Hand changes, cameras and local materials stay. Needs the plan from asset_compare and an answer for each conflict. undo:true goes back, and keeps what was changed by hand since.",
            obj({ let mut v = upgrade(); v["plan"] = json!({"type":"string","minLength":8,"maxLength":128,"description":"The plan value from asset_compare for this same request."});
                  v["undo"] = json!({"type":"boolean","description":"Take back the last upgrade of this asset."}); v }, &["name"])),
        Tool::new("studio", "shots_upgrade", "Bring another version of an asset to many published shots at once. Without plan it only reports, shot by shot: hand changes that stay, what comes from the asset, and conflicts to ask about. With plan it publishes each shot as its next version. Published versions are never changed, and the open scene stays open.",
            obj(json!({"asset": name("The asset."), "version": {"type":"integer","minimum":1,"maximum":9999,"description":"The version to move to, newer or older."},
                "shots": {"type":"array","minItems":1,"maxItems":50,"uniqueItems":true,"items":name("A published shot."),"description":"Only these. Default every shot whose newest version links the asset."},
                "resolve": {"type":"object","maxProperties":50,"additionalProperties":{"type":"object","maxProperties":200,"additionalProperties":{"enum":["keep","take"]}},"description":"Answers to conflicts: {shot: {conflict id: keep or take}}. keep is the shot's value, take is the asset's."},
                "plan": {"type":"string","minLength":8,"maxLength":128,"description":"The plan value from the report for this same request. Leave out to only look."}}), &["asset","version"])),
        Tool::new("studio", "shot_list", "Every published shot at its newest version: frames, frame rate, units, camera, color setup, the exact asset versions it links, which of those have a newer version, and which came without a license.",
            obj(json!({"asset": name("Only shots that link this asset.")}), &[])).read_only(),
        Tool::new("studio", "kit_check", "Look into a kit somebody sent, a folder or one .zip, before anything of it is used: what is in it, who made it and under which license, damaged or missing files, broken pictures, models in the wrong unit, costs, and parts this version does not know. Works offline and changes nothing; nothing in a kit is ever run. Without kit it lists the installed ones.",
            obj(json!({"kit": kit(), "version": {"type":"integer","minimum":1,"maximum":9999,"description":"Of an installed kit (default the newest)."}, "without": without()}), &[])).read_only().timeout(600),
        Tool::new("studio", "kit_use", "Use a kit in this scene: its models, pictures, look, drawing and its world, which becomes an editable world of your own. All of it or, when something is wrong, nothing. The kit stays as it came, under kits/. A part that cannot be read gets the stand-in its maker chose, and the reply says so. Example: {\"kit\":\"inbox/yard.zip\",\"world\":\"My yard\"}.",
            obj(json!({"kit": kit(), "version": {"type":"integer","minimum":1,"maximum":9999,"description":"Of an installed kit (default the newest)."},
                "world": {"type":"string","minLength":1,"maxLength":40,"description":"Name for the new world (default the kit's title)."},
                "parts": {"type":"array","minItems":1,"maxItems":256,"items":{"type":"string","pattern":"^[A-Za-z0-9_-]{1,48}$"},"description":"Only these parts, by id."}, "without": without(),
                "accept": {"type":"array","maxItems":64,"items":{"type":"string","maxLength":80},"description":"Ids of stops from kit_check that the artist has said yes to, such as license:oak or cost. Ask first."}}), &["kit"])).timeout(1800),
        Tool::new("studio", "kit_save", "Pack models, pictures, a look, a drawing from above and an editable world into a kit another person can use offline: a folder under kits/ and the same as one .zip. Models go in as they look now, without rigs or modifiers. The reply lists what a kit cannot hold. Needs a license, and packs nothing that may not be passed on. A version is never written over.",
            obj(json!({"name": name("Lowercase letters, digits, _ or -."), "version": {"type":"integer","minimum":1,"maximum":9999}, "title": words("Shown to people."),
                "license": words("For example CC0, CC BY 4.0, in-house."), "author": words("Who made it."), "source": words("Where it came from."),
                "brief": {"type":"string","maxLength":2000,"description":"What it is meant for."}, "prompt": {"type":"string","maxLength":1000,"description":"A first sentence to try with it."},
                "world": name("Editable world to pack, with the models it copies."), "objects": {"type":"array","maxItems":128,"items":name("Object.")},
                "images": {"type":"array","maxItems":64,"items":rel("Picture: .png, .jpg, .hdr or .exr.")}, "preview": rel("Picture of the result."),
                "style": name("Recipe made with style_recipe."), "sketch": name("Grease Pencil drawing made from above."),
                "rights": {"type":"object","maxProperties":192,"additionalProperties":{"type":"object","additionalProperties":false,"properties":{"license":words("License."),"author":words("Who made it."),"source":words("Where it came from.")}},
                    "description":"What differs for one part, by object name or picture path."}}), &["name","version","license"])).timeout(1800),
    ]
}

fn session_tools() -> Vec<Tool> {
    vec![
        crate::guide::tool(),
        crate::find::tool(),
        Tool::new("compact", "run_tool", "Run any tool by name. Find the name and its arguments with find_tools first.",
            obj(json!({"tool":{"type":"string","minLength":1,"maxLength":64,"description":"Tool name, for example add_primitive."},
                       "args":{"type":"object","description":"That tool's arguments."}}), &["tool"])).op(""),
        Tool::new("core", "batch", "Run up to 64 calls in order. No nested batches. Stops on connection failure and by default on any step error. Atomic mode attempts to restore the scene after a step fails.",
            obj(json!({"atomic":{"type":"boolean","description":"All or nothing: roll the scene back if a step fails."},"steps":{"type":"array","minItems":1,"maxItems":64,"items":{"type":"object","additionalProperties":false,"required":["tool"],
                "properties":{"tool":{"type":"string","minLength":1,"maxLength":64},"args":{"type":"object"}}}},
                "stop_on_error":{"type":"boolean"}}), &["steps"])).op(""),
        Tool::new("core", "toolsets", "List toolsets, or enable/disable them. Only enabled toolsets are listed. Enable one, or a single tool by its name, before using it.",
            obj(json!({"enable":{"type":"array","maxItems":16,"items":{"type":"string","maxLength":32}},
                       "disable":{"type":"array","maxItems":16,"items":{"type":"string","maxLength":32}}}), &[])).op(""),
    ]
}

fn core_tools() -> Vec<Tool> {
    let t = |name, description, schema, read_only: bool| {
        let t = Tool::new("core", name, description, schema);
        if read_only {
            t.read_only()
        } else {
            t
        }
    };
    vec![
        t("blender_status", "Blender version, platform, workspace folder and detected features.", obj(json!({}), &[]), true),
        t("gpu_info", "Select and report the Cycles render device. Can change the scene device and Cycles preferences even on auto. To only look: describe with target scene/cycles.",
          obj(json!({"prefer":{"type":"string","enum":["auto","gpu","cpu"]}}), &[]), false),
        t("reset_scene", "Start an empty scene (metric units, empty world).", obj(json!({}), &[]), false),
        t("list_objects", "List objects with transforms, materials, modifiers, light and lens values. An object with a parent also gets world_location and world_size. next_offset is the next page.",
          obj(json!({"name":name("Only objects with this in their name."),"offset":{"type":"integer","minimum":0,"maximum":2147483647,"default":0},
                     "limit":{"type":"integer","minimum":1,"maximum":500,"default":100}}), &[]), true),
        t("add_primitive", "Add a mesh primitive, or copy any object. Sizes are meters; +Z is up.",
          obj(json!({"kind":{"type":"string","enum":["cube","uv_sphere","ico_sphere","cylinder","cone","torus","plane","monkey","copy"]},
                     "of":name("Object to copy."),
                     "name":name("Unique object name."),"size":{"type":"number","minimum":0.001,"maximum":1000},
                     "segments":{"type":"integer","minimum":3,"maximum":256},
                     "location":vec3("x, y, z in meters."),"rotation_deg":vec3("Degrees."),"scale":vec3("Factors."),
                     "on":name("Stand it on this: ground, or an object's name. Sets the height; leave location out for the middle.")}), &["kind","name"]), false),
        t("transform", "Move, rotate, scale or aim an object, or stand it on another. location is where it ends up, measured from its parent if it has one; move_by is how far it goes.",
          obj(json!({"name":name("Object name."),"location":vec3("Meters."),"move_by":vec3("Meters along the world's x, y, z. [0,0,1] raises it by 1."),
                     "in_view":{"type":"boolean","description":"move_by as the camera sees it: x right, y away, z up."},
                     "bottom":{"type":"number","minimum":-10000,"maximum":10000,"description":"Put its lowest point at this world height."},
                     "rotation_deg":vec3("Degrees. To aim: point_at."),"scale":vec3("Replaces the scale it has."),"resize_by":vec3("Times its size now. [1,1,1.2] is 20% taller."),
                     "point_at":name("Aim it at this."),"front":name("Side (x, -x.. default -y) or part that faces it."),"tilt":{"type":"boolean"},"apply":{"type":"boolean","description":"Rewrites the mesh. Not to save."},
                     "on":name("Stand it on this: ground, or an object's name.")}), &["name"]), false),
        t("delete_object", "Delete an object.", obj(json!({"name":name("Object name."),"said":{"type":"string","maxLength":500,"description":"The person's whole sentence, unchanged."}}), &["name"]), false),
        t("join_objects", "Join mesh objects into one.",
          obj(json!({"names":{"type":"array","minItems":2,"maxItems":256,"items":name("Object name.")},"into":name("Name for the joined object.")}), &["names"]), false),
        t("shade", "Flat, smooth or auto-smooth shading.",
          obj(json!({"name":name("Object name."),"mode":{"type":"string","enum":["smooth","flat","auto"]},"angle_deg":{"type":"number","minimum":0,"maximum":180}}), &["name","mode"]), false),
        t("set_material", "Give an object a Principled BSDF material. Base color, metallic, roughness, emission, alpha and transmission export to glTF; dispersion, thin wall, thin film, coat and sheen are used where this Blender has them. Paints only the named object, even if it shares its mesh. Without material it changes the one the object has. Naming one that exists changes just what you give, for every object that uses it.",
          obj(json!({"name":name("Object name."),"material":name("Material name. Use a new name to leave other objects alone."),"shared":{"type":"boolean","description":"Paint every object that shares this mesh."},"base_color":rgba("\"#708090\", or linear RGBA."),
                     "metallic":unit("0..1"),"roughness":unit("0..1"),"alpha":unit("0..1"),"transmission":unit("0..1"),
                     "emission_color":rgba("Same."),"emission_strength":{"type":"number","minimum":0,"maximum":1000},
                     "dispersion":unit("Transmission dispersion scale."),"thin_wall":unit("0 or 1."),"diffuse_roughness":unit("0..1"),
                     "thin_film_thickness":{"type":"number","minimum":0,"maximum":100000,"description":"Nanometers (iridescence)."},
                     "coat":unit("Clearcoat."),"sheen":unit("Sheen.")}), &["name"]), false),
        t("add_modifier", "Add a bounded modifier. apply bakes it.",
          obj(json!({"name":name("Object name."),"kind":{"type":"string","enum":["bevel","subdivision","solidify","array","mirror","decimate","weld","triangulate"]},
                     "width":{"type":"number","minimum":0,"maximum":10},"segments":{"type":"integer","minimum":1,"maximum":16},
                     "levels":{"type":"integer","minimum":0,"maximum":4},"thickness":{"type":"number","minimum":-10,"maximum":10},
                     "count":{"type":"integer","minimum":1,"maximum":256},"offset":vec3("Relative offset."),
                     "axis":{"type":"string","enum":["x","y","z"]},"ratio":{"type":"number","minimum":0.01,"maximum":1},
                     "distance":{"type":"number","minimum":0,"maximum":1},"apply":{"type":"boolean"}}), &["name","kind"]), false),
        t("add_light", "Add a light, or change the one with this name: what you leave out stays.",
          obj(json!({"kind":{"type":"string","enum":["sun","point","area","spot"]},"name":name("Light name."),
                     "energy":{"type":"number","minimum":0,"maximum":1000000},"color":{"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":1}},
                     "location":vec3("Meters."),"rotation_deg":vec3("Degrees.")}), &["name"]), false),
        t("set_camera", "Place the scene camera and aim it at a target. What you leave out stays.",
          obj(json!({"projection":{"type":"string","enum":["perspective","orthographic"]},"location":vec3("Meters."),"target":vec3("Point to look at."),
                     "lens_mm":{"type":"number","minimum":1,"maximum":5000},"ortho_scale":{"type":"number","minimum":0.01,"maximum":10000}}), &[]), false),
        t("set_world", "Set the background color and light strength. What you leave out stays.",
          obj(json!({"color":{"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":1}},"strength":{"type":"number","minimum":0,"maximum":100}}), &[]), false),
        t("import_model", "Import a model from the workspace (.glb, .gltf, .obj, .fbx, .stl, .ply). .spz, or .ply with as_splat, uses Blender 5.3's Gaussian splat importer.",
          obj(json!({"path":rel("Model file."),"as_splat":{"type":"boolean"}}), &["path"]), false),
        t("render", "Render the scene to a PNG in the workspace. Cycles uses the GPU when one is available (Metal on Apple Silicon). return_image shows the result to you.",
          obj(json!({"output":rel("PNG path."),"engine":{"type":"string","enum":["cycles","eevee","workbench"]},"device":{"type":"string","enum":["auto","gpu","cpu"]},
                     "samples":{"type":"integer","minimum":1,"maximum":4096},"width":{"type":"integer","minimum":16,"maximum":4096},"height":{"type":"integer","minimum":16,"maximum":4096},
                     "transparent":{"type":"boolean"},"denoise":{"type":"boolean"},"return_image":{"type":"boolean"},"look":look(),"isolated":isolated(),
                     "preview_size":{"type":"integer","minimum":32,"maximum":1024,"description":"With return_image: longest side of the image you are shown (default 384). The full-size PNG stays in the workspace."}}), &["output"]), false),
        t("scene_check", "What a render would show, in words and numbers: where each object lands in the frame, what hides it, what floats or cuts into something else, how bright the picture is, and warnings. Changes nothing.",
          obj(json!({"subject":name("The object the shot is about. Checked for being cut off, hidden or tiny."),
                     "frame":{"type":"integer","minimum":-100000,"maximum":110000,"description":"Default: the current frame."},
                     "picture":{"type":"boolean","description":"Measure brightness with a quick 192 px render (default true)."}}), &[]), true),
        t("render_sprites", "Render mesh or Grease Pencil objects from 1, 4 or 8 directions into a transparent sprite atlas PNG, Phaser atlas JSON and a zibble asset manifest with a Bevy-ready grid. Only listed objects appear. The camera follows the group's center at one scale fitted to the largest sampled pose.",
          obj(json!({"output":rel("Atlas PNG path."),"objects":{"type":"array","maxItems":64,"items":name("Object name.")},
                     "directions":{"type":"integer","enum":[1,4,8]},"frame_size":{"type":"integer","minimum":16,"maximum":512},
                     "frame_start":{"type":"integer","minimum":-100000,"maximum":100000},"frame_end":{"type":"integer","minimum":-100000,"maximum":100000},
                     "frame_step":{"type":"integer","minimum":1,"maximum":100},"elevation_deg":{"type":"number","minimum":0,"maximum":90},
                     "animation":name("Animation name, for example walk."),"margin":{"type":"number","minimum":1,"maximum":3},
                     "engine":{"type":"string","enum":["cycles","eevee","workbench"]},"device":{"type":"string","enum":["auto","gpu","cpu"]},
                     "samples":{"type":"integer","minimum":1,"maximum":1024},"look":look(),"budget":{"type":"string","enum":["phone","web","desktop"]}}), &["output"]), false),
        t("export_model", "Export a GLB (or .gltf) for three.js, Bevy or Godot: +Y up, meters, modifiers applied, no Draco. Writes <name>.asset.json with SHA-256, stats read from the file (every drawn copy counts) and a budget check. collider adds a collider hint in glTF node extras.",
          obj(json!({"output":rel(".glb or .gltf path."),"objects":{"type":"array","maxItems":256,"items":name("Object name.")},
                     "animations":{"type":"boolean"},"cameras":{"type":"boolean"},"lights":{"type":"boolean"},
                     "texture_format":{"type":"string","enum":["AUTO","JPEG","WEBP","NONE"],"description":"WEBP adds optional WebP alongside a PNG or JPEG fallback. Both count toward the byte budget."},
                     "collider":{"type":"string","enum":["none","convex","trimesh","box"]},
                     "budget":{"type":"string","enum":["phone","web","desktop"]},"strict":{"type":"boolean","description":"Reject an over-budget export and keep any previous files."}}), &["output"]), false),
        t("keyframe", "Key an object's location, rotation or scale at a frame. Exports as a glTF animation clip and drives sprite frames.",
          obj(json!({"name":name("Object name."),"frame":{"type":"integer","minimum":0,"maximum":100000},"location":vec3("Meters."),
                     "rotation_deg":vec3("Degrees."),"scale":vec3("Factors."),"interpolation":{"type":"string","enum":["LINEAR","BEZIER","CONSTANT"]}}), &["name","frame"]), false),
        t("set_timeline", "Set the frame range, frames per second, or the current frame. What you leave out stays.",
          obj(json!({"frame_start":{"type":"integer","minimum":0,"maximum":100000},"frame_end":{"type":"integer","minimum":0,"maximum":110000},"fps":{"type":"integer","minimum":1,"maximum":240},
                     "frame":{"type":"integer","minimum":-1048574,"maximum":1048574,"description":"Go to this frame."}}), &[]), false),
        t("save_blend", "Save a copy of the scene as a .blend in the workspace.", obj(json!({"output":rel(".blend path.")}), &["output"]), false)
            .paths(&[PathArg { key: "output", exts: &[".blend"], output: true }]).timeout(300),
        t("list_workspace", "List files in the workspace folder (or a subfolder).", obj(json!({"path":{"type":"string","maxLength":240,"description":"Subfolder. Relative to the workspace folder."}}), &[]), true),
    ]
}

// ------------------------------------------------------------- paths

/// Resolve a client path inside the workspace. Rejects absolute paths, `..`,
/// drive prefixes and symlink escapes; for outputs, creates parent folders.
pub fn resolve(ws: &Path, rel: &str, exts: &[&str], output: bool) -> Result<PathBuf, String> {
    if rel.contains('\\') || rel.contains(':') || rel.starts_with('/') {
        return Err("paths must be relative, with forward slashes".into());
    }
    let p = Path::new(rel);
    for c in p.components() {
        match c {
            Component::Normal(s) if !s.to_string_lossy().starts_with(".bgmcp") => {}
            _ => return Err(format!("path {rel:?} is not allowed")),
        }
    }
    if !exts.is_empty() {
        let lower = rel.to_ascii_lowercase();
        if !exts.iter().any(|e| lower.ends_with(e)) {
            return Err(format!("path must end with {}", exts.join(" or ")));
        }
    }
    let ws = ws.canonicalize().map_err(|e| format!("workspace: {e}"))?;
    let full = ws.join(p);
    if output {
        let reserved = |path: &Path| {
            path.strip_prefix(&ws)
                .ok()
                .and_then(|rest| rest.components().next())
                .is_some_and(|first| {
                    first
                        .as_os_str()
                        .to_string_lossy()
                        .trim_end_matches([' ', '.'])
                        .eq_ignore_ascii_case("studio")
                })
        };
        let parent = full.parent().ok_or("bad path")?;
        if reserved(&full)
            || parent
                .ancestors()
                .find_map(|p| p.canonicalize().ok())
                .is_some_and(|p| reserved(&p))
        {
            return Err("studio paths are reserved for publish tools".into());
        }
        fs::create_dir_all(parent).map_err(|e| format!("cannot create folder: {e}"))?;
        let cp = parent.canonicalize().map_err(|e| e.to_string())?;
        if !cp.starts_with(&ws) {
            return Err("path leaves the workspace".into());
        }
        if reserved(&cp) {
            return Err("studio paths are reserved for publish tools".into());
        }
        if let Ok(m) = fs::symlink_metadata(&full) {
            if m.file_type().is_symlink() || m.is_dir() {
                return Err("output path is a link or a folder".into());
            }
        }
        Ok(cp.join(full.file_name().ok_or("bad path")?))
    } else {
        let c = full
            .canonicalize()
            .map_err(|_| format!("{rel} does not exist"))?;
        if !c.starts_with(&ws) {
            return Err("path leaves the workspace".into());
        }
        Ok(c)
    }
}

fn rel_of(ws: &Path, p: &Path) -> String {
    let ws = ws.canonicalize().unwrap_or_else(|_| ws.to_path_buf());
    p.strip_prefix(&ws)
        .map(|r| r.to_string_lossy().replace('\\', "/"))
        .unwrap_or_else(|_| p.display().to_string())
}

// ------------------------------------------------------------- budgets

pub struct Budget {
    pub name: &'static str,
    pub triangles: u64,
    pub texture: u64,
    pub bytes: u64,
    pub materials: u64,
    pub atlas: u64,
}

pub fn budget(name: &str) -> Budget {
    match name {
        "phone" => Budget {
            name: "phone",
            triangles: 15_000,
            texture: 1024,
            bytes: 3 << 20,
            materials: 8,
            atlas: 2048,
        },
        "desktop" => Budget {
            name: "desktop",
            triangles: 300_000,
            texture: 4096,
            bytes: 64 << 20,
            materials: 64,
            atlas: 8192,
        },
        _ => Budget {
            name: "web",
            triangles: 50_000,
            texture: 2048,
            bytes: 8 << 20,
            materials: 16,
            atlas: 4096,
        },
    }
}

pub fn check_model(b: &Budget, stats: &Value, bytes: u64) -> Vec<String> {
    let mut p = Vec::new();
    let tris = stats["triangles"].as_u64().unwrap_or(0);
    if tris > b.triangles {
        p.push(format!(
            "{tris} triangles, budget {} ({})",
            b.triangles, b.name
        ));
    }
    if bytes > b.bytes {
        p.push(format!("{bytes} bytes, budget {} ({})", b.bytes, b.name));
    }
    let mats = stats["materials"].as_u64().unwrap_or(0);
    if mats > b.materials {
        p.push(format!(
            "{mats} materials, budget {} ({})",
            b.materials, b.name
        ));
    }
    for t in stats["textures"].as_array().into_iter().flatten() {
        let (w, h) = (t[0].as_u64().unwrap_or(0), t[1].as_u64().unwrap_or(0));
        if w > b.texture || h > b.texture {
            p.push(format!(
                "texture {w}x{h}, budget {} ({})",
                b.texture, b.name
            ));
        }
        if !w.is_power_of_two() || !h.is_power_of_two() {
            p.push(format!(
                "texture {w}x{h} is not a power of two (mipmaps on older WebGL)"
            ));
        }
    }
    p
}

// ------------------------------------------------------------- manifests

fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

fn stem(p: &Path) -> String {
    p.file_stem()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_default()
}

fn write_json(p: &Path, v: &Value) -> Result<(), String> {
    let mut s = serde_json::to_string_pretty(v).map_err(|e| e.to_string())?;
    s.push('\n');
    fs::write(p, s).map_err(|e| format!("cannot write {}: {e}", p.display()))
}

fn file_entry(ws: &Path, p: &Path) -> Result<Value, String> {
    let bytes = fs::read(p).map_err(|e| format!("cannot read {}: {e}", p.display()))?;
    Ok(json!({"path": rel_of(ws, p), "bytes": bytes.len(), "sha256": sha256_hex(&bytes)}))
}

// Keep Blender's complete export private until the budget and manifest are ready.
struct ExportStage {
    dir: PathBuf,
    keep: bool,
}

impl Drop for ExportStage {
    fn drop(&mut self) {
        if !self.keep {
            if let Err(e) = fs::remove_dir_all(&self.dir) {
                eprintln!("cannot clean export stage {}: {e}", self.dir.display());
            }
        }
    }
}

impl ExportStage {
    fn new(output: &Path) -> Result<Self, String> {
        let dir = output.with_file_name(format!(".bgmcp-export-{}", crate::config::random_token()));
        fs::create_dir(&dir).map_err(|e| format!("cannot stage export: {e}"))?;
        Ok(Self { dir, keep: false })
    }

    fn path(&self, dest: &Path) -> PathBuf {
        self.dir.join(dest.file_name().unwrap())
    }

    fn entry(&self, ws: &Path, dest: &Path) -> Result<Value, String> {
        let staged = self.path(dest);
        if !Self::exists(&staged)? {
            return Err(format!("missing staged file {}", dest.display()));
        }
        let mut entry = file_entry(ws, &staged)?;
        entry["path"] = json!(rel_of(ws, dest));
        Ok(entry)
    }

    fn exists(path: &Path) -> Result<bool, String> {
        match fs::symlink_metadata(path) {
            Ok(meta) if meta.is_file() => Ok(true),
            Ok(_) => Err("export target must be a regular file".into()),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(false),
            Err(e) => Err(e.to_string()),
        }
    }

    fn files(&self, output: &Path) -> Result<Vec<PathBuf>, String> {
        let mut paths = vec![];
        for entry in fs::read_dir(&self.dir).map_err(|e| e.to_string())? {
            let entry = entry.map_err(|e| e.to_string())?;
            if !entry.file_type().map_err(|e| e.to_string())?.is_file() {
                return Err("unexpected link or directory in export".into());
            }
            let name = entry.file_name();
            paths.push(resolve(
                output.parent().unwrap(),
                name.to_str().ok_or("invalid export file name")?,
                &[],
                true,
            )?);
        }
        paths.sort();
        let main = paths
            .iter()
            .position(|p| p == output)
            .ok_or("missing exported model")?;
        paths.swap(0, main);
        Ok(paths)
    }

    /// Publish the manifest last. A failure or a stop in between is undone or completed: see moving.rs.
    fn publish(&mut self, ws: &Path, destinations: &[PathBuf]) -> Result<(), String> {
        let moves: Vec<(PathBuf, PathBuf)> = destinations
            .iter()
            .map(|dst| Self::exists(dst).map(|_| (self.path(dst), dst.clone())))
            .collect::<Result<_, _>>()?;
        crate::moving::commit(ws, &moves, &self.dir).map_err(|e| {
            if e.contains("could not put") {
                self.keep = true;
                return format!("{e}, retained {}", self.dir.display());
            }
            e
        })
    }
}

const ASSET_SCHEMA: &str = "bgmcp.asset/1";

fn previous_asset(ws: &Path, output: &Path, kind: &str) -> Result<Value, String> {
    let path = resolve(
        ws,
        &rel_of(ws, &output.with_extension("asset.json")),
        &[],
        true,
    )?;
    let atlas = kind == "sprite_atlas";
    let primary = if atlas { "image" } else { "model" };
    let old = if ExportStage::exists(&path)? {
        let bytes = fs::read(&path).map_err(|e| e.to_string())?;
        let old: Value = serde_json::from_slice(&bytes).map_err(|_| "unrelated manifest file")?;
        if old["kind"] != kind
            || old["schema"] != ASSET_SCHEMA
            || old["id"] != stem(output)
            || old["files"][primary]["path"] != rel_of(ws, output)
        {
            return Err("manifest belongs to another asset".into());
        }
        old
    } else {
        Value::Null
    };
    if atlas {
        let json = output.with_extension("json");
        for (key, file) in [("image", output), ("phaser_atlas", json.as_path())] {
            let entry = &old["files"][key];
            if ExportStage::exists(file)?
                && (entry["path"] != rel_of(ws, file) || *entry != file_entry(ws, file)?)
            {
                return Err(format!(
                    "refusing to overwrite unrelated file {}",
                    file.display()
                ));
            }
        }
    }
    Ok(old)
}

/// Manifest shared by every engine. `review: "pending"` means a grown-up has
/// not approved it for kid surfaces yet; game loaders should refuse pending assets on player-facing builds.
fn manifest(kind: &str, id: &str, files: Value, blender: &str, extra: Map<String, Value>) -> Value {
    let mut m = json!({
        "schema": ASSET_SCHEMA,
        "id": id,
        "kind": kind,
        "files": files,
        "coordinates": {"up": "+Y", "forward": "+Z", "units": "meters"},
        "generator": {"tool": "blender-gpu-mcp", "version": VERSION, "blender": blender},
        "review": "pending",
        "created_unix": now(),
    });
    for (k, v) in extra {
        m[k] = v;
    }
    m
}

fn phaser_atlas(image_name: &str, w: u64, h: u64, anims: &Value) -> Value {
    let mut frames = Map::new();
    for list in anims.as_object().into_iter().flat_map(|o| o.values()) {
        for f in list.as_array().into_iter().flatten() {
            let (x, y, fw, fh) = (&f["x"], &f["y"], &f["w"], &f["h"]);
            frames.insert(
                f["name"].as_str().unwrap_or("").to_string(),
                json!({"frame":{"x":x,"y":y,"w":fw,"h":fh},"rotated":false,"trimmed":false,
                       "spriteSourceSize":{"x":0,"y":0,"w":fw,"h":fh},"sourceSize":{"w":fw,"h":fh}}),
            );
        }
    }
    json!({"frames": frames, "meta": {"app": "blender-gpu-mcp", "version": VERSION, "image": image_name,
            "format": "RGBA8888", "size": {"w": w, "h": h}, "scale": "1"}})
}

// ------------------------------------------------------------- dispatch

pub struct Outcome {
    pub text: String,
    pub structured: Value,
    pub image_png: Option<Vec<u8>>,
}

fn secs(n: u64) -> Duration {
    Duration::from_secs(n)
}

/// Things from before this session that the same words could mean another of.
#[derive(Default)]
pub struct Unclear {
    /// Until it was asked which one, for a change.
    pub names: BTreeSet<String>,
    /// For a delete, which always needs the person's words.
    pub deletable: BTreeSet<String>,
    /// Their words that did not settle it, by the name they were sent for.
    pub said: BTreeMap<String, String>,
}

/// Per-connection state: the Blender bridge and tool selection.
pub struct Session {
    pub bridge: Bridge,
    pub enabled: BTreeSet<String>,
    pub fixed_tools: Option<BTreeSet<String>>,
    /// Every tool can be called, but only COMPACT_TOOLS are listed.
    pub compact: bool,
    /// Every tool can be called, listed or not. For clients that may never hear
    /// that the list changed.
    pub reach_all: bool,
    /// Journal, autosave and project notes in the workspace (None: off).
    pub durable: Option<crate::session::Durable>,
    /// Keeps other servers out of the workspace.
    pub lock: Option<crate::lock::Lock>,
    /// Set while another server has the workspace: whether to resume once it is free.
    pub wants_folder: Option<bool>,
    /// Nesting of calls (a batch step is depth 1).
    pub depth: u32,
    /// The current call got as far as Blender.
    pub reached: bool,
    /// Things from before this session that the same words could mean another of, until it was
    /// asked which one. None: not looked yet.
    pub unclear: Option<Unclear>,
    /// What the last call did, in the same words for every tool (session::receipt).
    pub receipt: Value,
    /// Precision modeling scene (created on first use, lives in the server).
    pub precise: Option<Box<sculta_core::Scene>>,
}

/// What a small model sees with --compact. The rest is one find_tools away.
pub const COMPACT_TOOLS: &[&str] = &[
    "find_tools",
    "run_tool",
    "guide",
    "list_objects",
    "scene_check",
    "render",
];

impl Session {
    pub fn new(
        bridge: Bridge,
        toolsets: &[String],
        fixed_tools: Option<BTreeSet<String>>,
    ) -> Session {
        let mut enabled: BTreeSet<String> = BTreeSet::new();
        enabled.insert("core".into());
        for t in toolsets {
            if t == "all" {
                enabled.extend(TOOLSETS.iter().map(|(n, _)| n.to_string()));
            } else if TOOLSETS.iter().any(|(n, _)| n == t) {
                enabled.insert(t.clone());
            }
        }
        Session {
            bridge,
            enabled,
            fixed_tools,
            compact: false,
            reach_all: false,
            durable: None,
            lock: None,
            wants_folder: None,
            depth: 0,
            reached: false,
            unclear: None,
            receipt: Value::Null,
            precise: None,
        }
    }

    pub fn allows(&self, tool: &Tool) -> bool {
        match &self.fixed_tools {
            Some(names) => names.contains(tool.name),
            None => self.compact || self.reach_all || self.is_on(tool),
        }
    }

    fn shows(&self, tool: &Tool) -> bool {
        if self.compact {
            COMPACT_TOOLS.contains(&tool.name)
        } else {
            self.fixed_tools.is_some() || self.is_on(tool)
        }
    }

    /// Switched on with its toolset, or by its own name.
    fn is_on(&self, tool: &Tool) -> bool {
        let named = || !TOOLSETS.iter().any(|(n, _)| *n == tool.name);
        self.enabled.contains(tool.toolset) || (self.enabled.contains(tool.name) && named())
    }

    /// A session that lists the same tools but has no scene.
    pub fn front(&self) -> Session {
        let bridge = Bridge::new(self.bridge.mode(), self.bridge.workspace().to_path_buf());
        let mut s = Session::new(bridge, &[], None);
        s.enabled = self.enabled.clone();
        s.fixed_tools = self.fixed_tools.clone();
        s.compact = self.compact;
        s.reach_all = self.reach_all;
        s
    }

    pub fn listed(&self) -> Vec<Tool> {
        all_tools()
            .into_iter()
            .filter(|t| self.allows(t) && self.shows(t))
            .collect()
    }
}

/// Round floats to 4 decimals: Blender returns values like 1.524999976158142,
/// which cost tokens and carry no meaning at asset scale.
pub fn compact(v: Value) -> Value {
    match v {
        Value::Number(n) if n.is_f64() => {
            let f = n.as_f64().unwrap_or(0.0);
            let r = (f * 10000.0).round() / 10000.0;
            if r.fract() == 0.0 && r.abs() < 1e15 {
                json!(r as i64)
            } else {
                json!(r)
            }
        }
        Value::Array(a) => Value::Array(a.into_iter().map(compact).collect()),
        Value::Object(o) => Value::Object(o.into_iter().map(|(k, v)| (k, compact(v))).collect()),
        other => other,
    }
}

/// Replace absolute workspace paths in a result with workspace-relative ones.
fn relativize(ws: &Path, v: Value) -> Value {
    let root = ws
        .canonicalize()
        .unwrap_or_else(|_| ws.to_path_buf())
        .to_string_lossy()
        .to_string();
    fn walk(root: &str, v: Value) -> Value {
        match v {
            Value::String(s) if s.starts_with(root) => Value::String(
                s[root.len()..]
                    .trim_start_matches(['/', '\\'])
                    .replace('\\', "/"),
            ),
            Value::Array(a) => Value::Array(a.into_iter().map(|x| walk(root, x)).collect()),
            Value::Object(o) => {
                Value::Object(o.into_iter().map(|(k, x)| (k, walk(root, x))).collect())
            }
            other => other,
        }
    }
    walk(&root, v)
}

pub fn simple(r: Value) -> Outcome {
    json_outcome(compact(r))
}

fn json_outcome(r: Value) -> Outcome {
    Outcome {
        text: serde_json::to_string(&r).unwrap_or_default(),
        structured: r,
        image_png: None,
    }
}

/// Run a tool with the session's safety net (journal, autosave, resume).
pub fn call(sess: &mut Session, tool: &str, args: Value) -> Result<Outcome, String> {
    crate::session::call(sess, tool, args)
}

pub fn unknown_tool(tool: &str) -> String {
    let all = all_tools();
    let mut near: Vec<&str> = crate::repair::closest(tool, all.iter().map(|t| t.name));
    let found = crate::find::tools(&tool.replace(['_', '-', '.'], " "), 3);
    near.extend(found.iter().map(|t| t.name));
    let mut seen = BTreeSet::new();
    near.retain(|n| seen.insert(*n));
    near.truncate(4);
    if near.is_empty() {
        format!("unknown tool {tool}. Search with find_tools")
    } else {
        format!(
            "unknown tool {tool}. Closest: {}. Search with find_tools",
            near.join(", ")
        )
    }
}

/// The tool a request really means, with arguments that fit it: opens
/// `run_tool` and fixes harmless argument slips. Returns what was fixed.
pub(crate) fn prepare(
    sess: &Session,
    tool: &str,
    args: Value,
) -> Result<(String, Value, Vec<String>), String> {
    let mut args = if args.is_null() { json!({}) } else { args };
    let mut name = tool.to_string();
    let mut notes = Vec::new();
    if tool == "run_tool" {
        let def = validate_access(sess, tool)?;
        if let Some(o) = args.as_object_mut() {
            // Small models often put the arguments beside the tool name.
            let mut stray = Map::new();
            if !o.contains_key("args") {
                stray = std::mem::take(o);
                for k in ["tool", "tool_name", "arguments", "parameters", "params"] {
                    if let Some(v) = stray.remove(k) {
                        o.insert(k.into(), v);
                    }
                }
            }
            if !stray.is_empty() {
                notes.push("arguments belong inside args".into());
                o.insert("args".into(), Value::Object(stray));
            }
        }
        let (mut a, more) = crate::repair::repair(tool, &def.schema, args)?;
        notes.extend(more);
        name = a["tool"].as_str().unwrap_or("").to_string();
        if name == "run_tool" {
            return Err("run_tool cannot run itself".into());
        }
        args = a["args"].take();
        if args.is_null() {
            args = json!({});
        }
    }
    let def = validate_access(sess, &name)?;
    let (args, more) = crate::repair::repair(&name, &def.schema, args)?;
    notes.extend(more);
    Ok((name, args, notes))
}

/// Run a tool as is: validation and dispatch only.
fn validate_access(sess: &Session, tool: &str) -> Result<&'static Tool, String> {
    let def = tool_defs()
        .iter()
        .find(|t| t.name == tool)
        .ok_or_else(|| unknown_tool(tool))?;
    if !sess.allows(def) {
        if sess.fixed_tools.is_some() {
            return Err(format!(
                "{tool} is outside this session's fixed --tools list"
            ));
        }
        return Err(format!(
            "{tool} is off. Turn it on first: toolsets {{\"enable\":[\"{tool}\"]}}, or everything in its toolset: {{\"enable\":[\"{}\"]}}",
            def.toolset
        ));
    }
    Ok(def)
}

pub(crate) fn validate_call(
    sess: &Session,
    tool: &str,
    args: &Value,
) -> Result<&'static Tool, String> {
    let def = validate_access(sess, tool)?;
    schema::validate(&def.schema, args, "arguments")?;
    Ok(def)
}

pub(crate) fn call_raw(sess: &mut Session, tool: &str, args: Value) -> Result<Outcome, String> {
    let args = if args.is_null() { json!({}) } else { args };
    let def = validate_call(sess, tool, &args)?;
    match tool {
        "batch" => return run_batch(sess, &args),
        "toolsets" => return toolsets(sess, &args),
        "guide" => return crate::guide::run(&args),
        "find_tools" => return crate::find::run(sess, &args),
        "job" => return Err("job cannot run inside another call".into()),
        "project" | "checkpoint" => return crate::session::run(sess, tool, &args),
        t if t.starts_with("space_") => return crate::tools_space::run(sess, tool, &args),
        t if t.starts_with("precise_") => return crate::tools_precise::run(sess, tool, &args),
        // Reject before resolving output paths creates any folders.
        "render_animation"
            if args.get("video").is_some() && args["step"].as_u64().unwrap_or(1) > 1 =>
        {
            return Err(
                "Video requires step=1 to preserve timing. Use frames for stepped image sequences."
                    .into(),
            );
        }
        _ => {}
    }
    let bridge = &mut sess.bridge;
    let ws = bridge.workspace().to_path_buf();
    let mut a = args.as_object().cloned().unwrap_or_default();

    match tool {
        "list_workspace" => {
            // ".", "./" and "./textures" mean what they mean in a terminal.
            let path = a.get("path").and_then(Value::as_str).unwrap_or("");
            let dir = match path.strip_prefix("./").unwrap_or(path) {
                "" | "." => ws.canonicalize().map_err(|e| e.to_string())?,
                r => resolve(&ws, r, &[], false)?,
            };
            let mut out = Vec::new();
            let mut stack = vec![dir];
            while let Some(d) = stack.pop() {
                for e in fs::read_dir(&d).map_err(|e| e.to_string())?.flatten() {
                    let p = e.path();
                    let ft = e.file_type().map_err(|e| e.to_string())?;
                    if ft.is_symlink() || e.file_name().to_string_lossy().starts_with('.') {
                        continue;
                    }
                    if ft.is_dir() {
                        stack.push(p);
                    } else if out.len() < 2000 {
                        out.push(json!({"path": rel_of(&ws, &p), "bytes": e.metadata().map(|m| m.len()).unwrap_or(0)}));
                    }
                }
            }
            Ok(simple(
                json!({"workspace": ws.display().to_string(), "files": out}),
            ))
        }
        "blender_status" => {
            let mut r = bridge.call("status", json!({}), secs(60))?;
            r["server"] = json!({"name": "blender-gpu-mcp", "version": VERSION, "network": "loopback only", "telemetry": false, "raw_python": false});
            Ok(simple(r))
        }
        "delete_object" => Ok(simple(bridge.call("delete", Value::Object(a), secs(60))?)),
        "join_objects" => Ok(simple(bridge.call("join", Value::Object(a), secs(120))?)),
        "import_model" => {
            let r = a["path"].as_str().unwrap().to_string();
            let p = resolve(
                &ws,
                &r,
                &[".glb", ".gltf", ".obj", ".fbx", ".stl", ".ply", ".spz"],
                false,
            )?;
            a.insert("path".into(), json!(p));
            Ok(simple(bridge.call(
                "import_model",
                Value::Object(a),
                secs(600),
            )?))
        }
        "render" => {
            let p = resolve(&ws, a["output"].as_str().unwrap(), &[".png"], true)?;
            let want_image = a
                .remove("return_image")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            a.insert("output".into(), json!(p));
            let preview = want_image.then(|| preview_path(&ws));
            match &preview {
                Some(pv) => {
                    a.insert("preview".into(), json!(pv));
                }
                None => {
                    a.remove("preview_size");
                }
            }
            let res = bridge.call("render", Value::Object(a), secs(3600));
            let read = preview.as_ref().map(|pv| {
                let b = fs::read(pv);
                let _ = fs::remove_file(pv);
                b
            });
            let mut r = res?;
            r["output"] = json!(rel_of(&ws, &p));
            if let Some(o) = r.as_object_mut() {
                o.remove("preview");
            }
            let mut out = simple(r);
            if let Some(read) = read {
                let bytes = read.map_err(|e| format!("preview: {e}"))?;
                if bytes.len() <= 4 << 20 {
                    out.image_png = Some(bytes);
                } else {
                    out.text
                        .push_str("\n(image larger than 4 MiB, not returned inline)");
                }
            }
            Ok(out)
        }
        "render_sprites" => {
            let p = resolve(&ws, a["output"].as_str().unwrap(), &[".png"], true)?;
            let b = budget(
                a.remove("budget")
                    .as_ref()
                    .and_then(Value::as_str)
                    .unwrap_or("web"),
            );
            let previous = previous_asset(&ws, &p, "sprite_atlas")?;
            let mut stage = ExportStage::new(&p)?;
            a.insert("output".into(), json!(stage.path(&p)));
            let r = bridge.call("render_sprites", Value::Object(a), secs(3600))?;
            let (w, h) = (
                r["width"].as_u64().unwrap_or(0),
                r["height"].as_u64().unwrap_or(0),
            );
            let mut problems = Vec::new();
            if w > b.atlas || h > b.atlas {
                problems.push(format!("atlas {w}x{h}, budget {} ({})", b.atlas, b.name));
            }
            let id = stem(&p);
            let json_path = p.with_extension("json");
            let image_name = p.file_name().unwrap().to_string_lossy().to_string();
            write_json(
                &stage.path(&json_path),
                &phaser_atlas(&image_name, w, h, &r["animations"]),
            )?;
            let size = r["frame_size"].as_u64().unwrap_or(0);
            let mut anims = Map::new();
            let cols = w.checked_div(size).unwrap_or(0);
            for (k, list) in r["animations"].as_object().into_iter().flatten() {
                let frames: Vec<Value> = list
                    .as_array()
                    .into_iter()
                    .flatten()
                    .map(|f| f["name"].clone())
                    .collect();
                let first = list
                    .as_array()
                    .and_then(|l| l.first())
                    .cloned()
                    .unwrap_or(Value::Null);
                let row = first["y"].as_u64().unwrap_or(0) / size.max(1);
                let start = row * cols;
                anims.insert(k.clone(), json!({"frames": frames, "grid_first": start, "grid_last": start + frames.len() as u64 - 1}));
            }
            let mut extra = Map::new();
            extra.insert("sprite".into(), json!({
                "frame_size": size, "columns": cols, "rows": h.checked_div(size).unwrap_or(0),
                "fps": r["fps"], "animations": anims,
                "bevy": "TextureAtlasLayout::from_grid(UVec2::splat(frame_size), columns, rows, None, None); indices grid_first..=grid_last",
                "phaser": "this.load.atlas(id, files.image, files.phaser_atlas); frame names are in animations.*.frames",
            }));
            extra.insert(
                "budget".into(),
                json!({"profile": b.name, "pass": problems.is_empty(), "problems": problems}),
            );
            extra.insert(
                "render".into(),
                json!({"engine": r["engine"], "device": r["device"], "seconds": r["seconds"]}),
            );
            let files = json!({"image": stage.entry(&ws, &p)?, "phaser_atlas": stage.entry(&ws, &json_path)?});
            let m = manifest(
                "sprite_atlas",
                &id,
                files,
                bridge.blender_version().unwrap_or(""),
                extra,
            );
            let mpath = p.with_extension("asset.json");
            write_json(&stage.path(&mpath), &m)?;
            // ponytail: recheck after a long render. Concurrent writers would need a workspace lock.
            if previous_asset(&ws, &p, "sprite_atlas")? != previous {
                return Err("asset changed during rendering".into());
            }
            stage.publish(&ws, &[p, json_path, mpath.clone()])?;
            Ok(simple(json!({"manifest": rel_of(&ws, &mpath), "asset": m})))
        }
        "export_model" => {
            let p = resolve(&ws, a["output"].as_str().unwrap(), &[".glb", ".gltf"], true)?;
            let b = budget(
                a.remove("budget")
                    .as_ref()
                    .and_then(Value::as_str)
                    .unwrap_or("web"),
            );
            let strict = a
                .remove("strict")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            let previous = previous_asset(&ws, &p, "model")?;
            let mut stage = ExportStage::new(&p)?;
            a.insert("output".into(), json!(stage.path(&p)));
            let r = bridge.call("export_gltf", Value::Object(a), secs(1800))?;
            let file_list = stage.files(&p)?;
            let mut total = 0u64;
            let mut entries = Vec::new();
            for f in &file_list {
                let e = stage.entry(&ws, f)?;
                total += e["bytes"].as_u64().unwrap();
                entries.push(e);
            }
            let problems = check_model(&b, &r["stats"], total);
            if strict && !problems.is_empty() {
                return Err(format!(
                    "over the {} budget, export rejected: {}",
                    b.name,
                    problems.join("; ")
                ));
            }
            let mut extra = Map::new();
            extra.insert("stats".into(), r["stats"].clone());
            extra.insert("collider".into(), r["collider"].clone());
            extra.insert(
                "budget".into(),
                json!({"profile": b.name, "pass": problems.is_empty(), "problems": problems}),
            );
            extra.insert("engines".into(), json!({
                "three": "GLTFLoader (no DRACOLoader needed); extras arrive as object.userData",
                "bevy": "asset_server.load(GltfAssetLabel::Scene(0).from_asset(path)); extras arrive as GltfExtras",
                "godot": "import the .glb directly; extras arrive as node metadata",
            }));
            let files = json!({"model": entries[0].clone(), "extra": entries[1..].to_vec()});
            let m = manifest(
                "model",
                &stem(&p),
                files,
                bridge.blender_version().unwrap_or(""),
                extra,
            );
            let mpath = p.with_extension("asset.json");
            write_json(&stage.path(&mpath), &m)?;
            if previous_asset(&ws, &p, "model")? != previous {
                return Err("asset changed during export".into());
            }
            let mut destinations = vec![];
            for (f, entry) in file_list.iter().zip(&entries).skip(1) {
                if ExportStage::exists(f)? {
                    let current = file_entry(&ws, f)?;
                    // Identical bytes do not grant another model ownership of this path.
                    if !previous["files"]["extra"]
                        .as_array()
                        .is_some_and(|v| v.contains(&current))
                    {
                        return Err(format!(
                            "refusing to overwrite unrelated file {}",
                            f.display()
                        ));
                    }
                    if current == *entry {
                        continue;
                    }
                }
                destinations.push(f.clone());
            }
            destinations.extend([p, mpath.clone()]);
            stage.publish(&ws, &destinations)?;
            let mut out = json!({"manifest": rel_of(&ws, &mpath), "asset": m});
            if let Some(w) = r.get("warnings") {
                out["warnings"] = w.clone();
            }
            Ok(simple(out))
        }
        _ => {
            for p in def.paths {
                if let Some(r) = a.get(p.key).and_then(Value::as_str) {
                    let abs = resolve(&ws, r, p.exts, p.output)?;
                    a.insert(p.key.into(), json!(abs));
                }
            }
            // A tool with return_image writes a small copy for the model to look at.
            let shown = (a.remove("return_image") == Some(json!(true))).then(|| preview_path(&ws));
            if let Some(p) = &shown {
                a.insert("preview".into(), json!(p));
            }
            let r = bridge.call(def.op, Value::Object(a), secs(def.timeout_s));
            let picture = shown.map(|p| {
                let b = fs::read(&p);
                let _ = fs::remove_file(&p);
                b
            });
            let mut r = relativize(&ws, r?);
            if let Some(b) = picture {
                if let Some(o) = r.as_object_mut() {
                    o.remove("preview");
                }
                let mut out = simple(r);
                out.image_png = Some(b.map_err(|e| format!("preview: {e}"))?);
                return Ok(out);
            }
            if tool == "render_animation" {
                if let Some(divisor) = r.get("fps_base").cloned() {
                    let mut compacted = compact(r);
                    compacted["fps_base"] = divisor;
                    return Ok(json_outcome(compacted));
                }
            }
            Ok(simple(r))
        }
    }
}

/// A one-off file under the workspace's private `.bgmcp-previews` folder,
/// which client paths can never name.
fn preview_path(ws: &Path) -> PathBuf {
    let dir = ws.join(".bgmcp-previews");
    let _ = fs::create_dir_all(&dir);
    let mut n = [0u8; 8];
    let _ = getrandom::getrandom(&mut n);
    let id: String = n.iter().map(|b| format!("{b:02x}")).collect();
    dir.join(format!("{id}.png"))
}

fn run_batch(sess: &mut Session, args: &Value) -> Result<Outcome, String> {
    let stop = args
        .get("stop_on_error")
        .and_then(Value::as_bool)
        .unwrap_or(true);
    let atomic = args.get("atomic").and_then(Value::as_bool).unwrap_or(false);
    let steps = args["steps"].as_array().cloned().unwrap_or_default();
    let is_batch = |s: &Value| {
        s["tool"] == "batch" || (s["tool"] == "run_tool" && s["args"]["tool"] == "batch")
    };
    if steps.iter().any(is_batch) {
        return Err("a batch cannot contain another batch".into());
    }
    if atomic
        && steps
            .iter()
            .flat_map(|s| [&s["tool"], &s["args"]["tool"]])
            .any(|t| matches!(t.as_str(), Some("asset_publish" | "shot_publish")))
    {
        return Err("publish tools cannot run in a scene-rollback batch".into());
    }
    let began = crate::session::step(sess);
    if atomic {
        crate::session::save_point(sess, "_batch")
            .map_err(|e| format!("could not save a restore point, nothing ran: {e}"))?;
    }
    let mut lines = Vec::new();
    let mut results = Vec::new();
    let mut told = std::collections::HashSet::new();
    let mut failed = 0;
    let failures = sess.bridge.connection_failures;
    let n = steps.len();
    for (i, step) in steps.iter().enumerate() {
        let tool = step["tool"].as_str().unwrap_or("");
        sess.bridge.report(&format!("step {}/{n} {tool}", i + 1));
        match call(sess, tool, step.get("args").cloned().unwrap_or(Value::Null)) {
            Ok(out) => {
                let mut line = format!("{i} ok {tool}");
                let short = if tool == "checkpoint" {
                    out.text.lines().next().unwrap_or("").to_string() // names what was saved or restored
                } else {
                    short_summary(&out.structured)
                };
                if !short.is_empty() {
                    line.push(' ');
                    line.push_str(&short);
                }
                lines.push(line);
                for said in asks_attention(&out.structured) {
                    if told.insert(said.clone()) {
                        lines.push(format!("  {said}"));
                    }
                }
                results.push(json!({"ok": true}));
            }
            Err(e) => {
                failed += 1;
                lines.push(format!("{i} ERR {tool}: {e}"));
                results.push(json!({"ok": false, "error": e}));
                if atomic {
                    break;
                }
                if stop || sess.bridge.connection_failures != failures {
                    lines.push("stopped".into());
                    return Err(lines.join("\n"));
                }
            }
        }
    }
    if atomic && failed > 0 {
        if sess.bridge.is_live() && sess.bridge.connection_failures != failures {
            lines.push(
                "ROLLBACK SKIPPED: the live connection changed. Inspect the open scene.".into(),
            );
            return Err(lines.join("\n"));
        }
        match crate::session::roll_back(sess, "_batch", began) {
            Ok(files) => lines.push(format!(
                "rolled back: the scene is as it was before the batch{files}"
            )),
            Err(e) => lines.push(format!("ROLLBACK FAILED ({e}): inspect the scene")),
        }
        return Err(lines.join("\n"));
    }
    Ok(Outcome {
        text: lines.join("\n"),
        structured: json!({"steps": results, "failed": failed}),
        image_png: None,
    })
}

/// What a step's answer says besides its result, such as "it goes into Jar 3". Without
/// these lines a model that works in batches reports success over a visible mistake.
fn asks_attention(v: &Value) -> Vec<String> {
    let keys = [
        "warning",
        "size_change",
        "tipped",
        "runs_into",
        "left_behind",
        "keyed",
        "note",
        "look_note",
        "moved_in_picture",
        "color_note",
    ];
    keys.iter()
        .filter_map(|k| Some(format!("{k}: {}", v.get(*k)?.as_str()?)))
        .collect()
}

/// A few key fields of a result, for one-line batch reports.
fn short_summary(v: &Value) -> String {
    let mut parts = Vec::new();
    for k in [
        "name", "output", "material", "manifest", "seconds", "frames", "count",
    ] {
        if let Some(x) = v.get(k) {
            match x {
                Value::String(s) => parts.push(format!("{k}={s}")),
                Value::Number(n) => parts.push(format!("{k}={n}")),
                _ => {}
            }
        }
    }
    // Health warnings (mesh_info, boolean, export_model) must reach the model even in a batch.
    if let Some(Value::Array(ws)) = v.get("warnings") {
        for w in ws.iter().filter_map(Value::as_str) {
            parts.push(format!("WARNING: {w}"));
        }
    }
    parts.join(" ")
}

fn toolsets(sess: &mut Session, args: &Value) -> Result<Outcome, String> {
    let names = |key: &str| -> Vec<String> {
        args.get(key)
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
            .filter_map(Value::as_str)
            .map(str::to_string)
            .collect()
    };
    let (enable, disable) = (names("enable"), names("disable"));
    // Validate everything before changing anything.
    let unknown: Vec<&String> = enable
        .iter()
        .chain(&disable)
        .filter(|t| {
            !TOOLSETS.iter().any(|(n, _)| n == t) && !tool_defs().iter().any(|d| d.name == **t)
        })
        .collect();
    if !unknown.is_empty() {
        let known: Vec<&str> = TOOLSETS.iter().map(|(n, _)| *n).collect();
        return Err(format!(
            "unknown toolset(s) {unknown:?}; known: {}",
            known.join(", ")
        ));
    }
    let all = all_tools();
    if !enable.is_empty() || !disable.is_empty() {
        let before: Vec<&str> = all
            .iter()
            .filter(|t| sess.is_on(t))
            .map(|t| t.name)
            .collect();
        sess.enabled.extend(enable);
        for t in disable.iter().filter(|t| *t != "core") {
            sess.enabled.remove(t);
        }
        // Only what changed: every line here is read again with every later call.
        let now: Vec<&str> = all
            .iter()
            .filter(|t| sess.is_on(t))
            .map(|t| t.name)
            .collect();
        let but = |a: &[&str], b: &[&str]| -> Vec<String> {
            a.iter()
                .filter(|t| !b.contains(t))
                .map(|t| t.to_string())
                .collect()
        };
        return Ok(simple(json!({
            "turned_on": but(&now, &before), "turned_off": but(&before, &now),
            "on": sess.enabled, "note": "toolsets without arguments lists them all"
        })));
    }
    let list: Vec<Value> = TOOLSETS
        .iter()
        .map(|(n, d)| json!({"name": n, "enabled": sess.enabled.contains(*n), "tools": all.iter().filter(|t| t.toolset == *n).count(), "about": d}))
        .collect();
    Ok(simple(json!({"toolsets": list})))
}

pub fn image_content(png: &[u8]) -> Value {
    json!({"type": "image", "mimeType": "image/png", "data": base64::engine::general_purpose::STANDARD.encode(png)})
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn nested_batch_rejected_before_changing_toolsets() {
        for stop in [false, true] {
            let mode = crate::bridge::Mode::Live { port: 0 };
            let mut sess = Session::new(Bridge::new(mode, std::env::temp_dir()), &[], None);
            let args = json!({"stop_on_error":stop, "steps":[
                {"tool":"toolsets","args":{"enable":["uv"]}},
                {"tool":"batch","args":{"steps":[{"tool":"blender_status"}]}},
                {"tool":"toolsets","args":{"enable":["animation"]}}
            ]});
            let error = call(&mut sess, "batch", args).err().unwrap();
            assert!(error.contains("cannot contain another batch"), "{error}");
            assert_eq!(sess.enabled, BTreeSet::from(["core".into()]), "stop={stop}");
        }
    }

    #[test]
    fn a_single_tool_can_be_turned_on() {
        let mode = crate::bridge::Mode::Live { port: 0 };
        let mut sess = Session::new(Bridge::new(mode, std::env::temp_dir()), &[], None);
        let mut ask = |args: Value| {
            let said = call(&mut sess, "toolsets", args).ok().unwrap().structured;
            let mut on: Vec<&str> = sess.listed().iter().map(|t| t.name).collect();
            on.retain(|n| {
                tool_defs()
                    .iter()
                    .any(|t| t.name == *n && t.toolset != "core")
            });
            (said, on)
        };
        let (said, on) = ask(json!({"enable":["show_picture"]}));
        assert_eq!(on, ["show_picture"]);
        assert_eq!(said["turned_on"], json!(["show_picture"]));
        let (said, on) = ask(json!({"enable":["surface"],"disable":["show_picture"]}));
        assert!(on.len() > 3 && said["turned_on"].as_array().unwrap().len() == on.len() - 1);
        assert_eq!(ask(json!({"disable":["surface"]})).1, Vec::<&str>::new());
        // "render" is a core tool and a toolset: the toolset is meant.
        assert!(ask(json!({"enable":["render"]})).1.contains(&"camera_lens"));
    }

    #[test]
    fn a_dot_is_the_workspace() {
        let ws = std::env::temp_dir().join(format!("bgmcp-dot-{}", std::process::id()));
        fs::create_dir_all(ws.join("textures")).unwrap();
        fs::write(ws.join("textures/a.png"), "x").unwrap();
        let mode = crate::bridge::Mode::Live { port: 0 };
        let mut sess = Session::new(Bridge::new(mode, ws.clone()), &[], None);
        for path in ["", ".", "./", "textures", "./textures", "textures/"] {
            let r = call(&mut sess, "list_workspace", json!({ "path": path }));
            assert_eq!(
                r.ok().unwrap().structured["files"][0]["path"],
                "textures/a.png",
                "{path}"
            );
        }
        for path in ["..", "./..", "/", "./.bgmcp"] {
            assert!(call(&mut sess, "list_workspace", json!({ "path": path })).is_err());
        }
        assert!(resolve(&ws, ".", &[], true).is_err());
        let _ = fs::remove_dir_all(ws);
    }

    #[test]
    fn compact_rounds_float_noise() {
        let v = compact(json!({"a": 0.30000001192092896, "b": 2.0, "c": [1.23456789], "d": "x"}));
        assert_eq!(v, json!({"a": 0.3, "b": 2, "c": [1.2346], "d": "x"}));
    }

    #[test]
    fn relativize_hides_the_workspace_path() {
        let ws = std::env::temp_dir().join(format!("bgmcp-rel-{}", std::process::id()));
        fs::create_dir_all(&ws).unwrap();
        let abs = ws.canonicalize().unwrap().join("models/a.glb");
        let v = relativize(&ws, json!({"out": abs.to_string_lossy(), "n": 1}));
        assert_eq!(v, json!({"out": "models/a.glb", "n": 1}));
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn every_tool_belongs_to_a_known_toolset() {
        assert!(all_tools()
            .iter()
            .all(|t| TOOLSETS.iter().any(|(n, _)| *n == t.toolset)));
    }

    #[test]
    fn paths_stay_inside_the_workspace() {
        let ws = std::env::temp_dir().join(format!("bgmcp-ws-{}", std::process::id()));
        fs::create_dir_all(&ws).unwrap();
        assert!(resolve(&ws, "models/a.glb", &[".glb"], true).is_ok());
        for bad in [
            "../a.glb",
            "/etc/a.glb",
            "a/../../b.glb",
            "C:/x.glb",
            "a\\b.glb",
            "./a.glb",
            ".bgmcp/a.glb",
        ] {
            assert!(
                resolve(&ws, bad, &[".glb"], true).is_err(),
                "{bad} should be refused"
            );
        }
        assert!(resolve(&ws, "a.png", &[".glb"], true).is_err());
        assert!(resolve(&ws, "missing.glb", &[".glb"], false).is_err());
        #[cfg(unix)]
        {
            let link = ws.join("out");
            let _ = fs::remove_file(&link);
            std::os::unix::fs::symlink("/tmp", &link).unwrap();
            assert!(
                resolve(&ws, "out/x.glb", &[".glb"], true).is_err(),
                "symlinked folder escapes"
            );
        }
        fs::remove_dir_all(&ws).ok();
    }

    #[test]
    fn every_tool_schema_is_a_closed_object() {
        for t in all_tools() {
            assert_eq!(t.schema["type"], "object", "{}", t.name);
            assert_eq!(t.schema["additionalProperties"], false, "{}", t.name);
        }
    }

    #[test]
    fn failed_manifest_move_restores_old_generation() {
        let dir = std::env::temp_dir().join(crate::config::random_token());
        fs::create_dir(&dir).unwrap();
        let old = dir.join("box.glb");
        let manifest = dir.join("box.asset.json");
        fs::write(&old, "old").unwrap();
        fs::write(&manifest, "metadata").unwrap();
        let mut stage = ExportStage::new(&old).unwrap();
        fs::write(stage.path(&old), "new").unwrap();
        // Missing staged manifest forces a failure after the model has moved.
        assert!(stage
            .publish(&dir, &[old.clone(), manifest.clone()])
            .is_err());
        assert_eq!(fs::read(&old).unwrap(), b"old");
        assert_eq!(fs::read(&manifest).unwrap(), b"metadata");
        drop(stage);
        assert_eq!(fs::read_dir(&dir).unwrap().count(), 2);
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn failed_atlas_publication_restores_all_three_files_and_allows_retry() {
        let dir = std::env::temp_dir().join(crate::config::random_token());
        fs::create_dir(&dir).unwrap();
        let files = ["hero.png", "hero.json", "hero.asset.json"].map(|name| dir.join(name));
        let mut stage = ExportStage::new(&files[0]).unwrap();
        for path in &files {
            fs::write(path, path.file_name().unwrap().as_encoded_bytes()).unwrap();
        }
        // A missing manifest forces the last move to fail after both other files changed.
        for path in &files[..2] {
            fs::write(stage.path(path), "new").unwrap();
        }
        assert!(stage.publish(&dir, &files).is_err());
        for path in &files {
            assert_eq!(
                fs::read(path).unwrap(),
                path.file_name().unwrap().as_encoded_bytes()
            );
        }
        fs::write(stage.path(&files[2]), "new manifest").unwrap();
        stage.publish(&dir, &files).unwrap();
        assert_eq!(fs::read(&files[0]).unwrap(), b"new");
        assert_eq!(fs::read(&files[1]).unwrap(), b"new");
        assert_eq!(fs::read(&files[2]).unwrap(), b"new manifest");
        drop(stage);
        assert_eq!(fs::read_dir(&dir).unwrap().count(), 4); // and .bgmcp
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn phone_budget_includes_the_limits() {
        let b = budget("phone");
        let mut stats = json!({"triangles":15000,"materials":8,"textures":[[1024,1024]]});
        assert!(check_model(&b, &stats, 3_145_728).is_empty());
        stats["triangles"] = json!(15001);
        stats["materials"] = json!(9);
        stats["textures"] = json!([[2048, 1024], [512, 2048], [501, 1024]]);
        assert_eq!(
            check_model(&b, &stats, 3_145_729),
            [
                "15001 triangles, budget 15000 (phone)",
                "3145729 bytes, budget 3145728 (phone)",
                "9 materials, budget 8 (phone)",
                "texture 2048x1024, budget 1024 (phone)",
                "texture 512x2048, budget 1024 (phone)",
                "texture 501x1024 is not a power of two (mipmaps on older WebGL)",
            ]
        );
    }

    #[test]
    fn budgets_flag_heavy_models() {
        let stats = json!({"triangles": 20000, "materials": 2, "textures": [[3000, 3000]]});
        let p = check_model(&budget("phone"), &stats, 1000);
        assert!(p.iter().any(|x| x.contains("triangles")));
        assert!(p.iter().any(|x| x.contains("texture 3000x3000")));
        assert!(check_model(
            &budget("desktop"),
            &json!({"triangles": 20000, "materials": 2, "textures": []}),
            1000
        )
        .is_empty());
    }
}
