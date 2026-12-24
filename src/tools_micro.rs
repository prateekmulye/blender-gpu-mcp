//! Micro toolset: cells, tissue, dividing embryos, viruses, DNA, crystals and
//! their atoms, snowflakes, fibres, neurons and vessels, reaction-diffusion
//! patterns, swarms, microscope looks and endless zooms. Everything follows
//! from a seed. Lengths ending in _um are micrometres.

use serde_json::{json, Value};

use crate::tools::{name, obj, vec3, Tool};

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

fn um(desc: &str) -> Value {
    num(1e-5, 1e6, desc)
}

fn rgb(desc: &str) -> Value {
    json!({"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":0,"maximum":1},"description":desc})
}

fn triple(min: f64, max: f64, desc: &str) -> Value {
    json!({"type":"array","minItems":3,"maxItems":3,"items":{"type":"number","minimum":min,"maximum":max},"description":desc})
}

fn ints(n: usize, min: i64, max: i64, desc: &str) -> Value {
    json!({"type":"array","minItems":n,"maxItems":n,"items":{"type":"integer","minimum":min,"maximum":max},"description":desc})
}

fn frames(desc: &str) -> Value {
    ints(2, 0, 1_048_574, desc)
}

fn seed() -> Value {
    int(
        0,
        2_147_483_647,
        "Same seed and arguments, same result (default 0).",
    )
}

fn location() -> Value {
    vec3("Place in scene units (default 0, 0, 0).")
}

fn fresh() -> Value {
    name("Name of the new object. It must be free.")
}

/// Adds the arguments most builders share.
fn made(mut props: Value, required: &[&str]) -> Value {
    props["name"] = fresh();
    props["location"] = location();
    props["color"] = rgb("Main colour, r g b 0 to 1.");
    let mut need = vec!["name"];
    need.extend(required);
    obj(props, &need)
}

const SLOW: u64 = 1800;

