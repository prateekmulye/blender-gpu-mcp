//! Durable sessions: the scene and the big picture survive restarts.
//!
//! MCP itself keeps no session (the 2026-07-28 revision removed protocol
//! sessions; state lives in explicit server-held handles). Ours is the
//! workspace: everything below is stored in `<workspace>/.bgmcp/`, a folder
//! tool paths can never name.
//!
//! - journal.jsonl: every successful scene-changing call, in order (typed
//!   tool name and arguments, never code).
//! - autosave.blend: the scene after the latest call (throttled for big
//!   scenes). If Blender crashes, times out or the client restarts, the next
//!   call reloads it and replays the journal steps after it, so work carries
//!   on where it stopped instead of starting from an empty scene.
//! - checkpoints/<name>.blend: named restore points; `batch` with `atomic`
//!   rolls back to one if any step fails.
//! - project.json: the brief, characters, locations, shots, decisions and
//!   to-dos, which the model re-reads with `project` instead of guessing.
//! - ../.preview/status.json: what is running now, for live panes.

use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde_json::{json, Map, Value};

use crate::tools::{self, obj, Outcome, Session, Tool};

const JOURNAL_MAX: u64 = 8 << 20;
const REPLAY_MAX: usize = 100;
const IDLE_PING_SECS: u64 = 20;
const MAX_CHECKPOINTS: usize = 30;
const MAX_ITEMS: usize = 200;
const PROJECT_MAX: usize = 256 << 10;
/// Tools that only write files and never change the scene: not replayed.
const OUTPUT_ONLY: &[&str] = &[
    "render",
    "render_sprites",
    "render_animation",
    "render_passes",
    "export_model",
    "save_blend",
    "asset_publish",
    "shot_publish",
    "turntable",
    "storyboard",
    "world_options",
    "frame_check",
    "review_sheet",
    "bake_normals",
    "cutout",
];
/// Tools that never need Blender running.
const NO_BLENDER: &[&str] = &[
    "batch",
    "toolsets",
    "project",
    "list_workspace",
    "guide",
    "find_tools",
];
const KINDS: &[&str] = &["character", "location", "shot", "asset"];

fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

fn ago(t: u64) -> String {
    let s = now().saturating_sub(t);
    match s {
        0..=59 => format!("{s} s ago"),
        60..=3599 => format!("{} min ago", s / 60),
        3600..=172_799 => format!("{} h ago", s / 3600),
        _ => format!("{} days ago", s / 86400),
    }
}

/// Write a file so readers never see half of it.
fn write_atomic(path: &Path, bytes: &[u8]) -> std::io::Result<()> {
    let tmp = path.with_extension("tmp");
    fs::write(&tmp, bytes)?;
    fs::rename(&tmp, path)
}

pub struct Durable {
    dir: PathBuf,
    seq: u64,
    autosave_seq: u64,
    autosave_t: u64,
    last_save: Option<Instant>,
    last_save_ms: u64,
    checkpoints: Vec<Value>,
    toolsets: Vec<String>,
    /// Text for the next reply (resume and heartbeat notes).
    notice: Vec<String>,
    force_autosave: bool,
}

