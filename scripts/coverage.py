"""How much of Blender does the tool reach? Counts it, and fails when the map is wrong.

    python3 scripts/coverage.py check    # needs no Blender; part of scripts/check.sh
    python3 scripts/coverage.py write    # rewrites docs/COVERAGE.md

The counts come from files that runs in real Blender wrote:
  coverage/blender.json    what Blender says it has         scripts/blender_survey.py
  coverage/tasks.json      what a professional does         tests/workspaces.py
  coverage/window.json     the same in an open window       tests/workspaces.py --window
  coverage/parts.json      every node, modifier and strip   tests/blender_parts.py
  coverage/operators.json  every operator, tried once       tests/operator_sweep.py

`check` fails when a toolbar button or brush of Blender is on no task, when a
button is claimed as both done and missing, when a task passed without
measuring anything, when the tasks changed since the last run, when a line that
proves a task is gone, or when docs/COVERAGE.md says something else.
Standard library only.
"""
# proof: check
import fnmatch, hashlib, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "COVERAGE.md"
STATES = ("proven", "in a pull request", "missing")
# The tools that reach any part of Blender. A task that needs them is put together step by step.
GENERAL = {"run_op", "set_props", "node_graph"}
STANDINGS = ("existing", "composable", "partial", "untested", "missing")
MEASURES = re.compile(r"\bassert\b|\bnear\(|\bchanges\(")


def load(name):
    return json.loads((ROOT / "coverage" / f"{name}.json").read_text(encoding="utf-8"))


def source_hash():
    h = hashlib.sha256()
    for f in sorted((ROOT / "tests" / "workspaces").glob("*.py")):
        h.update(f.read_bytes())
    return h.hexdigest()


def unmeasured():
    """Tasks whose body checks nothing: running without an error is not proof."""
    for f in sorted((ROOT / "tests" / "workspaces").glob("*.py")):
        blocks = re.split(r"^(?=@task\(|def |gap\(|later\(|seen\(|for )", f.read_text(encoding="utf-8"), flags=re.M)
        for head, body in zip(blocks, blocks[1:]):
            if head.startswith("@task(") and not MEASURES.search(body):
                yield f"{f.name}: {head.splitlines()[0]}"


def reach(rows, names):
    """name -> the best state any task gives it, and the problems found."""
    got, bad = {}, []
    for r in rows:
        for want in r["covers"]:
            hits = fnmatch.filter(names, want)
            if not hits:
                bad.append(f"\"{r['task']}\" names {want}, which Blender does not have")
            for h in hits:
                got.setdefault(h, set()).add(r["state"])
    for name in names:
        if name not in got:
            bad.append(f"{name} is on no task")
        elif {"proven", "missing"} <= got[name]:
            bad.append(f"{name} is both proven and missing")
    return {n: min(s, key=STATES.index) for n, s in got.items()}, bad


def count(values):
    values = list(values)
    return [sum(v == s for v in values) for s in STATES] + [len(values)]


def standing(row):
    """Can an AI do this today? One of STANDINGS, or None while it waits in a pull request."""
    if row["state"] == "proven":
        return "composable" if GENERAL & set(row["tools"]) else "existing"
    if row["state"] == "missing":
        return "partial" if row.get("partly") else "untested" if row.get("untested") else "missing"


def windowed(rows):
    """What each task did in an open Blender window, without the tasks that changed since then."""
    f = ROOT / "coverage" / "window.json"
    got = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"tasks": {}}
    now = {f"{r['workspace']} / {r['task']}": r.get("code") for r in rows}
    return got | {"tasks": {k: v for k, v in got["tasks"].items() if v["code"] == now.get(k)}}


# Where a task was tried, or why it was not: one of these for each task.
SUPPORT = ("both", "background", "window fails", "by hand", "unavailable", "untested")


def support(row, seen):
    """Where this works today, from recorded runs only."""
    if row["state"] == "proven":
        in_window = seen.get(f"{row['workspace']} / {row['task']}")
        return "background" if in_window is None else "both" if in_window["works"] else "window fails"
    if row["state"] == "missing" and not row.get("untested"):
        return "by hand" if row.get("by_hand") else "unavailable"
    return "untested"


