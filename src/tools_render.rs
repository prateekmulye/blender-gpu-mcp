//! Render toolset: animation to video or image sequences, render passes to
//! multilayer EXR, camera lens and depth of field, light rigs, sky / gradient /
//! HDRI worlds, scene render settings and compositor effect chains.

use serde_json::{json, Value};

use crate::tools::{isolated, name, obj, rel, PathArg, Tool};

fn engine() -> Value {
    json!({"engine":{"type":"string","enum":["cycles","eevee","workbench"]},"device":{"type":"string","enum":["auto","gpu","cpu"]},
           "samples":{"type":"integer","minimum":1,"maximum":4096},"width":{"type":"integer","minimum":16,"maximum":4096},
           "height":{"type":"integer","minimum":16,"maximum":4096},"isolated":isolated()})
}

fn with_engine(mut props: Value) -> Value {
    if let (Some(p), Value::Object(e)) = (props.as_object_mut(), engine()) {
        p.extend(e);
    }
    props
}

fn col(desc: &str) -> Value {
    json!({"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":100},"description":desc})
}

fn effect() -> Value {
    json!({"type":"object","required":["effect"],"description":"One compositor effect, applied in order. glare (type bloom/streaks/fog_glow/ghosts/simple_star/sun_beams, threshold, strength 0-1, size 0-1), exposure (value stops), contrast (brightness, contrast), hue_sat (hue 0-1, saturation 0-2, value 0-2), color_balance (lift/gamma/gain as RGB 0-2), vignette (strength 0-1, size, softness 0-1), lens (distortion, dispersion), blur (size px), sharpen (amount 0-1), denoise, tint (color RGB, amount 0-1), mask (mask name, invert: cut out with a mask), keying (color: green/blue screen key), over_clip (clip: put the render over footage), cutout (cutout name, invert: keep only a subject cut out with cutout_load), in_front (cutout name: put the filmed subject back over the picture so far; use it after over_clip to place the render behind them). Unknown keys are refused.",
           "properties":{"effect":{"type":"string","enum":["glare","exposure","contrast","hue_sat","color_balance","vignette","lens","blur","sharpen","denoise","tint","mask","keying","over_clip","cutout","in_front"]}}})
}

