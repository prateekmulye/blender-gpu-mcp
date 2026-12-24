//! One session per folder. Two servers on the same workspace would each keep a
//! scene of their own and overwrite the other's saves without a word, so the
//! second one waits until the first has ended. The system lets go of the lock
//! when a process ends, however it ends.

use std::fs::{self, File, OpenOptions};
use std::io;
use std::path::Path;
use std::time::{Duration, Instant};

use serde_json::{json, Value};

/// The folder is ours for as long as this lives.
pub struct Lock {
    _file: Option<File>,
}

#[cfg(unix)]
fn open(path: &Path) -> io::Result<Option<File>> {
    use std::os::fd::AsRawFd;
    extern "C" {
        fn flock(fd: i32, operation: i32) -> i32;
    }
    const EXCLUSIVE_NOW: i32 = 2 | 4; // LOCK_EX | LOCK_NB, the same on Linux and macOS
    let file = OpenOptions::new()
        .create(true)
        .truncate(false)
        .write(true)
        .open(path)?;
    // SAFETY: the file is open for the whole call, and flock touches no memory of ours.
    if unsafe { flock(file.as_raw_fd(), EXCLUSIVE_NOW) } == 0 {
        return Ok(Some(file));
    }
    match io::Error::last_os_error() {
        e if e.kind() == io::ErrorKind::WouldBlock => Ok(None),
        e => Err(e),
    }
}

#[cfg(windows)]
fn open(path: &Path) -> io::Result<Option<File>> {
    use std::os::windows::fs::OpenOptionsExt;
    const SHARING_VIOLATION: i32 = 32;
    match OpenOptions::new()
        .create(true)
        .truncate(false)
        .write(true)
        .share_mode(0)
        .open(path)
    {
        Ok(f) => Ok(Some(f)),
        Err(e) if e.raw_os_error() == Some(SHARING_VIOLATION) => Ok(None),
        Err(e) => Err(e),
    }
}

/// Take the folder, or say who has it. A folder that cannot be locked at all
/// (some network drives) works without a lock, as it always did.
pub fn take(ws: &Path, wait: Duration) -> Result<Lock, String> {
    let dir = ws.join(".bgmcp");
    let _ = fs::create_dir_all(&dir);
    let end = Instant::now() + wait;
    let mut asked = false;
    loop {
        match open(&dir.join("lock")) {
            Ok(None) if Instant::now() < end => {
                if !asked {
                    asked = fs::write(dir.join("wanted"), "").is_ok();
                }
                std::thread::sleep(Duration::from_millis(100));
            }
            Ok(None) => return Err(who(ws)),
            Ok(file) => {
                note(ws, "", false);
                let _ = fs::remove_file(dir.join("wanted"));
                return Ok(Lock { _file: file });
            }
            Err(_) => return Ok(Lock { _file: None }),
        }
    }
}

/// Write down which app this session belongs to, for whoever finds the folder taken.
pub fn note(ws: &Path, app: &str, leaving: bool) {
    let app: String = app.chars().filter(|c| !c.is_control()).take(60).collect();
    let v = json!({"process": std::process::id(), "app": app, "leaving": leaving});
    let _ = fs::write(ws.join(".bgmcp").join("session.json"), v.to_string());
}

/// Whether another session asked for this folder in the last minute.
pub fn wanted(ws: &Path) -> bool {
    fs::metadata(ws.join(".bgmcp").join("wanted"))
        .and_then(|m| m.modified())
        .is_ok_and(|t| t.elapsed().is_ok_and(|d| d < Duration::from_secs(60)))
}

fn who(ws: &Path) -> String {
    let v: Value = fs::read(ws.join(".bgmcp").join("session.json"))
        .ok()
        .and_then(|b| serde_json::from_slice(&b).ok())
        .unwrap_or(Value::Null);
    if v["leaving"] == true {
        return "an earlier session is finishing its background job and was asked to hand over; try again in a moment".into();
    }
    match (v["process"].as_u64(), v["app"].as_str().unwrap_or("")) {
        (Some(p), "") => format!("process {p}"),
        (Some(p), app) => format!("{app}, process {p}"),
        _ => "another process".into(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_folder_has_one_session_at_a_time() {
        let ws = std::env::temp_dir().join(format!("bgmcp-lock-{}", std::process::id()));
        let first = take(&ws, Duration::ZERO).ok().unwrap();
        note(&ws, "Some App", false);
        let said = take(&ws, Duration::from_millis(150)).err().unwrap();
        assert!(said.contains("Some App"), "{said}");
        drop(first);
        assert!(take(&ws, Duration::ZERO).is_ok());
        let _ = fs::remove_dir_all(ws);
    }
}
