//! Talking to Blender over a loopback socket with a token.
//!
//! Headless mode starts Blender in the background with our bridge script
//! (embedded in this binary, written to the cache dir and re-verified by
//! SHA-256 before every start). Live mode connects to the GPU MCP Bridge
//! add-on running inside an open Blender.

use std::collections::VecDeque;
use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{Shutdown, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use serde_json::{json, Value};
use sha2::{Digest, Sha256};

use crate::config;

pub const BRIDGE_FILES: &[(&str, &str)] = &[
    (
        "__init__.py",
        include_str!("../addon/gpu_mcp_bridge/__init__.py"),
    ),
    (
        "bridge.py",
        include_str!("../addon/gpu_mcp_bridge/bridge.py"),
    ),
    ("ops.py", include_str!("../addon/gpu_mcp_bridge/ops.py")),
    (
        "census.py",
        include_str!("../addon/gpu_mcp_bridge/census.py"),
    ),
    (
        "picture_fix.py",
        include_str!("../addon/gpu_mcp_bridge/picture_fix.py"),
    ),
    (
        "one_copy.py",
        include_str!("../addon/gpu_mcp_bridge/one_copy.py"),
    ),
    (
        "ops_exact.py",
        include_str!("../addon/gpu_mcp_bridge/ops_exact.py"),
    ),
    ("seen.py", include_str!("../addon/gpu_mcp_bridge/seen.py")),
    (
        "points.py",
        include_str!("../addon/gpu_mcp_bridge/points.py"),
    ),
    (
        "ops_check.py",
        include_str!("../addon/gpu_mcp_bridge/ops_check.py"),
    ),
    (
        "ops_gp.py",
        include_str!("../addon/gpu_mcp_bridge/ops_gp.py"),
    ),
    (
        "ops_sculpt.py",
        include_str!("../addon/gpu_mcp_bridge/ops_sculpt.py"),
    ),
    (
        "brush_math.py",
        include_str!("../addon/gpu_mcp_bridge/brush_math.py"),
    ),
    (
        "ops_brush.py",
        include_str!("../addon/gpu_mcp_bridge/ops_brush.py"),
    ),
    (
        "ops_brush_own.py",
        include_str!("../addon/gpu_mcp_bridge/ops_brush_own.py"),
    ),
    (
        "ops_brush_shape.py",
        include_str!("../addon/gpu_mcp_bridge/ops_brush_shape.py"),
    ),
    (
        "ops_brush_canvas.py",
        include_str!("../addon/gpu_mcp_bridge/ops_brush_canvas.py"),
    ),
    (
        "ops_rna.py",
        include_str!("../addon/gpu_mcp_bridge/ops_rna.py"),
    ),
    (
        "ops_anim.py",
        include_str!("../addon/gpu_mcp_bridge/ops_anim.py"),
    ),
    (
        "ops_model.py",
        include_str!("../addon/gpu_mcp_bridge/ops_model.py"),
    ),
    (
        "ops_uv.py",
        include_str!("../addon/gpu_mcp_bridge/ops_uv.py"),
    ),
    (
        "ops_render.py",
        include_str!("../addon/gpu_mcp_bridge/ops_render.py"),
    ),
    (
        "ops_vfx.py",
        include_str!("../addon/gpu_mcp_bridge/ops_vfx.py"),
    ),
    ("rigid.py", include_str!("../addon/gpu_mcp_bridge/rigid.py")),
    (
        "ops_cutout.py",
        include_str!("../addon/gpu_mcp_bridge/ops_cutout.py"),
    ),
    (
        "ops_track.py",
        include_str!("../addon/gpu_mcp_bridge/ops_track.py"),
    ),
    (
        "ops_video.py",
        include_str!("../addon/gpu_mcp_bridge/ops_video.py"),
    ),
    (
        "ops_editorial.py",
        include_str!("../addon/gpu_mcp_bridge/ops_editorial.py"),
    ),
    (
        "ops_subtitles.py",
        include_str!("../addon/gpu_mcp_bridge/ops_subtitles.py"),
    ),
    (
        "ops_handoff.py",
        include_str!("../addon/gpu_mcp_bridge/ops_handoff.py"),
    ),
    (
        "impossible_math.py",
        include_str!("../addon/gpu_mcp_bridge/impossible_math.py"),
    ),
    (
        "ops_impossible.py",
        include_str!("../addon/gpu_mcp_bridge/ops_impossible.py"),
    ),
    (
        "motion_math.py",
        include_str!("../addon/gpu_mcp_bridge/motion_math.py"),
    ),
    (
        "motion_human.py",
        include_str!("../addon/gpu_mcp_bridge/motion_human.py"),
    ),
    (
        "ops_motion.py",
        include_str!("../addon/gpu_mcp_bridge/ops_motion.py"),
    ),
    (
        "ops_gaze.py",
        include_str!("../addon/gpu_mcp_bridge/ops_gaze.py"),
    ),
    (
        "ops_human.py",
        include_str!("../addon/gpu_mcp_bridge/ops_human.py"),
    ),
    (
        "ops_face.py",
        include_str!("../addon/gpu_mcp_bridge/ops_face.py"),
    ),
    (
        "crowd_math.py",
        include_str!("../addon/gpu_mcp_bridge/crowd_math.py"),
    ),
    (
        "ops_creature.py",
        include_str!("../addon/gpu_mcp_bridge/ops_creature.py"),
    ),
    (
        "ops_crowd.py",
        include_str!("../addon/gpu_mcp_bridge/ops_crowd.py"),
    ),
    (
        "dragon_shape.py",
        include_str!("../addon/gpu_mcp_bridge/dragon_shape.py"),
    ),
    (
        "dragon_motion.py",
        include_str!("../addon/gpu_mcp_bridge/dragon_motion.py"),
    ),
    (
        "ops_dragon.py",
        include_str!("../addon/gpu_mcp_bridge/ops_dragon.py"),
    ),
    (
        "ops_mountains.py",
        include_str!("../addon/gpu_mcp_bridge/ops_mountains.py"),
    ),
    (
        "ops_shots.py",
        include_str!("../addon/gpu_mcp_bridge/ops_shots.py"),
    ),
    (
        "ops_spray.py",
        include_str!("../addon/gpu_mcp_bridge/ops_spray.py"),
    ),
    (
        "ops_worlds.py",
        include_str!("../addon/gpu_mcp_bridge/ops_worlds.py"),
    ),
    (
        "editable_math.py",
        include_str!("../addon/gpu_mcp_bridge/editable_math.py"),
    ),
    (
        "plant_math.py",
        include_str!("../addon/gpu_mcp_bridge/plant_math.py"),
    ),
    (
        "plant_build.py",
        include_str!("../addon/gpu_mcp_bridge/plant_build.py"),
    ),
    (
        "editable_plants.py",
        include_str!("../addon/gpu_mcp_bridge/editable_plants.py"),
    ),
    (
        "linked.py",
        include_str!("../addon/gpu_mcp_bridge/linked.py"),
    ),
    (
        "standing.py",
        include_str!("../addon/gpu_mcp_bridge/standing.py"),
    ),
    (
        "shapes.py",
        include_str!("../addon/gpu_mcp_bridge/shapes.py"),
    ),
    (
        "editable_parts.py",
        include_str!("../addon/gpu_mcp_bridge/editable_parts.py"),
    ),
    (
        "ops_editable.py",
        include_str!("../addon/gpu_mcp_bridge/ops_editable.py"),
    ),
    (
        "ops_look.py",
        include_str!("../addon/gpu_mcp_bridge/ops_look.py"),
    ),
    (
        "flow_math.py",
        include_str!("../addon/gpu_mcp_bridge/flow_math.py"),
    ),
    (
        "river_math.py",
        include_str!("../addon/gpu_mcp_bridge/river_math.py"),
    ),
    (
        "editable_weather.py",
        include_str!("../addon/gpu_mcp_bridge/editable_weather.py"),
    ),
    (
        "editable_water.py",
        include_str!("../addon/gpu_mcp_bridge/editable_water.py"),
    ),
    (
        "fall_math.py",
        include_str!("../addon/gpu_mcp_bridge/fall_math.py"),
    ),
    (
        "water_rings.py",
        include_str!("../addon/gpu_mcp_bridge/water_rings.py"),
    ),
    (
        "water_looks.py",
        include_str!("../addon/gpu_mcp_bridge/water_looks.py"),
    ),
    (
        "ops_water.py",
        include_str!("../addon/gpu_mcp_bridge/ops_water.py"),
    ),
    (
        "building_math.py",
        include_str!("../addon/gpu_mcp_bridge/building_math.py"),
    ),
    (
        "building_looks.py",
        include_str!("../addon/gpu_mcp_bridge/building_looks.py"),
    ),
    (
        "room_math.py",
        include_str!("../addon/gpu_mcp_bridge/room_math.py"),
    ),
    (
        "room_parts.py",
        include_str!("../addon/gpu_mcp_bridge/room_parts.py"),
    ),
    (
        "building_parts.py",
        include_str!("../addon/gpu_mcp_bridge/building_parts.py"),
    ),
    (
        "town_math.py",
        include_str!("../addon/gpu_mcp_bridge/town_math.py"),
    ),
    (
        "town_parts.py",
        include_str!("../addon/gpu_mcp_bridge/town_parts.py"),
    ),
    (
        "ops_building.py",
        include_str!("../addon/gpu_mcp_bridge/ops_building.py"),
    ),
    (
        "cave_math.py",
        include_str!("../addon/gpu_mcp_bridge/cave_math.py"),
    ),
    (
        "ops_caves.py",
        include_str!("../addon/gpu_mcp_bridge/ops_caves.py"),
    ),
    (
        "fauna_math.py",
        include_str!("../addon/gpu_mcp_bridge/fauna_math.py"),
    ),
    (
        "fauna_build.py",
        include_str!("../addon/gpu_mcp_bridge/fauna_build.py"),
    ),
    (
        "ops_fauna.py",
        include_str!("../addon/gpu_mcp_bridge/ops_fauna.py"),
    ),
    (
        "ecology_math.py",
        include_str!("../addon/gpu_mcp_bridge/ecology_math.py"),
    ),
    (
        "ops_ecology.py",
        include_str!("../addon/gpu_mcp_bridge/ops_ecology.py"),
    ),
    (
        "traffic_math.py",
        include_str!("../addon/gpu_mcp_bridge/traffic_math.py"),
    ),
    (
        "traffic_build.py",
        include_str!("../addon/gpu_mcp_bridge/traffic_build.py"),
    ),
    (
        "ops_traffic.py",
        include_str!("../addon/gpu_mcp_bridge/ops_traffic.py"),
    ),
    (
        "people_math.py",
        include_str!("../addon/gpu_mcp_bridge/people_math.py"),
    ),
    (
        "people_steps.py",
        include_str!("../addon/gpu_mcp_bridge/people_steps.py"),
    ),
    (
        "people_build.py",
        include_str!("../addon/gpu_mcp_bridge/people_build.py"),
    ),
    (
        "ops_people.py",
        include_str!("../addon/gpu_mcp_bridge/ops_people.py"),
    ),
    (
        "map_math.py",
        include_str!("../addon/gpu_mcp_bridge/map_math.py"),
    ),
    (
        "map_files.py",
        include_str!("../addon/gpu_mcp_bridge/map_files.py"),
    ),
    (
        "ops_maps.py",
        include_str!("../addon/gpu_mcp_bridge/ops_maps.py"),
    ),
    (
        "ops_scans.py",
        include_str!("../addon/gpu_mcp_bridge/ops_scans.py"),
    ),
    (
        "kit_files.py",
        include_str!("../addon/gpu_mcp_bridge/kit_files.py"),
    ),
    (
        "ops_kits.py",
        include_str!("../addon/gpu_mcp_bridge/ops_kits.py"),
    ),
    (
        "ops_sketch.py",
        include_str!("../addon/gpu_mcp_bridge/ops_sketch.py"),
    ),
    (
        "ops_views.py",
        include_str!("../addon/gpu_mcp_bridge/ops_views.py"),
    ),
    (
        "view_math.py",
        include_str!("../addon/gpu_mcp_bridge/view_math.py"),
    ),
    (
        "route_math.py",
        include_str!("../addon/gpu_mcp_bridge/route_math.py"),
    ),
    (
        "ops_routes.py",
        include_str!("../addon/gpu_mcp_bridge/ops_routes.py"),
    ),
    (
        "ops_space.py",
        include_str!("../addon/gpu_mcp_bridge/ops_space.py"),
    ),
    (
        "layout_geo.py",
        include_str!("../addon/gpu_mcp_bridge/layout_geo.py"),
    ),
    (
        "ops_tree.py",
        include_str!("../addon/gpu_mcp_bridge/ops_tree.py"),
    ),
    (
        "ops_layout.py",
        include_str!("../addon/gpu_mcp_bridge/ops_layout.py"),
    ),
    (
        "ops_framing.py",
        include_str!("../addon/gpu_mcp_bridge/ops_framing.py"),
    ),
    (
        "ops_review.py",
        include_str!("../addon/gpu_mcp_bridge/ops_review.py"),
    ),
    (
        "ops_interchange.py",
        include_str!("../addon/gpu_mcp_bridge/ops_interchange.py"),
    ),
    (
        "ops_color.py",
        include_str!("../addon/gpu_mcp_bridge/ops_color.py"),
    ),
    (
        "fracture_math.py",
        include_str!("../addon/gpu_mcp_bridge/fracture_math.py"),
    ),
    (
        "ops_destruct.py",
        include_str!("../addon/gpu_mcp_bridge/ops_destruct.py"),
    ),
    (
        "ops_micro.py",
        include_str!("../addon/gpu_mcp_bridge/ops_micro.py"),
    ),
    (
        "water_math.py",
        include_str!("../addon/gpu_mcp_bridge/water_math.py"),
    ),
    (
        "ops_fluids.py",
        include_str!("../addon/gpu_mcp_bridge/ops_fluids.py"),
    ),
    (
        "liquid_math.py",
        include_str!("../addon/gpu_mcp_bridge/liquid_math.py"),
    ),
    (
        "ops_fluidsim.py",
        include_str!("../addon/gpu_mcp_bridge/ops_fluidsim.py"),
    ),
    (
        "ops_drive.py",
        include_str!("../addon/gpu_mcp_bridge/ops_drive.py"),
    ),
    (
        "ops_rig.py",
        include_str!("../addon/gpu_mcp_bridge/ops_rig.py"),
    ),
    (
        "answers.py",
        include_str!("../addon/gpu_mcp_bridge/answers.py"),
    ),
    (
        "darkroom.py",
        include_str!("../addon/gpu_mcp_bridge/darkroom.py"),
    ),
    ("front.py", include_str!("../addon/gpu_mcp_bridge/front.py")),
    ("hands.py", include_str!("../addon/gpu_mcp_bridge/hands.py")),
    ("live.py", include_str!("../addon/gpu_mcp_bridge/live.py")),
    ("watch.py", include_str!("../addon/gpu_mcp_bridge/watch.py")),
    (
        "ops_studio.py",
        include_str!("../addon/gpu_mcp_bridge/ops_studio.py"),
    ),
    (
        "ops_upgrade.py",
        include_str!("../addon/gpu_mcp_bridge/ops_upgrade.py"),
    ),
    (
        "surface_math.py",
        include_str!("../addon/gpu_mcp_bridge/surface_math.py"),
    ),
    (
        "ops_surface.py",
        include_str!("../addon/gpu_mcp_bridge/ops_surface.py"),
    ),
    (
        "style_data.py",
        include_str!("../addon/gpu_mcp_bridge/style_data.py"),
    ),
    (
        "track_quality.py",
        include_str!("../addon/gpu_mcp_bridge/track_quality.py"),
    ),
    (
        "gltf_measure.py",
        include_str!("../addon/gpu_mcp_bridge/gltf_measure.py"),
    ),
    (
        "outputs.py",
        include_str!("../addon/gpu_mcp_bridge/outputs.py"),
    ),
    (
        "playback.py",
        include_str!("../addon/gpu_mcp_bridge/playback.py"),
    ),
    (
        "frame_jobs.py",
        include_str!("../addon/gpu_mcp_bridge/frame_jobs.py"),
    ),
    (
        "same_picture.py",
        include_str!("../addon/gpu_mcp_bridge/same_picture.py"),
    ),
    (
        "render_scope.py",
        include_str!("../addon/gpu_mcp_bridge/render_scope.py"),
    ),
    (
        "style_math.py",
        include_str!("../addon/gpu_mcp_bridge/style_math.py"),
    ),
    (
        "ops_style.py",
        include_str!("../addon/gpu_mcp_bridge/ops_style.py"),
    ),
    (
        "matter_math.py",
        include_str!("../addon/gpu_mcp_bridge/matter_math.py"),
    ),
    (
        "matter_table.py",
        include_str!("../addon/gpu_mcp_bridge/matter_table.py"),
    ),
    (
        "ops_matter.py",
        include_str!("../addon/gpu_mcp_bridge/ops_matter.py"),
    ),
    (
        "ops_vehicle.py",
        include_str!("../addon/gpu_mcp_bridge/ops_vehicle.py"),
    ),
    (
        "ops_garment.py",
        include_str!("../addon/gpu_mcp_bridge/ops_garment.py"),
    ),
    (
        "ops_lost.py",
        include_str!("../addon/gpu_mcp_bridge/ops_lost.py"),
    ),
    (
        "ops_budget.py",
        include_str!("../addon/gpu_mcp_bridge/ops_budget.py"),
    ),
    (
        "ops_copies.py",
        include_str!("../addon/gpu_mcp_bridge/ops_copies.py"),
    ),
    (
        "ops_keys.py",
        include_str!("../addon/gpu_mcp_bridge/ops_keys.py"),
    ),
    (
        "ops_picture.py",
        include_str!("../addon/gpu_mcp_bridge/ops_picture.py"),
    ),
    (
        "ops_marks.py",
        include_str!("../addon/gpu_mcp_bridge/ops_marks.py"),
    ),
    (
        "ops_signal.py",
        include_str!("../addon/gpu_mcp_bridge/ops_signal.py"),
    ),
    (
        "ops_back.py",
        include_str!("../addon/gpu_mcp_bridge/ops_back.py"),
    ),
    (
        "ops_session.py",
        include_str!("../addon/gpu_mcp_bridge/ops_session.py"),
    ),
    (
        "headless.py",
        include_str!("../addon/gpu_mcp_bridge/headless.py"),
    ),
    (
        "blender_manifest.toml",
        include_str!("../addon/gpu_mcp_bridge/blender_manifest.toml"),
    ),
];

/// Where the live view stood last time, as Blender's own options. It may be on a second screen.
fn last_place(ws: &Path) -> Vec<String> {
    let note = fs::read(ws.join(".bgmcp").join("window.json")).unwrap_or_default();
    let note: Value = serde_json::from_slice(&note).unwrap_or_default();
    let at: Vec<i64> = note["at"]
        .as_array()
        .map(|a| a.iter().filter_map(Value::as_i64).collect())
        .unwrap_or_default();
    if at.len() != 4 || at[2] < 320 || at[3] < 200 {
        return vec!["--window-maximized".into()];
    }
    let mut out = vec!["--window-geometry".to_string()];
    out.extend(at.iter().map(i64::to_string));
    out
}

const MAX_LINE: usize = 1 << 20;
const NO_ANSWER: &str = "no answer from Blender";

fn encode_line(msg: &Value) -> Result<Vec<u8>, String> {
    let mut line = serde_json::to_vec(msg).map_err(|e| e.to_string())?;
    line.push(b'\n');
    if line.len() > MAX_LINE {
        return Err(format!(
            "arguments make the bridge request {} bytes, over the 1 MiB limit. Reduce the input. Nothing was sent.",
            line.len()
        ));
    }
    Ok(line)
}

pub fn sha256_hex(bytes: &[u8]) -> String {
    let d = Sha256::digest(bytes);
    d.iter().map(|b| format!("{b:02x}")).collect()
}

fn bridge_digest() -> String {
    let mut h = Sha256::new();
    for (name, body) in BRIDGE_FILES {
        h.update(name.as_bytes());
        h.update([0]);
        h.update(body.as_bytes());
    }
    h.finalize()
        .iter()
        .take(8)
        .map(|b| format!("{b:02x}"))
        .collect()
}

/// Write the embedded bridge to the cache and verify every file's hash.
pub fn install_bridge() -> Result<PathBuf, String> {
    let root = config::cache_dir().join(format!("bridge-{}", bridge_digest()));
    let pkg = root.join("gpu_mcp_bridge");
    fs::create_dir_all(&pkg).map_err(|e| format!("cannot create {}: {e}", pkg.display()))?;
    for (name, body) in BRIDGE_FILES {
        let p = pkg.join(name);
        let ok = fs::read(&p)
            .map(|b| sha256_hex(&b) == sha256_hex(body.as_bytes()))
            .unwrap_or(false);
        if !ok {
            // Written beside it and moved into place: another server may be starting from the same cache.
            let part = pkg.join(format!("{name}.{}.part", std::process::id()));
            fs::write(&part, body).map_err(|e| format!("cannot write {}: {e}", part.display()))?;
            fs::rename(&part, &p).map_err(|e| format!("cannot write {}: {e}", p.display()))?;
            let back = fs::read(&p).map_err(|e| e.to_string())?;
            if sha256_hex(&back) != sha256_hex(body.as_bytes()) {
                return Err(format!("bridge file {} failed verification", p.display()));
            }
        }
    }
    Ok(pkg.join("headless.py"))
}

/// Stops the running call from another thread.
#[derive(Clone, Default)]
pub struct Halt {
    asked: Arc<AtomicBool>,
    line: Arc<Mutex<Option<TcpStream>>>,
}

impl Halt {
    fn file(ws: &Path) -> PathBuf {
        ws.join(".bgmcp").join("stop")
    }

    /// At the next safe point: the add-on looks for this file between pictures.
    pub fn soon(&self, ws: &Path) {
        self.asked.store(true, Ordering::SeqCst);
        let _ = fs::write(Self::file(ws), "");
    }

    /// Right away: hang up, which ends a Blender that we started.
    pub fn now(&self) -> Result<(), String> {
        let line = self.line.lock().unwrap_or_else(|e| e.into_inner());
        let line = line
            .as_ref()
            .ok_or("this Blender is open in a window: stop the work there (Esc)")?;
        self.asked.store(true, Ordering::SeqCst);
        line.shutdown(Shutdown::Both).map_err(|e| e.to_string())
    }

    pub fn asked(&self) -> bool {
        self.asked.load(Ordering::SeqCst)
    }

    pub fn clear(&self, ws: &Path) {
        self.asked.store(false, Ordering::SeqCst);
        let _ = fs::remove_file(Self::file(ws));
    }
}

#[derive(Clone)]
pub enum Mode {
    /// Started by us, in the background or, with `window`, as the live view.
    Headless {
        blender: PathBuf,
        window: bool,
    },
    Live {
        port: u16,
    },
}

struct Conn {
    stream: TcpStream,
    reader: BufReader<TcpStream>,
    child: Option<Child>,
    log: Arc<Mutex<VecDeque<String>>>,
    next_id: u64,
    blender_version: String,
    last_used: Instant,
}

/// How long an open window may draw, or do what the artist asked of it, before a call gives up.
/// Nothing can be answered meanwhile, and a heavy scene can take minutes without a graphics card.
pub const BUSY: Duration = Duration::from_secs(300);

/// Receives progress messages Blender sends while a long operation runs.
pub type ProgressSink = Box<dyn FnMut(&str) + Send>;

pub struct Bridge {
    mode: Mode,
    workspace: PathBuf,
    conn: Option<Conn>,
    /// A batch must not reconnect to another scene after a transport error.
    pub(crate) connection_failures: u64,
    /// Where progress lines go during the current call (set per MCP request).
    pub progress: Option<ProgressSink>,
    /// How many times a connection to Blender was opened in this process.
    pub connects: u64,
    /// Tells callers that a lost Blender comes back from the last autosave.
    pub resumes: bool,
    /// Set when the last call lost the connection: how long after sending.
    pub lost_after: Option<Duration>,
    pub halt: Halt,
    /// What the artist did by hand in the open window, not told to the client yet.
    pub heard: Vec<String>,
    /// The artist ended a render of this job in Blender.
    pub stopped: bool,
    /// The connection is to a window that an earlier session opened.
    pub adopted: bool,
}

fn drain<R: Read + Send + 'static>(
    r: R,
    log: Arc<Mutex<VecDeque<String>>>,
    ready: Option<mpsc::Sender<u16>>,
) {
    thread::spawn(move || {
        let mut ready = ready;
        for line in BufReader::new(r).lines().map_while(Result::ok) {
            if let Some(tx) = ready.as_ref() {
                if let Some(p) = line.strip_prefix("BGMCP_READY ") {
                    if let Ok(port) = p.trim().parse::<u16>() {
                        let _ = tx.send(port);
                        ready = None;
                        continue;
                    }
                }
            }
            let mut l = log.lock().unwrap();
            if l.len() >= 200 {
                l.pop_front();
            }
            l.push_back(line);
        }
    });
}

