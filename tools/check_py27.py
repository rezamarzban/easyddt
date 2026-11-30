"""Static guard: report Python-3-only syntax/APIs (Python 2.7 is the target).
Usage: python3 tools/check_py27.py"""
import ast, os, sys
BAD_CALLS = {"super": "zero-arg super()"}
BAD_ATTR = {"exist_ok", "isclose", "monotonic_ns", "run", "quote", "removeprefix", "isascii"}
root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
bad = 0
for d, dirs, fs in os.walk(root):
    dirs[:] = [x for x in dirs if x not in ("debug", ".git")]   # debug/ is Python 3 only (CI helpers)
    for f in fs:
        if not f.endswith(".py") and f != "easyddt":
            continue
        p = os.path.join(d, f)
        if f == "check_py27.py":
            continue
        with open(p) as fh:
            t = ast.parse(fh.read(), p)
        for n in ast.walk(t):
            kind = type(n).__name__
            msg = None
            if kind in ("JoinedStr", "AnnAssign", "Nonlocal", "YieldFrom", "AsyncFunctionDef", "NamedExpr", "Await"):
                msg = kind
            elif kind == "FunctionDef" and (n.args.kwonlyargs or n.returns or any(a.annotation for a in n.args.args)):
                msg = "kw-only args / annotations"
            elif kind == "Call" and isinstance(n.func, ast.Name) and n.func.id == "super" and not n.args:
                msg = "zero-arg super()"
            elif kind == "keyword" and n.arg in ("exist_ok", "encoding", "newline", "end", "flush"):
                msg = "keyword '%s'" % n.arg
            elif kind == "Attribute" and n.attr in BAD_ATTR and n.attr != "run":
                msg = "attribute ." + n.attr
            if msg:
                bad += 1
                print("%s:%s: %s" % (p, getattr(n, "lineno", "?"), msg))
print("py2.7 static check:", "FAILED" if bad else "ok")
sys.exit(1 if bad else 0)
