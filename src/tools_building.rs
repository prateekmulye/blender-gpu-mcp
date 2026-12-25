//! Buildings toolset: houses, temples, workshops and small towns made by one
//! set of rules inside an editable world, so what an artist does to them is
//! kept, and a check that walks to every door and swings it.

use serde_json::{json, Value};

use crate::tools::{name, obj, Tool};

const STYLES: [&str; 12] = [
    "temple",
    "pagoda",
    "teahouse",
    "workshop",
    "cottage",
    "house",
    "townhouse",
    "shop",
    "barn",
    "shed",
    "stall",
    "apartment",
];

const USES: [&str; 19] = [
    "hall",
    "landing",
    "living",
    "kitchen",
    "great_room",
    "dining",
    "bedroom",
    "small_bedroom",
    "bath",
    "closet",
    "study",
    "pantry",
    "shop",
    "workshop",
    "store",
    "barn",
    "shrine",
    "tearoom",
    "empty",
];

/// What a room can be, and null to give it back to the rules.
fn uses() -> Vec<Option<&'static str>> {
    USES.iter().map(|u| Some(*u)).chain([None]).collect()
}

fn num(lo: f64, hi: f64, what: &str) -> Value {
    json!({"type":"number","minimum":lo,"maximum":hi,"description":what})
}

fn int(lo: i64, hi: i64, what: &str) -> Value {
    json!({"type":"integer","minimum":lo,"maximum":hi,"description":what})
}

fn pick(of: &[&str], what: &str) -> Value {
    json!({"type":"string","enum":of,"description":what})
}

fn yes(what: &str) -> Value {
    json!({"type":"boolean","description":what})
}

fn xy(what: &str) -> Value {
    json!({"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":-20000,"maximum":20000},"description":what})
}

fn construction(what: &str) -> Value {
    json!({"type":["string","null"],"enum":["joinery","timber_frame","stone","industrial","adobe","hull","own",null],
           "description":format!("{what}: joinery is East Asian timber, industrial brick and steel, adobe clay, hull metal plates (only hull has an interior of its own). own keeps its own look in a world with a style; null follows the world.")})
}

