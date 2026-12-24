//! Modeling and UV toolsets: rule-based selection with batched edit-mesh
//! steps, meshes from raw data, curves, text, booleans, conversion, mesh
//! health; UV unwrap, packing, texel density and a checker preview.

use serde_json::{json, Value};

use crate::tools::{name, obj, vec3, Tool};

fn step() -> Value {
    json!({"type":"object","required":["op"],"description":"One edit step. op select takes by (all, none, invert, normal, region, material, sharp, boundary, non_manifold, loose, random, indices) with mode vert/edge/face, extend, grow (+/- rings) and the rule's own keys (direction + angle_deg, min + max, index, angle_deg, ratio + seed, indices). Other ops act on the selection: extrude (distance along normals, offset vector, individual), inset (thickness, depth, individual), bevel (offset, segments, profile, affect edges/vertices), subdivide (cuts, smoothness), loop_cut (cuts, on a selected edge ring), spin (angle_deg, steps, axis, center, duplicate), bisect (point, normal, clear_above, clear_below, fill), merge (distance, or at center/first/last/collapse), dissolve (what verts/edges/faces/limited, angle_deg), delete (what verts/edges/faces/only_faces/only_edges_faces), bridge (cuts, twist), fill (grid), triangulate, quads, poke (offset), solidify (thickness), normals (how outside/inside/flip), smooth (factor, repeat), mark (what seam/sharp, clear), duplicate (offset), transform (move, rotation_deg, scale, pivot; world space), material (index), separate (name).",
        "properties":{"op":{"type":"string","enum":["select","extrude","inset","bevel","subdivide","loop_cut","spin","bisect","merge","dissolve","delete","bridge","fill","triangulate","quads","poke","solidify","normals","smooth","mark","duplicate","transform","material","separate"]}}})
}

fn num(lo: f64, hi: f64, desc: &str) -> Value {
    json!({"type":"number","minimum":lo,"maximum":hi,"description":desc})
}

