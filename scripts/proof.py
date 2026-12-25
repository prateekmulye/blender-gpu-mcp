"""Proves what the project says about itself: runs the tests in real Blender and records what they measured.

    export BLENDER_PATH=/path/to/blender
    python3 scripts/proof.py run [suite ...]     # run and record; no names: everything
    python3 scripts/proof.py run --claim 'snowflake'   # only the suites behind the claims that match
    python3 scripts/proof.py page                # write docs/PROOF.md and docs/proof.html from the records
    python3 scripts/proof.py check               # needs no scene: is every tool and claim still backed?
    python3 scripts/proof.py table               # which suites used which tool
    python3 scripts/proof.py list                # the suites and what each one costs in time

A suite is a file in tests/, bench/ or scripts/ with a line like

    # proof: {exe} {ws}        a client that drives the server; {ws} is a new empty folder
    # proof: in-blender        runs inside Blender, next to the add-on's own code
    # proof:                   plain Python

plus `cargo`, the Rust unit tests. `run` writes, for each suite that passes,

    tests/proof/<suite>.json                  how often each tool succeeded and was refused
    tests/proof/runs/<machine>/<suite>.json   command, date, commit, machine, time, and for each
                                              claim the values its line compared (scripts/witness.py)
    tests/proof/runs/<machine>/<suite>.log    everything the run printed

A failed suite writes nothing and its old record is removed, so no record outlives its proof.

A claim is {"claim": what we say, "test": the file, "line": text of the line that checks it}.
`check` fails when
- a tool never succeeded in a passing suite, unless tests/proof/unproven/<tool> holds the reason,
- a claim points at a line that is gone, or that did not run in the recorded run,
- a test changed after its run was recorded,
- the proof pages, or a proof link in the README or on the website, are out of date.
`check --fresh` also fails when the server or the add-on changed since. Releases use it.
Standard library only.
"""
import argparse, concurrent.futures, datetime, hashlib, html, json, math, os, platform, re, shlex, shutil, subprocess, sys, tempfile, time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROOF = ROOT / "tests" / "proof"
RUNS = PROOF / "runs"
IN_BLENDER = ["-b", "--factory-startup", "--python-exit-code", "1", "-P"]


def suites():
    found = {"cargo": (ROOT / "Cargo.toml", ["cargo"])}
    for path in sorted([*ROOT.glob("tests/*.py"), *ROOT.glob("bench/*.py"), *ROOT.glob("scripts/*.py")]):
        m = re.search(r"^# proof:(.*)$", path.read_text(encoding="utf-8"), re.M)
        if m and path.name != "proof.py":
            found[path.stem] = (path, m[1].split())
    return found


def suite_of(test):
    """The suite that runs a claim's file."""
    if test.endswith(".rs"):
        return "cargo"
    parts = Path(test).parts
    return parts[1] if len(parts) > 2 else Path(test).stem  # tests/workspaces/02_modeling.py runs in tests/workspaces.py


def claims():
    out, ids = [], Counter()
    for f in sorted((ROOT / "tests" / "claims").glob("*.json")):
        for c in json.loads(f.read_text(encoding="utf-8")):
            slug = re.sub(r"[^a-z0-9]+", "-", c["claim"].lower()).strip("-")
            slug = f.stem + "-" + "-".join(slug.split("-")[:9])
            ids[slug] += 1
            out.append({**c, "area": f.stem, "id": slug + (f"-{ids[slug]}" if ids[slug] > 1 else ""), "suite": suite_of(c["test"])})
    return out


def digest(paths):
    h = hashlib.sha256()
    for p in sorted(paths):
        h.update(p.relative_to(ROOT).as_posix().encode() + b"\0" + p.read_bytes())
    return h.hexdigest()[:16]


