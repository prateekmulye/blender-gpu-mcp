//! Worlds toolset: eroded terrain, landforms, roads, cities, ready-made
//! props, rule-based scatter with instancing, level of detail, and terrain
//! tiles and heightmaps for game engines. Everything follows from a seed.

use serde_json::{json, Value};

use crate::tools::{name, obj, rel, unit, vec3, PathArg, Tool};

fn num(min: f64, max: f64, desc: &str) -> Value {
    json!({"type":"number","minimum":min,"maximum":max,"description":desc})
}

fn int(min: i64, max: i64, desc: &str) -> Value {
    json!({"type":"integer","minimum":min,"maximum":max,"description":desc})
}

fn flag(desc: &str) -> Value {
    json!({"type":"boolean","description":desc})
}

fn pick(options: &[&str], desc: &str) -> Value {
    json!({"type":"string","enum":options,"description":desc})
}

fn pair(min: f64, max: f64, desc: &str) -> Value {
    json!({"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":min,"maximum":max},"description":desc})
}

fn points(min: usize, desc: &str) -> Value {
    json!({"type":"array","minItems":min,"maxItems":256,"items":pair(-10000.0, 10000.0, "x, y"),"description":desc})
}

fn seed() -> Value {
    int(
        0,
        1_000_000,
        "Same seed and arguments, same result (default 1).",
    )
}

/// Objects with a distance, for the avoid and near rules.
fn distances(desc: &str) -> Value {
    json!({"type":"array","maxItems":16,"description":desc,
           "items":obj(json!({"object":name("Object."),"distance":num(0.0, 5000.0, "Meters on the map (default 2).")}), &["object"])})
}

fn feature() -> Value {
    json!({"type":"object","additionalProperties":false,"required":["kind","points"],
        "description":"hill, crater and flatten sit at each point; ridge and river follow the points. River points run from source to mouth.",
        "properties":{"kind":pick(&["hill","ridge","flatten","river","crater"], "Landform."),
            "points":points(1, "[x, y] positions on the terrain."),
            "radius":num(0.1, 32000.0, "Size on the map, for all but river."),
            "height":num(-8000.0, 8000.0, "hill, ridge: how much to raise (negative digs)."),
            "depth":num(0.01, 4000.0, "river, crater."),"level":num(-8000.0, 8000.0, "flatten: height to level to (default the mean there)."),
            "blend":num(0.0, 16000.0, "flatten: width of the slope back to the old ground."),
            "width":num(0.1, 2000.0, "river."),"banks":num(0.0, 4000.0, "river: width of each bank."),
            "water":flag("river: add a water surface (default true).")}})
}

