"""Write (and re-read, for verification) OpenFOAM polyMesh directories."""
from __future__ import print_function, division

import os
import re

from . import EasyDDTError
from .compat import makedirs, write_text, read_text, xrange

HEAD = """FoamFile
{
    version     2.0;
    format      ascii;
    class       %(cls)s;
%(note)s    location    "constant/polyMesh";
    object      %(obj)s;
}

"""


def _head(cls, obj, note=None):
    n = '    note        "%s";\n' % note if note else ""
    return HEAD % {"cls": cls, "obj": obj, "note": n}


def write(pm, case_dir):
    d = os.path.join(case_dir, "constant", "polyMesh")
    makedirs(d)
    nint = len(pm.neighbour)
    note = "nPoints:%d  nCells:%d  nFaces:%d  nInternalFaces:%d" % (
        len(pm.points), pm.n_cells, len(pm.faces), nint)

    out = [_head("vectorField", "points"), "%d\n(\n" % len(pm.points)]
    out.append("\n".join("(%.12g %.12g %.12g)" % p for p in pm.points))
    out.append("\n)\n")
    write_text(os.path.join(d, "points"), "".join(out))

    out = [_head("faceList", "faces"), "%d\n(\n" % len(pm.faces)]
    out.append("\n".join("%d(%s)" % (len(f), " ".join(str(i) for i in f))
                         for f in pm.faces))
    out.append("\n)\n")
    write_text(os.path.join(d, "faces"), "".join(out))

    for name, data in (("owner", pm.owner), ("neighbour", pm.neighbour)):
        out = [_head("labelList", name, note), "%d\n(\n" % len(data)]
        out.append("\n".join(str(i) for i in data))
        out.append("\n)\n")
        write_text(os.path.join(d, name), "".join(out))

    out = [_head("polyBoundaryMesh", "boundary"), "%d\n(\n" % len(pm.patches)]
    for name, typ, start, n in pm.patches:
        out.append("    %s\n    {\n        type            %s;\n" % (name, typ))
        out.append("        nFaces          %d;\n        startFace       %d;\n    }\n"
                   % (n, start))
    out.append(")\n")
    write_text(os.path.join(d, "boundary"), "".join(out))


# ------------------------------------------------------------ re-reading
def _body(path):
    text = read_text(path)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    i = text.index("}", text.index("FoamFile")) + 1
    return text[i:]


def read(case_dir):
    """Re-read a written polyMesh -> PolyMesh (used by tests / --check)."""
    from .polymesh import PolyMesh
    d = os.path.join(case_dir, "constant", "polyMesh")
    pm = PolyMesh()
    b = _body(os.path.join(d, "points"))
    pm.points = [tuple(float(x) for x in m.groups()) for m in re.finditer(
        r"\(\s*([^\s()]+)\s+([^\s()]+)\s+([^\s()]+)\s*\)", b[b.index("(") + 1:])]
    b = _body(os.path.join(d, "faces"))
    pm.faces = [[int(x) for x in m.group(1).split()]
                for m in re.finditer(r"\d+\(([^)]*)\)", b)]
    pm.owner = [int(x) for x in _body(os.path.join(d, "owner")).replace(
        "(", " ").replace(")", " ").split()[1:]]
    pm.neighbour = [int(x) for x in _body(os.path.join(d, "neighbour")).replace(
        "(", " ").replace(")", " ").split()[1:]]
    pm.n_cells = max(pm.owner) + 1
    b = _body(os.path.join(d, "boundary"))
    for m in re.finditer(r"(\w+)\s*\{([^}]*)\}", b):
        body = m.group(2)
        typ = re.search(r"type\s+(\w+)", body).group(1)
        nf = int(re.search(r"nFaces\s+(\d+)", body).group(1))
        sf = int(re.search(r"startFace\s+(\d+)", body).group(1))
        pm.patches.append((m.group(1), typ, sf, nf))
    return pm


def verify(pm):
    """checkMesh-like topology checks; returns a list of problems."""
    problems = []
    nint = len(pm.neighbour)
    nf = len(pm.faces)
    if len(pm.owner) != nf:
        problems.append("owner size %d != nFaces %d" % (len(pm.owner), nf))
    for f in xrange(nint):
        if not pm.owner[f] < pm.neighbour[f]:
            problems.append("face %d: owner >= neighbour" % f)
            break
    last = (-1, -1)
    for f in xrange(nint):
        cur = (pm.owner[f], pm.neighbour[f])
        if cur < last:
            problems.append("internal faces are not upper-triangular ordered "
                            "(face %d)" % f)
            break
        last = cur
    pos = nint
    for name, typ, start, n in pm.patches:
        if start != pos:
            problems.append("patch %s starts at %d, expected %d" % (name, start, pos))
        pos += n
    if pos != nf:
        problems.append("patches cover %d faces, mesh has %d" % (pos, nf))
    npts = len(pm.points)
    used = set()
    for f in pm.faces:
        if len(set(f)) != len(f) or len(f) < 3:
            problems.append("degenerate face %r" % (f,))
            break
        used.update(f)
        if max(f) >= npts or min(f) < 0:
            problems.append("face references a missing point")
            break
    if len(used) != npts:
        problems.append("%d unused points" % (npts - len(used)))
    return problems
