//! Space toolset: scenes from a ship's antenna to a galaxy, at true size.
//!
//! Every place has an exact position in whole nanometers (see `space`). Blender
//! gets what is left after the shot's origin has been taken off, so what the
//! camera is near is held to a fraction of a micrometer. Artists work on the
//! objects that hang from a place: their numbers and keys are never rewritten.
//! A place they moved by hand is read back into its true position.

use std::time::Duration;

use serde_json::{json, Value};

use crate::space::{
    self as sp, about, meters3, Cut, Orbit, Path, Place, Quat, Space, Spin, Stop, ROOT, V3,
};
use crate::tools::{name, obj, simple, Outcome, Session, Tool};

/// A smallest step in Blender above this is worth a warning, in meters.
const COARSE: f64 = 1e-4;

fn num(lo: f64, hi: f64, what: &str) -> Value {
    json!({"type":"number","minimum":lo,"maximum":hi,"description":what})
}

fn long(what: &str) -> Value {
    json!({"anyOf":[{"type":"number"},{"type":"string","minLength":1,"maxLength":60}],"description":what})
}

fn long3(what: &str) -> Value {
    json!({"type":"array","minItems":3,"maxItems":3,"items":{"anyOf":[{"type":"number"},{"type":"string","minLength":1,"maxLength":60}]},"description":what})
}

fn turn(what: &str) -> Value {
    json!({"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":-36000,"maximum":36000},"description":what})
}

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("space", n, d, s);
    let place = |what: &str| name(what);
    vec![
        t("space_place", "Make or change a place in a scene of any size, exact to a nanometer: a star, a planet, a port, a ship, an antenna tip. A place sits in another and moves with it; objects given to it keep their own numbers inside it, in Blender's precision (0.03 mm steps at 300 m), so give what needs less its own place. Lengths are meters, or text such as \"1 mm\", \"384400 km\", \"1.2 au\", \"4 ly\". What you leave out stays. Then call space_origin on the place the camera is near. Example: {\"name\":\"Port\",\"in\":\"Planet\",\"ground\":{\"latitude\":12,\"longitude\":40},\"objects\":[\"Quay\",\"Ship\"]}.",
          obj(json!({"name":place("The place."),"in":place("The place it is in (default universe). Changing it keeps the true position."),
                     "at":long3("Where, measured in the place it is in."),"move_by":long3("Go this much farther, along the axes of the place it is in. Exact at any distance."),
                     "rotation_deg":turn("Degrees."),"scale":json!({"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":1e-6,"maximum":1e6},"description":"For its objects only. Places in it are not stretched."}),
                     "radius":long("Makes it a round body, so others can stand on its ground."),
                     "ground":obj(json!({"latitude":num(-90.0, 90.0, "Degrees north."),"longitude":num(-360.0, 360.0, "Degrees east."),"height":long("Above the ground (default 0)."),"heading_deg":num(-360.0, 360.0, "Turned from north, clockwise (default 0).")}), &["latitude","longitude"]),
                     "orbit":obj(json!({"radius":long("Half the long axis."),"period":long("Seconds, or text such as \"27.3 d\", \"90 min\", \"1 y\"."),"eccentricity":num(0.0, 0.99, "0 is a circle."),"phase_deg":num(-360.0, 360.0, "Where it starts."),"tilt_deg":num(-180.0, 180.0, "Of the orbit."),"node_deg":num(-360.0, 360.0, "Which way it tilts.")}), &["radius","period"]),
                     "spin":obj(json!({"period":long("Time of one turn. Negative turns the other way."),"axis":turn("Default its own z."),"phase_deg":num(-360.0, 360.0, "Where it starts.")}), &["period"]),
                     "still":{"type":"boolean","description":"Stop its orbit, spin or flight, where it is now."},
                     "objects":{"type":"array","minItems":1,"maxItems":256,"items":name("Object with no parent."),"description":"What belongs here. Children come along."},
                     "stay":{"type":"boolean","description":"Objects stay where they are seen now, instead of keeping their numbers."},
                     "remove":{"type":"boolean","description":"Take the place away. It must be empty."}}), &["name"])),
        t("space_origin", "Choose what Blender's origin is, so that what the camera is near is held to a fraction of a micrometer. Nothing moves in the picture. For a shot that is near one place first and another later, give cuts: the origin changes between two frames, outside the shutter. Also sets how fast true time runs. Example: {\"place\":\"Port\",\"cuts\":[{\"frame\":120,\"place\":\"Moon base\"}]}.",
          obj(json!({"place":place("The place at the origin."),"at":long3("A point in that place (default its middle)."),
                     "cuts":{"type":"array","maxItems":32,"items":obj(json!({"frame":{"type":"integer","minimum":-100000,"maximum":110000,"description":"First frame with this origin."},"place":place("Its place."),"at":long3("A point in it.")}), &["frame","place"]),"description":"Later origins. [] removes them."},
                     "axes":place("Whose axes Blender uses, so which way is up (default the place)."),
                     "time":obj(json!({"start":long("True time at the first frame."),"speed":num(-1e12, 1e12, "Seconds of true time in each second of film (default 1).")}), &[]),
                     "anyway":{"type":"array","maxItems":3,"items":{"type":"string","enum":["loose","simulations","hand_keys"]},"description":"Go on although: loose objects belong to no place, simulations must be baked again, or keys changed by hand are written over."}}), &[])),
        t("space_fly", "Fly a camera, or a place with its objects, through stops in any places, such as from orbit down to a ship's antenna. It ends exactly where you say. The camera can look at a point all the way. Keys go on the place that carries it: your own keys on the camera stay. Example: {\"name\":\"Descent\",\"camera\":\"Shot cam\",\"stops\":[{\"frame\":1,\"place\":\"Planet\",\"at\":[0,0,\"9000 km\"]},{\"frame\":240,\"place\":\"Ship\",\"at\":[4,-6,2]}],\"look_at\":{\"place\":\"Ship\"}}.",
          obj(json!({"name":place("The place that flies."),"camera":name("Camera to carry. Made if missing."),
                     "stops":{"type":"array","minItems":1,"maxItems":64,"items":obj(json!({"frame":{"type":"integer","minimum":-100000,"maximum":110000},"place":place("Where."),"at":long3("Point in it."),"rotation_deg":turn("Turn there, when look_at is not given.")}), &["frame","place"]),"description":"In order of frame."},
                     "ease":{"type":"string","enum":["smooth","linear","approach","leave"],"description":"approach slows down as it comes near, leave speeds up as it goes (default: by the distances)."},
                     "look_at":obj(json!({"place":place("Which."),"at":long3("Point in it.")}), &["place"]),"up":place("Whose z is up in the picture (default the last stop's place).")}), &["name","stops"])),
        t("space_body", "Give a place its surface: a ball of true size, fine where the camera lands and coarser toward the far side, or flat rings around it. Set the place's radius with space_place first. Has longitude and latitude UVs for planet maps. Calling it again remakes the mesh and keeps materials. Example: {\"place\":\"Planet\",\"near\":\"Port\"}.",
          obj(json!({"place":place("A place with a radius."),"near":place("Place on its ground where the surface must be exact (default none: seen from space only)."),
                     "ring":obj(json!({"inner":long("From the middle."),"outer":long("From the middle.")}), &["inner","outer"]),"object":name("Name of the mesh object (default the place's name plus surface or ring).")}), &["place"])),
        t("space_info", "Where every place truly is, what Blender holds for it, its smallest step there, what was moved by hand, and for each camera how many pixels rounding can cost, with the origin that would mend it. Changes nothing.",
          obj(json!({"place":place("Only this one, and what is in it."),"from":place("Measure positions from here (default the place each is in)."),"frame":{"type":"integer","minimum":-100000,"maximum":110000,"description":"Default the current one."}}), &[]))
            .read_only(),
    ]
}

