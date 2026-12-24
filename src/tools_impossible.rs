//! Impossible toolset: objects that cannot exist (solved for the camera, frame
//! by frame), shapes that change in a mirror, 4D polytopes, a sphere turned
//! inside out, and portals. Every reply carries a measurement of the illusion.

use serde_json::{json, Value};

use crate::tools::{name, obj, unit, vec3, Tool};

fn color(desc: &str) -> Value {
    json!({"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":1},"description":desc})
}

fn frames(desc: &str) -> Value {
    json!({"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":0,"maximum":1048574},"description":desc})
}

fn num(lo: f64, hi: f64, desc: &str) -> Value {
    json!({"type":"number","minimum":lo,"maximum":hi,"description":desc})
}

fn points(desc: &str) -> Value {
    json!({"type":"array","minItems":3,"maxItems":512,"description":desc,
           "items":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":-10000,"maximum":10000}}})
}

pub fn tools() -> Vec<Tool> {
    let t = |n, d, s| Tool::new("impossible", n, d, s);
    let shape =
        || json!({"type":"string","enum":["circle","square","diamond","hexagon","star","heart"]});
    vec![
        t("impossible_object", "Build an object that cannot exist (Penrose triangle, impossible square, endless staircase, or your own loop of axis directions) as real geometry solved for the scene camera. With frames it is solved again on every frame, so it stays impossible while the camera moves. Set the camera (and its move) first. Replies with the real gap and how much the picture depends on where the join is (0 = perfect).",
          obj(json!({"name":name("New object name."),"kind":{"type":"string","enum":["triangle","square","stairs","path"]},
                     "path":{"type":"array","minItems":3,"maxItems":24,"items":{"type":"string","enum":["+x","-x","+y","-y","+z","-z"]},
                             "description":"kind path: beam directions in order. The loop closes by itself on screen; it must use all three axes and turn at every joint."},
                     "size":num(0.01,1000.0,"Beam length, or side of the staircase, in meters (default 2). Lengths adapt around it."),
                     "width":num(0.00005,450.0,"Beam or stair width in meters (default 0.2 x size, stairs 0.24 x size)."),
                     "location":vec3("Center."),
                     "steps":{"type":"array","minItems":4,"maxItems":4,"items":{"type":"integer","minimum":0,"maximum":32},"description":"stairs: steps between the corners on each side (default 2,3,2,3)."},
                     "rise":num(0.00002,300.0,"stairs: height of a step."),"depth":num(0.00002,10000.0,"stairs: how far the walls go down."),
                     "join":{"type":"integer","minimum":1,"maximum":200,"description":"Which beam or step hides the join, counted along the loop. Choose it to stand something inside the loop: the parts on either side of the join are the nearest and the farthest. Default: the safest one."},
                     "frames":frames("[start, end]: solve again on each frame for a moving camera."),
                     "shading":{"type":"string","enum":["flat","lit"],"description":"flat (default): one tone per direction, no light needed, no shadow can give the join away."},
                     "colors":{"type":"array","minItems":3,"maxItems":3,"items":color("Linear RGB."),"description":"Tones of the faces across x, y and z."}}), &["name"])).timeout(900),
        t("impossible_travel", "Send a mesh round an impossible object forever: a ball that climbs the endless staircase, or a bead that slides along the impossible triangle. Uses two copies with different joins so the actor never meets one.",
          obj(json!({"object":name("From impossible_object."),"actor":name("Mesh to move. Its origin should be its center."),
                     "frames":frames("[start, end] (default the scene range)."),
                     "laps":{"type":"integer","minimum":-100,"maximum":100,"description":"Turns over the range (default 1). Negative goes the other way."},
                     "start":unit("Where on the loop it starts.")}), &["object","actor"])).timeout(900),
        t("impossible_check", "Measure whether an illusion holds from the scene camera: the join's error in pixels on every frame for impossible_object, or how exactly the outline matches the shape for ambiguous_object. Warns about depth of field, shadows and depth maps.",
          obj(json!({"object":name("From impossible_object or ambiguous_object."),"frames":frames("[start, end] to check (default: the frames it was solved for)."),
                     "max_px":num(0.001,100.0,"Largest error that still passes (default 0.5 px).")}), &["object"])).read_only().timeout(900),
        t("ambiguous_object", "Build a real, printable object that is one shape from the camera and another in a mirror behind it (or from a second viewpoint): a cylinder that is round to you and square in the mirror. Solved exactly for the scene camera's perspective; place the camera first, 15 to 80 degrees above the object.",
          obj(json!({"name":name("New object name."),"shape":shape(),"second_shape":shape(),
                     "shape_points":points("Your own outline for the first view, as [right, away] points in order. Each left-to-right position may be crossed only twice."),
                     "second_points":points("Your own outline for the second view."),
                     "size":num(0.01,1000.0,"Width in meters (default 2)."),"height":num(0.0001,10000.0,"Wall height."),"thickness":num(0.00002,200.0,"Wall thickness."),
                     "location":vec3("Center of the base."),"color":color("Linear RGB."),
                     "mirror_distance":num(0.005,100000.0,"Mirror behind the object at this distance (default size)."),
                     "second_azimuth_deg":num(20.0,340.0,"Instead of a mirror: second viewpoint, the camera turned this far round the object.")}), &["name"])),
        t("hyper_object", "Build and animate a four-dimensional shape: tesseract, 5-cell, 16-cell, 24-cell, 120-cell, 600-cell or the Hopf fibration (linked circles), turning in 4D and projected to 3D. Baked to shape keys, so it also exports to games.",
          obj(json!({"name":name("New object name."),"kind":{"type":"string","enum":["5-cell","tesseract","16-cell","24-cell","120-cell","600-cell","hopf"]},
                     "size":num(0.01,1000.0,"Diameter in meters (default 2)."),"location":vec3("Center."),"thickness":num(0.001,0.3,"Bar radius as a share of the radius (default 0.03)."),
                     "frames":frames("[start, end]: one seamless loop."),
                     "turns_xw":num(-100.0,100.0,"Turns in the x-w plane (default 1). Quarter turns also loop for the tesseract, 16-cell and 24-cell."),
                     "turns_yz":num(-100.0,100.0,"Turns in the y-z plane at the same time (default 0). Equal turns make every point move alike."),
                     "eye_w":num(1.05,100.0,"4D camera distance. Near 1 stretches the near side, large is flat (default 1.6, hopf 1.25)."),
                     "curved":{"type":"boolean","description":"Edges as great arcs on the 3-sphere instead of straight bars."},
                     "rings":{"type":"integer","minimum":1,"maximum":8,"description":"hopf: nested tori."},"fibers":{"type":"integer","minimum":2,"maximum":48,"description":"hopf: circles per torus."},
                     "glow":num(0.0,100.0,"Emission strength (default 0.25).")}), &["name"])).timeout(900),
        t("hyper_slice", "Pass a four-dimensional shape through our 3D space: a solid appears from nothing, changes its number of sides, and vanishes, as a ball does to a flat world. Every frame is an exact cross-section, and the reply adds all of them up to the textbook 4D content as proof.",
          obj(json!({"name":name("New object name."),"kind":{"type":"string","enum":["5-cell","tesseract","16-cell","24-cell","120-cell","600-cell"]},
                     "size":num(0.01,1000.0,"Diameter in meters of the whole shape (default 2)."),"location":vec3("Center."),
                     "frames":frames("[start, end] (default the scene range)."),
                     "w":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":-1.5,"maximum":1.5},"description":"Where our space cuts it at the start and end, along the fourth direction (default -1 to 1: from nothing to nothing)."},
                     "moves":{"type":"array","minItems":2,"maxItems":64,"items":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number"}},"description":"Timing of the pass as [frame, progress] pairs with rising frames and progress 0 to 1 along w: the same progress twice holds the shape still, going down sends it back. Each stretch starts and stops gently (default: one steady speed)."},
                     "tilt_deg":num(-180.0,180.0,"Turn the shape in 4D before it passes, so it does not arrive flat on (default 0)."),
                     "turns_xw":num(-100.0,100.0,"Also turn it in the x-w plane while it passes (default 0)."),"turns_yz":num(-100.0,100.0,"Turns in the y-z plane."),
                     "thickness":num(0.0,0.3,"Edge bar radius as a share of the radius (default 0.02, 0 for none)."),
                     "color":color("Faces, linear RGB."),"edge_color":color("Edges, linear RGB."),"glow":num(0.0,100.0,"Emission strength (default 1).")}), &["name"])).timeout(900),
        t("time_solid", "Turn an animated mesh into one solid with time as a direction in space: its whole past and future stand there at once, with lines tracing points through time, and the present is the slice that moves through it. Works on characters with armatures. The reply measures that each slice is the actor at that moment.",
          obj(json!({"name":name("New object name; also makes '<name> now' and '<name> lines'."),"object":name("Animated mesh. It is kept."),
                     "frames":frames("[start, end] (default the scene range)."),
                     "axis":vec3("Direction and length, in meters, that time gets in space (default [0,4,0])."),
                     "step":{"type":"integer","minimum":1,"maximum":100,"description":"Keep every Nth frame in the solid (default 2). The present slice always uses every frame."},
                     "lines":{"type":"integer","minimum":0,"maximum":64,"description":"World lines: points followed through time (default 6)."},
                     "reveal":{"type":"string","enum":["whole","past"],"description":"whole (default): past and future are both there. past: it grows behind the present."},
                     "color":color("Solid, linear RGB."),"line_color":color("World lines, linear RGB."),
                     "opacity":num(0.005,1.0,"Of each layer (default 0.12)."),"glow":num(0.0,100.0,"Emission strength (default 1).")}), &["name","object"])).timeout(900),
        t("surface_morph", "Animate a surface in ways that look impossible and are proven possible: sphere_eversion turns a sphere inside out with no tear or crease (it passes through itself); catenoid_helicoid bends one minimal surface into another without stretching. The reply carries the measured proof.",
          obj(json!({"name":name("New object name."),"kind":{"type":"string","enum":["sphere_eversion","catenoid_helicoid"]},
                     "size":num(0.01,1000.0,"Diameter in meters (default 2)."),"location":vec3("Center."),"frames":frames("[start, end] (default the scene range)."),
                     "detail":{"type":"integer","minimum":16,"maximum":160,"description":"Rows of the mesh (default 48)."},
                     "windows":{"type":"integer","minimum":0,"maximum":24,"description":"sphere_eversion: cut this many windows so the inside shows (0 = closed)."},
                     "outside_color":color("Linear RGB."),"inside_color":color("Linear RGB."),
                     "loop":{"type":"boolean","description":"Go there and back in the range, as a seamless loop."}}), &["name"])).timeout(900),
        t("portal_pair", "Join two places in space: look or walk into one doorway and come out of the other. b_scale makes the far side larger or smaller (a room bigger inside than outside). Rays really pass through, with light and reflections. Cycles only.",
          obj(json!({"name":name("Portal name; makes '<name> A' and '<name> B'."),"a_location":vec3("Center of A."),"a_facing":vec3("Direction A's front faces."),
                     "b_location":vec3("Center of B."),"b_facing":vec3("Direction B's front faces."),
                     "width":num(0.01,1000.0,"Meters (default 1.4)."),"height":num(0.01,1000.0,"Meters (default 2.4)."),"b_scale":num(0.01,100.0,"Size of B relative to A (default 1)."),
                     "shape":{"type":"string","enum":["rectangle","ellipse"]},"rim":num(0.0,10.0,"Frame thickness, 0 for none."),"rim_glow":num(0.0,1000.0,"Emission of the frame."),
                     "a_color":color("Frame of A."),"b_color":color("Frame of B.")}), &["name","a_location","a_facing","b_location","b_facing"])),
        t("portal_send", "Carry an animated mesh through a portal: makes the copy that comes out of the other side in step with it. Animate the object through the front of the portal first.",
          obj(json!({"object":name("Animated mesh."),"portal":name("The side it enters, for example 'Door A'."),"frames":frames("[start, end] (default the scene range).")}), &["object","portal"])),
    ]
}