/// What both making tools take besides their own settings.
fn common(mut own: Value, what: &str) -> Value {
    let p = own.as_object_mut().expect("an object of properties");
    let (ids, more) = if what == "it" {
        (
            r"^[A-Za-z0-9_-]{1,32}(\.[0-9]{1,3})?$",
            " market.3 changes house 3 of the town market.",
        )
    } else {
        ("^[A-Za-z0-9_-]{1,32}$", "")
    };
    p.insert("id".into(), json!({"type":"string","pattern":ids,"description":format!("A name you choose for {what}. The same id again changes that one.{more}")}));
    p.insert(
        "world".into(),
        name("Editable world (default the only one, or a new one called World)."),
    );
    p.insert(
        "remove".into(),
        yes("Take it away. What you did to it by hand is asked about first."),
    );
    p.insert(
        "preview".into(),
        yes("Only say what would change and what would clash."),
    );
    p.insert("resolve".into(), json!({"type":"object","maxProperties":200,"additionalProperties":{"type":"string"},"description":"Answers to conflicts: id to choice."}));
    own
}

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("buildings", n, d, s);
    vec![
        t("building_make", "Make or change one building: temple, pagoda, teahouse, workshop, cottage, house, townhouse, shop, barn, shed, stall or apartment block, with walls, posts, doors that turn on their hinges, windows, stairs and a tiled roof, and inside it, if asked, rooms with furniture. Say only what matters; the style fills in the rest. Send the same id with one setting to change it: other settings, posts that stay and everything moved, painted or reshaped by hand are kept. If the change would undo handwork it writes nothing and returns conflicts to answer. Example: {\"id\":\"temple\",\"style\":\"temple\",\"at\":[0,0],\"bays\":3}, later {\"id\":\"temple\",\"bays\":5}. Furnish a house: {\"id\":\"home\",\"inside\":\"furnished\"}.",
          obj(common(json!({"style":pick(&STYLES, "Default house."),"at":xy("Middle of the building, x and y in metres."),"turn":num(-360.0, 360.0, "Degrees. 0 has its front towards -Y."),"toward":xy("Turn the front to this place instead."),
                     "bays":{"description":"How many bays (spaces between posts) along the front, or [front, depth].","anyOf":[int(1, 40, "Along the front."),{"type":"array","minItems":2,"maxItems":2,"items":int(1, 40, "Bays.")}]},
                     "storeys":int(1, 12, "Floors."),"bay":num(1.2, 8.0, "Width of a bay in metres."),"height":num(2.0, 8.0, "Metres from floor to floor."),"plinth":num(0.0, 4.0, "Height of the floor above the ground; steps follow."),
                     "roof":pick(&["gable","hip","hipgable","shed","flat"], "Shape of the roof."),"ridge":pick(&["along","across"], "Gable to the side or to the front."),"pitch":num(3.0, 70.0, "Roof slope in degrees."),"eave":num(0.05, 5.0, "How far the roof reaches past the wall."),
                     "curve":num(0.0, 0.7, "Sag of the roof."),"lift":num(0.0, 3.0, "How far its corners turn up, in metres."),"cover":pick(&["barrel","plain","shingle","thatch","cloth","sheet","plate"], "Roof covering."),
                     "walls":pick(&["lattice","plaster","plank","brick","stone","open","adobe","panel"], "What fills the walls."),"door":pick(&["lattice","plank","panel","barn","steel","hatch"], "Kind of door."),"window":pick(&["lattice","casement","shutter","sash","shop","grid","deep","porthole"], "Kind of window."),
                     "construction":construction("What it is made of and how. Its outline, storeys, the layout of its rooms and its doors stay. Thicker walls take from the rooms and windows change their form; the reply says how much, and which window no longer fits"),
                     "glazed":num(0.0, 1.0, "Share of bays with a window."),"porch":pick(&["none","front","around"], "Covered walk."),"porch_depth":num(0.6, 6.0, "Metres."),"inset":num(-0.8, 3.0, "How far each upper floor steps in; negative juts out."),"chimney":yes("A chimney."),
                     "inside":pick(&["none","rooms","furnished"], "What is indoors: nothing (default), rooms with walls, doors, floors, ceilings and stairs, or those with furniture. The reply names every room."),
                     "rooms":{"type":"object","maxProperties":200,"additionalProperties":{"enum":uses()},"description":"What a room is used for, by the name the reply gives it, as floor.room: {\"1.1_0\":\"study\"}. null gives it back to the rules. Needs inside."},
                     "openings":{"type":"object","maxProperties":200,"additionalProperties":{"enum":["door","window","blank","open",null]},"description":"What one bay holds, as side.floor.bay with bays counted from the middle: {\"front.1.0\":\"door\",\"left.1.-1\":\"blank\"}. null gives it back to the rules."},
                     "colors":{"type":"object","additionalProperties":false,"description":"#rrggbb for each.","properties":{"wood":{"type":["string","null"]},"wall":{"type":["string","null"]},"roof":{"type":["string","null"]},"door":{"type":["string","null"]},"stone":{"type":["string","null"]},"trim":{"type":["string","null"]}}},
                     "ajar":num(0.0, 110.0, "How far the doors stand open, degrees."),"lit":num(0.0, 1.0, "Share of windows with light behind them."),
                     "join":json!({"type":"string","maxLength":80,"description":"Stand against something, instead of at: bridge1.to (the end of a bridge) or house.right (also left, back)."}),
                     "level":num(-5000.0, 5000.0, "Height of the ground under it (default the land or floor there)."),"collision":yes("Also make simple closed boxes for games and simulations, hidden in renders."),"detail":pick(&["full","light"], "light joins its parts into a few meshes.")}), "it"), &["id"]))
            .timeout(600),
        t("town_make", "Make or change a small town, village, market square, farm or block of flats: streets that follow the land, houses in lots along them, a square with stalls and a well, benches, lamps, fences and carts. Every building is varied and stands level on uneven ground. More houses leave the ones there are in place, one lot can be changed by its number, and things moved by hand stay. Example: {\"id\":\"town\",\"layout\":\"market\",\"look\":\"old_town\",\"houses\":12}, later {\"id\":\"town\",\"lots\":{\"3\":{\"style\":\"shop\",\"storeys\":3}}}.",
          obj(common(json!({"layout":pick(&["street","crossroads","market","courtyard","apartments"], "Default street. courtyard is a farm round a yard."),"look":pick(&["village","old_town","temple_town","farm"], "Which buildings it has."),
                     "construction":construction("How every building in it is made"),
                     "styles":{"type":"array","minItems":1,"maxItems":12,"items":{"type":"string","enum":STYLES},"description":"Only these buildings."},
                     "at":xy("Middle of the town (default 0, 0)."),"turn":num(-360.0, 360.0, "Degrees. 0 has the way in from -Y (street: along X)."),"houses":int(1, 60, "How many."),"street":num(2.0, 20.0, "Width of the street in metres."),
                     "bend":num(0.0, 1.0, "How much the street winds."),"gap":num(0.0, 30.0, "Metres between houses."),"setback":num(0.6, 20.0, "Metres from the street to the houses."),"square":num(10.0, 120.0, "Side of the square or yard."),"stalls":int(0, 24, "Market stalls."),
                     "things":yes("Benches, lamps, carts and so on (default true)."),"lit":num(0.0, 1.0, "Share of windows with light behind them."),
                     "inside":pick(&["none","rooms","furnished"], "Rooms, or rooms with furniture, in every building that has walls. Slower: ask for it when the camera goes indoors."),
                     "lots":{"type":"object","maxProperties":80,"additionalProperties":{"type":["object","null"]},"description":"Change one lot by its number, with what building_make takes: {\"3\":{\"style\":\"barn\",\"bays\":4}}. style none leaves it empty."},
                     "detail":pick(&["light","full"], "full makes every window and post an object.")}), "the town"), &["id"]))
            .timeout(900),
        t("building_check", "Test buildings and towns as someone who lives there: walks from the way in to every door, swings each door through its arc, goes through every room and up the stairs of buildings with rooms, looks through every window and doorway for things across it, finds furniture and your own objects that hang in the air, and posts out of line. Says what is in the way, by name. For one building it also gives its sockets: landing, door, sides and eave corners, where bridges, lanterns or more buildings join. Example: {\"id\":\"town\"}.",
          obj(json!({"world":name("Editable world (default the only one)."),"id":name("A building, a town, or a lot such as town.3 (default all)."),"from":xy("Start walking here, outside the buildings (default the way in; leave it out unless asked).")}), &[]))
            .read_only().timeout(600),
    ]
}
