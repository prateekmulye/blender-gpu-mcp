#!/usr/bin/env bash
# Local gate (GitHub Actions is not used): format, lint, unit tests, policy
# checks, and the end-to-end + engine checks when Blender is available.
#
#   scripts/check.sh                 # unit + policy checks
#   BLENDER_PATH=... scripts/check.sh --e2e   # also drive real Blender and load the
#                                              # exports in three.js, Phaser and Bevy
set -euo pipefail
cd "$(dirname "$0")/.."
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
python3 -m py_compile addon/gpu_mcp_bridge/*.py

# Policy: no network clients, no telemetry, no arbitrary code execution.
if cargo tree --locked -e normal --prefix none | grep -Eiq '^(reqwest|hyper|ureq|curl|isahc|surf|attohttpc|sentry|opentelemetry)'; then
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
python3 scripts/proof.py check   # every tool and claim still has its evidence
python3 scripts/counts.py --check   # the numbers in the docs are the server's own
python3 tests/localpaint_check.py   # local image-model helper against a fake ComfyUI server
python3 tests/localgen_check.py   # local open-model runner: pack integrity, LTX command, ComfyUI client
# A merge can drop a line below without a conflict. Every suite with claims must be run here.
for suite in $(grep -oh '"test": *"tests/[a-z_0-9]*\.py"' tests/claims/*.json | sort -u | grep -o 'tests/[a-z_0-9]*\.py'); do
  grep -v "^ *#" "$0" | grep -q -- " $suite" || { echo "FAIL: $suite has claims but check.sh does not run it" >&2; exit 1; }
done
python3 scripts/coverage.py check   # the map of Blender is complete and says what the runs say
echo "policy checks passed"

if [[ "${1:-}" == "--e2e" ]]; then
  cargo build --locked
  python3 tests/live.py target/debug/blender-gpu-mcp
  ws=$(mktemp -d)
  python3 tests/dump_schemas.py target/debug/blender-gpu-mcp "$ws/tools.json"
  python3 tests/skills_check.py --schemas "$ws/tools.json"   # every skill example matches a real schema
  python3 scripts/agent_tools.py --check --schemas "$ws/tools.json"   # every agent allowlist names real tools
  if [[ -z "${BLENDER_PATH:-}" ]]; then
    for app in /Applications/Blender.app "$HOME/Applications/Blender.app"; do
      if [[ -x "$app/Contents/MacOS/Blender" ]]; then export BLENDER_PATH="$app/Contents/MacOS/Blender"; break; fi
    done
  fi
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
  python3 tests/e2e.py target/debug/blender-gpu-mcp "$ws"
  python3 tests/motion.py target/debug/blender-gpu-mcp "$ws/motion"
  python3 tests/crowds.py target/debug/blender-gpu-mcp "$ws/crowds"
  python3 tests/destruct.py target/debug/blender-gpu-mcp "$ws/destruct"
  python3 tests/fluids.py target/debug/blender-gpu-mcp "$ws/fluids"
  python3 tests/rigging.py target/debug/blender-gpu-mcp "$ws/rigging"
  python3 tests/handoff.py target/debug/blender-gpu-mcp "$ws/handoff-e2e"   # pack out, plate in, continuity check
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/impossible_math.py   # needs numpy, which Blender ships
  python3 tests/impossible.py target/debug/blender-gpu-mcp "$ws/impossible-e2e"
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/worlds.py
  python3 tests/worlds_e2e.py target/debug/blender-gpu-mcp "$ws/worlds"   # a small world built, rendered and exported over MCP
  python3 tests/interchange.py target/debug/blender-gpu-mcp "$ws/interchange"   # USD, Alembic, layers, color, read by a second program
  python3 tests/session_check.py target/debug/blender-gpu-mcp "$(mktemp -d "${TMPDIR:-/tmp}/bgmcp-session.XXXXXXXX")"
  python3 tests/scene_check.py target/debug/blender-gpu-mcp
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 -P tests/rigid_check.py   # the object solver alone, in Blender for its numpy
  python3 tests/footage.py target/debug/blender-gpu-mcp   # cut-outs and tracking against filmed truth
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
  "${BLENDER_PATH:-blender}" -b --factory-startup --python-exit-code 1 --python tests/micro.py   # measures cells, crystals, growth and motion
  python3 tests/micro_e2e.py target/debug/blender-gpu-mcp "$ws/micro"
  python3 tests/together.py target/debug/blender-gpu-mcp "$ws/together"   # one scene that needs most toolsets at once
  (cd tests/web-check && npm ci --silent \
    && { [[ -n "${BGMCP_SKIP_BROWSER_INSTALL:-}" ]] || npx playwright install chromium; } \
    && node check.mjs "$ws" models/crate.glb sprites/crate.asset.json)
  (cd tests/web-check && node check.mjs "$ws" models/head_low.glb sprites/doodle.asset.json)  # baked normal map, Grease Pencil sheet
  (cd tests/web-check && for m in tiles grove town; do node check.mjs "$ws" "worlds/models/$m.glb" sprites/crate.asset.json; done)  # terrain, trees, city
  (cd tests/web-check && node check.mjs "$ws" models/limb.glb sprites/crate.asset.json)  # skin, morph target, clips that move
  (cd tests/web-check && node check.mjs "$ws" models/crate2.glb sprites/crate.asset.json)  # modeled, boolean, unwrapped
  (cd tests/web-check && node check.mjs "$ws" models/vfx.glb sprites/crate.asset.json)  # rigid bodies as keys, cloth as morph targets
  (cd tests/web-check && node check.mjs "$ws" motion/models/walker.glb sprites/crate.asset.json)  # a walking, talking character
  (cd tests/web-check && node check.mjs "$ws" crowds/models/hero.glb sprites/crate.asset.json)  # a character taken out of a crowd
  (cd tests/web-check && node check.mjs "$ws" destruct/models/ruin.glb sprites/crate.asset.json)  # a broken wall and a crumbled post
  (cd tests/bevy-check && cargo run --release -- "$ws" models/crate.glb sprites/crate.asset.json)
  (cd tests/bevy-check && cargo run --release -- "$ws" models/head_low.glb sprites/doodle.asset.json)
  (cd tests/bevy-check && cargo run --release -- "$ws" models/limb.glb sprites/crate.asset.json)
  (cd tests/bevy-check && cargo run --release -- "$ws" models/crate2.glb sprites/crate.asset.json)
  (cd tests/bevy-check && cargo run --release -- "$ws" models/vfx.glb sprites/crate.asset.json)
  # A loader error must reach the shell. A cargo/build error is not evidence of this.
  status=0
  (cd tests/bevy-check && cargo run --locked --release -- "$ws" models/missing.glb sprites/crate.asset.json) \
    >"$ws/bevy-missing.log" 2>&1 || status=$?
  if [[ "$status" != 1 ]] || ! grep -Eq '^BEVY FAIL: model did not load: Path not found: .*missing\.glb' "$ws/bevy-missing.log"; then
    cat "$ws/bevy-missing.log" >&2
    echo "FAIL: expected exit 1 and a missing-model diagnostic, got exit $status" >&2
    exit 1
  fi
  for format in auto jpeg; do
    (cd tests/bevy-check && cargo run --locked --release -- "$ws" "models/checker-$format.glb" sprites/crate.asset.json) \
      | tee "$ws/bevy-$format.log"
    if ! grep -Eq '^BEVY OK: .* 1 color maps[)]' "$ws/bevy-$format.log"; then
      echo "FAIL: expected one decoded color map for checker-$format.glb" >&2
      exit 1
    fi
  done
fi
