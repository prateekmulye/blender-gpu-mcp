#!/usr/bin/env python3
"""The tool catalog as one source: cards, docs/CATALOG.md and what every mode lists.

    python3 scripts/catalog.py examples CALLS --exe EXE   # pick each tool's example from recorded runs
    python3 scripts/catalog.py replies CALLS              # src/replies.json: what each tool's answer looks like
    python3 scripts/catalog.py write --exe EXE            # src/cards.json and docs/CATALOG.md
    python3 scripts/catalog.py check --exe EXE            # fail if either is out of date

To record runs: mkdir /tmp/calls; BGMCP_CALLS=/tmp/calls python3 scripts/proof.py run
Build the server again when src/cards.json or src/replies.json changed: both are inside it.
The server has to find Blender to start, but no scene is opened. Standard library only.
"""
# proof: check --exe {exe}
import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CARDS, DOC = ROOT / "src/cards.json", ROOT / "docs/CATALOG.md"
REPLIES = ROOT / "src/replies.json"
MAX_EXAMPLE = 700
# What earlier builds listed with every toolset on, measured from the builds themselves.
HISTORY = [
    ("80999d7", "2026-12-13", 104, "main when the handoff was written. The handoff's 104 names are exactly these."),
    ("fe7e8f7", "2026-12-23", 248, "PR 93, all toolsets combined: 144 new tools."),
    ("c341b40", "2026-12-23", 256, "PR 103, both video features: vehicle_rig, vehicle_drive, traffic_new, garment_new, contact_marks, sound_keys, picture_scopes, vdb_import."),
]


def cards(exe):
    return json.loads(subprocess.run([exe, "catalog"], stdout=subprocess.PIPE, check=True, text=True).stdout)


def listed(exe, *flags, calls=()):
    """tools/list for these flags, after these calls."""
    ask = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "catalog", "version": "1"}}}]
    ask += [{"jsonrpc": "2.0", "id": 1 + i, "method": "tools/call", "params": {"name": n, "arguments": a}} for i, (n, a) in enumerate(calls)]
    ask.append({"jsonrpc": "2.0", "id": 99, "method": "tools/list"})
    with tempfile.TemporaryDirectory() as ws:
        out = subprocess.run([exe, "serve", "--workspace", ws, *flags], input="".join(json.dumps(a) + "\n" for a in ask),
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, check=True).stdout
    return next(json.loads(x)["result"]["tools"] for x in out.splitlines() if json.loads(x).get("id") == 99)


def size(tools):
    return len(json.dumps(tools, separators=(",", ":"), ensure_ascii=False).encode())


def proven():
    """tool -> tasks of the coverage map, and suites it ran in."""
    tasks, suites = {}, {}
    for t in json.loads((ROOT / "coverage/tasks.json").read_text(encoding="utf-8"))["tasks"]:
        for tool in t.get("tools", ()):
            tasks.setdefault(tool, []).append((len(t["tools"]), t["task"]))
    for f in sorted((ROOT / "tests/proof").glob("*.json")):
        for tool, n in json.loads(f.read_text(encoding="utf-8"))["tools"].items():
            if n["ok"]:
                suites.setdefault(tool, []).append(f.stem)
    return tasks, suites