/// The scene as it is now: the record, with everything moved by hand worked in.
struct Now {
    space: Space,
    /// As last written.
    before: Space,
    read: Value,
    by_hand: Vec<String>,
}

fn floats<const N: usize>(v: &Value) -> Option<[f64; N]> {
    let a = v.as_array()?;
    let mut out = [0.0; N];
    for (o, x) in out.iter_mut().zip(a) {
        *o = x.as_f64()?;
    }
    (a.len() == N).then_some(out)
}

fn read(sess: &mut Session) -> Result<Now, String> {
    let read = sess
        .bridge
        .call("space_read", json!({}), Duration::from_secs(120))?;
    let before = match read["record"].as_str() {
        Some(t) => Space::load(&serde_json::from_str(t).map_err(|_| {
            "the record of true positions in this file is damaged; restore a checkpoint or an earlier save"
        })?)?,
        None => Space::default(),
    };
    let mut space = before.clone();
    let mut by_hand: Vec<String> = Vec::new();
    for (id, a) in read["anchors"].as_object().into_iter().flatten() {
        let Some(p) = before.places.get(id) else {
            continue;
        };
        // From the axes of the place it is in to Blender's.
        let f = before.span.0 as f64;
        let cut = &before.origins[0];
        let view = before.shown(&p.parent, ([0; 3], Quat::ID), cut, f).1;
        let q = space.places.get_mut(id).unwrap();
        if let Some(d) = floats::<3>(&a["moved"]) {
            q.at = sp::add(p.at, sp::from_meters(view.back().turn(d)));
        }
        if let Some(c) = floats::<4>(&a["turned"]) {
            let spin = p.turn.back().then(before.local(id, f).1);
            q.turn = view.back().then(Quat(c).unit()).then(spin.back());
        }
        if let Some(s) = floats::<3>(&a["scaled"]) {
            q.scale = s;
        }
        if ["moved", "turned", "scaled", "keys"]
            .iter()
            .any(|k| !a[k].is_null())
        {
            by_hand.push(id.clone());
        }
    }
    space.clock.fps = read["fps"].as_f64().unwrap_or(24.0);
    let (start, end) = (
        read["start"].as_i64().unwrap_or(1),
        read["end"].as_i64().unwrap_or(250),
    );
    if read["record"].is_null() {
        space.clock.frame0 = start as f64;
    }
    space.span = (start, end.max(start));
    let s = read["shutter"].as_f64().unwrap_or(0.5);
    space.gap = match (read["blur"] == true, read["shutter_position"].as_str()) {
        (true, Some("START")) => (1.0 + s) / 2.0,
        (true, Some("END")) => (1.0 - s) / 2.0,
        _ => 0.5,
    };
    if space.origins.len() == 1 || !(0.03..=0.97).contains(&space.gap) {
        space.gap = 0.5;
    }
    Ok(Now {
        space,
        before,
        read,
        by_hand,
    })
}

