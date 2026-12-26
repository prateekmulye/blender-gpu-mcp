---
name: world-building
description: Use when a scene needs a whole landscape, city, road network, forest or anything measured in kilometers or hundreds of thousands of copies - eroded terrain, rivers, graded roads, street plans with buildings, rule-based scatter with camera-driven level of detail, terrain tiles and heightmaps for a game engine. Not for one set or room (environment-and-sets) or a small hand-made ground (procedural-environment).
when_to_use: World, open world, landscape, terrain, mountains, canyon, island, erosion, heightmap, city, town, streets, highway, forest, meadow, scatter, foliage, vegetation, instancing, LOD, level of detail, massive scale.
---

# Building worlds

Enable: `toolsets {"enable":["worlds","render"]}`. Add `advanced` for `set_props`.

Everything follows from numbers and seeds, so you can work without seeing pictures: each reply says what was made, `terrain_query` tells you where things can go, and `world_report` tells you what it costs. If you can see images, render small and look anyway.

## Order matters

1. **Camera** first. Level of detail is worked out from its lens and place.
2. **Terrain**, then landforms, then more erosion if you want it.
3. **Cities**, then **roads**. A city levels its ground; a road joins the city's gates. Later steps never move ground under earlier roads and cities.
4. **Props**, then **scatter**, big things first (trees, rocks, grass), each avoiding what is there.
5. `world_report`, then light and render.

A world wider than about 10 km, a planet, or a shot from orbit to the ground needs the `space` toolset: `space_place` for each place, objects given to the nearest one, then `space_origin` on the place the camera is near. `space_info` says when rounding would show.

## Terrain

- `terrain_new` with `{"name":"Land","preset":"mountains","size":4000,"resolution":513,"seed":7}`. Other presets: hills, plains, dunes, badlands, canyon, mesa, island, volcano, craters, flat. Try seeds at 257, then raise `resolution`: the character stays, the details change. 1025 takes about half a minute, 2049 several minutes.
- `water_level` counts from the lowest ground. Use it for lakes and coasts.
- Real places: `terrain_new` with `{"name":"Real","size":8000,"height":1200,"heightmap":"maps/dem.png"}`. White is high.
- Put landforms where the story needs them: `terrain_shape` with `{"terrain":"Land","features":[{"kind":"flatten","points":[[0,0]],"radius":120,"blend":80},{"kind":"river","points":[[600,900],[200,300],[-300,-1500]],"width":18,"depth":3}]}`. River points go from source to mouth, and the first must be higher than the last.
- Then weather it so new shapes blend in: `terrain_erode` with `{"terrain":"Land","rain":0.4,"talus_deg":38}`.
- A smaller place someone will keep changing: turn on `editable`. `world_apply` with `{"world":"Vale","change":{"size":200,"ground":{"relief":22,"erosion":0.7},"springs":[{"id":"beck"}],"dams":[{"id":"dam","height":5}]}}` gives valleys, a river that finds its way down, and a dam with its lake. Then `water_check` names hollows and water that runs uphill. A waterfall is `"falls":[{"id":"force","height":4}]`, a lake on the stream `"ponds":[{"id":"lake","at":[0,-30],"radius":18,"length":60,"on":"beck"}]`, and rings where something touches the water `"rings":[{"id":"splash","object":"Fish"}]`.
- To give such a place another look and keep its layout: `world_apply` with `{"world":"Vale","change":{"style":{"construction":"stone","palette":"moss","density":0.6,"mood":"golden_evening"}}}`. One choice alone works too. Look at it, then change the next one; `null` takes one away.
- To pass a place on, or to start from one: `kit_save` (toolset studio) makes one .zip with the world, its models and their licenses; the other person calls `kit_check`, settles what it stops at together with the artist, then `kit_use`. To lay a place out by hand, the artist draws from above on layers called `path:<id>`, `stream:<id>`, `road:<id>`, `pond:<id>` or `hill:<id>`, and `world_sketch` (toolset editable) turns that into a change for `world_apply`.
- Find places: `terrain_query` with `{"terrain":"Land","find":5,"radius":200}` lists peaks and the flattest spots that fit a 200 m radius. Pass `points` to read height and slope anywhere.

## Cities and roads

