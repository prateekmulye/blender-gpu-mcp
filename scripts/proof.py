"""Which tests prove which tools? Records it from real runs, then checks it.

    BLENDER_PATH=... python3 scripts/proof.py run --exe target/debug/blender-gpu-mcp [suite ...]
    python3 scripts/proof.py check --exe target/debug/blender-gpu-mcp
    python3 scripts/proof.py table

`run` runs each suite against real Blender. When the suite passes, it writes
tests/proof/<suite>.json: how often each tool succeeded, and how often it was
refused. A suite is any file in tests/ or bench/ with a line like

    # proof: {exe} {ws}

which gives its arguments ({ws} is a new empty folder).

`check` needs no Blender. It fails when
- a tool never succeeded in a passing suite, unless tests/proof/unproven/<tool>
  holds the reason,
- a claim in tests/claims/*.json points at a test that is gone. A claim is
  {"claim": what we say, "test": the file, "line": text of the line that checks it}.

What a record means: the tool ran in Blender without an error, inside a suite
whose own checks all passed. Whether the result was measured is what the
claims say, line by line. Standard library only.
"""
import argparse, concurrent.futures, json, os, re, subprocess, sys, tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROOF = ROOT / "tests" / "proof"


def suites():
    found = {}
    for path in sorted([*ROOT.glob("tests/*.py"), *ROOT.glob("bench/*.py")]):
        m = re.search(r"^# proof:(.*)$", path.read_text(encoding="utf-8"), re.M)
        if m:
            found[path.stem] = (path, m[1].split())
    return found


def run_one(name, path, args, exe):
    with tempfile.TemporaryDirectory(prefix="bgmcp-proof-") as tmp:
        log, ws = Path(tmp) / "calls.jsonl", Path(tmp) / "ws"
        ws.mkdir()
        cmd = [sys.executable, str(path), *(a.format(exe=exe, ws=ws) for a in args)]
        r = subprocess.run(cmd, cwd=ROOT, env={**os.environ, "BGMCP_PROOF": str(log)}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if r.returncode:
            return f"FAIL {name}\n" + "\n".join(r.stdout.splitlines()[-25:])
        good, refused = Counter(), Counter()
        for line in log.read_text().splitlines() if log.exists() else []:
            call = json.loads(line)
            (good if call["ok"] else refused)[call["tool"]] += 1
        PROOF.mkdir(exist_ok=True)
        rows = {t: {"ok": good[t], "refused": refused[t]} for t in sorted({*good, *refused})}
        (PROOF / f"{name}.json").write_text(json.dumps({"suite": str(path.relative_to(ROOT)), "tools": rows}, indent=1) + "\n")
        return f"ok   {name}: {len(good)} tools, {sum(good.values())} calls, {sum(refused.values())} refused"


def run(exe, names, jobs):
    known = suites()
    for n in names:
        if n not in known:
            sys.exit(f"no suite {n}; there are: {', '.join(known)}")
    chosen = {n: known[n] for n in names or known}
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        results = [f.result() for f in [pool.submit(run_one, n, p, a, exe) for n, (p, a) in chosen.items()]]
    print("\n".join(results))
    if any(r.startswith("FAIL") for r in results):
        sys.exit(1)


def records():
    """tool -> {suite: times it succeeded}"""
    table = {}
    for f in sorted(PROOF.glob("*.json")):
        for tool, n in json.loads(f.read_text())["tools"].items():
            if n["ok"]:
                table.setdefault(tool, {})[f.stem] = n["ok"]
    return table


def listed(exe):
    ask = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "toolsets", "arguments": {}}}
    with tempfile.TemporaryDirectory() as ws:
        r = subprocess.run([exe, "serve", "--workspace", ws, "--toolsets", "all"], input=json.dumps({**ask, "method": "tools/list", "params": {}}) + "\n",
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, check=True)
    return {t["name"] for t in json.loads(r.stdout.splitlines()[0])["result"]["tools"]}


def check(exe):
    bad, table = [], records()
    tools = listed(exe)
    excused = {f.name for f in (PROOF / "unproven").glob("*")}
    for t in sorted(tools - set(table) - excused):
        bad.append(f"{t} has not succeeded in any recorded suite")
    for t in sorted(excused & set(table)):
        bad.append(f"{t} is proven now: delete tests/proof/unproven/{t}")
    for t in sorted((excused | set(table)) - tools):
        bad.append(f"{t} is recorded but the server has no such tool")
    known = suites()
    for f in PROOF.glob("*.json"):
        if f.stem not in known:
            bad.append(f"tests/proof/{f.name} has no suite any more")
    claims = 0
    for f in sorted((ROOT / "tests" / "claims").glob("*.json")):
        for c in json.loads(f.read_text(encoding="utf-8")):
            claims += 1
            path = ROOT / c["test"]
            if not path.is_file() or c["line"] not in path.read_text(encoding="utf-8"):
                bad.append(f"{f.name}: \"{c['claim']}\" points at a line that is not in {c['test']}")
    if bad:
        sys.exit("PROOF FAIL\n  " + "\n  ".join(bad))
    print(f"PROOF PASS: {len(tools & set(table))} of {len(tools)} tools succeeded in real Blender inside a passing suite, {len(excused)} not proven (reasons on file), {claims} claims tied to a check")


ap = argparse.ArgumentParser()
ap.add_argument("what", choices=["run", "check", "table"])
ap.add_argument("suite", nargs="*")
ap.add_argument("--exe", default=str(ROOT / "target/debug/blender-gpu-mcp"))
ap.add_argument("--jobs", type=int, default=2, help="suites at once")
opt = ap.parse_args()
if opt.what == "run":
    run(os.path.abspath(opt.exe), opt.suite, opt.jobs)
elif opt.what == "check":
    check(os.path.abspath(opt.exe))
else:
    for tool, by in sorted(records().items()):
        print(f"{tool}: " + ", ".join(f"{s} ({n})" for s, n in by.items()))
