"""Checks the Claude Code plugin: skills/*/SKILL.md, agents/*.md and the manifests.

- frontmatter: name matches the folder, a description under 1024 characters,
  command skills (disable-model-invocation) have an argument-hint
- every tool a skill calls (a backticked name followed by `with` and a JSON
  object, or a ```json tool=<name> block) is a real tool
- with --schemas tools.json (from tools/list with every toolset), every JSON
  example is validated against that tool's input schema: unknown keys, types,
  enums and ranges
- skills and agents named in the routing table and agent frontmatter exist
- no raw Python
"""
import json
import pathlib
import re
import sys

root = pathlib.Path(__file__).resolve().parent.parent
src = "\n".join(p.read_text() for p in (root / "src").glob("*.rs"))
tools = set(re.findall(r'(?:Tool::new\(\s*"[a-z_]+",\s*|\b[a-z]\(\s*)"([a-z_0-9]+)",\s*"', src))
schemas = {}
if "--schemas" in sys.argv:
    schemas = {t["name"]: t["inputSchema"] for t in json.load(open(sys.argv[sys.argv.index("--schemas") + 1]))}
bad = []
checked = 0


def front(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return None
    out, key = {}, None
    for line in m.group(1).splitlines():
        if line.startswith("  - ") and key:
            out.setdefault(key, []).append(line[4:].strip())
        elif ":" in line:
            key, _, v = line.partition(":")
            key, v = key.strip(), v.strip()
            out[key] = v.strip('"') if v else []
    return out


def check(schema, value, where):
    """Small JSON-schema subset: type, properties, additionalProperties, enum, ranges, items, uniqueItems, anyOf."""
    if "anyOf" in schema:
        errs = []
        for alt in schema["anyOf"]:
            e = []
            check_into(alt, value, where, e)
            if not e:
                return []
            errs = e
        return errs
    e = []
    check_into(schema, value, where, e)
    return e


def check_into(schema, v, where, e):
    if "anyOf" in schema:
        e.extend(check(schema, v, where))
        return
    t = schema.get("type")
    types = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int, "number": (int, float)}
    if t in types and (not isinstance(v, types[t]) or (t in ("integer", "number") and isinstance(v, bool))):
        e.append(f"{where}: expected {t}, got {json.dumps(v)[:40]}")
        return
    if "enum" in schema and v not in schema["enum"]:
        e.append(f"{where}: {v!r} not in {schema['enum']}")
    if isinstance(v, str):
        if "minLength" in schema and len(v) < schema["minLength"] or "maxLength" in schema and len(v) > schema["maxLength"]:
            e.append(f"{where}: length {len(v)} outside [{schema.get('minLength')}, {schema.get('maxLength')}]")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if "minimum" in schema and v < schema["minimum"] or "maximum" in schema and v > schema["maximum"]:
            e.append(f"{where}: {v} outside [{schema.get('minimum')}, {schema.get('maximum')}]")
    if isinstance(v, dict) and t == "object":
        if len(v) < schema.get("minProperties", 0):
            e.append(f"{where}: too few properties (minimum {schema['minProperties']})")
        props = schema.get("properties", {})
        for k, sub in v.items():
            if k in props:
                check_into(props[k], sub, f"{where}.{k}", e)
            elif schema.get("additionalProperties") is False or (props and "additionalProperties" not in schema and where.count(".") == 0):
                e.append(f"{where}: unknown key {k!r}")
            elif isinstance(schema.get("additionalProperties"), dict):
                check_into(schema["additionalProperties"], sub, f"{where}.{k}", e)
        for r in schema.get("required", []):
            if r not in v:
                e.append(f"{where}: missing {r!r}")
    if isinstance(v, list):
        if "maxItems" in schema and len(v) > schema["maxItems"] or "minItems" in schema and len(v) < schema["minItems"]:
            e.append(f"{where}: {len(v)} items, allowed {schema.get('minItems')}-{schema.get('maxItems')}")
            return
        for i, sub in enumerate(v):
            if schema.get("uniqueItems") and sub in v[:i]:
                e.append(f"{where}[{i}] duplicates an earlier item")
            if "items" in schema:
                check_into(schema["items"], sub, f"{where}[{i}]", e)


def validate(f, name, raw):
    global checked
    if name not in tools:
        bad.append(f"{f}: calls unknown tool {name!r}")
        return
    if not schemas:
        return
    try:
        args = json.loads(raw)
    except json.JSONDecodeError:
        return  # partial snippet such as {"target":...,...}
    checked += 1
    for err in check(schemas[name], args, name):
        bad.append(f"{f}: {err}")
    if name == "batch":
        for i, st in enumerate(args.get("steps", [])):
            if st.get("tool") not in tools:
                bad.append(f"{f}: batch step {i} calls unknown tool {st.get('tool')!r}")
            elif st["tool"] in schemas:
                for err in check(schemas[st["tool"]], st.get("args", {}), f"batch[{i}].{st['tool']}"):
                    bad.append(f"{f}: {err}")


