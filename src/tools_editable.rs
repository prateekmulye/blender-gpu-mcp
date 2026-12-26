//! Editable toolset: worlds built from a short description that can be built
//! again after an artist has worked on them. A plan compares what was made last
//! time, what is in the scene now and what would be made next, part by part, so
//! hand edits are found without anyone declaring them. Nothing is written until
//! every conflict has an answer.

use serde_json::{json, Value};

use crate::tools::{name, obj, rel, PathArg, Tool};

/// `null` clears an optional value.
fn opt(mut v: Value) -> Value {
    if let Some(t) = v.get("type").cloned() {
        v["type"] = json!([t, "null"]);
    }
    v
}

fn num(lo: f64, hi: f64, what: &str) -> Value {
    json!({"type":"number","minimum":lo,"maximum":hi,"description":what})
}

fn xy(what: &str) -> Value {
    json!({"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":-20000,"maximum":20000},"description":what})
}

fn line(what: &str) -> Value {
    json!({"type":"array","minItems":2,"maxItems":128,"items":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":-20000,"maximum":20000}},"description":what})
}

/// A list of things with an id. Every one takes shift, times and remove.
fn list(what: &str, mut props: Value) -> Value {
    let p = props
        .as_object_mut()
        .expect("list takes an object of properties");
    p.insert(
        "id".into(),
        json!({"type":"string","pattern":"^[A-Za-z0-9_-]{1,32}$"}),
    );
    p.insert("shift".into(), json!({"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":-20000,"maximum":20000}}));
    p.insert("times".into(), json!({"type":"object","maxProperties":12,"additionalProperties":{"type":"number","exclusiveMinimum":0,"maximum":1000}}));
    p.insert("remove".into(), json!({"type":"boolean"}));
    json!({"type":"array","maxItems":64,"description":what,"items":{"type":"object","properties":props,"required":["id"],"additionalProperties":false}})
}

fn layers() -> Value {
    let mut props = json!({
            "kind":{"type":["string","null"],"enum":["pine","broadleaf","bush","grass","rock","flower","reed","blossom","oak","maple","birch","fern","litter","moss","deadwood",null],"description":"Ready made. blossom is a cherry tree, litter is fallen leaves or petals. Give this or objects."},
            "objects":{"type":["array","null"],"minItems":1,"maxItems":32,"items":name("Object to copy.")},
            "weights":{"type":["array","null"],"minItems":1,"maxItems":32,"items":{"type":"number","minimum":0,"maximum":1000000},"description":"How common each object is."},
            "surface":{"type":["string","null"],"minLength":1,"maxLength":63,"description":"Your own object to plant on (default the ground)."},
            "density":opt(num(0.000001,1000.0,"How many per square metre.")),"count":{"type":["integer","null"],"minimum":1,"maximum":2000000,"description":"An exact number, instead of density."},
            "spacing":num(0.03,1000.0,"Least distance between two."),
            "shore":{"type":["array","null"],"minItems":2,"maxItems":2,"items":{"type":"number","minimum":-20000,"maximum":20000},"description":"[min, max] metres from the water's edge; negative is in the water."},
            "slope":{"type":["array","null"],"minItems":2,"maxItems":2,"items":{"type":"number","minimum":-20000,"maximum":20000},"description":"[min, max] degrees."},
            "height":{"type":["array","null"],"minItems":2,"maxItems":2,"items":{"type":"number","minimum":-20000,"maximum":20000},"description":"[min, max] height."},
            "avoid":{"type":"array","maxItems":32,"items":{"type":"object","additionalProperties":false,"properties":{"object":name("Object."),"distance":num(0.0,1000.0,"Metres (default 0.5).")},"required":["object"]}},
            "clear":{"type":"array","maxItems":32,"items":{"type":"object","additionalProperties":false,"properties":{"at":xy("Middle."),"radius":num(0.0,20000.0,"Metres.")},"required":["at","radius"]},"description":"Circles to keep empty."},
            "clump":opt(num(0.05,1.0,"Grow in patches that cover this share of the land.")),
            "scale":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":0.001,"maximum":1000}},
            "align":opt(num(0.0,1.0,"0 upright, 1 square to the slope.")),"size":opt(num(0.02,200.0,"Height of a ready-made kind in metres.")),
            "bloom":num(0.0,4.0,"How many blossoms, 1 is full bloom. More only adds."),"ground":{"type":"boolean","description":"Set the foot of an object on the ground, wherever its origin is."},
            "off_path":{"type":"boolean"}});
    let growth = json!({
            "wild":num(0.0,1.0,"How far the land decides where a kind grows: how wet, warm, steep and shaded it is there. Trees then also leave each other's crowns room. 1 for a natural wood; density is then what the best places carry."),
            "under":{"type":["string","null"],"pattern":"^[A-Za-z0-9_-]{1,32}$","description":"Id of a layer of trees: grow only beneath their crowns. litter is then what those trees drop."},
            "age":opt(num(0.0,1.0,"Trees: 0 slender and young, 1 broad and old.")),"trunk":opt(num(0.0,0.8,"Trees: share of the height without branches, to walk or look under.")),
            "look":{"type":"integer","minimum":0,"maximum":1,"description":"Which version of the plants. A world keeps the one it was made with; 1 gives an older world the newer, finer plants."}
    });
    if let (Some(p), Value::Object(g)) = (props.as_object_mut(), growth) {
        p.extend(g);
    }
    list("Plants and stones, each a set of light copies.", props)
}

/// How a whole place looks. None of it moves, resizes or replaces what stands there.
fn style() -> Value {
    let one = |of: &[&str], what: &str| {
        let of: Vec<Option<&str>> = of.iter().map(|x| Some(*x)).chain([None]).collect();
        json!({"type":["string","null"],"enum":of,"description":what})
    };
    json!({"type":["object","null"],"additionalProperties":false,"description":"The look of the whole place, in four choices that don't depend on each other. Changing one leaves every path, building, storey, door, the layout of rooms and every object of yours where it is; null takes one away, and style null all but the mood.","properties":{
        "construction":one(&["joinery","timber_frame","stone","industrial","adobe","hull"], "How every building is made: joinery is East Asian timber with paper windows, industrial brick and steel, adobe thick clay walls with flat roofs, hull metal plates with portholes. Thicker walls make rooms smaller, and the reply says how much. What you set on a building yourself wins."),
        "palette":one(&["moss","asphalt","sand","station"], "Colors of ground, leaves, stones and buildings: damp forest, wet city, desert, grey metal."),
        "density":{"type":["number","null"],"minimum":0,"maximum":4,"description":"How much of every layer of plants stands: 0.3 sparse, 1 as the layers say, also where a layer gives a number. Fewer are some of the same plants."},
        "mood":one(&["clear_morning","golden_evening","dusk_after_rain","desert_noon","orbit"], "Fills in light and weather once. Say light or weather beside it to change that part.")}})
}

fn description(what: &str) -> Value {
    let level = json!({"type":["number","null"],"minimum":-5000,"maximum":5000,"description":"Height (default from the land)."});
    json!({"type":"object","additionalProperties":false,"description":what,"properties":{
        "seed":{"type":"integer","minimum":0,"maximum":1000000},
        "season":{"type":"string","enum":["spring","summer","autumn","winter"]},
        "light":{"type":["object","null"],"additionalProperties":false,"description":"Sun and matching sky. Left alone if you never mention it.","properties":{
            "elevation":num(-5.0,90.0,"Degrees above the horizon; 5 is sunset."),"direction":num(-360.0,360.0,"Where the sun stands, degrees from +Y towards +X."),"strength":num(0.0,100.0,"3.5 is a clear day."),
            "warmth":num(0.0,1.0,"0 white, 1 orange."),"haze":num(0.0,10.0,"Dust in the air."),"sky":{"anyOf":[{"type":"boolean"},{"type":"string","enum":["space"]}],"description":"Set the scene's sky too. space is black with stars."}}},
        "style":style(),
        "weather":{"type":["object","null"],"additionalProperties":false,"description":"Rain, snow and wind laid over the world: what lies open gets wet or white first, roofs keep their ground dry, plants and ripples follow one wind. Nothing is moved or remade; null takes it away. The sky stays as it is: use light.","properties":{
            "rain":num(0.0,1.0,"0 dry, 0.3 a shower, 1 soaked."),"puddles":num(0.0,1.0,"How far hollows fill once it rains hard (default 0.5)."),"snow":num(0.0,1.0,"How much lies everywhere."),
            "snow_line":opt(num(-5000.0,5000.0,"Height above which snow lies, in metres (default none).")),"wind":num(0.0,60.0,"Metres a second: 3 a breeze, 10 fresh, 20 a gale."),
            "wind_from":num(-360.0,360.0,"Where it blows from, degrees from +Y towards +X (default 270)."),"gusts":num(0.0,1.0,"0 steady (default 0.5).")}},
        "size":num(4.0,16000.0,"Side of the square of ground in metres. Leave out to plant on your own surfaces only."),
        "resolution":{"type":"integer","enum":[129,257,513,1025],"description":"Ground points along a side."},
        "center":xy("Middle of the ground."),
        "ground":{"type":"object","additionalProperties":false,"properties":{
            "relief":num(0.0,2000.0,"Height of the bumps in metres."),"feature_size":num(1.0,20000.0,"Width of a typical bump."),
            "ridge":num(0.0,1.0,"0 round, 1 sharp ridges."),"base":num(-5000.0,5000.0,"Mean height."),
            "erosion":num(0.0,1.0,"How far streams have cut valleys into the land (default 0, none). It also leaves no hollow without a way out."),
            "map":ground_map()}},
        "buildings":{"type":"array","maxItems":64,"description":"Buildings, each with an id and what building_make takes.","items":{"type":"object","required":["id"]}},
        "towns":{"type":"array","maxItems":64,"description":"Small towns, each with an id and what town_make takes.","items":{"type":"object","required":["id"]}},
        "hills":list("Hills, or hollows with a negative height.", json!({"at":xy("Top."),"radius":num(0.5,10000.0,"Foot to top."),"height":num(-3000.0,3000.0,"Metres.")})),
        "pads":list("Level places to build on.", json!({"at":xy("Middle."),"radius":num(0.1,5000.0,"Level part."),"blend":num(0.05,5000.0,"Width of the slope around it."),"level":level})),
        "paths":list("Trodden paths.", json!({"points":line("Places it passes through."),"width":num(0.2,100.0,"Metres.")})),
        "water":{"type":"object","additionalProperties":false,"properties":{"look":{"type":"integer","enum":[0,1],"description":"1: water you see into, that bends light and mirrors more at a low angle (default for new worlds). 0: the first, plainer water, which older worlds keep until you ask."}}},
        "ponds":list("Ponds. One laid on a stream becomes a wide place in it.", json!({"at":xy("Middle."),"radius":num(0.5,5000.0,"Metres; half its width when length is given."),"length":opt(num(0.5,10000.0,"Metres along its long side (default round).")),"turn":num(-360.0,360.0,"Degrees from east to its long side, counter-clockwise."),"depth":num(0.05,200.0,"Metres."),"bank":num(0.1,1000.0,"Width of the bank."),"level":level,"ragged":num(0.0,0.6,"How uneven the edge is."),"coves":num(0.0,1.0,"Bays and points of land along the shore of a lake (default 0)."),"fine":opt(xy("Where a large lake needs the closest points.")),"on":opt(name("Stream that flows through it (found by itself when the pond lies on one). The pond takes its level."))})),
        "streams":list("Streams and rivers, from source to mouth.", json!({"points":line("Places it flows through, source first."),"survey":survey("points"),"width":num(0.2,2000.0,"Metres."),"depth":num(0.05,200.0,"Metres."),"bank":num(0.1,1000.0,"Width of each bank."),
            "level":{"type":["array","null"],"minItems":2,"maxItems":2,"items":{"type":"number","minimum":-5000,"maximum":5000},"description":"[at the source, at the mouth] (default follows the land down)."},"ragged":num(0.0,0.6,"How uneven the edges are.")})),
        "springs":list("Rivers that start at a spring and find their own way downhill to a pond, another river or the edge.", json!({"at":xy("Where it rises (default the head of the largest valley without a river)."),"width":num(0.2,2000.0,"Metres at its mouth; it starts narrower."),"depth":num(0.05,200.0,"Metres."),"bank":num(0.1,1000.0,"Width of each bank."),"ragged":num(0.0,0.6,"How uneven the edges are."),"fan":num(0.0,1.0,"How much silt it drops where it enters a pond.")})),
        "dams":list("Stone dams across a river or stream, each with the lake it holds and a spillway.", json!({"at":xy("A place on the river (default the best place for this height)."),"height":num(0.3,300.0,"Metres above the river."),"thick":num(0.2,60.0,"Metres at the top.")})),
        "falls":list("Waterfalls in a stream or river: the water keeps its height to the lip, drops into a pool and runs on level in a cut until the valley has come down as far. With foam and mist.", json!({"at":xy("A place on the river (default where the valley is steepest)."),"height":num(0.3,300.0,"Metres."),"mist":num(0.0,1.0,"How much spray hangs over the pool, 0 for none.")})),
        "rings":list("Rings that spread on the water where something touches it. Give object to have its movement watched, or drops.", json!({"object":opt(name("Object to watch while the scene plays. Name it again after its movement changed.")),"frames":{"type":["array","null"],"minItems":2,"maxItems":2,"items":{"type":"integer","minimum":0,"maximum":1000000},"description":"[first, last] to watch (default the scene's)."},
            "drops":{"type":["array","null"],"minItems":1,"maxItems":256,"description":"Touches: [x, y, frame, how hard (0.5)].","items":{"type":"array","minItems":3,"maxItems":4,"items":{"type":"number"}}},"strength":num(0.05,20.0,"Times higher waves.")})),
        "bridges":list("Timber footbridges.", json!({"from":xy("One end, on dry ground."),"to":xy("Other end."),"width":num(0.4,60.0,"Metres."),"rise":opt(num(0.0,100.0,"Height of the arch (default from the length).")),"rails":{"type":"boolean"}})),
        "routes":list("Trails and roads that find their own way: never steeper or tighter than you say, round water and whatever stands there, over rivers on bridges they build. The land is dug level under them and plants keep clear. One that is there keeps its way until something is in it.", json!({"from":stop("Where it begins"),"to":stop("Where it ends"),
            "via":{"type":"array","maxItems":16,"description":"Places it must pass, in order: [x, y] or the id of a bridge.","items":stop("A place")},"survey":survey("from, to and via"),"kind":{"type":"string","enum":["trail","gravel","paved"],"description":"trail is trodden earth, paved has kerbs."},"width":num(0.4,60.0,"Metres (default 1.6)."),
            "grade":opt(num(0.01,1.0,"Steepest rise per metre (default 0.2 for a trail, 0.12 gravel, 0.1 paved).")),"bend":opt(num(0.5,1000.0,"Radius of its tightest bend in metres.")),"dig":opt(num(0.05,100.0,"Most it may cut into or raise the land, in metres.")),
            "longest_bridge":num(0.0,400.0,"Metres; 0 for no new bridges (default 40)."),"clear":num(0.0,100.0,"Extra metres kept free of plants on both sides."),"rails":{"type":"boolean","description":"Rails on its bridges."}})),
        "caves":list("Caves and tunnels. They go in where a hillside is high enough; the way in is dug level, the ground opens, and its mesh keeps every point.", json!({"from":xy("Outside, at the foot of the hillside. The floor starts at this height."),"to":xy("Where it ends, or outside on the other side with through."),
            "via":{"type":"array","maxItems":32,"items":xy("Place."),"description":"Places it bends through, in order."},"width":num(1.0,200.0,"Clear metres (default 4)."),"height":num(1.0,200.0,"Clear metres from floor to roof (default 3)."),
            "through":{"type":"boolean","description":"A tunnel, open at both ends."},"room":opt(num(1.0,400.0,"Width of a chamber at its end.")),"fall":num(-0.5,0.5,"How far the floor falls per metre going in (default -0.02: it rises, so water runs out)."),
            "rough":num(0.0,1.0,"0 smooth walls as in a built tunnel, 1 broken rock (default 0.5). Hollows never narrow it.")})),
        "ecology":list("Woods that change over the years: trees and bushes seed themselves, grow, shade each other and die. Give a year and the layers show who stands then and how big; a later year holds the same trees grown older. What you moved stays where you put it and grows on. Made to look right, not to predict a real wood.", json!({"layers":{"type":["array","null"],"minItems":1,"maxItems":16,"items":{"type":"string"},"description":"Ids of layers of trees and bushes (default: all of them)."},
            "year":{"type":"integer","minimum":0,"maximum":500,"description":"The year shown (default 40)."},"start":{"type":"string","enum":["grown","bare"],"description":"Year 0 is a wood of mixed ages, or empty land (default grown)."},
            "seeds":num(0.0,10.0,"How readily new plants come up (default 1)."),"most":{"type":"integer","minimum":1,"maximum":20000,"description":"Never more plants than this at one time, apart from those of year 0."},
            "clear":{"type":"array","maxItems":16,"description":"Storms, fires or fellings: all that stands within radius of at is gone in that year, and the patch grows back. Replaces the list.","items":{"type":"object","additionalProperties":false,"required":["year","at","radius"],"properties":{"year":{"type":"integer","minimum":1,"maximum":500},"at":xy("The middle."),"radius":num(0.1,5000.0,"Metres.")}}}})),
        "traffic":list("Cars that drive on the world's roads: each keeps its lane and its distance, waits where roads meet and at red lights, and turns there. No two touch, and any frame can be opened first. All wear one body you can reshape or paint.", json!({"on":{"type":["array","null"],"minItems":1,"maxItems":32,"items":{"type":"string"},"description":"Ids of routes they use (default: all wide enough)."},
            "count":{"type":"integer","minimum":1,"maximum":200,"description":"Most of them (default 8). Fewer when there is no room, and it says so."},"size":num(0.5,30.0,"Length of a car in metres (default 4.3)."),"speed":opt(num(0.5,60.0,"Top speed in metres a second (default 11, on gravel 7).")),
            "round":opt(num(20.0,600.0,"Seconds until all of it repeats (default: as long as the roads need).")),"signals":{"type":"boolean","description":"Traffic lights where roads meet."},"side":{"type":"string","enum":["right","left"],"description":"The side they keep to."}})),
        "animals":list("Fish and birds that live in the world, each on its own way: fish keep under water and off the bed, birds take off, fly over what stands there and land on their place again. No two of the world's animals touch, and any frame can be opened first. Their ways are lines you can bend by hand and all of a group wear one body you can reshape.", json!({"kind":{"type":"string","enum":["fish","bird"]},"count":{"type":"integer","minimum":1,"maximum":200,"description":"Most of them (default 6). Fewer when there is no room, and it says so."},
            "size":opt(num(0.02,20.0,"Length of a fish or wingspan of a bird in metres (default 0.5 and 0.4).")),"at":opt(xy("The water or place they keep to.")),"reach":opt(num(0.5,5000.0,"How far from there, in metres.")),
            "on":{"type":["array","null"],"minItems":1,"maxItems":32,"description":"Where birds land: ids of bridges, names of your own objects, or [x, y] on dry ground.","items":stop("A place to land")},"height":opt(num(0.5,500.0,"How high birds fly over their place.")),
            "speed":opt(num(0.02,60.0,"Metres a second.")),"rest":num(1.0,600.0,"Shortest time a bird sits between flights, in seconds (default 8)."),"round":num(8.0,600.0,"Seconds until all of it repeats (default 60)."),
            "awake":{"type":["array","null"],"minItems":2,"maxItems":2,"items":{"type":"number"},"description":"[from, until] in seconds: they move only then, for whole rounds."},"together":{"type":"boolean","description":"Birds take off and fly as a flock."}})),
        "people":list("People on foot on the world's trails, each going there and back on a way of their own: they pass each other without touching, some walk together, rest or look around, wait at a road until no car is near, and stand in a queue that moves up. Feet stay where they stand. Any frame can be opened first, and all wear one figure you can reshape or paint.", json!({"on":{"type":["array","null"],"minItems":1,"maxItems":32,"items":{"type":"string"},"description":"Ids of trails they use (default: all wide enough). They cross roads with cars, never walk along them."},
            "count":{"type":"integer","minimum":0,"maximum":150,"description":"Most of them, without the queue (default 12). Fewer when there is no room, and it says so."},"height":num(0.3,30.0,"How tall they are on average, in metres (default 1.7)."),"speed":opt(num(0.2,20.0,"Walking speed in metres a second (default 1.3).")),
            "round":opt(num(30.0,600.0,"Seconds until all of it repeats (default 120, or what fits the cars).")),"together":num(0.0,1.0,"Share of them who walk in twos and threes (default 0.3)."),
            "queue":{"type":["object","null"],"additionalProperties":false,"required":["at","to"],"description":"People who wait in line, get their turn and go.","properties":{"at":xy("Where the first one stands, beside a trail."),"to":xy("A place the line reaches towards."),"count":{"type":"integer","minimum":2,"maximum":30,"description":"How many (default 5)."}}}})),
        "layers":layers(),
        "scans":list("Scans of the real place (a mesh or a cloud of points you have loaded, Gaussian splats too), laid where they belong on ground.map. They stay apart from the ground you can edit: their shape is never written, nothing goes round them, and world_state tells how well the ground fits.", json!({
            "object":name("The scan's object."),"map":on_map("Where the scan's own 0 lies on the map."),"height":num(-20000.0,20000.0,"Height of its 0, in the map's unit and from the map's zero (default 0)."),
            "turn":num(-360.0,360.0,"Degrees counter-clockwise from the map's north."),"scale":num(0.0001,10000.0,"Metres for one unit of the scan (default 1).")})),
        "hold":{"type":"array","maxItems":64,"description":"Your own objects whose ground must not move, such as a bridge you modelled.","items":{"type":"object","additionalProperties":false,
            "properties":{"object":name("Object."),"margin":num(0.05,200.0,"Metres over which the ground eases back (default 1.5)."),"remove":{"type":"boolean"}},"required":["object"]}}
    }})
}

/// A place on a map, in the numbers of the map.
fn on_map(what: &str) -> Value {
    json!({"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":-1e8,"maximum":1e8},
        "description":format!("{what} [east, north], or [longitude, latitude] on a map in degrees.")})
}