impl Bridge {
    pub fn new(mode: Mode, workspace: PathBuf) -> Self {
        Bridge {
            mode,
            workspace,
            conn: None,
            connection_failures: 0,
            progress: None,
            connects: 0,
            resumes: false,
            lost_after: None,
            halt: Halt::default(),
            heard: vec![],
            stopped: false,
            adopted: false,
        }
    }

    pub fn mode(&self) -> Mode {
        self.mode.clone()
    }

    /// Someone may be working in this Blender by hand.
    pub fn is_live(&self) -> bool {
        !matches!(self.mode, Mode::Headless { window: false, .. })
    }

    /// What an open Blender with this workspace says about itself.
    fn open_note(&self) -> Value {
        let note = fs::read(self.workspace.join(".bgmcp").join("open.json")).unwrap_or_default();
        serde_json::from_slice(&note).unwrap_or_default()
    }

    /// The window an earlier session left open, with the scene and the artist's work in it.
    fn left_open(&self, script: &Path, token: &str) -> Result<Option<Conn>, String> {
        let note = self.open_note();
        let port = note["port"].as_u64().and_then(|p| u16::try_from(p).ok());
        let code = script.parent().and_then(|p| fs::canonicalize(p).ok());
        let same = code.is_some() && code.as_deref() == note["code"].as_str().map(Path::new);
        let Some(port) = port.filter(|_| note["own"] == true && same) else {
            return Ok(None);
        };
        match knock(port, token, BUSY) {
            Ok(conn) => Ok(Some(conn)),
            // Something still listens there: starting a second window would leave the artist's work behind.
            Err(e) if e.contains(NO_ANSWER) => Err(format!(
                "Blender's window is open but has been busy for {} s, drawing or doing what the artist asked. Nothing was started and nothing in it was changed. Try again later. If it hangs, the person can close that window",
                BUSY.as_secs()
            )),
            Err(_) => Ok(None),
        }
    }