# The example on each tool's card ran once; it has to stay valid when a tool changes.
if schemas:
    for name, card in json.loads((root / "src/cards.json").read_text()).items():
        if "example" in card:
            checked += 1
            bad += [f"src/cards.json: {err}" for err in check(schemas[name], card["example"], name)]

# Skill examples should all be valid, so also check that malformed arguments fail.
if schemas:
    pose = [{"frame": 1, "bones": {"Hand": {"location": [0, 0, 0]}}}]
    for tool, key, valid, invalid in [
        ("render_passes", "passes", ["z", "normal"], ["z", "normal", "z"]),
        ("compositor", "source", {"clip": "Shot"}, {"clip": ""}),
        ("animate", "keys", [[1, 0]], [[1]]),
        ("pose_keys", "keys", pose, [{"frame": 1, "bones": {}}]),
        ("pose_keys", "keys", pose, [{"frame": 1, "bones": {"Hand": {}}}]),
    ]:
        where = f"{tool}.{key}"
        prop = schemas[tool]["properties"][key]
        if check(prop, valid, where) or not check(prop, invalid, where):
            bad.append(f"{where}: schema check did not distinguish {valid} from {invalid}")

skills = sorted((root / "skills").glob("*/SKILL.md"))
if not skills:
    bad.append("no skills found")
names = {f.parent.name for f in skills}
for f in skills:
    text = f.read_text()
    fm = front(text)
    if not fm or "name" not in fm or "description" not in fm:
        bad.append(f"{f}: missing name/description frontmatter")
        continue
    if fm["name"] != f.parent.name:
        bad.append(f"{f}: name {fm['name']!r} does not match folder")
    if len(fm["description"]) > 1024:
        bad.append(f"{f}: description over 1024 characters")
    if fm.get("disable-model-invocation") == "true" and not fm.get("argument-hint"):
        bad.append(f"{f}: command skill without argument-hint")
    for name, raw in re.findall(r"`([a-z_0-9]+)`\s+with\s+`(\{.*?\})`(?=[\s.,;)]|$)", text, re.M):
        validate(f, name, raw)
    for name in re.findall(r"`([a-z_0-9]+)`\s+(?:with\s+)?`?\{", text):
        if name not in tools:
            bad.append(f"{f}: calls unknown tool {name!r}")
    for name, raw in re.findall(r"```json tool=([a-z_0-9]+)\n(.*?)```", text, re.S):
        validate(f, name, raw)
    if re.search(r"\bexec(ute)?_?python|bpy\.ops\.", text):
        bad.append(f"{f}: mentions raw Python")

core = (root / "skills/blender-gpu-mcp/SKILL.md").read_text()
table = core[core.index("## Which skill to load"):]
agents = {p.stem for p in (root / "agents").glob("*.md")}
for cell in re.findall(r"\| ([^|\n]+) \|\n", table):
    for ref in re.split(r",\s*", cell):
        ref = ref.strip()
        if m := re.match(r"`/bgmcp:([a-z-]+)`", ref):
            if m.group(1) not in names:
                bad.append(f"routing table: no command skill {m.group(1)!r}")
        for a in re.findall(r"agent ([a-z-]+)", ref):
            if a not in agents:
                bad.append(f"routing table: no agent {a!r}")
        if re.fullmatch(r"[a-z0-9-]+", ref) and ref not in names:
            bad.append(f"routing table: no skill {ref!r}")
for f in sorted((root / "agents").glob("*.md")):
    fm = front(f.read_text())
    if not fm or not fm.get("name") or not fm.get("description"):
        bad.append(f"{f}: missing name/description frontmatter")
        continue
    for s in fm.get("skills", []):
        if s.removeprefix("bgmcp:") not in names:
            bad.append(f"{f}: preloads unknown skill {s!r}")
for j in (".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", ".mcp.json"):
    try:
        json.loads((root / j).read_text())
    except Exception as ex:  # noqa: BLE001
        bad.append(f"{j}: {ex}")
if bad:
    print("\n".join(bad), file=sys.stderr)
    sys.exit(1)
print(f"skills check passed ({len(skills)} skills, {len(agents)} agents, {len(tools)} tools known"
      + (f", {checked} examples validated against schemas)" if schemas else ")"))
