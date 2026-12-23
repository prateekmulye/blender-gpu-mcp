//! Fluids toolset: liquids, gases, and what light does on and in them.

use serde_json::{json, Value};

use crate::tools::{name, obj, unit, vec3, Tool};

fn num(lo: f64, hi: f64, desc: &str) -> Value {
    json!({"type":"number","minimum":lo,"maximum":hi,"description":desc})
}
fn int(lo: i64, hi: i64, desc: &str) -> Value {
    json!({"type":"integer","minimum":lo,"maximum":hi,"description":desc})
}
fn flag(desc: &str) -> Value {
    json!({"type":"boolean","description":desc})
}
fn rgb(desc: &str) -> Value {
    json!({"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":1},"description":desc})
}
fn names(desc: &str) -> Value {
    json!({"type":"array","minItems":1,"maxItems":64,"items":name(desc)})
}
/// Like names. An empty list takes out what an earlier call listed.
fn some_names(desc: &str) -> Value {
    json!({"type":"array","maxItems":64,"items":name(desc)})
}
fn frames(desc: &str) -> Value {
    json!({"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":0,"maximum":1048574},"description":desc})
}
fn size(n: usize, desc: &str) -> Value {
    json!({"type":"array","minItems":n,"maxItems":n,"items":{"type":"number","minimum":0.001,"maximum":10000},"description":desc})
}

