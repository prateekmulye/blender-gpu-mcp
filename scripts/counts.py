#!/usr/bin/env python3
"""Keep the numbers in the docs true: tools, toolsets, skills, agents and listing sizes.

    BLENDER_PATH=... python3 scripts/counts.py --exe target/debug/blender-gpu-mcp           # rewrite them
    BLENDER_PATH=... python3 scripts/counts.py --exe target/debug/blender-gpu-mcp --check   # fail if one is wrong

Counts what the server lists and what is in skills/ and agents/. The server has to
find Blender to start, but no scene is opened. Standard library only.
"""
# proof: --exe {exe} --check
import argparse, json, os, re, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def listed(exe, *flags):
    """(number of tools, size in KB) of tools/list."""
    with tempfile.TemporaryDirectory() as ws:
        r = subprocess.run([exe, "serve", "--workspace", ws, *flags], input='{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n',
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, check=True)
    return len(json.loads(r.stdout)["result"]["tools"]), round(len(r.stdout) / 1000)


ap = argparse.ArgumentParser()
ap.add_argument("--exe", default=str(ROOT / "target/debug/blender-gpu-mcp"))
ap.add_argument("--check", action="store_true")
opt = ap.parse_args()
exe = os.path.abspath(opt.exe)

(core, core_kb), (tools, all_kb), (small, small_kb) = listed(exe, "--toolsets", "core"), listed(exe, "--toolsets", "all"), listed(exe, "--compact")
names = re.search(r"TOOLSETS: &\[\(&str, &str\)\] = &\[(.*?)\n\];", (ROOT / "src/tools.rs").read_text(encoding="utf-8"), re.S)[1]
sets = [n for n in re.findall(r'^    \(\s*"([a-z_]+)"', names, re.M)]
skills = sorted((ROOT / "skills").glob("*/SKILL.md"))
commands = sum(bool(re.search(r"^(argument-hint|disable-model-invocation):", p.read_text(encoding="utf-8").split("\n---")[0], re.M)) for p in skills)
agents = len(list((ROOT / "agents").glob("*.md")))
unproven = len(list((ROOT / "tests/proof/unproven").glob("*")))
# The table at the top of the coverage page, which scripts/coverage.py writes: (proven, total) of each row.
cover = [(m[1], m[2]) for m in re.finditer(r"^\| (?:Professional|Blender's|Nodes)[^|]*\| (\d+) \| \d+ \| \d+ \| (\d+) \|", (ROOT / "docs/COVERAGE.md").read_text(encoding="utf-8"), re.M)]
tasks, buttons, brushes, kinds = (f"{a} of {b}" for a, b in cover)

RULES = [
    (r"Today \d+ of \d+ tasks are proven", f"Today {tasks} tasks are proven"),
    (r"\d+ of \d+( toolbar buttons, )\d+ of \d+( brush types, and )\d+ of \d+( nodes, modifiers)", rf"{buttons}\g<1>{brushes}\g<2>{kinds}\g<3>"),
    (r"(?<!beside )\b\d+( typed (?:Blender )?tools)", rf"{tools}\1"),
    (r"( typed (?:Blender )?tools in )\d+( toolsets)", rf"\g<1>{len(sets)}\2"),
    (r"By default the server lists \d+ tools(?: \(\d+ KB\))?", f"By default the server lists {core} tools ({core_kb} KB)"),
    (r"Turning on all (?:\d+ )?optional toolsets lists \d+ tools(?: \(\d+ KB\))?", f"Turning on all optional toolsets lists {tools} tools ({all_kb} KB)"),
    (r"(`serve --compact` lists )\d+ tools \(\d+ KB\)", rf"\g<1>{small} tools ({small_kb} KB)"),
    (r"\b\d+ skills \(\d+ of them slash commands\) and \d+( specialist)? agents", f"{len(skills)} skills ({commands} of them slash commands) and {agents} specialist agents"),
    (r"(\[Studio agents\]\([^)]*\): )\d+( Claude Code agents)", rf"\g<1>{agents}\2"),
    (r"(\(/bgmcp:studio\), )\d+( specialist agents)", rf"\g<1>{agents}\2"),
    (r"Today \d+ of \d+ tools are proven", f"Today {tools - unproven} of {tools} tools are proven"),
    (r"(Toolsets: core \()\d+( tools by default\), ).*", rf"\g<1>{core}\2" + ", ".join(n for n in sets if n != "core") + "."),
]
wrong = []
for f in ["README.md", "docs/TOOLS.md", "docs/SERVER.md", "docs/STUDIO.md", "docs/COMPARE.md", "SECURITY.md", "CHANGELOG.md", "docs/index.html", "docs/llms.txt", "server.json", ".claude-plugin/plugin.json"]:
    path = ROOT / f
    old = new = path.read_text(encoding="utf-8")
    for find, put in RULES:
        new = re.sub(find, put, new)
    if old != new:
        wrong.append(f)
        if not opt.check:
            path.write_text(new, encoding="utf-8")
if opt.check and wrong:
    sys.exit(f"COUNTS FAIL: old numbers in {', '.join(wrong)}. Run scripts/counts.py, then scripts/build-site.sh")
print(f"{tools} tools in {len(sets)} toolsets, {len(skills)} skills ({commands} commands), {agents} agents" + (f"; updated {', '.join(wrong)}" if wrong else ""))