pub fn tools() -> Vec<Tool> {
    let t = |name, desc, schema| Tool::new("micro", name, desc, schema);
    vec![
        t("micro_stage", "Set the scale of a microscopic scene and make its camera, lights, background and scale bar. Call it first: field_um is how much world the picture shows from left to right. Call it again to reframe or switch the imaging look; the scale itself is fixed once something is built. Looks: cinematic, sem (electron microscope, grey), fluorescence, brightfield (stained slide), darkfield.",
            obj(json!({"field_um":num(1e-4, 1e5, "Width of the view in µm (default 100). Red cell 8, tissue 200, snowflake 2500, virus 0.2, DNA 0.02, atoms 0.003."),
                "um_per_unit":num(1e-6, 1e5, "µm in one scene unit (default field_um / 10). Set only before building."),
                "look":pick(&["cinematic","sem","fluorescence","brightfield","darkfield"], "Imaging look for everything the micro tools made (default: keep, first cinematic)."),
                "target":vec3("Point to look at, scene units (default 0, 0, 0)."),"elevation_deg":num(-90.0, 90.0, "Camera height angle; 90 looks straight down (default 35)."),
                "azimuth_deg":num(-360.0, 360.0, "Camera direction around Z (default -60)."),"lens_mm":num(10.0, 400.0, "Default 70. Longer is flatter."),
                "focus_depth_um":num(0.0, 1e6, "Depth that stays sharp; 0 keeps all sharp (default 0). A tenth of field_um looks like a microscope."),
                "scale_bar":flag("Show a labelled scale bar in the picture (default true).")}), &[])),
        t("cell_new", "One detailed cell as a mesh. animal and plant cells hold a nucleus, organelles and vesicles that never cut each other; red_blood has the measured human shape and volume.",
            made(json!({"kind":pick(&["animal","plant","red_blood","white_blood","bacterium","diatom"], "Default animal."),
                "size_um":um("Largest width in µm, or body length for a bacterium (default the usual size of the kind)."),
                "cutaway":flag("animal, plant: open a quarter of the wall towards the default camera (default false)."),
                "nucleus":flag("animal, plant: false leaves its place empty (default true)."),"seed":seed()}), &[])),
        t("tissue_new", "Up to 3,000 packed cells that share walls the way real tissue does, each with a nucleus. sheet is one layer, block and ball are solid. Growable with micro_grow.",
            made(json!({"shape":pick(&["sheet","block","ball"], "Default sheet."),"count":int(2, 3000, "Cells (default 200)."),"cell_um":um("Mean cell size in µm (default 15)."),
                "gap_um":num(0.0, 1e5, "Space between neighbours in µm (default 0.3, at most 0.4 of cell_um)."),"roundness":num(0.0, 1.0, "0 is sharp polygons, 1 soft pebbles (default 0.4)."),
                "stretch":triple(0.2, 8.0, "Stretch of the whole packing in x, y, z: [1,1,3] gives tall columns, [3,1,1] muscle-like cells."),
                "nuclei":flag("Default true. false makes solid cells."),"nucleus_color":rgb("r g b."),"detail":int(2, 5, "Mesh detail per cell (default 3; 2 for thousands of cells)."),"seed":seed()}), &[])).timeout(SLOW),
        t("cell_divide", "Animate an egg dividing: the chromosomes line up and part, the neck pinches, the daughters round up and nestle, for 1 to 6 generations (2 to 64 cells). Total volume stays the same on every frame. Makes a collection of keyed objects with shape keys.",
            obj(json!({"name":json!({"type":"string","minLength":1,"maxLength":40,"description":"Name of the new collection."}),"generations":int(1, 6, "Default 3."),
                "size_um":um("Width of the first cell in µm (default 100)."),"frames":frames("[start, end], start at 1 or later, at least 16 frames per generation (default the scene range)."),
                "chromosomes":int(0, 46, "Per cell (default 8). 0 makes solid cells."),"color":rgb("Cell colour."),"chromosome_color":rgb("r g b."),"seed":seed(),"location":location()}), &["name"])).timeout(SLOW),
        t("virus_new", "A virus particle. capsid is an icosahedral shell built by the Caspar-Klug rule from h and k, so T = h² + hk + k²; corona is a round envelope with spikes; phage has a shell, a tail and six legs.",
            made(json!({"kind":pick(&["capsid","corona","phage"], "Default capsid."),"size_um":um("Width in µm (default 0.03 capsid, 0.1 corona, 0.09 for the head of a phage)."),
                "h":int(0, 12, "capsid, phage: default 2 (phage 3)."),"k":int(0, 12, "capsid, phage: default 1."),"spikes":int(0, 400, "corona: default 40."),
                "accent_color":rgb("Spikes, five-fold corners or the tail."),"seed":int(0, 2_147_483_647, "corona only (default 0).")}), &[])),
        t("dna_new", "A DNA double helix with real B-form measures (2 nm wide, 0.34 nm per base pair, 10.5 pairs a turn, right-handed) and coloured base pairs: A red, T yellow, G green, C blue. Growable.",
            made(json!({"sequence":json!({"type":"string","minLength":2,"maxLength":3000,"pattern":"^[ATGCatgc]+$","description":"One strand; the other is paired to it."}),
                "length_bp":int(2, 3000, "Random sequence of this length instead (default 42)."),"unzip":num(0.0, 1.0, "Share of the length that is unwound and open at the top (default 0)."),
                "color_2":rgb("Second backbone."),"seed":seed()}), &[])),
        t("crystal_new", "A crystal with the true angles of a mineral, or of any cell, symmetry and faces you give. count above 1 makes a cluster; on spreads them over a mesh (inward: true lines a geode). Growable.",
            made(json!({"mineral":pick(&["quartz","halite","fluorite","galena","diamond","garnet","pyrite","tetrahedrite","calcite","beryl","ice","zircon","topaz","sulfur"], "Ready-made cell, symmetry, faces and colour."),
                "symmetry":pick(&["cubic","pyritohedral","tetrahedral","hexagonal","trigonal","quartz","tetragonal","orthorhombic","monoclinic","triclinic"], "Without mineral: must fit the cell."),
                "cell":json!({"type":"array","minItems":6,"maxItems":6,"items":{"type":"number","minimum":0.5,"maximum":170},"description":"Without mineral: a, b, c in Å and alpha, beta, gamma in degrees."}),
                "forms":json!({"type":"array","minItems":1,"maxItems":8,"description":"Faces that grow. Each is repeated by the symmetry. Replaces a mineral's own faces.",
                    "items":obj(json!({"hkl":ints(3, -9, 9, "Miller indices."),"distance":num(0.05, 20.0, "How far from the middle, relative to the other forms (default 1). Smaller makes bigger faces.")}), &["hkl"])}),
                "size_um":um("Longest side in µm (default 50; the largest one in a cluster)."),"count":int(1, 3000, "Default 1."),"on":name("Mesh to cover."),"inward":flag("With on: grow into the hollow (default false)."),
                "spread_um":num(0.0, 1e6, "Cluster radius in µm."),"lean_deg":num(0.0, 80.0, "How far a cluster fans out, or crystals on a mesh stray (default 25)."),
                "size_variation":num(0.0, 1.0, "Default 0.5."),"seed":int(0, 2_147_483_647, "Clusters only (default 0).")}), &[])).timeout(SLOW),
        t("crystal_lattice", "The atoms of a real crystal as balls and sticks, at measured positions, up to 12,000 atoms. Use a field_um near 0.003.",
            obj(json!({"name":fresh(),"structure":pick(&["halite","cesium_chloride","diamond","silicon","zinc_blende","fluorite","gold","iron","graphite","ice","perovskite"], "Default halite (table salt)."),
                "cells":ints(3, 1, 40, "Unit cells along a, b, c (default 3, 3, 3)."),"atom_scale":num(0.05, 1.5, "Ball size as a share of the covalent radius (default 0.4). 1.5 with bonds off fills the space."),
                "bonds":flag("Default true."),"location":location()}), &["name"])).timeout(SLOW),
        t("snowflake_new", "A snow crystal grown cell by cell from vapour, with six exactly equal arms. Growable: micro_grow replays the growth.",
            made(json!({"kind":pick(&["dendrite","fern","stellar","sector","plate"], "Default dendrite. plate is the fullest."),"vapour":num(0.05, 0.98, "Moisture far away, instead of the preset. More fills the arms."),
                "feed":num(0.0, 0.05, "Moisture added everywhere each step, instead of the preset."),"size_um":um("Width in µm (default 2000)."),
                "resolution":int(30, 300, "Cells from middle to edge (default 140)."),"thickness":num(0.002, 0.3, "As a share of the width (default 0.03).")}), &[])).timeout(SLOW),
        t("fibre_new", "Threads seen up close. weave and knit cross over and under without touching; yarn is twisted plies; network is a mat of wandering fibres; hair is a scaled shaft. Growable. filaments builds each thread from 7 or 19 finer ones.",
            made(json!({"kind":pick(&["weave","knit","yarn","network","hair"], "Default weave."),"thread_um":um("Thread width in µm (default 200 weave, 300 yarn and knit, 2 network, 70 hair)."),
                "pattern":pick(&["plain","twill","satin","basket"], "weave: default plain."),"threads":ints(2, 2, 120, "weave: across and along (default 16, 16). knit: stitches and rows, at most 80 (default 10, 10)."),
                "spacing":num(1.5, 5.0, "weave: distance between threads in thread widths (default 1.7)."),"color_2":rgb("weave: the crossing threads."),
                "filaments":json!({"type":"integer","enum":[1,7,19],"description":"yarn, weave, knit: default 1."}),"twist":num(-1.5, 1.5, "yarn, weave, knit: default 0.35."),
                "plies":int(1, 6, "yarn: default 3."),"length_um":um("yarn (default 4000), hair (default 350)."),"count":int(2, 4000, "network: fibres (default 250)."),
                "size_um":um("network: width of the mat in µm (default 100)."),"alignment":num(0.0, 1.0, "network: 0 is every direction, 1 all along X (default 0)."),"seed":seed()}), &[])).timeout(SLOW),
        t("branch_new", "A branching tree that fills space: neuron (cell body, dendrites, axon with end bulbs), vessel, mycelium or coral. Every fork keeps the width law of the real thing. Growable from the root out.",
            made(json!({"kind":pick(&["neuron","vessel","mycelium","coral"], "Default neuron."),"size_um":um("Width in µm (default 400 neuron, 2000 vessel, 1500 mycelium, 30000 coral)."),
                "trunk_um":um("Width of the thickest branch in µm, under a fifth of size_um."),"density":int(20, 4000, "How many places to reach; more gives finer twigs (default 500)."),
                "flatness":num(0.0, 1.0, "1 is a flat sheet, 0 fills all directions."),"seed":seed()}), &[])).timeout(SLOW),
        t("pattern_grow", "Grow a reaction-diffusion pattern (Gray-Scott) as colour and relief: on a new sheet or sphere (give name), or on your own mesh (give object, 500 to 150,000 even vertices). With frames it plays as an animation. In place on object: keep a copy if you need the original.",
            obj(json!({"name":fresh(),"object":name("Your mesh to grow on, instead of a new one."),"pattern":pick(&["coral","spots","stripes","mitosis","holes","maze","worms"], "Default coral."),
                "feed":num(0.0, 0.12, "Instead of the pattern's own."),"kill":num(0.0, 0.08, "Instead of the pattern's own."),"steps":int(100, 20000, "How long it grows (default 4000)."),
                "seeds":int(1, 500, "Starting drops (default 12)."),"seed":seed(),"frames":frames("[start, end] to animate the growth."),"stages":int(1, 40, "With frames: shapes along the way (default 12)."),
                "height_um":num(0.0, 1e5, "Relief in µm (default 1.5% of the size)."),"color":rgb("Ground."),"color_2":rgb("Pattern."),
                "shape":pick(&["sheet","sphere"], "New object: default sheet."),"size_um":um("New object: width in µm (default 200)."),"resolution":int(40, 320, "New object: default 160."),"location":location()}), &[])).timeout(SLOW),
        t("micro_grow", "Animate a crystal, cluster, snowflake, tissue, DNA, fibre or branch growing from nothing to its full shape, in the order it really forms. Plays in renders; a GLB gets the shape at the current frame.",
            obj(json!({"object":name("An object whose reply said growable."),"frames":frames("[start, end] (default the scene range)."),
                "ease":pick(&["linear","smooth","slow_start","slow_end"], "Default linear."),"reverse":flag("Dissolve instead (default false).")}), &["object"])),
        t("micro_swarm", "Copies of an object, up to 3,000, that share its mesh and move without running into each other: brownian (real diffusion for the size, temperature and thickness of the fluid), flow (through a round tube along X, fastest in the middle), swim (runs and tumbles) or still. Makes a collection.",
            obj(json!({"object":name("Mesh to copy. It stays where it is; hide or move it if you don't want it in the shot."),"name":json!({"type":"string","minLength":1,"maxLength":50,"description":"Name of the new collection."}),
                "count":int(1, 3000, "Default 100."),"motion":pick(&["brownian","flow","swim","still"], "Default brownian."),"region_um":triple(1e-4, 1e6, "Box in µm that they stay in (default 100, 100, 100). flow uses the round tube inside it."),
                "frames":frames("[start, end] (default the scene range)."),"key_every":int(1, 50, "Frames between keys (default 2)."),"seconds_per_second":num(1e-9, 1e6, "Real seconds shown in one second of film: 10 is time-lapse, 0.01 slow motion (default 1)."),
                "temperature_c":num(0.0, 100.0, "brownian: default 25."),"viscosity_mpa_s":num(0.01, 1e5, "brownian: default 0.89 (water)."),"speed_um_s":num(0.001, 1e6, "flow: in the middle (default 100). swim: default 25."),
                "seed":seed(),"location":location()}), &["object","name"])).timeout(SLOW),
        t("micro_zoom", "Zoom the camera from one field of view to another at a constant rate, up to a million times, with the target held in the middle. Hides the scale bar, whose number would be wrong. Chain shots for a longer zoom.",
            obj(json!({"from_um":num(1e-4, 1e7, "View width at the start, µm."),"to_um":num(1e-4, 1e7, "View width at the end, µm."),"frames":frames("[start, end] (default the scene range)."),
                "target":vec3("Point to zoom at, scene units (default 0, 0, 0)."),"object":name("Zoom at the middle of this object instead."),"orbit_deg":num(-720.0, 720.0, "Turn around the target on the way (default 0).")}), &["from_um","to_um"])),
        t("micro_info", "Scale, look, and every micro object with its size in µm, vertices, open edges and whether it can grow; swarms with their counts.",
            obj(json!({}), &[])).read_only(),
    ]
}
