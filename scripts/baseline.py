#!/usr/bin/env python3
"""Freeze what a build of the server offers, and say exactly what changed since.

    export BLENDER_PATH=/path/to/blender
    python3 scripts/baseline.py freeze OUT_DIR [--exe target/release/blender-gpu-mcp] [--repo .]
    python3 scripts/baseline.py compare OLD_DIR NEW_DIR [--explained FILE]

`freeze` writes, into a new folder:
    environment.json   commit, uncommitted changes, binary digest, machine, Blender build,
                       add-ons, transport, render devices the build found
    dirty.patch        the uncommitted changes themselves, when there are any
    contract.json      every catalog the server can list (default, compact, fixed, each toolset,
                       all): its tools, its size, and a digest of each tool's public definition
    schemas.json       the full public definition of every tool
It opens one empty scratch project in the temp folder and never touches yours.

`compare` prints every tool that was added, removed or redefined and every catalog whose
size changed. It fails on a removed or redefined tool unless FILE, a JSON object of
{"tool name": "why"}, explains it. Standard library only.
"""
import argparse, hashlib, json, os, platform, re, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXED = "blender_status,list_objects,render,save_blend"  # one hand-picked catalog, to prove --tools holds


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


class Server:
    """One server over stdio, in its own scratch workspace."""

    def __init__(self, exe, *flags):
        self.folder = tempfile.TemporaryDirectory(prefix="bgmcp-baseline-")
        self.p = subprocess.Popen([exe, "serve", "--workspace", self.folder.name, *flags], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.n = 0
        self.hello = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                             "clientInfo": {"name": "baseline", "version": "1"}})

    def rpc(self, method, params):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        for line in self.p.stdout:
            m = json.loads(line)
            if m.get("id") == self.n:
                if "error" in m:
                    raise SystemExit(f"{method}: {m['error']}")
                return m["result"]
        raise SystemExit("the server stopped")

    def call(self, tool, **args):
        r = self.rpc("tools/call", {"name": tool, "arguments": args})
        text = r["content"][0]["text"]
        if r.get("isError"):
            raise SystemExit(f"{tool}: {text}")
        return json.loads(text.splitlines()[-1])

    def tools(self):
        return [{k: t[k] for k in ("name", "description", "inputSchema")} for t in self.rpc("tools/list", {})["tools"]]

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=60)
        self.folder.cleanup()


def catalog(exe, *flags):
    s = Server(exe, *flags)
    try:
        return s.tools()
    finally:
        s.close()


