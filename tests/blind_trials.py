"""The blind review harness must not be easy to fool. Real server, real Blender.

    BLENDER_PATH=... python3 tests/blind_trials.py target/debug/blender-gpu-mcp OUT_DIR
"""
# proof: {exe} {ws}
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "bench/specs/lantern-bridge.json"
EXE, OUT = sys.argv[1], Path(sys.argv[2]).resolve()
if OUT.exists() and any(OUT.iterdir()):
    sys.exit(f"{OUT} is not empty: pass a new folder")
OUT.mkdir(parents=True, exist_ok=True)


def blind(*args, ok=True):
    p = subprocess.run([sys.executable, str(ROOT / "bench/blind.py"), *map(str, args)], capture_output=True, text=True)
    said = p.stdout + p.stderr
    assert (p.returncode == 0) == ok, f"{args}: {said[-900:]}"
    return said


spec = json.loads(SPEC.read_text())
# One good trial, one whose calls are refused, one that quietly leaves something out.
broken = {**spec, "calls": [*spec["calls"], ["delete_object", {"name": "No such thing"}]]}
flat = {**spec, "calls": [c for c in spec["calls"] if c[0] != "add_modifier" and c[1].get("name") != "Lantern"]}
for name, s in (("broken", broken), ("flat", flat)):
    (OUT / f"{name}.json").write_text(json.dumps(s))
blind("run", SPEC, OUT / "good", "--exe", EXE)
assert "was refused" in blind("run", OUT / "broken.json", OUT / "refused", "--exe", EXE, ok=False)
blind("run", OUT / "flat.json", OUT / "less", "--exe", EXE)
shutil.copy(OUT / "good/scene.blend", OUT / "copy.blend")

with ThreadPoolExecutor(3) as pool:
    first = pool.submit(blind, "review", OUT / "good", OUT / "good-r1")
    less = pool.submit(blind, "review", OUT / "less", OUT / "less-r", ok=False)
    first.result()
    assert "Bridge.modifiers" in less.result() and "Lantern exists" in less.result(), less.result()
blind("review", OUT / "good", OUT / "good-r2")
a, b = (json.loads((OUT / f"good-r{i}/review.json").read_text()) for i in (1, 2))
assert a["structure"] == b["structure"] and a["structure"]["met"] == a["structure"]["of"], a["structure"]
assert {n: i["pixels_sha256"] for n, i in a["images"].items()} == {n: i["pixels_sha256"] for n, i in b["images"].items()}, "two reviews of one file saw different pictures"
print(f"two independent reviews agree: {a['structure']['met']} of {a['structure']['of']} structure checks, {len(a['images'])} pictures identical in every pixel")

# A failed trial stays on the books and cannot be compared as if it had delivered.
blind("review", OUT / "refused", OUT / "refused-r", ok=False)
assert "failed trial" in blind("pair", OUT / "good-r1", OUT / "refused-r", OUT / "no-sheet", ok=False)
assert "1 delivered nothing" in blind("ledger", OUT / "ledger.jsonl")

# An agent's work goes through the same door but is counted apart.
blind("seal", SPEC, OUT / "agent", "--scene", OUT / "copy.blend", "--arm", "agent", "--by", "a stand-in for this test")
said = blind("ledger", OUT / "ledger.jsonl")
assert "scripted: 3 tried" in said and "agent: 1 tried" in said, said

# People see left and right, never a name.
blind("pair", OUT / "good-r1", OUT / "less-r", OUT / "sheet")
shown = (OUT / "sheet/sheet.json").read_text()
assert a["trial"] not in shown and sorted(p.name for p in (OUT / "sheet").glob("*.png")) == ["front-left.png", "front-right.png", "lantern-left.png", "lantern-right.png"]
blind("vote", OUT / "sheet", "--reviewer", "test", "--answer", "front=left", "lantern=tie")
got = json.loads((OUT / "sheet.votes.jsonl").read_text())
key = json.loads((OUT / "sheet.key.json").read_text())
assert got["preferred"] == {"front": key["front"]["left"], "lantern": "tie"}, got

# Tampering is noticed: with the scene, the trial, the frozen task, an old folder and the ledger.
with open(OUT / "agent/scene.blend", "ab") as f:
    f.write(b"x")
assert "not the file that was sealed" in blind("review", OUT / "agent", OUT / "agent-r", ok=False)
trial = json.loads((OUT / "less/trial.json").read_text())
(OUT / "less/trial.json").write_text(json.dumps({**trial, "arm": "human"}))
assert "not the one in the ledger" in blind("review", OUT / "less", OUT / "less-r2", ok=False)
assert "earlier ones are kept" in blind("run", SPEC, OUT / "good", "--exe", EXE, ok=False)
rows = (OUT / "ledger.jsonl").read_text().splitlines()
(OUT / "ledger-cut.jsonl").write_text("\n".join(r for r in rows if '"failed"' not in r) + "\n")
assert "was changed, or a line before it was removed" in blind("ledger", OUT / "ledger-cut.jsonl", ok=False)
print("a changed scene, a relabelled trial, a reused folder and a dropped failure are all refused")
print("PASS blind")