def in_window(row, seen):
    where = support(row, seen)
    if where == "window fails":
        why = seen[f"{row['workspace']} / {row['task']}"].get("why")
        return "; **fails in an open window**" + (f": {why}" if why else "")
    return "; not tried in a window" if where == "background" else ""


def tool_names():
    return {l.split("|")[0].strip() for l in (ROOT / "src/notes.txt").read_text(encoding="utf-8").splitlines() if "|" in l and not l.startswith("#")}


def gather():
    has, tasks, parts, ops = load("blender"), load("tasks"), load("parts"), load("operators")
    rows, bad = tasks["tasks"], []
    if tasks["source"] != source_hash():
        bad.append("the tasks changed since tests/workspaces.py last ran in full")
    bad += [f"{m} measures nothing" for m in unmeasured()]
    ledger = set()
    for f in (ROOT / "tests" / "proof").glob("*.json"):
        ledger |= {t for t, n in json.loads(f.read_text())["tools"].items() if n["ok"]}
    known = tool_names()
    for r in rows:
        bad += [f"\"{r['task']}\" names {t}, which is not a tool" for t in (*r.get("partly", ()), *r.get("untested", ())) if t not in known]
        if r["state"] not in STATES:
            bad.append(f"\"{r['task']}\" is {r['state']}")
        if r["state"] == "proven":
            bad += [f"\"{r['task']}\" uses {t}, which is not in the proof ledger" for t in r["tools"] if t not in ledger]
            if "line" in r and r["line"] not in (ROOT / r["test"]).read_text(encoding="utf-8"):
                bad.append(f"\"{r['task']}\" points at a line that is not in {r['test']}")
        if r["state"] == "missing" and not r.get("why"):
            bad.append(f"\"{r['task']}\" gives no reason")
    names = has["tools"] + [f"brush {b}" for b in has["brushes"]]
    state, more = reach(rows, names)
    return has, rows, parts, ops, state, bad + more


def share(row):
    return f"{100 * row[0] / row[3]:.0f}%" if row[3] else "-"