def test_files(name, path):
    """The files whose change makes a record old."""
    if name == "cargo":
        return [*(ROOT / "src").glob("**/*.rs"), ROOT / "tests" / "catalog.rs"]
    folder, tests, text = path.with_suffix(""), ROOT / "tests", path.read_text(encoding="utf-8")
    known = {p for p, _args in suites().values()}
    helpers = []
    every = [p for p in tests.glob("**/*.py") if p not in known]
    for name in {p.name for p in every if p.stem in text}:
        same = [p for p in every if p.name == name]
        far = [p for p in same if f'"{name}"' in text and (p.parent == tests or p.parent.name in text) or p.parent == tests and re.search(rf"^(from|import) {p.stem}\b", text, re.M)]
        # several folders have a hands.py: the one whose folder is written right before it is meant, if there is one
        near = [p for p in far if re.search(rf'"{re.escape(p.parent.name)}"\s*[,/]\s*"{re.escape(name)}"', text)]
        helpers += near or far
    return list({path, *folder.glob("*.py"), *helpers})


def product():
    return digest([p for d in ("src", "addon", "crates") for p in (ROOT / d).glob("**/*") if p.is_file() and p.suffix in {".rs", ".py", ".txt", ".toml"}])


def sh(*cmd):
    try:
        return subprocess.run(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout.strip()
    except OSError:
        return ""


def machine(exe):
    """What this ran on. No host or user names."""
    blender = os.environ.get("BLENDER_PATH", "blender")
    gpu = sh(exe, "doctor") if Path(exe).exists() else ""
    if sys.platform == "darwin":
        cpu, system = sh("sysctl", "-n", "machdep.cpu.brand_string"), "macOS " + platform.mac_ver()[0]
    else:
        info = Path("/proc/cpuinfo").read_text() if Path("/proc/cpuinfo").exists() else ""
        cpu = (re.search(r"model name\s*: (.*)", info) or ["", platform.processor()])[1]
        system = platform.system()
        if Path("/etc/os-release").exists():
            system = "Linux, " + re.search(r'PRETTY_NAME="(.*)"', Path("/etc/os-release").read_text())[1]
    backend = next((b for b in ("METAL", "OPTIX", "CUDA", "HIP", "ONEAPI") if re.search(rf"\b{b}\b", gpu)), "CPU")
    return {"system": system, "arch": platform.machine(), "cpu": f"{cpu}, {os.cpu_count()} cores", "cycles": backend, "blender": (sh(blender, "--version").splitlines() or ["none"])[0]}


def key(m):
    return ("mac" if m["system"].startswith("mac") else "windows" if m["system"].startswith("Win") else "linux") + "-" + m["cycles"].lower()


def applies(claim, who):
    """A claim with "machine": "gpu" or "cpu" is only checked on such a machine."""
    return claim.get("machine", "") in ("", "cpu" if who["cycles"] == "CPU" else "gpu")


def command(name, path, args):
    """The command a person types, and the words this script runs."""
    rel = path.relative_to(ROOT).as_posix()
    if name == "cargo":
        words = ["cargo", "test", "--locked", "--", "--nocapture", "--test-threads=1"]
        return shlex.join(words), words
    if args == ["in-blender"]:
        return shlex.join(["$BLENDER_PATH", *IN_BLENDER, rel]).replace("'$BLENDER_PATH'", '"$BLENDER_PATH"'), None
    shown = [a.format(exe="target/release/blender-gpu-mcp", ws='"$(mktemp -d)"') for a in args]
    return " ".join(["python3", rel, *shown]), None


def run_one(name, path, args, exe, who):
    shown, words = command(name, path, args)
    home = RUNS / key(who)
    mine = [c for c in claims() if c["suite"] == name]
    with tempfile.TemporaryDirectory(prefix="bgmcp-proof-") as tmp:
        log, ws, out = Path(tmp) / "calls.jsonl", Path(tmp) / "ws", Path(tmp) / "witness.json"
        ws.mkdir()
        rel = path.relative_to(ROOT).as_posix()
        env = {**os.environ, "BGMCP_PROOF": str(log), "BGMCP_HEADLESS": "1", "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        if not words:
            env.update(BGMCP_WITNESS_RUN=rel, BGMCP_WITNESS_OUT=str(out), BGMCP_WITNESS=str(ROOT / "scripts" / "witness.py"))
            runner = env["BGMCP_WITNESS"]
            words = [os.environ.get("BLENDER_PATH", "blender"), *IN_BLENDER, runner] if args == ["in-blender"] else [sys.executable, runner, *(a.format(exe=exe, ws=ws) for a in args)]
        began = time.time()
        r = subprocess.run(words, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        took = time.time() - began
        text = r.stdout
        for real, short in ((str(ws), "WORKSPACE"), (str(Path(ws).resolve()), "WORKSPACE"), (tmp, "TMP"), (str(ROOT), "."), (os.environ.get("BLENDER_PATH") or "\0", "BLENDER"), (str(Path.home()), "~")):
            text = text.replace(real, short)
        text = re.sub(r"(?<![\w.~-])(/private)?(/var/folders/[^\s\"']*?/T|(/Users/|/home/)[^\s\"']*?/tmp|/tmp)/", "TMP/", text)
        saw = {(w["test"], w["line"]): w for part in sorted(Path(tmp).glob("witness.json.*")) for w in json.loads(part.read_text())}
        rows, lost = [], []
        for c in mine:
            if name == "cargo":
                source = (ROOT / c["test"]).read_text(encoding="utf-8")
                before = source[: source.index(c["line"]) + len(c["line"])] if c["line"] in source else ""
                fn = (re.findall(r"fn (\w+)\(", before) or [""])[-1]
                m = re.search(rf"^test (?:\S+::)?{fn} \.\.\.(.*?)(?=^test |\Z)", text, re.M | re.S) if fn else None
                w = {"times": 1, "checks": [], "note": " ".join(re.findall(r"measured: (.*)", m[1]))} if m and re.search(r"\bok$", m[1], re.M) else None
            elif c.get("only_runs_on_failure"):
                w = {"times": 0, "checks": []} if (c["test"], c["line"]) not in saw else None
            else:
                w = saw.get((c["test"], c["line"]))
            if w:
                rows.append({"claim": c["claim"], "line": c["line"], "times": w["times"], "checks": w["checks"], **({"note": w["note"]} if w.get("note") else {})})
            elif applies(c, who):
                lost.append(c["claim"])
        if r.returncode or lost:
            for old in (home / f"{name}.json", home / f"{name}.log"):
                old.unlink(missing_ok=True)
            why = f"exit code {r.returncode}" if r.returncode else "passed, but these claims were never checked: " + "; ".join(lost)
            keep = Path(tempfile.gettempdir()) / f"bgmcp-proof-{name}.log"
            keep.write_text(text)
            return f"FAIL {name}: {why} (full output in {keep})\n" + "\n".join(text.splitlines()[-25:])
        good, refused = Counter(), Counter()
        for line in log.read_text().splitlines() if log.exists() else []:
            call = json.loads(line)
            (good if call["ok"] else refused)[call["tool"]] += 1
            if call.get("odd"):  # still delivered, under _meta: scripts/catalog.py replies learns it from this run
                print(f"note {name}: {call['tool']} answered {', '.join(call['odd'])} in a type that src/replies.json does not know yet", flush=True)
        if good:
            if os.environ.get("BGMCP_CALLS"):  # scripts/catalog.py picks each tool's example from these
                shutil.copy(log, Path(os.environ["BGMCP_CALLS"]) / f"{name}.jsonl")
            tools = {t: {"ok": good[t], "refused": refused[t]} for t in sorted({*good, *refused})}
            (PROOF / f"{name}.json").write_text(json.dumps({"suite": rel, "tools": tools}, indent=1) + "\n")
        home.mkdir(parents=True, exist_ok=True)
        lines = text.splitlines()
        if len(lines) > 700:
            lines = [*lines[:350], f"... {len(lines) - 700} lines left out ...", *lines[-350:]]
        (home / f"{name}.log").write_text("\n".join(x[:400] for x in lines) + "\n", encoding="utf-8")
        record = {"suite": rel, "command": shown, "date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "seconds": round(took), "commit": sh("git", "rev-parse", "--short=12", "HEAD"),
                  "machine": who, "tests": digest(test_files(name, path)), "product": product(), "calls": sum(good.values()), "refused": sum(refused.values()), "claims": rows}
        (home / f"{name}.json").write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        return f"ok   {name}: {len(rows)} claims checked, {len(good)} tools, {sum(good.values())} calls, {sum(refused.values())} refused, {took:.0f} s"


def run(exe, names, jobs, pattern):
    known = suites()
    for n in names:
        if n not in known:
            sys.exit(f"no suite {n}; there are: {', '.join(known)}")
    if pattern:
        hits = [c for c in claims() if re.search(pattern, c["claim"] + " " + c["id"], re.I)]
        if not hits:
            sys.exit(f"no claim matches {pattern!r}")
        for c in hits:
            print(f"{c['suite']}: {c['claim']}")
        names = sorted({c["suite"] for c in hits})
    if not Path(exe).exists():
        sys.exit(f"{exe} is not there; build it, or leave --exe out")
    if not shutil.which(os.environ.get("BLENDER_PATH", "blender")):
        sys.exit("set BLENDER_PATH to the Blender 5.3 program")
    who = machine(exe)
    print(f"{who['blender']} on {who['system']}, {who['cpu']}, Cycles on {who['cycles']}", flush=True)
    failed = False
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        for f in concurrent.futures.as_completed([pool.submit(run_one, n, *known[n], exe, who) for n in names or known]):
            print(f.result(), flush=True)
            failed |= f.result().startswith("FAIL")
    if failed:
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


REPO = "https://github.com/prateekmulye/blender-gpu-mcp/blob/main/"
AREAS = {"core": "Everyday work", "safety": "Safety", "engines": "Game engines", "gpu": "Graphics chip", "any-model": "Works with small models", "precision": "Precision modeling",
         "handoff": "AI video handoff", "together": "Everything in one scene", "impossible": "Impossible geometry", "motion": "Character motion", "rigging": "Character rigs", "crowds": "Crowds", "fluids": "Water, smoke and light",
         "destruct": "Destruction", "matter": "Natural physics", "vehicles": "Vehicles", "editable": "Editable worlds", "buildings": "Buildings and small towns", "water": "Rivers, lakes, waterfalls and dams", "routes": "Roads and trails", "caves": "Caves and tunnels", "answers": "Answering the assistant inside Blender", "layout": "Placing and checking a scene", "space": "Planets and beyond", "effects": "Clothes, marks, sound and scopes", "footage": "Footage tracking and cut-outs", "surface": "Materials and textures", "brushes": "Brushes", "style": "Styles", "worlds": "Landscapes and cities", "micro": "Microscopic worlds", "interchange": "Studio file exchange", "editorial": "Editing programs"}
WORDS = {"<": "limit: under", "<=": "limit: at most", ">": "limit: over", ">=": "limit: at least", "==": "must be", "!=": "must not be", "in": "must be one of", "is": "must be"}


def runs():
    """machine -> suite -> record"""
    out = {}
    for f in sorted(RUNS.glob("*/*.json")):
        out.setdefault(f.parent.name, {})[f.stem] = json.loads(f.read_text(encoding="utf-8"))
    return out


def line_number(c):
    source = (ROOT / c["test"]).read_text(encoding="utf-8")
    return source.count("\n", 0, source.index(c["line"])) + 1


def number(v):
    if isinstance(v, bool) or v is None:
        return {True: "yes", False: "no", None: "none"}[v]
    if isinstance(v, float):
        if abs(v) < 1e-9:
            return "0"
        if abs(v) < 0.001:
            return f"{v:.{1 - math.floor(math.log10(abs(v)))}f}".rstrip("0")  # plain decimals, two digits
        return f"{v:.3g}" if abs(v) < 1000 else f"{v:,.0f}"
    if isinstance(v, int):
        return f"{v:,}"
    if isinstance(v, list):
        return "[" + ", ".join(number(x) for x in v) + "]"
    return str(v)


def measured(row, limit=2):
    """'0.0004 (limit: under 0.001)' for the numbers a claim's line compared. Plain yes-or-no checks say 'checked'."""
    if row.get("note"):
        return row["note"]
    unit, times = (" " * (not row["unit"].startswith("%")) + row["unit"]) if row.get("unit") else "", row.get("times_unit", 1)
    scaled = lambda v: v * times if times != 1 and isinstance(v, (int, float)) and not isinstance(v, bool) else v
    out = []
    for c in sorted(row["checks"], key=lambda c: not (isinstance(c["measured"], (int, float)) and not isinstance(c["measured"], bool)))[:limit]:
        same = c["measured"] == c["limit"]
        if same and not (isinstance(c["measured"], int) and not isinstance(c["measured"], bool)):
            continue
        if isinstance(c["measured"], str) and isinstance(c["limit"], str) and c["is"] == "in":
            out.append(f'"{c["limit"]}"')
            continue
        got, most = number(scaled(c["measured"])), number(scaled(c["limit"]))
        if got == most and not same:  # so close that rounding hides it
            got, most = (f"{scaled(v):.6g}" if isinstance(v, (int, float)) else number(v) for v in (c["measured"], c["limit"]))
        got += unit
        out.append(got if same else f"{got} ({WORDS.get(c['is'], c['is'])} {most})")
    return "; ".join(out) or "holds"


def evidence():
    """Every claim with its records: [(claim, {machine: row})]."""
    books, out = runs(), []
    for c in claims():
        got = {}
        for m, suites_ in books.items():
            for row in suites_.get(c["suite"], {}).get("claims", []):
                if row["claim"] == c["claim"] and row["line"] == c["line"]:
                    got[m] = {**row, "unit": c.get("unit"), "times_unit": c.get("times", 1)}
        out.append((c, got))
    return out


def title(row):
    who = row["machine"]
    return f"{who['system']}, {who['cpu']}, Cycles on {who['cycles']}, {who['blender']}"


def made_on(book):
    """The computers behind one set of records, the one with the most tests first: [(title, tests)]."""
    return Counter(title(r) for _name, r in sorted(book.items())).most_common()


def md(text):
    return text.replace("|", "\\|").replace("\n", " ")


def pages():
    """{file: text} of the generated proof pages and the parts of other pages this script owns."""
    all_, books, known = evidence(), runs(), suites()
    held = [x for x in all_ if x[1]]
    limits = json.loads((ROOT / "tests" / "claims" / "limits" / "not_proven.json").read_text(encoding="utf-8"))
    order = [*AREAS, *sorted({c["area"] for c, _ in all_} - set(AREAS))]
    out = [f"""# Proof: every claim, what it measured, and how to repeat it

This page is written by `python3 scripts/proof.py page` from recorded runs. Nobody types the numbers in, and
`scripts/check.sh` fails when this page says anything the records do not.

**{len(held)} of {len(all_)} claims have a recorded run.** [What is not proven](#what-is-not-proven) comes first, then the claims.

## Repeat it yourself

You need [Blender 5.3](https://www.blender.org/download/), [Rust](https://rustup.rs) 1.82+ and Python 3.9+. Mac: `BLENDER_PATH` is `/Applications/Blender.app/Contents/MacOS/Blender`.

```bash
git clone https://github.com/prateekmulye/blender-gpu-mcp && cd blender-gpu-mcp
export BLENDER_PATH=/path/to/blender
python3 scripts/proof.py run --claim 'snowflake'   # one claim: any words from the tables below
python3 scripts/proof.py run destruct_blender      # one test, by the name in the last column
python3 scripts/proof.py run                       # everything
python3 scripts/proof.py page                      # write this page again, now with your numbers
```

`run` starts the real test in real Blender. For each claim it keeps the values that the checking line compared, and
`tests/proof/runs/` gets the command, date, machine and full output. A test that fails, or that passes without reaching
a claimed line, leaves no record.

How to read a row: **Measured** is the closest any check came to its limit in that run, not the best one. "Holds" means a
yes-or-no check. The link goes to the line of code that decides. Your numbers will differ a little on another machine; the limits should still hold.

## What is not proven
"""]
    out += [f"- **{x['what']}** {x['why']}" for x in limits]
    open_ = [c for c, got in all_ if not got]
    out += [f"- **{c['claim']}.** " + ("Needs a computer with a supported graphics chip: `python3 scripts/proof.py run gpu`." if c.get("machine") == "gpu" else f"No recorded run yet: `python3 scripts/proof.py run {c['suite']}`.") for c in open_]
    out.append("\n## Where the runs were made\n")
    for m, book in books.items():
        kinds = made_on(book)
        out.append(f"- **{m}**: {len(book)} tests, {sum(r['seconds'] for r in book.values()) // 60} min in total. " + ("; ".join(f"{n} on {t}" for t, n in kinds) if len(kinds) > 1 else kinds[0][0]) + ".")
    for area in order:
        rows = [x for x in all_ if x[0]["area"] == area]
        if not rows:
            continue
        out.append(f"\n<a id=\"{area}\"></a>\n\n## {AREAS.get(area, area)}\n\n| Claim | Measured | Test |\n|---|---|---|")
        for c, got in rows:
            values = "<br>".join((f"{m}: " if len(books) > 1 else "") + md(measured(r)) for m, r in got.items()) or "**no record yet**"
            out.append(f"| <a id=\"{c['id']}\"></a>{md(c['claim'])} | {values} | [`{c['suite']}`](../{c['test']}#L{line_number(c)}) |")
    out.append("\n## The tests\n\nWhat `run` does for each test, if you prefer to type it yourself.\n\n| Test | Command | Last recorded run |\n|---|---|---|")
    for name, (path, args) in sorted(known.items()):
        when = "<br>".join(f"{b[name]['date']}, {b[name]['seconds']} s, commit `{b[name]['commit'][:8]}`, [output](../tests/proof/runs/{m}/{name}.log)" for m, b in books.items() if name in b) or "none"
        out.append(f"| `{name}` | `{md(command(name, path, args)[0])}` | {when} |")
    result = {"docs/PROOF.md": "\n".join(out) + "\n", "docs/proof.html": website(all_, books, limits, order, len(held))}
    heads = sorted((x for x in all_ if x[0].get("headline")), key=lambda x: x[0]["headline"])
    table = "| We say | Measured | Repeat it |\n|---|---|---|\n" + "\n".join(
        f"| [{md(c.get('short', c['claim']))}](docs/PROOF.md#{c['id']}) | {md(measured(next(iter(got.values())), 1)) if got else '**no record yet**'} | `python3 scripts/proof.py run {c['suite']}` |" for c, got in heads)
    summary = f"{len(held)} of {len(all_)} claims have a recorded run."
    web = "<table>\n<thead><tr><th>We say</th><th>Measured</th></tr></thead>\n<tbody>\n" + "\n".join(
        f"<tr><td><a href=\"proof.html#{c['id']}\">{html.escape(c.get('short', c['claim']).replace('`', ''))}</a></td><td>{html.escape(measured(next(iter(got.values())), 1)) if got else 'no record yet'}</td></tr>" for c, got in heads) + "\n</tbody>\n</table>"
    for f, body in (("README.md", summary + "\n\n" + table), ("docs/index.html", f"<p>{summary}</p>\n{web}")):
        text = (ROOT / f).read_text(encoding="utf-8")
        a, b = "<!-- proof:start (written by scripts/proof.py page) -->", "<!-- proof:end -->"
        if a in text and b in text:
            result[f] = text[: text.index(a) + len(a)] + "\n" + body + "\n" + text[text.index(b):]
    return result


def website(all_, books, limits, order, held):
    e = html.escape
    style = re.search(r"<style>.*?</style>", (ROOT / "docs" / "index.html").read_text(encoding="utf-8"), re.S)[0]
    rows = []
    for area in order:
        mine = [x for x in all_ if x[0]["area"] == area]
        if not mine:
            continue
        rows.append(f'<section id="{area}"><h2>{e(AREAS.get(area, area))}</h2>')
        for c, got in mine:
            values = " / ".join((f"{m}: " if len(books) > 1 else "") + measured(r) for m, r in got.items()) or "no record yet"
            runs_ = "".join(f'<li>Recorded {e(b[c["suite"]]["date"])} on {e(title(b[c["suite"]]))}. <a href="{REPO}tests/proof/runs/{m}/{c["suite"]}.log">Full output</a></li>' for m, b in books.items() if m in got)
            rows.append(f'<details id="{c["id"]}"><summary><span>{e(c["claim"])}</span><b>{e(values)}</b></summary><ol><li>Set up once, as described above.</li>'
                        f'<li><code>python3 scripts/proof.py run {e(c["suite"])}</code></li><li>The line that decides: <a href="{REPO}{c["test"]}#L{line_number(c)}">{e(c["test"])}</a> <code>{e(c["line"][:160])}</code></li></ol><ul>{runs_}</ul></details>')
        rows.append("</section>")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Proof: every blender-gpu-mcp claim, measured and repeatable</title>
<meta name="description" content="Each claim with the value it measured in real Blender, the line of code that decides, and the command to repeat it.">
<link rel="canonical" href="https://prateekmulye.github.io/blender-gpu-mcp/proof.html">
{style}
<style>
details{{border-bottom:1px solid var(--line);padding:10px 0}}
summary{{display:grid;grid-template-columns:1fr minmax(0,15em);gap:4px 20px;cursor:pointer;list-style:none}}
summary::-webkit-details-marker{{display:none}}
summary b{{font-weight:500;color:var(--muted);font-variant-numeric:tabular-nums;overflow-wrap:anywhere}}
details[open] summary span{{font-weight:600}}
details li{{margin:4px 0;overflow-wrap:anywhere}}
p code{{overflow-wrap:anywhere}}
#find{{width:100%;font:inherit;padding:10px 14px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--fg)}}
@media (max-width:640px){{summary{{grid-template-columns:1fr}}}}
</style>
</head>
<body>
<header>
<p><a href="./">blender-gpu-mcp</a></p>
<h1>Proof</h1>
<p class="lead">{held} of {len(all_)} claims have a recorded run in real Blender. Open a claim to see the line of code that decides it and the command that repeats it.</p>
</header>
<main>
<h2 id="setup">Set up once</h2>
<p>You need <a href="https://www.blender.org/download/">Blender 5.3</a>, <a href="https://rustup.rs">Rust</a> 1.82 or later and Python 3.9 or later. On a Mac, <code>BLENDER_PATH</code> is <code>/Applications/Blender.app/Contents/MacOS/Blender</code>.</p>
<pre><code>git clone https://github.com/prateekmulye/blender-gpu-mcp
cd blender-gpu-mcp
export BLENDER_PATH=/path/to/blender
python3 scripts/proof.py run      # everything, or add the name of one test</code></pre>
<p>The number beside a claim is the closest any check came to its limit in that run, not the best one. "Holds" means a yes-or-no check.</p>
<h2 id="not-proven">What is not proven</h2>
<ul class="facts">
{chr(10).join(f"<li><strong>{e(x['what'])}</strong> {e(x['why'])}</li>" for x in limits)}
{chr(10).join(f"<li><strong>{e(c['claim'])}.</strong> No recorded run yet.</li>" for c, got in all_ if not got)}
</ul>
<h2>Claims</h2>
<input id="find" type="search" placeholder="Search the claims" aria-label="Search the claims">
{chr(10).join(rows)}
</main>
<script>
const find = document.getElementById('find');
find.addEventListener('input', () => {{
  const words = find.value.toLowerCase().split(/\\s+/).filter(Boolean);
  for (const s of document.querySelectorAll('section')) {{
    let any = false;
    for (const d of s.querySelectorAll('details')) {{
      const t = d.textContent.toLowerCase();
      d.hidden = !words.every(w => t.includes(w));
      any = any || !d.hidden;
    }}
    s.hidden = !any;
  }}
}});
const open = () => {{ const d = document.getElementById(decodeURIComponent(location.hash.slice(1))); if (d && d.tagName === 'DETAILS') d.open = true; }};
addEventListener('hashchange', open);
open();
</script>
</body>
</html>
"""


# A number with a unit in running text is a claim. It needs a proof link, or a source, in the same paragraph.
CLAIMS_A_NUMBER = re.compile(r"\b\d[\d.,]*\s?(%|percent|mm|cm|ms|px|dB|degrees|seconds?|s|pixels?|times|points|minutes)(?![\w-])")


def check_page(name, ids):
    bad, code = [], False
    text = (ROOT / name).read_text(encoding="utf-8")
    for n, line in enumerate(text.splitlines(), 1):
        if line.startswith("```"):
            code = not code
        for link in re.findall(r"(?:PROOF\.md|proof\.html)#([\w-]+)", line):
            if link not in ids:
                bad.append(f"{name}:{n} links to proof \"{link}\", which does not exist")
        plain = re.sub(r"\]\([^)]*\)|<[^>]*>|`[^`]*`", "", line)
        if name.endswith(".md") and not code and CLAIMS_A_NUMBER.search(plain) and not line.startswith("| `") and not re.search(r"PROOF\.md#|\]\(https?://|<!-- (setting|limit|once) -->", line):
            bad.append(f"{name}:{n} says \"{CLAIMS_A_NUMBER.search(plain)[0]}\" without a proof link: ...{plain[max(0, CLAIMS_A_NUMBER.search(plain).start() - 50):][:90]}")
    return bad


def check(exe, fresh):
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
    for f in [*PROOF.glob("*.json"), *RUNS.glob("*/*.json")]:
        if f.stem not in known:
            bad.append(f"{f.relative_to(ROOT)} has no suite any more")
    everything = claims()
    for c in everything:
        path = ROOT / c["test"]
        if not path.is_file() or c["line"] not in path.read_text(encoding="utf-8"):
            bad.append(f"{c['area']}.json: \"{c['claim']}\" points at a line that is not in {c['test']}")
    if bad:
        sys.exit("PROOF FAIL\n  " + "\n  ".join(bad))
    now = product() if fresh else ""
    for m, book in runs().items():
        for name, r in book.items():
            if name in known and r["tests"] != digest(test_files(name, known[name][0])):
                bad.append(f"{name} changed after its run on {m} was recorded: python3 scripts/proof.py run {name}")
            if fresh and r["product"] != now:
                bad.append(f"the server or add-on changed after {name} was recorded on {m}")
    for c, got in evidence():
        if not got and c.get("machine") != "gpu":
            bad.append(f"no recorded run checks \"{c['claim']}\": python3 scripts/proof.py run {c['suite']}")
    for f, text in pages().items():
        if not (ROOT / f).exists() or (ROOT / f).read_text(encoding="utf-8") != text:
            bad.append(f"{f} is not what the records say: python3 scripts/proof.py page")
    ids = {c["id"] for c in everything} | {c["area"] for c in everything} | {"what-is-not-proven", "not-proven", "where-the-runs-were-made", "the-tests", "repeat-it-yourself"}
    for name in ("README.md", "docs/TOOLS.md", "docs/SERVER.md", "docs/STUDIO.md", "docs/COMPARE.md", "docs/index.html"):
        bad += check_page(name, ids)
    if bad:
        sys.exit("PROOF FAIL\n  " + "\n  ".join(bad))
    print(f"PROOF PASS: {len(tools & set(table))} of {len(tools)} tools succeeded in real Blender inside a passing suite, {len(excused)} not proven (reasons on file), "
          f"{sum(bool(g) for _, g in evidence())} of {len(everything)} claims have a recorded run")


ap = argparse.ArgumentParser()
ap.add_argument("what", choices=["run", "page", "check", "table", "list"])
ap.add_argument("suite", nargs="*")
ap.add_argument("--claim", help="run the suites behind the claims that match this pattern")
ap.add_argument("--fresh", action="store_true", help="check: also fail when the server or add-on changed since the runs")
ap.add_argument("--exe", help="a server you built; left out, `run` builds the release server first")
ap.add_argument("--jobs", type=int, default=2, help="suites at once")
opt = ap.parse_args()
if not opt.exe:
    opt.exe = str(ROOT / "target/release/blender-gpu-mcp") + (".exe" if os.name == "nt" else "")
    if opt.what in ("run", "check") and subprocess.run(["cargo", "build", "--release", "--locked", "--quiet"], cwd=ROOT).returncode:
        sys.exit("the server did not build; Rust is at https://rustup.rs")
if opt.what == "run":
    run(os.path.abspath(opt.exe), opt.suite, opt.jobs, opt.claim)
elif opt.what == "check":
    check(os.path.abspath(opt.exe), opt.fresh)
elif opt.what == "page":
    for f, text in pages().items():
        (ROOT / f).write_text(text, encoding="utf-8")
        print("wrote", f)
elif opt.what == "list":
    times = {n: r["seconds"] for book in runs().values() for n, r in book.items()}
    for n in suites():
        print(f"{n}: {len([c for c in claims() if c['suite'] == n])} claims, {str(times[n]) + ' s' if n in times else 'no recorded run'}")
else:
    for tool, by in sorted(records().items()):
        print(f"{tool}: " + ", ".join(f"{s} ({n})" for s, n in by.items()))
