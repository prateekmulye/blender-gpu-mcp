//! Video toolset: the Video Editing and Storyboarding workspaces. Scenes,
//! sequencer strips, trims, splits, fades, transforms, colour modifiers,
//! transitions, timeline markers, storyboards and animatics. Export with
//! render_animation (audio is muxed in).

use serde_json::{json, Value};

use crate::tools::{name, obj, rel, vec3, PathArg, Tool};

fn shot() -> Value {
    json!({"type":"object","required":["name"],"description":"One shot: a camera at location aimed at target with a lens, held for length frames, with an optional caption for the animatic.",
           "properties":{"name":name("Shot name (also the marker)."),"length":{"type":"integer","minimum":1,"maximum":100000},
                         "location":vec3("Camera location."),"target":vec3("Point to look at."),"lens_mm":{"type":"number","minimum":1,"maximum":5000},
                         "caption":{"type":"string","maxLength":500}}})
}

pub fn tools() -> Vec<Tool> {
    let v = |n, d, s| Tool::new("video", n, d, s);
    let pair = |lo: i64, desc: &str| json!({"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":lo},"description":desc});
    vec![
        v("scene_use", "Switch the active scene (or create one with the current size and fps): edit an animatic or a cut in its own scene, then come back.",
          obj(json!({"name":name("Scene name."),"create":{"type":"boolean"}}), &["name"])),
        v("picture_scopes", "Read a picture the way a colourist does: black point, white point, clipped and crushed shares, red, green and blue balance, saturation, hue and colour cast as numbers with plain advice, and with output a sheet with the waveform, RGB parade, histogram and vectorscope with the skin line. Measure a render, change the grade, measure again.",
          obj(json!({"picture":rel("Picture in the workspace (png, jpg, webp, tiff)."),"output":rel("PNG for the drawn scopes."),
                     "region":{"type":"array","minItems":4,"maxItems":4,"items":{"type":"number","minimum":0,"maximum":1},"description":"Only this part: [left, top, right, bottom] as shares of the picture."}}), &["picture"]))
            .paths(&[PathArg { key: "picture", exts: &[".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"], output: false }, PathArg { key: "output", exts: &[".png"], output: true }]),
        v("strip_add", "Add a sequencer strip: movie (its audio comes along), image or image sequence, sound, another scene seen through a chosen camera, colour, text (size, position, alignment, outline, shadow, box), adjustment layer, movie clip, mask, meta strip (a group) or an effect on other strips (glow, blur, speed, mixes, compositor, multicam). The scene's frame range grows to fit unless fit_scene is false.",
          obj(json!({"kind":{"type":"string","enum":["movie","image","sound","scene","color","text","adjustment","clip","mask","meta","glow","blur","speed","alpha_over","alpha_under","add","subtract","multiply","color_mix","compositor","multicam"]},"name":name("Strip name."),
                     "inputs":{"type":"array","maxItems":64,"items":name("Strip."),"description":"Strips an effect works on (glow, blur and speed take one; mixes take two), or the strips a meta strip groups."},
                     "channel":{"type":"integer","minimum":1,"maximum":128},"start":{"type":"integer","minimum":0},"length":{"type":"integer","minimum":1},
                     "path":rel("Movie, image (first of a sequence) or sound file in the workspace."),"sequence":{"type":"boolean","description":"Image: load every numbered frame."},
                     "with_sound":{"type":"boolean"},"volume":{"type":"number","minimum":0,"maximum":100},
                     "scene":name("Scene to show."),"camera":name("Camera to view it through."),"scene_frames":pair(0, "[first, last] frames of that scene."),
                     "clip":name("Movie clip."),"mask":name("Mask."),"color":{"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":1}},
                     "text":{"type":"string","minLength":1,"maxLength":2000},"font_size":{"type":"number","minimum":1,"maximum":2000},
                     "location":pair(-1, "[x, y], 0-1 across the frame."),"align":{"type":"string","enum":["left","center","right"]},
                     "text_color":{"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":1}},
                     "wrap_width":{"type":"number","minimum":0,"maximum":1},"outline":{"type":"boolean"},"shadow":{"type":"boolean"},"box":{"type":"boolean"},"bold":{"type":"boolean"},
                     "fit_scene":{"type":"boolean"}}), &["kind","name"]))
            .paths(&[PathArg { key: "path", exts: &[".mp4", ".mov", ".mkv", ".webm", ".avi", ".png", ".jpg", ".jpeg", ".exr", ".webp", ".tif", ".tiff", ".wav", ".mp3", ".ogg", ".flac", ".aac", ".m4a"], output: false }]),
        v("strip_edit", "Change a strip: move (start, channel), trim to [first, frame after last], mute, opacity, blend mode, volume, pan, reverse, saturation, transform (offset px, scale, rotation), fade in/out (frames), colour modifiers (bright_contrast, color_balance, white_balance, tonemap, hue_correct, curves, mask, compositor) and sound modifiers (sound_equalizer, pitch, echo); remove deletes it.",
          obj(json!({"name":name("Strip name."),"start":{"type":"integer","minimum":0},"channel":{"type":"integer","minimum":1,"maximum":128},
                     "trim":pair(0, "[first frame, frame after the last]."),"mute":{"type":"boolean"},"opacity":{"type":"number","minimum":0,"maximum":1},
                     "blend":{"type":"string","enum":["replace","alpha_over","alpha_under","add","subtract","multiply","screen","overlay","darken","lighten","difference","cross"]},
                     "volume":{"type":"number","minimum":0,"maximum":100},"pan":{"type":"number","minimum":-2,"maximum":2},"reverse":{"type":"boolean"},
                     "saturation":{"type":"number","minimum":0,"maximum":20},"multiply":{"type":"number","minimum":0,"maximum":20},
                     "transform":{"type":"object","properties":{"offset":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number"}},
                                  "scale":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":0,"maximum":100}},"rotation_deg":{"type":"number"}}},
                     "fade_in":{"type":"integer","minimum":0,"maximum":100000},"fade_out":{"type":"integer","minimum":0,"maximum":100000},
                     "modifiers":{"type":"array","maxItems":16,"description":"Replaces the strip's list. bright_contrast (bright, contrast -100 to 100), color_balance (lift, gamma, gain as RGB 0-2, multiply), white_balance (white: the RGB that should be white), curves (all, red, green, blue: points [in, out] from 0 to 1), hue_correct (hue, saturation, value: points [hue 0-1, amount], 0.5 changes nothing), tonemap (key, gamma). Each takes mask: a mask name, to change only that part of the picture. pitch (semitones, cents), echo (delay, feedback, mix).","items":{"type":"object","required":["type"],"properties":{"type":{"type":"string","enum":["bright_contrast","color_balance","white_balance","tonemap","hue_correct","curves","mask","compositor","sound_equalizer","pitch","echo"]}}}},
                     "remove":{"type":"boolean"},"fit_scene":{"type":"boolean"}}), &["name"])),
        v("strip_split", "Cut a strip in two at a frame (soft keeps the hidden content for re-trimming, hard drops it).",
          obj(json!({"name":name("Strip name."),"frame":{"type":"integer","minimum":0},"method":{"type":"string","enum":["soft","hard"]}}), &["name","frame"])),
        v("transition", "A cross dissolve, gamma cross or wipe between two strips; moves the second strip to overlap by length frames unless make_overlap is false.",
          obj(json!({"from":name("Outgoing strip."),"to":name("Incoming strip."),"kind":{"type":"string","enum":["cross","gamma_cross","wipe"]},
                     "length":{"type":"integer","minimum":1,"maximum":10000},"wipe_type":{"type":"string","enum":["single","double","iris","clock"]},
                     "make_overlap":{"type":"boolean"},"name":name("Transition name."),"fit_scene":{"type":"boolean"}}), &["from","to"])),
        v("vse_info", "The edit at a glance: strips by time (type, channel, frames, source, scene and camera, text) and timeline markers.",
          obj(json!({"scene":name("Scene (default: active).")}), &[])).read_only(),
        v("markers", "Add, remove or clear timeline markers; a marker with a camera switches to that camera from its frame on (shot cuts in one scene).",
          obj(json!({"add":{"type":"array","maxItems":512,"items":{"type":"object","required":["name","frame"],"properties":{"name":name("Marker."),"frame":{"type":"integer","minimum":0},"camera":name("Camera to cut to.")}}},
                     "remove":{"type":"array","maxItems":512,"items":name("Marker.")},"clear":{"type":"boolean"}}), &[])),
        v("storyboard", "Block out a sequence in one call: a camera per shot (location, target, lens, length) bound to markers so the scene cuts between them, and optionally an animatic scene with each shot as a strip, captions and crossfades, ready for render_animation after scene_use.",
          obj(json!({"shots":{"type":"array","minItems":1,"maxItems":200,"items":shot()},"start":{"type":"integer","minimum":0},
                     "animatic":name("Animatic scene name (made or rebuilt)."),"crossfade":{"type":"integer","minimum":0,"maximum":1000}}), &["shots"])),
    ]
}
