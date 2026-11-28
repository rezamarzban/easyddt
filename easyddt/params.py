"""Reading and validating the user's parameter file (case.py).

The file is *not* executed.  It is parsed with ``ast`` and only literal
values, simple arithmetic, earlier variables and ``dict(key=value, ...)``
are accepted, so a shared case.py can never run arbitrary code.
"""
from __future__ import print_function, division

import ast
import difflib
import math
import os

from . import EasyDDTError
from . import mixtures

SOLVER_MODES = ("both", "pddtFoam", "ddtFoam")

# name -> (default, required)
SPEC = {
    "mesh": (None, True),
    "scale": (1.0, False),
    "pressure": (None, True),
    "temperature": (None, True),
    "mixture": (None, True),
    "x_H2": (None, False),
    "phi": (None, False),
    "ignition": (None, True),
    "end_time": (None, True),
    "write_every": (None, True),
    "solver": ("both", False),
    "switch_time": (None, False),
    "gravity": ((0.0, 0.0, 0.0), False),
    "inviscid": (False, False),
    "boundaries": ({}, False),
    "thickness": (None, False),
    "n_procs": (1, False),
}


# ----------------------------------------------------------------- safe eval
_BINOPS = {
    "Add": lambda a, b: a + b,
    "Sub": lambda a, b: a - b,
    "Mult": lambda a, b: a * b,
    "Div": lambda a, b: a / b,
    "Pow": lambda a, b: a ** b,
}
_CONSTS = {"True": True, "False": False, "None": None, "pi": math.pi}


def _eval(node, env, fname):
    kind = type(node).__name__

    def bad(what):
        raise EasyDDTError(
            "%s, line %s: %s is not allowed in a parameter file "
            "(only numbers, strings, tuples, lists, dict(...) and simple "
            "arithmetic)" % (fname, getattr(node, "lineno", "?"), what))

    if kind == "Num":
        return node.n
    if kind == "Str":
        return node.s
    if kind == "Constant":
        return node.value
    if kind == "NameConstant":
        return node.value
    if kind == "Name":
        if node.id in env:
            return env[node.id]
        if node.id in _CONSTS:
            return _CONSTS[node.id]
        raise EasyDDTError("%s, line %s: unknown name '%s'"
                           % (fname, node.lineno, node.id))
    if kind in ("Tuple", "List"):
        vals = [_eval(e, env, fname) for e in node.elts]
        return tuple(vals) if kind == "Tuple" else vals
    if kind == "Dict":
        return dict((_eval(k, env, fname), _eval(v, env, fname))
                    for k, v in zip(node.keys, node.values))
    if kind == "UnaryOp":
        v = _eval(node.operand, env, fname)
        op = type(node.op).__name__
        if op == "USub":
            return -v
        if op == "UAdd":
            return +v
        bad("operator " + op)
    if kind == "BinOp":
        op = type(node.op).__name__
        if op not in _BINOPS:
            bad("operator " + op)
        return _BINOPS[op](_eval(node.left, env, fname),
                           _eval(node.right, env, fname))
    if kind == "Call":
        func = node.func
        if (type(func).__name__ == "Name" and func.id == "dict"
                and not node.args):
            return dict((kw.arg, _eval(kw.value, env, fname))
                        for kw in node.keywords)
        bad("a function call (only dict(key=value, ...))")
    bad("expression of type " + kind)


def _parse_file(path):
    with open(path, "r") as f:
        src = f.read()
    try:
        tree = ast.parse(src, path)
    except SyntaxError as e:
        raise EasyDDTError("%s: syntax error at line %s: %s"
                           % (path, e.lineno, e.msg))
    env = {}
    for stmt in tree.body:
        kind = type(stmt).__name__
        if kind == "Expr" and type(stmt.value).__name__ in ("Str", "Constant"):
            continue  # docstring / stray string
        if kind != "Assign" or len(stmt.targets) != 1 \
                or type(stmt.targets[0]).__name__ != "Name":
            raise EasyDDTError(
                "%s, line %s: only simple 'name = value' lines are allowed"
                % (path, stmt.lineno))
        env[stmt.targets[0].id] = _eval(stmt.value, env, path)
    return env


# ----------------------------------------------------------------- validation
def _num(env, name, positive=False, lo=None, hi=None):
    v = env[name]
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise EasyDDTError("'%s' must be a number, got %r" % (name, v))
    v = float(v)
    if v != v or v in (float("inf"), float("-inf")):
        raise EasyDDTError("'%s' must be finite" % name)
    if positive and v <= 0.0:
        raise EasyDDTError("'%s' must be > 0, got %g" % (name, v))
    if lo is not None and v < lo:
        raise EasyDDTError("'%s' must be >= %g, got %g" % (name, lo, v))
    if hi is not None and v > hi:
        raise EasyDDTError("'%s' must be <= %g, got %g" % (name, hi, v))
    return v


def _vec3(value, name):
    try:
        v = [float(c) for c in value]
    except (TypeError, ValueError):
        v = None
    if v is None or len(v) != 3:
        raise EasyDDTError("'%s' must be three numbers, e.g. (0, 0, 0)" % name)
    return tuple(v)


class Params(object):
    """Validated parameters (plain attributes)."""

    def __init__(self):
        self.case_dir = None
        self.mesh_path = None