/// The elevation map of a real place under a world.
fn ground_map() -> Value {
    let unit = |what: &str| json!({"type":["string","null"],"enum":["m","ft","us_ft",null],"description":what});
    let text = |most: u32, what: &str| json!({"type":["string","null"],"minLength":1,"maxLength":most,"description":what});
    json!({"type":["object","null"],"additionalProperties":false,"description":"Heights of a real place as the ground; hills, ponds and roads then lie on it. The heights are kept in the scene, so the file may go. What the file does not say is asked. null takes the map away.","properties":{
        "file":rel("Elevation map: GeoTIFF, .asc (with its .prj) or .hgt, in degrees, UTM or web Mercator."),
        "origin":opt(on_map("What lies at [0, 0] of the world (default: the middle of the map lies in the middle of the ground).")),
        "turn":num(-360.0,360.0,"Turn the map by this many degrees counter-clockwise."),
        "control":{"type":["array","null"],"minItems":3,"maxItems":64,"description":"Known points that say where the map lies, instead of origin and turn. Refused when one is off by more than tolerance.","items":{"type":"object","additionalProperties":false,"required":["here","map"],"properties":{"here":xy("Place in the world."),"map":on_map("The same place on the map.")}}},
        "tolerance":num(0.0001,1000.0,"Metres a known point may be off (default 1)."),
        "crs":text(200,"Coordinate system, such as EPSG:32632, if the file does not say it."),"map_unit":unit("Unit of its places, if the file does not say it."),
        "heights_from":text(200,"What its heights are measured from, such as EGM96 or NAVD88, if the file does not say it."),"unit":unit("Unit of its heights."),
        "zero":opt(num(-12000.0,9000.0,"Height on the map, in metres, that is 0 in the world (default just under the lowest place).")),
        "credit":text(500,"Whom to name for the map. Kept with the world.")}})
}

