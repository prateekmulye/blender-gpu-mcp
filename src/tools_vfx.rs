//! VFX toolset: rigid bodies and joints, particles and hair, force fields,
//! cloth, soft bodies, collisions, smoke/fire/liquid, ocean, baking, and
//! turning simulations into keys, shape keys or objects that engines can play.

use serde_json::{json, Value};

use crate::tools::{name, obj, vec3, Tool};

fn names(desc: &str) -> Value {
    json!({"type":"array","minItems":1,"maxItems":256,"items":name(desc)})
}

fn frames() -> Value {
    json!({"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":0,"maximum":1048574},"description":"[start, end], at most 2000 frames."})
}

fn flow() -> Value {
    json!({"type":"object","required":["object"],"description":"An emitter mesh: kind smoke/fire/both (gas domains) or liquid; behavior inflow/outflow/geometry; temperature, density, color (smoke), fuel (fire), surface_distance, velocity along normals.",
           "properties":{"object":name("Flow mesh."),"kind":{"type":"string","enum":["smoke","fire","both","liquid"]},
                         "behavior":{"type":"string","enum":["inflow","outflow","geometry"]},"temperature":{"type":"number","minimum":-10,"maximum":10},
                         "density":{"type":"number","minimum":0,"maximum":10},"color":{"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":10}},
                         "fuel":{"type":"number","minimum":0,"maximum":10},"surface_distance":{"type":"number","minimum":0,"maximum":10},
                         "velocity":{"type":"number","minimum":-100,"maximum":100}}})
}

