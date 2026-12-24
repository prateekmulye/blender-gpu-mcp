//! Editorial toolset: the sequencer's edit to and from other editing programs
//! (OpenTimelineIO and CMX 3600 EDL), a frame-by-frame check of a timeline file
//! against the edit, and subtitle files (SubRip and WebVTT).

use serde_json::{json, Value};

use crate::tools::{name, obj, rel, PathArg, Tool};

const EDIT: &[&str] = &[".otio", ".edl"];
const SUBS: &[&str] = &[".srt", ".vtt"];

fn timecode(desc: &str) -> Value {
    json!({"type":"string","pattern":"^[0-9]{2}:[0-9]{2}:[0-9]{2}[:;][0-9]{2}$","description":desc})
}

fn fps() -> Value {
    json!({"type":"number","minimum":1,"maximum":240,"description":"Frame rate of an EDL, which does not say its own (default: the scene's). 23.976 and 29.97 are taken as the exact NTSC rates."})
}

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("editorial", n, d, s);
    let scene = || name("Scene with the edit (default: active).");
    let folder = || rel("Workspace folder to search for the media (default: all of it).");
    vec![
        t("edit_export", "Write the sequencer's edit as a timeline file for Premiere, DaVinci Resolve, Avid or another editor: .otio (every track, cuts, dissolves, fades, constant speeds, reverse, markers) or .edl (CMX 3600: one file per picture track, four sound tracks). Media is linked, with the timecode stored inside it, not copied. The file is read back and compared with the edit frame by frame; anything that did not fit is named.",
          obj(json!({"output":rel("Timeline file, .otio or .edl."),"scene":scene(),
                     "start_timecode":timecode("Timecode of the first frame (default 01:00:00:00)."),
                     "drop_frame":{"type":"boolean","description":"EDL at 29.97 or 59.94: drop-frame timecode (default true)."},
                     "links":{"type":"string","enum":["url","path","relative"],"description":"How media is named: file:// URL (default), plain path, or relative to the timeline file."},
                     "media_root":{"type":"string","minLength":1,"maxLength":240,"description":"Where the receiver keeps the workspace folder, e.g. D:/show, written in place of its path here."},
                     "reels":{"type":"string","enum":["file","short","ax"],"description":"EDL reel names: from the file name up to 32 characters (default), up to 8, or AX."},
                     "render_scenes":{"type":"boolean","description":"Render each 3D scene in the edit to a ProRes movie beside the file, because other editors cannot open scenes. Default false: they become empty clips."},
                     "handles":{"type":"integer","minimum":0,"maximum":1000,"description":"Extra frames rendered at both ends of a scene (default 12)."},
                     "engine":{"type":"string","enum":["eevee","cycles","workbench"],"description":"Render engine for those scenes (default: their own)."}}), &["output"]))
            .paths(&[PathArg { key: "output", exts: EDIT, output: true }]).timeout(7200),
        t("edit_import", "Open a timeline file from Premiere, DaVinci Resolve, Avid or another editor (.otio or CMX 3600 .edl) as a new scene with an editable cut, and switch to it. Media is found by path or by name inside the workspace only; what is missing keeps its place as a colored strip and is listed. An .edl brings its _V2, _V3 files along. The result is compared with the file frame by frame.",
          obj(json!({"path":rel("Timeline file, .otio or .edl."),"scene":name("Name for the new scene (default: the timeline's)."),"media_folder":folder(),
                     "start":{"type":"integer","minimum":0,"maximum":1000000,"description":"Blender frame of the timeline's first frame (default 1)."},"fps":fps(),
                     "start_timecode":timecode("EDL: the timecode that lands on that frame (default: the first event)."),
                     "allow_missing":{"type":"boolean","description":"False: change nothing if any media is missing (default true)."}}), &["path"]))
            .paths(&[PathArg { key: "path", exts: EDIT, output: false }]).timeout(1800),
        t("edit_info", "Look inside a timeline file (.otio or .edl) without importing it: frame rate, start timecode, tracks, clips with their media and speed, transitions, markers, and which media is missing from the workspace.",
          obj(json!({"path":rel("Timeline file."),"media_folder":folder(),"fps":fps(),"start_timecode":timecode("EDL: timecode of the first frame."),
                     "limit":{"type":"integer","minimum":1,"maximum":500,"description":"Most clips to list (default 60)."}}), &["path"]))
            .paths(&[PathArg { key: "path", exts: EDIT, output: false }]).read_only(),
        t("edit_check", "Compare a timeline file (.otio or .edl) with the sequencer's edit frame by frame: on every track, which media and which frame of it is seen, and every dissolve and fade. Says pass or fail and where they differ. Use it before sending a cut and to see what changed in a file that came back.",
          obj(json!({"path":rel("Timeline file."),"scene":scene(),"media_folder":folder(),"start_timecode":timecode("EDL: timecode of the first frame.")}), &["path"]))
            .paths(&[PathArg { key: "path", exts: EDIT, output: false }]).read_only().timeout(600),
        t("subtitles_import", "Read a subtitle file (.srt or .vtt) into text strips, one per subtitle, timed to the frame, on free channels above the edit. Whole-line italic, bold and top placement are kept.",
          obj(json!({"path":rel("Subtitle file."),"scene":scene(),
                     "start":{"type":"integer","minimum":0,"maximum":1048574,"description":"Frame that time zero lands on (default: the scene's first frame)."},
                     "offset_seconds":{"type":"number","minimum":-360000,"maximum":360000,"description":"Added to every time, e.g. -3600 for files that start at one hour."},
                     "channel":{"type":"integer","minimum":1,"maximum":128},"font_size":{"type":"number","minimum":1,"maximum":2000},
                     "background":{"type":"string","enum":["box","outline","none"],"description":"Default box."}}), &["path"]))
            .paths(&[PathArg { key: "path", exts: SUBS, output: false }]),
        t("subtitles_export", "Write text strips as a subtitle file, .srt or .vtt, timed to the frame. Lists subtitles that break common delivery limits: over 42 characters a line, over 2 lines, over 20 characters per second, or on screen under 0.83 s or over 7 s.",
          obj(json!({"output":rel("Subtitle file."),"scene":scene(),
                     "channels":{"type":"array","minItems":1,"maxItems":128,"items":{"type":"integer","minimum":1,"maximum":128},"description":"Only text on these channels (default: all text strips, titles too)."},
                     "start":{"type":"integer","minimum":0,"maximum":1048574,"description":"Frame that counts as time zero (default: the scene's first frame)."},
                     "offset_seconds":{"type":"number","minimum":0,"maximum":360000,"description":"Added to every time, e.g. 3600 for a programme that starts at one hour."}}), &["output"]))
            .paths(&[PathArg { key: "output", exts: SUBS, output: true }]),
    ]
}