/// A surveyed line for a road or a stream.
fn survey(instead: &str) -> Value {
    json!({"type":["object","null"],"additionalProperties":false,"required":["file"],"description":format!("Keep to a line of a real map instead of {instead}. Needs ground.map. null sets it free where it lies."),"properties":{
        "file":rel("GeoJSON file."),"feature":{"type":["string","integer"],"description":"Name or id of the line in the file, or its number from 1, if it has several."},
        "crs":{"type":"string","minLength":1,"maxLength":200,"description":"Coordinate system, if the file does not say it and it is not in degrees."}}})
}

/// A place on a route: a point, or the name of what is there.
fn stop(what: &str) -> Value {
    json!({"anyOf":[{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":-20000,"maximum":20000}},{"type":"string","minLength":1,"maxLength":63}],
        "description":format!("{what}: [x, y], or the id of a building, town, pad or earlier route, or the name of an object.")})
}

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("editable", n, d, s);
    let request = json!({
        "world":{"type":"string","minLength":1,"maxLength":40,"description":"Name of the world (a collection)."},
        "change":description("What to make, or for a world that is there only what is different. Things in lists have an id you choose, and the same id changes the same thing; what you leave out stays as it is. Anything in a list also takes shift ([x, y] metres from where it is), times (multiply numbers it has now, such as {\"width\":1.2} for 20% wider) and remove (true takes it out)."),
        "start_over":{"type":"boolean","description":"change is the whole new description, not a difference. Hand edits are still kept or asked about."},
        "without":{"type":"array","maxItems":64,"items":{"type":"string","maxLength":80},"description":"Parts of the change to turn down, by id or setting, such as [\"light\"]."},
        "leave":{"type":"array","maxItems":64,"items":{"type":"string","maxLength":80},"description":"Parts or objects this change must not write, such as [\"bridge.rail_left\"]."},
        "only_selected":{"type":"boolean","description":"Write only parts selected in Blender."},
        "undo":{"type":"boolean","description":"Take back the last change. Hand edits made since stay."},
        "redo":{"type":"boolean","description":"Make the last undone change again."},
        "back_to":{"type":"integer","minimum":0,"description":"Go back to this revision."},
        "resolve":{"type":"object","maxProperties":200,"additionalProperties":{"type":"string","enum":["keep","take","carry","hold","leave","allow","fewer","follow","clear"]},"description":"Answers to conflicts, by their id. keep is the artist's version, take is the new one."}
    });
    let mut apply = request.clone();
    let mut request = request;
    // The full schema is long, so it is given once. Blender checks every value of both.
    request["change"] =
        json!({"type":"object","maxProperties":24,"description":"The same as for world_apply."});
    apply["plan"] = json!({"type":"string","minLength":8,"maxLength":128,"description":"The plan value from world_plan for this same request. Needed for undo, redo, back_to, shift and times."});
    let ids = |what: &str| json!({"type":"array","maxItems":16,"items":{"type":"string","pattern":"^[A-Za-z0-9_-]{1,32}$"},"description":what});
    let look_request = json!({
        "object":name("Object that wears the material."),
        "material":name("Which material, if it has several."),
        "adjust":{"type":"array","maxItems":16,"description":"Changes, each to one input. For a change that is there give its id and only what is different.","items":{"type":"object","additionalProperties":false,"required":["id"],"properties":{
            "id":{"type":"string","pattern":"^[A-Za-z0-9_-]{1,32}$","description":"Your name for it; the artist sees it on the node."},
            "input":{"type":"string","minLength":1,"maxLength":64,"description":"Input to change, such as Base Color, Roughness, Metallic or Emission Strength."},
            "node":{"type":"string","minLength":1,"maxLength":63,"description":"Name or label of the node, if several have that input."},
            "tint":{"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":1},"description":"Color to multiply by."},
            "brightness":num(0.0,10.0,"Times as bright (a color)."),"saturation":num(0.0,2.0,"0 grey, 1 as it is (a color)."),
            "times":num(-100.0,100.0,"Multiply (a number)."),"add":num(-1000.0,1000.0,"Then add (a number)."),"amount":num(0.0,1.0,"How much of the change, 1 is all."),
            "where":{"type":["object","null"],"additionalProperties":false,"description":"Only there. Give on or attribute.","properties":{"on":{"type":"string","enum":["crevices","edges","up"]},"size":num(0.0001,100.0,"Reach of crevices and edges in metres."),"attribute":{"type":"string","minLength":1,"maxLength":63,"description":"A mask painted on the mesh."},"invert":{"type":"boolean"}}}}}},
        "remove":ids("Changes to take out."),
        "without":ids("Parts of this change to turn down."),
        "only_selected":{"type":"boolean","description":"Refuse unless the object is selected in Blender."},
        "undo":{"type":"boolean","description":"Take back the last change. What was done by hand since stays."},
        "redo":{"type":"boolean","description":"Make the last undone change again."},
        "resolve":{"type":"object","maxProperties":100,"additionalProperties":{"type":"string","enum":["keep","take","all","own"]},"description":"Answers to conflicts, by their id. keep is the artist's, take is the new one; own gives this object a copy of a shared material."}
    });
    vec![
        t("world_plan", "Look at what a change to an editable world would do, without touching the scene: parts made, updated and removed, plants added, removed and left alone, and conflicts with anything changed by hand. A conflict says what is wrong, where, which answers there are and, where it can, a smaller change that fits (instead). Example of a change: {\"streams\":[{\"id\":\"brook\",\"shift\":[-2,0]}],\"layers\":[{\"id\":\"cherry\",\"times\":{\"bloom\":2}}],\"bridges\":[{\"id\":\"bridge\",\"times\":{\"width\":1.2}}]}. Then call world_apply with the same request and the plan value.",
          obj(request, &["world"]))
            .read_only().timeout(900),
        t("world_apply", "Make a natural world you can keep editing (ground, the real ground of an elevation map with its surveyed roads and streams, hills, eroded valleys, streams, rivers that find their own way, dams with lakes, ponds, paths, roads and trails that find their own way, caves, tunnels, bridges, trees, flowers, grass, rocks, whole plant communities, fish that swim, birds that fly and land, cars that drive on the roads, woods that age over the years), or change it: move the stream, widen the bridge, double the blossoms, switch the season. Only what depends on the change is made again, in place. Trees can be pruned by hand: delete branches in edit mode and they stay off. Objects moved, reshaped, painted, animated or deleted by hand stay that way, and your own objects are never touched. All of it happens or none of it, and the same plan sent twice happens once. Example: {\"world\":\"Vale\",\"change\":{\"seed\":4,\"size\":80,\"streams\":[{\"id\":\"brook\",\"points\":[[5,40],[0,0],[-6,-40]]}],\"bridges\":[{\"id\":\"bridge\",\"from\":[-6,2],\"to\":[7,2]}],\"layers\":[{\"id\":\"cherry\",\"kind\":\"blossom\",\"density\":0.015,\"spacing\":5,\"shore\":[3,60]},{\"id\":\"grass\",\"kind\":\"grass\",\"density\":10,\"spacing\":0.2}]}}.",
          obj(apply, &["world"]))
            .timeout(900),
        t("world_options", "Show up to six versions of a change side by side before choosing: each is made, rendered from the same camera with the same settings as the scene as it is now, and taken back, so the scene does not change. Each comes with its plan value, conflicts and triangle count. To accept one, call world_apply with its change and plan; to accept part of it, add without and plan again. Example: {\"world\":\"Vale\",\"options\":[{\"name\":\"slim\",\"change\":{\"bridges\":[{\"id\":\"bridge\",\"width\":1.4}]}},{\"name\":\"wide\",\"change\":{\"bridges\":[{\"id\":\"bridge\",\"width\":2.4}]}}]}.",
          obj(json!({"world":name("Editable world."),
                     "options":{"type":"array","minItems":1,"maxItems":6,"items":{"type":"object","additionalProperties":false,"required":["name","change"],"properties":{
                        "name":{"type":"string","pattern":"^[A-Za-z0-9_-]{1,32}$"},"change":{"type":"object","maxProperties":24,"description":"The same as for world_apply."},
                        "without":{"type":"array","maxItems":64,"items":{"type":"string","maxLength":80}},"leave":{"type":"array","maxItems":64,"items":{"type":"string","maxLength":80}},
                        "resolve":{"type":"object","maxProperties":200,"additionalProperties":{"type":"string","maxLength":16}}}}},
                     "camera":name("Camera (default the scene's)."),"folder":{"type":"string","pattern":"^[A-Za-z0-9_-]{1,32}$","description":"Pictures go to options/<folder>/ (default last)."},
                     "engine":{"type":"string","enum":["eevee","cycles","workbench"]},"width":{"type":"integer","minimum":64,"maximum":2048},"samples":{"type":"integer","minimum":1,"maximum":1024}}), &["world","options"]))
            .timeout(3600),
        t("world_state", "Read an editable world: its description, its map with coordinate system, heights and credit, every part with the objects that carry it, what was changed by hand, what is protected, plants placed, shared and drawn, and the revisions to go back to.",
          obj(json!({"world":name("Editable world."),"places":{"type":"array","minItems":1,"maxItems":64,"items":xy("Place in the world."),"description":"Tell where these lie on the world's map, and the height there."},
                     "map_places":{"type":"array","minItems":1,"maxItems":64,"items":on_map("Place on the map."),"description":"Tell where these lie in the world."}}), &["world"]))
            .read_only(),
        t("world_sketch", "Read a drawing made from above as the layout of a world: each Grease Pencil layer is one thing, named path:way, stream:brook, road:main, bridge:plank, pond:pool, hill:top or pad:yard. Gives the change for world_plan and world_apply, with only what was drawn anew; an emptied layer takes its thing away. Draw with gp_new (plane top) and gp_draw, or by hand. Example: {\"sketch\":\"Board\",\"world\":\"Vale\"}.",
          obj(json!({"sketch":name("Grease Pencil object."),"world":name("Editable world to compare with (default none: a new one)."),
                     "frame":{"type":"integer","minimum":-100000,"maximum":1000000,"description":"Which panel, by its frame (default the current one)."}}), &["sketch"]))
            .read_only(),
        t("water_check", "Follow the water over an editable world as it is in the scene, hand edits included: where each river rises, falls and ends, how much land drains into it, whether it ever runs uphill, drops suddenly or lies under its own bed, whether a waterfall joins the river above and below, whether a lake behind a dam is closed and how much it holds, and every hollow where water would stand, with the reason for it. With from it tells where rain on each place ends up, such as on two sides of a ridge. Example: {\"world\":\"Vale\",\"from\":[[-20,5],[20,5]]}.",
          obj(json!({"world":name("Editable world (default the only one)."),"from":{"type":"array","minItems":1,"maxItems":32,"items":xy("Place."),"description":"Places to follow a drop of rain from."}}), &[]))
            .read_only().timeout(600),
        t("world_own", "Say who owns a part of an editable world. protect: ask before it is ever made again. release: stop asking. detach: it is yours, the world forgets it (give object to pick one of two copies). reset: throw away the hand edits and make it again. promote: take one plant out of a layer as an object of its own, by instance id or the one near a place; the rest stay where they are.",
          obj(json!({"world":name("Editable world."),"action":{"type":"string","enum":["protect","release","detach","reset","promote"]},
                     "id":{"type":"string","maxLength":80,"description":"Part, such as bridge.deck, ground or cherry (from world_state)."},
                     "part":{"type":"string","enum":["shape","place","paint"],"description":"Only this side of it."},
                     "object":name("The copy to detach."),"instance":{"type":"integer","minimum":0},"near":xy("The plant nearest to this place.")}), &["world","action"]))
            .timeout(900),
        t("look_plan", "See what look_apply would do to a hand-made material, without touching it: which input, what feeds it, which other objects wear it, and conflicts with sliders moved by hand. With only object it lists the inputs, what feeds them, and the changes already there. Then call look_apply with the same request and the plan value. Example: {\"object\":\"Lantern\",\"adjust\":[{\"id\":\"warmer\",\"input\":\"Base Color\",\"tint\":[1,0.7,0.4],\"amount\":0.5}]}.",
          obj({ let mut v = look_request.clone(); v["adjust"] = json!({"type":"array","maxItems":16,"items":{"type":"object"},"description":"The same as for look_apply."}); v }, &["object"]))
            .read_only(),
        t("look_apply", "Adjust a hand-made material without rewriting it: warmer, darker, rougher, worn in the crevices. Each change is one labelled node in front of one input, with sliders the artist can move, and none of the artist's own nodes is written. The same id changes the same node later; remove takes it out and joins the wire again. Undo gives back the node setup as it was and keeps what was done by hand since.",
          obj({ let mut v = look_request; v["plan"] = json!({"type":"string","minLength":8,"maxLength":128,"description":"The plan value from look_plan for this same request."}); v }, &["object","plan"])),
        t("look_options", "Render up to six finishes of a hand-made material next to the scene as it is, before choosing. Each is made on a copy and thrown away, and comes with its plan value for look_apply. Example: {\"object\":\"Lantern\",\"options\":[{\"name\":\"warm\",\"adjust\":[{\"id\":\"tone\",\"input\":\"Base Color\",\"tint\":[1,0.7,0.4]}]},{\"name\":\"dull\",\"adjust\":[{\"id\":\"tone\",\"input\":\"Roughness\",\"times\":1.5}]}]}.",
          obj(json!({"object":name("Object that wears the material."),"material":name("Which material, if it has several."),
                     "options":{"type":"array","minItems":1,"maxItems":6,"items":{"type":"object","additionalProperties":false,"required":["name"],"properties":{
                        "name":{"type":"string","pattern":"^[A-Za-z0-9_-]{1,32}$"},"adjust":{"type":"array","maxItems":16,"items":{"type":"object"},"description":"The same as for look_apply."},
                        "remove":ids("Changes to take out."),"without":ids("Changes to turn down."),"resolve":{"type":"object","maxProperties":100,"additionalProperties":{"type":"string","maxLength":16}}}}},
                     "camera":name("Camera (default the scene's)."),"folder":{"type":"string","pattern":"^[A-Za-z0-9_-]{1,32}$","description":"Pictures go to options/<folder>/ (default last)."},
                     "engine":{"type":"string","enum":["eevee","cycles","workbench"]},"width":{"type":"integer","minimum":64,"maximum":2048},"samples":{"type":"integer","minimum":1,"maximum":1024}}), &["object","options"]))
            .timeout(3600),
        t("open_blend", "Open a .blend from the workspace, such as one an artist worked on in Blender, in place of the scene that is open. Everything in it stays as it is; scripts inside it are not run. The file itself changes only if you save over it. In an open Blender window with unsaved work it refuses unless discard is true.",
          obj(json!({"path":rel(".blend file."),"discard":{"type":"boolean","description":"Drop unsaved work in the open Blender window."}}), &["path"]))
            .paths(&[PathArg { key: "path", exts: &[".blend"], output: false }]).timeout(300),
    ]
}
