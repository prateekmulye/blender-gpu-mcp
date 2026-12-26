#!/usr/bin/env bash
# Local gate (GitHub Actions is not used): format, lint, unit tests, policy
# checks, and the end-to-end + engine checks when Blender is available.
#
#   scripts/check.sh                 # unit + policy checks
#   BLENDER_PATH=... scripts/check.sh --e2e   # also drive real Blender and load the
#                                              # exports in three.js, Phaser and Bevy
set -euo pipefail
cd "$(dirname "$0")/.."
export BGMCP_HEADLESS=1   # no windows; tests/live_hands.py, live_render*.py open their own
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
python3 -m py_compile addon/gpu_mcp_bridge/*.py

# Policy: no network clients, no telemetry, no arbitrary code execution.
if cargo tree --locked -e normal --prefix none | grep -Ei '^(reqwest|hyper|ureq|curl|isahc|surf|attohttpc|sentry|opentelemetry)' >/dev/null; then
  echo "FAIL: an HTTP or telemetry crate is in the dependency tree" >&2; exit 1
fi
if grep -En '^\s*(import|from)\s+(urllib|http|requests|ftplib|smtplib|xmlrpc)' addon/gpu_mcp_bridge/*.py; then
  echo "FAIL: the add-on imports a network module" >&2; exit 1
fi
if grep -En '\b(exec|eval|compile)\s*\(|__import__|subprocess|os\.system' addon/gpu_mcp_bridge/*.py; then
  echo "FAIL: the add-on can run arbitrary code" >&2; exit 1
fi
if grep -n '0\.0\.0\.0' addon/gpu_mcp_bridge/*.py src/*.rs; then
  echo "FAIL: something binds beyond loopback" >&2; exit 1
fi
python3 tests/skills_check.py
python3 scripts/agent_tools.py --check
python3 tests/screenplay.py
cargo build --locked
python3 scripts/proof.py check --exe target/debug/blender-gpu-mcp   # every tool and claim has a recorded run, and the pages say what the runs say
python3 scripts/counts.py --check   # the numbers in the docs are the server's own
python3 tests/localpaint_check.py   # local image-model helper against a fake ComfyUI server
python3 tests/localgen_check.py   # local open-model runner: pack integrity, LTX command, ComfyUI client
# A merge can drop a line below without a conflict. Every suite with claims must be run here.
lines=$(grep -v "^ *#" "$0")
for suite in $(grep -oh '"test": *"tests/[a-z_0-9]*\.py"' tests/claims/*.json | sort -u | grep -o 'tests/[a-z_0-9]*\.py'); do
  [[ "$lines" == *" $suite"* ]] || { echo "FAIL: $suite has claims but check.sh does not run it" >&2; exit 1; }
done
python3 scripts/catalog.py check --exe target/debug/blender-gpu-mcp   # the catalog page says what the server says
python3 scripts/coverage.py check   # the map of Blender is complete and says what the runs say
echo "policy checks passed"

if [[ "${1:-}" == "--e2e" ]]; then
  cargo build --locked
  python3 tests/live.py target/debug/blender-gpu-mcp
  python3 tests/live_hands.py target/debug/blender-gpu-mcp   # an artist and the assistant in one open window
  if [[ "$(uname)" == Linux ]]; then   # they press real keys and look at the screen, by way of X11
    python3 tests/live_render.py target/debug/blender-gpu-mcp   # a render seen while it is made; needs ImageMagick
    python3 tests/live_render_safe.py target/debug/blender-gpu-mcp   # and what it must never do to the scene and the pictures
    python3 tests/live_render_own.py target/debug/blender-gpu-mcp  # in a Blender that the artist opened, whose screen stays as it is
    python3 tests/live_render_after.py target/debug/blender-gpu-mcp  # a timeline that plays, and what the artist does right after a render
  else
    echo "SKIPPED: tests/live_render*.py (Linux only)"
  fi
  python3 tests/answers_e2e.py target/debug/blender-gpu-mcp   # yes, no and take it back, pressed in one of two open Blenders
  ws=$(mktemp -d)
  python3 tests/dump_schemas.py target/debug/blender-gpu-mcp "$ws/tools.json"
  python3 tests/skills_check.py --schemas "$ws/tools.json"   # every skill example matches a real schema
  python3 scripts/agent_tools.py --check --schemas "$ws/tools.json"   # every agent allowlist names real tools
  if [[ -z "${BLENDER_PATH:-}" ]]; then
    for app in /Applications/Blender.app "$HOME/Applications/Blender.app"; do
      if [[ -x "$app/Contents/MacOS/Blender" ]]; then export BLENDER_PATH="$app/Contents/MacOS/Blender"; break; fi
    done
  fi
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/answers.py   # the Assistant tab: yes, no, leave a part out
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/scene_state.py
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/motion_math.py
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/motion_blender.py
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/human_motion.py
  # Against 57 recorded people. The recordings are a 717 MB download, see the top of the file.
  if [[ -n "${WALK_DATA:-}" ]]; then
    "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/recorded_walk.py -- "$WALK_DATA"
  else
    echo "SKIPPED: tests/recorded_walk.py (set WALK_DATA to the unpacked recordings)"
  fi
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/fluids_blender.py
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/fluidsim_blender.py
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/vehicles_blender.py   # tyres, traffic
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/effects_blender.py   # clothes, tracks, sound, scopes, VDB files
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/faults_blender.py   # keys, render settings, export numbers, paint
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/one_back_blender.py   # one object goes back, the rest stays
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/keys_pictures.py   # keys moved, stretched, copied; pictures that play
  python3 tests/keeps.py run target/debug/blender-gpu-mcp "$ws/keeps"   # one setting asked for, one setting changed (about 10 minutes)
  python3 tests/tool_cards.py target/debug/blender-gpu-mcp   # every tool's card, its refusals, and what each way of connecting lists
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/camera_solve.py   # solves against known cameras, and refusals
  python3 tests/release_gate.py target/debug/blender-gpu-mcp "$ws/gate"   # no silent wrong target, lost hand edit, hidden overrun or old frame passed off as new
  python3 tests/faults.py target/debug/blender-gpu-mcp "$ws/faults"   # stopped at every point, nothing lost or doubled
  python3 tests/jobs.py target/debug/blender-gpu-mcp "$ws/jobs"   # long work in the background, two apps on one folder
  python3 tests/undo.py target/debug/blender-gpu-mcp "$ws/undo"   # every kind of change taken back and compared
  python3 tests/undo_opened.py target/debug/blender-gpu-mcp "$ws/undo_opened"   # the same in a file an artist made, with linked assets
  python3 tests/continues.py target/debug/blender-gpu-mcp "$ws/continues"   # long renders and sets of files, stopped and picked up
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/playback_blender.py   # physics nobody played yet
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/same_picture_blender.py   # reused frames are really unchanged
  python3 tests/plain_edits.py target/debug/blender-gpu-mcp "$ws/plain"   # small edits in plain words change that thing and nothing else
  python3 tests/receipts.py target/debug/blender-gpu-mcp "$ws/receipts"   # what every call says it did, against the disk
  python3 tests/lost_files.py target/debug/blender-gpu-mcp "$ws/lost"   # lost textures and sounds are found again, never guessed
  python3 tests/draft_quality.py target/debug/blender-gpu-mcp "$ws/draft"   # how far a draft is from the finished picture, worked out twice
  if [[ "$(uname)" == Linux ]]; then
    python3 tests/whole_files.py run target/debug/blender-gpu-mcp "$ws/whole-files"   # no half-written file where you would look (about 20 minutes)
  fi
  python3 tests/blind_trials.py target/debug/blender-gpu-mcp "$ws/blind"   # sealed trials and independent reviews
  python3 tests/video_features.py target/debug/blender-gpu-mcp "$ws/video-features"   # every kind of work in one overview video
  python3 tests/dam_break.py --picture docs/images/dam-break.svg   # the liquid against a laboratory dam break, 5 minutes
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/style_math.py        # look ruler and search, needs numpy
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/style_state.py       # a style comes off without a trace
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/style_calibrate.py   # the ruler finds the same look in another scene
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/crowd_math.py
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/crowd_blender.py
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/surface_math.py   # needs numpy, which Blender has
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/destruct_blender.py
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/rig_blender.py
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/matter_blender.py   # natural motion against formulas
  BLENDER_PATH="${BLENDER_PATH:-$(command -v blender)}" \
    python3 tests/sculpt_precision.py target/debug/blender-gpu-mcp "$ws/sculpt-precision"
  python3 tests/engines.py target/debug/blender-gpu-mcp "$ws"   # tests/e2e.py first, then its exports in three.js, Phaser and Bevy
  python3 tests/safety.py target/debug/blender-gpu-mcp "$(mktemp -d)"   # escapes, sockets, operators that run code
  python3 tests/gpu.py target/debug/blender-gpu-mcp "$(mktemp -d)"   # which device renders, and says so
  python3 tests/motion.py target/debug/blender-gpu-mcp "$ws/motion"
  python3 tests/crowds.py target/debug/blender-gpu-mcp "$ws/crowds"
  python3 tests/dragon.py target/debug/blender-gpu-mcp "$ws/dragon"
  python3 tests/destruct.py target/debug/blender-gpu-mcp "$ws/destruct"
  python3 tests/fluids.py target/debug/blender-gpu-mcp "$ws/fluids"
  python3 tests/rigging.py target/debug/blender-gpu-mcp "$ws/rigging"
  python3 tests/handoff.py target/debug/blender-gpu-mcp "$ws/handoff-e2e"   # pack out, plate in, continuity check
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/impossible_math.py   # needs numpy, which Blender ships
  python3 tests/impossible.py target/debug/blender-gpu-mcp "$ws/impossible-e2e"
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/worlds.py
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/editable.py   # worlds that keep hand edits
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/plants.py   # trees that hold up close, and plants that choose their places
  python3 tests/editable_e2e.py target/debug/blender-gpu-mcp "$ws/editable"   # an artist and an AI take turns on two scenes
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/buildings.py   # a temple from three to five bays, towns walked door to door
  python3 tests/buildings_e2e.py target/debug/blender-gpu-mcp "$ws/buildings"   # the same through the server, saved, reopened and rendered
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/water.py   # valleys, rivers and dams: every drop is followed to where it ends
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/weather.py   # rain, snow and wind over an editable world, and that they move nothing
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/water_looks.py   # what a rendered pond shows against Snell and Fresnel, falls, lakes and rings
  python3 tests/water_e2e.py target/debug/blender-gpu-mcp "$ws/water"   # a dam and a waterfall added after an artist worked on the banks
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/caves.py   # caves and tunnels: no gap between ground and rock, headroom, sculpting kept
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/ecology.py   # woods over the years: the same trees grown older, clearings that grow back, hand edits kept
  python3 tests/ecology_e2e.py target/debug/blender-gpu-mcp "$ws/ecology"   # a wood fifteen years after an artist moved one tree and felled another
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/traffic.py   # cars: apart, on their lane, all wheels down, queues at red that clear
  python3 tests/traffic_e2e.py target/debug/blender-gpu-mcp "$ws/traffic"   # cars after an artist reshaped the body and painted it
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/people.py   # people on foot: apart, feet still, a queue that moves up, nobody before a car
  python3 tests/people_e2e.py target/debug/blender-gpu-mcp "$ws/people"   # people after an artist reshaped the figure and bent a way
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/animals.py   # fish and birds: under water, apart, still feet, any frame alone
  python3 tests/animals_e2e.py target/debug/blender-gpu-mcp "$ws/animals"   # fish and birds after an artist bent a way and reshaped a body
  python3 tests/caves_e2e.py target/debug/blender-gpu-mcp "$ws/caves"   # a tunnel after an artist heaped earth at its mouth
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/routes.py   # roads and trails walked over the meshes: steepness, bends, shore, headroom
  python3 tests/routes_e2e.py target/debug/blender-gpu-mcp "$ws/routes"   # a road sent round a boulder that an artist put on it
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/maps.py   # real elevation maps, surveyed roads and streams, scans, against PROJ and known points
  python3 tests/maps_e2e.py target/debug/blender-gpu-mcp "$ws/maps"   # a real place changed after an artist worked on it and the map's files are gone
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/views.py   # plans to scale, panoramas, fisheye and pictures for two eyes, against known places
  python3 tests/views_e2e.py target/debug/blender-gpu-mcp "$ws/views"   # a drawing measured with a ruler, before and after a wall is moved
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/kits.py   # kits made in one project and used in another, damaged ones, and layouts read from a drawing
  python3 tests/kits_e2e.py target/debug/blender-gpu-mcp "$ws/kits"   # two people with a server each: one packs a yard, the other redraws it, offline
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/linked.py   # work linked from other files is never changed
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/look.py   # changes in front of a hand-made material
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/exact.py   # one point by a millimetre, and out again alone
  python3 tests/exact_e2e.py target/debug/blender-gpu-mcp "$ws/exact"   # an antenna tip on one of four ships, reversed, renamed, saved and reopened
  python3 tests/copies_e2e.py target/debug/blender-gpu-mcp "$ws/copies"   # one stone out of two thousand
  python3 tests/picture_e2e.py target/debug/blender-gpu-mcp "$ws/picture"   # the picture inside a circle, and nothing else
  python3 tests/film_e2e.py target/debug/blender-gpu-mcp "$ws/film"   # a shot from four departments
  python3 tests/level_e2e.py target/debug/blender-gpu-mcp "$ws/level"   # a game level exported again after the world changed; needs Node
  python3 tests/hero_e2e.py target/debug/blender-gpu-mcp "$ws/hero"   # a hero object whose material was made by hand
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/layout.py   # parents, placing, what cameras see, review sheets
  python3 tests/live_check.py target/debug/blender-gpu-mcp "$ws/window"   # an open Blender window; needs a display or xvfb-run
  python3 tests/layout_e2e.py target/debug/blender-gpu-mcp "$ws/layout"   # a courtyard broken in known ways; needs a display or xvfb-run
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/scale_blender.py   # copies counted against a walk of every one, limits that hold
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/space_blender.py   # the ground of a planet, stale writes, moves that would be lost
  python3 tests/space_e2e.py target/debug/blender-gpu-mcp "$ws/space"   # from orbit to an antenna, 1 mm at four light years, no popping
  python3 tests/worlds_e2e.py target/debug/blender-gpu-mcp "$ws/worlds"   # a small world built, rendered and exported over MCP
  python3 tests/interchange.py target/debug/blender-gpu-mcp "$ws/interchange"   # USD, Alembic, layers, color, read by a second program
  python3 tests/session_check.py target/debug/blender-gpu-mcp "$(mktemp -d "${TMPDIR:-/tmp}/bgmcp-session.XXXXXXXX")"
  python3 tests/scene_check.py target/debug/blender-gpu-mcp
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/rigid_check.py   # the object solver alone, in Blender for its numpy
  python3 tests/footage.py target/debug/blender-gpu-mcp   # cut-outs and tracking against filmed truth
  python3 tests/real_footage.py target/debug/blender-gpu-mcp   # camera solves on real handheld shots, a 450 MB download the first time
  python3 tests/asset_auditor.py target/debug/blender-gpu-mcp "$(mktemp -d)"   # exported products in the Khronos glTF Asset Auditor
  python3 tests/mcp_conformance.py target/debug/blender-gpu-mcp "$(mktemp -d)"   # the official MCP conformance suite
  python3 tests/measured.py target/debug/blender-gpu-mcp
  python3 tests/editorial.py target/debug/blender-gpu-mcp "$ws/editorial"   # edits out to OTIO and EDL and back, frame by frame
  python3 tests/brushes.py target/debug/blender-gpu-mcp   # repeatable strokes, refusals, and a match with recorded mouse strokes
  python3 tests/workspaces.py target/debug/blender-gpu-mcp   # what professionals do in every workspace
  python3 tests/blender_parts.py target/debug/blender-gpu-mcp   # every node, modifier, constraint and strip
  python3 bench/models.py --exe target/debug/blender-gpu-mcp --selftest   # the benchmark's own checks; no model needed
  python3 tests/surface.py target/debug/blender-gpu-mcp "$ws/surface"   # materials, bakes, projection from many views
  python3 tests/precise_check.py target/debug/blender-gpu-mcp "$(mktemp -d "${TMPDIR:-/tmp}/bgmcp-precise.XXXXXXXX")"
  python3 tests/style.py target/debug/blender-gpu-mcp "$ws/style"   # recipes, matching, exact replay, held poses
  python3 tests/matter.py target/debug/blender-gpu-mcp "$ws/matter"   # materials, forces, bake, gyroscope over MCP
  python3 tests/studio_publish.py target/debug/blender-gpu-mcp "$ws/studio-publish"
  python3 tests/asset_upgrade.py target/debug/blender-gpu-mcp "$ws/asset-upgrade"   # a new asset version in one shot of two, hand changes kept
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 --python tests/micro.py   # measures cells, crystals, growth and motion
  python3 tests/micro_e2e.py target/debug/blender-gpu-mcp "$ws/micro"
  python3 tests/together.py target/debug/blender-gpu-mcp "$ws/together"   # one scene that needs most toolsets at once
  (cd tests/web-check && for m in tiles grove town; do node check.mjs "$ws" "worlds/models/$m.glb" sprites/crate.asset.json; done)  # terrain, trees, city
  (cd tests/web-check && node check.mjs "$ws" motion/models/walker.glb sprites/crate.asset.json)  # a walking, talking character
  (cd tests/web-check && node check.mjs "$ws" crowds/models/hero.glb sprites/crate.asset.json)  # a character taken out of a crowd
  (cd tests/web-check && node check.mjs "$ws" destruct/models/ruin.glb sprites/crate.asset.json)  # a broken wall and a crumbled post
  for format in auto jpeg; do
    (cd tests/bevy-check && cargo run --locked --release -- "$ws" "models/checker-$format.glb" sprites/crate.asset.json) \
      | tee "$ws/bevy-$format.log"
    if ! grep -Eq '^BEVY OK: .* 1 color maps[)]' "$ws/bevy-$format.log"; then
      echo "FAIL: expected one decoded color map for checker-$format.glb" >&2
      exit 1
    fi
  done
fi
