//! Finished files move into place as a set, even if everything stops halfway.
//!
//! A tool builds its files in a hidden folder beside the target. One file
//! moves in with a single rename, so it is always the old one or the new one.
//! For a set (a .gltf with its .bin and textures, a picture sequence, a
//! handoff pack) a note with every move is written first, to
//! `.bgmcp/moving/<id>.json`. If the computer or a program stops between two
//! moves, the next session finds the note and makes the moves that are left.
//! The add-on writes the same notes (`addon/gpu_mcp_bridge/outputs.py`).

use std::collections::BTreeMap;
use std::fs::{self, File};
use std::io::Write;
use std::path::{Component, Path, PathBuf};

use serde_json::{json, Value};

/// Moves in one set: (from, to), both absolute.
pub type Moves = [(PathBuf, PathBuf)];

fn folder(ws: &Path) -> PathBuf {
    ws.join(".bgmcp").join("moving")
}

fn sync(p: &Path) -> Result<(), String> {
    File::open(p)
        .and_then(|f| f.sync_all())
        .map_err(|e| format!("cannot save {}: {e}", p.display()))
}

fn regular(p: &Path) -> Option<u64> {
    fs::symlink_metadata(p)
        .ok()
        .filter(|m| m.is_file())
        .map(|m| m.len())
}

/// Keep the file that is about to be replaced, without a moment in which it is gone.
fn keep_old(to: &Path, kept: &Path) -> std::io::Result<bool> {
    if regular(to).is_none() {
        return Ok(false);
    }
    // Some disks (exFAT) have no hard links.
    fs::hard_link(to, kept).or_else(|_| fs::copy(to, kept).map(|_| ()))?;
    Ok(true)
}

/// Move a finished set into place. If a move fails, everything goes back.
/// `spare` is a hidden folder on the same disk for the files being replaced.
pub fn commit(ws: &Path, moves: &Moves, spare: &Path) -> Result<(), String> {
    let mut rows = Vec::new();
    for (from, to) in moves {
        let bytes = regular(from).ok_or_else(|| format!("missing staged file {}", to.display()))?;
        sync(from)?;
        let rel = |p: &Path| p.strip_prefix(ws).ok().and_then(Path::to_str).map(slash);
        let (Some(a), Some(b)) = (rel(from), rel(to)) else {
            return Err(format!("{} is outside the workspace", to.display()));
        };
        rows.push(json!({"from": a, "to": b, "bytes": bytes}));
    }
    let note = (moves.len() > 1)
        .then(|| write_note(ws, &rows))
        .transpose()?;
    let mut done: Vec<(&Path, Option<PathBuf>)> = Vec::new();
    for (i, (from, to)) in moves.iter().enumerate() {
        let kept = spare.join(format!(".bgmcp-old-{i}"));
        let res =
            keep_old(to, &kept).and_then(|old| fs::rename(from, to).map(|()| old.then_some(kept)));
        match res {
            Ok(old) => done.push((to, old)),
            Err(e) => {
                let mut msg = format!("cannot publish {}: {e}", to.display());
                for (to, old) in done.iter().rev() {
                    let back = match old {
                        Some(old) => fs::rename(old, to),
                        None => fs::remove_file(to),
                    };
                    if let Err(e) = back {
                        msg.push_str(&format!("; could not put {} back: {e}", to.display()));
                    }
                }
                if let Some(n) = note {
                    let _ = fs::remove_file(n);
                }
                return Err(msg);
            }
        }
    }
    if let Some(n) = note {
        let _ = fs::remove_file(n);
    }
    for row in &rows {
        wrote(row["to"].as_str().unwrap_or(""), &row["bytes"]);
    }
    Ok(())
}

thread_local! {
    /// What the current call has put in its final place: path and size.
    static WROTE: std::cell::RefCell<BTreeMap<String, Value>> = const { std::cell::RefCell::new(BTreeMap::new()) };
}

/// Note a finished file for the receipt of this call.
pub fn wrote(path: &str, bytes: &Value) {
    WROTE.with_borrow_mut(|w| w.insert(path.into(), bytes.clone()));
}

/// Everything noted since the last time this was asked.
pub fn take_wrote() -> BTreeMap<String, Value> {
    WROTE.take()
}

fn slash(s: &str) -> String {
    s.replace('\\', "/")
}

fn write_note(ws: &Path, rows: &[Value]) -> Result<PathBuf, String> {
    let dir = folder(ws);
    let path = dir.join(format!("{}.json", crate::config::random_token()));
    let part = path.with_extension("part");
    fs::create_dir_all(&dir)
        .and_then(|()| File::create(&part))
        .and_then(|mut f| {
            f.write_all(json!({ "moves": rows }).to_string().as_bytes())?;
            f.sync_all()
        })
        .and_then(|()| fs::rename(&part, &path))
        .map_err(|e| format!("cannot write the list of files to move: {e}"))?;
    Ok(path)
}

/// A path from a note, only if it stays inside the workspace.
fn inside(ws: &Path, v: &Value) -> Option<PathBuf> {
    let rel = Path::new(v.as_str()?);
    if !rel.components().all(|c| matches!(c, Component::Normal(_))) {
        return None;
    }
    let path = ws.join(rel);
    // The nearest folder that exists must really be in the workspace, not behind a link.
    let real = path.ancestors().skip(1).find_map(|p| p.canonicalize().ok());
    real.filter(|r| ws.canonicalize().is_ok_and(|w| r.starts_with(w)))
        .map(|_| path)
}