impl Durable {
    /// Open (or start) the session stored in the workspace. With
    /// `resume` false the previous autosave is discarded.
    pub fn open(ws: &Path, resume: bool) -> Durable {
        let dir = ws.join(".bgmcp");
        let _ = fs::create_dir_all(dir.join("checkpoints"));
        let state: Value = fs::read(dir.join("state.json"))
            .ok()
            .and_then(|b| serde_json::from_slice(&b).ok())
            .unwrap_or(Value::Null);
        let mut d = Durable {
            seq: 0,
            autosave_seq: state["autosave_seq"].as_u64().unwrap_or(0),
            autosave_t: state["autosave_t"].as_u64().unwrap_or(0),
            last_save: None,
            last_save_ms: 0,
            checkpoints: state["checkpoints"].as_array().cloned().unwrap_or_default(),
            toolsets: state["toolsets"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(|v| v.as_str().map(str::to_string))
                .collect(),
            notice: vec![],
            force_autosave: false,
            dir,
        };
        d.seq = d
            .journal(0)
            .last()
            .and_then(|e| e["seq"].as_u64())
            .unwrap_or(0)
            .max(d.autosave_seq);
        if !resume {
            let _ = fs::remove_file(d.autosave_path());
            d.autosave_seq = d.seq;
            d.toolsets.clear();
            d.save_state();
        }
        d
    }

    /// Toolsets the previous session had on (restored at startup).
    pub fn toolsets(&self) -> &[String] {
        &self.toolsets
    }

    fn autosave_path(&self) -> PathBuf {
        self.dir.join("autosave.blend")
    }

    fn checkpoint_path(&self, name: &str) -> PathBuf {
        self.dir.join("checkpoints").join(format!("{name}.blend"))
    }

    fn save_state(&self) {
        let v = json!({"autosave_seq": self.autosave_seq, "autosave_t": self.autosave_t,
                       "checkpoints": self.checkpoints, "toolsets": self.toolsets});
        let _ = write_atomic(&self.dir.join("state.json"), v.to_string().as_bytes());
    }

    fn record(&mut self, tool: &str, args: &Value) {
        self.seq += 1;
        let path = self.dir.join("journal.jsonl");
        if fs::metadata(&path).map(|m| m.len()).unwrap_or(0) > JOURNAL_MAX {
            let _ = fs::rename(&path, self.dir.join("journal.1.jsonl"));
        }
        let line = json!({"seq": self.seq, "t": now(), "tool": tool, "args": args});
        if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(&path) {
            let _ = writeln!(f, "{line}");
        }
    }

    /// Journal entries after step `after`, oldest first.
    fn journal(&self, after: u64) -> Vec<Value> {
        let mut out = Vec::new();
        for name in ["journal.1.jsonl", "journal.jsonl"] {
            let Ok(text) = fs::read_to_string(self.dir.join(name)) else {
                continue;
            };
            for line in text.lines() {
                if let Ok(v) = serde_json::from_str::<Value>(line) {
                    if v["seq"].as_u64().is_some_and(|s| s > after) {
                        out.push(v);
                    }
                }
            }
        }
        out
    }
}

fn def(tool: &str) -> Option<&'static Tool> {
    tools::tool_defs().iter().find(|t| t.name == tool)
}

/// Scene-changing calls are journaled: every tool that is not read-only,
/// except the ones that manage the session itself.
fn is_mutating(tool: &str) -> bool {
    // Precision tools rebuild from the in-server scene, which a replay cannot see:
    // placing them is covered by an autosave instead of the journal.
    !matches!(tool, "batch" | "toolsets" | "project" | "checkpoint")
        && !tool.starts_with("precise_")
        && def(tool).is_some_and(|t| !t.read_only)
}

fn needs_blender(tool: &str, args: &Value) -> bool {
    if NO_BLENDER.contains(&tool) {
        return false;
    }
    if crate::tools_precise::NO_BLENDER.contains(&tool) {
        return tool == "precise_model" && args["place"] == true;
    }
    !(tool == "checkpoint" && args["action"] == "list")
}

/// Every tool call goes through here (batch steps too): heartbeat, resume
/// after a lost Blender, journal, autosave, and notes for the reply.
pub fn call(sess: &mut Session, tool: &str, args: Value) -> Result<Outcome, String> {
    let by_name = tool == "run_tool";
    let (tool, args, notes) = tools::prepare(sess, tool, args)?;
    let res = run_checked(sess, &tool, args);
    if by_name {
        prove("run_tool", res.is_ok());
    }
    prove(&tool, res.is_ok());
    let mut out = res?;
    if !notes.is_empty() {
        out.text
            .push_str(&format!("\n(arguments corrected: {})", notes.join("; ")));
    }
    Ok(out)
}

/// With BGMCP_PROOF set (the test suite does), record each finished call, so
/// scripts/proof.py can show which tools really ran in Blender.
fn prove(tool: &str, ok: bool) {
    let Some(path) = std::env::var_os("BGMCP_PROOF") else {
        return;
    };
    if let Ok(mut f) = fs::OpenOptions::new().create(true).append(true).open(path) {
        let _ = writeln!(f, "{}", json!({"tool": tool, "ok": ok}));
    }
}