pub fn tools() -> Vec<Tool> {
    let f = |n, about, s| Tool::new("fluids", n, about, s);
    vec![
        f("optic_material", "Give objects a real substance that reflects and bends light by its measured numbers: water, ice, glass, crystal, diamond, oil, alcohol, or mirror metals (gold, silver, copper, aluminium, iron, chrome, mercury), and milk. Depth colors clear ones: a glass of water is clear, a pool is blue. Closed meshes only for the clear ones.",
          obj(json!({"objects":names("Mesh object."),
                     "substance":{"type":"string","enum":["water","sea_water","ice","glass","crystal","diamond","oil","alcohol","milk","gold","silver","copper","aluminium","iron","chrome","mercury"]},
                     "roughness":unit("0 is polished (default). Frosted glass 0.3, brushed metal 0.25."),
                     "tint":rgb("Clear ones: the color white light has after tint_depth. Replaces the substance's own color."),
                     "tint_depth":num(0.0001, 10000.0, "Meters of travel that give the tint (default 0.1)."),
                     "dispersion":flag("Split white light into colors, as in a prism. Needs more samples."),
                     "film_nm":num(0.0, 5000.0, "Thin film on top in nanometers: 100 to 800 gives soap and petrol colors."),
                     "material":name("Material name (default: the substance).")}), &["objects","substance"])),
        f("wet_surface", "Make existing materials wet: a water film that mirrors, and the darker color that wet stone, soil and cloth really get. puddles covers that share of the upward faces with flat standing water. Can dry out or get wet over time. remove brings the dry materials back.",
          obj(json!({"objects":names("Object with Principled materials."),"wetness":unit("0 dry, 1 soaked (default 1)."),
                     "wetness_end":unit("Wetness on the last of frames, to dry out or get wet."),
                     "puddles":unit("Share of upward faces under standing water (default 0)."),"puddles_end":unit("Same, on the last of frames."),
                     "puddle_size":num(0.001, 1000.0, "Rough size of a puddle in meters (default 1)."),
                     "porosity":unit("How far the color darkens: 1 for soil, concrete, cloth; 0 for plastic, paint, glazed tile (default 1)."),
                     "frames":frames("[start, end] for the _end values."),"seed":int(0, 100_000, "Another puddle layout."),
                     "remove":flag("Bring the dry materials back.")}), &["objects"])),
        f("caustics", "Focus light through water and glass onto what is behind them: the bright net on a pool floor, the spot behind a wine glass. fast solves the path through smooth clear objects (few samples; not for sun lights or mirrors). full also does light bounced off mirrors, and needs many samples. Cycles only.",
          obj(json!({"through":names("Clear or mirror object that bends the light."),"onto":names("Object the light lands on."),
                     "lights":names("Light to use (default: all; fast leaves suns out)."),
                     "method":{"type":"string","enum":["fast","full"]},"remove":flag("Switch it off for these objects.")}), &["through","onto"])),
        f("fog", "Fill a box with fog, mist or haze given as the distance you can see, the way weather reports give it. Can hug the ground, be patchy and drift with the wind. Light beams show in it.",
          obj(json!({"name":name("Fog object name (default Fog). An existing fog of this name is changed; what you leave out stays."),
                     "visibility_m":num(0.05, 100_000.0, "Needed for new fog. Distance at which a dark object fades to 2% contrast: dense fog 50, mist 1000, haze 5000. Steam in a room 3."),
                     "size":size(3, "Box size (default 40, 40, 6)."),"location":vec3("Center of the box's bottom face."),
                     "ground_layer_m":num(0.0, 10000.0, "Fog thins by 63% for each this much height. 0 is even fog (default). visibility_m then holds at the bottom."),
                     "patchy":unit("0 even, 1 loose wisps (default 0). The average stays the same."),"patch_size":num(0.001, 10000.0, "Meters (default 4)."),
                     "wind":vec3("Drift in meters per second."),"color":rgb("Share of light scattered on, per color. Fog 1,1,1 (default); smoke about 0.4."),
                     "forward":num(-0.95, 0.95, "How much light goes on forward: fog 0.8 (default), smoke 0.3."),
                     "seed":int(0, 100_000, "Another pattern.")}), &[])),
        f("water_surface", "A pool, pond or tank of water that reacts to what moves in it: bodies push out waves and wakes, waves bounce off the walls, the level rises by what is put in, and floating things bob. Animate the objects first, then run this. Repeats exactly. It is one unbroken surface: no pouring, no drops, no breaking waves.",
          obj(json!({"name":name("Water object name (default Water). An existing one is rebuilt; what you leave out stays."),"size":size(2, "Length and width in meters."),
                     "depth":num(0.01, 1000.0, "Meters (default 1)."),"location":vec3("Center of the still surface."),
                     "resolution":int(16, 384, "Cells along the longer side (default 160)."),"frames":frames("[start, end], at most 2000."),
                     "bodies":some_names("Animated object that stirs the water; characters work too."),
                     "floats":{"type":"array","maxItems":16,"description":"Objects that fall in, bob and tilt by themselves. They get keys.","items":{"type":"object","additionalProperties":false,"required":["object","density"],"properties":{"object":name("Closed mesh."),"density":num(1.0, 990.0, "kg per cubic meter: wood 600, cork 200, ice 917.")}}},
                     "edges":{"type":"string","enum":["walls","open"],"description":"walls send waves back (default); open lets them leave, for a cut-out of a lake."},
                     "calm":num(0.0, 20.0, "Extra fading of waves per second (default 0.15)."),
                     "wind_wave_height":num(0.0, 100.0, "Significant height of wind waves in meters (default 0)."),"wind_wave_length":num(0.01, 1000.0, "Meters (default 1)."),
                     "wind_deg":num(-360.0, 360.0, "Direction the wind waves travel, from +x toward +y."),"seed":int(0, 100_000, "Another wind pattern."),
                     "store":{"type":"string","enum":["cache","keys"],"description":"cache (default): a file in the workspace's hidden cache folder. keys: shape keys inside the .blend, for GLB export; keep it small."},
                     "remove":flag("Delete the water, its cache and the floats' keys.")}), &[]))
            .timeout(1800),
        f("liquid_sim", "Simulate liquid that pours, splashes, fills cups and runs around things: water, milk, oil, honey, mercury, with white spray, foam and bubbles if you like. Start it as a stream (pours), as objects that turn to liquid (fill), or both. Moving solids and animated characters push it. No liquid is made or lost: the reply lists liters put in, in the box, and shown. Repeats exactly. For calm pools use water_surface, which is far quicker.",
          obj(json!({"name":name("Liquid object name (default Liquid). An existing one is rebuilt; what you leave out stays."),"size":size(3, "Size of the box it happens in, meters (default 2, 2, 2). Keep it tight: detail is longest side / resolution."),
                     "location":vec3("Center of the box's bottom face."),"resolution":int(16, 256, "Cells along the longest side (default 48). 32 to try, 64 to 96 for finals."),
                     "frames":frames("[start, end]."),"liquid":{"type":"string","enum":["water","sea_water","alcohol","milk","oil","mercury","honey"]},
                     "viscosity":num(0.0, 10000.0, "Pascal seconds, in place of the liquid's own: water 0.001, oil 0.08, honey 10, ketchup 50."),
                     "fill":some_names("Closed mesh that is liquid at the start. It is hidden in renders."),
                     "pours":{"type":"array","maxItems":16,"description":"Streams.","items":{"type":"object","additionalProperties":false,"required":["at"],"properties":{
                         "at":vec3("Where the stream starts, inside the box."),"direction":vec3("Default straight down."),"radius":num(0.001, 100.0, "Meters (default 0.05). At least one cell."),
                         "speed":num(0.05, 50.0, "Meters per second (default 1)."),"frames":frames("When it runs (default all along).")}}},
                     "solids":some_names("Mesh the liquid cannot enter: cup, floor, rock, character. Cups may be thin."),
                     "walls":{"type":"string","enum":["closed","open"],"description":"closed keeps liquid in the box (default); open lets it run off the sides."},
                     "foam":num(0.0, 1.0, "White water: spray that flies, foam that floats, bubbles that rise, born where the liquid crashes (default 0, off; 0.5 is natural)."),
                     "foam_seconds":num(0.1, 60.0, "How long foam lasts (default 1.5; sea water longer)."),
                     "remove":flag("Delete the liquid and its cache.")}), &[]))
            .timeout(3600),
        f("gas_sim", "Simulate smoke, steam, fire or an explosion that rises, swirls, drifts with the wind and flows around solids, with a lit volume material. Give a point (at) or meshes that give it off (sources). Needs the Blender app, not the bpy module. Repeats exactly on one machine.",
          obj(json!({"name":name("Gas object name (default Gas). An existing one is rebuilt; what you leave out stays."),"kind":{"type":"string","enum":["smoke","steam","fire","explosion"]},
                     "at":vec3("Center of a round source."),"radius":num(0.001, 100.0, "Of the round source, meters (default 0.15)."),"sources":names("Mesh that gives it off, in place of at."),
                     "size":size(3, "Box it happens in, meters (default 2, 2, 4). Gas is cut off at its sides."),"location":vec3("Center of the box's bottom face."),
                     "resolution":int(16, 256, "Cells along the longest side (default 96)."),"frames":frames("[start, end]."),
                     "emit_frames":frames("When the source gives off gas (default all along; explosion the first 6 frames)."),
                     "heat":num(-5.0, 10.0, "Hotter rises faster; below 0 sinks, like dry ice (smoke 1, steam and fire 1.5, explosion 4)."),
                     "thickness":num(0.01, 100.0, "How dense it looks (default 1)."),"color":rgb("Share of light it scatters on: white steam 0.99, black soot 0.1."),
                     "fade_seconds":num(0.0, 600.0, "Gas thins out over this time. 0 never."),"swirl":num(0.0, 4.0, "Extra small eddies (default 0.15)."),
                     "wind":vec3("Meters per second (default: the scene's wind)."),"solids":some_names("Mesh the gas flows around."),
                     "detail":flag("Finer wisps at twice the resolution. Slower."),"remove":flag("Delete the gas and its cache.")}), &[]))
            .timeout(3600),
        f("fluids_info", "Read what fluids made: waters with level, steepness and volume, liquid and gas simulations with their measurements, fogs with visibility, wet objects, caustic objects and lights.", obj(json!({}), &[])).read_only(),
    ]
}
