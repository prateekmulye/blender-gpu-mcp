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
//! - inflight.json: the call that is running. If everything stops in the
//!   middle of it, the next session says which call did not finish and what
//!   happened to its files, instead of guessing.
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

use crate::tools::{self, obj, Outcome, Session, Tool, Unclear};

const JOURNAL_MAX: u64 = 8 << 20;
/// Save at the latest when this many steps wait in the journal, so coming back stays quick.
const SAVE_EVERY: u64 = 50;
const IDLE_PING_SECS: u64 = 20;
use crate::bridge::BUSY;
const MAX_CHECKPOINTS: usize = 30;
/// Earlier saves kept for undo: at most this many, and at most this many bytes.
const MAX_HISTORY: usize = 100;
const HISTORY_BYTES: u64 = 512 << 20;
const MAX_ITEMS: usize = 200;
const PROJECT_MAX: usize = 256 << 10;
/// Tools that write files and leave the scene alone: never repeated after a crash.
/// `tests/trace_effects.py` checks this list against what the tools really do.
const FILES_ONLY: &[&str] = &[
    "render",
    "render_sprites",
    "render_animation",
    "render_passes",
    "view_render",
    "export_model",
    "save_blend",
    "asset_publish",
    "shot_publish",
    "shots_upgrade",
    "kit_save",
    "world_options",
    "look_options",
    "exact_options",
    "frame_check",
    "review_sheet",
    "cutout",
    "draft_check",
    "alembic_export",
    "continuity_check",
    "delivery_pack",
    "edit_export",
    "handoff_pack",
    "image_convert",
    "layers_render",
    "lut_export",
    "picture_scopes",
    "style_recipe",
    "subtitles_export",
    "surface_check",
    "surface_views",
    "terrain_heightmap",
    "usd_compose",
    "usd_export",
];
/// Tools that change the scene and write files under names of their own.
/// Every other file-writing tool names its files in the call.
const NAMES_OWN_FILES: &[&str] = &[
    "bake_normals",
    "bake_physics",
    "cutout_load",
    "gas_sim",
    "liquid_sim",
    "plate_ingest",
    "surface_bake",
    "surface_project",
    "surface_tile",
];
/// Tools that never need Blender running.
const NO_BLENDER: &[&str] = &[
    "batch",
    "toolsets",
    "project",
    "list_workspace",
    "guide",
    "find_tools",
    "job",
];
const KINDS: &[&str] = &["character", "location", "shot", "asset"];