fn run_checked(sess: &mut Session, tool: &str, args: Value) -> Result<Outcome, String> {
    tools::validate_call(sess, tool, &args)?;
    let top = sess.depth == 0;
    if tool == "checkpoint" {
        check_checkpoint_args(&args)?; // before anything starts Blender
    }
    if sess.durable.is_some() && needs_blender(tool, &args) {
        if sess.bridge.is_stale() {
            sess.bridge.close();
            if !top {
                sess.bridge.connection_failures += 1;
                return Err(
                    "Blender connection closed during batch. Scene state is uncertain.".into(),
                );
            }
        } else if top {
            heartbeat(sess);
        }
        if !sess.bridge.is_connected() {
            ensure(sess)?;
        }
    }
    let before_seq = sess.durable.as_ref().map(|d| d.seq);
    sess.depth += 1;
    let mut res = tools::call_raw(sess, tool, args.clone());
    // Headless Blender died under us (crash, killed, socket gone) right away:
    // bring the scene back as it was before this call and try once more.
    // Timeouts are not retried: the work would only run again.
    if top
        && tool != "batch"
        && res.is_err()
        && sess.durable.is_some()
        && sess.bridge.resumes
        && !sess.bridge.is_connected()
        && sess
            .bridge
            .lost_after
            .is_some_and(|t| t < Duration::from_secs(5))
    {
        sess.bridge.lost_after = None;
        if ensure(sess).is_ok() {
            res = tools::call_raw(sess, tool, args.clone());
        }
    }
    sess.depth -= 1;
    let mutating = res.as_ref().is_ok_and(|out| {
        is_mutating(tool)
            && !(tool == "sculpt_micro_edit"
                && (args["dry_run"].as_bool() == Some(true)
                    || out.structured["vertex_moves"].as_u64() == Some(0)))
    });
    let Some(d) = sess.durable.as_mut() else {
        return res;
    };
    if mutating {
        d.record(tool, &args);
    }
    if res.is_ok()
        && (tool == "precise_place" || (tool == "precise_model" && args["place"] == true))
    {
        d.force_autosave = true;
    }
    if tool == "toolsets" {
        d.toolsets = sess.enabled.iter().cloned().collect();
        d.save_state();
    }
    if !top {
        return res;
    }
    if tool == "batch" && Some(d.seq) != before_seq {
        d.force_autosave = true;
    }
    if mutating || d.force_autosave {
        autosave(sess);
    }
    let d = sess.durable.as_mut().unwrap();
    if d.notice.is_empty() {
        return res;
    }
    let pre = std::mem::take(&mut d.notice).join("\n");
    match res {
        Ok(mut o) => {
            o.text = format!("{pre}\n{}", o.text);
            Ok(o)
        }
        Err(e) => Err(format!("{pre}\n{e}")),
    }
}

/// An idle connection may have died (Blender closed, laptop slept). Check it
/// before trusting it, so a call is never sent into a dead socket.
fn heartbeat(sess: &mut Session) {
    if sess.bridge.idle_secs().is_some_and(|s| s >= IDLE_PING_SECS) && !sess.bridge.ping() {
        if let Some(d) = sess.durable.as_mut() {
            d.notice
                .push("Blender stopped answering while idle; reconnecting.".into());
        }
    }
}

