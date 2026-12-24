//! Precision toolset: hard-surface and CAD-style modeling in the server process.
//!
//! The kernel is an in-tree fork of Sculta (GPL-3.0-or-later, see crates/NOTICE.md):
//! exact booleans, bevels, shells, patterns and lints run in Rust in milliseconds,
//! without starting Blender. `precise_place` (or `place: true`) then puts the
//! finished parts into the Blender scene as plain meshes, so every other toolset
//! (materials, UVs, render, export, animation) works on them as usual.
//!
//! Safety: scripts can only read mesh files inside the workspace (no hidden
//! folders), every output path goes through [`resolve`], and the kernel never
//! starts processes or opens sockets.

use std::path::Path;
use std::sync::OnceLock;
use std::time::Instant;

use sculta_core::{LintOptions, Scene};
use sculta_lang::{eval_script, spec_topic, Dialect, SPEC_PIPE};
use serde_json::{json, Value};

use crate::tools::{name, obj, rel, resolve, Outcome, Session, Tool};

const VIEWS: &[&str] = &["iso", "quad", "front", "back", "right", "left", "top"];
const EXPORT_EXTS: &[&str] = &[
    ".glb", ".obj", ".stl", ".3mf", ".step", ".stp", ".svg", ".png",
];
const MAX_CODE: usize = 64 * 1024;

/// Tools that run in the server only: they never start or call Blender.
pub const NO_BLENDER: &[&str] = &[
    "precise_model",
    "precise_inspect",
    "precise_tx",
    "precise_export",
];

fn model_description() -> &'static str {
    static D: OnceLock<String> = OnceLock::new();
    D.get_or_init(|| {
        format!(
            "Build hard-surface/CAD parts in milliseconds with the in-server precision kernel (no Blender start). \
             Each statement adds or edits a named part; parts persist across calls. strict (default true) rolls back \
             a script that breaks watertightness. place=true puts the parts in Blender as meshes (replacing same names); \
             preview=true returns an instant image. Lint problems (overlaps, floating parts, slivers) are reported.\n{SPEC_PIPE}"
        )
    })
}

fn view() -> Value {
    json!({"type":"string","enum":VIEWS,"description":"Preview view (default iso; quad = 4 views)."})
}
fn size() -> Value {
    json!({"type":"integer","minimum":64,"maximum":1024,"description":"Preview size in pixels (default 384)."})
}

pub fn tools() -> Vec<Tool> {
    let mut model = Tool::new(
        "precision",
        "precise_model",
        "Build hard-surface/CAD parts in the server.",
        obj(
            json!({
                "code": {"type":"string","minLength":1,"maxLength":MAX_CODE,"description":"Script (see the language summary above)."},
                "strict": {"type":"boolean","description":"Roll back the whole script if a part stops being watertight (default true)."},
                "place": {"type":"boolean","description":"Also put the parts in Blender now (default false: place once when done)."},
                "preview": {"type":"boolean","description":"Return a preview image of the result."},
                "part": name("Preview only this part (default: all parts)."),
                "view": view(),
                "size": size()
            }),
            &["code"],
        ),
    );
    model.description = model_description();
    vec![
        model,
        Tool::new("precision", "precise_inspect", "Precision scene facts: all parts (bbox, volume, watertight), one part's features (holes, bosses, planes), a full lint (contacts, overlaps, floating parts, defects), or a language topic.", obj(json!({
            "part": name("Part to describe."),
            "lint": {"type":"boolean","description":"Full assembly lint."},
            "topic": {"type":"string","enum":["deform","curves","uv","normals","remesh","scene"],"description":"Language reference topic."}
        }), &[])).read_only(),
        Tool::new("precision", "precise_tx", "Precision scene history: checkpoint (named), rollback (to a tag or the latest), undo the last script, or reset to empty.", obj(json!({
            "action": {"type":"string","enum":["checkpoint","rollback","undo","reset"]},
            "tag": name("Checkpoint name.")
        }), &["action"])),
        Tool::new("precision", "precise_export", "Write precision parts to a file in the workspace: .glb .obj .stl .3mf .step .svg (engineering drawing) or .png (preview, returned inline).", obj(json!({
            "output": rel("File to write."),
            "part": name("One part (default: the last part, or every part with scene=true)."),
            "scene": {"type":"boolean","description":"All parts in one file."},
            "view": view(),
            "size": size()
        }), &["output"])),
        Tool::new("precision", "precise_place", "Put precision parts into the Blender scene as meshes (n-gons kept), replacing objects with the same name but keeping their materials. Reports watertightness as Blender sees it.", obj(json!({
            "parts": {"type":"array","items":name("Part."),"maxItems":256,"description":"Parts to place (default: all)."},
            "collection": name("Collection to put new objects in (created if missing).")
        }), &[])),
    ]
}