def load(path):
    """Load and validate a parameter file; returns a Params object."""
    if os.path.isdir(path):
        path = os.path.join(path, "case.py")
    if not os.path.isfile(path):
        raise EasyDDTError("parameter file not found: %s" % path)
    env = _parse_file(path)

    for k in list(env):
        if k.startswith("_"):
            continue      # private helper variables are allowed
        if k not in SPEC:
            hint = difflib.get_close_matches(k, list(SPEC), 1)
            raise EasyDDTError("unknown parameter '%s'%s. Known parameters: %s"
                               % (k, " (did you mean '%s'?)" % hint[0]
                                  if hint else "", ", ".join(sorted(SPEC))))
    for k, (default, required) in SPEC.items():
        if k not in env:
            if required:
                raise EasyDDTError("missing required parameter '%s'" % k)
            env[k] = default

    p = Params()
    p.case_dir = os.path.dirname(os.path.abspath(path))
    if not isinstance(env["mesh"], str):
        raise EasyDDTError("'mesh' must be a file name string")
    p.mesh_path = os.path.join(p.case_dir, env["mesh"])
    if not os.path.isfile(p.mesh_path):
        raise EasyDDTError("mesh file not found: %s" % p.mesh_path)

    p.scale = _num(env, "scale", positive=True)
    p.pressure = _num(env, "pressure", positive=True)
    p.temperature = _num(env, "temperature", positive=True)
    p.end_time = _num(env, "end_time", positive=True)
    p.write_every = _num(env, "write_every", positive=True, lo=1e-8)
    if p.write_every > p.end_time:
        raise EasyDDTError("'write_every' (%g) is larger than 'end_time' (%g)"
                           % (p.write_every, p.end_time))

    # mixture + composition
    if not isinstance(env["mixture"], str):
        raise EasyDDTError("'mixture' must be a string such as \"H2-air\"")
    p.mixture = mixtures.get(env["mixture"])
    if env["x_H2"] is not None and env["phi"] is not None:
        raise EasyDDTError("give either 'x_H2' or 'phi', not both")
    if env["x_H2"] is not None:
        x = _num(env, "x_H2")
    elif env["phi"] is not None:
        x = p.mixture.x_from_phi(_num(env, "phi", positive=True))
    else:
        x = p.mixture.x_from_phi(1.0)  # stoichiometric by default
    p.x_H2 = x
    p.mixture.check_state(x, p.pressure, p.temperature)
    p.fH = p.mixture.fh_from_x(x)

    # ignition kernel
    ign = env["ignition"]
    if not isinstance(ign, dict):
        raise EasyDDTError("'ignition' must be dict(center=(x,y,z), "
                           "radius=r, T=temperature)")
    extra = set(ign) - set(["center", "radius", "T"])
    missing = set(["center", "radius", "T"]) - set(ign)
    if missing or extra:
        raise EasyDDTError("'ignition' needs exactly the keys center, radius, "
                           "T (missing: %s, unknown: %s)"
                           % (sorted(missing) or "-", sorted(extra) or "-"))
    p.ign_center = _vec3(ign["center"], "ignition center")
    try:
        p.ign_radius = float(ign["radius"])
        p.ign_T = float(ign["T"])
    except (TypeError, ValueError):
        raise EasyDDTError("ignition radius and T must be numbers")
    if p.ign_radius <= 0.0:
        raise EasyDDTError("ignition radius must be > 0 (metres)")
    if not (500.0 <= p.ign_T <= 4000.0):
        raise EasyDDTError("ignition T = %g K is outside the sensible range "
                           "500..4000 K" % p.ign_T)

    # solver strategy
    if env["solver"] not in SOLVER_MODES:
        raise EasyDDTError("'solver' must be one of %s" % ", ".join(SOLVER_MODES))
    p.solver = env["solver"]
    if env["switch_time"] is not None:
        p.switch_time = _num(env, "switch_time", positive=True)
    else:
        # default mirrors the tutorial (pddtFoam to 8 ms of 12 ms = 2/3),
        # snapped to a multiple of write_every so a time directory is written
        n = max(1, int(round(p.end_time * 2.0 / 3.0 / p.write_every)))
        p.switch_time = n * p.write_every
    if p.solver == "both" and not (0.0 < p.switch_time < p.end_time):
        raise EasyDDTError("'switch_time' (%g) must lie inside (0, end_time=%g)"
                           % (p.switch_time, p.end_time))
    if p.solver == "both":
        n = p.switch_time / p.write_every
        if abs(n - round(n)) > 1e-6:
            raise EasyDDTError("'switch_time' must be a multiple of "
                               "'write_every' so that pddtFoam writes exactly "
                               "the time ddtFoam restarts from")

    p.gravity = _vec3(env["gravity"], "gravity")
    p.inviscid = bool(env["inviscid"])
    p.n_procs = env["n_procs"]
    if not isinstance(p.n_procs, int) or isinstance(p.n_procs, bool) \
            or p.n_procs < 1:
        raise EasyDDTError("'n_procs' must be an integer >= 1")

    b = env["boundaries"]
    if not isinstance(b, dict):
        raise EasyDDTError("'boundaries' must be a dict {patch_name: type}")
    p.boundaries = {}
    for name, typ in b.items():
        t = str(typ).lower()
        if t not in ("wall", "symmetry", "empty"):
            raise EasyDDTError("boundaries['%s'] = %r: allowed types are "
                               "'wall', 'symmetry', 'empty'" % (name, typ))
        p.boundaries[name] = {"wall": "wall", "symmetry": "symmetryPlane",
                              "empty": "empty"}[t]

    p.thickness = None
    if env["thickness"] is not None:
        p.thickness = _num(env, "thickness", positive=True)
    return p