/// Make sure Blender is running with the session's scene. Headless: start
/// Blender, load the autosave, replay the journal after it. Live: the open
/// Blender owns the scene, so only say what happened.
pub fn ensure(sess: &mut Session) -> Result<(), String> {
    if sess.bridge.is_connected() {
        return Ok(());
    }
    let Some(d) = sess.durable.as_ref() else {
        return Ok(());
    };
    let first = sess.bridge.connects == 0;
    let (auto, auto_seq, auto_t) = (d.autosave_path(), d.autosave_seq, d.autosave_t);
    if sess.bridge.is_live() {
        sess.bridge
            .call("ping", json!({}), Duration::from_secs(30))?;
        if !first {
            let d = sess.durable.as_mut().unwrap();
            d.notice.push(format!(
                "Reconnected to the open Blender. If it restarted, the scene may differ: check with list_objects. The autosave from step {auto_seq} can be restored with checkpoint {{\"action\":\"restore\",\"name\":\"autosave\"}}."
            ));
        }
        return Ok(());
    }
    for name in ["journal.1.jsonl", "journal.jsonl"] {
        match fs::read_to_string(d.dir.join(name)) {
            Ok(text)
                if (text.is_empty() || text.ends_with('\n'))
                    && text.lines().all(|line| {
                        serde_json::from_str::<Value>(line).is_ok_and(|row| {
                            row["seq"].is_u64()
                                && row["tool"].is_string()
                                && row["args"].is_object()
                        })
                    }) => {}
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
            _ => {
                return Err(
                    "The session journal could not be read in full. Saved state was preserved."
                        .into(),
                )
            }
        }
    }
    let journal = d.journal(auto_seq);
    if journal.len() as u64 != d.seq - auto_seq
        || journal
            .iter()
            .enumerate()
            .any(|(i, e)| e["seq"].as_u64() != Some(auto_seq + i as u64 + 1))
    {
        return Err("The session journal is incomplete. Saved state was preserved.".into());
    }
    let pending: Vec<Value> = journal
        .into_iter()
        .filter(|e| !OUTPUT_ONLY.contains(&e["tool"].as_str().unwrap_or("")))
        .collect();
    if pending.len() > REPLAY_MAX {
        return Err(format!(
            "Session replay needs {} steps (limit {REPLAY_MAX}). Saved state was preserved.",
            pending.len()
        ));
    }
    if !auto.exists() && pending.is_empty() {
        return Ok(()); // a new session: nothing to bring back
    }
    let mut lines = Vec::new();
    if auto.exists() {
        let r = match sess.bridge.call(
            "session_load",
            json!({"path": auto}),
            Duration::from_secs(600),
        ) {
            Ok(result) => result,
            Err(e) => {
                sess.bridge.close();
                return Err(format!(
                    "Could not load the autosave: {e}. Saved state was preserved."
                ));
            }
        };
        lines.push(format!(
            "{} Resumed the scene from the autosave of step {auto_seq} ({}, {} objects).",
            if first {
                "Continuing the previous session."
            } else {
                "Blender restarted."
            },
            ago(auto_t),
            r["objects"]
        ));
    }
    if !pending.is_empty() {
        let enabled = sess.enabled.clone();
        sess.enabled = tools::TOOLSETS.iter().map(|(n, _)| n.to_string()).collect();
        let mut done = Vec::new();
        let mut failed = None;
        for e in &pending {
            let tool = e["tool"].as_str().unwrap_or("");
            match tools::call_raw(sess, tool, e["args"].clone()) {
                Ok(_) => done.push(format!("{} {tool}", e["seq"])),
                Err(err) => {
                    failed = Some(format!("{} {tool}: {err}", e["seq"]));
                    break;
                }
            }
        }
        sess.enabled = enabled;
        lines.push(format!(
            "Replayed {} later step(s): {}.",
            done.len(),
            done.join(", ")
        ));
        if let Some(f) = failed {
            sess.bridge.close();
            return Err(format!("Replay stopped at {f}. Saved state was preserved."));
        }
    }
    let d = sess.durable.as_mut().unwrap();
    d.notice.push(lines.join(" "));
    d.force_autosave = !pending.is_empty();
    Ok(())
}

/// Save the scene after a change. Small scenes save after every call; a scene
/// that takes long to save waits 20x its save time between autosaves, and the
/// journal covers the steps in between.
fn autosave(sess: &mut Session) {
    let d = sess.durable.as_mut().unwrap();
    let due = d.force_autosave
        || d.last_save.is_none_or(|t| {
            t.elapsed() >= Duration::from_millis(d.last_save_ms.saturating_mul(20))
        });
    if !due || !sess.bridge.is_connected() {
        return;
    }
    let path = d.autosave_path();
    let res = sess.bridge.call(
        "session_save",
        json!({"path": path}),
        Duration::from_secs(600),
    );
    let d = sess.durable.as_mut().unwrap();
    match res {
        Ok(r) => {
            d.last_save = Some(Instant::now());
            d.last_save_ms = r["ms"].as_u64().unwrap_or(0);
            d.autosave_seq = d.seq;
            d.autosave_t = now();
            d.force_autosave = false;
            d.save_state();
        }
        Err(e) => d.notice.push(format!(
            "Autosave failed ({e}); the journal still has every step."
        )),
    }
}

// ------------------------------------------------------------ checkpoints

fn valid_name(n: &str) -> bool {
    !n.is_empty()
        && n.len() <= 40
        && n.bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_' || b == b'-')
        && !n.starts_with(['_', '-'])
}

/// Save an internal restore point (names starting with "_").
pub fn save_point(sess: &mut Session, name: &str) -> Result<(), String> {
    ensure(sess)?;
    let path = point_path(sess, name);
    sess.bridge
        .call(
            "session_save",
            json!({"path": path}),
            Duration::from_secs(600),
        )
        .map(|_| ())
}

/// Go back to a restore point and make it the new autosave.
pub fn restore_point(sess: &mut Session, name: &str) -> Result<Value, String> {
    let path = point_path(sess, name);
    let r = sess.bridge.call(
        "session_load",
        json!({"path": path}),
        Duration::from_secs(600),
    )?;
    if let Some(d) = sess.durable.as_mut() {
        d.force_autosave = true;
    }
    Ok(r)
}

fn point_path(sess: &Session, name: &str) -> PathBuf {
    let dir = sess.bridge.workspace().join(".bgmcp");
    if name == "autosave" {
        dir.join("autosave.blend")
    } else {
        dir.join("checkpoints").join(format!("{name}.blend"))
    }
}