def pick(folder, known):
    """The clearest call that ran for each tool: short, but with something in it, and about the same thing as the tool before it."""
    ran = {}
    for f in sorted(Path(folder).glob("*.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            c = json.loads(line)
            text = json.dumps(c.get("args"), ensure_ascii=False)
            if not c["ok"] or c["tool"] not in known or len(text) > MAX_EXAMPLE or "/tmp" in text:
                continue
            thin = len(c["args"]) < min(2, len(known[c["tool"]]["args"]))
            ran.setdefault(c["tool"], {})[thin, len(text), text] = {"example": c["args"], "gives": c["gives"]}
    out = {}

    def choose(t, waiting=()):
        """An example that opens "job0" is no use after one that made "subject", so the tool before it chooses first."""
        if t not in out and t in ran and t not in waiting:
            choose(known[t]["needs"], (*waiting, t))
            before = out.get(known[t]["needs"], {}).get("example", {}).get("name")
            same = [r for r, c in ran[t].items() if before is not None and c["example"].get("name") == before]
            out[t] = ran[t][min(same or ran[t])]
    for t in ran:
        choose(t)
    return out


def collect(exe, folder=None):
    known = {c["tool"]: c for c in cards(exe)}
    kept = json.loads(CARDS.read_text(encoding="utf-8"))
    if folder:
        kept = {**kept, **pick(folder, known)}
    tasks, suites = proven()
    out = {}
    for t in sorted(known):
        row = {k: kept[t][k] for k in ("example", "gives") if kept.get(t, {}).get(k) is not None}
        if t in tasks:
            # tasks that lean on this tool most come first; a building block such as add_primitive is in hundreds
            named = [name for _, name in sorted(tasks[t], key=lambda x: x[0])]
            row["tasks"] = named[:6] + ([f"and {len(named) - 6} more"] if len(named) > 6 else [])
        if t in suites:
            row["suites"] = suites[t]
        out[t] = row
    return "{\n" + ",\n".join(f"{json.dumps(t)}: {json.dumps(r, ensure_ascii=False)}" for t, r in out.items()) + "\n}\n"


OURS = lambda k: re.fullmatch(r"[a-z][a-z0-9_]*", k)  # a name that this add-on gives to a field


def plain(schema):
    """The same schema without fields that are names of things in the scene: one written before that was looked at."""
    out = dict(schema)
    if "items" in out:
        out["items"] = plain(out["items"])
    if "properties" in out:
        if all(map(OURS, out["properties"])):
            out["properties"] = {k: plain(v) for k, v in out["properties"].items()}
        else:
            del out["properties"]
    return out


def merge(shapes):
    """One schema that every one of these values fits. Null fits everywhere: many fields are null when there is nothing to say."""
    types = {t for s in shapes for t in ([s["type"]] if isinstance(s["type"], str) else s["type"])}
    out = {"type": sorted(types | {"null"})}
    keys = [set(s["properties"]) for s in shapes if "properties" in s]
    # Only a record has fields to name. Where the keys differ, or do not look like ours, they may be names of things in the scene.
    if keys and keys[0] and all(k == keys[0] for k in keys) and all(map(OURS, keys[0])):
        out["properties"] = {k: merge([s["properties"][k] for s in shapes if "properties" in s]) for k in sorted(keys[0])}
    items = [i for s in shapes for i in s.get("items", [])]
    if items:
        out["items"] = merge(items)
    return out


def answers(folder):
    """{tool: {suite: [shape of each successful answer]}}, each different shape once."""
    out = {}
    for f in sorted(Path(folder).glob("*.jsonl")):
        for line in f.open(encoding="utf-8"):
            row = json.loads(line)
            if row.get("ok") and "shape" in row:
                seen = out.setdefault(row["tool"], {}).setdefault(f.stem, {})
                seen[json.dumps(row["shape"], sort_keys=True)] = row["shape"]
    return {t: {s: list(v.values()) for s, v in by.items()} for t, by in out.items()}


def reply(shapes):
    fields, always = {}, None
    for s in shapes:
        named = {k: v for k, v in s.get("properties", {}).items() if OURS(k)}
        for k, v in named.items():
            fields.setdefault(k, []).append(v)
        always = set(named) if always is None else always & set(named)
    return {"always": sorted(always or ()), "fields": {k: merge(fields[k]) for k in sorted(fields)}}


def fits(shape, schema):
    """The same rule as src/replies.rs, on shapes: may this value stand where the schema says?"""
    if not {shape["type"]} <= set(schema["type"]):
        return False
    props = schema.get("properties", {})
    return (all(fits(v, props[k]) for k, v in shape.get("properties", {}).items() if k in props)
            and ("items" not in schema or all(fits(i, schema["items"]) for i in shape.get("items", []))))


def replies(folder):
    """Writes src/replies.json, and says how well it foretells answers of a suite it has not seen."""
    seen = answers(folder)
    if not seen:
        sys.exit("no answers with a shape in there: record a run with this build first")
    told = total = 0
    for t, by in seen.items():
        for suite in by if len(by) > 1 else ():
            rest = reply([s for other, shapes in by.items() if other != suite for s in shapes])["fields"]
            for shape in by[suite]:
                for k, v in shape.get("properties", {}).items():
                    if k in rest:
                        total += 1
                        told += fits(v, rest[k])
    kept = json.loads(REPLIES.read_text(encoding="utf-8"))
    kept = {t: {**r, "fields": {k: plain(v) for k, v in r["fields"].items()}} for t, r in kept.items()}
    made = kept | {t: reply([s for shapes in by.values() for s in shapes]) for t, by in seen.items()}
    text = ",\n".join(f"{json.dumps(t)}: {json.dumps(made[t], ensure_ascii=False, separators=(',', ':'))}" for t in sorted(made))
    REPLIES.write_text("{\n" + text + "\n}\n", encoding="utf-8")
    print(f"wrote {REPLIES.relative_to(ROOT)}: {len(made)} tools, {len(seen)} of them from this run")
    print(f"a suite's answers, foretold from the other suites only: {told} of {total} fields fit ({told / max(total, 1):.2%})")


def modes(exe, all_cards):
    sets = Counter(c["owner"] for c in all_cards)
    rows = [
        ("`serve`", "The default: everyday work, and `find_tools` for the rest", listed(exe)),
        ("`serve --compact`", "For small models: find a tool, then `run_tool`", listed(exe, "--compact")),
        ("`serve --tools a,b,c`", "A fixed list that can never grow (4 tools in this example)", listed(exe, "--tools", "blender_status,list_objects,render,save_blend")),
        ("`serve --toolsets all`", "Everything at once", listed(exe, "--toolsets", "all")),
        ("default, then `toolsets` turns on `animation`", "What a client sees after it asks for more", listed(exe, calls=[("toolsets", {"enable": ["animation"]})])),
    ]
    text = ["| Start it with | For | Tools | Size |", "|---|---|---|---|"]
    text += [f"| {a} | {b} | {len(t)} | {size(t):,} bytes |" for a, b, t in rows]
    text += ["", "| Toolset | Tools of its own |", "|---|---|"]
    text += [f"| [{s}](#{s}) | {n} |" for s, n in sets.items()]
    return "\n".join(text)


def cell(text):
    return re.sub(r"\s+", " ", str(text)).replace("|", "\\|")


def page(exe, runs):
    all_cards = [{**c, **{k: None for k in ("example", "gives", "tasks")}, **runs[c["tool"]]} for c in cards(exe)]
    n = len(all_cards)
    out = ["# Tool catalog", "",
           "Written by `scripts/catalog.py` from the server itself. Do not edit by hand. Any agent can read one card with `guide {\"topic\": \"TOOL\"}`, "
           "and `blender-gpu-mcp catalog` prints all of them as JSON.", "",
           "## What each mode lists", "", modes(exe, all_cards), "",
           "The same lists come over stdio and live mode. Over HTTP the default also lists `run_tool` and lets a client call every tool by name, because such a client may never hear that the list changed. `tests/tool_cards.py` checks all of this.", "",
           "## How the number of tools grew", "", "| Build | Date | Tools | |", "|---|---|---|---|"]
    out += [f"| {a} | {b} | {c} | {d} |" for a, b, c, d in HISTORY]
    out += [f"| this one | | {n} | {n - HISTORY[-1][2]} more, for jobs that fresh agents looked for and could not find: `edit_keys` and `show_picture`. No tool was ever removed or renamed. |", ""]
    owner = None
    for c in all_cards:
        if c["owner"] != owner:
            owner = c["owner"]
            out += [f"## {owner}", ""]
        out += [f"### {c['tool']}", "", c["purpose"], ""]
        for label, what in (
            ("Nearby jobs", "; ".join(f"`{i['tool']}` ({i['when']})" for i in c["instead"])),
            ("Needs first", c["needs"]),
            ("Changes", {(False, False): "nothing in the scene", (False, True): "files only, not the scene", (True, False): "the scene", (True, True): "the scene, and writes files"}[c["changes_scene"], c["writes_files"]]),
            ("After a crash", c["after_crash"]),
            ("Example that ran", f"`{json.dumps(c['example'], ensure_ascii=False)}`" if c["example"] is not None else "none recorded"),
            ("Replies with", ", ".join(c["gives"] or ())),
            ("Check with", ", ".join(f"`{x}`" for x in c["check"])),
            ("Limits", c["limit"]),
            ("Proven for", "; ".join(c["tasks"] or [])),
        ):
            if what:
                out.append(f"- **{label}:** {what}")
        out.append("")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["examples", "replies", "write", "check"])
    ap.add_argument("calls", nargs="?")
    ap.add_argument("--exe", default=str(ROOT / "target/debug/blender-gpu-mcp"))
    opt = ap.parse_args()
    exe = str(Path(opt.exe).resolve())
    if opt.what in ("examples", "replies") and not opt.calls:
        sys.exit(f"{opt.what} needs the folder of recorded calls")
    if opt.what == "replies":
        return replies(opt.calls)
    text = collect(exe, opt.calls if opt.what == "examples" else None)
    want = {CARDS: text, DOC: page(exe, json.loads(text))}
    if opt.what == "check":
        old = [str(p.relative_to(ROOT)) for p, text in want.items() if not p.exists() or p.read_text(encoding="utf-8") != text]
        bare = [t for t, r in json.loads(want[CARDS]).items() if "example" not in r]
        if old:
            sys.exit(f"CATALOG FAIL: out of date: {', '.join(old)}. Run scripts/catalog.py write")
        print(f"CATALOG OK: {len(json.loads(want[CARDS]))} cards, {len(bare)} without a recorded example{': ' + ', '.join(bare) if bare else ''}")
        return
    for p, text in want.items():
        p.write_text(text, encoding="utf-8")
    print("wrote", ", ".join(str(p.relative_to(ROOT)) for p in want))


if __name__ == "__main__":
    main()