fn scene<'a>(sess: &'a mut Session, ws: &Path) -> &'a mut Scene {
    sess.precise.get_or_insert_with(|| Box::new(new_scene(ws)))
}

fn new_scene(ws: &Path) -> Scene {
    let mut s = Scene::new();
    // Mesh loads resolve relative to the workspace and may not leave it.
    s.allow_fs_import = true;
    s.fs_import_root = Some(ws.canonicalize().unwrap_or_else(|_| ws.to_path_buf()));
    s
}

fn text_outcome(text: String, extra: Value, image: Option<Vec<u8>>) -> Outcome {
    let mut structured = json!({"text": text});
    if let (Some(o), Value::Object(e)) = (structured.as_object_mut(), extra) {
        o.extend(e);
    }
    Outcome {
        text,
        structured,
        image_png: image,
    }
}

fn str_arg<'a>(a: &'a Value, k: &str) -> Option<&'a str> {
    a.get(k).and_then(Value::as_str)
}

fn preview(sc: &mut Scene, part: Option<&str>, view: &str, size: usize) -> Result<Vec<u8>, String> {
    let bytes = if part.is_some() || sc.part_names().len() <= 1 {
        sc.render_preview_view_bytes(part, size, view)
    } else {
        sc.render_preview_scene_view_bytes(size, view)
    }
    .map_err(|e| e.to_string())?;
    sc.mark_rendered();
    Ok(bytes)
}