fn check_checkpoint_args(a: &Value) -> Result<(), String> {
    let action = a["action"].as_str().unwrap_or("list");
    let name = a["name"].as_str().unwrap_or("");
    if action != "list" && !(valid_name(name) || (action == "restore" && name == "autosave")) {
        return Err("name: 1 to 40 of a-z, 0-9, _ and -, starting with a letter or digit".into());
    }
    Ok(())
}

fn checkpoint(sess: &mut Session, a: &Value) -> Result<Outcome, String> {
    let action = a["action"].as_str().unwrap_or("list");
    let name = a["name"].as_str().unwrap_or("");
    if sess.durable.is_none() {
        return Err("checkpoints need the session folder".into());
    }
    check_checkpoint_args(a)?;
    let text = match action {
        "save" => {
            let d = sess.durable.as_ref().unwrap();
            let exists = d.checkpoints.iter().any(|c| c["name"] == name);
            if !exists && d.checkpoints.len() >= MAX_CHECKPOINTS {
                return Err(format!(
                    "{MAX_CHECKPOINTS} checkpoints already; delete one first"
                ));
            }
            save_point(sess, name)?;
            let d = sess.durable.as_mut().unwrap();
            let bytes = fs::metadata(d.checkpoint_path(name))
                .map(|m| m.len())
                .unwrap_or(0);
            d.checkpoints.retain(|c| c["name"] != name);
            d.checkpoints.push(
                json!({"name": name, "seq": d.seq, "t": now(), "bytes": bytes,
                                      "note": a["note"].as_str().unwrap_or("")}),
            );
            d.save_state();
            format!("saved checkpoint {name} at step {}", d.seq)
        }
        "restore" => {
            if name != "autosave"
                && !sess
                    .durable
                    .as_ref()
                    .unwrap()
                    .checkpoints
                    .iter()
                    .any(|c| c["name"] == name)
            {
                return Err(format!("no checkpoint named {name}"));
            }
            if sess.bridge.is_live() {
                // The open Blender may hold edits made by hand: keep a way back.
                save_point(sess, "_before_restore")?;
            }
            let r = restore_point(sess, name)?;
            format!(
                "restored {name} ({} objects){}",
                r["objects"],
                if sess.bridge.is_live() {
                    "; the scene before it is saved as _before_restore"
                } else {
                    ""
                }
            )
        }
        "delete" => {
            let d = sess.durable.as_mut().unwrap();
            let before = d.checkpoints.len();
            d.checkpoints.retain(|c| c["name"] != name);
            if d.checkpoints.len() == before {
                return Err(format!("no checkpoint named {name}"));
            }
            let _ = fs::remove_file(d.checkpoint_path(name));
            d.save_state();
            format!("deleted checkpoint {name}")
        }
        _ => checkpoint_lines(sess.durable.as_ref().unwrap()).join("\n"),
    };
    Ok(Outcome {
        structured: json!({"result": text}),
        text,
        image_png: None,
    })
}

fn checkpoint_lines(d: &Durable) -> Vec<String> {
    let mut out = vec![if d.autosave_path().exists() {
        format!("autosave: step {} ({})", d.autosave_seq, ago(d.autosave_t))
    } else {
        "autosave: none yet".into()
    }];
    for c in &d.checkpoints {
        out.push(format!(
            "{}: step {} ({}, {} KB){}",
            c["name"].as_str().unwrap_or(""),
            c["seq"],
            ago(c["t"].as_u64().unwrap_or(0)),
            c["bytes"].as_u64().unwrap_or(0) / 1024,
            match c["note"].as_str() {
                Some(n) if !n.is_empty() => format!(" {n}"),
                _ => String::new(),
            }
        ));
    }
    out
}

// ------------------------------------------------------------ project

fn project_path(sess: &Session) -> PathBuf {
    sess.bridge.workspace().join(".bgmcp").join("project.json")
}

fn load_project(sess: &Session) -> Map<String, Value> {
    fs::read(project_path(sess))
        .ok()
        .and_then(|b| serde_json::from_slice::<Value>(&b).ok())
        .and_then(|v| v.as_object().cloned())
        .unwrap_or_default()
}

fn clip(s: &str, n: usize) -> String {
    if s.chars().count() <= n {
        s.to_string()
    } else {
        format!("{}…", s.chars().take(n).collect::<String>())
    }
}

/// One short label for a journal step: the tool and the thing it touched.
fn step_label(e: &Value) -> String {
    let tool = e["tool"].as_str().unwrap_or("");
    let a = &e["args"];
    let what = ["name", "object", "output", "target", "kind", "action"]
        .iter()
        .find_map(|k| a[*k].as_str())
        .unwrap_or("");
    format!("{} {tool} {}", e["seq"], clip(what, 30))
        .trim_end()
        .to_string()
}