def summary(tools):
    size = len(json.dumps(tools, separators=(",", ":"), ensure_ascii=False).encode())
    return {"count": len(tools), "compact_bytes": size, "tools": sorted(t["name"] for t in tools)}


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def freeze(opt):
    out = Path(opt.out)
    out.mkdir(parents=True)  # never over an older freeze
    exe = os.path.abspath(opt.exe)
    s = Server(exe)
    try:
        default, status = s.tools(), s.call("blender_status")
        sets = [t["name"] for t in s.call("toolsets")["toolsets"]]
        devices = s.call("gpu_info")
    finally:
        s.close()
    catalogs = {"default": summary(default), "fixed": summary(catalog(exe, "--tools", FIXED))}
    if '"--compact"' in (Path(opt.repo) / "src/main.rs").read_text(encoding="utf-8"):
        catalogs["compact"] = summary(catalog(exe, "--compact"))
    core = set(catalogs["default"]["tools"])
    owner = dict.fromkeys(core, "core")
    for name in sets:
        if name != "core":
            only = [t for t in catalog(exe, "--toolsets", name) if t["name"] not in core]
            catalogs[f"toolset {name}"] = summary(only)
            for t in only:
                if t["name"] in owner:
                    raise SystemExit(f"{t['name']} is in both {owner[t['name']]} and {name}")
                owner[t["name"]] = name
    everything = catalog(exe, "--toolsets", "all")
    catalogs["all"] = summary(everything)
    if set(owner) != set(catalogs["all"]["tools"]):
        raise SystemExit(f"the toolsets do not add up to the whole: {sorted(set(owner) ^ set(catalogs['all']['tools']))}")
    if catalogs["fixed"]["tools"] != sorted(FIXED.split(",")):
        raise SystemExit(f"--tools listed {catalogs['fixed']['tools']}")
    dirty = git(opt.repo, "diff", "HEAD", "--binary")
    if dirty:
        (out / "dirty.patch").write_text(dirty, encoding="utf-8")
    blender = os.environ.get("BLENDER_PATH", "blender")
    # The build line of the app itself; the server's reply gives only the version.
    build = subprocess.run([blender, "--version"], capture_output=True, text=True).stdout
    addons = subprocess.run([blender, "-b", "--factory-startup", "--python-expr",
                             "import bpy; print('ADDONS', sorted(a.module for a in bpy.context.preferences.addons))"],
                            capture_output=True, text=True).stdout
    env = {"commit": git(opt.repo, "rev-parse", "HEAD").strip(), "dirty": bool(dirty),
           "untracked": git(opt.repo, "ls-files", "--others", "--exclude-standard").split("\n")[:-1],
           "binary_sha256": hashlib.sha256(Path(exe).read_bytes()).hexdigest(),
           "system": platform.platform(), "machine": platform.machine(), "cores": os.cpu_count(), "python": platform.python_version(),
           "blender_build": [line.strip() for line in build.splitlines() if re.match(r"Blender |\s+build (date|hash|platform)", line)],
           "blender_addons": re.search(r"ADDONS \[(.*)\]", addons)[1].replace("'", "").split(", ") if "ADDONS" in addons else None,
           "transport": "stdio to a headless Blender", "server": s.hello.get("serverInfo"),
           "blender_status": {k: v for k, v in status.items() if k != "workspace"}, "render_devices": devices}
    contract = {"catalogs": catalogs, "toolset_of": dict(sorted(owner.items())),
                "definition_sha256": {t["name"]: digest(t) for t in sorted(everything, key=lambda t: t["name"])}}
    for name, value in (("environment", env), ("contract", contract), ("schemas", everything)):
        (out / f"{name}.json").write_text(json.dumps(value, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{out}: {catalogs['default']['count']} tools by default, {catalogs['all']['count']} in {len(sets)} toolsets, "
          f"commit {env['commit'][:7]}{' plus uncommitted changes' if dirty else ''}")


def compare(opt):
    old, new = (json.loads((Path(d) / "contract.json").read_text(encoding="utf-8")) for d in (opt.old, opt.new))
    why = json.loads(Path(opt.explained).read_text(encoding="utf-8")) if opt.explained else {}
    a, b = old["definition_sha256"], new["definition_sha256"]
    added, removed = sorted(set(b) - set(a)), sorted(set(a) - set(b))
    changed = sorted(n for n in set(a) & set(b) if a[n] != b[n])
    print(f"added {len(added)}: {', '.join(added)}")
    unexplained = []
    for label, names in (("removed", removed), ("redefined", changed)):
        for n in names:
            print(f"{label} {n}: {why.get(n, 'NOT EXPLAINED')}")
            unexplained += [n] * (n not in why)
    for name in sorted(set(old["catalogs"]) | set(new["catalogs"])):
        x, y = (c["catalogs"].get(name, {"count": 0, "compact_bytes": 0}) for c in (old, new))
        if (x["count"], x["compact_bytes"]) != (y["count"], y["compact_bytes"]):
            print(f"catalog {name}: {x['count']} tools, {x['compact_bytes']} bytes -> {y['count']} tools, {y['compact_bytes']} bytes")
    if unexplained:
        raise SystemExit(f"FAIL: {len(unexplained)} unexplained change(s)")


ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
sub = ap.add_subparsers(required=True)
f = sub.add_parser("freeze")
f.add_argument("out")
f.add_argument("--exe", default=str(ROOT / "target/release/blender-gpu-mcp"))
f.add_argument("--repo", default=str(ROOT))
f.set_defaults(run=freeze)
c = sub.add_parser("compare")
c.add_argument("old")
c.add_argument("new")
c.add_argument("--explained")
c.set_defaults(run=compare)
if __name__ == "__main__":
    opt = ap.parse_args()
    opt.run(opt)