pub fn run(sess: &mut Session, tool: &str, args: &Value) -> Result<Outcome, String> {
    let ws = sess.bridge.workspace().to_path_buf();
    let view = str_arg(args, "view").unwrap_or("iso");
    let size = args.get("size").and_then(Value::as_u64).unwrap_or(384) as usize;
    let part = str_arg(args, "part");
    match tool {
        "precise_model" => {
            let code = str_arg(args, "code").unwrap_or_default();
            let t0 = Instant::now();
            let sc = scene(sess, &ws);
            sc.strict_manifold = args.get("strict").and_then(Value::as_bool).unwrap_or(true);
            let obs = eval_script(sc, Dialect::Pipe, code).map_err(|e| format!("ERR: {e}"))?;
            let mut lines = vec![obs.text];
            let mut warnings = Vec::new();
            if let Some(crit) = sc.lint(LintOptions::default()).critique_text() {
                warnings.push(crit.clone());
                lines.push(crit);
            }
            let image = if args
                .get("preview")
                .and_then(Value::as_bool)
                .unwrap_or(false)
            {
                Some(preview(sc, part, view, size)?)
            } else {
                None
            };
            let ms = t0.elapsed().as_secs_f64() * 1000.0;
            let parts = sc.part_names();
            let mut extra = json!({"parts": parts, "ms": (ms * 100.0).round() / 100.0});
            if !warnings.is_empty() {
                extra["warnings"] = json!(warnings);
            }
            if args.get("place").and_then(Value::as_bool).unwrap_or(false) {
                let placed = place(sess, &json!({}))?;
                lines.push(format!("placed in Blender: {}", placed["placed"]));
                extra["placed"] = placed["placed"].clone();
            }
            Ok(text_outcome(lines.join("\n"), extra, image))
        }
        "precise_inspect" => {
            let sc = scene(sess, &ws);
            let text = if let Some(topic) = str_arg(args, "topic") {
                spec_topic(topic)
                    .map(str::to_string)
                    .map_err(|e| format!("ERR: {e}"))?
            } else if args.get("lint").and_then(Value::as_bool).unwrap_or(false) {
                sc.lint(LintOptions::default()).full_text()
            } else if let Some(p) = part {
                let mut t = sc.observe_part(p).map_err(|e| format!("ERR: {e}"))?;
                if let Ok((n, f)) = sc.features(Some(p)) {
                    t.push('\n');
                    t.push_str(&f.summary(n, sc.unit));
                }
                t
            } else {
                sc.observe(0.0, None).text
            };
            Ok(text_outcome(text, json!({}), None))
        }
        "precise_tx" => {
            let sc = scene(sess, &ws);
            let tag = str_arg(args, "tag");
            let text = match str_arg(args, "action").unwrap_or_default() {
                "checkpoint" => {
                    let t = tag.unwrap_or("default");
                    sc.checkpoint(t);
                    format!("OK checkpoint '{t}' (parts={})", sc.part_names().len())
                }
                "rollback" => {
                    let t = match tag {
                        Some(t) => sc.rollback(t).map(|()| t.to_string()),
                        None => sc.rollback_latest(),
                    }
                    .map_err(|e| format!("ERR: {e}"))?;
                    format!("OK rolled back to '{t}'\n{}", sc.observe(0.0, None).text)
                }
                "undo" => {
                    sc.undo().map_err(|e| format!("ERR: {e}"))?;
                    format!("OK undo\n{}", sc.observe(0.0, None).text)
                }
                _ => {
                    *sc = new_scene(&ws);
                    "OK precision scene reset".to_string()
                }
            };
            Ok(text_outcome(text, json!({}), None))
        }
        "precise_export" => {
            let out = str_arg(args, "output").unwrap_or_default();
            let path = resolve(&ws, out, EXPORT_EXTS, true)?;
            let ext = path
                .extension()
                .map(|e| e.to_string_lossy().to_lowercase())
                .unwrap_or_default();
            let whole = args.get("scene").and_then(Value::as_bool).unwrap_or(false);
            let sc = scene(sess, &ws);
            if sc.part_names().is_empty() {
                return Err(
                    "The precision scene is empty: build parts with precise_model first.".into(),
                );
            }
            let t0 = Instant::now();
            let mut image = None;
            let msg = match (ext.as_str(), whole) {
                ("png", _) => {
                    let b = if whole {
                        sc.render_preview_scene_view_bytes(size, view)
                    } else {
                        sc.render_preview_view_bytes(part, size, view)
                    }
                    .map_err(|e| e.to_string())?;
                    std::fs::write(&path, &b).map_err(|e| e.to_string())?;
                    sc.mark_rendered();
                    image = Some(b);
                    format!("OK preview {out}")
                }
                ("svg", true) => {
                    sc.export_blueprint_svg_scene(&path)
                        .map_err(|e| e.to_string())?;
                    format!("OK drawing {out}")
                }
                ("svg", false) => {
                    sc.export_blueprint_svg(&path, part)
                        .map_err(|e| e.to_string())?;
                    format!("OK drawing {out}")
                }
                (_, true) => {
                    let n = sc.export_scene_path(&path).map_err(|e| e.to_string())?;
                    format!(
                        "OK exported {out} ({n} bytes, {} parts)",
                        sc.part_names().len()
                    )
                }
                (_, false) => {
                    let inv = sc.export(&path, part).map_err(|e| e.to_string())?;
                    format!(
                        "OK exported {out} V={} F={} watertight={} volume={:.6}",
                        inv.verts, inv.faces, inv.watertight, inv.volume
                    )
                }
            };
            if ext != "png" {
                sc.mark_exported();
            }
            if let Ok(m) = path.metadata() {
                crate::moving::wrote(out, &json!(m.len()));
            }
            let ms = (t0.elapsed().as_secs_f64() * 100000.0).round() / 100.0;
            Ok(text_outcome(msg, json!({"output": out, "ms": ms}), image))
        }
        "precise_place" => {
            let r = place(sess, args)?;
            Ok(text_outcome(r.to_string(), r, None))
        }
        other => Err(format!("unknown precision tool {other}")),
    }
}