def document(has, rows, parts, ops, state):
    areas = {}
    for r in rows:
        areas.setdefault(r["workspace"], []).append(r)
    total = count(r["state"] for r in rows)
    tools, brushes = count(state[t] for t in has["tools"]), count(state[f"brush {b}"] for b in has["brushes"])
    usable = sum(p["usable"] for p in parts.values())
    built = sum(p["of"] for p in parts.values())
    ran = ops["counts"]
    stand = [standing(r) for r in rows]
    n = {s: stand.count(s) for s in STANDINGS}
    window = windowed(rows)
    seen = window["tasks"]
    places = [support(r, seen) for r in rows]
    where = "\n".join(
        f"| {area} | " + " | ".join(str(sum(p == s for r, p in zip(rows, places) if r["workspace"] == area)) for s in SUPPORT) + " |" for area in areas
    ) + "\n| **All** | " + " | ".join(f"**{places.count(s)}**" for s in SUPPORT) + " |"
    how = "No window run fits the tasks as they are now." if not seen else (
        f"The window run was on {window['on']['platform'].capitalize()} with a virtual screen, drawn with {window['on']['drawn_with']} in software, not on a graphics card. No one touched the mouse.")
    out = [f"""# What the tool covers in Blender {has['blender']}

This page is written by `scripts/coverage.py` from runs in real Blender. Do not edit it by hand:
`scripts/check.sh` fails if it says anything the runs do not.

| | Proven | In an open pull request | Missing | Total | Proven share |
|---|---|---|---|---|---|
| Professional tasks, by workspace (below) | {total[0]} | {total[1]} | {total[2]} | {total[3]} | {share(total)} |
| Blender's own toolbar buttons | {tools[0]} | {tools[1]} | {tools[2]} | {tools[3]} | {share(tools)} |
| Blender's own brush types | {brushes[0]} | {brushes[1]} | {brushes[2]} | {brushes[3]} | {share(brushes)} |
| Nodes, modifiers, constraints, strips and object types | {usable} | 0 | {built - usable} | {built} | {100 * usable / built:.0f}% |

- The list of buttons, brushes, nodes and operators was read from Blender, not typed by hand. The list of professional
  tasks was written by us, so its share depends on what we thought to list. The other three rows do not.
- A task is proven when a test does it through the server and measures the result in Blender.
- A toolbar button counts when a tool reaches the same result. The tool does not press the button.
- Blender {has['blender']} has {has['operators']:,} operators. {has['operators_allowed']:,} are open to the tool; the rest touch files, scripts, settings or
  windows. Tried once each on a small test scene, {ran.get('works', 0):,} worked, {ran.get('idle', 0):,} had nothing to do there, {ran.get('error', 0):,} gave an error,
  and {ran.get('refused', 0):,} did not fit the scene or are refused because they crash Blender when nothing is on screen.

## What an AI can do today

Every professional task is in one of five groups. Only the first two count as proven above.

| Group | Tasks | Meaning |
|---|---|---|
| Existing | {n['existing']} | Tools made for this job do it, and a test measured the result. |
| Composable | {n['composable']} | It works and was measured, but it is put together from Blender's own operators, settings or nodes (`run_op`, `set_props`, `node_graph`). An AI needs more steps and knows less about what can go wrong. |
| Partial | {n['partial']} | Some of the job can be done, or done another way. The tools are named below. |
| Untested | {n['untested']} | A tool exists, but this test computer cannot run it. |
| Missing | {n['missing']} | Not possible, with the reason. Most are off on purpose. |

## Where it works

Blender can run in the background, with nothing on screen, or with its window open while an artist works in it.

- **Background and window**: the same task was run both ways, and the result was measured both times. {how}
- **Background only**: measured with nothing on screen. In an open window it is untested.
- **Fails in a window**: measured in the background, but the same task failed in an open window.
- **Needs a person**: someone can do it by hand in Blender; the tool cannot.
- **Unavailable**: not possible through the tool, with the reason below.
- **Untested**: a tool exists, but no recorded run shows it.

| Workspace | Background and window | Background only | Fails in a window | Needs a person | Unavailable | Untested |
|---|---|---|---|---|---|---|
{where}

## By workspace

| Workspace | Proven | In a pull request | Missing | Proven share |
|---|---|---|---|---|"""]
    for area, rs in areas.items():
        c = count(r["state"] for r in rs)
        out.append(f"| {area} | {c[0]} | {c[1]} | {c[2]} | {share(c)} |")
    for area, rs in areas.items():
        out.append(f"\n### {area}\n")
        for r in sorted(rs, key=lambda r: STATES.index(r["state"])):
            if r["state"] == "proven":
                put_together = "; put together" if standing(r) == "composable" else ""
                out.append(f"- [x] {r['task']} ({', '.join(f'`{t}`' for t in r['tools'])}; {r['test']}{put_together}{in_window(r, seen)})")
            elif r["state"] == "missing":
                some = r.get("partly") or r.get("untested") or ()
                out.append(f"- [ ] **{standing(r).capitalize()}:** {r['task']}. {r['why']}" + (f" ({', '.join(f'`{t}`' for t in some)})" if some else ""))
            else:
                out.append(f"- [ ] In pull request #{r['pr']}: {r['task']} (`{r['tools'][0]}`)")
    lost = [n.removeprefix("brush ") for n in state if state[n] == "missing"]
    out.append(f"\n## Every button and brush that is missing ({len(lost)})\n\n" + ", ".join(sorted(lost)) + "\n")
    return "\n".join(out)


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "check"
    has, rows, parts, ops, state, bad = gather()
    if not bad:
        text = document(has, rows, parts, ops, state)
        if what == "write":
            DOC.write_text(text, encoding="utf-8")
        elif not DOC.exists() or DOC.read_text(encoding="utf-8") != text:
            bad.append("docs/COVERAGE.md is out of date: run scripts/coverage.py write")
    if bad:
        sys.exit("COVERAGE FAIL\n  " + "\n  ".join(bad))
    c, t = count(r["state"] for r in rows), count(state[x] for x in has["tools"])
    print(f"COVERAGE PASS: {c[0]} of {c[3]} professional tasks proven ({c[1]} more in pull requests), {t[0]} of {t[3]} toolbar buttons")
