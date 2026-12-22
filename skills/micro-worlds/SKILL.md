---
name: micro-worlds
description: Use for anything seen through a microscope or a macro lens - cells, tissue, an embryo dividing, bacteria, viruses, DNA, crystals, geodes, atoms, snowflakes, cloth and hair up close, neurons, blood vessels, coral, reaction-diffusion skins and alien growth, particles drifting in fluid, electron-microscope or fluorescence looks, and endless zooms. Not for landscapes or cities, and not for tiny props that are just small normal objects.
when_to_use: Microscope, microscopic, macro, cell, biology, medical, science, virus, DNA, crystal, mineral, geode, atom, molecule lattice, snowflake, fabric weave, knit, fibre, hair strand, neuron, blood vessel, coral, pattern growth, Turing pattern, Brownian, bloodstream, SEM, fluorescence, powers of ten, infinite zoom.
---

# Microscopic worlds

Enable: `toolsets {"enable":["micro","render"]}`.

Every builder follows from numbers and a seed, so you can work without seeing pictures: replies give real sizes, and `micro_info` lists what exists. If you can see images, render small and look anyway.

## Order matters

1. `micro_stage` first. It fixes the scale. Blender fails at true size (a millionth of a meter), so one scene unit stands for a number of µm. Sizes in the tools (`*_um`) are real µm; `location` and `target` are scene units, and the reply's `scale` says how big one is.
2. Build. 3. Animate. 4. `micro_stage` again to reframe or change the look. 5. `render` or `render_animation`.

- `micro_stage` with `{"field_um":30,"look":"cinematic"}`. `field_um` is the width of the picture. Good values: atoms 0.003, DNA 0.02, virus 0.2, bacterium 10, red cells 40, tissue 200, crystals 300, hair 400, cloth 4000, snowflake 2500.
- `focus_depth_um` at a tenth of `field_um` gives the thin focus that says "microscope". Leave it out when everything must be readable.
- A scene has one scale. For a jump in scale, build each part in its own scene and cut between them.

## Looks

One word switches everything the micro tools built: `micro_stage` with `{"field_um":30,"look":"sem"}`.

- `cinematic`: film light, colour, glassy skins. The default choice for a story.
- `sem`: electron microscope. Grey, bright rims, no insides. Best for surfaces: diatom, hair, cloth, pollen-like shapes.
- `fluorescence`: glowing stains on black. Best for cells and neurons. Give parts strong, different colours.
- `brightfield`: a stained slide on white, layers darken each other. Look straight down with `"elevation_deg":90`.
- `darkfield`: pale outlines on black. Best for clear things: plankton, crystals, snow.

Render them with Cycles; EEVEE is untested. Rebuild nothing: shapes and colours stay the same.

## Life

- `cell_new` with `{"name":"Cell","kind":"animal","cutaway":true}`. Kinds: animal, plant, red_blood, white_blood, bacterium, diatom.
- `tissue_new` with `{"name":"Skin","shape":"sheet","count":300,"cell_um":15,"roundness":0.4}`. Tall columns: `"stretch":[1,1,3]`. Muscle: `"stretch":[6,1,1]`. For over 1,000 cells use `"detail":2`.
- `cell_divide` with `{"name":"Embryo","generations":4,"size_um":100,"frames":[1,240]}`. 60 frames a generation reads calmly. This one also plays in a GLB: `export_model` with `"animations":true` and the names of its objects.
- `virus_new` with `{"name":"Virus","kind":"corona","spikes":60}` or `{"name":"Shell","kind":"capsid","h":2,"k":1}`.
- `dna_new` with `{"name":"DNA","sequence":"GATTACAGGCTTAACC","unzip":0.3}`.
- `branch_new` with `{"name":"Neuron","kind":"neuron","density":800}`. Kinds: neuron, vessel, mycelium, coral.

## Matter

- `crystal_new` with `{"name":"Quartz","mineral":"quartz","count":120,"size_um":80,"lean_deg":35}`. count above 1 makes a cluster.
- A geode: make a hollow mesh, then `crystal_new` with `{"name":"Lining","mineral":"quartz","color":[0.5,0.25,0.75],"count":900,"size_um":20,"on":"Rock","inward":true}`.
- An invented crystal: `crystal_new` with `{"name":"Alien","symmetry":"tetragonal","cell":[5,5,9,90,90,90],"forms":[{"hkl":[1,1,0],"distance":1},{"hkl":[1,0,2],"distance":1.6}]}`. The symmetry must fit the cell. A form that stays hidden is reported: lower its distance.
- `crystal_lattice` with `{"name":"Salt","structure":"halite","cells":[4,4,4]}` for atoms.
- `snowflake_new` with `{"name":"Flake","kind":"dendrite"}`. Change `vapour` a little for a different flake.
- `fibre_new` with `{"name":"Cloth","kind":"weave","pattern":"twill","threads":[24,24],"filaments":7}`. Kinds: weave, knit, yarn, network, hair.

## Skins and alien growth

- `pattern_grow` with `{"name":"Skin","shape":"sphere","pattern":"coral","frames":[1,120]}` for a new object.
- On your own mesh: `pattern_grow` with `{"object":"Creature","pattern":"spots","height_um":3}`. It needs even vertices (500 to 150,000), so remesh first. It replaces the mesh's materials, so work on a copy.
- Patterns: spots, stripes, coral, maze, worms, mitosis (dots that split), holes. A bigger pattern: lower `resolution`. A fuller one: more `steps` or `seeds`.

## Motion

- `micro_grow` with `{"object":"Quartz","frames":[1,96],"ease":"slow_end"}` grows anything whose reply said `growable`. Add `"reverse":true` to dissolve it.
- `micro_swarm` with `{"object":"Red","name":"Blood","motion":"flow","count":300,"region_um":[200,60,60],"speed_um_s":80,"frames":[1,120]}`. flow runs along X through a round tube. brownian jitters by the real physics: small things in thin fluid move most, and big ones hardly at all, so raise `seconds_per_second` (time-lapse) when nothing seems to move. swim is for bacteria.
- The source object stays in the scene. Move it out of the shot or hide it.
- `micro_zoom` with `{"from_um":3000,"to_um":10,"frames":[1,240],"object":"Cell"}`. A tenfold zoom in 48 to 72 frames feels steady. The scale bar is hidden because its number would be wrong.

## Check

- `micro_info`: sizes in real units, `open_edges`, swarms. Crystals report open edges because every facet has its own corners; that is normal.
- A swarm that says how many fit: lower `count` or widen `region_um`.
- GLB files carry the plain colours, not the looks, and not `micro_grow`. For growth in an engine, render sprites or video instead.
- Add story with `lighting-and-color` and `hero-frames` after the science is right.

## Limits

- This is accurate geometry for pictures, not a simulation to draw conclusions from. Sizes, angles, bond lengths and counts are real; colours and the arrangement of organelles are artistic.
- One flow is one straight tube. It does not follow the vessels of `branch_new`.
- A swarm copies one mesh: its copies cannot bend or divide.