- `city_new` with `{"name":"Town","terrain":"Land","style":"oldtown","layout":"organic","center":[0,0],"size":[700,600],"seed":3}`. Styles: downtown, megacity, oldtown, suburb, industrial. Layouts: grid, organic, radial. Put it on a flat spot: the whole city stands on one level, so `biggest_height_change` in the reply should be small.
- For night use `"lit_windows":0.4`.
- One building or a small town that someone will look at closely, or keep changing: turn on `buildings`. `building_make` with `{"id":"temple","style":"temple","at":[0,0],"bays":3}`, later `{"id":"temple","bays":5}`. `town_make` with `{"id":"town","layout":"market","look":"old_town","houses":12}`. Then `building_check` with `{"id":"town"}`. When the camera goes indoors: `building_make` with `{"id":"home","inside":"furnished"}`; the reply names the rooms, and `{"id":"home","rooms":{"1.1_0":"study"}}` changes one. Daylight indoors is dim, as in life: raise the exposure or set `lit`. Do not stack boxes for walls and roofs.
- `road_new` with `{"name":"Pass","terrain":"Land","points":[[350,0],[1500,900]],"route":true,"max_grade":8}`. Start at one of the city's `gates`. `route` finds a way around steep ground. The reply gives the steepest climb and the soil cut and filled. If it can't hold the grade, add points, allow a longer way or raise `max_grade`.
- Highways 3-6 percent, mountain roads 8-12.

## Scatter

- Make 2-4 variants: `prop_new` with `{"name":"Pine A","kind":"pine","seed":1,"location":[0,0,-500]}`. Kinds: pine, broadleaf, bush, grass, rock, lamp. Your own meshes work too: `lod_make` with `{"object":"Statue"}` first, or scatter does without far levels. Keep sources out of sight.
- A forest: `scatter` with `{"name":"Forest","surface":"Land","objects":["Pine A","Pine B"],"density":0.05,"min_distance":3,"slope":[0,38],"height":[40,900],"height_blend":60,"clump":{"size":150,"cover":0.65},"avoid":[{"object":"Pass","distance":8},{"object":"Town Buildings","distance":10},{"object":"Town Streets","distance":8}],"sink":0.2,"lod_pixels":3}`.
- Rocks lean with the ground: `scatter` with `{"name":"Scree","surface":"Land","objects":["Rock"],"density":0.01,"slope":[28,60],"scale":[0.3,2.5],"align":0.8}`.
- Grass only near the camera: `scatter` with `{"name":"Meadow","surface":"Land","objects":["Grass"],"density":3,"center":[-900,-1200],"radius":120,"slope":[0,35],"align":0.5}`.
- Where water ran: `scatter` with `{"name":"Riverside","surface":"Land","objects":["Bush"],"density":0.02,"mask":{"name":"flow","min":0.5}}`. Other masks: slope, wear, sediment, road.
- Street lamps: `scatter` with `{"name":"Lamps","along":"Town Kerbs","objects":["Lamp"],"spacing":28}`. Along a road, add `"offset":5,"both_sides":true`.
- `density` counts tries before the rules, `count` is exact, and `min_distance` alone packs the ground full. The reply lists how many each rule dropped.
- `lod_pixels` is how much a shape may be off, in pixels, before a nearer level is used: 1 for hard objects, 3-6 for leaves.
- If you change the lens or resolution, run `scatter` again with `"replace":true`.

## To a game engine

- `terrain_tiles` with `{"terrain":"Land","tiles":4,"lods":3}`, then `export_model` one tile at a time, as `"Land x00 y00 LOD0"`. The ground colour goes along as vertex colour.
- Or hand over a heightmap: `terrain_heightmap` with `{"terrain":"Land","output":"maps/land.png"}` and use `black_is` and `white_is` for the height range. Masks save the same way for texturing.
- Trees: `scatter_to_objects` with `{"layer":"Forest","center":[0,0],"radius":100,"lod":1,"max":250}`, then `export_model` with their names (at most 256 a file). They share meshes, so files stay small. Export a chunk at a time.
- City windows, road lines and surface patterns are Blender shaders. A GLB carries the plain colours as vertex colours; bake textures first if you need more.

## Check

- `world_report`: look at `complete` first. A `null` means not known, never zero, and `not_counted` says why. Then `instances_drawn`, `triangles_on_screen_side` against `triangles_without_lod`, and a `warning` when the camera's clip distance cuts the world off. Fix that with `camera_lens` with `{"clip":[1,20000]}`.
- `render` small. The skyline should read, no trees on roads or roofs, no bald edge at the far side of the terrain. The sky is black below the horizon, so if a dark strip shows past the edge, lower the camera or frame the edge behind high ground.

## Limits

- Cities are level: no hillside streets. Roads have no bridges or tunnels.
- The terrain mesh itself has one level of detail in Blender. Keep it at 1025 or below unless the camera is close; tiles are for engines.
- `camera_cull` saves memory but also drops shadows and reflections of what is outside the picture.