pub fn tools() -> Vec<Tool> {
    let r = |n, d, s| Tool::new("render", n, d, s);
    vec![
        crate::desk::definition(),
        r("render_animation", "Render the timeline to a video (.mp4/.mkv H.264, .webm VP9, .mov ProRes) or to an image sequence (frames = path prefix, format png/jpeg/exr/webp). Video requires step=1. Larger steps sample image sequences only. For sequences, written counts images saved by this call, including separate views, and files lists the first 20 paths. A sequence that was interrupted continues when the same call is made again: kept counts the images that were already finished. Start, end, step and nominal integer fps override the scene for this render only. Video reports fps and the scene divisor fps_base. The configured rate is fps / fps_base. Engine also applies to the shot scenes of an animatic. GPU when available.",
          obj(with_engine(json!({"video":rel("Video path (.mp4, .mkv, .webm, .mov)."),"frames":rel("Image sequence path prefix, e.g. renders/walk_ (frame numbers are added)."),"reuse":{"type":"boolean","description":"Sequences: take over the frames of earlier reuse renders in which nothing the renderer sees has changed, and render the rest. One of them is rendered again and compared. The reply says which, or why none."},
                     "format":{"type":"string","enum":["png","jpeg","exr","webp"]},"start":{"type":"integer","minimum":0},"end":{"type":"integer","minimum":0},
                     "step":{"type":"integer","minimum":1,"maximum":100},"fps":{"type":"integer","minimum":1,"maximum":240},
                     "quality":{"type":"string","enum":["LOSSLESS","PERC_LOSSLESS","HIGH","MEDIUM","LOW","VERYLOW","LOWEST"]}})), &[]))
            .paths(&[PathArg { key: "video", exts: &[".mp4", ".mkv", ".webm", ".mov"], output: true },
                     PathArg { key: "frames", exts: &[], output: true }]).timeout(7200),
        r("draft_check", "How much worse is a draft than the finished picture, and how much time does it save? Renders up to 6 draft settings and a clean Cycles reference of the same frames, and compares them in linear light on 32-bit pictures. Reports error in percent of the picture's own strength, the worst place, change in brightness, flicker between neighboring frames, seconds per frame, and the noise the reference itself has. With limits it says which drafts keep them and which is cheapest. Leaves the scene as it was.",
          obj(json!({"drafts":{"type":"array","minItems":1,"maxItems":6,"items":obj(json!({"samples":{"type":"integer","minimum":1,"maximum":4096},"denoise":{"type":"boolean"},
                         "scale":{"type":"number","minimum":0.1,"maximum":1,"description":"0.5 renders half the width and height, and is compared stretched to full size with straight lines between pixels (bilinear)."},"engine":{"type":"string","enum":["cycles","eevee"]}}), &[])},
                     "frames":{"type":"array","minItems":1,"maxItems":8,"items":{"type":"integer","minimum":0,"maximum":1048574},"description":"Default: the current frame. Two neighbors also measure flicker."},
                     "reference_samples":{"type":"integer","minimum":2,"maximum":8192,"description":"Default 512, and at least 4 times the best draft."},
                     "width":{"type":"integer","minimum":16,"maximum":4096},"height":{"type":"integer","minimum":16,"maximum":4096},"device":{"type":"string","enum":["auto","gpu","cpu"]},
                     "max_error_percent":{"type":"number","minimum":0.0001,"maximum":1000000},"max_seconds":{"type":"number","minimum":0.0001,"maximum":1000000,"description":"Per frame."},
                     "shot_frames":{"type":"integer","minimum":1,"maximum":1000000,"description":"Frames in the shot: also gives the minutes for all of it."},
                     "output":rel("Folder for report.json and the EXR pictures. Without it only the numbers come back.")}), &["drafts"]))
            .paths(&[PathArg { key: "output", exts: &[], output: true }]).timeout(7200),
        r("render_passes", "Render one frame with extra passes (depth, mist, normal, position, vector, UV, AO, emission, shadow, light components, object/material index, cryptomatte) into a multilayer EXR for compositing or game masks. Returns the channel list.",
          obj(with_engine(json!({"output":rel("Multilayer .exr path."),
                     "passes":{"type":"array","minItems":1,"maxItems":20,"uniqueItems":true,"items":{"type":"string","enum":["z","mist","normal","position","vector","uv","ao","emit","environment","shadow","object_index","material_index","diffuse_direct","diffuse_indirect","diffuse_color","glossy_direct","glossy_indirect","glossy_color","cryptomatte_object","cryptomatte_material"]}},
                     "mist_depth":{"type":"number","minimum":0.01,"maximum":100000},"full_float":{"type":"boolean","description":"32-bit float instead of half."}})), &["output","passes"]))
            .paths(&[PathArg { key: "output", exts: &[".exr"], output: true }]).timeout(1800),
        r("camera_lens", "Set the camera lens: perspective/orthographic/panoramic, focal length, sensor, ortho scale, clipping, lens shift and depth of field (focus on an object or a distance, f-stop). All values are checked before any is applied.",
          obj(json!({"camera":name("Camera object (default: the scene camera)."),"type":{"type":"string","enum":["perspective","orthographic","panoramic"]},
                     "lens_mm":{"type":"number","minimum":1,"maximum":5000},"sensor_mm":{"type":"number","minimum":1,"maximum":100},
                     "ortho_scale":{"type":"number","minimum":0.001,"maximum":100000},
                     "clip":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":0.00001,"maximum":10000000},"description":"[start, end] in meters."},
                     "shift":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":-10,"maximum":10},"description":"[x, y] lens shift."},
                     "dof":{"description":"false turns depth of field off. An object enables it with optional focus_object or distance (default 10) and fstop (default 2.8).",
                            "anyOf":[{"type":"boolean","enum":[false]},obj(json!({"focus_object":name("Object to keep sharp."),"distance":{"type":"number","minimum":0,"maximum":100000},"fstop":{"type":"number","minimum":0.1,"maximum":128}}), &[])]}}), &[])),
        r("light_rig", "Light a subject with a preset rig aimed at it: three_point (key, fill, rim), studio (soft top + sides + back), rim (two back lights), outdoor (sun). A new rig replaces the previous one. Power scales with subject size; kelvin sets the colour.",
          obj(json!({"preset":{"type":"string","enum":["three_point","studio","rim","outdoor"]},"target":name("Object to light (default: scene centre)."),
                     "distance":{"type":"number","minimum":0.01,"maximum":10000},"power":{"type":"number","minimum":0,"maximum":1000,"description":"Multiplier on the rig's energy (1 = default)."},
                     "kelvin":{"type":"number","minimum":1000,"maximum":40000}}), &[])),
        r("world_sky", "Set the world background and ambient light: physical sky (sun elevation, altitude, air/dust/ozone), a two-colour gradient, an HDRI image from the workspace, or a flat colour. Strength and rotation for all.",
          obj(json!({"kind":{"type":"string","enum":["sky","gradient","hdri","color"]},"strength":{"type":"number","minimum":0,"maximum":1000,"description":"Background strength. Default 0.15 for sky (physical units, bright), 1 otherwise."},
                     "rotation_deg":{"type":"number","minimum":-3600,"maximum":3600},"sun_elevation_deg":{"type":"number","minimum":-10,"maximum":90},
                     "altitude_m":{"type":"number","minimum":0,"maximum":60000},"air":{"type":"number","minimum":0,"maximum":10},
                     "dust":{"type":"number","minimum":0,"maximum":10},"ozone":{"type":"number","minimum":0,"maximum":10},
                     "top":col("Gradient sky colour."),"bottom":col("Gradient horizon colour."),"color":col("Flat colour."),
                     "image":rel("HDRI (.hdr or .exr) inside the workspace.")}), &[]))
            .paths(&[PathArg { key: "image", exts: &[".hdr", ".exr"], output: false }]),
        r("render_settings", "Scene-wide render settings in one call: fps, frame range, motion blur (true or shutter 0.01-2), exposure, gamma, contrast look (AgX or Filmic: very_low..very_high, punchy, greyscale), simplify (true or max subdivision), Cycles bounces and caustics, persistent data for faster animation renders.",
          obj(json!({"fps":{"type":"integer","minimum":1,"maximum":240},
                     "frame_range":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":0,"maximum":1048574}},
                     "motion_blur":{"anyOf":[{"type":"boolean"},{"type":"number","minimum":0.01,"maximum":2}]},
                     "exposure":{"type":"number","minimum":-10,"maximum":10},"gamma":{"type":"number","minimum":0.1,"maximum":5},
                     "contrast":{"type":"string","enum":["none","very_low","low","medium_low","base","medium_high","high","very_high","punchy","greyscale"]},
                     "simplify":{"anyOf":[{"type":"boolean"},{"type":"integer","minimum":0,"maximum":6}]},
                     "bounces":{"type":"integer","minimum":0,"maximum":1024},"caustics":{"type":"boolean"},"persistent_data":{"type":"boolean"}}), &[])),
        r("compositor", "Build a compositor effect chain on the render (applied to render, render_animation and render_sprites): glare/bloom, exposure, contrast, hue/saturation, colour balance, vignette, lens distortion and dispersion, blur, sharpen, denoise, tint, mask cut-outs, green-screen keying, render over footage. Start from the render or from a movie clip; view layers are put together by depth, so call this after view_layers. The whole chain is checked first and replaces the previous one; an empty list turns it off.",
          obj(json!({"effects":{"type":"array","maxItems":32,"items":effect()},
                     "source":{"description":"\"render\" (default) or {\"clip\": name} to start from footage.","anyOf":[{"type":"string","enum":["render"]},obj(json!({"clip":name("Movie clip.")}), &["clip"])]},
                     "live":{"type":"boolean","description":"Show the effects in Blender's 3D views while you work, not only in renders."}}), &["effects"])),
    ]
}