    /// Before the first call: when the artist has this workspace open in a Blender with the
    /// bridge running, work there instead of opening another window.
    pub fn settle(&mut self) -> bool {
        if self.connects > 0 || !matches!(self.mode, Mode::Headless { window: true, .. }) {
            return false;
        }
        let note = self.open_note();
        let port = note["port"].as_u64().and_then(|p| u16::try_from(p).ok());
        let (Some(port), Ok(token)) = (port, config::read_token()) else {
            return false;
        };
        if note["own"] == true || knock(port, &token, Duration::from_secs(5)).is_err() {
            return false; // our own window, or that Blender has gone
        }
        self.mode = Mode::Live { port };
        self.resumes = false;
        true
    }

    /// This Blender was opened by someone else, so its scene is not ours to bring back.
    pub fn is_borrowed(&self) -> bool {
        matches!(self.mode, Mode::Live { .. })
    }

    pub fn is_connected(&self) -> bool {
        self.conn.is_some()
    }

    /// True when Blender has closed its end (quit, crashed, bridge stopped):
    /// checked without sending anything, so no request goes into a dead socket.
    pub fn is_stale(&self) -> bool {
        let Some(c) = self.conn.as_ref() else {
            return false;
        };
        if c.stream.set_nonblocking(true).is_err() {
            return true;
        }
        let mut b = [0u8; 1];
        let closed = match c.stream.peek(&mut b) {
            Ok(0) => true,
            Ok(_) => false, // unexpected data, but the socket is alive
            Err(e) => e.kind() != std::io::ErrorKind::WouldBlock,
        };
        c.stream.set_nonblocking(false).ok();
        closed
    }