fn project(sess: &mut Session, a: &Value) -> Result<Outcome, String> {
    let action = a["action"].as_str().unwrap_or("get");
    let mut p = load_project(sess);
    match action {
        "set" => {
            for (k, v) in a["fields"].as_object().into_iter().flatten() {
                if v.is_null() {
                    p.remove(k);
                } else {
                    p.insert(k.clone(), v.clone());
                }
            }
        }
        "upsert" | "remove" => {
            let kind = a["kind"].as_str().unwrap_or("");
            let key = format!("{kind}s");
            let mut list = p
                .get(&key)
                .and_then(Value::as_array)
                .cloned()
                .unwrap_or_default();
            let id = if action == "upsert" {
                a["item"]["id"].as_str()
            } else {
                a["id"].as_str()
            }
            .ok_or("id is required")?
            .to_string();
            let pos = list.iter().position(|x| x["id"] == id.as_str());
            if action == "remove" {
                let i = pos.ok_or_else(|| format!("no {kind} {id}"))?;
                list.remove(i);
            } else {
                let item = a["item"].as_object().cloned().unwrap_or_default();
                match pos {
                    Some(i) => {
                        let mut merged = list[i].as_object().cloned().unwrap_or_default();
                        for (k, v) in item {
                            if v.is_null() {
                                merged.remove(&k);
                            } else {
                                merged.insert(k, v);
                            }
                        }
                        list[i] = Value::Object(merged);
                    }
                    None if list.len() >= MAX_ITEMS => {
                        return Err(format!("{MAX_ITEMS} {kind}s already"))
                    }
                    None => list.push(Value::Object(item)),
                }
            }
            p.insert(key, Value::Array(list));
        }
        _ => {}
    }
    if action != "get" {
        let bytes =
            serde_json::to_vec_pretty(&Value::Object(p.clone())).map_err(|e| e.to_string())?;
        if bytes.len() > PROJECT_MAX {
            return Err("the project notes would pass 256 KB; shorten them".into());
        }
        let path = project_path(sess);
        let _ = fs::create_dir_all(path.parent().unwrap());
        write_atomic(&path, &bytes).map_err(|e| format!("cannot save the project: {e}"))?;
    }
    let text = summary(sess, &p, a["full"].as_bool().unwrap_or(false));
    Ok(Outcome {
        structured: Value::Object(p),
        text,
        image_png: None,
    })
}

/// The big picture in a few hundred tokens: the brief, every character,
/// location, shot and asset with its status, decisions, to-dos, the latest
/// steps and the restore points.
fn summary(sess: &Session, p: &Map<String, Value>, full: bool) -> String {
    let w = if full { 2000 } else { 90 };
    let s = |k: &str| p.get(k).and_then(Value::as_str).unwrap_or("");
    let mut out = Vec::new();
    if p.is_empty() {
        out.push("No project brief yet. Set one with project {\"action\":\"set\",\"fields\":{\"title\":…,\"logline\":…,\"format\":…}}.".to_string());
    } else {
        out.push(format!(
            "Project: {} [{}] {}",
            s("title"),
            s("format"),
            clip(s("logline"), w * 2)
        ));
        for k in ["style", "notes"] {
            if !s(k).is_empty() {
                out.push(format!("{k}: {}", clip(s(k), w * 2)));
            }
        }
    }
    for kind in KINDS {
        let Some(list) = p.get(&format!("{kind}s")).and_then(Value::as_array) else {
            continue;
        };
        if list.is_empty() {
            continue;
        }
        out.push(format!("{kind}s ({}):", list.len()));
        for it in list {
            let mut line = format!("- {}", it["id"].as_str().unwrap_or("?"));
            if let Some(st) = it["status"].as_str() {
                line.push_str(&format!(" [{st}]"));
            }
            if let Some(c) = it["camera"].as_str() {
                line.push_str(&format!(" cam={c}"));
            }
            if let Some(f) = it["frames"].as_array() {
                line.push_str(&format!(" f{}-{}", f[0], f[1]));
            }
            if let Some(o) = it["objects"].as_array() {
                let names: Vec<&str> = o.iter().filter_map(Value::as_str).collect();
                if !names.is_empty() {
                    line.push_str(&format!(" objs={}", clip(&names.join(","), w)));
                }
            }
            if let Some(o) = it["output"].as_str() {
                line.push_str(&format!(" out={o}"));
            }
            if let Some(dsc) = it["description"].as_str() {
                line.push_str(&format!(": {}", clip(dsc, w)));
            }
            out.push(line);
        }
    }
    for k in ["decisions", "todo"] {
        let items: Vec<&str> = p
            .get(k)
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
            .filter_map(Value::as_str)
            .collect();
        if !items.is_empty() {
            out.push(format!("{k}:"));
            out.extend(items.iter().map(|i| format!("- {}", clip(i, w * 2))));
        }
    }
    if let Some(d) = sess.durable.as_ref() {
        let recent = d.journal(d.seq.saturating_sub(8));
        if !recent.is_empty() {
            out.push(format!(
                "recent steps: {}",
                recent.iter().map(step_label).collect::<Vec<_>>().join("; ")
            ));
        }
        out.push(format!(
            "restore points: {}",
            checkpoint_lines(d).join("; ")
        ));
    }
    out.push(format!(
        "Blender: {}",
        if sess.bridge.is_connected() {
            "running"
        } else {
            "starts on the next scene call"
        }
    ));
    out.join("\n")
}

