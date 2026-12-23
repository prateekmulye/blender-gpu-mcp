//! Locations: workspace, token file, cache, and the Blender executable.

use std::env;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::Command;

pub const APP: &str = "bevel";
/// What this was called before. Its token file and environment variable still count.
const OLD_APP: &str = "blender-gpu-mcp";

fn home() -> PathBuf {
    env::var_os("HOME")
        .or_else(|| env::var_os("USERPROFILE"))
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."))
}

/// Config dir. Must match `token_path()` in addon/gpu_mcp_bridge/live.py. A token
/// made under the old name stays in use, so an add-on or client that knows the
/// old folder and one that knows the new folder agree.
pub fn config_dir() -> PathBuf {
    let base = if cfg!(target_os = "macos") {
        home().join("Library/Application Support")
    } else if cfg!(windows) {
        env::var_os("APPDATA")
            .map(PathBuf::from)
            .unwrap_or_else(|| home().join("AppData/Roaming"))
    } else {
        env::var_os("XDG_CONFIG_HOME")
            .map(PathBuf::from)
            .unwrap_or_else(|| home().join(".config"))
    };
    app_dir(&base)
}

fn app_dir(base: &Path) -> PathBuf {
    let (new, old) = (base.join(APP), base.join(OLD_APP));
    if old.join("token").is_file() && !new.join("token").is_file() {
        old
    } else {
        new
    }
}

/// BEVEL_WORKSPACE, or BGMCP_WORKSPACE from a setup made under the old name.
pub fn workspace_env() -> Option<PathBuf> {
    ["BEVEL_WORKSPACE", "BGMCP_WORKSPACE"]
        .into_iter()
        .find_map(env::var_os)
        .map(PathBuf::from)
}

pub fn cache_dir() -> PathBuf {
    if cfg!(target_os = "macos") {
        home().join("Library/Caches").join(APP)
    } else if cfg!(windows) {
        env::var_os("LOCALAPPDATA")
            .map(PathBuf::from)
            .unwrap_or_else(|| home().join("AppData/Local"))
            .join(APP)
    } else {
        env::var_os("XDG_CACHE_HOME")
            .map(PathBuf::from)
            .unwrap_or_else(|| home().join(".cache"))
            .join(APP)
    }
}

pub fn token_path() -> PathBuf {
    config_dir().join("token")
}

pub fn default_workspace() -> PathBuf {
    home().join("BlenderAssets")
}

pub fn random_token() -> String {
    let mut b = [0u8; 32];
    getrandom::getrandom(&mut b).expect("OS random number generator unavailable");
    b.iter().map(|x| format!("{x:02x}")).collect()
}

/// Create (or replace) the live-mode token file, readable only by this user.
pub fn write_token() -> std::io::Result<PathBuf> {
    let dir = config_dir();
    fs::create_dir_all(&dir)?;
    let path = token_path();
    let tmp = dir.join("token.tmp");
    let _ = fs::remove_file(&tmp);
    {
        let mut opts = fs::OpenOptions::new();
        opts.write(true).create_new(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            opts.mode(0o600);
        }
        let mut f = opts.open(&tmp)?;
        f.write_all(random_token().as_bytes())?;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&dir, fs::Permissions::from_mode(0o700))?;
    }
    fs::rename(&tmp, &path)?;
    Ok(path)
}

pub fn read_token() -> Result<String, String> {
    let path = token_path();
    let meta = fs::metadata(&path).map_err(|_| {
        format!(
            "no token file at {}. Run `bevel token` first.",
            path.display()
        )
    })?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        if meta.permissions().mode() & 0o077 != 0 {
            return Err(format!(
                "{} is readable by other users. Run `bevel token` to recreate it.",
                path.display()
            ));
        }
    }
    #[cfg(not(unix))]
    let _ = meta;
    let t = fs::read_to_string(&path).map_err(|e| e.to_string())?;
    let t = t.trim().to_string();
    if t.len() < 32 {
        return Err("token file is too short. Run `bevel token`.".into());
    }
    Ok(t)
}

/// Find Blender: --blender flag, BLENDER_PATH, then the usual install places.
pub fn find_blender(flag: Option<&str>) -> Result<PathBuf, String> {
    if let Some(p) = flag
        .map(PathBuf::from)
        .or_else(|| env::var_os("BLENDER_PATH").map(PathBuf::from))
    {
        return if p.is_file() {
            Ok(p)
        } else {
            Err(format!("Blender not found at {}", p.display()))
        };
    }
    let mut candidates: Vec<PathBuf> = Vec::new();
    if cfg!(target_os = "macos") {
        candidates.push("/Applications/Blender.app/Contents/MacOS/Blender".into());
        candidates.push(home().join("Applications/Blender.app/Contents/MacOS/Blender"));
    } else if cfg!(windows) {
        let pf = env::var_os("ProgramFiles")
            .map(PathBuf::from)
            .unwrap_or_else(|| "C:\\Program Files".into());
        let base = pf.join("Blender Foundation");
        if let Ok(rd) = fs::read_dir(&base) {
            let mut dirs: Vec<PathBuf> = rd.filter_map(|e| e.ok().map(|e| e.path())).collect();
            dirs.sort();
            for d in dirs.into_iter().rev() {
                candidates.push(d.join("blender.exe"));
            }
        }
    }
    let exe = if cfg!(windows) {
        "blender.exe"
    } else {
        "blender"
    };
    if let Some(path) = env::var_os("PATH") {
        for dir in env::split_paths(&path) {
            candidates.push(dir.join(exe));
        }
    }
    candidates
        .into_iter()
        .find(|p| p.is_file())
        .ok_or_else(|| "Blender not found. Pass --blender PATH or set BLENDER_PATH.".into())
}

/// `blender --version` → (major, minor, patch).
pub fn blender_version(blender: &Path) -> Result<(u32, u32, u32), String> {
    let out = Command::new(blender)
        .arg("--version")
        .output()
        .map_err(|e| format!("could not run Blender: {e}"))?;
    let text = String::from_utf8_lossy(&out.stdout);
    let line = text
        .lines()
        .find(|l| l.starts_with("Blender "))
        .ok_or("Blender did not report a version")?;
    let ver = line
        .trim_start_matches("Blender ")
        .split_whitespace()
        .next()
        .unwrap_or("");
    let mut parts = ver.split('.').map(|p| p.parse::<u32>().unwrap_or(0));
    Ok((
        parts.next().unwrap_or(0),
        parts.next().unwrap_or(0),
        parts.next().unwrap_or(0),
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_token_from_the_old_name_stays_in_use() {
        let base = env::temp_dir().join(format!("bevel-config-{}", random_token()));
        let (new, old) = (base.join("bevel"), base.join("blender-gpu-mcp"));
        assert_eq!(app_dir(&base), new, "a new install uses the new folder");
        fs::create_dir_all(&old).unwrap();
        assert_eq!(
            app_dir(&base),
            new,
            "an old folder without a token is ignored"
        );
        fs::write(old.join("token"), "t").unwrap();
        assert_eq!(app_dir(&base), old, "an old token is found");
        fs::create_dir_all(&new).unwrap();
        fs::write(new.join("token"), "t").unwrap();
        assert_eq!(app_dir(&base), new, "a new token wins");
        fs::remove_dir_all(&base).unwrap();
    }
}