/// Finish every move that a stop interrupted. Says what happened, for the next reply.
/// Doing it twice, or while the mover is still alive, does no harm.
pub fn finish(ws: &Path) -> Vec<String> {
    let mut notes: Vec<PathBuf> = fs::read_dir(folder(ws))
        .into_iter()
        .flatten()
        .flatten()
        .map(|e| e.path())
        .filter(|p| p.extension().is_some_and(|x| x == "json"))
        .collect();
    notes.sort();
    let mut said = Vec::new();
    for note in notes {
        let rows = fs::read(&note)
            .ok()
            .and_then(|b| serde_json::from_slice::<Value>(&b).ok())
            .and_then(|v| v["moves"].as_array().cloned())
            .unwrap_or_default();
        let (mut moved, mut lost) = (0, Vec::new());
        let mut stages: Vec<PathBuf> = Vec::new();
        for r in &rows {
            let (Some(from), Some(to)) = (inside(ws, &r["from"]), inside(ws, &r["to"])) else {
                lost.push(r["to"].as_str().unwrap_or("?").to_string());
                continue;
            };
            let bytes = r["bytes"].as_u64();
            if regular(&from).is_some() && regular(&from) == bytes {
                let ok = fs::create_dir_all(to.parent().unwrap_or(ws)).is_ok()
                    && fs::rename(&from, &to).is_ok();
                if ok {
                    moved += 1;
                }
            }
            if regular(&to) != bytes {
                lost.push(r["to"].as_str().unwrap_or("?").to_string());
            }
            stages.extend(
                from.ancestors()
                    .find(|p| {
                        p.file_name()
                            .is_some_and(|n| n.to_string_lossy().starts_with(".bgmcp-"))
                    })
                    .map(Path::to_path_buf),
            );
        }
        let last = rows
            .last()
            .and_then(|r| r["to"].as_str())
            .unwrap_or("a set of files");
        if lost.is_empty() {
            stages.dedup();
            for s in stages {
                let _ = fs::remove_dir_all(s);
            }
            if moved > 0 {
                said.push(format!(
                    "A stop had interrupted {last} while its {} files moved into place. The last {moved} are in place now, so the set is complete.",
                    rows.len()
                ));
            }
        } else {
            lost.truncate(8);
            said.push(format!(
                "{last} is not complete: a stop interrupted it and {} could not be put in place. Make it again.",
                lost.join(", ")
            ));
        }
        let _ = fs::remove_file(note);
    }
    said
}

#[cfg(test)]
mod tests {
    use super::*;

    fn set(ws: &Path) -> Vec<(PathBuf, PathBuf)> {
        let stage = ws.join("out/.bgmcp-export-x");
        fs::create_dir_all(&stage).unwrap();
        ["a.bin", "b.png", "a.gltf"]
            .iter()
            .map(|n| {
                fs::write(ws.join("out").join(n), "old").unwrap();
                fs::write(stage.join(n), format!("new {n}")).unwrap();
                (stage.join(n), ws.join("out").join(n))
            })
            .collect()
    }

    #[test]
    fn stopped_after_any_move_the_next_start_completes_the_set() {
        for stopped_after in 0..=3 {
            let ws = std::env::temp_dir().join(crate::config::random_token());
            let moves = set(&ws);
            fs::write(ws.join("out/mine.txt"), "mine").unwrap();
            let rows: Vec<Value> = moves
                .iter()
                .map(|(a, b)| {
                    let rel = |p: &Path| p.strip_prefix(&ws).unwrap().to_str().unwrap().to_string();
                    json!({"from": rel(a), "to": rel(b), "bytes": regular(a)})
                })
                .collect();
            write_note(&ws, &rows).unwrap();
            for (a, b) in &moves[..stopped_after] {
                fs::rename(a, b).unwrap();
            }
            let said = finish(&ws);
            assert_eq!(said.len(), usize::from(stopped_after < 3), "{said:?}");
            for n in ["a.bin", "b.png", "a.gltf"] {
                assert_eq!(
                    fs::read_to_string(ws.join("out").join(n)).unwrap(),
                    format!("new {n}")
                );
            }
            assert_eq!(fs::read_dir(ws.join("out")).unwrap().count(), 4); // the set and the file that was already there
            assert!(finish(&ws).is_empty());
            fs::remove_dir_all(ws).unwrap();
        }
    }

    #[test]
    fn a_lost_file_is_named_and_nothing_else_is_touched() {
        let ws = std::env::temp_dir().join(crate::config::random_token());
        let moves = set(&ws);
        let rows = json!([{"from": "out/.bgmcp-export-x/a.bin", "to": "out/a.bin", "bytes": 99},
                          {"from": "../x", "to": "../y", "bytes": 1}]);
        write_note(&ws, rows.as_array().unwrap()).unwrap();
        let said = finish(&ws);
        assert!(said[0].contains("out/a.bin") && said[0].contains("Make it again"));
        assert_eq!(fs::read_to_string(&moves[0].1).unwrap(), "old");
        fs::remove_dir_all(ws).unwrap();
    }
}
