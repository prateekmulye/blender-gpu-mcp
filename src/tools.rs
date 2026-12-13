//! MCP tools: schemas, workspace path checks, budgets and asset manifests.

use std::fs;
use std::path::{Component, Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use base64::Engine as _;
use serde_json::{json, Map, Value};

use crate::bridge::{sha256_hex, Bridge};
use crate::schema;

pub const VERSION: &str = env!("CARGO_PKG_VERSION");

fn vec3(desc: &str) -> Value {
    json!({"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":-10000,"maximum":10000},"description":desc})
}
fn rgba(desc: &str) -> Value {
    json!({"type":"array","minItems":4,"maxItems":4,"items":{"type":"number","minimum":0,"maximum":1},"description":desc})
}
fn name(desc: &str) -> Value {
    json!({"type":"string","minLength":1,"maxLength":63,"description":desc})
}
fn rel(desc: &str) -> Value {
    json!({"type":"string","minLength":1,"maxLength":240,"description":format!("{desc} Relative to the workspace folder.")})
}
fn unit(desc: &str) -> Value {
    json!({"type":"number","minimum":0,"maximum":1,"description":desc})
}
fn obj(props: Value, required: &[&str]) -> Value {
    json!({"type":"object","additionalProperties":false,"properties":props,"required":required})
}

pub struct Tool {
    pub name: &'static str,
    pub description: &'static str,
    pub schema: Value,
    pub read_only: bool,
}

