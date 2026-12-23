"""Runs a test script and writes down what its claimed lines measured.

scripts/proof.py starts this; you don't need to run it by hand. The test runs
unchanged except that every line a claim points at also reports the values it
compared. So a proof page can say "measured 0.0004, limit 0.001", and a claimed
line that never ran is noticed.

    BGMCP_WITNESS_RUN=tests/motion_blender.py   the script to run
    BGMCP_WITNESS_OUT=out.json                  where the measurements go, one file per process
A test that starts itself a second time inside Blender starts $BGMCP_WITNESS instead, if that is set.
Standard library only: it also runs inside Blender.
"""
import ast, atexit, builtins, json, math, numbers, os, sys, types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OPS = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==", ast.NotEq: "!=", ast.In: "in", ast.NotIn: "not in", ast.Is: "is", ast.IsNot: "is not"}
UNITTEST = {"assertLess": "<", "assertLessEqual": "<=", "assertGreater": ">", "assertGreaterEqual": ">=", "assertEqual": "==", "assertIn": "in"}
SIMPLE = (ast.Assert, ast.Expr, ast.Assign, ast.AugAssign, ast.Return)
real_compile = builtins.compile


def claimed(rel):
    """The line texts that claims point at in one file."""
    out = set()
    for f in (ROOT / "tests" / "claims").glob("*.json"):
        out |= {c["line"] for c in json.loads(f.read_text(encoding="utf-8")) if c["test"] == rel}
    return out


def statements(tree):
    for n in ast.walk(tree):
        if isinstance(n, ast.stmt):
            yield n


def find(source, tree, text):
    """The innermost statements that hold a claimed line. A claim must point at a check, not at a comment or a loop."""
    found, at = [], source.find(text)
    while at >= 0:
        row = source.count("\n", 0, at) + 1
        around = [s for s in statements(tree) if s.lineno <= row <= s.end_lineno]
        inner = min(around, key=lambda s: (s.end_lineno - s.lineno, -s.col_offset), default=None)
        if isinstance(inner, SIMPLE) and inner not in found:
            found.append(inner)
        at = source.find(text, at + 1)
    return found


# ---- what the changed lines call ------------------------------------------------
seen = {}     # line text -> {"times", "checks": {what: {...}}}
pending = {}  # line text -> values since the line started


def plain(v):
    """A value small enough to print on a page, or None."""
    if hasattr(v, "item") and getattr(v, "size", 0) == 1:
        v = v.item()
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, numbers.Real):
        return int(v) if isinstance(v, numbers.Integral) else float(f"{float(v):.6g}")
    if isinstance(v, str):
        return v if len(v) <= 60 else None
    if isinstance(v, (list, tuple)) and len(v) <= 8:
        got = [plain(x) for x in v]
        return got if all(g is not None for g in got) else None
    return None


def keep(key, slot, value):
    pending.setdefault(key, {})[slot] = value
    return value


def gap(a, b):
    try:
        return max((gap(x, y) for x, y in zip(a, b)), default=0.0)
    except TypeError:
        return abs(float(a) - float(b))


def slack(op, a, b):
    """How far a passing comparison was from failing; the smallest one is the one to show."""
    try:
        return {"<": b - a, "<=": b - a, ">": a - b, ">=": a - b}[op]
    except (KeyError, TypeError):
        return 0


def done(key):
    now, entry = pending.pop(key, {}), seen.setdefault(key, {"times": 0, "checks": {}})
    entry["times"] += 1
    for (what, op, i), _ in [(k, v) for k, v in now.items() if k[2] == 0]:
        a, b = now[(what, op, 0)], now.get((what, op, 1))
        limit = b
        if op == "within":
            tol = now.get((what, op, 2))
            if tol is None:
                continue
            try:
                a, limit, how = gap(a, b), tol, "<="
            except (TypeError, ValueError):
                continue
        else:
            how = op
        pa, pl = plain(a), plain(limit)
        if pa is None or (pl is None and limit is not None):
            continue
        row = {"what": what, "measured": pa, "is": how, "limit": pl, "slack": slack(how, pa, pl)}
        old = entry["checks"].get((what, op))
        if old is None or row["slack"] < old["slack"]:
            entry["checks"][(what, op)] = row


def save():
    out = os.environ.get("BGMCP_WITNESS_OUT")
    if not out:
        return
    rows = {k: {"times": v["times"], "checks": [{n: c[n] for n in ("what", "measured", "is", "limit")} for c in v["checks"].values()]} for k, v in seen.items()}
    # Several claimed files can run in one go (tests/workspaces/*.py), so the key holds the file.
    if not rows:
        return
    Path(f"{out}.{os.getpid()}").write_text(json.dumps([{"test": k[0], "line": k[1], **v} for k, v in rows.items()], indent=1), encoding="utf-8")