pub fn tools() -> Vec<Tool> {
    let v = |n, d, s| Tool::new("vfx", n, d, s);
    vec![
        v("rigid_body", "Make meshes rigid bodies (active fall and collide, passive stay put) with shape, mass, friction, bounce, damping; also sets world gravity, substeps and the simulation frame range. remove takes them out.",
          obj(json!({"objects":names("Mesh object."),"type":{"type":"string","enum":["active","passive"]},
                     "shape":{"type":"string","enum":["box","sphere","capsule","cylinder","cone","convex_hull","mesh","compound"]},
                     "mass":{"type":"number","minimum":0.001,"maximum":1000000},"friction":{"type":"number","minimum":0,"maximum":1},
                     "bounce":{"type":"number","minimum":0,"maximum":1},"margin":{"type":"number","minimum":0,"maximum":1},
                     "linear_damping":{"type":"number","minimum":0,"maximum":1},"angular_damping":{"type":"number","minimum":0,"maximum":1},
                     "kinematic":{"type":"boolean","description":"Follow its own animation and push others."},"enabled":{"type":"boolean"},
                     "gravity":vec3("World gravity, m/s^2."),"substeps":{"type":"integer","minimum":1,"maximum":1000},
                     "solver_iterations":{"type":"integer","minimum":1,"maximum":1000},"frames":frames(),"remove":{"type":"boolean"}}), &["objects"])),
        v("rigid_connect", "Join two rigid bodies with a constraint: fixed (breakable for destruction), point, hinge (with angle limits), slider, piston, generic, spring or motor.",
          obj(json!({"a":name("First rigid body."),"b":name("Second rigid body."),"name":name("Joint name."),
                     "type":{"type":"string","enum":["fixed","point","hinge","slider","piston","generic","spring","motor"]},
                     "location":vec3("Pivot (default: midway)."),"rotation_deg":vec3("Pivot rotation (hinge turns around local Z)."),
                     "break_threshold":{"type":"number","minimum":0,"maximum":1000000000,"description":"Impulse that breaks the joint."},
                     "limits_deg":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":-360,"maximum":360},"description":"Hinge [min, max] angle."},
                     "spring_stiffness":{"type":"number","minimum":0,"maximum":1000000},"motor_velocity":{"type":"number","minimum":-10000,"maximum":10000},
                     "motor_impulse":{"type":"number","minimum":0,"maximum":1000000}}), &["a","b"])),
        v("particles", "Add a particle system to a mesh: emitter (count, emit frames, lifetime, velocity, gravity, size, spin; rendered as halos, paths, an object or a collection) or hair (length, segments, children). remove takes it off.",
          obj(json!({"emitter":name("Mesh that emits."),"name":name("System name."),"kind":{"type":"string","enum":["emitter","hair"]},
                     "count":{"type":"integer","minimum":1,"maximum":1000000},"emit_frames":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":0,"maximum":1048574}},
                     "lifetime":{"type":"number","minimum":1,"maximum":100000},"lifetime_random":{"type":"number","minimum":0,"maximum":1},
                     "emit_from":{"type":"string","enum":["vert","face","volume"]},"velocity":{"type":"number","minimum":-1000,"maximum":1000,"description":"Along normals."},
                     "velocity_random":{"type":"number","minimum":0,"maximum":1000},"size":{"type":"number","minimum":0.0001,"maximum":1000,"description":"Particle size. With render object or collection it is the scale of each copy (default 1, also for hair)."},
                     "size_random":{"type":"number","minimum":0,"maximum":1},"gravity":{"type":"number","minimum":-100,"maximum":100,"description":"Gravity multiplier."},
                     "physics":{"type":"string","enum":["newton","none","keyed"]},"render":{"type":"string","enum":["object","collection","halo","path","none"]},
                     "instance":name("Object or collection to instance (render object/collection)."),"rotate":{"type":"boolean"},
                     "spin":{"type":"number","minimum":0,"maximum":100},"hair_length":{"type":"number","minimum":0.0001,"maximum":1000},
                     "hair_segments":{"type":"integer","minimum":2,"maximum":50},"children":{"type":"integer","minimum":0,"maximum":10000},
                     "seed":{"type":"integer","minimum":0},"remove":{"type":"boolean"}}), &["emitter"])),
        v("force_field", "Add a force field that pushes particles, cloth, soft and rigid bodies: wind, force, vortex, turbulence, drag, harmonic, magnetic, charge, fluid flow.",
          obj(json!({"name":name("New object name."),"kind":{"type":"string","enum":["wind","force","vortex","turbulence","drag","harmonic","magnetic","charge","fluid_flow"]},
                     "strength":{"type":"number","minimum":-100000,"maximum":100000},"flow":{"type":"number","minimum":0,"maximum":100},
                     "noise":{"type":"number","minimum":0,"maximum":10},"size":{"type":"number","minimum":0,"maximum":1000},
                     "falloff_power":{"type":"number","minimum":0,"maximum":10},"max_distance":{"type":"number","minimum":0,"maximum":100000},
                     "shape":{"type":"string","enum":["point","plane","line","surface"]},"location":vec3("Location."),"rotation_deg":vec3("Rotation (wind blows along local Z).")}), &["name"])),
        v("cloth", "Make a mesh cloth with a fabric preset (cotton, silk, denim, leather, rubber), stiffness scale, quality, pinning (a vertex group, or the top share of vertices along an axis), pressure for inflatables, thickness and self collision.",
          obj(json!({"object":name("Mesh object (subdivided for good folds)."),"preset":{"type":"string","enum":["cotton","silk","denim","leather","rubber"]},
                     "stiffness":{"type":"number","minimum":0.01,"maximum":100},"quality":{"type":"integer","minimum":1,"maximum":80},
                     "pin_group":name("Vertex group to pin."),"pin_top":{"type":"number","minimum":0,"maximum":1,"description":"Pin this share of vertices at the top."},
                     "pin_axis":{"type":"string","enum":["x","y","z","-x","-y","-z"]},"pressure":{"type":"number","minimum":-10000,"maximum":10000},
                     "thickness":{"type":"number","minimum":0.001,"maximum":1},"self_collision":{"type":"boolean"},"remove":{"type":"boolean"}}), &["object"])),
        v("soft_body", "Make a mesh a soft body (jelly, bouncing, wobbling): mass, stiffness, bend, friction, goal (how strongly it keeps its shape) and self collision.",
          obj(json!({"object":name("Mesh object."),"mass":{"type":"number","minimum":0.001,"maximum":10000},"stiffness":{"type":"number","minimum":0,"maximum":0.999},
                     "bend":{"type":"number","minimum":0,"maximum":10},"friction":{"type":"number","minimum":0,"maximum":50},
                     "goal":{"description":"false, or 0-1 shape memory.","anyOf":[{"type":"boolean","enum":[false]},{"type":"number","minimum":0,"maximum":1}]},
                     "goal_spring":{"type":"number","minimum":0,"maximum":0.999},"self_collision":{"type":"boolean"},"remove":{"type":"boolean"}}), &["object"])),
        v("collision", "Let meshes block cloth, soft bodies and particles: damping, friction, thickness, particle bounce and friction, stickiness, kill particles on contact.",
          obj(json!({"objects":names("Mesh object."),"damping":{"type":"number","minimum":0,"maximum":1},"friction":{"type":"number","minimum":0,"maximum":80},
                     "thickness":{"type":"number","minimum":0.001,"maximum":1},"particle_damping":{"type":"number","minimum":0,"maximum":1},
                     "particle_friction":{"type":"number","minimum":0,"maximum":1},"stickiness":{"type":"number","minimum":0,"maximum":10},
                     "kill_particles":{"type":"boolean"},"remove":{"type":"boolean"}}), &["objects"])),
        v("fluid", "Set up a Mantaflow smoke, fire or liquid simulation by hand (liquid_sim and gas_sim do it in one call, and liquid_sim keeps the volume right): a domain mesh (gas or liquid, resolution up to 256, frames), flow meshes and obstacle meshes. The cache lives in the workspace's hidden cache folder. Bake with bake_physics (needs the Blender app, not the bpy module).",
          obj(json!({"domain":name("Domain mesh (a box around the effect)."),"kind":{"type":"string","enum":["gas","liquid"]},
                     "resolution":{"type":"integer","minimum":8,"maximum":256},"frames":frames(),
                     "flows":{"type":"array","maxItems":32,"items":flow()},"effectors":names("Obstacle mesh."),
                     "noise":{"type":"boolean","description":"High-resolution smoke detail."},"dissolve":{"type":"number","minimum":0,"maximum":1000}}), &["domain"])),
        v("ocean", "An animated ocean surface (creates the object if missing): resolution, size, wave scale, choppiness, wind, spectrum, foam, seed, and wave speed over a frame range.",
          obj(json!({"object":name("Object name."),"resolution":{"type":"integer","minimum":1,"maximum":64},"size":{"type":"number","minimum":0.1,"maximum":10000},
                     "wave_scale":{"type":"number","minimum":0,"maximum":100},"choppiness":{"type":"number","minimum":0,"maximum":10},
                     "wind":{"type":"number","minimum":0,"maximum":200},"spectrum":{"type":"string","enum":["phillips","pierson_moskowitz","jonswap","texel_marsen_arsloe"]},
                     "foam":{"type":"number","minimum":0,"maximum":1},"seed":{"type":"integer","minimum":0},"frames":frames(),
                     "speed":{"type":"number","minimum":0,"maximum":100}}), &["object"])),
        v("bake_physics", "Bake every simulation (rigid bodies, cloth, soft bodies, particles, fluids) over a frame range, or free all bakes. Reports where each simulated object ended up and how many particles are alive.",
          obj(json!({"frames":frames(),"free":{"type":"boolean"}}), &[])).timeout(7200),
        v("sim_to_keys", "Turn simulations into data game engines play: rigid bodies become location/rotation keys; cloth, soft body and ocean meshes become one shape key per sampled frame (glTF morph targets). The simulation is removed afterwards.",
          obj(json!({"objects":{"type":"array","minItems":1,"maxItems":64,"items":name("Simulated object.")},"frames":frames(),
                     "step":{"type":"integer","minimum":1,"maximum":100,"description":"Sample every Nth frame."}}), &["objects"])).timeout(3600),
        v("particles_to_objects", "Freeze instanced particles at a frame into real objects (linked copies sharing one mesh) in a new collection: scatter rocks, trees, debris for export.",
          obj(json!({"emitter":name("Emitter object."),"frame":{"type":"integer","minimum":0},"max":{"type":"integer","minimum":1,"maximum":20000},
                     "collection":name("New collection name.")}), &["emitter"])).timeout(600),
        v("physics_info", "Which objects carry which physics (rigid bodies, joints, fields, cloth, soft bodies, collisions, fluids, particles), cache states and frame ranges, gravity.",
          obj(json!({}), &[])).read_only(),
    ]
}
