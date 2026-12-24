"""Do the exports open in real game engines? Runs the end-to-end test for its files, then
loads them in three.js, Phaser and Bevy and through the Khronos glTF Validator.

    BLENDER_PATH=... python3 tests/engines.py target/debug/blender-gpu-mcp NEW_FOLDER

Needs Node 20+ and Rust. The first run downloads the three.js, Phaser and Bevy packages.
"""
# proof: {exe} {ws}
import os, re, subprocess, sys

exe, ws = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
here = os.path.dirname(os.path.abspath(__file__))
web, bevy = os.path.join(here, "web-check"), os.path.join(here, "bevy-check")
MODELS = [("models/crate.glb", "sprites/crate.asset.json"), ("models/head_low.glb", "sprites/doodle.asset.json"), ("models/limb.glb", "sprites/crate.asset.json"),
          ("models/crate2.glb", "sprites/crate.asset.json"), ("models/vfx.glb", "sprites/crate.asset.json")]


def run(*cmd, cwd=here, ok=True):
    r = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    print("$", " ".join(cmd).replace(ws, "WORKSPACE"), "\n" + "\n".join(r.stdout.splitlines()[-12:]), flush=True)
    assert (r.returncode == 0) == ok, f"exit code {r.returncode}"
    return r.stdout


run(sys.executable, os.path.join(here, "e2e.py"), exe, ws)
if not os.path.isdir(os.path.join(web, "node_modules", "three")):
    run("npm", "ci", "--silent", cwd=web)
if not os.environ.get("BGMCP_SKIP_BROWSER_INSTALL"):
    run("npx", "playwright", "install", "chromium", cwd=web)
passed = {"three.js": 0, "Phaser": 0, "Bevy": 0}
errors = required = 0
for model, sprites in MODELS:
    out = run("node", "check.mjs", ws, model, sprites, cwd=web)
    m = re.search(r"validator: (\d+) errors, \d+ warnings, extensions used: .*, required: (.*)", out)
    errors, required = errors + int(m[1]), required + len(m[2].split())
    passed["three.js"] += "three" in out.lower()
    passed["Phaser"] += "phaser" in out.lower()
    out = run("cargo", "run", "--locked", "--release", "--quiet", "--", ws, model, sprites, cwd=bevy)
    passed["Bevy"] += len(re.findall(r"^BEVY OK", out, re.M))
assert passed["three.js"] == len(MODELS), passed
assert passed["Phaser"] == len(MODELS), passed
assert passed["Bevy"] == len(MODELS), passed
assert errors == 0, f"{errors} glTF Validator errors"
assert required == 0, f"{required} required extensions"
out = run("cargo", "run", "--locked", "--release", "--quiet", "--", ws, "models/missing.glb", "sprites/crate.asset.json", cwd=bevy, ok=False)
assert "BEVY FAIL: model did not load" in out, "a missing model must be reported, or a pass means nothing"
print("ENGINES PASS")
