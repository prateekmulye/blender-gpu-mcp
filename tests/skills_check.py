"""Checks skills/*/SKILL.md: frontmatter, names, and that every tool a skill
calls (a backticked name followed by `with` or a JSON object) is a real tool."""
import pathlib
import re
import sys

root = pathlib.Path(__file__).resolve().parent.parent
src = "\n".join(p.read_text() for p in (root / "src").glob("*.rs"))
tools = set(re.findall(r'(?:Tool::new\("[a-z_]+",\s*|\b[a-z]\(\s*)"([a-z_0-9]+)",\s*"', src))
toolsets = set(re.findall(r'\("([a-z_0-9]+)",\s*"[^"]+"\)', src))
bad = []
skills = sorted((root / "skills").glob("*/SKILL.md"))
if not skills:
    bad.append("no skills found")
for f in skills:
    text = f.read_text()
    m = re.match(r"---\nname: ([a-z0-9-]+)\ndescription: (.+?)\n---\n", text)
    if not m:
        bad.append(f"{f}: missing name/description frontmatter")
        continue
    if m.group(1) != f.parent.name:
        bad.append(f"{f}: name {m.group(1)!r} does not match folder")
    if len(m.group(2)) > 1024:
        bad.append(f"{f}: description over 1024 characters")
    for name in re.findall(r"`([a-z_0-9]+)`\s+(?:with\s+)?`?\{", text):
        if name not in tools:
            bad.append(f"{f}: calls unknown tool {name!r}")
    if re.search(r"\bexec(ute)?_?python|bpy\.ops\.", text):
        bad.append(f"{f}: mentions raw Python")
if bad:
    print("\n".join(bad), file=sys.stderr)
    sys.exit(1)
print(f"skills check passed ({len(skills)} skills, {len(tools)} tools known)")