pub fn now() -> u64 {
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
pub fn write_atomic(path: &Path, bytes: &[u8]) -> std::io::Result<()> {
    let tmp = path.with_extension("tmp");
    fs::write(&tmp, bytes)?;
    fs::rename(&tmp, path)
}

pub struct Durable {
    dir: PathBuf,
    seq: u64,
    autosave_seq: u64,
    autosave_t: u64,
    /// Names the last save. An open window that knows it holds the scene of that save.
    mark: String,
    /// Set while a finished save is moved into place.
    next_seq: Option<u64>,
    /// Newest step in journal.1.jsonl: it may only be replaced once that is saved.
    rotated_seq: u64,
    unsaved_bytes: u64,
    last_save: Option<Instant>,
    last_save_ms: u64,
    checkpoints: Vec<Value>,
    toolsets: Vec<String>,
    /// Text for the next reply (resume and heartbeat notes).
    notice: Vec<String>,
    force_autosave: bool,
    /// A call failed since the last save: the scene may hold a part of it that no journal line tells.
    unsure: bool,
    /// The step the scene was at when the running call began.
    call: u64,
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
            mark: state["mark"].as_str().unwrap_or("").to_string(),
            next_seq: None,
            rotated_seq: 0,
            unsaved_bytes: 0,
            last_save: None,
            last_save_ms: 0,
            checkpoints: state["checkpoints"].as_array().cloned().unwrap_or_default(),
            toolsets: state["toolsets"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(|v| v.as_str().map(str::to_string))
                .collect(),
            notice: crate::moving::finish(ws),
            force_autosave: false,
            unsure: false,
            call: 0,
            dir,
        };
        if let Some(seq) = state["next_seq"].as_u64() {
            // Stopped while a complete save was moving into place: finish the move.
            if !d.next_path().exists() || fs::rename(d.next_path(), d.autosave_path()).is_ok() {
                d.autosave_seq = seq;
                let _ = d.save_state();
            }
        }
        d.rotated_seq = fs::read_to_string(d.dir.join("journal.1.jsonl"))
            .ok()
            .and_then(|t| serde_json::from_str::<Value>(t.lines().last()?).ok())
            .and_then(|v| v["seq"].as_u64())
            .unwrap_or(0);
        d.seq = d
            .journal(0)
            .last()
            .and_then(|e| e["seq"].as_u64())
            .unwrap_or(0)
            .max(d.autosave_seq);
        if !resume {
            let _ = fs::remove_file(d.autosave_path());
            let _ = fs::remove_dir_all(d.dir.join("frames"));
            let _ = fs::remove_dir_all(d.dir.join("history"));
            d.finished();
            d.autosave_seq = d.seq;
            d.mark.clear();
            d.toolsets.clear();
            let _ = d.save_state();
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

    /// Where a new save is written before it replaces the old one.
    fn next_path(&self) -> PathBuf {
        self.dir.join("autosave.next.blend")
    }

    fn checkpoint_path(&self, name: &str) -> PathBuf {
        self.dir.join("checkpoints").join(format!("{name}.blend"))
    }

    fn save_state(&self) -> std::io::Result<()> {
        let mut v = json!({"autosave_seq": self.autosave_seq, "autosave_t": self.autosave_t,
                       "mark": self.mark, "checkpoints": self.checkpoints, "toolsets": self.toolsets});
        if let Some(seq) = self.next_seq {
            v["next_seq"] = json!(seq);
        }
        write_atomic(&self.dir.join("state.json"), v.to_string().as_bytes())
    }

    /// Put a finished save in place. The order matters: stopped at any point,
    /// the next session knows exactly which step the save holds.
    fn commit_save(&mut self, by_hand: bool) -> std::io::Result<()> {
        if by_hand {
            // Work done by hand between two saves would be lost by going back to one.
            let _ = fs::remove_dir_all(self.dir.join("history"));
        } else {
            self.remember();
        }
        self.next_seq = Some(self.seq);
        let done = self
            .save_state()
            .and_then(|()| fs::rename(self.next_path(), self.autosave_path()));
        self.next_seq = None;
        done?;
        self.autosave_seq = self.seq;
        self.autosave_t = now();
        self.unsaved_bytes = 0;
        self.save_state()
    }

    /// Keep the save that is about to be replaced, so undo can go back to it.
    /// A link costs no time and no space until the save itself is replaced.
    fn remember(&self) {
        let dir = self.dir.join("history");
        let kept = dir.join(format!("{}.blend", self.autosave_seq));
        if !self.autosave_path().exists() || kept.exists() || fs::create_dir_all(&dir).is_err() {
            return;
        }
        let part = dir.join("part");
        if fs::hard_link(self.autosave_path(), &kept).is_err()
            && fs::copy(self.autosave_path(), &part)
                .and_then(|_| fs::rename(&part, &kept))
                .is_err()
        {
            let _ = fs::remove_file(&part);
        }
        let mut bytes = 0;
        for (i, (_, path)) in self.history().into_iter().rev().enumerate() {
            bytes += fs::metadata(&path).map_or(0, |m| m.len());
            // The newest one always stays, however large the scene is.
            if i > 0 && (i >= MAX_HISTORY || bytes > HISTORY_BYTES) {
                let _ = fs::remove_file(path);
            }
        }
    }

    /// Earlier saves and the step each one holds, oldest first.
    fn history(&self) -> Vec<(u64, PathBuf)> {
        let mut out: Vec<(u64, PathBuf)> = fs::read_dir(self.dir.join("history"))
            .into_iter()
            .flatten()
            .flatten()
            .filter_map(|e| {
                let seq = e.path().file_stem()?.to_str()?.parse().ok()?;
                Some((seq, e.path()))
            })
            .collect();
        out.sort();
        out
    }

    fn record(&mut self, tool: &str, args: &Value) {
        self.record_with(tool, args, &Value::Null);
    }

    /// `changed` is the reply's {setting: [from, to]}, so undo can say what an earlier change was.
    fn record_with(&mut self, tool: &str, args: &Value, changed: &Value) {
        self.seq += 1;
        let path = self.dir.join("journal.jsonl");
        let size = fs::metadata(&path).map(|m| m.len()).unwrap_or(0);
        if size > JOURNAL_MAX
            && self.autosave_seq >= self.rotated_seq
            && fs::rename(&path, self.dir.join("journal.1.jsonl")).is_ok()
        {
            self.rotated_seq = self.seq - 1;
        }
        // One write, so a stop never leaves half a line.
        let mut row = json!({"seq": self.seq, "t": now(), "tool": tool, "args": args, "of": self.call.min(self.seq - 1)});
        if changed.as_object().is_some_and(|c| !c.is_empty()) && changed.to_string().len() < 1000 {
            row["changed"] = changed.clone();
        }
        let line = format!("{row}\n");
        self.unsaved_bytes += line.len() as u64;
        let wrote = OpenOptions::new()
            .create(true)
            .append(true)
            .open(&path)
            .and_then(|mut f| {
                let start = f.metadata()?.len();
                f.write_all(line.as_bytes()).inspect_err(|_| {
                    let _ = f.set_len(start); // a full disk can take part of a line
                })
            });
        if let Err(e) = wrote {
            self.notice.push(format!(
                "The step could not be written to the journal ({e}). Saving the whole scene instead."
            ));
            self.force_autosave = true;
        }
    }

    /// Note the call that is about to run.
    fn started(&self, ws: &Path, tool: &str, args: &Value, open: bool) {
        let mut v = json!({"tool": tool, "what": subject(args), "files": outputs(tool, args)});
        v["t"] = json!(now());
        v["seq"] = json!(self.seq);
        v["atomic"] = json!(tool == "batch" && args["atomic"] == true);
        v["continues"] = json!(continues(tool, args) && !open);
        v["again"] = json!(continues(tool, args) && open);
        // Only now can anyone tell whose pictures are in the folder.
        v["over"] = json!(outputs(tool, args).iter().any(|f| still_there(ws, f)));
        let _ = write_atomic(&self.dir.join("inflight.json"), v.to_string().as_bytes());
    }

    fn finished(&self) {
        let _ = fs::remove_file(self.dir.join("inflight.json"));
    }

    /// The step whose scene a picture sequence shows. The same render repeated
    /// leaves the same settings behind, so repeats count as one.
    fn render_step(&self, tool: &str, args: &Value) -> u64 {
        self.journal(self.seq.saturating_sub(20))
            .iter()
            .rev()
            .take_while(|e| e["tool"] == tool && e["args"] == *args)
            .last()
            .and_then(|e| e["seq"].as_u64())
            .map_or(self.seq, |s| s - 1)
    }

    /// Note the step a batch has reached: one more line in the same file, because
    /// replacing a file makes the disk wait for it, once for every step.
    fn reached(&self, tool: &str, args: &Value) {
        let line = json!({"tool": tool, "what": subject(args), "files": outputs(tool, args)});
        let file = OpenOptions::new()
            .append(true)
            .open(self.dir.join("inflight.json"));
        let _ = file.and_then(|mut f| f.write_all(format!("\n{line}").as_bytes()));
    }

    fn unfinished(&self) -> Option<Value> {
        let text = fs::read_to_string(self.dir.join("inflight.json")).ok()?;
        let mut lines = text.lines();
        let mut call: Value = serde_json::from_str(lines.next()?).ok()?;
        // The last line may be cut short by the stop. The one before it still stands.
        if let Some(step) = lines.rev().find_map(|l| serde_json::from_str(l).ok()) {
            call["step"] = step;
        }
        Some(call)
    }

    /// Files that successful calls after step `after` wrote and that still exist.
    fn files_since(&self, ws: &Path, after: u64) -> Vec<String> {
        let mut out: Vec<String> = Vec::new();
        for e in self.journal(after) {
            for f in outputs(e["tool"].as_str().unwrap_or(""), &e["args"]) {
                if !out.contains(&f) && still_there(ws, &f) {
                    out.push(f);
                }
            }
        }
        out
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

/// What a call is about, for a one-line note.
fn subject(args: &Value) -> String {
    let what = ["name", "object", "target", "kind", "action"]
        .iter()
        .find_map(|k| args[*k].as_str())
        .unwrap_or("");
    clip(what, 40)
}

/// Workspace files a call was asked to write.
fn outputs(tool: &str, args: &Value) -> Vec<String> {
    let Some(t) = def(tool) else {
        return vec![];
    };
    if t.read_only {
        return vec![];
    }
    let named = t.paths.iter().filter(|p| p.output).map(|p| p.key);
    // The core tools resolve `output` themselves.
    let mut keys: Vec<&str> = named.chain(["output"]).collect();
    keys.dedup();
    keys.iter()
        .filter_map(|k| args[*k].as_str().map(str::to_string))
        .collect()
}

/// A file, a folder, or the first part of a numbered sequence.
fn still_there(ws: &Path, file: &str) -> bool {
    let p = ws.join(file);
    p.exists()
        || p.parent()
            .and_then(|d| fs::read_dir(d).ok())
            .is_some_and(|d| {
                let start = p.file_name().unwrap_or_default().to_string_lossy();
                !start.is_empty()
                    && d.flatten()
                        .any(|e| e.file_name().to_string_lossy().starts_with(&*start))
            })
}

/// Files are outside every restore: say so by name.
fn files_note(files: &[String]) -> String {
    if files.is_empty() {
        return String::new();
    }
    let more = files.len().saturating_sub(8);
    format!(
        ". Files written since then are still on disk and were not rolled back: {}{}",
        files[..files.len() - more].join(", "),
        if more > 0 {
            format!(" and {more} more")
        } else {
            String::new()
        }
    )
}

/// Picture sequences keep their finished frames: see frame_jobs.py.
pub fn continues(tool: &str, args: &Value) -> bool {
    (tool == "render_animation" && args["frames"].is_string())
        || (tool == "layers_render" && args["frames"].is_array())
}

/// What became of the call that was running when everything stopped.
fn unfinished_note(ws: &Path, v: &Value) -> String {
    let name = |v: &Value| {
        format!(
            "{} {}",
            v["tool"].as_str().unwrap_or("?"),
            v["what"].as_str().unwrap_or("")
        )
        .trim_end()
        .to_string()
    };
    let mut text = format!("This call did not finish: {}", name(v));
    if v["continues"] == true {
        text.push_str(
            ". The frames it finished are kept. Make the same call again: only the missing frames are rendered.",
        );
        return text;
    }
    if v["again"] == true {
        text.push_str(". In an open window nothing is taken over, because anything may have been changed by hand. ");
        text.push_str(if v["over"] == false {
            "Its finished pictures are in the folder. The same call renders all again. If the scene is still the same, render only the others: look which pictures are there and begin at the first that is missing."
        } else {
            "There were files in its place before, so the pictures that are there now can be older ones: they don't show how far it came. Make the same call again, which renders all."
        });
        return text;
    }
    let mut files: Vec<&str> = v["files"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .collect();
    if v["step"].is_object() {
        text.push_str(&format!(", at step {}", name(&v["step"])));
        files.extend(
            v["step"]["files"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(Value::as_str),
        );
    }
    text.push_str(if v["atomic"] == true {
        ". The scene is as it was before that batch."
    } else if v["tool"] == "checkpoint" {
        ". The scene is as it was before it. Run it again to be sure of the restore point."
    } else if v["tool"] == "batch" {
        ". The steps before that one are kept."
    } else {
        ". The scene does not include it. Run it again if you still want it."
    });
    for f in files {
        let t = fs::metadata(ws.join(f))
            .and_then(|m| m.modified())
            .ok()
            .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
            .map(|d| d.as_secs());
        text.push_str(&match t {
            None => format!(" {f} was not written."),
            Some(t) if t < v["t"].as_u64().unwrap_or(0) => {
                format!(" {f} is the earlier file, unchanged.")
            }
            Some(_) => format!(" {f} was written during the call: check it before using it."),
        });
    }
    text
}

fn def(tool: &str) -> Option<&'static Tool> {
    tools::tool_defs().iter().find(|t| t.name == tool)
}

/// What each tool leaves behind and how a restart treats it, for
/// `blender-gpu-mcp effects`, docs/EFFECTS.md and `tests/trace_effects.py`.
pub fn effects() -> Value {
    tools::tool_defs()
        .iter()
        .map(|t| {
            let files_only = FILES_ONLY.contains(&t.name);
            let scene = if !is_mutating(t.name) && !placed(t.name) || files_only {
                "no"
            } else {
                "yes"
            };
            let after_crash = match () {
                _ if t.name == "checkpoint" => "repeated",
                _ if files_only => "not repeated, file named",
                _ if writes_files(t) || placed(t.name) || t.name == OPENS => "saved at once",
                _ if scene == "yes" => "repeated",
                _ => "nothing to bring back",
            };
            json!({"tool": t.name, "toolset": t.toolset, "op": t.op, "scene": scene,
                   "files": writes_files(t), "after_crash": after_crash})
        })
        .collect()
}

/// Opens a file somebody else may save over: repeating the step later could open another scene.
const OPENS: &str = "open_blend";

/// Precision parts live in the server, so only a save can bring a placed one back.
fn placed(tool: &str) -> bool {
    matches!(tool, "precise_place" | "precise_model")
}

fn writes_files(t: &Tool) -> bool {
    t.paths.iter().any(|p| p.output)
        || FILES_ONLY.contains(&t.name)
        || NAMES_OWN_FILES.contains(&t.name)
}

/// Scene-changing calls are journaled: every tool that is not read-only,
/// except the ones that manage the session itself.
fn is_mutating(tool: &str) -> bool {
    // Precision tools rebuild from the in-server scene, which a replay cannot see:
    // placing them is covered by an autosave instead of the journal.
    !matches!(
        tool,
        "batch" | "toolsets" | "project" | "checkpoint" | "job"
    ) && !tool.starts_with("precise_")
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

/// Another server had this folder when we started. Take it as soon as it is free;
/// until then nothing runs, because two scenes in one folder overwrite each other.
pub fn claim(sess: &mut Session) -> Result<(), String> {
    let Some(resume) = sess.wants_folder else {
        return Ok(());
    };
    let ws = sess.bridge.workspace().to_path_buf();
    let lock = crate::lock::take(&ws, Duration::from_secs(3)).map_err(|who| {
        format!(
            "Nothing was done: another session is already working in this folder ({who}), and two at once would overwrite each other's scene. Close that app or its Blender connection and call again, or give this one a folder of its own with --workspace"
        )
    })?;
    sess.lock = Some(lock);
    sess.wants_folder = None;
    let durable = Durable::open(&ws, resume);
    if sess.fixed_tools.is_none() {
        sess.enabled.extend(durable.toolsets().iter().cloned());
    }
    sess.durable = Some(durable);
    Ok(())
}

/// Every tool call goes through here (batch steps too): heartbeat, resume
/// after a lost Blender, journal, autosave, and notes for the reply.
pub fn call(sess: &mut Session, tool: &str, args: Value) -> Result<Outcome, String> {
    let by_name = tool == "run_tool";
    let top = sess.depth == 0;
    if top {
        // Stands unless the call gets further than the checks.
        sess.receipt = json!({"v": 1, "tool": tool, "outcome": "refused"});
    }
    let (tool, args, notes) = tools::prepare(sess, tool, args)?;
    if !matches!(tool.as_str(), "guide" | "find_tools") {
        claim(sess)?;
    }
    let proof = std::env::var_os("BGMCP_PROOF");
    let asked = proof.as_ref().map(|_| args.clone());
    let at = |s: &Session| s.durable.as_ref().map(|d| d.seq);
    let before = at(sess);
    if top {
        crate::moving::take_wrote();
        sess.reached = false;
    }
    let res = run_checked(sess, &tool, args);
    if top {
        sess.receipt = receipt(&tool, &res, [before, at(sess)], sess.reached);
    }
    if let (Some(path), Some(asked)) = (proof, asked) {
        if by_name {
            prove(
                &path,
                "run_tool",
                &json!({"tool": tool, "args": asked}),
                &res,
            );
        }
        prove(&path, &tool, &asked, &res);
    }
    let mut out = res?;
    if !notes.is_empty() {
        out.text
            .push_str(&format!("\n(arguments corrected: {})", notes.join("; ")));
    }
    Ok(out)
}

/// Files a receipt lists by name. The rest is counted.
const LISTED: usize = 50;

/// What a call did, in the same words for every tool:
/// - `read`: looked, and changed nothing
/// - `applied`: the scene changed; `scene` tells from which step to which
///   (the same step for precision parts, which are not in the scene yet)
/// - `files`: wrote files, and left the scene alone
/// - `unchanged`: could have changed something, and nothing had to
/// - `refused`: turned away before Blender was asked
/// - `partial`: stopped after a part of the work was done: some steps of a batch, some files
/// - `failed`: stopped by an error in Blender, so look at the scene before you go on
///
/// A tool that plans its edits says more in its own `outcome`, such as stale.
fn receipt(
    tool: &str,
    res: &Result<Outcome, String>,
    [before, after]: [Option<u64>; 2],
    reached: bool,
) -> Value {
    let files = crate::moving::take_wrote();
    let own = res
        .as_ref()
        .ok()
        .and_then(|o| o.structured["outcome"].as_str());
    let outcome = match res {
        Ok(_) if own.is_some() => own.unwrap(),
        Ok(_) if before != after && !FILES_ONLY.contains(&tool) => "applied",
        Ok(_) if !files.is_empty() => "files",
        Ok(_) if tool == "precise_model" => "applied", // its parts live in the server until they are placed
        Ok(_) if is_mutating(tool) => "unchanged",
        Ok(_) => "read",
        Err(_) if before != after || !files.is_empty() => "partial",
        Err(_) if reached => "failed",
        Err(_) => "refused",
    };
    let mut v = json!({"v": 1, "tool": tool, "outcome": outcome});
    if let (Some(a), Some(b)) = (before, after) {
        v["scene"] = json!([a, b]);
    }
    if !files.is_empty() {
        let bytes: u64 = files.values().filter_map(Value::as_u64).sum();
        let list: Vec<Value> = files
            .iter()
            .take(LISTED)
            .map(|(p, n)| json!({"path": p, "bytes": n}))
            .collect();
        v["files"] = json!({"count": files.len(), "bytes": bytes, "list": list});
    }
    v
}

/// With BGMCP_PROOF set (the test suite does), record each finished call, so
/// scripts/proof.py can show which tools really ran in Blender. The arguments and
/// the names of what came back give each tool's card a real example.
pub fn proof(tool: &str, args: &Value, res: &Result<Outcome, String>) {
    if let Some(path) = std::env::var_os("BGMCP_PROOF") {
        prove(&path, tool, args, res);
    }
}

/// Work that can take minutes: everything that changes the scene or writes files.
pub fn works_long(t: &Tool) -> bool {
    t.name == "batch" || needs_blender(t.name, &Value::Null) && (!t.read_only || writes_files(t))
}

/// Tools that look for a stop between two pictures.
pub fn stops_between_steps(tool: &str, args: &Value) -> bool {
    continues(tool, args) || tool == "render_sprites"
}

fn prove(path: &std::ffi::OsStr, tool: &str, args: &Value, res: &Result<Outcome, String>) {
    let gives: Vec<&String> = res
        .as_ref()
        .ok()
        .and_then(|o| o.structured.as_object())
        .map_or(Vec::new(), |o| o.keys().collect());
    if let Ok(mut f) = fs::OpenOptions::new().create(true).append(true).open(path) {
        let mut row = json!({"tool": tool, "ok": res.is_ok(), "args": args, "gives": gives});
        if let Ok(o) = res {
            let mut whole = crate::replies::whole(o.structured.clone());
            row["shape"] = crate::replies::shape(&whole, 3);
            let odd = crate::replies::split(tool, &mut whole);
            if !odd.is_null() {
                row["odd"] = odd;
            }
        }
        // In one write: several servers of one test add to the same file.
        let _ = f.write_all(format!("{row}\n").as_bytes());
    }
}

fn run_checked(sess: &mut Session, tool: &str, args: Value) -> Result<Outcome, String> {
    tools::validate_call(sess, tool, &args)?;
    let top = sess.depth == 0;
    if tool == "checkpoint" {
        check_checkpoint_args(&args)?; // before anything starts Blender
    }
    // A batch brings the scene back before it counts as begun, or it would be told as unfinished.
    let opens = needs_blender(tool, &args)
        || tool == "batch"
            && args["steps"].as_array().is_some_and(|steps| {
                steps
                    .iter()
                    .any(|s| needs_blender(s["tool"].as_str().unwrap_or(""), &s["args"]))
            });
    if sess.durable.is_some() && opens {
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
            let live = sess.bridge.is_live() && top;
            ensure(sess).map_err(|e| match live {
                true => format!("This call was not started. {e}"),
                false => e,
            })?;
            if !top {
                keep_by_hand(sess, true)?; // the batch began before there was a Blender to ask
            }
        }
    }
    let watched = needs_blender(tool, &args) && def(tool).is_some_and(|t| !t.read_only)
        || tool == "batch"
        || (tool == "checkpoint" && args["action"] != "list");
    if top && watched && tool != "checkpoint" && sess.bridge.is_connected() {
        let changes =
            tool == "batch" || placed(tool) || is_mutating(tool) && !FILES_ONLY.contains(&tool);
        keep_by_hand(sess, changes)?;
        which_one(sess, tool, &args)?;
    }
    let before_seq = sess.durable.as_ref().map(|d| d.seq);
    if let Some(d) = sess.durable.as_mut().filter(|_| top) {
        d.call = d.seq;
    }
    let open = sess.bridge.is_live();
    if watched {
        if let Some(d) = sess.durable.as_ref() {
            if top {
                d.started(sess.bridge.workspace(), tool, &args, open);
            } else {
                d.reached(tool, &args);
            }
        }
    }
    if top && continues(tool, &args) {
        ticket(sess, tool, &args)?;
    }
    if top && watched && tool != "checkpoint" {
        first_save(sess);
    }
    if top && tool == OPENS && sess.durable.is_some() && sess.bridge.is_connected() {
        save_now(sess); // what is told apart by saves must not share one with another file
    }
    sess.reached |= needs_blender(tool, &args);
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
        && !sess.bridge.halt.asked()
        && sess
            .bridge
            .lost_after
            .is_some_and(|t| t < Duration::from_secs(5))
    {
        sess.bridge.lost_after = None;
        if let Some(d) = sess.durable.as_ref() {
            d.finished(); // it runs again right here, so there is nothing to report
        }
        if ensure(sess).is_ok() {
            if let Some(d) = sess.durable.as_ref().filter(|_| watched) {
                d.started(sess.bridge.workspace(), tool, &args, open);
            }
            if continues(tool, &args) {
                ticket(sess, tool, &args)?;
            }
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
    if tool == "open_blend" && res.is_ok() {
        sess.unclear = None; // another scene, with things of its own
    }
    if tool == "reset_scene" && res.is_ok() {
        sess.unclear = Some(Unclear::default()); // all that comes now is made here
    }
    if top && tool == "list_objects" {
        if let Ok(o) = &mut res {
            say_what_goes_back(sess, o);
        }
    }
    let Some(d) = sess.durable.as_mut() else {
        return res;
    };
    if res.is_err() && is_mutating(tool) {
        d.unsure = true;
    }
    if tool == "batch" && res.is_ok() {
        d.finished(); // every step is journaled by now: from here on it is replayed, not undone
    }
    if mutating {
        let changed = res
            .as_ref()
            .map_or(&Value::Null, |o| &o.structured["changed"]);
        d.record_with(tool, &args, changed);
        // A render that left its settings on the scene changed it like any other tool.
        // One that also wrote files is saved at once, so it does not write them twice.
        if tool == OPENS
            || (!FILES_ONLY.contains(&tool) && def(tool).is_some_and(writes_files))
            || res
                .as_ref()
                .is_ok_and(|o| o.structured["scene_changed"] == true)
        {
            d.force_autosave = true;
        }
    }
    if res.is_ok()
        && (tool == "precise_place" || (tool == "precise_model" && args["place"] == true))
    {
        d.record(PLACED, &args);
        d.force_autosave = true;
    }
    if tool == "toolsets" {
        d.toolsets = sess.enabled.iter().cloned().collect();
        let _ = d.save_state();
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
    let answered = res.is_ok() || sess.bridge.is_connected();
    let d = sess.durable.as_mut().unwrap();
    if watched && answered {
        d.finished();
    }
    d.notice.append(&mut sess.bridge.heard);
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

/// The client has gone. The open window keeps the scene: the next session goes on in it when
/// the last save is known to hold every step.
pub fn finish(sess: &mut Session) {
    let behind = sess
        .durable
        .as_ref()
        .is_some_and(|d| d.unsure || d.seq != d.autosave_seq);
    if behind && sess.bridge.is_live() && sess.bridge.is_connected() {
        sess.durable.as_mut().unwrap().force_autosave = true;
        autosave(sess);
    }
}

/// The artist changed the open scene since the last save: save it as a step of its own before
/// the assistant changes anything, so undo takes back the assistant's step and nothing else.
/// A step that `changes` the scene does not run when that save fails: only the save can bring
/// the artist's work back, no journal has it.
fn keep_by_hand(sess: &mut Session, changes: bool) -> Result<(), String> {
    if !sess.bridge.is_live() || sess.durable.is_none() {
        return Ok(());
    }
    let r = sess
        .bridge
        .call("hands", json!({"noted": true}), BUSY)
        .map_err(|e| format!("This call was not started. {e}"))?;
    if r["by_hand"] == true {
        let d = sess.durable.as_mut().unwrap();
        d.record(BY_HAND, &json!({"names": r["names"]}));
        d.force_autosave = true;
        autosave(sess);
        let d = sess.durable.as_mut().unwrap();
        if changes && d.force_autosave {
            let why = d.notice.pop().unwrap_or_default();
            let why = why.split("; the journal").next().unwrap_or("");
            return Err(format!(
                "Not done, nothing was changed: the open scene could not be saved first, so this could not be undone. {why}). Check that the disk has room and the workspace can be written to, then send it again"
            ));
        }
    }
    Ok(())
}

/// The first change to something that was there before this session, when the same words fit
/// another thing as well: say so and change nothing. A note beside a change that is done
/// comes too late, and only the person knows which one they mean. Asked once for a change; a
/// delete needs the person's words, and waits until they settle it.
fn which_one(sess: &mut Session, tool: &str, args: &Value) -> Result<(), String> {
    let mut names: Vec<&str> = Vec::new();
    let mut deleting = serde_json::Map::new();
    let steps = args["steps"].as_array().filter(|_| tool == "batch");
    let mut own = steps.map_or_else(|| vec![json!({"tool": tool, "args": args})], Vec::clone);
    // Judge what each step will really do: its slips are mended and its run_tool is opened only
    // when it runs, and a delete spelled another way went through without the question. A tool
    // that an earlier step switches on counts too. What can't be mended will not run either.
    let reach = std::mem::replace(&mut sess.reach_all, true);
    for step in &mut own {
        let name = step["tool"].as_str().unwrap_or("");
        if let Ok((name, args, _)) = tools::prepare(sess, name, step["args"].clone()) {
            *step = json!({"tool": name, "args": args});
        }
    }
    sess.reach_all = reach;
    if steps.is_some() && own.iter().any(|s| s["tool"] == "batch") {
        return Err("a batch cannot contain another batch".into());
    }
    for step in &own {
        let t = step["tool"].as_str().unwrap_or("");
        if !is_mutating(t) || t == "add_primitive" || t.ends_with("_options") {
            continue; // a new thing, a copy, or pictures to choose from: the original stays as it is
        }
        if step["args"]["plan"].is_string() {
            continue; // its plan named the thing and showed the change before this call
        }
        if let (true, Some(n)) = (t == "delete_object", step["args"]["name"].as_str()) {
            let said = step["args"]["said"].as_str().unwrap_or("");
            deleting.insert(n.into(), json!(said));
        }
        // The other ways an object goes away.
        let op = step["args"]["op"].as_str().filter(|_| t == "run_op");
        let list = match (t, op) {
            ("join_objects", _) => &step["args"]["names"],
            (_, Some("object.delete" | "object.join")) => &step["args"]["objects"],
            _ => &Value::Null,
        };
        for n in list
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(Value::as_str)
        {
            names.push(n);
            if op == Some("object.delete") {
                deleting.insert(n.into(), json!(""));
            }
        }
        names.extend(
            ["name", "object"]
                .iter()
                .filter_map(|k| step["args"][k].as_str()),
        );
        names.extend(
            step["args"]["target"]
                .as_str()
                .and_then(|t| t.strip_prefix("objects/"))
                .and_then(|t| t.split('/').next()),
        );
    }
    let mut look = |args: Value| {
        sess.bridge
            .call("which_one", args, Duration::from_secs(60))
            .map_err(|e| format!("This call was not started. {e}"))
    };
    let strings = |v: &Value| -> Vec<String> {
        let all = v.as_array().into_iter().flatten();
        all.filter_map(|v| v.as_str().map(String::from)).collect()
    };
    let mut unclear = match sess.unclear.take() {
        Some(u) => u,
        None => {
            let r = look(json!({}))?;
            Unclear {
                names: strings(&r["names"]).into_iter().collect(),
                deletable: strings(&r["deletable"]).into_iter().collect(),
                said: Default::default(),
            }
        }
    };
    deleting.retain(|n, _| unclear.deletable.contains(n));
    names.retain(|n| unclear.names.contains(*n) || deleting.contains_key(*n));
    if names.is_empty() {
        sess.unclear = Some(unclear);
        return Ok(());
    }
    let r = look(json!({"names": names, "deleting": deleting, "before": unclear.said}));
    let r = match r {
        Ok(r) => r,
        Err(e) => {
            sess.unclear = Some(unclear);
            return Err(e);
        }
    };
    let groups = strings(&r["groups"]);
    // A question about a change is asked once. One about a delete stays until words settle it.
    for n in strings(&r["asked"]) {
        unclear.names.remove(&n);
    }
    for n in strings(&r["doubted"]) {
        if let Some(said) = deleting.get(&n).and_then(Value::as_str) {
            let before = unclear.said.entry(n).or_default();
            before.push(' ');
            before.push_str(said);
        }
    }
    sess.unclear = Some(unclear);
    if groups.is_empty() {
        return Ok(());
    }
    let groups = groups.join(". ");
    if r["judged"] == true {
        return Err(format!(
            "Not done, nothing was changed: the person's words don't settle what to delete. {groups}. Ask them, and do not choose for them. Then send delete_object with said set to their answer; the same words again are no answer"
        ));
    }
    if r["doubted"].as_array().is_some_and(|d| !d.is_empty()) {
        return Err(format!(
            "Not done, nothing was changed: several things here sound alike. {groups}. Send delete_object for each one with said set to the person's whole sentence, copied and not improved. If their words fit more than is to go, ask them which, and do not choose for them"
        ));
    }
    Err(format!(
        "Not done yet, nothing was changed: hold the person's words against what is here. {groups}. If their words (a name, a color, a place) fit only one of these, or mean all of them, that is their answer: send the call for it now, and do not ask again. Only if their words fit more than one, ask which, and do not choose for them"
    ))
}

/// Before the first change of a session: keep the scene it starts from, for undo.
fn first_save(sess: &mut Session) {
    let Some(d) = sess.durable.as_ref() else {
        return;
    };
    let path = d.dir.join("history").join(format!("{}.blend", d.seq));
    if d.autosave_path().exists() || path.exists() || sess.bridge.is_borrowed() {
        return;
    }
    let _ = fs::create_dir_all(d.dir.join("history"));
    // Without it only this one undo is missing, and undo says so.
    let _ = sess.bridge.call(
        "session_save",
        json!({"path": path}),
        Duration::from_secs(600),
    );
}

/// Before a picture sequence: save the scene it will show and tell the add-on
/// which step that is. After a crash the same scene comes back, so the frames
/// that are done still fit and only the others are rendered.
fn ticket(sess: &mut Session, tool: &str, args: &Value) -> Result<(), String> {
    if !sess.bridge.resumes || sess.bridge.is_live() {
        return Ok(()); // an open Blender: the artist can change the scene at any time
    }
    let Some(d) = sess.durable.as_mut() else {
        return Ok(());
    };
    let step = d.render_step(tool, args);
    if d.unsure || d.seq != d.autosave_seq {
        d.force_autosave = true;
        autosave(sess);
    }
    let saved = sess
        .durable
        .as_ref()
        .is_some_and(|d| !d.unsure && d.seq == d.autosave_seq);
    let step = if saved { json!(step) } else { Value::Null };
    sess.bridge
        .call(
            "render_ticket",
            json!({ "step": step }),
            Duration::from_secs(60),
        )
        .map(|_| ())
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
    if sess.bridge.settle() {
        let d = sess.durable.as_mut().unwrap();
        d.notice.push(
            "Working in the Blender that the artist has open, on the scene in it. Look at it with list_objects before changing anything.".into(),
        );
    }
    if sess.bridge.is_borrowed() {
        sess.bridge
            .call("ping", json!({}), Duration::from_secs(30))?;
        let d = sess.durable.as_mut().unwrap();
        if let Some(v) = d.unfinished() {
            d.finished();
            d.notice.push(format!(
                "Not known whether this call finished: {}. Look at the open scene before repeating it.",
                format!("{} {}", v["tool"].as_str().unwrap_or("?"), v["what"].as_str().unwrap_or("")).trim_end()
            ));
        }
        if !first {
            d.notice.push(format!(
                "Reconnected to the open Blender. If it restarted, the scene may differ: check with list_objects. The autosave from step {auto_seq} can be restored with checkpoint {{\"action\":\"restore\",\"name\":\"autosave\"}}."
            ));
        }
        return Ok(());
    }
    let mut kept = "";
    if sess.bridge.is_live() {
        let open = sess.bridge.call("hands", json!({}), BUSY)?;
        if sess.bridge.adopted {
            let d = sess.durable.as_mut().unwrap();
            let current =
                !d.mark.is_empty() && open["mark"] == d.mark.as_str() && d.seq == auto_seq;
            if current && d.unfinished().is_none() {
                d.notice.push(format!(
                    "Continuing the previous session, in the Blender window that is still open ({} objects).",
                    open["objects"]
                ));
                return Ok(());
            }
            if open["by_hand"] != false {
                save_open(sess, "_before_restore")?;
                kept = " The window that was still open held work done by hand after another step. It is saved as checkpoint _before_restore. Tell the artist.";
            }
            if !auto.exists() {
                sess.bridge
                    .call("reset_scene", json!({}), Duration::from_secs(60))?;
            }
        }
    }
    // Blender may have stopped between two files of a set.
    let moved = crate::moving::finish(sess.bridge.workspace());
    sess.durable.as_mut().unwrap().notice.extend(moved);
    let d = sess.durable.as_ref().unwrap();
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
    let ws = sess.bridge.workspace().to_path_buf();
    // Finished means journaled: anything else in the note is a call nobody can vouch for.
    let unfinished = d
        .unfinished()
        .filter(|v| v["tool"] == "batch" || v["seq"].as_u64() == Some(d.seq));
    let undo = unfinished
        .as_ref()
        .filter(|v| v["atomic"] == true && v["seq"].as_u64() < Some(d.seq))
        .and_then(|v| v["seq"].as_u64());
    let (base, mut pending) = plan_replay(journal, &auto, |n| d.checkpoint_path(n));
    if let Some(to) = undo {
        pending.retain(|e| e["seq"].as_u64() <= Some(to));
    }
    let (skipped, pending): (Vec<Value>, Vec<Value>) = pending
        .into_iter()
        .partition(|e| FILES_ONLY.contains(&e["tool"].as_str().unwrap_or("")));
    let restored = base != auto;
    if !base.exists() && pending.is_empty() {
        let d = sess.durable.as_mut().unwrap();
        d.finished();
        if let Some(v) = &unfinished {
            d.notice.push(unfinished_note(&ws, v));
        }
        return Ok(()); // a new session: nothing to bring back
    }
    let mut lines = Vec::new();
    if base.exists() {
        let mark = if restored { "" } else { d.mark.as_str() };
        let r = match sess.bridge.call(
            "session_load",
            json!({"path": base, "mark": mark}),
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
        lines.push(
            format!(
                "{} Resumed the scene from the autosave of step {auto_seq} ({}, {} objects).",
                if first {
                    "Continuing the previous session."
                } else {
                    "Blender restarted."
                },
                ago(auto_t),
                r["objects"]
            ) + kept,
        );
    }
    if !pending.is_empty() {
        let (done, failed) = replay(sess, &pending);
        let shown = done.len().min(20);
        lines.push(format!(
            "Replayed {} later step(s): {}{}.",
            done.len(),
            done[done.len() - shown..].join(", "),
            if shown < done.len() {
                " (the latest 20)"
            } else {
                ""
            }
        ));
        if let Some(f) = failed {
            sess.bridge.close();
            return Err(format!("Replay stopped at {f}. Saved state was preserved."));
        }
    }
    if !skipped.is_empty() {
        let names: Vec<String> = skipped
            .iter()
            .flat_map(|e| outputs(e["tool"].as_str().unwrap_or(""), &e["args"]))
            .map(|f| {
                if still_there(&ws, &f) {
                    f
                } else {
                    format!("{f} (missing)")
                }
            })
            .collect();
        lines.push(format!(
            "Not repeated, because they only wrote files: {}.",
            names.join(", ")
        ));
    }
    let d = sess.durable.as_mut().unwrap();
    if let Some(to) = undo {
        // Remember that those steps no longer count, whatever happens next.
        d.record(ROLLBACK, &json!({ "to": to }));
    }
    if let Some(v) = &unfinished {
        lines.push(unfinished_note(&ws, v));
    }
    d.notice.push(lines.join(" "));
    if !pending.is_empty() || undo.is_some() || restored {
        d.force_autosave = true;
        autosave(sess);
    }
    sess.durable.as_ref().unwrap().finished();
    Ok(())
}

/// Repeat journaled steps. Returns the ones done and, if one failed, which and why.
fn replay(sess: &mut Session, steps: &[Value]) -> (Vec<String>, Option<String>) {
    let enabled = sess.enabled.clone();
    sess.enabled = tools::TOOLSETS.iter().map(|(n, _)| n.to_string()).collect();
    let mut done = Vec::new();
    let mut failed = None;
    for (i, e) in steps.iter().enumerate() {
        let tool = e["tool"].as_str().unwrap_or("");
        sess.bridge.report(&format!(
            "bringing back step {}/{} {tool}",
            i + 1,
            steps.len()
        ));
        let mut args = e["args"].clone();
        if def(tool).is_some_and(|t| t.schema["properties"]["overwrite"].is_object()) {
            args["overwrite"] = json!(true); // the file in the way is this step's own
        }
        match tools::call_raw(sess, tool, args) {
            Ok(_) => done.push(format!("{} {tool}", e["seq"])),
            Err(err) => {
                failed = Some(format!("{} {tool}: {err}", e["seq"]));
                break;
            }
        }
    }
    sess.enabled = enabled;
    (done, failed)
}

/// Not a tool: a journal line saying that every step after `to` was undone.
const ROLLBACK: &str = "rollback";
/// Not a tool: a journal line saying that precise parts were put in the scene. It
/// cannot be repeated, because the parts live in the server; the save after it holds them.
const PLACED: &str = "placed";
/// Not a tool: a journal line saying that the artist changed the open scene by hand, with the
/// names of what they changed. The save after it holds their work.
const BY_HAND: &str = "by_hand";

/// Which saved scene to start from and which steps to repeat, after taking out
/// what a rollback undid and what came before a restored checkpoint.
fn plan_replay(
    journal: Vec<Value>,
    auto: &Path,
    checkpoint: impl Fn(&str) -> PathBuf,
) -> (PathBuf, Vec<Value>) {
    let (mut base, mut pending) = (auto.to_path_buf(), Vec::<Value>::new());
    for e in journal {
        match e["tool"].as_str() {
            Some(ROLLBACK) => pending.retain(|p| p["seq"].as_u64() <= e["args"]["to"].as_u64()),
            Some(PLACED | BY_HAND) => {}
            Some("checkpoint") => {
                pending.clear();
                let name = e["args"]["name"].as_str().unwrap_or("");
                base = if name == "autosave" {
                    auto.to_path_buf()
                } else {
                    checkpoint(name)
                };
            }
            _ => pending.push(e),
        }
    }
    (base, pending)
}

/// Save the scene after a change. Small scenes save after every call; a scene
/// that takes long to save waits 20x its save time between autosaves, and the
/// journal covers the steps in between.
fn autosave(sess: &mut Session) {
    let d = sess.durable.as_mut().unwrap();
    let due = d.force_autosave
        || d.seq - d.autosave_seq >= SAVE_EVERY
        || d.unsaved_bytes > JOURNAL_MAX / 2
        || d.last_save.is_none_or(|t| {
            t.elapsed() >= Duration::from_millis(d.last_save_ms.saturating_mul(20))
        });
    if !due || !sess.bridge.is_connected() {
        return;
    }
    let path = d.next_path();
    let mark = crate::config::random_token();
    let res = sess.bridge.call(
        "session_save",
        json!({"path": path, "autosave": mark}),
        Duration::from_secs(600),
    );
    let live = sess.bridge.is_live();
    let d = sess.durable.as_mut().unwrap();
    let res = res.and_then(|r| {
        d.mark = mark;
        d.commit_save(live && r["by_hand"] != false)
            .map_err(|e| e.to_string())?;
        Ok(r)
    });
    match res {
        Ok(r) => {
            d.last_save = Some(Instant::now());
            d.last_save_ms = r["ms"].as_u64().unwrap_or(0);
            d.force_autosave = false;
            d.unsure = false;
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
    save_open(sess, name)
}

fn save_open(sess: &mut Session, name: &str) -> Result<(), String> {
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

/// Undo a failed all-or-nothing batch. Returns a note on the files it wrote.
pub fn roll_back(sess: &mut Session, name: &str, to: u64) -> Result<String, String> {
    if sess.bridge.is_live() {
        let r = sess.bridge.call("hands", json!({}), BUSY)?;
        if r["by_hand"] != false {
            // The artist worked in the open window meanwhile: keep a way back to that.
            save_point(sess, "_before_restore")?;
        }
    }
    restore_point(sess, name)?;
    let ws = sess.bridge.workspace().to_path_buf();
    Ok(sess.durable.as_mut().map_or(String::new(), |d| {
        let files = d.files_since(&ws, to);
        if d.seq > to {
            d.record(ROLLBACK, &json!({ "to": to }));
        }
        files_note(&files)
    }))
}

/// The latest finished step.
pub fn step(sess: &Session) -> u64 {
    sess.durable.as_ref().map_or(0, |d| d.seq)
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
    if action != "undo" && !a["object"].is_null() {
        return Err(
            "object goes with undo: it takes back the last change of that one object".into(),
        );
    }
    if a["object"].is_null() && !a["part"].is_null() {
        return Err("part needs object: the one that goes back".into());
    }
    let unnamed = action == "save" && a.get("name").is_none(); // it gets a name of its own
    if !matches!(action, "list" | "undo" | "redo")
        && !unnamed
        && !(valid_name(name) || (action == "restore" && name == "autosave"))
    {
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
    let own;
    let name = if action == "save" && name.is_empty() {
        let d = sess.durable.as_ref().unwrap();
        let taken = |n: &str| d.checkpoints.iter().any(|c| c["name"] == n);
        own = std::iter::once(format!("step-{}", d.seq))
            .chain((2..).map(|i| format!("step-{}-{i}", d.seq)))
            .find(|n| !taken(n))
            .unwrap();
        own.as_str()
    } else {
        name
    };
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
            let _ = d.save_state();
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
            let live = sess.bridge.is_live();
            let ws = sess.bridge.workspace().to_path_buf();
            let d = sess.durable.as_mut().unwrap();
            let since = if name == "autosave" {
                Some(d.autosave_seq)
            } else {
                d.checkpoints
                    .iter()
                    .find(|c| c["name"] == name)
                    .and_then(|c| c["seq"].as_u64())
            };
            let files = d.files_since(&ws, since.unwrap_or(d.seq));
            let same = since == Some(d.seq) && !d.unsure && !live;
            let (changes, _) = changes(&d.journal(0));
            let gone: Vec<&str> = changes
                .iter()
                .filter(|c| Some(c.before) >= since)
                .map(|c| c.what.as_str())
                .collect();
            d.record("checkpoint", &json!({"action": "restore", "name": name}));
            format!(
                "restored {name} ({} objects){}{}{}",
                r["objects"],
                if same {
                    format!(". NOTHING CHANGED: {name} already held the scene as it was, with every step up to now. To take back the last change use {{\"action\":\"undo\"}}")
                } else if gone.is_empty() {
                    String::new()
                } else {
                    let more = gone.len().saturating_sub(8);
                    format!(
                        ". Taken back: {}{}",
                        gone[more..].join("; "),
                        if more > 0 {
                            format!(" and {more} earlier")
                        } else {
                            String::new()
                        }
                    )
                },
                files_note(&files),
                if sess.bridge.is_live() {
                    "; the scene before it is saved as _before_restore"
                } else {
                    ""
                }
            )
        }
        "undo" if a["object"].is_string() => {
            object_back(sess, a["object"].as_str().unwrap(), a["part"].as_str())?
        }
        "undo" | "redo" => step_back(sess, action == "undo")?,
        "delete" => {
            let d = sess.durable.as_mut().unwrap();
            let before = d.checkpoints.len();
            d.checkpoints.retain(|c| c["name"] != name);
            if d.checkpoints.len() == before {
                return Err(format!("no checkpoint named {name}"));
            }
            let _ = fs::remove_file(d.checkpoint_path(name));
            let _ = d.save_state();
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

/// One change the user can take back: a call, or a whole batch.
struct Change {
    /// The step the scene was at before it. For a change that was undone: the
    /// step at which it was still there.
    before: u64,
    after: u64,
    what: String,
    /// {setting: [from, to]}, when the tool said so and it was a single step.
    changed: Value,
}

/// The changes that count now, oldest first, and the ones undo took back.
fn changes(journal: &[Value]) -> (Vec<Change>, Vec<Change>) {
    let (mut did, mut undid) = (Vec::<Change>::new(), Vec::<Change>::new());
    for e in journal {
        let (Some(seq), Some(tool)) = (e["seq"].as_u64(), e["tool"].as_str()) else {
            continue;
        };
        let was = seq - 1;
        match (tool, e["args"]["action"].as_str()) {
            (ROLLBACK, _) => did.retain(|c| Some(c.after) <= e["args"]["to"].as_u64()),
            ("checkpoint", Some("undo")) => {
                if let Some(c) = did.pop() {
                    undid.push(Change { before: was, ..c });
                }
            }
            ("checkpoint", Some("redo")) => {
                if let Some(c) = undid.pop() {
                    did.push(Change {
                        before: was,
                        after: seq,
                        what: c.what,
                        changed: c.changed,
                    });
                }
            }
            ("checkpoint", Some("object")) => {
                undid.clear();
                did.push(Change {
                    before: was,
                    after: seq,
                    what: format!(
                        "{seq} checkpoint undo of {} alone",
                        e["args"]["object"].as_str().unwrap_or("one object")
                    ),
                    changed: e["changed"].clone(),
                });
            }
            // Not the assistant's to take back, and bringing back what was undone would drop it.
            (BY_HAND, _) => undid.clear(),
            // A picture that left its settings behind is not what anyone means by "undo that".
            _ if FILES_ONLY.contains(&tool) => {}
            _ => {
                undid.clear();
                let of = e["of"].as_u64().unwrap_or(was);
                let what = format!("{} {}", step_label(e), clip(&e["args"].to_string(), 160));
                match did.last_mut().filter(|c| of < was && c.before == of) {
                    Some(c) => {
                        c.after = seq;
                        c.what = clip(&format!("{}, {}", c.what, step_label(e)), 400);
                        c.changed = Value::Null;
                    }
                    None => did.push(Change {
                        before: of,
                        after: seq,
                        what,
                        changed: e["changed"].clone(),
                    }),
                }
            }
        }
    }
    (did, undid)
}

/// Take back the last change, or bring back the one undo took. The way back
/// goes through a saved scene, so it is exact, and it is a step of its own.
/// The last changes to things in this scene, newest first, one for each: (name, what).
/// Only changes that are still there, and that said from what to what.
fn earlier(journal: &[Value]) -> Vec<(String, String)> {
    let (did, _) = changes(journal);
    let (mut out, mut back) = (Vec::<(String, String)>::new(), Vec::new());
    for e in journal.iter().rev() {
        let (seq, a) = (e["seq"].as_u64().unwrap_or(0), &e["args"]);
        if replaces(e, "") && !reopened(e, journal) {
            break; // another scene
        }
        if e["tool"] == "checkpoint" && a["action"] == "object" {
            back.push((a["object"].clone(), a["to"].as_u64().unwrap_or(0)));
            continue;
        }
        if e["tool"] == "delete_object" {
            back.push((a["name"].clone(), 0)); // what has this name now is another thing
        }
        let Some(name) = a["name"].as_str().or(a["object"].as_str()) else {
            continue;
        };
        let gone = back.iter().any(|(n, to)| n == name && *to < seq);
        let there = did.iter().any(|c| c.before < seq && seq <= c.after);
        if e["changed"].is_object() && there && !gone && out.iter().all(|(n, _)| n != name) {
            let what = format!("{} {}", e["tool"].as_str().unwrap_or(""), e["changed"]);
            out.push((name.into(), clip(&what, 160)));
        }
    }
    out
}

/// People ask "put the lamp back" long after it was moved. Whoever reads the list of
/// objects sees there that the earlier place is known.
fn say_what_goes_back(sess: &Session, o: &mut Outcome) {
    let Some(d) = sess.durable.as_ref() else {
        return;
    };
    let shown: std::collections::BTreeSet<&str> = o.structured["objects"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|v| v["name"].as_str())
        .collect();
    let known: Vec<String> = earlier(&d.journal(0))
        .into_iter()
        .filter(|(n, _)| shown.contains(n.as_str()))
        .take(5)
        .map(|(n, what)| format!("{n}: {what}"))
        .collect();
    if known.is_empty() {
        return;
    }
    let mut r = o.structured.clone();
    r["changed_earlier"] = json!(known);
    r["changed_earlier_note"] = json!("Newest first, from and to. checkpoint with action undo and object puts one of them back as it was, and keeps everything else");
    *o = tools::simple(r);
}

/// The scene as it is now must be in a save before it is changed by going back.
fn save_now(sess: &mut Session) -> bool {
    let d = sess.durable.as_mut().unwrap();
    if d.unsure || d.seq != d.autosave_seq {
        d.force_autosave = true;
        autosave(sess);
    }
    let d = sess.durable.as_ref().unwrap();
    !d.unsure && d.seq == d.autosave_seq
}

/// The saves in which to look for an earlier state of one object, oldest first. What
/// lies between a state and the step that brought it back was taken back already.
fn saves_for(
    mut saves: Vec<(u64, PathBuf)>,
    journal: &[Value],
    object: &str,
) -> Vec<(u64, PathBuf)> {
    for e in journal {
        let a = &e["args"];
        if e["tool"] == "checkpoint" && a["action"] == "object" && a["object"] == object {
            let (to, at) = (a["to"].as_u64(), e["seq"].as_u64());
            saves.retain(|(s, _)| Some(*s) <= to || Some(*s) >= at);
        }
    }
    let most = saves.len().saturating_sub(128);
    saves.split_off(most)
}

/// A step that names this object.
fn names(e: &Value, object: &str) -> bool {
    fn within(v: &Value, object: &str) -> bool {
        match v {
            Value::String(s) => s == object,
            Value::Array(a) => a.iter().any(|v| within(v, object)),
            Value::Object(m) => m.values().any(|v| within(v, object)),
            _ => false,
        }
    }
    within(&e["args"], object)
}

/// A step after which an object of this name is not the one from before.
fn replaces(e: &Value, object: &str) -> bool {
    match e["tool"].as_str() {
        Some("delete_object") => e["args"]["name"] == object,
        Some("reset_scene" | "open_blend") => true,
        _ => false,
    }
}

/// The artist worked on a copy that was saved here, and it was opened again: the things in
/// it are the same ones, and what differs in them is work by hand.
fn reopened(e: &Value, journal: &[Value]) -> bool {
    e["tool"] == "open_blend"
        && journal.iter().any(|s| {
            s["tool"] == "save_blend"
                && s["args"]["output"] == e["args"]["path"]
                && s["seq"].as_u64() < e["seq"].as_u64()
        })
}

/// Between which saves this object was changed by hand, and where a tool changed it as
/// well. A line lists 50 names at most, so a full one could be about any object.
fn hand_work(saves: &[(u64, PathBuf)], journal: &[Value], object: &str) -> [Vec<usize>; 2] {
    let (mut by_hand, mut mixed) = (Vec::new(), Vec::new());
    for (i, w) in saves.windows(2).enumerate() {
        let steps = journal
            .iter()
            .filter(|e| e["seq"].as_u64().is_some_and(|s| w[0].0 < s && s <= w[1].0));
        let (hand, tools): (Vec<&Value>, Vec<&Value>) =
            steps.partition(|e| e["tool"] == BY_HAND || reopened(e, journal));
        let full = |e: &Value| {
            e["tool"] != BY_HAND || e["args"]["names"].as_array().is_some_and(|n| n.len() >= 50)
        };
        if hand.iter().any(|e| names(e, object) || full(e)) {
            if tools.iter().any(|e| names(e, object)) {
                mixed.push(i);
            } else {
                by_hand.push(i);
            }
        }
    }
    [by_hand, mixed]
}

/// Quick changes are not all saved. Make the saves that are missing after `base`, by
/// repeating the steps there, so that one change goes back and not several at once.
/// The scene as it is now is safe in the autosave, and is open again afterwards.
fn fill_saves(sess: &mut Session, base: &Path, steps: &[Value], object: &str) {
    let risky = |e: &Value| {
        let t = e["tool"].as_str().unwrap_or("");
        matches!(t, "checkpoint" | BY_HAND | PLACED | ROLLBACK)
            || !FILES_ONLY.contains(&t) && def(t).is_some_and(writes_files)
    };
    let gapless = steps
        .windows(2)
        .all(|w| w[0]["seq"].as_u64().map(|s| s + 1) == w[1]["seq"].as_u64());
    if sess.bridge.is_live() || steps.len() < 2 || !gapless || steps.iter().any(risky) {
        return; // then they go back together, and the reply says so
    }
    let d = sess.durable.as_ref().unwrap();
    let (dir, here) = (d.dir.join("history"), d.autosave_path());
    let all = d.last_save_ms * (steps.len() as u64) < 3000;
    let wait = Duration::from_secs(600);
    if sess
        .bridge
        .call("session_load", json!({"path": base}), wait)
        .is_ok()
    {
        for (i, e) in steps[..steps.len() - 1].iter().enumerate() {
            let one = [e.clone()];
            let skip = FILES_ONLY.contains(&e["tool"].as_str().unwrap_or(""));
            if !skip && replay(sess, &one).1.is_some() {
                break;
            }
            if all || names(e, object) || names(&steps[i + 1], object) {
                let path = dir.join(format!("{}.blend", e["seq"]));
                let saved = sess
                    .bridge
                    .call("session_save", json!({"path": path}), wait);
                if saved.is_err() {
                    break;
                }
            }
        }
    }
    if sess
        .bridge
        .call("session_load", json!({"path": here}), wait)
        .is_err()
    {
        sess.bridge.close(); // the next call brings the scene back from the same save
    }
}

/// Take back the last change of one object, and keep everything else as it is now.
fn object_back(sess: &mut Session, object: &str, part: Option<&str>) -> Result<String, String> {
    if sess.depth > 1 {
        return Err("undo cannot run inside a batch".into());
    }
    keep_by_hand(sess, true)?; // what the artist did since the last save is a step of its own
    if !save_now(sess) {
        return Err("undo was not done: the scene as it is now could not be saved first".into());
    }
    let journal = sess.durable.as_ref().unwrap().journal(0);
    let kept = |sess: &Session| {
        let d = sess.durable.as_ref().unwrap();
        let mut saves = d.history();
        saves.retain(|(s, _)| *s < d.autosave_seq);
        saves.push((d.autosave_seq, d.autosave_path()));
        saves_for(saves, &journal, object)
    };
    let ask = |sess: &mut Session, saves: &[(u64, PathBuf)], look: bool| {
        let files: Vec<&PathBuf> = saves.iter().map(|(_, p)| p).collect();
        let [by_hand, mixed] = hand_work(saves, &journal, object);
        sess.bridge.call(
            "object_back",
            json!({"name": object, "saves": files, "what": part.unwrap_or("any"), "look": look, "by_hand": by_hand, "mixed": mixed}),
            Duration::from_secs(600),
        )
    };
    let between = |to: u64, until: u64| -> Vec<Value> {
        let inside = |e: &&Value| e["seq"].as_u64().is_some_and(|s| to < s && s <= until);
        journal.iter().filter(inside).cloned().collect()
    };
    let mut saves = kept(sess);
    let first = ask(sess, &saves, true)?;
    let at = first["save"].as_u64().unwrap_or(0) as usize;
    let steps = between(saves[at].0, saves[at + 1].0);
    // The one before it had the same name and was another thing.
    if let Some(e) = steps
        .iter()
        .find(|e| first["made"] != true && replaces(e, object) && !reopened(e, &journal))
    {
        let why = match e["args"]["path"].as_str() {
            Some(file) => format!("came with {file}, which was opened"),
            None => "was made anew".into(),
        };
        return Err(format!(
            "{object} {why} after step {}, so there is no earlier state of it. Nothing was changed",
            saves[at].0
        ));
    }
    if steps.len() > 1 {
        let base = saves[at].1.clone();
        fill_saves(sess, &base, &steps, object);
        saves = kept(sess);
    }
    let r = ask(sess, &saves, false)?;
    let back = r["put_back"].as_object().cloned().unwrap_or_default();
    let list = |key: &str| {
        r[key]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(Value::as_str)
            .collect::<Vec<_>>()
            .join(", ")
    };
    let since = list("changed_since");
    let mut left: Vec<String> = Vec::new();
    if !since.is_empty() {
        left.push(format!("Not touched, because it was changed again after that, by hand or otherwise: {since}. Ask before you change it"));
    }
    for (k, why) in r["not_put_back"].as_object().into_iter().flatten() {
        left.push(format!(
            "Not put back: {k} ({})",
            why.as_str().unwrap_or("")
        ));
    }
    if back.is_empty() {
        left.insert(0, format!("Nothing of {object} was put back"));
        return Err(left.join(". "));
    }
    let at = r["save"].as_u64().unwrap_or(0) as usize;
    let (to, until) = (saves[at].0, saves[at + 1].0);
    let steps: Vec<String> = between(to, until)
        .iter()
        .filter(|e| names(e, object))
        .map(step_label)
        .collect();
    let point = sess.durable.as_ref().unwrap().checkpoint_path("_undo");
    let saved = sess.bridge.call(
        "session_save",
        json!({"path": point}),
        Duration::from_secs(600),
    );
    let d = sess.durable.as_mut().unwrap();
    if let Err(e) = saved {
        d.unsure = true; // the next call brings back the save made before this
        sess.bridge.close();
        return Err(format!(
            "undo was not done, and the scene is as it was: {e}"
        ));
    }
    d.record_with(
        "checkpoint",
        &json!({"action": "object", "object": object, "to": to, "name": "_undo"}),
        &r["put_back"],
    );
    d.force_autosave = true;
    let told: Vec<String> = back
        .iter()
        .map(|(k, v)| match v.as_array() {
            Some(v) if v.len() == 2 => format!("{k} from {} to {}", v[0], v[1]),
            _ => format!("{k} as it was"),
        })
        .collect();
    let mut out = format!(
        "Put {object} back to how it was at step {to}: {}. Everything else stays as it is now. undo without object takes this back",
        told.join("; ")
    );
    if steps.len() > 1 {
        out.push_str(&format!(
            ". No scene was kept in between, so these changes went back together: {}",
            steps.join(", ")
        ));
    }
    for l in left {
        out.push_str(". ");
        out.push_str(&l);
    }
    Ok(out)
}

fn step_back(sess: &mut Session, undo: bool) -> Result<String, String> {
    let word = if undo { "undo" } else { "redo" };
    if sess.depth > 1 {
        return Err(format!("{word} cannot run inside a batch"));
    }
    let d = sess.durable.as_mut().unwrap();
    let journal = d.journal(0);
    let (did, undid) = changes(&journal);
    let list = if undo { &did } else { &undid };
    let Some(last) = list.last() else {
        return Err(format!("nothing to {word}: no change in this session"));
    };
    let (to, what) = (last.before, last.what.clone());
    if sess.bridge.is_live()
        && sess
            .bridge
            .call("hands", json!({}), BUSY)
            .map_or(true, |r| r["by_hand"] != false)
        || journal
            .iter()
            .any(|e| e["tool"] == BY_HAND && e["seq"].as_u64() > Some(to))
    {
        return Err(format!(
            "{word} was not done: the artist changed the open scene by hand since that step, and going back to a saved scene would drop their work. The last change was {what}. Set it back with the tool that made it, or restore a named checkpoint"
        ));
    }
    // The scene as it is now must be safe first: redo comes back to it.
    if d.unsure || d.seq != d.autosave_seq {
        d.force_autosave = true;
        autosave(sess);
        let d = sess.durable.as_ref().unwrap();
        if d.unsure || d.seq != d.autosave_seq {
            return Err(format!(
                "{word} was not done: the scene as it is now could not be saved first"
            ));
        }
    }
    let d = sess.durable.as_ref().unwrap();
    let now_at = d.seq;
    let kept = d.history().into_iter().rev().find(|(s, _)| *s <= to);
    let from = kept.as_ref().map_or(0, |(s, _)| *s);
    let steps: Vec<Value> = journal
        .iter()
        .filter(|e| e["seq"].as_u64().is_some_and(|s| from < s && s <= to))
        .cloned()
        .collect();
    let repeatable = steps.len() as u64 == to - from
        && !steps.iter().any(|e| {
            let t = e["tool"].as_str().unwrap_or("");
            matches!(t, "checkpoint" | PLACED | BY_HAND | OPENS)
                || !FILES_ONLY.contains(&t) && def(t).is_some_and(writes_files)
        });
    let Some((_, base)) = kept.filter(|_| repeatable) else {
        return Err(format!(
            "cannot {word} {what}: the scene before it is no longer kept. Nothing was changed"
        ));
    };
    let (_, mut steps) = plan_replay(steps, Path::new(""), |_| PathBuf::new());
    steps.retain(|e| !FILES_ONLY.contains(&e["tool"].as_str().unwrap_or("")));
    // Links and pictures in a save count from its folder, and it was made one folder up.
    let start = d.dir.join("undo_base.blend");
    let _ = fs::remove_file(&start);
    fs::hard_link(&base, &start)
        .or_else(|_| fs::copy(&base, &start).map(|_| ()))
        .map_err(|e| format!("{word} was not done: the earlier save could not be read ({e})"))?;
    let point = d.checkpoint_path("_undo");
    let here = d.autosave_path();
    let back = |sess: &mut Session, why: String| {
        let again = sess.bridge.call(
            "session_load",
            json!({"path": here}),
            Duration::from_secs(600),
        );
        if again.is_err() {
            sess.bridge.close(); // the next call brings the scene back from the same save
        }
        format!("{word} was not done, and the scene is as it was: {why}")
    };
    let loaded = sess.bridge.call(
        "session_load",
        json!({"path": start}),
        Duration::from_secs(600),
    );
    let _ = fs::remove_file(&start);
    if let Err(e) = loaded {
        return Err(back(sess, e));
    }
    if let (_, Some(e)) = replay(sess, &steps) {
        return Err(back(sess, e));
    }
    let saved = sess.bridge.call(
        "session_save",
        json!({"path": point}),
        Duration::from_secs(600),
    );
    let objects = match saved {
        Ok(r) => r["objects"].clone(),
        Err(e) => return Err(back(sess, e)),
    };
    let ws = sess.bridge.workspace().to_path_buf();
    let d = sess.durable.as_mut().unwrap();
    let files = d.files_since(&ws, to);
    // What else happened after that change and goes with it: settings a render left behind.
    let also: Vec<String> = journal
        .iter()
        .filter(|e| undo && e["seq"].as_u64() > Some(last.after))
        .filter(|e| {
            e["tool"]
                .as_str()
                .is_some_and(|t| FILES_ONLY.contains(&t) && t.starts_with("render"))
        })
        .map(step_label)
        .collect();
    // From here on a crash comes back to this scene: see plan_replay.
    d.record("checkpoint", &json!({"action": word, "name": "_undo"}));
    d.force_autosave = true;
    let left = if undo { did.len() - 1 } else { undid.len() - 1 };
    // Undo goes newest first. Someone who meant an earlier change needs its old values.
    let earlier: String = did[..did.len().saturating_sub(1)]
        .iter()
        .rev()
        .filter(|c| undo && c.changed.is_object())
        .take(3)
        .map(|c| format!("\n- {}: from and to {}", clip(&c.what, 120), c.changed))
        .collect();
    let earlier = if earlier.is_empty() {
        earlier
    } else {
        format!("\nIf an earlier change was meant and this one should stay: redo, then set the old value yourself. Earlier changes that still stand:{earlier}")
    };
    Ok(format!(
        "{} {what}. The scene is back at {}{}{}. {}{}{}",
        if undo { "Took back" } else { "Brought back" },
        if undo {
            "how it was before that change".to_string()
        } else {
            "how it was with that change".to_string()
        },
        if objects.is_u64() {
            format!(" ({objects} objects)")
        } else {
            String::new()
        },
        if also.is_empty() {
            String::new()
        } else {
            format!(", and render settings left by {} went with it", also.join(", "))
        },
        match (undo, left) {
            (true, 0) => "Nothing earlier to undo; redo brings it back".into(),
            (true, n) => format!("undo again for the one before ({n} left); redo brings this one back (it was step {now_at})"),
            (false, 0) => "Nothing more to redo".into(),
            (false, n) => format!("{n} more to redo"),
        },
        own_undo(&what),
        files_note(&files) + &earlier
    ))
}

/// These tools take back their own change and leave everything done since as it is.
fn own_undo(what: &str) -> String {
    ["world_apply", "look_apply", "exact_apply", "asset_upgrade"]
        .iter()
        .filter(|t| what.contains(**t))
        .map(|t| format!(". To take back such a change later and keep the work done since, use {t} with undo"))
        .collect()
}

fn checkpoint_lines(d: &Durable) -> Vec<String> {
    let mut out = vec![if d.autosave_path().exists() {
        format!("autosave: step {} ({})", d.autosave_seq, ago(d.autosave_t))
    } else {
        "autosave: none yet".into()
    }];
    if let Some(c) = changes(&d.journal(0)).0.last() {
        out.push(format!("undo would take back: {}", c.what));
    }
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
    // Written over in one go and padded, never cut short or replaced: a reader sees
    // the old line or the new one, and no call waits for the disk.
    let line = format!("{v:<1023}\n", v = v.to_string());
    let path = dir.join("status.json");
    let fits = |n: u64| n <= line.len() as u64;
    if !path.metadata().map_or(true, |m| fits(m.len())) {
        let _ = write_atomic(&path, line.as_bytes());
        return;
    }
    let file = OpenOptions::new()
        .create(true)
        .truncate(false)
        .write(true)
        .open(&path);
    let _ = file.and_then(|mut f| f.write_all(line.as_bytes()));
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
        Tool::new("core", "project", "The big picture, kept on disk across restarts: brief (title, logline, format, style), characters, locations, shots and assets with status, decisions and to-dos, plus recent steps and restore points. Call get at the start of work and after a break; keep it current with set, upsert and remove.",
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
        Tool::new("core", "checkpoint", "Go back. undo takes back the last change and says what it was; repeat for earlier ones; redo. undo with object puts one object back and keeps all later work. save a named restore point before a risky change, restore it later, list, delete. After a crash the scene comes back by itself.",
            obj(json!({
                "action": {"type":"string","enum":["undo","redo","save","restore","list","delete"]},
                "name": {"type":"string","minLength":1,"maxLength":40},
                "note": {"type":"string","maxLength":200},
                "object": {"type":"string","minLength":1,"maxLength":63},
                "part": {"type":"string","enum":["place","look","shape","settings","motion"]},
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
    fn a_sequence_over_earlier_files_is_never_filled_up_by_hand() {
        let ws = tmp("over");
        let s = sess(&ws);
        let d = s.durable.as_ref().unwrap();
        let args = json!({"frames": "film/f_", "start": 1, "end": 8});
        let note = |open| {
            d.started(&ws, "render_animation", &args, open);
            unfinished_note(&ws, &d.unfinished().unwrap())
        };
        assert!(note(true).contains("begin at the first that is missing"));
        assert!(note(false).contains("only the missing frames are rendered"));
        fs::create_dir_all(ws.join("film")).unwrap();
        fs::write(ws.join("film/f_0001.png"), "").unwrap();
        let said = note(true);
        assert!(!said.contains("missing"), "{said}");
        assert!(said.contains("renders all"), "{said}");
        fs::remove_dir_all(&ws).unwrap();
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
    fn hand_work_is_told_apart_from_a_tools_work() {
        let saves: Vec<(u64, PathBuf)> = [1, 2, 3, 5, 6].map(|s| (s, PathBuf::new())).into();
        let hand = |seq: u64, names: Vec<String>| json!({"seq": seq, "tool": BY_HAND, "args": {"names": names}});
        let journal = [
            json!({"seq": 2, "tool": "transform", "args": {"name": "Lamp"}}),
            hand(3, vec!["Lamp".into()]),
            json!({"seq": 4, "tool": "transform", "args": {"name": "Lamp"}}),
            hand(5, vec!["Lamp".into(), "Cup".into()]),
            hand(6, (0..50).map(|i| format!("Tree {i}")).collect()),
        ];
        assert_eq!(hand_work(&saves, &journal, "Lamp"), [vec![1, 3], vec![2]]);
        assert_eq!(hand_work(&saves, &journal, "Cup"), [vec![2, 3], vec![]]);
        assert_eq!(hand_work(&saves, &journal, "Vase"), [vec![3], vec![]]);
        // A copy saved here and opened again is the same scene with work by hand in it. Another file is not.
        let copy = [
            json!({"seq": 2, "tool": "save_blend", "args": {"output": "mine.blend"}}),
            json!({"seq": 3, "tool": "open_blend", "args": {"path": "mine.blend"}}),
            json!({"seq": 5, "tool": "open_blend", "args": {"path": "other.blend"}}),
        ];
        assert_eq!(hand_work(&saves, &copy, "Lamp"), [vec![1], vec![]]);
        assert!(reopened(&copy[1], &copy) && !reopened(&copy[2], &copy));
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
    fn every_listed_tool_exists_once() {
        for name in FILES_ONLY.iter().chain(NAMES_OWN_FILES) {
            assert!(def(name).is_some(), "{name} is not a tool");
        }
        assert!(!NAMES_OWN_FILES.iter().any(|n| FILES_ONLY.contains(n)));
        for e in effects().as_array().unwrap() {
            // A file that a call wrote must never be written again by coming back.
            assert!(e["files"] == false || e["after_crash"] != "repeated", "{e}");
        }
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