/// Send parts to Blender as flat vertex and face arrays, in meters.
fn place(sess: &mut Session, args: &Value) -> Result<Value, String> {
    let ws = sess.bridge.workspace().to_path_buf();
    let sc = scene(sess, &ws);
    let all = sc.part_names();
    let wanted: Vec<String> = match args.get("parts").and_then(Value::as_array) {
        Some(list) => list
            .iter()
            .filter_map(Value::as_str)
            .map(str::to_string)
            .collect(),
        None => all.clone(),
    };
    if wanted.is_empty() {
        return Err("Nothing to place: build parts with precise_model first.".into());
    }
    let k = sc.unit.meters_per_unit();
    let mut parts = Vec::new();
    for n in &wanted {
        let m = sc
            .get_part(n)
            .map_err(|_| format!("unknown part {n} (parts: {})", all.join(", ")))?;
        let mut co = Vec::with_capacity(m.verts.len() * 3);
        for v in &m.verts {
            for c in [v.x, v.y, v.z] {
                co.push(((c * k) * 1e7).round() / 1e7);
            }
        }
        let mut idx = Vec::new();
        let mut sizes = Vec::with_capacity(m.faces.len());
        for f in &m.faces {
            sizes.push(f.verts.len());
            idx.extend(f.verts.iter().copied());
        }
        parts.push(json!({"name": n, "co": co, "idx": idx, "sizes": sizes}));
    }
    let mut a = json!({"parts": parts});
    if let Some(c) = args.get("collection") {
        a["collection"] = c.clone();
    }
    sess.bridge
        .call("precise_place", a, std::time::Duration::from_secs(600))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::bridge::{Bridge, Mode};
    use std::fs;
    use std::path::PathBuf;

    fn ws(tag: &str) -> PathBuf {
        let p = std::env::temp_dir().join(format!("bgmcp-precise-{tag}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&p);
        fs::create_dir_all(&p).unwrap();
        p
    }

    fn sess(ws: &Path) -> Session {
        // Live mode on port 0: any attempt to reach Blender fails, proving these tools never need it.
        Session::new(
            Bridge::new(Mode::Live { port: 0 }, ws.into()),
            &["precision".into()],
            None,
        )
    }

    fn call(s: &mut Session, tool: &str, args: Value) -> Result<Outcome, String> {
        crate::tools::call_raw(s, tool, args)
    }

    impl std::fmt::Debug for Outcome {
        fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
            f.write_str(&self.text)
        }
    }

    #[test]
    fn builds_exports_and_previews_without_blender() {
        let w = ws("build");
        let mut s = sess(&w);
        let code = "flange = box(4, 2, 0.4) | cut(cyl(0.5, 1)) | cut(cyl(0.25, 1), at=[(1.4,0.5,0),(-1.4,0.5,0),(1.4,-0.5,0),(-1.4,-0.5,0)])";
        let o = call(
            &mut s,
            "precise_model",
            json!({"code": code, "preview": true, "size": 128}),
        )
        .unwrap();
        assert!(o.text.contains("WT=ok"), "{}", o.text);
        assert!(o
            .image_png
            .as_ref()
            .is_some_and(|b| b.starts_with(b"\x89PNG")));
        assert_eq!(o.structured["parts"], json!(["flange"]));
        let e = call(
            &mut s,
            "precise_export",
            json!({"output": "out/flange.glb"}),
        )
        .unwrap();
        assert!(e.text.contains("watertight=true"), "{}", e.text);
        assert!(fs::read(w.join("out/flange.glb"))
            .unwrap()
            .starts_with(b"glTF"));
        for f in [
            "out/flange.stl",
            "out/flange.step",
            "out/flange.3mf",
            "out/flange.svg",
        ] {
            call(&mut s, "precise_export", json!({"output": f})).unwrap();
            assert!(fs::metadata(w.join(f)).unwrap().len() > 100, "{f}");
        }
        // Same script, same bytes.
        let first = fs::read(w.join("out/flange.glb")).unwrap();
        call(&mut s, "precise_tx", json!({"action": "reset"})).unwrap();
        call(&mut s, "precise_model", json!({"code": code})).unwrap();
        call(&mut s, "precise_export", json!({"output": "out/again.glb"})).unwrap();
        assert_eq!(first, fs::read(w.join("out/again.glb")).unwrap());
    }

    #[test]
    fn strict_scripts_roll_back_and_history_works() {
        let w = ws("tx");
        let mut s = sess(&w);
        call(&mut s, "precise_model", json!({"code": "a = box(1, 1, 1)"})).unwrap();
        call(
            &mut s,
            "precise_tx",
            json!({"action": "checkpoint", "tag": "one"}),
        )
        .unwrap();
        let err = call(
            &mut s,
            "precise_model",
            json!({"code": "a = a | cut(box(2, 2, 2))"}),
        )
        .unwrap_err();
        assert!(err.contains("rolled back"), "{err}");
        let i = call(&mut s, "precise_inspect", json!({"part": "a"})).unwrap();
        assert!(i.text.contains("vol=1.000"), "{}", i.text);
        call(&mut s, "precise_model", json!({"code": "b = cyl(0.2, 3)"})).unwrap();
        call(
            &mut s,
            "precise_tx",
            json!({"action": "rollback", "tag": "one"}),
        )
        .unwrap();
        let i = call(&mut s, "precise_inspect", json!({})).unwrap();
        assert!(!i.text.contains("- b:"), "{}", i.text);
        let lint = call(&mut s, "precise_inspect", json!({"lint": true})).unwrap();
        assert!(lint.text.starts_with("OK lint"), "{}", lint.text);
    }

    #[test]
    fn files_stay_inside_the_workspace() {
        let w = ws("sandbox");
        fs::create_dir_all(w.join(".bgmcp")).unwrap();
        fs::write(w.join(".bgmcp/token"), "secret").unwrap();
        let mut s = sess(&w);
        call(&mut s, "precise_model", json!({"code": "a = box(1, 1, 1)"})).unwrap();
        // Output paths go through the workspace resolver.
        assert!(call(&mut s, "precise_export", json!({"output": "../x.glb"})).is_err());
        assert!(call(&mut s, "precise_export", json!({"output": "/tmp/x.glb"})).is_err());
        assert!(call(&mut s, "precise_export", json!({"output": "x.blend"})).is_err());
        // Script loads may only read workspace files, never hidden ones or outside paths.
        for p in ["../../etc/passwd", ".bgmcp/token", "/etc/hostname"] {
            let code = format!("y = load(\"{p}\")");
            assert!(
                call(&mut s, "precise_model", json!({"code": code})).is_err(),
                "{p}"
            );
        }
        call(&mut s, "precise_export", json!({"output": "in/a.stl"})).unwrap();
        let o = call(
            &mut s,
            "precise_model",
            json!({"code": "b = load(\"in/a.stl\")"}),
        )
        .unwrap();
        assert!(o.text.contains("- b:"), "{}", o.text);
    }

    #[test]
    fn placing_needs_blender_and_says_so() {
        let w = ws("place");
        let mut s = sess(&w);
        assert!(call(&mut s, "precise_place", json!({}))
            .unwrap_err()
            .contains("Nothing to place"));
        call(&mut s, "precise_model", json!({"code": "a = box(1, 1, 1)"})).unwrap();
        assert!(call(&mut s, "precise_place", json!({"parts": ["zz"]}))
            .unwrap_err()
            .contains("unknown part zz"));
    }
}