# ---- changing the lines -----------------------------------------------------------
class Values(ast.NodeTransformer):
    """Wraps both sides of each comparison so its values are kept. Nothing is evaluated twice."""

    def __init__(self, key):
        self.key = key

    def wrap(self, node, what, op, i):
        new = ast.Call(ast.Name("_witness_keep", ast.Load()), [ast.Constant(self.key), ast.Constant((what, op, i)), node], [])
        return ast.copy_location(new, node)

    def visit_Compare(self, node):
        sides, ops = [node.left, *node.comparators], [OPS[type(o)] for o in node.ops]
        texts = [ast.unparse(s) for s in sides]
        fixed = [isinstance(s, ast.Constant) or (isinstance(s, ast.UnaryOp) and isinstance(s.operand, ast.Constant)) for s in sides]
        flip = {"<": ">", "<=": ">=", ">": "<", ">=": "<="}
        for i, op in enumerate(ops):
            a, b = i, i + 1
            if fixed[a] and not fixed[b] and op in flip:  # 0.1 < x reads better as x > 0.1
                a, b, op = b, a, flip[op]
            for side, n in ((a, 0), (b, 1)):
                sides[side] = self.wrap(sides[side], texts[a], op, n)
        node.left, node.comparators = sides[0], sides[1:]
        return node

    def visit_Lambda(self, node):
        return node

    visit_ListComp = visit_SetComp = visit_GeneratorExp = visit_DictComp = visit_Lambda


def change(source, filename):
    rel = os.path.relpath(filename, ROOT).replace(os.sep, "/")
    tree = real_compile(source, filename, "exec", ast.PyCF_ONLY_AST)
    after = {}
    for text in claimed(rel):
        for s in find(source, tree, text):
            key = (rel, text)
            v = Values(key)
            call = s.value if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call) else None
            if isinstance(s, ast.Assert):
                s.test = v.visit(s.test)
            elif call:
                name = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")
                if name in UNITTEST and len(call.args) >= 2:
                    op, what = UNITTEST[name], ast.unparse(call.args[0])
                    call.args[:2] = [v.wrap(a, what, op, i) for i, a in enumerate(call.args[:2])]
                elif name in ("assertAlmostEqual", "near") and len(call.args) >= 2:
                    what = f"{ast.unparse(call.args[0])}, off from {ast.unparse(call.args[1])}"
                    call.args[:2] = [v.wrap(a, what, "within", i) for i, a in enumerate(call.args[:2])]
                    tol = next((k for k in call.keywords if k.arg == "delta"), None)
                    if tol:
                        tol.value = v.wrap(tol.value, what, "within", 2)
                    elif name == "near" and len(call.args) > 2:
                        call.args[2] = v.wrap(call.args[2], what, "within", 2)
                elif name in ("check", "assertTrue") and call.args:
                    call.args[0] = v.visit(call.args[0])
            after[id(s)] = key

    class Mark(ast.NodeTransformer):
        def generic_visit(self, node):
            super().generic_visit(node)
            for field in ("body", "orelse", "finalbody"):
                rows = getattr(node, field, None)
                if isinstance(rows, list):
                    new = []
                    for r in rows:
                        new.append(r)
                        if id(r) in after:
                            new.append(ast.copy_location(ast.Expr(ast.Call(ast.Name("_witness_done", ast.Load()), [ast.Constant(after[id(r)])], [])), r))
                    setattr(node, field, new)
            return node

    return ast.fix_missing_locations(Mark().visit(tree))


def compile_changed(source, filename="<string>", mode="exec", flags=0, *rest, **more):
    if isinstance(source, str) and mode == "exec" and not flags and str(filename).startswith(str(ROOT)) and Path(filename).suffix == ".py":
        source = change(source, str(filename))
    return real_compile(source, filename, mode, flags, *rest, **more)


if __name__ == "__main__" and os.environ.get("BGMCP_WITNESS_RUN"):
    target = str(ROOT / os.environ["BGMCP_WITNESS_RUN"])
    builtins._witness_keep, builtins._witness_done, builtins.compile = keep, done, compile_changed
    atexit.register(save)
    code = compile_changed(Path(target).read_text(encoding="utf-8"), target)
    if sys.argv and sys.argv[0].endswith("witness.py"):  # plain Python; Blender keeps its own arguments
        sys.argv[0] = target
        sys.path[0] = str(Path(target).parent)
    # A module of its own, so the script can't trip over a name in this file.
    main = types.ModuleType("__main__")
    main.__file__, main.__builtins__ = target, builtins
    ours, sys.modules["__main__"] = sys.modules["__main__"], main
    try:
        exec(code, main.__dict__)
    finally:
        save()
