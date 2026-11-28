"""Minimal reader for ASCII Gmsh meshes (MSH 2.x and 4.1).

Returns a GmshMesh with nodes, linear elements and physical-group names.
Binary files, MSH 4.0 and higher-order elements are rejected with a clear
message (re-export from Gmsh with 'Save as: MSH version 2 ASCII').
"""
from __future__ import print_function, division

from . import EasyDDTError
from .compat import xrange

# gmsh element type -> (dimension, number of nodes, name)
ELEMENT_TYPES = {
    1: (1, 2, "line"),
    2: (2, 3, "triangle"),
    3: (2, 4, "quadrangle"),
    4: (3, 4, "tetrahedron"),
    5: (3, 8, "hexahedron"),
    6: (3, 6, "prism"),
    7: (3, 5, "pyramid"),
    15: (0, 1, "point"),
}


class GmshMesh(object):
    def __init__(self):
        self.nodes = {}          # gmsh node id -> (x, y, z)
        self.elements = []       # (dim, etype, physical_tag, [node ids])
        self.names = {}          # (dim, physical tag) -> name

    def patch_name(self, dim, tag):
        return self.names.get((dim, tag), "patch%d" % tag)


def _need(cond, path, msg):
    if not cond:
        raise EasyDDTError("%s: %s" % (path, msg))


def read(path):
    with open(path, "r") as f:
        first = f.readline()
    if first.lstrip().startswith("("):
        raise EasyDDTError(
            "%s looks like an ANSYS Fluent .msh file. easyddt reads Gmsh "
            "meshes only; export from Gmsh as 'MSH version 2 ASCII' (or "
            "4.1 ASCII)." % path)
    with open(path, "r") as f:
        lines = [ln.strip() for ln in f]
    # drop empty lines (they carry no information in either format)
    lines = [ln for ln in lines if ln]
    _need(lines and lines[0] == "$MeshFormat", path,
          "not a Gmsh .msh file (no $MeshFormat header)")
    ver = lines[1].split()
    version = float(ver[0])
    _need(int(ver[1]) == 0, path,
          "binary .msh files are not supported; save as ASCII")
    if int(version) == 2:
        return _read_v2(path, lines)
    if abs(version - 4.1) < 1e-6:
        return _read_v4(path, lines)
    raise EasyDDTError("%s: Gmsh format version %s is not supported (use "
                       "2.2 or 4.1 ASCII)" % (path, ver[0]))


def _sections(lines):
    """{'$Nodes': (start, end)} with start/end indexing the body lines."""
    sec = {}
    i = 0
    n = len(lines)
    while i < n:
        ln = lines[i]
        if ln.startswith("$") and not ln.startswith("$End"):
            j = i + 1
            while j < n and lines[j] != "$End" + ln[1:]:
                j += 1
            sec[ln] = (i + 1, j)
            i = j
        i += 1
    return sec


def _physical_names(mesh, lines, sec):
    if "$PhysicalNames" in sec:
        a, b = sec["$PhysicalNames"]
        for ln in lines[a + 1:b]:
            parts = ln.split(None, 2)
            mesh.names[(int(parts[0]), int(parts[1]))] = parts[2].strip().strip('"')


def _check_type(path, etype):
    if etype not in ELEMENT_TYPES:
        raise EasyDDTError(
            "%s: unsupported gmsh element type %d (only first-order lines, "
            "triangles, quads, tets, hexes, prisms and pyramids; set "
            "Mesh.ElementOrder = 1)" % (path, etype))


def _read_v2(path, lines):
    sec = _sections(lines)
    for need in ("$Nodes", "$Elements"):
        _need(need in sec, path, "missing section " + need)
    mesh = GmshMesh()
    _physical_names(mesh, lines, sec)
    a, b = sec["$Nodes"]
    n = int(lines[a])
    for ln in lines[a + 1:a + 1 + n]:
        t = ln.split()
        mesh.nodes[int(t[0])] = (float(t[1]), float(t[2]), float(t[3]))
    a, b = sec["$Elements"]
    n = int(lines[a])
    for ln in lines[a + 1:a + 1 + n]:
        t = ln.split()
        etype = int(t[1])
        _check_type(path, etype)
        ntags = int(t[2])
        phys = int(t[3]) if ntags > 0 else 0
        dim, nn, _ = ELEMENT_TYPES[etype]
        ids = [int(x) for x in t[3 + ntags:3 + ntags + nn]]
        _need(len(ids) == nn, path, "element %s has wrong node count" % t[0])
        mesh.elements.append((dim, etype, phys, ids))
    return mesh


def _read_v4(path, lines):
    sec = _sections(lines)
    for need in ("$Nodes", "$Elements"):
        _need(need in sec, path, "missing section " + need)
    mesh = GmshMesh()
    _physical_names(mesh, lines, sec)

    # physical tag of each geometric entity
    ent_phys = {}
    if "$Entities" in sec:
        a, b = sec["$Entities"]
        npnt, ncur, nsur, nvol = [int(x) for x in lines[a].split()]
        k = a + 1
        for dim, count in ((0, npnt), (1, ncur), (2, nsur), (3, nvol)):
            for _ in xrange(count):
                t = lines[k].split()
                k += 1
                tag = int(t[0])
                off = 4 if dim == 0 else 7      # tag [+ xyz | + bbox(6)]
                nphys = int(t[off])
                ent_phys[(dim, tag)] = int(t[off + 1]) if nphys > 0 else 0

    a, b = sec["$Nodes"]
    nblocks = int(lines[a].split()[0])
    k = a + 1
    for _ in xrange(nblocks):
        h = lines[k].split()
        k += 1
        nn = int(h[3])
        tags = [int(lines[k + i]) for i in xrange(nn)]
        k += nn
        for i in xrange(nn):
            c = lines[k + i].split()
            mesh.nodes[tags[i]] = (float(c[0]), float(c[1]), float(c[2]))
        k += nn

    a, b = sec["$Elements"]
    nblocks = int(lines[a].split()[0])
    k = a + 1
    for _ in xrange(nblocks):
        h = [int(x) for x in lines[k].split()]
        k += 1
        edim, etag, etype, ne = h
        _check_type(path, etype)
        dim, nn, _ = ELEMENT_TYPES[etype]
        phys = ent_phys.get((edim, etag), 0)
        for i in xrange(ne):
            t = lines[k + i].split()
            ids = [int(x) for x in t[1:1 + nn]]
            _need(len(ids) == nn, path, "element %s has wrong node count" % t[0])
            mesh.elements.append((dim, etype, phys, ids))
        k += ne
    return mesh