    /// Seconds since the connection last carried a request, if connected.
    pub fn idle_secs(&self) -> Option<u64> {
        self.conn.as_ref().map(|c| c.last_used.elapsed().as_secs())
    }

    /// Heartbeat: check that Blender still answers. Drops a dead connection
    /// (without restarting anything) so the next call reconnects cleanly.
    pub fn ping(&mut self) -> bool {
        let live = self.is_live();
        let ok = match self.conn.as_mut() {
            None => return false,
            Some(c) => c
                .round_trip(
                    &encode_line(&json!({"id": 0, "op": "ping", "args": {}})).expect("ping fits"),
                    if live { BUSY } else { Duration::from_secs(10) },
                    &mut None,
                    Some(0),
                )
                .map(|r| r.get("ok") == Some(&Value::Bool(true)))
                .unwrap_or(false),
        };
        if !ok {
            self.close();
        }
        ok
    }

    /// Hand a progress message to the current sink (batch steps use this too).
    pub fn report(&mut self, msg: &str) {
        if let Some(p) = self.progress.as_mut() {
            p(msg);
        }
    }

    pub fn workspace(&self) -> &Path {
        &self.workspace
    }

    fn connect(&mut self) -> Result<(), String> {
        let log = Arc::new(Mutex::new(VecDeque::new()));
        let (port, token, child) = match &self.mode {
            Mode::Live { port } => (*port, config::read_token()?, None),
            Mode::Headless { blender, window } => {
                let script = install_bridge()?;
                let token = if *window {
                    // One that the next session knows too, so it can go on in the same window.
                    config::read_token()
                        .or_else(|_| {
                            config::write_token()
                                .map_err(|e| e.to_string())
                                .and_then(|_| config::read_token())
                        })
                        .unwrap_or_else(|_| config::random_token())
                } else {
                    config::random_token()
                };
                self.adopted = false;
                if let Some(conn) = if *window {
                    self.left_open(&script, &token)?
                } else {
                    None
                } {
                    self.adopted = true;
                    self.start_with(conn);
                    return Ok(());
                }
                let mut start = Command::new(blender);
                if *window {
                    start.args(last_place(&self.workspace));
                } else {
                    start.arg("--background");
                }
                let mut child = start
                    .args(["--factory-startup", "--disable-autoexec"])
                    .args(["--python-exit-code", "1", "--python"])
                    .arg(&script)
                    .args(["--", "--workspace"])
                    .arg(&self.workspace)
                    .args(window.then_some("--window"))
                    .env("BGMCP_TOKEN", &token)
                    .stdin(Stdio::null())
                    .stdout(Stdio::piped())
                    .stderr(Stdio::piped())
                    .spawn()
                    .map_err(|e| format!("could not start Blender: {e}"))?;
                let (tx, rx) = mpsc::channel();
                drain(child.stdout.take().unwrap(), log.clone(), Some(tx));
                drain(child.stderr.take().unwrap(), log.clone(), None);
                let port = match rx.recv_timeout(Duration::from_secs(180)) {
                    Ok(p) => p,
                    Err(_) => {
                        let _ = child.kill();
                        let tail: Vec<String> = log
                            .lock()
                            .unwrap()
                            .iter()
                            .rev()
                            .take(15)
                            .rev()
                            .cloned()
                            .collect();
                        return Err(format!(
                            "Blender did not start the bridge:\n{}",
                            tail.join("\n")
                        ));
                    }
                };
                (port, token, Some(child))
            }
        };
        let mut conn = knock(port, &token, Duration::from_secs(30))?;
        conn.child = child;
        conn.log = log;
        self.start_with(conn);
        Ok(())
    }