fn listed(v: &Value) -> String {
    v.as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .take(8)
        .collect::<Vec<_>>()
        .join(", ")
}

/// Write what changed, all of it or nothing. `extra` is what else the write must do.
fn write(sess: &mut Session, now: &Now, extra: Value, anyway: &[&str]) -> Result<Value, String> {
    let s = &now.space;
    s.check()?;
    let r = &now.read;
    if r["unit"].as_f64().is_some_and(|u| (u - 1.0).abs() > 1e-6) {
        return Err("this scene's unit scale is not 1, so Blender's numbers are not meters; set unit_settings.scale_length to 1 first".into());
    }
    if s.origins.len() > 1 && r["blur"] == true && r["shutter"].as_f64().unwrap_or(0.5) > 0.94 {
        return Err("motion blur leaves the shutter open from one frame to the next, so there is no moment to change the origin in; use a shutter of at most 0.94, or no cuts".into());
    }
    let mut places = Vec::new();
    for (id, p) in s.places.iter().filter(|(_, p)| p.shown) {
        let row = s.row(id);
        let old = now.before.places.get(id);
        let anchor = &r["anchors"][id];
        let same = old.is_some_and(|o| o.shown && o.scale == p.scale) && now.before.row(id) == row;
        if same && !anchor.is_null() {
            continue;
        }
        if old.is_some() && anchor.is_null() && extra["into"] != json!(id) {
            continue; // someone deleted its marker: it is not put back unasked
        }
        if anchor["keys"] == true && !anyway.contains(&"hand_keys") {
            return Err(format!("the keys on {} (place {id}) were changed by hand, and this would write over them. To keep that motion, key the objects inside the place instead; to give it up, call space_origin with anyway [\"hand_keys\"]. Nothing was changed.", anchor["object"]));
        }
        let mut o =
            json!({"id": id, "at": sp::loose(row.rest.0), "turn": row.rest.1.0, "scale": p.scale});
        if !row.keys.is_empty() {
            o["keys"] = json!({
                "frames": row.keys.iter().map(|k| k.0).collect::<Vec<_>>(),
                "at": row.keys.iter().flat_map(|k| sp::loose(k.1 .0)).collect::<Vec<_>>(),
                "turn": row.keys.iter().flat_map(|k| k.1 .1 .0).collect::<Vec<_>>(),
                "hold": row.keys.iter().enumerate().filter(|(_, k)| k.2).map(|(i, _)| i).collect::<Vec<_>>(),
            });
        }
        places.push(o);
    }
    let mut next = s.clone();
    next.revision = now.before.revision + 1;
    let mut args = json!({"expected": now.before.revision, "record": next.save().to_string(), "places": places});
    if let (Some(a), Value::Object(e)) = (args.as_object_mut(), extra) {
        a.extend(e);
    }
    sess.bridge
        .call("space_write", args, Duration::from_secs(600))
}

/// Largest single-precision step among the coordinates, in meters.
fn step(v: V3) -> f64 {
    sp::loose(v).into_iter().map(sp::step32).fold(0.0, f64::max)
}

fn describe(s: &Space, id: &str, frame: f64) -> Value {
    let p = &s.places[id];
    let here = ([0; 3], Quat::ID);
    let seen = s.shown(id, here, s.cut(frame), frame).0;
    let mut o = json!({"place": id, "in": p.parent, "at_m": meters3(s.local(id, frame).0),
        "from_origin": about(sp::size(seen)), "smallest_step_in_blender": about((step(seen) * 1e9).ceil() as i128)});
    let mut set = |k: &str, on: bool| {
        if on {
            o["moves"] = json!(k);
        }
    };
    set("spins", p.spin.is_some());
    set("orbits", p.orbit.is_some());
    set("flies", p.path.is_some());
    if p.radius > 0 {
        o["radius"] = json!(about(p.radius));
    }
    o
}

fn coarse(s: &Space, id: &str, frame: f64) -> Option<String> {
    let seen = s.shown(id, ([0; 3], Quat::ID), s.cut(frame), frame).0;
    (step(seen) > COARSE).then(|| {
        format!("{id} is {} from Blender's origin, where nothing smaller than {} can be told apart. Before working on it or showing it close, call space_origin {{\"place\":\"{id}\"}}.", about(sp::size(seen)), about((step(seen) * 1e9) as i128))
    })
}

fn euler(v: &Value) -> Option<Quat> {
    floats::<3>(v).map(Quat::euler)
}

fn names(v: &Value) -> Vec<&str> {
    v.as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .collect()
}

pub fn run(sess: &mut Session, tool: &str, args: &Value) -> Result<Outcome, String> {
    let mut now = read(sess)?;
    let frame = now.read["frame"].as_f64().unwrap_or(1.0);
    let mut out = match tool {
        "space_place" => place(sess, &mut now, args, frame)?,
        "space_origin" => origin(sess, &mut now, args, frame)?,
        "space_fly" => fly(sess, &mut now, args)?,
        "space_body" => body(sess, &mut now, args)?,
        _ => info(&now, args, frame)?,
    };
    if !now.by_hand.is_empty() {
        out["moved_by_hand"] = json!(now.by_hand);
        if tool != "space_info" {
            out["note"] = json!(
                "Places somebody moved in Blender kept that: their true positions follow it."
            );
        }
    }
    Ok(simple(out))
}