pub fn tools() -> Vec<Tool> {
    let m = |n, d, s| Tool::new("modeling", n, d, s);
    let u = |n, d, s| Tool::new("uv", n, d, s);
    let objs = json!({"type":"array","minItems":1,"maxItems":64,"items":name("Mesh object.")});
    vec![
        m("mesh_edit", "Edit a mesh like a modeler, up to 64 steps in one call: select by rule (facing a direction, inside a box, sharp edges, boundary, material...), then extrude, inset, bevel, loop cut, spin, bisect, bridge, merge, dissolve, delete, fill, solidify, transform and more. Each step reports vertex/face counts; the mesh is restored if any step fails.",
          obj(json!({"object":name("Mesh object."),"steps":{"type":"array","minItems":1,"maxItems":64,"items":step()}}), &["object","steps"])).timeout(900),
        m("mesh_from_data", "Make a validated mesh from vertex positions and face index lists. The complete UTF-8 bridge request (compact JSON with id, op, args and newline) must fit 1 MiB. The vertex count depends on coordinate precision, faces and edges.",
          obj(json!({"name":name("Object name."),"vertices":{"type":"array","minItems":1,"maxItems":200000,"items":vec3("x, y, z")},
                     "faces":{"type":"array","maxItems":200000,"items":{"type":"array","minItems":3,"maxItems":1024,"items":{"type":"integer","minimum":0}}},
                     "edges":{"type":"array","maxItems":200000,"items":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"integer","minimum":0}}},
                     "smooth":{"type":"boolean"},"location":vec3("Location."),"rotation_deg":vec3("Rotation.")}), &["name","vertices"])).timeout(600),
        m("curve_new", "A 3D curve through points (bezier with auto handles, poly or nurbs), optionally a tube (bevel_depth) or ribbon (extrude): pipes, cables, rails, paths for follow-path.",
          obj(json!({"name":name("Object name."),"points":{"type":"array","minItems":2,"maxItems":4096,"items":vec3("x, y, z")},
                     "kind":{"type":"string","enum":["bezier","poly","nurbs"]},"cyclic":{"type":"boolean"},
                     "bevel_depth":{"type":"number","minimum":0,"maximum":100},"bevel_resolution":{"type":"integer","minimum":0,"maximum":32},
                     "extrude":{"type":"number","minimum":0,"maximum":100},"resolution":{"type":"integer","minimum":1,"maximum":64},
                     "caps":{"type":"boolean"},"location":vec3("Location."),"rotation_deg":vec3("Rotation.")}), &["name","points"])),
        m("text_new", "3D text with Blender's built-in font: size, extrude depth, bevel, alignment. Convert to a mesh for export.",
          obj(json!({"name":name("Object name."),"text":{"type":"string","minLength":1,"maxLength":1024},
                     "size":{"type":"number","minimum":0.001,"maximum":1000},"extrude":{"type":"number","minimum":0,"maximum":100},
                     "bevel_depth":{"type":"number","minimum":0,"maximum":100},"line_spacing":{"type":"number","minimum":0,"maximum":10},
                     "align":{"type":"string","enum":["LEFT","CENTER","RIGHT","JUSTIFY","FLUSH"]},
                     "align_y":{"type":"string","enum":["TOP","TOP_BASELINE","CENTER","BOTTOM_BASELINE","BOTTOM"]},
                     "location":vec3("Location."),"rotation_deg":vec3("Rotation.")}), &["name","text"])),
        m("place_many", "Put many copies of one or more objects in rows or a ring in one call, each a little different: 40 houses along a street, chairs around a table, columns, trees in an orchard. Copies are ordinary objects that share the original's mesh, and take its children along. With several objects they are mixed evenly. Each copy stands with its lowest point on the ground.",
          obj(json!({"objects":{"type":"array","minItems":1,"maxItems":32,"items":name("Object to copy. What is parented to it comes along.")},
                     "count":{"type":"integer","minimum":1,"maximum":5000,"description":"Copies in all, over all rows."},
                     "rows":{"type":"integer","minimum":1,"maximum":1000,"description":"Default 1. 40 in 2 rows is 20 and 20."},
                     "spacing":{"type":"array","minItems":2,"maxItems":2,"items":num(0.001, 10000.0, "Meters."),"description":"Meters from neighbor to neighbor in a row, and from row to row, middle to middle. Default: a little more than the largest object."},
                     "radius":num(0.001, 100000.0, "A ring this wide around center, instead of rows."),
                     "facing":{"type":"string","enum":["same","inward","outward"],"description":"Which way fronts (-Y) look: inward is across the street, or to the middle of the ring."},
                     "center":vec3("Middle of the layout, meters. Default 0, 0, 0."),"heading_deg":num(-360.0, 360.0, "Turns the whole layout. Rows run along X at 0."),
                     "vary":obj(json!({"move":num(0.0, 10000.0, "Up to this many meters off its place."),"turn_deg":num(0.0, 180.0, "Up to this many degrees."),"size":num(0.0, 0.9, "Share: 0.1 is 90% to 110%.")}), &[]),
                     "on":name("Mesh to stand on, such as the terrain. Default: height of center."),"seed":{"type":"integer","minimum":0,"maximum":1000000,"description":"Another number gives other differences."},
                     "name":name("Name of the copies; a number is added."),"collection":name("Collection to put them in. Default: a new one."),
                     "hide_originals":{"type":"boolean","description":"Hide what was copied, so only the copies show."}}), &["objects","count"])),
        m("convert", "Convert a curve, text or metaball into a mesh (or a mesh/text into a curve).",
          obj(json!({"object":name("Object."),"to":{"type":"string","enum":["mesh","curve"]},"keep_original":{"type":"boolean"}}), &["object"])),
        m("boolean", "Cut, join or intersect with another mesh (exact solver by default), applied, with the cutter hidden. Cleans slivers and reports watertight plus any warnings.",
          obj(json!({"object":name("Mesh to change."),"cutter":name("Other mesh."),"operation":{"type":"string","enum":["difference","union","intersect"]},
                     "solver":{"type":"string","enum":["exact","float","manifold"]},"apply":{"type":"boolean"},"hide_cutter":{"type":"boolean"},"clean":{"type":"boolean","description":"Merge coincident vertices and dissolve zero-area slivers in the result (default true)."}}), &["object","cutter"])).timeout(600),
        m("mesh_info", "Mesh health: counts, triangles, n-gons, non-manifold and boundary edges, loose vertices, zero-area faces, watertight, outward normals, seams, sharp edges, UV maps, materials, bounds.",
          obj(json!({"object":name("Mesh object.")}), &["object"])).read_only(),
        u("uv_unwrap", "Unwrap meshes: smart project, angle based, conformal, minimum stretch, cube, cylinder, sphere or lightmap; optional seams from sharp edges, packing with margin, a shared texel density. Reports per-mesh islands, coverage (summed triangle area estimate), overlap (null when unchecked), out-of-bounds share and texel density. Restored if it fails.",
          obj(json!({"objects":objs,"method":{"type":"string","enum":["smart","angle_based","conformal","minimum_stretch","cube","cylinder","sphere","lightmap"]},
                     "angle_deg":{"type":"number","minimum":1,"maximum":89,"description":"Smart project island angle (default 66)."},
                     "margin":{"type":"number","minimum":0,"maximum":0.5},"seams_from_sharp":{"type":"number","minimum":1,"maximum":180,"description":"Mark seams on edges sharper than this many degrees first."},
                     "pack":{"type":"boolean"},"rotate":{"type":"boolean"},"cube_size":{"type":"number","minimum":0.001,"maximum":1000},
                     "layer":name("UV map name (made if missing; for lightmaps use a second map)."),
                     "texel_density":{"type":"number","minimum":1,"maximum":100000,"description":"Target pixels per meter."},
                     "texture_size":{"type":"integer","minimum":16,"maximum":16384}}), &["objects"])).timeout(900),
        u("uv_info", "UV numbers for a mesh: islands, coverage (summed triangle area estimate, counts overlaps and tiling), overlapping (positive-area intersections, null with overlap_reason if work limit exceeded), out-of-bounds share, texel density at a texture size.",
          obj(json!({"object":name("Mesh object."),"texture_size":{"type":"integer","minimum":16,"maximum":16384}}), &["object"])).read_only(),
        u("uv_checker", "Show a colour-grid checker on meshes to judge stretching in renders; on false puts their materials back.",
          obj(json!({"objects":objs,"on":{"type":"boolean"}}), &["objects"])),
    ]
}