// ------------------------------------------------------------ live feed

/// `<workspace>/.preview/status.json`: what runs now, for live preview panes.
pub fn feed(ws: &Path, tool: &str, state: &str, message: &str, events: u64) {
    let dir = ws.join(".preview");
    if fs::create_dir_all(&dir).is_err() {
        return;
    }
    let ms = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0);
    let v = json!({"tool": tool, "state": state, "message": message, "events": events, "t_ms": ms});
    let _ = write_atomic(&dir.join("status.json"), v.to_string().as_bytes());
}

// ------------------------------------------------------------ tools

pub fn tools() -> Vec<Tool> {
    let short = |d: &str, n: u32| json!({"type":"string","maxLength":n,"description":d});
    let names = json!({"type":"array","maxItems":64,"items":{"type":"string","minLength":1,"maxLength":63}});
    let item = obj(
        json!({
            "id": {"type":"string","minLength":1,"maxLength":40,"description":"Stable id, for example S01 or kite_girl."},
            "description": short("What it is, in a sentence or two.", 1000),
            "status": {"type":"string","enum":["planned","blocked_out","modeled","rigged","animated","lit","rendered","approved","cut"]},
            "objects": names,
            "camera": {"type":"string","maxLength":63},
            "frames": {"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":-100000,"maximum":100000}},
            "output": short("Workspace-relative file it renders or exports to.", 240),
            "notes": short("Anything to remember.", 1000),
        }),
        &["id"],
    );
    let list = |d: &str| json!({"type":"array","maxItems":50,"items":{"type":"string","maxLength":300},"description":d});
    vec![
        Tool::new("core", "project", "The big picture, kept on disk across restarts: brief (title, logline, format, style), characters, locations, shots and assets with status, decisions and to-dos, plus recent steps and restore points. Call get at the start of work and after a break; keep it current with set, upsert and remove instead of relying on memory.",
            obj(json!({
                "action": {"type":"string","enum":["get","set","upsert","remove"]},
                "fields": obj(json!({
                    "title": short("Working title.", 120), "logline": short("One or two sentences.", 500),
                    "format": {"type":"string","enum":["film","short","series","game","asset","previs","other"]},
                    "style": short("Look, references, palette.", 500), "notes": short("Free notes.", 4000),
                    "decisions": list("Settled choices (replaces the list)."), "todo": list("Open tasks (replaces the list)."),
                }), &[]),
                "kind": {"type":"string","enum":KINDS},
                "item": item,
                "id": {"type":"string","minLength":1,"maxLength":40},
                "full": {"type":"boolean","description":"Untrimmed descriptions."},
            }), &["action"])).op(""),
        Tool::new("core", "checkpoint", "Named restore points for the scene (saved in the workspace's private session folder). save before a risky change, restore to go back (restore autosave for the latest automatic save), list, delete. The server also autosaves after changes and brings the scene back by itself if Blender crashes or the client restarts.",
            obj(json!({
                "action": {"type":"string","enum":["save","restore","list","delete"]},
                "name": {"type":"string","minLength":1,"maxLength":40},
                "note": short("Why this point matters.", 200),
            }), &["action"])).op(""),
    ]
}