fn ground(s: &Space, parent: &str, g: &Value) -> Result<(V3, Quat), String> {
    let r = s.places.get(parent).map_or(0, |p| p.radius);
    if r == 0 {
        return Err(format!("{parent} has no radius, so it has no ground; give it one with space_place {{\"name\":\"{parent}\",\"radius\":\"6371 km\"}}"));
    }
    let h = g.get("height").map_or(Ok(0), |v| sp::length(v, "height"))?;
    let (lat, lon) = (
        g["latitude"].as_f64().unwrap_or(0.0),
        g["longitude"].as_f64().unwrap_or(0.0),
    );
    let head = g["heading_deg"].as_f64().unwrap_or(0.0);
    // +z up, +y north, +x east, then turned by the heading.
    let q = Quat::axis([0.0, 0.0, 1.0], lon + 90.0)
        .then(Quat::axis([1.0, 0.0, 0.0], 90.0 - lat))
        .then(Quat::axis([0.0, 0.0, 1.0], -head));
    Ok((q.turn_exact([0, 0, r + h]), q))
}

fn place(sess: &mut Session, now: &mut Now, a: &Value, frame: f64) -> Result<Value, String> {
    let id = a["name"].as_str().unwrap_or_default().to_string();
    if id == ROOT {
        return Err("universe is what everything is in; it can't be changed".into());
    }
    let s = &mut now.space;
    let old = s.places.get(&id).cloned();
    let was = old
        .as_ref()
        .map(|_| s.shown(&id, ([0; 3], Quat::ID), s.cut(frame), frame).0);
    if a["remove"] == true {
        s.places
            .remove(&id)
            .ok_or_else(|| format!("no place named {id:?}"))?;
        let inside: Vec<&String> = s
            .places
            .iter()
            .filter(|(_, p)| p.parent == id)
            .map(|(n, _)| n)
            .collect();
        if !inside.is_empty() {
            return Err(format!("{id} still has places in it: {inside:?}"));
        }
        if s.origins.iter().any(|c| c.place == id) || s.axes == id {
            return Err(format!(
                "{id} is the shot's origin; choose another with space_origin first"
            ));
        }
        write(sess, now, json!({"remove": [id]}), &[])?;
        return Ok(json!({"removed": id}));
    }
    let parent = a["in"].as_str();
    if let Some(p) = parent {
        s.known(p)?;
        if s.has(&id) && s.inside(p, &id) {
            return Err(format!("{p} is inside {id}"));
        }
    }
    let mut p = old
        .clone()
        .unwrap_or_else(|| Place::new(parent.unwrap_or(ROOT)));
    if let Some(to) = parent.filter(|to| *to != p.parent) {
        if p.orbit.is_some() || p.path.is_some() {
            return Err(format!(
                "{id} moves around in {}; call it with still first, or make a new place",
                p.parent
            ));
        }
        let from = p.parent.clone();
        (p.at, p.turn) = s.seen(&from, (p.at, p.turn), to, frame);
        p.parent = to.into();
    }
    if a["still"] == true {
        (p.at, p.turn) = s.local(&id, frame);
        (p.orbit, p.spin, p.path) = (None, None, None);
    }
    if let Some(v) = a.get("radius") {
        p.radius = sp::length(v, "radius")?;
        if p.radius <= 0 {
            return Err("radius must be more than 0".into());
        }
    }
    if let Some(g) = a.get("ground") {
        if a.get("at").is_some() || a.get("rotation_deg").is_some() {
            return Err("give either ground, or at and rotation_deg".into());
        }
        (p.at, p.turn) = ground(s, &p.parent, g)?;
    }
    if let Some(v) = a.get("at") {
        p.at = sp::vector(v, "at")?;
    }
    if let Some(q) = euler(&a["rotation_deg"]) {
        p.turn = q;
    }
    if let Some(v) = floats::<3>(&a["scale"]) {
        p.scale = v;
    }
    if let Some(o) = a.get("orbit") {
        let f = |k: &str| o[k].as_f64().unwrap_or(0.0);
        p.orbit = Some(Orbit {
            radius: sp::length(&o["radius"], "orbit radius")?,
            period: sp::duration(&o["period"], "orbit period")?,
            eccentricity: f("eccentricity"),
            phase: f("phase_deg"),
            tilt: f("tilt_deg"),
            node: f("node_deg"),
        });
        if p.orbit
            .as_ref()
            .is_some_and(|o| o.period <= 0 || o.radius <= 0)
        {
            return Err("an orbit needs a radius and a period above 0".into());
        }
    }
    if let Some(o) = a.get("spin") {
        let t = sp::duration(&o["period"], "spin period")?;
        let axis = floats::<3>(&o["axis"]).unwrap_or([0.0, 0.0, 1.0]);
        if t == 0 || sp::norm(axis) == 0.0 {
            return Err("a spin needs a period and an axis that are not 0".into());
        }
        let back = if t < 0 { -1.0 } else { 1.0 };
        p.spin = Some(Spin {
            period: t.abs(),
            axis: axis.map(|v| v * back),
            phase: o["phase_deg"].as_f64().unwrap_or(0.0) * back,
        });
    }
    let by = a
        .get("move_by")
        .map(|v| sp::vector(v, "move_by"))
        .transpose()?;
    if let Some(d) = by {
        if p.path.is_some() {
            return Err(format!(
                "{id} flies along stops; move a stop with space_fly, or call it with still first"
            ));
        }
        p.at = sp::add(p.at, d);
    }
    if p.at.iter().any(|v| v.abs() >= sp::MAX) {
        return Err("that is farther than 1.3e27 m".into());
    }
    s.places.insert(id.clone(), p);
    let mut extra = json!({"into": id});
    let objects = names(&a["objects"]);
    if !objects.is_empty() {
        extra["hang"] = json!(objects);
        extra["stay"] = json!(a["stay"] == true);
    }
    let wrote = write(sess, now, extra, &[])?;
    let s = &now.space;
    let mut r = describe(s, &id, frame);
    r["marker"] = wrote["places"][&id]["object"].clone();
    if old.is_none() {
        r["made"] = json!(true);
    }
    if !objects.is_empty() {
        r["objects"] = json!(objects);
    }
    if let Some(d) = by {
        r["moved_by"] = json!(d.map(about));
        // Seen from the origin the place itself may be: then everything else moved, and that is measured by the record.
        let is = s.shown(&id, ([0; 3], Quat::ID), s.cut(frame), frame).0;
        let held = |v: V3| sp::loose(v).map(|x| f64::from(x as f32));
        let (x, y) = (held(was.unwrap_or(is)), held(is));
        let went = |a: [f64; 3], b: [f64; 3]| [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
        let stored = went(x, y);
        let nm = |m: f64| about((m * 1e9).round() as i128);
        if s.inside(&s.cut(frame).place, &id) {
            r["note"] = json!(format!("The shot's origin is in {id}, so in Blender it stays and everything outside it moved the other way."));
        } else {
            r["moved_in_blender"] = json!(nm(sp::norm(stored)));
            let off = sp::norm(went(sp::loose(sp::sub(is, was.unwrap_or(is))), stored));
            if off > 0.01 * sp::norm(sp::loose(d)) {
                r["warning"] = json!(format!("The true position moved by exactly that. What Blender shows of the move from this origin is off by {}. {}", nm(off), coarse(s, &id, frame).unwrap_or_default()));
            }
        }
    } else if let Some(w) = coarse(s, &id, frame).filter(|_| !objects.is_empty()) {
        r["warning"] = json!(w);
    }
    if let Some(w) = wrote["shifted_m"].as_f64().filter(|m| *m > 1e-6) {
        r["stayed_within"] = json!(about((w * 1e9) as i128));
    }
    Ok(r)
}

fn origin(sess: &mut Session, now: &mut Now, a: &Value, frame: f64) -> Result<Value, String> {
    let anyway = names(&a["anyway"]);
    let s = &mut now.space;
    let at = |v: &Value| match v.get("at") {
        Some(p) => sp::vector(p, "at"),
        None => Ok([0; 3]),
    };
    if let Some(p) = a["place"].as_str() {
        s.known(p)?;
        s.origins[0] = Cut {
            frame: i64::MIN,
            place: p.into(),
            at: at(a)?,
        };
        s.axes = p.into();
    } else if a.get("at").is_some() {
        return Err("at needs place".into());
    }
    if let Some(p) = a["axes"].as_str() {
        s.known(p)?;
        s.axes = p.into();
    }
    if let Some(cuts) = a["cuts"].as_array() {
        s.origins.truncate(1);
        for c in cuts {
            let p = c["place"].as_str().unwrap_or_default();
            s.known(p)?;
            s.origins.push(Cut {
                frame: c["frame"].as_i64().unwrap_or(0),
                place: p.into(),
                at: at(c)?,
            });
        }
        s.origins.sort_by_key(|c| c.frame);
        if s.origins.windows(2).any(|w| w[0].frame == w[1].frame) {
            return Err("two cuts on the same frame".into());
        }
    }
    if let Some(t) = a.get("time") {
        if let Some(v) = t.get("start") {
            s.clock.start = sp::duration(v, "time start")?;
            s.clock.frame0 = s.span.0 as f64;
        }
        if let Some(v) = t["speed"].as_f64() {
            s.clock.speed = v;
        }
    }
    let shifts = s.origins != now.before.origins || s.axes != now.before.axes;
    let r = &now.read;
    let first = &now.before.origins[0];
    let rest = |s: &Space, c: &Cut| s.shown(ROOT, ([0; 3], Quat::ID), c, s.span.0 as f64);
    let moves = shifts
        && (now.space.origins.len() > 1
            || now.before.origins.len() > 1
            || rest(&now.before, first) != rest(&now.space, &now.space.origins[0]));
    if moves && now.before.revision > 0 {
        let n = r["loose_count"].as_u64().unwrap_or(0);
        if n > 0 && !anyway.contains(&"loose") {
            return Err(format!("{n} objects belong to no place and would be left behind when the origin moves: {}. Give them to a place with space_place objects (stay true keeps them where they are), or add anyway [\"loose\"]. Nothing was changed.", listed(&r["loose"])));
        }
        if r["simulated"].as_array().is_some_and(|v| !v.is_empty())
            && !anyway.contains(&"simulations")
        {
            return Err(format!("these are simulated in Blender's own coordinates, so a move of the origin throws off what was baked: {}. Bake after choosing the origin, or add anyway [\"simulations\"] and bake again. Nothing was changed.", listed(&r["simulated"])));
        }
    }
    write(sess, now, json!({}), &anyway)?;
    let s = &now.space;
    let mut warn = Vec::new();
    if moves
        && r["world_textures"]
            .as_array()
            .is_some_and(|v| !v.is_empty())
    {
        warn.push(format!("These materials use world positions, so their pattern slides when the origin moves: {}. Use object coordinates in them.", listed(&r["world_textures"])));
    }
    let mut o = json!({"origins": s.origins.iter().map(|c| {
            let mut o = json!({"place": c.place, "at_m": meters3(c.at)});
            if c.frame > i64::MIN { o["from_frame"] = json!(c.frame); }
            o
        }).collect::<Vec<_>>(), "axes": s.axes});
    if s.clock.speed != 1.0 || s.clock.start != 0 {
        o["time"] = json!({"start_s": sp::meters(s.clock.start), "speed": s.clock.speed});
    }
    let far: Vec<Value> = r["anchors"]
        .as_object()
        .into_iter()
        .flatten()
        .filter(|(id, v)| v["holds"].as_u64().unwrap_or(0) > 0 && s.places.contains_key(*id))
        .filter_map(|(id, _)| {
            let seen = s.shown(id, ([0; 3], Quat::ID), s.cut(frame), frame).0;
            (step(seen) > COARSE).then(|| json!({"place": id, "from_origin": about(sp::size(seen)), "smallest_step_in_blender": about((step(seen) * 1e9) as i128)}))
        })
        .take(12)
        .collect();
    if !far.is_empty() {
        o["only_good_from_afar"] = json!(far);
    }
    if !warn.is_empty() {
        o["warnings"] = json!(warn);
    }
    Ok(o)
}

fn fly(sess: &mut Session, now: &mut Now, a: &Value) -> Result<Value, String> {
    let id = a["name"].as_str().unwrap_or_default().to_string();
    if id == ROOT {
        return Err("universe can't fly".into());
    }
    let s = &mut now.space;
    if s.places
        .get(&id)
        .is_some_and(|p| p.orbit.is_some() || p.spin.is_some())
    {
        return Err(format!(
            "{id} orbits or spins; give the flight a place of its own"
        ));
    }
    let mut stops = Vec::new();
    for v in a["stops"].as_array().into_iter().flatten() {
        let place = v["place"].as_str().unwrap_or_default();
        s.known(place)?;
        stops.push(Stop {
            frame: v["frame"].as_f64().unwrap_or(0.0),
            place: place.into(),
            at: v.get("at").map_or(Ok([0; 3]), |p| sp::vector(p, "at"))?,
            turn: euler(&v["rotation_deg"]).unwrap_or(Quat::ID),
        });
    }
    if stops.windows(2).any(|w| w[0].frame >= w[1].frame) {
        return Err("stops must be in order, each on a later frame".into());
    }
    let aim = match a.get("look_at") {
        Some(v) => {
            let p = v["place"].as_str().unwrap_or_default();
            s.known(p)?;
            Some((
                p.to_string(),
                v.get("at").map_or(Ok([0; 3]), |p| sp::vector(p, "at"))?,
            ))
        }
        None => None,
    };
    let (first, last) = (&stops[0], &stops[stops.len() - 1]);
    let up = a["up"].as_str().unwrap_or(&last.place).to_string();
    s.known(&up)?;
    let depth = |v: &Stop| sp::size(v.at).max(1_000_000_000);
    // What it flies in: the nearest place that holds every stop, so that no
    // larger distance is ever part of the sum.
    let mut home = last.place.clone();
    for p in stops
        .iter()
        .map(|v| &v.place)
        .chain(aim.as_ref().map(|v| &v.0))
    {
        home = s.shared(&home, p).to_string();
    }
    let from = s
        .seen(&first.place, (first.at, Quat::ID), &home, first.frame)
        .0;
    let to = s
        .seen(&last.place, (last.at, Quat::ID), &home, last.frame)
        .0;
    let near = depth(first).min(depth(last));
    let ease = a["ease"].as_str().unwrap_or_else(|| {
        if sp::size(sp::sub(from, to)) / near < 1000 {
            "smooth"
        } else if depth(last) <= depth(first) {
            "approach"
        } else {
            "leave"
        }
    });
    let mut p = s
        .places
        .get(&id)
        .cloned()
        .unwrap_or_else(|| Place::new(&home));
    p.parent = home;
    let (f0, f1, end) = (first.frame, last.frame, (last.place.clone(), last.at));
    p.path = Some(Path {
        ease: ease.into(),
        aim,
        up,
        near,
        stops,
    });
    s.places.insert(id.clone(), p);
    s.check()?;
    let mut extra = json!({"into": id});
    if let Some(c) = a.get("camera") {
        extra["camera"] = c.clone();
        extra["clip_end"] = json!(farthest(s, &id, f0) * 1.2); // for a camera made here
    }
    let wrote = write(sess, now, extra, &[])?;
    let s = &now.space;
    let here = ([0; 3], Quat::ID);
    let mut o = json!({"place": id, "marker": wrote["places"][&id]["object"], "ease": ease, "frames": [f0, f1],
        "ends_off_by": about(sp::size(sp::sub(s.seen(&id, here, &end.0, f1).0, end.1)))});
    let mut warn = Vec::new();
    // The straight way between two stops may lead through a planet.
    for (b, q) in s.places.iter().filter(|(_, q)| q.radius > 0) {
        let hit: Vec<i64> = (f0 as i64..=f1 as i64)
            .filter(|f| sp::size(s.seen(&id, here, b, *f as f64).0) < q.radius)
            .collect();
        if let (Some(x), Some(y)) = (hit.first(), hit.last()) {
            warn.push(format!("It goes through {b} from frame {x} to {y}: add a stop above the ground, or raise one."));
        }
    }
    if (f0 as i64) < s.span.0 || f1 as i64 > s.span.1 {
        warn.push(format!("The scene plays frames {} to {}; set_timeline to {f0} to {f1} and call this again for the whole flight.", s.span.0, s.span.1));
    }
    if let Some(c) = a["camera"].as_str() {
        o["camera"] = json!(c);
        if let Some(w) = wrote.get("camera_was_at") {
            o["camera_was_at"] = w.clone();
        }
        let clip = now.read["cameras"]
            .as_array()
            .into_iter()
            .flatten()
            .find(|x| x["name"] == c)
            .and_then(|x| x["clip_end"].as_f64())
            .unwrap_or(f64::MAX);
        let far = farthest(s, &id, f0);
        if far > clip {
            warn.push(format!("The camera stops drawing at {}, and there is something {} away: set_props {{\"target\":\"camera/{c}\",\"props\":{{\"clip_end\":{:e}}}}}.", about((clip * 1e9) as i128), about((far * 1e9) as i128), far * 1.2));
        }
    }
    if !warn.is_empty() {
        o["warnings"] = json!(warn);
    }
    Ok(o)
}

/// How far a camera in this place must see to draw every round body, in meters.
fn farthest(s: &Space, from: &str, frame: f64) -> f64 {
    let here = ([0; 3], Quat::ID);
    s.places
        .iter()
        .filter(|(_, p)| p.radius > 0)
        .map(|(b, p)| (sp::size(s.seen(b, here, from, frame).0) + p.radius) as f64 / 1e9)
        .fold(0.0, f64::max)
}

fn body(sess: &mut Session, now: &mut Now, a: &Value) -> Result<Value, String> {
    let id = a["place"].as_str().unwrap_or_default();
    let s = &now.space;
    s.known(id)?;
    let r = s.places.get(id).map_or(0, |p| p.radius);
    let given = a["object"].as_str();
    let args = if let Some(g) = a.get("ring") {
        let (i, o) = (
            sp::length(&g["inner"], "inner")?,
            sp::length(&g["outer"], "outer")?,
        );
        if i <= r || o <= i {
            return Err(format!(
                "a ring needs inner above the radius ({}) and outer above inner",
                about(r)
            ));
        }
        let own = format!("{id} ring");
        json!({"shape": "ring", "into": id, "name": given.unwrap_or(&own), "inner": i as f64 / 1e9, "outer": o as f64 / 1e9})
    } else {
        if r == 0 {
            return Err(format!("{id} has no radius; give it one with space_place {{\"name\":\"{id}\",\"radius\":\"6371 km\"}}"));
        }
        let own = format!("{id} surface");
        let mut o = json!({"shape": "ball", "into": id, "name": given.unwrap_or(&own), "radius": r as f64 / 1e9,
            "near": r as f64 / 1e9 * 0.02, "turn": Quat::ID.rows(), "drop": r as f64 / 1e9});
        if let Some(n) = a["near"].as_str() {
            s.known(n)?;
            let frame = s.span.0 as f64;
            let q = s.seen(n, ([0; 3], Quat::ID), id, frame);
            let up = q.1.back().turn(sp::loose(q.0));
            if s.places.get(n).is_none_or(|p| p.parent != id)
                || up[2] <= 0.0
                || up[0].hypot(up[1]) > 1e-6 * up[2]
            {
                return Err(format!("{n} does not stand on {id}: make it with space_place {{\"name\":\"{n}\",\"in\":\"{id}\",\"ground\":{{\"latitude\":0,\"longitude\":0}}}}"));
            }
            o["into"] = json!(n);
            o["near"] = json!((r as f64 / 1e9 * 1e-6).clamp(0.01, 5.0));
            o["turn"] = json!(q.1.rows());
            o["drop"] = json!((r - sp::size(q.0)) as f64 / 1e9);
        }
        o
    };
    let shape = args["shape"].clone();
    let got = sess
        .bridge
        .call("space_mesh", args, Duration::from_secs(120))?;
    let mut o = json!({"object": got["object"], "shape": shape, "faces": got["faces"]});
    o[if got["made"] == true {
        "made"
    } else {
        "remade"
    }] = json!(true);
    if shape == "ball" && a.get("near").is_none() {
        o["note"] = json!("Fine from space. For a camera near the ground, call again with near.");
    }
    Ok(o)
}

fn info(now: &Now, a: &Value, frame: f64) -> Result<Value, String> {
    let (s, r) = (&now.space, &now.read);
    let frame = a["frame"].as_f64().unwrap_or(frame);
    if s.places.is_empty() {
        return Ok(
            json!({"places": [], "note": "This scene has no places yet. space_place makes one; objects within a few kilometers of the origin don't need it."}),
        );
    }
    let only = a["place"].as_str();
    if let Some(p) = only {
        s.known(p)?;
    }
    let from = a["from"].as_str();
    if let Some(p) = from {
        s.known(p)?;
    }
    let here = ([0; 3], Quat::ID);
    let wanted: Vec<&String> = s
        .places
        .keys()
        .filter(|id| only.is_none_or(|o| s.inside(id, o)))
        .collect();
    let places: Vec<Value> = wanted
        .iter()
        .take(40)
        .map(|id| {
            let mut o = describe(s, id, frame);
            let anchor = &r["anchors"][id.as_str()];
            if let Some(f) = from {
                let v = s.seen(id, here, f, frame).0;
                o["from"] = json!({"place": f, "at_m": meters3(v), "distance": about(sp::size(v))});
            }
            if anchor.is_null() {
                o["marker"] = json!("deleted in Blender; space_place on it makes it again");
            } else {
                o["marker"] = anchor["object"].clone();
                if anchor["holds"].as_u64().unwrap_or(0) > 0 {
                    o["objects"] = anchor["names"].clone();
                }
                if anchor["keys"] == true {
                    o["keys_changed_by_hand"] = json!(true);
                }
            }
            o
        })
        .collect();
    let mut out = json!({"frame": frame, "origin": {"place": s.cut(frame).place, "at_m": meters3(s.cut(frame).at)}, "axes": s.axes, "places": places});
    if wanted.len() > 40 {
        out["not_listed"] = json!(wanted.len() - 40);
    }
    if s.origins.len() > 1 {
        out["origin_changes_at"] =
            json!(s.origins[1..].iter().map(|c| c.frame).collect::<Vec<_>>());
    }
    let cams: Vec<Value> = r["cameras"]
        .as_array()
        .into_iter()
        .flatten()
        .map(|c| camera(s, r, c))
        .collect();
    if !cams.is_empty() {
        out["cameras"] = json!(cams);
    }
    if s.span != now.before.span && !now.before.places.is_empty() {
        out["timeline"] = json!(format!("The scene now plays frames {} to {}, but places have keys for {} to {}: call space_origin with nothing to key them again.", s.span.0, s.span.1, now.before.span.0, now.before.span.1));
    }
    for (k, to) in [
        ("loose", "belong_to_no_place"),
        ("duplicates", "copied_markers_without_a_place"),
        ("coarse", "far_from_their_own_place"),
        ("world_textures", "materials_that_slide_with_the_origin"),
    ] {
        if r[k].as_array().is_some_and(|v| !v.is_empty()) {
            out[to] = r[k].clone();
        }
    }
    Ok(out)
}

/// What single precision costs in this camera's picture, at worst.
fn camera(s: &Space, r: &Value, c: &Value) -> Value {
    let here = ([0; 3], Quat::ID);
    let px = c["px"].as_f64().unwrap_or(0.0);
    let id = c["place"].as_str().filter(|p| s.places.contains_key(*p));
    let mut o = json!({"camera": c["name"], "place": id});
    let holders: Vec<&String> = r["anchors"]
        .as_object()
        .into_iter()
        .flatten()
        .filter(|(p, v)| {
            v["holds"].as_u64().unwrap_or(0) > 0
                && s.places.contains_key(*p)
                && Some(p.as_str()) != id
        })
        .map(|(p, _)| p)
        .take(200)
        .collect();
    if px <= 0.0 {
        return o;
    }
    let (a, b) = s.span;
    let every = ((b - a) / 120).max(1);
    let mut worst: (f64, &str, i64) = (0.0, "", a);
    let mut since: Option<(i64, &str)> = None;
    let mut f = a;
    while f <= b {
        let t = f as f64;
        let cut = s.cut(t);
        let eye = match id {
            Some(p) => s.shown(p, here, cut, t).0,
            None => floats::<3>(&c["at"]).map_or([0; 3], sp::from_meters),
        };
        for p in &holders {
            let at = s.shown(p, here, cut, t).0;
            // Things nearer than half a meter are parts of what the camera is on.
            let d = (sp::size(sp::sub(at, eye)) as f64 / 1e9).max(0.5);
            let e = (step(at) + step(eye)) / 2.0 / d / px;
            if e > worst.0 {
                worst = (e, p, f);
            }
            if e > 0.2 && since.is_none() {
                since = Some((f, p));
            }
        }
        f += every;
    }
    o["rounding_in_pixels"] = if worst.0 < 0.001 {
        json!("under 0.001")
    } else {
        json!((worst.0 * 1000.0).round() / 1000.0)
    };
    if worst.0 > 0.2 {
        o["worst"] = json!({"place": worst.1, "frame": worst.2});
        if let Some((f, p)) = since {
            o["mend"] = if f <= a {
                json!(format!("space_origin {{\"place\":\"{p}\"}}"))
            } else {
                json!(format!(
                    "space_origin {{\"cuts\":[{{\"frame\":{f},\"place\":\"{p}\"}}]}}"
                ))
            };
        }
    }
    let far = id.map_or(0.0, |p| {
        farthest(s, p, a as f64).max(farthest(s, p, b as f64))
    });
    let clip = c["clip_end"].as_f64().unwrap_or(f64::MAX);
    if far > clip {
        o["clip_end"] = json!(format!(
            "draws to {}, but a body reaches {}",
            about((clip * 1e9) as i128),
            about((far * 1e9) as i128)
        ));
    }
    o
}