    fn start_with(&mut self, conn: Conn) {
        *self.halt.line.lock().unwrap_or_else(|e| e.into_inner()) = (!self.is_borrowed())
            .then(|| conn.stream.try_clone().ok())
            .flatten();
        self.conn = Some(conn);
        self.connects += 1;
    }

    pub fn blender_version(&self) -> Option<&str> {
        self.conn.as_ref().map(|c| c.blender_version.as_str())
    }

    /// Run one bridge operation. Reconnects (and in headless mode restarts
    /// Blender) if the previous connection died.
    pub fn call(&mut self, op: &str, args: Value, timeout: Duration) -> Result<Value, String> {
        // Refuse oversized arguments before opening or disturbing a session.
        let id = self.conn.as_ref().map_or(1, |c| c.next_id);
        let line = encode_line(&json!({"id": id, "op": op, "args": args}))?;
        if self.conn.is_none() {
            self.connect()
                .inspect_err(|_| self.connection_failures += 1)?;
        }
        let conn = self.conn.as_mut().unwrap();
        conn.next_id += 1;
        let sent = Instant::now();
        conn.last_used = sent;
        self.lost_after = None;
        let res = conn.round_trip(&line, timeout, &mut self.progress, Some(id));
        conn.last_used = Instant::now();
        match res {
            Ok(resp) => {
                for f in resp["wrote"].as_array().into_iter().flatten() {
                    crate::moving::wrote(f[0].as_str().unwrap_or(""), &f[1]);
                }
                self.heard
                    .extend(resp["hands"].as_str().map(str::to_string));
                self.stopped |= resp["stopped"] == true;
                if resp.get("ok") == Some(&Value::Bool(true)) {
                    Ok(resp.get("result").cloned().unwrap_or(Value::Null))
                } else {
                    Err(resp
                        .get("error")
                        .and_then(Value::as_str)
                        .unwrap_or("Blender reported an error")
                        .to_string())
                }
            }
            Err(e) => {
                self.connection_failures += 1;
                if matches!(self.mode, Mode::Live { .. }) {
                    self.close();
                    return Err(format!(
                        "{e}. The live scene state is uncertain. Inspect the open scene before retrying."
                    ));
                }
                self.lost_after = Some(sent.elapsed());
                let tail: Vec<String> = conn
                    .log
                    .lock()
                    .unwrap()
                    .iter()
                    .rev()
                    .take(10)
                    .rev()
                    .cloned()
                    .collect();
                self.close();
                if self.is_live() && e.contains(NO_ANSWER) {
                    return Err(format!("{e}. Its window is still open and was left alone, with everything in it. It may be drawing a heavy scene. The next call goes on there, from the last finished step."));
                }
                let next = if self.resumes {
                    "This call was not applied. On the next call Blender restarts and the scene comes back from the last autosave."
                } else if self.is_live() {
                    "The next call reconnects to the open Blender."
                } else {
                    "The scene was lost and Blender will restart on the next call."
                };
                Err(format!(
                    "{e}. Blender stopped or timed out. {next}\n{}",
                    tail.join("\n")
                ))
            }
        }
    }