/// Dispatch for the tools above (called from tools::call_raw).
pub fn run(sess: &mut Session, tool: &str, args: &Value) -> Result<Outcome, String> {
    match tool {
        "project" => {
            let action = args["action"].as_str().unwrap_or("get");
            match action {
                "upsert" if args["kind"].is_null() || args["item"].is_null() => {
                    Err("upsert needs kind and item".into())
                }
                "remove" if args["kind"].is_null() || args["id"].is_null() => {
                    Err("remove needs kind and id".into())
                }
                "set" if args["fields"].is_null() => Err("set needs fields".into()),
                _ => project(sess, args),
            }
        }
        _ => checkpoint(sess, args),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::bridge::{Bridge, Mode};

    fn sess(ws: &Path) -> Session {
        let mut s = Session::new(Bridge::new(Mode::Live { port: 0 }, ws.into()), &[], None);
        s.durable = Some(Durable::open(ws, true));
        s
    }

    fn tmp(tag: &str) -> PathBuf {
        let p = std::env::temp_dir().join(format!("bgmcp-session-{tag}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&p);
        fs::create_dir_all(&p).unwrap();
        p
    }

    #[test]
    fn project_round_trip_without_blender() {
        let ws = tmp("project");
        let mut s = sess(&ws);
        tools::call(&mut s, "project", json!({"action":"set","fields":{"title":"Kite","format":"short","logline":"A girl and a kite."}})).unwrap();
        tools::call(&mut s, "project", json!({"action":"upsert","kind":"shot","item":{"id":"S01","status":"planned","frames":[1,48],"camera":"Cam01"}})).unwrap();
        tools::call(
            &mut s,
            "project",
            json!({"action":"upsert","kind":"shot","item":{"id":"S01","status":"animated"}}),
        )
        .unwrap();
        let out = tools::call(&mut s, "project", json!({"action":"get"})).unwrap();
        assert!(out.text.contains("Project: Kite [short]"), "{}", out.text);
        assert!(
            out.text.contains("- S01 [animated] cam=Cam01 f1-48"),
            "{}",
            out.text
        );
        assert!(!s.bridge.is_connected(), "project must not start Blender");
        // A new process reads the same project.
        let mut s2 = sess(&ws);
        let out = tools::call(&mut s2, "project", json!({"action":"get"})).unwrap();
        assert!(out.text.contains("S01 [animated]"));
        tools::call(
            &mut s2,
            "project",
            json!({"action":"remove","kind":"shot","id":"S01"}),
        )
        .unwrap();
        assert!(tools::call(
            &mut s2,
            "project",
            json!({"action":"remove","kind":"shot","id":"S01"})
        )
        .is_err());
        // Unknown fields are refused by the schema.
        assert!(tools::call(
            &mut s2,
            "project",
            json!({"action":"set","fields":{"evil":1}})
        )
        .is_err());
    }

    #[test]
    fn journal_survives_restarts_and_no_resume_drops_autosave() {
        let ws = tmp("journal");
        let mut d = Durable::open(&ws, true);
        d.record("add_primitive", &json!({"kind":"cube","name":"A"}));
        d.record("transform", &json!({"name":"A"}));
        fs::write(d.autosave_path(), b"x").unwrap();
        let d2 = Durable::open(&ws, true);
        assert_eq!(d2.seq, 2);
        assert_eq!(d2.journal(1).len(), 1);
        assert_eq!(step_label(&d2.journal(1)[0]), "2 transform A");
        let d3 = Durable::open(&ws, false);
        assert!(!d3.autosave_path().exists());
        assert_eq!(
            d3.autosave_seq, 2,
            "nothing from the old session is replayed"
        );
    }

    #[test]
    fn checkpoint_names_are_checked() {
        assert!(valid_name("blocking-v2"));
        for bad in ["", "_x", "../x", "A", "a/b", "a.blend", &"x".repeat(41)] {
            assert!(!valid_name(bad), "{bad}");
        }
        let ws = tmp("ckpt");
        let mut s = sess(&ws);
        let e = tools::call(
            &mut s,
            "checkpoint",
            json!({"action":"save","name":"../../etc"}),
        )
        .err()
        .unwrap();
        assert!(e.contains("name"), "{e}");
        let out = tools::call(&mut s, "checkpoint", json!({"action":"list"})).unwrap();
        assert!(out.text.contains("autosave: none yet"));
        assert!(!s.bridge.is_connected(), "list must not start Blender");
    }

    #[test]
    fn mutating_classification() {
        assert!(is_mutating("add_primitive"));
        assert!(!is_mutating("list_objects"));
        assert!(!is_mutating("project"));
        assert!(!is_mutating("batch"));
        assert!(!needs_blender("project", &json!({})));
        assert!(!needs_blender("checkpoint", &json!({"action":"list"})));
        assert!(needs_blender("checkpoint", &json!({"action":"save"})));
    }
}