pub fn tools() -> Vec<Tool> {
    let w = |n, d, s| Tool::new("worlds", n, d, s);
    let land = || name("Terrain made by terrain_new.");
    vec![
        w("terrain_new", "Make a landscape: a square grid mesh shaped by noise, then carved by rivers, rain and rockslides, so valleys branch and drain. Carries masks (slope, flow, wear, sediment, road) as point attributes and a ground colour. Or start from a heightmap image.",
          obj(json!({"name":name("Object name."),
                     "preset":pick(&["mountains","hills","plains","dunes","badlands","canyon","mesa","island","volcano","craters","flat"], "Kind of land (default mountains)."),
                     "size":num(10.0, 16000.0, "Meters a side (default 2000)."),
                     "resolution":{"type":"integer","enum":[129,257,513,1025,2049],"description":"Vertices a side (default 513; 1025 takes about 30 s, 2049 minutes)."},
                     "seed":seed(),"height":num(0.0, 8000.0, "Meters from lowest to highest point (default from preset and size)."),
                     "feature_size":num(0.05, 64000.0, "Width in meters of the largest hills."),
                     "ridge":unit("Sharp crests instead of round tops."),"warp":unit("Bends shapes so they look less regular."),
                     "erosion":unit("0 none, 1 deeply carved (default from preset; 0 with a heightmap)."),
                     "terraces":int(0, 40, "Rock steps, for canyons."),"talus_deg":num(5.0, 89.0, "Steepest slope loose rock keeps."),
                     "water_level":num(-8000.0, 8000.0, "Height above the terrain's base; adds a water plane."),
                     "palette":pick(&["alpine","temperate","desert","canyon","arctic","volcanic","lunar","mars"], "Ground colours."),
                     "heightmap":rel("Grayscale image (.png, .exr, .tif) to use as the shape; white is height."),
                     "location":vec3("Center of the terrain."),"replace":flag("Replace a terrain with this name.")}), &["name"]))
            .paths(&[PathArg { key: "heightmap", exts: &[".png", ".exr", ".tif", ".tiff"], output: false }]).timeout(1800),
        w("terrain_erode", "Weather an existing terrain further: rivers cut valleys, rain gullies slopes and fills hollows, talus_deg lets anything steeper slide. Ground under roads and cities stays put. Reports soil moved and a balance check.",
          obj(json!({"terrain":land(),"rivers":unit("Valley carving."),"rain":num(0.0, 2.0, "Amount of rain."),
                     "talus_deg":num(5.0, 89.0, "Slide slopes down to this angle."),"seed":seed()}), &["terrain"])).timeout(1800),
        w("terrain_shape", "Place landforms where you want them, up to 64 in one call: hills, ridges, flat pads to build on, craters, and rivers whose bed always runs downhill.",
          obj(json!({"terrain":land(),"features":{"type":"array","minItems":1,"maxItems":64,"items":feature()}}), &["terrain","features"])).timeout(900),
        w("terrain_query", "Read a terrain in numbers: height, slope and water flow at points, and the highest peaks and flattest building spots. Use it to place things without looking.",
          obj(json!({"terrain":land(),"points":points(1, "[x, y] places to measure."),"find":int(0, 32, "How many peaks and flat spots to list."),
                     "radius":num(0.1, 8000.0, "Footprint in meters for flat spots, and spacing between finds.")}), &["terrain"])).read_only(),
        w("terrain_heightmap", "Save a terrain's height, or one of its masks, as a 16-bit grayscale PNG for Unity, Unreal, Godot or texturing. The reply gives the meters that black and white stand for.",
          obj(json!({"terrain":land(),"output":rel("PNG to write."),"mask":pick(&["height","slope","flow","wear","sediment","road"], "What to save (default height).")}), &["terrain","output"]))
            .paths(&[PathArg { key: "output", exts: &[".png"], output: true }]),
        w("terrain_tiles", "Cut a terrain into square tiles, each at several levels of detail, with skirts that hide the seams between levels: ready for export_model and streaming in an engine. Reports each level's triangles and largest height error.",
          obj(json!({"terrain":land(),"tiles":int(1, 32, "Tiles a side, a power of two (default 4)."),"lods":int(1, 6, "Levels; each has a quarter of the triangles of the one before (default 3)."),
                     "skirt":num(0.0, 1000.0, "Skirt depth in meters (default: twice the largest error)."),"collection":name("New collection name.")}), &["terrain"])).timeout(900),
        w("road_new", "Lay a road across a terrain: it never climbs faster than max_grade, and the ground is cut and filled to meet it. route finds a way around steep ground and water between the points. Roads join earlier roads and city gates at their height.",
          obj(json!({"name":name("Object name."),"terrain":land(),"points":points(2, "[x, y] places the road passes."),
                     "width":num(1.0, 100.0, "Meters (default 8)."),"max_grade":num(0.5, 40.0, "Steepest climb in percent (default 8)."),
                     "route":flag("Find the way between points instead of a smooth curve through them."),"markings":flag("Painted lines (default true).")}), &["name","terrain","points"])).timeout(900),
        w("city_new", "Build a city of streets, sidewalks, parks and separate buildings with windows, up to 60,000 buildings, on level ground or on a terrain (which it levels). Makes '<name> Buildings', ' Blocks', ' Streets', ' Parks' and ' Kerbs' (a line to scatter lamps and trees along). Returns gates: where roads should arrive. Build cities before roads.",
          obj(json!({"name":name("City name."),"terrain":land(),"style":pick(&["downtown","megacity","oldtown","suburb","industrial"], "Building type (default downtown)."),
                     "layout":pick(&["grid","organic","radial"], "Street plan (default grid)."),"center":pair(-10000.0, 10000.0, "x, y"),
                     "size":pair(60.0, 10000.0, "Meters along x and y (default 1000 x 1000)."),"rotation_deg":num(-360.0, 360.0, "Turn the plan."),"seed":seed(),
                     "block_size":num(25.0, 1000.0, "Meters."),"street_width":num(3.0, 100.0, "Meters."),"avenue_width":num(3.0, 150.0, "Meters, for the few main streets."),
                     "lot_area":num(60.0, 50000.0, "Square meters per building."),"floors":pair(1.0, 300.0, "[lowest, highest]."),
                     "core_falloff":num(0.0, 5.0, "How fast towers shrink away from the center; 0 for an even skyline (default 1)."),"parks":unit("Share of blocks left green."),
                     "lit_windows":unit("Share of glowing windows: about 0.4 for night."),"level":num(-8000.0, 8000.0, "Street height when there is no terrain.")}), &["name"])).timeout(1800),
        w("prop_new", "Make a plant, rock or street lamp ready to scatter, with its levels of detail. Each seed gives another shape: make 2 to 4 of a kind and scatter them together.",
          obj(json!({"name":name("Object name."),"kind":pick(&["pine","broadleaf","bush","grass","rock","lamp"], "What to make."),"height":num(0.02, 200.0, "Meters (default life size)."),
                     "seed":seed(),"lods":int(0, 3, "Simpler copies to make (default 2)."),"location":vec3("Location.")}), &["name","kind"])),
        w("lod_make", "Make simpler copies of a mesh for use far away, measure how far each strays from the original, and give the distance beyond which that is under one pixel for the scene camera. scatter uses them by itself.",
          obj(json!({"object":name("Mesh object."),"ratios":{"type":"array","minItems":1,"maxItems":3,"items":{"type":"number","minimum":0.001,"maximum":0.999},
                     "description":"Share of triangles to keep, falling (default 0.4, 0.12, 0.03)."}}), &["object"])).timeout(900),
        w("scatter", "Cover a surface, or line a road, with up to 5 million instances that share their meshes. Rules: density, count or min_distance; slope, height, masks, clumps; stay away from or near other objects. Objects with levels of detail switch by the live camera, also in animation. Set the camera first.",
          obj(json!({"name":name("Layer name (at most 50 characters)."),"objects":{"type":"array","minItems":1,"maxItems":32,"items":name("Object to copy.")},
                     "weights":{"type":"array","minItems":1,"maxItems":32,"items":{"type":"number","minimum":0,"maximum":1000000},"description":"How common each object is."},
                     "surface":name("Mesh to cover."),"along":name("Road, curve or '<city> Kerbs' to follow instead of a surface."),
                     "density":num(0.0000001, 10000.0, "Tries per square meter, before the rules."),"count":int(1, 5_000_000, "Exact number wanted."),
                     "min_distance":num(0.0, 10000.0, "No two closer than this on the map; alone, packs the surface full."),
                     "slope":pair(0.0, 180.0, "[min, max] degrees from level."),"height":pair(-10000.0, 10000.0, "[min, max] world z."),
                     "height_blend":num(0.0, 2000.0, "Ragged edge for height, in meters."),
                     "mask":obj(json!({"name":name("Point attribute, such as flow or sediment."),"min":num(-1e9, 1e9, ""),"max":num(-1e9, 1e9, "")}), &["name"]),
                     "clump":obj(json!({"size":num(0.05, 10000.0, "Meters across a patch."),"cover":num(0.01, 1.0, "Share of the ground with patches.")}), &[]),
                     "avoid":distances("Keep this far from these objects."),"near":distances("Only within this distance of any of these objects."),
                     "center":pair(-10000.0, 10000.0, "Only around this x, y (with radius): for grass near the camera."),"radius":num(0.1, 10000.0, "Meters."),
                     "spacing":num(0.05, 10000.0, "along: meters between copies (default 20)."),"offset":num(0.0, 1000.0, "along: meters to the side; copies face the line."),
                     "both_sides":flag("along: use both sides."),"turn_deg":num(-360.0, 360.0, "along: extra turn."),"random_turn":flag("surface: random heading (default true)."),
                     "scale":pair(0.001, 1000.0, "[min, max] (default 0.8 to 1.2)."),"align":unit("0 upright (trees), 1 square to the surface (rocks)."),
                     "tilt_deg":num(0.0, 80.0, "Random lean."),"sink":num(-1000.0, 1000.0, "Push into the ground, in meters at scale 1."),
                     "ground":flag("Stand objects on their lowest point (default true)."),"lods":flag("Use levels of detail (default true)."),
                     "lod_pixels":num(0.05, 100.0, "Error allowed at a switch, in pixels (default 1; 3 to 6 is fine for foliage)."),
                     "cull_distance":num(0.1, 1e8, "Draw nothing beyond this many meters from the camera."),
                     "camera_cull":flag("Skip copies outside the camera's view. Saves memory, but their shadows and reflections go too."),
                     "max":int(1, 5_000_000, "Refuse more than this many, before anything is made (default 1000000; count may go past the default, never past a max you give)."),"seed":seed(),"replace":flag("Replace a layer with this name.")}), &["name","objects"])).timeout(1800),
        w("scatter_to_objects", "Turn a scatter layer, or the part around a point, into real objects that share meshes, for export_model or hand placement. Hides the layer when all of it was turned.",
          obj(json!({"layer":name("Scatter layer."),"lod":int(0, 3, "Level of detail to use (default 0, full)."),"max":int(1, 20000, "Refuse more than this many (default 2000)."),
                     "center":pair(-10000.0, 10000.0, "x, y"),"radius":num(0.01, 10000.0, "Meters."),"collection":name("New collection name."),
                     "hide_layer":flag("Default true.")}), &["layer"])).timeout(600),
        w("world_report", "What the world costs for the scene camera now: source objects, instances (scatter layers, and copies made by any node group, collection, parent or particle system), triangles drawn and stored, world bounds, and a warning if the camera's clip distance cuts the world off. What can't be counted is null, with the reason under not_counted.",
          obj(json!({}), &[])).read_only().timeout(600),
    ]
}