    /// Ends the connection, and a Blender in the background with it. An open window stays: whoever
    /// watched can go on working in it, it may only be busy, and the next connection goes on there.
    pub fn close(&mut self) {
        if self.is_live() {
            if let Some(mut child) = self.conn.as_mut().and_then(|c| c.child.take()) {
                thread::spawn(move || child.wait());
            }
        }
        if let Some(mut c) = self.conn.take() {
            if let Ok(line) = encode_line(&json!({"id": 0, "op": "shutdown"})) {
                let _ = c.stream.write_all(&line);
            }
            let _ = c.stream.shutdown(Shutdown::Both);
            if let Some(mut child) = c.child.take() {
                for _ in 0..50 {
                    if let Ok(Some(_)) = child.try_wait() {
                        return;
                    }
                    thread::sleep(Duration::from_millis(100));
                }
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    }
}

/// Connect to a bridge on this computer and show the token.
fn knock(port: u16, token: &str, patience: Duration) -> Result<Conn, String> {
    let at = std::net::SocketAddr::from(([127, 0, 0, 1], port));
    let stream = TcpStream::connect_timeout(&at, patience)
        .map_err(|e| format!("cannot reach the Blender bridge on 127.0.0.1:{port}: {e}"))?;
    stream.set_nodelay(true).ok();
    let mut conn = Conn {
        reader: BufReader::new(stream.try_clone().map_err(|e| e.to_string())?),
        stream,
        child: None,
        log: Arc::default(),
        next_id: 1,
        blender_version: String::new(),
        last_used: Instant::now(),
    };
    let auth = encode_line(&json!({ "auth": token }))?;
    let hello = conn.round_trip(&auth, patience, &mut None, None)?;
    if hello.get("ok") != Some(&Value::Bool(true)) {
        return Err("the Blender bridge refused the token".into());
    }
    conn.blender_version = hello["hello"]["blender"].as_str().unwrap_or("").to_string();
    Ok(conn)
}

impl Drop for Bridge {
    fn drop(&mut self) {
        self.close();
    }
}

impl Conn {
    /// Wait for the reply, forwarding progress for the current request.
    fn round_trip(
        &mut self,
        line: &[u8],
        timeout: Duration,
        progress: &mut Option<ProgressSink>,
        id: Option<u64>,
    ) -> Result<Value, String> {
        self.stream.write_all(line).map_err(|e| e.to_string())?;
        self.stream.set_read_timeout(Some(timeout)).ok();
        loop {
            let mut buf = Vec::new();
            let n = (&mut self.reader)
                .take(MAX_LINE as u64 + 1)
                .read_until(b'\n', &mut buf)
                .map_err(|e| format!("{NO_ANSWER}: {e}"))?;
            if n == 0 {
                return Err("Blender closed the connection".into());
            }
            if buf.len() > MAX_LINE {
                return Err("answer from Blender was too large".into());
            }
            let v: Value = serde_json::from_slice(&buf)
                .map_err(|e| format!("bad answer from Blender: {e}"))?;
            match v.get("progress").and_then(Value::as_str) {
                Some(p) if v.get("ok").is_none() => {
                    if v.get("id").and_then(Value::as_u64) == id {
                        if let Some(sink) = progress.as_mut() {
                            sink(p);
                        }
                    }
                }
                _ => return Ok(v),
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn oversized_request_is_refused_before_starting_blender() {
        let mut bridge = Bridge::new(
            Mode::Headless {
                blender: PathBuf::new(),
                window: false,
            },
            PathBuf::new(),
        );
        let error = bridge
            .call(
                "status",
                json!({"text":"x".repeat(1_048_576)}),
                Duration::from_secs(1),
            )
            .unwrap_err();
        assert!(error.contains("1 MiB"), "{error}");
        assert!(bridge.conn.is_none());
    }

    #[test]
    #[cfg(unix)]
    fn an_open_window_that_does_not_answer_is_left_open() {
        for window in [true, false] {
            let busy = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
            let stream = TcpStream::connect(busy.local_addr().unwrap()).unwrap();
            let child = Command::new("sleep").arg("30").spawn().unwrap();
            let pid = child.id().to_string();
            let mut bridge = Bridge::new(
                Mode::Headless {
                    blender: PathBuf::new(),
                    window,
                },
                PathBuf::new(),
            );
            bridge.start_with(Conn {
                reader: BufReader::new(stream.try_clone().unwrap()),
                stream,
                child: Some(child),
                log: Arc::default(),
                next_id: 1,
                blender_version: String::new(),
                last_used: Instant::now(),
            });
            let error = bridge
                .call("status", json!({}), Duration::from_millis(100))
                .unwrap_err();
            let runs = || Command::new("kill").args(["-0", &pid]).status().unwrap();
            assert_eq!(runs().success(), window, "{error}");
            assert_eq!(error.contains("left alone"), window, "{error}");
            assert!(!bridge.is_connected());
            let _ = Command::new("kill").arg(&pid).status();
        }
    }

    #[test]
    fn every_addon_file_is_embedded() {
        let dir = Path::new(env!("CARGO_MANIFEST_DIR")).join("addon/gpu_mcp_bridge");
        for e in fs::read_dir(dir).unwrap() {
            let name = e.unwrap().file_name().to_string_lossy().to_string();
            if name.ends_with(".py") || name.ends_with(".toml") {
                assert!(
                    BRIDGE_FILES.iter().any(|(n, _)| *n == name),
                    "{name} is not in BRIDGE_FILES"
                );
            }
        }
    }
}
