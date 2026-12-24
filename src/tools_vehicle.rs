//! Vehicles toolset: a rig for any wheeled model, or a ready car, van or truck;
//! driving along a route with wheels that roll and steer; traffic on streets.

use serde_json::{json, Value};

use crate::tools::{name, obj, vec3, Tool};

fn num(lo: f64, hi: f64, desc: &str) -> Value {
    json!({"type":"number","minimum":lo,"maximum":hi,"description":desc})
}

fn int(lo: i64, hi: i64, desc: &str) -> Value {
    json!({"type":"integer","minimum":lo,"maximum":hi,"description":desc})
}

fn points() -> Value {
    json!({"type":"array","minItems":2,"maxItems":512,"items":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number"}},
           "description":"The route: [x, y] places in world meters. Bends are rounded."})
}

pub fn tools() -> Vec<Tool> {
    let v = |n, d, s| Tool::new("vehicles", n, d, s);
    vec![
        v("vehicle_rig", "Get a vehicle ready to drive. Either make a simple finished car, van or truck (kind), or rig your own model: name the body meshes and each wheel mesh. Your model does not move; it gets one control for the whole vehicle, one for the body on its springs and one for each wheel. Then use vehicle_drive.",
          obj(json!({"name":name("Name of the vehicle's main control."),"kind":{"type":"string","enum":["car","van","truck"],"description":"Make a ready vehicle in real size, facing -Y."},
                     "color":{"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":1},"description":"Paint of a ready vehicle."},
                     "body":{"type":"array","minItems":1,"maxItems":500,"items":name("Mesh."),"description":"Your model: every mesh that is not a wheel."},
                     "wheels":{"type":"array","minItems":2,"maxItems":12,"items":name("Mesh."),"description":"Your model: one mesh for each wheel, standing upright and straight."},
                     "front":{"type":"string","enum":["x","-x","y","-y"],"description":"Your model: the way it faces (default -y). The wheels at that end steer."},
                     "location":vec3("Put it here (the ground under its middle)."),"heading_deg":num(-360.0, 360.0, "Turn about Z; 0 faces -Y.")}), &["name"])),
        v("vehicle_drive", "Drive a vehicle from vehicle_rig along points or a curve. It speeds up, slows for bends and brakes at the end; the back wheels cut the corner, each front wheel steers by its own angle, every wheel rolls exactly as far as it travels, and the body leans and dips on its springs. With ground, every tyre follows the terrain. Writes plain keys, so it renders and exports anywhere. Drive again to replace the keys.",
          obj(json!({"vehicle":name("Vehicle from vehicle_rig."),"points":points(),"curve":name("A curve object to follow instead (such as a road's centre line)."),
                     "ground":name("Terrain or road mesh to drive on (default: flat, at the vehicle's height)."),"speed_kmh":num(1.0, 400.0, "Top speed (default 50)."),
                     "start":int(-100_000, 1_000_000, "First frame (default: scene start)."),"loop":{"type":"boolean","description":"The route is a closed circuit."},"laps":int(1, 100, "Times around a loop."),
                     "from_rest":{"type":"boolean","description":"Pull away from standing (default true, false on a loop)."},"stop_at_end":{"type":"boolean","description":"Brake to a stop (default true, false on a loop)."},
                     "cornering_g":num(0.05, 2.0, "Sideways force allowed in bends: 0.2 gentle, 0.35 normal, 0.8 racing."),"acceleration":num(0.2, 30.0, "m/s2 (default 3)."),
                     "braking":num(0.2, 30.0, "m/s2 (default 4.5)."),"softness":num(0.0, 3.0, "How much the body moves on its springs (default 1, 0 is stiff)."),
                     "set_timeline":{"type":"boolean","description":"Lengthen the scene to fit the drive (default true)."}}), &["vehicle"])).timeout(1800),
        v("traffic_new", "Fill streets or a road with moving cars and vans that keep their distance, slow for bends and never touch. city: they drive around the blocks of a city from city_new. points or curve: lanes along your own road, in both directions. Same seed, same traffic. Reports the smallest gap between any two.",
          obj(json!({"name":name("Collection name."),"city":name("Name of a city from city_new."),"points":points(),"curve":name("A curve object as the road's centre line."),
                     "ground":name("Terrain or road mesh to drive on."),"loop":{"type":"boolean","description":"points or curve: a closed circuit."},
                     "count":int(1, 300, "Vehicles (default 40). Fewer appear when the lanes are full."),"kinds":{"type":"array","minItems":1,"maxItems":16,"items":{"type":"string","enum":["car","van","truck"]},"description":"Mix to draw from; repeat a kind to make it more common."},
                     "speed_kmh":num(5.0, 200.0, "Usual top speed (default 40)."),"side":{"type":"string","enum":["right","left"],"description":"Side of the road (default right)."},
                     "lanes":int(1, 5, "Lanes each way (default 1)."),"lane_width":num(2.2, 10.0, "Meters (default 3.5)."),"both_ways":{"type":"boolean","description":"Traffic in both directions (default true)."},
                     "start":int(-100_000, 1_000_000, "First frame."),"frames":int(2, 5000, "Frames to move (default: to the scene's end)."),"seed":int(0, 2_147_483_647, "Another number, other traffic.")}), &["name"])).timeout(1800),
    ]
}
