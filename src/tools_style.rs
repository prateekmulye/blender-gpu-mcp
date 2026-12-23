//! Style toolset: a look as a saved, editable recipe that repeats exactly, a
//! ruler for how close pictures are in look, and a loop that moves the recipe
//! toward reference pictures. The server never calls a model or the network.

use serde_json::{json, Value};

use crate::tools::{name, obj, rel, Tool};

const LOOKS: &[&str] = &[
    "photoreal",
    "cel",
    "comic",
    "painterly",
    "watercolor",
    "clay",
    "technical",
    "ink",
    "noir",
];

fn recipe(desc: &str) -> Value {
    name(desc)
}

fn look(desc: &str) -> Value {
    json!({"type":"string","enum":LOOKS,"description":desc})
}

fn pictures(desc: &str) -> Value {
    json!({"type":"array","minItems":1,"maxItems":12,"items":rel("Picture (.png, .jpg, .webp, .tif)."),"description":desc})
}

fn set() -> Value {
    json!({"type":"object","description":"Exact settings, e.g. {\"line.width\":6,\"cel.steps\":2,\"background.top\":[0.9,0.5,0.4]}. style_info with a section lists them with ranges. Unknown names are refused.",
           "additionalProperties":{"anyOf":[{"type":"number"},{"type":"boolean"},{"type":"string","maxLength":20},{"type":"array","maxItems":8}]}})
}

fn whole(lo: i64, hi: i64, desc: &str) -> Value {
    json!({"type":"integer","minimum":lo,"maximum":hi,"description":desc})
}

pub fn tools() -> Vec<Tool> {
    let s = |n, d, sc| Tool::new("style", n, d, sc);
    vec![
        s("style_recipe", "Write or edit a style recipe (styles/<name>/recipe.json): lighting, background, materials, flat shading, lines, brush, paper, print dots, colour grade, lens, camera and motion timing. Start from a look, add plain words, then exact settings, in that order; what you leave out keeps its value. references: pictures of the look; background, tones and palette are read from the first one. Every change is a new revision and restore brings one back.",
          obj(json!({"name":recipe("Recipe name."),"look":look("Look to start from. Resets the other settings."),
                     "words":{"type":"array","maxItems":12,"items":{"type":"string","maxLength":24},"description":"Nudges, in order: warm cool bright dark high_contrast low_contrast faded saturated muted pastel monochrome teal_orange soft_light hard_light side_lit back_lit low_sun flat outlined no_lines thick_lines thin_lines sketchy brushy textured dotted hatched grainy dreamy crisp vignette matte glossy waxy handmade telephoto wide_angle shallow_focus stop_motion smooth_motion boiling."},
                     "set":set(),"references":pictures("Pictures of the look you want."),"from":recipe("Copy this recipe first."),
                     "seed":whole(0, 1_000_000, "Decides noise, paper, dents and grain. Same recipe and seed, same picture (default 1)."),
                     "restore":whole(1, 9999, "Bring back this revision. Give only name with it.")}), &["name"])),
        s("style_apply", "Put a recipe on the scene: lights, world, restyled copies of the materials, lines, brush, grade, camera and held poses. The originals are kept and clear brings the scene back exactly. Applying twice equals applying once. Works on any mesh. Then render or render_animation as usual, without look.",
          obj(json!({"recipe":recipe("Recipe to apply."),"clear":{"type":"boolean","description":"Take the style off instead."},
                     "subject":name("Object that keeps its size and focus when the recipe sets a lens (default the one nearest the picture's centre).")}), &[])),
        s("style_measure", "How close is a look? Compares pictures, or the scene as it renders now, with references or a recipe's references, whatever they show. Returns closeness (100 same look, 50 as different as two unrelated looks) in total and for tone, colour, lines, detail, shading, strokes and balance, plus sentences saying what to change, so a model that cannot see can work. Without references it describes the pictures: words, palette, tones. sequence also reads how many frames each pose is held.",
          obj(json!({"images":pictures("Pictures to measure (default: render the scene)."),
                     "sequence":rel("Folder of frames in name order, 2 to 480."),
                     "references":pictures("Pictures to compare with."),"recipe":recipe("Compare with this recipe's references.")}), &[])).timeout(1800),
        s("style_match", "Move a recipe toward reference pictures by itself: renders the scene small, measures, adjusts, and stops at the target, at max_renders, or when no setting helps. No randomness: same scene, references and settings give the same steps. Tries every look first unless you name one. Saves the recipe, leaves it on the scene, logs every step under styles/<recipe>/match/ and says where it falls short. About 2 s per render on a 4-core CPU.",
          obj(json!({"recipe":recipe("Recipe to make or improve."),"references":pictures("Pictures of the look (default the recipe's own)."),
                     "look":look("Start from this look only."),
                     "adjust":{"type":"array","minItems":1,"maxItems":8,"uniqueItems":true,"items":{"type":"string","enum":["light","background","material","shading","line","brush","color","lens"]},"description":"What may change (default everything)."},
                     "set":set(),
                     "target":{"type":"number","minimum":1,"maximum":100,"description":"Stop at this closeness (default 80)."},
                     "max_renders":whole(3, 600, "Stop after this many small renders (default 160)."),
                     "samples":whole(1, 256, "Cycles samples (default 8, denoised)."),
                     "engine":{"type":"string","enum":["cycles","eevee"]},"device":{"type":"string","enum":["auto","gpu","cpu"],"description":"cpu repeats exactly; a GPU may differ in the last digit."},
                     "frame":whole(0, 1_048_574, "Frame to render (default the current one)."),
                     "seed":whole(0, 1_000_000, "Seed of the recipe."),"subject":name("Object that keeps its size and focus."),
                     "fresh":{"type":"boolean","description":"Run again even if the same run is on disk."}}), &["recipe"])).timeout(7200),
        s("style_replay", "Prove a match run repeats: renders logged steps again and compares every pixel with the first time. Says whether the scene itself is still the same. Leaves the run's best recipe on the scene.",
          obj(json!({"recipe":recipe("Recipe that was matched."),"run":name("Run id (default the recipe's latest)."),
                     "steps":{"anyOf":[{"type":"string","enum":["best","all"]},{"type":"array","minItems":1,"maxItems":600,"items":{"type":"integer","minimum":1,"maximum":600}}],"description":"Default best."},
                     "device":{"type":"string","enum":["auto","gpu","cpu"]}}), &["recipe"])).timeout(7200),
        s("style_brief", "Turn a recipe into what an image or video model needs: a prompt in fixed words, what to avoid, palette, seed, reference files with hashes, and the styled scene as a start frame. Nothing is generated or sent. Bring the result back and check it with style_measure.",
          obj(json!({"recipe":recipe("Recipe."),"subject_text":{"type":"string","maxLength":600,"description":"What the picture shows, put before the style words."},
                     "frame":{"type":"boolean","description":"Render the start frame (default true)."},
                     "width":whole(64, 4096, "Default 1024."),"height":whole(64, 4096, "Default 576."),"samples":whole(1, 1024, "Default 32."),
                     "device":{"type":"string","enum":["auto","gpu","cpu"]}}), &["recipe"])).timeout(1800),
        s("style_info", "List looks, words, saved recipes and what is measured; one section's settings with ranges; or one recipe's settings, references and match.",
          obj(json!({"recipe":recipe("Show this recipe."),"section":{"type":"string","enum":["light","background","material","cel","line","paint","texture","screen","grade","tones","lens","camera","motion"]}}), &[])).read_only(),
    ]
}