pub fn tools() -> Vec<Tool> {
    let t = |name, description, schema, read_only| Tool {
        name,
        description,
        schema,
        read_only,
    };
    vec![
        t("blender_status", "Blender version, platform, workspace folder and detected features (for example Gaussian splat import in Blender 5.3).", obj(json!({}), &[]), true),
        t("gpu_info", "Pick the fastest Cycles device: Metal on Apple Silicon, then OptiX, CUDA, HIP or oneAPI. Falls back to CPU unless prefer is gpu.",
          obj(json!({"prefer":{"type":"string","enum":["auto","gpu","cpu"]}}), &[]), true),
        t("reset_scene", "Start an empty scene (metric units, empty world).", obj(json!({}), &[]), false),
        t("list_objects", "List objects with transforms, materials and modifiers.", obj(json!({}), &[]), true),
        t("add_primitive", "Add a mesh primitive. Sizes are meters; +Z is up in Blender and becomes +Y in exported glTF.",
          obj(json!({"kind":{"type":"string","enum":["cube","uv_sphere","ico_sphere","cylinder","cone","torus","plane","monkey"]},
                     "name":name("Unique object name."),"size":{"type":"number","minimum":0.001,"maximum":1000},
                     "segments":{"type":"integer","minimum":3,"maximum":256},
                     "location":vec3("x, y, z in meters."),"rotation_deg":vec3("Euler rotation in degrees."),"scale":vec3("Scale factors.")}), &["kind","name"]), false),
        t("transform", "Move, rotate or scale an object. apply bakes rotation and scale into the mesh.",
          obj(json!({"name":name("Object name."),"location":vec3("Meters."),"rotation_deg":vec3("Degrees."),"scale":vec3("Factors."),"apply":{"type":"boolean"}}), &["name"]), false),
        t("delete_object", "Delete an object.", obj(json!({"name":name("Object name.")}), &["name"]), false),
        t("join_objects", "Join mesh objects into one (fewer draw calls in game engines).",
          obj(json!({"names":{"type":"array","minItems":2,"maxItems":256,"items":name("Object name.")},"into":name("Name for the joined object.")}), &["names"]), false),
        t("shade", "Flat, smooth or auto-smooth shading.",
          obj(json!({"name":name("Object name."),"mode":{"type":"string","enum":["smooth","flat","auto"]},"angle_deg":{"type":"number","minimum":0,"maximum":180}}), &["name","mode"]), false),
        t("set_material", "Give an object a Principled BSDF material. Base color, metallic, roughness, emission, alpha and transmission export to glTF; dispersion, thin wall, thin film, coat and sheen are used where this Blender has them.",
          obj(json!({"name":name("Object name."),"material":name("Material name."),"base_color":rgba("Linear RGBA 0..1."),
                     "metallic":unit("0..1"),"roughness":unit("0..1"),"alpha":unit("0..1"),"transmission":unit("0..1"),
                     "emission_color":rgba("Linear RGBA."),"emission_strength":{"type":"number","minimum":0,"maximum":1000},
                     "dispersion":unit("Transmission dispersion scale."),"thin_wall":unit("0 or 1."),"diffuse_roughness":unit("0..1"),
                     "thin_film_thickness":{"type":"number","minimum":0,"maximum":100000,"description":"Nanometers (iridescence)."},
                     "coat":unit("Clearcoat weight."),"sheen":unit("Sheen weight.")}), &["name"]), false),
        t("add_modifier", "Add a bounded modifier (bevel, subdivision, solidify, array, mirror, decimate, weld, triangulate). apply bakes it.",
          obj(json!({"name":name("Object name."),"kind":{"type":"string","enum":["bevel","subdivision","solidify","array","mirror","decimate","weld","triangulate"]},
                     "width":{"type":"number","minimum":0,"maximum":10},"segments":{"type":"integer","minimum":1,"maximum":16},
                     "levels":{"type":"integer","minimum":0,"maximum":4},"thickness":{"type":"number","minimum":-10,"maximum":10},
                     "count":{"type":"integer","minimum":1,"maximum":256},"offset":vec3("Relative offset."),
                     "axis":{"type":"string","enum":["x","y","z"]},"ratio":{"type":"number","minimum":0.01,"maximum":1},
                     "distance":{"type":"number","minimum":0,"maximum":1},"apply":{"type":"boolean"}}), &["name","kind"]), false),
        t("add_light", "Add a sun, point, area or spot light.",
          obj(json!({"kind":{"type":"string","enum":["sun","point","area","spot"]},"name":name("Light name."),
                     "energy":{"type":"number","minimum":0,"maximum":1000000},"color":{"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":1}},
                     "location":vec3("Meters."),"rotation_deg":vec3("Degrees.")}), &["kind","name"]), false),
        t("set_camera", "Place the scene camera and aim it at a target.",
          obj(json!({"projection":{"type":"string","enum":["perspective","orthographic"]},"location":vec3("Meters."),"target":vec3("Point to look at."),
                     "lens_mm":{"type":"number","minimum":1,"maximum":5000},"ortho_scale":{"type":"number","minimum":0.01,"maximum":10000}}), &[]), false),
        t("set_world", "Set the background color and light strength.",
          obj(json!({"color":{"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":1}},"strength":{"type":"number","minimum":0,"maximum":100}}), &[]), false),
        t("import_model", "Import a model from the workspace (.glb, .gltf, .obj, .fbx, .stl, .ply). .spz, or .ply with as_splat, uses Blender 5.3's Gaussian splat importer.",
          obj(json!({"path":rel("Model file."),"as_splat":{"type":"boolean"}}), &["path"]), false),
        t("render", "Render the scene to a PNG in the workspace. Cycles uses the GPU when one is available (Metal on Apple Silicon). return_image shows the result to you.",
          obj(json!({"output":rel("PNG path."),"engine":{"type":"string","enum":["cycles","eevee","workbench"]},"device":{"type":"string","enum":["auto","gpu","cpu"]},
                     "samples":{"type":"integer","minimum":1,"maximum":4096},"width":{"type":"integer","minimum":16,"maximum":4096},"height":{"type":"integer","minimum":16,"maximum":4096},
                     "transparent":{"type":"boolean"},"denoise":{"type":"boolean"},"return_image":{"type":"boolean"}}), &["output"]), false),
        t("render_sprites", "Render mesh objects from 1, 4 or 8 directions over a frame range into one transparent sprite atlas PNG, plus a Phaser atlas JSON and a zibble asset manifest with a Bevy-ready grid layout.",
          obj(json!({"output":rel("Atlas PNG path."),"objects":{"type":"array","maxItems":64,"items":name("Object name.")},
                     "directions":{"type":"integer","enum":[1,4,8]},"frame_size":{"type":"integer","minimum":16,"maximum":512},
                     "frame_start":{"type":"integer","minimum":-100000,"maximum":100000},"frame_end":{"type":"integer","minimum":-100000,"maximum":100000},
                     "frame_step":{"type":"integer","minimum":1,"maximum":100},"elevation_deg":{"type":"number","minimum":0,"maximum":90},
                     "animation":name("Animation name, for example walk."),"margin":{"type":"number","minimum":1,"maximum":3},
                     "engine":{"type":"string","enum":["cycles","eevee","workbench"]},"device":{"type":"string","enum":["auto","gpu","cpu"]},
                     "samples":{"type":"integer","minimum":1,"maximum":1024},"budget":{"type":"string","enum":["phone","web","desktop"]}}), &["output"]), false),
        t("export_model", "Export a GLB (or .gltf) for three.js, Bevy or Godot: +Y up, meters, modifiers applied, no Draco (none of the engines needs a decoder). Writes <name>.asset.json with SHA-256, stats and a budget check. collider adds a collider hint in glTF node extras.",
          obj(json!({"output":rel(".glb or .gltf path."),"objects":{"type":"array","maxItems":256,"items":name("Object name.")},
                     "animations":{"type":"boolean"},"cameras":{"type":"boolean"},"lights":{"type":"boolean"},
                     "texture_format":{"type":"string","enum":["AUTO","JPEG","WEBP","NONE"]},
                     "collider":{"type":"string","enum":["none","convex","trimesh","box"]},
                     "budget":{"type":"string","enum":["phone","web","desktop"]},"strict":{"type":"boolean","description":"Delete the export and fail if it is over budget."}}), &["output"]), false),
        t("keyframe", "Key an object's location, rotation or scale at a frame. Exports as a glTF animation clip (three.js AnimationMixer, Bevy AnimationPlayer) and drives sprite frames.",
          obj(json!({"name":name("Object name."),"frame":{"type":"integer","minimum":0,"maximum":100000},"location":vec3("Meters."),
                     "rotation_deg":vec3("Degrees."),"scale":vec3("Factors."),"interpolation":{"type":"string","enum":["LINEAR","BEZIER","CONSTANT"]}}), &["name","frame"]), false),
        t("set_timeline", "Set the frame range and frames per second.",
          obj(json!({"frame_start":{"type":"integer","minimum":0,"maximum":100000},"frame_end":{"type":"integer","minimum":0,"maximum":110000},"fps":{"type":"integer","minimum":1,"maximum":240}}), &[]), false),
        t("save_blend", "Save a copy of the scene as a .blend in the workspace.", obj(json!({"output":rel(".blend path.")}), &["output"]), false),
        t("list_workspace", "List files in the workspace folder (or a subfolder).", obj(json!({"path":rel("Subfolder.")}), &[]), true),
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
        let parent = full.parent().ok_or("bad path")?;
        fs::create_dir_all(parent).map_err(|e| format!("cannot create folder: {e}"))?;
        let cp = parent.canonicalize().map_err(|e| e.to_string())?;
        if !cp.starts_with(&ws) {
            return Err("path leaves the workspace".into());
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

/// Manifest shared by every engine. `review: "pending"` means a grown-up has
/// not approved it for kid surfaces yet; game loaders should refuse pending assets on player-facing builds.
fn manifest(kind: &str, id: &str, files: Value, blender: &str, extra: Map<String, Value>) -> Value {
    let mut m = json!({
        "schema": "bgmcp.asset/1",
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

pub fn call(bridge: &mut Bridge, tool: &str, args: Value) -> Result<Outcome, String> {
    let def = tools()
        .into_iter()
        .find(|t| t.name == tool)
        .ok_or_else(|| format!("unknown tool {tool}"))?;
    let args = if args.is_null() { json!({}) } else { args };
    schema::validate(&def.schema, &args, "arguments")?;
    let ws = bridge.workspace().to_path_buf();
    let mut a = args.as_object().cloned().unwrap_or_default();
    let simple = |r: Value| Outcome {
        text: serde_json::to_string_pretty(&r).unwrap_or_default(),
        structured: r,
        image_png: None,
    };

    match tool {
        "list_workspace" => {
            let dir = match a.get("path").and_then(Value::as_str) {
                Some(r) => resolve(&ws, r, &[], false)?,
                None => ws.canonicalize().map_err(|e| e.to_string())?,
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
        "save_blend" => {
            let p = resolve(&ws, a["output"].as_str().unwrap(), &[".blend"], true)?;
            a.insert("output".into(), json!(p));
            let mut r = bridge.call("save_blend", Value::Object(a), secs(300))?;
            r["output"] = json!(rel_of(&ws, &p));
            Ok(simple(r))
        }
        "render" => {
            let p = resolve(&ws, a["output"].as_str().unwrap(), &[".png"], true)?;
            let want_image = a
                .remove("return_image")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            a.insert("output".into(), json!(p));
            let mut r = bridge.call("render", Value::Object(a), secs(3600))?;
            r["output"] = json!(rel_of(&ws, &p));
            let mut out = simple(r);
            if want_image {
                let bytes = fs::read(&p).map_err(|e| e.to_string())?;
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
            a.insert("output".into(), json!(p));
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
                &json_path,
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
            let files = json!({"image": file_entry(&ws, &p)?, "phaser_atlas": file_entry(&ws, &json_path)?});
            let m = manifest(
                "sprite_atlas",
                &id,
                files,
                bridge.blender_version().unwrap_or(""),
                extra,
            );
            let mpath = p.with_extension("asset.json");
            write_json(&mpath, &m)?;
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
            a.insert("output".into(), json!(p));
            let r = bridge.call("export_gltf", Value::Object(a), secs(1800))?;
            let mut file_list = vec![p.clone()];
            if p.extension()
                .map(|e| e.eq_ignore_ascii_case("gltf"))
                .unwrap_or(false)
            {
                let bin = p.with_extension("bin");
                if bin.exists() {
                    file_list.push(bin);
                }
            }
            let mut total = 0u64;
            let mut entries = Vec::new();
            for f in &file_list {
                let e = file_entry(&ws, f)?;
                total += e["bytes"].as_u64().unwrap_or(0);
                entries.push(e);
            }
            let problems = check_model(&b, &r["stats"], total);
            if strict && !problems.is_empty() {
                for f in &file_list {
                    let _ = fs::remove_file(f);
                }
                return Err(format!(
                    "over the {} budget, export removed: {}",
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
            write_json(&mpath, &m)?;
            Ok(simple(json!({"manifest": rel_of(&ws, &mpath), "asset": m})))
        }
        other => {
            let op = match other {
                "gpu_info" | "reset_scene" | "list_objects" | "add_primitive" | "transform"
                | "shade" | "set_material" | "add_modifier" | "add_light" | "set_camera"
                | "set_world" | "keyframe" | "set_timeline" => other,
                _ => return Err(format!("unknown tool {other}")),
            };
            Ok(simple(bridge.call(op, Value::Object(a), secs(300))?))
        }
    }
}

pub fn image_content(png: &[u8]) -> Value {
    json!({"type": "image", "mimeType": "image/png", "data": base64::engine::general_purpose::STANDARD.encode(png)})
}

#[cfg(test)]
mod tests {
    use super::*;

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
        for t in tools() {
            assert_eq!(t.schema["type"], "object", "{}", t.name);
            assert_eq!(t.schema["additionalProperties"], false, "{}", t.name);
        }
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
