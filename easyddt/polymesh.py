"""Gmsh mesh -> OpenFOAM polyMesh (pure Python, no OpenFOAM needed).

Pipeline
  1. optional extrusion of a 2-D (triangle/quad) mesh to one cell thickness
     with an 'empty' front/back patch;
  2. face generation for all cells, orientation of every face outward of
     its owner by geometry, detection of internal / boundary faces;
  3. OpenFOAM ordering: internal faces sorted by (owner, neighbour)
     (upper-triangular), boundary faces grouped by patch;
  4. geometric checks (positive volumes, closed cells).
"""
from __future__ import print_function, division

import math

from . import EasyDDTError
from .compat import xrange

# local faces of the supported cells in gmsh node numbering (cyclic order;
# orientation is fixed afterwards from the geometry)
CELL_FACES = {
    4: [(0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)],                      # tet
    5: [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
        (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)],                        # hex
    6: [(0, 2, 1), (3, 4, 5), (0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5)],  # prism
    7: [(0, 3, 2, 1), (0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)],        # pyramid
}
DEFAULT_PATCH = "defaultFaces"
FRONT_BACK = "frontAndBack"


class PolyMesh(object):
    def __init__(self):
        self.points = []        # [(x, y, z)]
        self.faces = []         # [[point ids]]
        self.owner = []
        self.neighbour = []
        self.patches = []       # [(name, type, startFace, nFaces)]
        self.n_cells = 0
        self.h_min = None       # smallest in-plane edge length [m]
        self.is_2d = False
        self.notes = []         # human-readable info/warnings
        self.geom = None        # (volumes, centres) once checked


# ----------------------------------------------------------------- patch types
def infer_patch_type(name, overrides):
    if name in overrides:
        return overrides[name]
    low = name.lower()
    if low.startswith("empty") or "empty" in low or low in (
            "frontandback", "front", "back", "frontback"):
        return "empty"
    if low.startswith("sym") or "symm" in low:
        return "symmetryPlane"
    return "wall"


# ----------------------------------------------------------------- geometry
def _newell(pts, ids):
    nx = ny = nz = 0.0
    n = len(ids)
    for i in xrange(n):
        a = pts[ids[i]]
        b = pts[ids[(i + 1) % n]]
        nx += (a[1] - b[1]) * (a[2] + b[2])
        ny += (a[2] - b[2]) * (a[0] + b[0])
        nz += (a[0] - b[0]) * (a[1] + b[1])
    return nx, ny, nz


def _outward(pts, ids, cc):
    """Return ids reversed if needed so the face normal points away from cc."""
    nx, ny, nz = _newell(pts, ids)
    fx = sum(pts[i][0] for i in ids) / len(ids) - cc[0]
    fy = sum(pts[i][1] for i in ids) / len(ids) - cc[1]
    fz = sum(pts[i][2] for i in ids) / len(ids) - cc[2]
    if nx * fx + ny * fy + nz * fz < 0.0:
        return list(reversed(ids))
    return list(ids)


def face_geometry(pts, ids):
    """(area vector, centre) following OpenFOAM's triangle-fan definition."""
    n = len(ids)
    if n == 3:
        a, b, c = pts[ids[0]], pts[ids[1]], pts[ids[2]]
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        s = (0.5 * (uy * vz - uz * vy), 0.5 * (uz * vx - ux * vz),
             0.5 * (ux * vy - uy * vx))
        return s, ((a[0] + b[0] + c[0]) / 3.0, (a[1] + b[1] + c[1]) / 3.0,
                   (a[2] + b[2] + c[2]) / 3.0)
    cx = sum(pts[i][0] for i in ids) / n
    cy = sum(pts[i][1] for i in ids) / n
    cz = sum(pts[i][2] for i in ids) / n
    sx = sy = sz = sa = sax = say = saz = 0.0
    for k in xrange(n):
        p = pts[ids[k]]
        q = pts[ids[(k + 1) % n]]
        ex, ey, ez = q[0] - p[0], q[1] - p[1], q[2] - p[2]
        fx, fy, fz = cx - p[0], cy - p[1], cz - p[2]
        nx = ey * fz - ez * fy
        ny = ez * fx - ex * fz
        nz = ex * fy - ey * fx
        a = math.sqrt(nx * nx + ny * ny + nz * nz)
        sx += nx
        sy += ny
        sz += nz
        sa += a
        sax += a * (p[0] + q[0] + cx)
        say += a * (p[1] + q[1] + cy)
        saz += a * (p[2] + q[2] + cz)
    if sa <= 0.0:
        return (0.0, 0.0, 0.0), (cx, cy, cz)
    return (0.5 * sx, 0.5 * sy, 0.5 * sz), (sax / sa / 3.0, say / sa / 3.0,
                                            saz / sa / 3.0)


def cell_geometry(mesh):
    """Cell volumes, centres and a closure error per cell (OpenFOAM method)."""
    nc = mesh.n_cells
    pts = mesh.points
    fa = []
    fc = []
    est = [[0.0, 0.0, 0.0, 0] for _ in xrange(nc)]
    for f, ids in enumerate(mesh.faces):
        s, c = face_geometry(pts, ids)
        fa.append(s)
        fc.append(c)
        cells = [mesh.owner[f]]
        if f < len(mesh.neighbour):
            cells.append(mesh.neighbour[f])
        for ci in cells:
            e = est[ci]
            e[0] += c[0]
            e[1] += c[1]
            e[2] += c[2]
            e[3] += 1
    vol = [0.0] * nc
    ctr = [[0.0, 0.0, 0.0] for _ in xrange(nc)]
    sumS = [[0.0, 0.0, 0.0] for _ in xrange(nc)]
    sumA = [0.0] * nc
    for f in xrange(len(mesh.faces)):
        s = fa[f]
        c = fc[f]
        mag = math.sqrt(s[0] ** 2 + s[1] ** 2 + s[2] ** 2)
        for ci, sign in ((mesh.owner[f], 1.0),
                         (mesh.neighbour[f] if f < len(mesh.neighbour) else -1,
                          -1.0)):
            if ci < 0:
                continue
            e = est[ci]
            ex, ey, ez = e[0] / e[3], e[1] / e[3], e[2] / e[3]
            pv = sign * (s[0] * (c[0] - ex) + s[1] * (c[1] - ey)
                         + s[2] * (c[2] - ez)) / 3.0
            vol[ci] += pv
            ctr[ci][0] += pv * (0.75 * c[0] + 0.25 * ex)
            ctr[ci][1] += pv * (0.75 * c[1] + 0.25 * ey)
            ctr[ci][2] += pv * (0.75 * c[2] + 0.25 * ez)
            sumS[ci][0] += sign * s[0]
            sumS[ci][1] += sign * s[1]
            sumS[ci][2] += sign * s[2]
            sumA[ci] += mag
    centres = []
    closure = []
    for ci in xrange(nc):
        v = vol[ci]
        if v != 0.0:
            centres.append((ctr[ci][0] / v, ctr[ci][1] / v, ctr[ci][2] / v))
        else:
            e = est[ci]
            centres.append((e[0] / e[3], e[1] / e[3], e[2] / e[3]))
        m = math.sqrt(sumS[ci][0] ** 2 + sumS[ci][1] ** 2 + sumS[ci][2] ** 2)
        closure.append(m / sumA[ci] if sumA[ci] > 0 else 1.0)
    return vol, centres, closure


def min_edge_length(pts, faces, skip_axis_z=False):
    best = float("inf")
    for ids in faces:
        n = len(ids)
        for k in xrange(n):
            p = pts[ids[k]]
            q = pts[ids[(k + 1) % n]]
            dz = 0.0 if skip_axis_z else q[2] - p[2]
            d2 = (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2 + dz * dz
            if 0.0 < d2 < best:
                best = d2
    return math.sqrt(best)


# ----------------------------------------------------------------- 2-D -> 3-D
def _extrude_2d(gm, thickness, notes):
    """Return (node list, cells, facets, patch spec) for a planar 2-D mesh."""
    surf = [(et, ids) for (d, et, ph, ids) in gm.elements if d == 2]
    zs = set()
    for _, ids in surf:
        for i in ids:
            zs.add(round(gm.nodes[i][2], 9))
    spread = max(zs) - min(zs)
    xy = [gm.nodes[i] for _, ids in surf for i in ids]
    size = max(max(p[0] for p in xy) - min(p[0] for p in xy),
               max(p[1] for p in xy) - min(p[1] for p in xy), 1e-30)
    if spread > 1e-6 * size:
        raise EasyDDTError(
            "the mesh has only surface elements and they are not planar "
            "(z varies by %g). A 2-D mesh must lie in a plane z = const; for "
            "anything else provide a volume mesh." % spread)
    return surf


def build(gm, scale, thickness=None, overrides=None):
    """Convert a GmshMesh into a PolyMesh."""
    overrides = overrides or {}
    pm = PolyMesh()

    vols = [(et, ids) for (d, et, ph, ids) in gm.elements if d == 3]
    is2d = False
    if not vols:
        surf = [(et, ids) for (d, et, ph, ids) in gm.elements if d == 2]
        if not surf:
            raise EasyDDTError("the mesh contains no volume (3-D) and no "
                               "surface (2-D) elements")
        is2d = True

    # ---- node coordinates (scaled) and renumbering
    if not is2d:
        used = sorted(set(i for _, ids in vols for i in ids))
        index = dict((g, k) for k, g in enumerate(used))
        pts = [tuple(c * scale for c in gm.nodes[g]) for g in used]
        cells = [(et, [index[i] for i in ids]) for et, ids in vols]
        # boundary facets with patch names
        facets = {}      # key -> patch name
        for (d, et, ph, ids) in gm.elements:
            if d == 2:
                if any(i not in index for i in ids):
                    continue
                key = tuple(sorted(index[i] for i in ids))
                facets[key] = gm.patch_name(2, ph) if ph else DEFAULT_PATCH
        patch_order = _patch_order(gm, 2, facets)
        pm.h_min = None
    else:
        pm.is_2d = True
        _extrude_2d(gm, thickness, pm.notes)
        surf = [(et, ids) for (d, et, ph, ids) in gm.elements if d == 2]
        used = sorted(set(i for _, ids in surf for i in ids))
        index = dict((g, k) for k, g in enumerate(used))
        n2 = len(used)
        xy = [(gm.nodes[g][0] * scale, gm.nodes[g][1] * scale) for g in used]
        # in-plane minimum edge length (before extrusion) for time-step estimate
        hmin = float("inf")
        for et, ids in surf:
            m = len(ids)
            for k in xrange(m):
                a = xy[index[ids[k]]]
                b = xy[index[ids[(k + 1) % m]]]
                d = math.hypot(a[0] - b[0], a[1] - b[1])
                if 0.0 < d < hmin:
                    hmin = d
        if thickness is None:
            thickness = hmin * 4.0 if hmin < float("inf") else 1e-3
            pm.notes.append("2-D mesh: extruded to a single cell layer of "
                            "thickness %.4g m (set 'thickness' to change; it "
                            "does not influence the 2-D solution)" % thickness)
        z0, z1 = -0.5 * thickness, 0.5 * thickness
        pts = [(x, y, z0) for (x, y) in xy] + [(x, y, z1) for (x, y) in xy]
        cells = []
        for et, ids in surf:
            loc = [index[i] for i in ids]
            # counter-clockwise polygon (not required by the face logic, but
            # keeps the extruded node order tidy)
            if sum(xy[loc[k]][0] * xy[loc[(k + 1) % len(loc)]][1]
                   - xy[loc[(k + 1) % len(loc)]][0] * xy[loc[k]][1]
                   for k in xrange(len(loc))) < 0:
                loc.reverse()
            if len(loc) == 4:
                cells.append((5, loc + [i + n2 for i in loc]))
            else:
                cells.append((6, loc + [i + n2 for i in loc]))
        facets = {}
        for (d, et, ph, ids) in gm.elements:
            if d == 1:
                if ids[0] not in index or ids[1] not in index:
                    continue
                a, b = index[ids[0]], index[ids[1]]
                key = tuple(sorted((a, b, a + n2, b + n2)))
                facets[key] = gm.patch_name(1, ph) if ph else DEFAULT_PATCH
        # front and back
        for et, ids in surf:
            loc = [index[i] for i in ids]
            facets[tuple(sorted(loc))] = FRONT_BACK
            facets[tuple(sorted(i + n2 for i in loc))] = FRONT_BACK
        patch_order = _patch_order(gm, 1, facets)
        if FRONT_BACK not in patch_order:
            patch_order.append(FRONT_BACK)
        overrides = dict(overrides)
        overrides.setdefault(FRONT_BACK, "empty")
        pm.h_min = hmin

    pm.points = pts
    pm.n_cells = len(cells)
    _faces_and_ordering(pm, cells, facets, patch_order, overrides)
    return pm


def _patch_order(gm, dim, facets):
    """Patch names in a stable order (gmsh physical tag), default patch last."""
    names = set(facets.values())
    ordered = []
    tags = sorted(t for (d, t) in gm.names if d == dim)
    for t in tags:
        nm = gm.names[(dim, t)]
        if nm in names and nm not in ordered:
            ordered.append(nm)
    for nm in sorted(names):
        if nm not in ordered and nm != DEFAULT_PATCH:
            ordered.append(nm)
    return ordered


def _faces_and_ordering(pm, cells, facets, patch_order, overrides):
    pts = pm.points
    fmap = {}
    for ci, (et, ids) in enumerate(cells):
        cc = [sum(pts[i][k] for i in ids) / len(ids) for k in (0, 1, 2)]
        for loc in CELL_FACES[et]:
            nodes = [ids[j] for j in loc]
            if len(set(nodes)) != len(nodes):
                continue          # degenerate (collapsed) face of a pyramid etc.
            key = tuple(sorted(nodes))
            fmap.setdefault(key, []).append((ci, nodes, cc))

    internal = []
    boundary = {}
    for key, lst in fmap.items():
        if len(lst) == 1:
            ci, nodes, cc = lst[0]
            boundary.setdefault(facets.get(key, DEFAULT_PATCH), []).append(
                (ci, _outward(pts, nodes, cc)))
        elif len(lst) == 2:
            lst.sort(key=lambda e: e[0])
            (c1, n1, cc1), (c2, _, _) = lst
            if c1 == c2:
                raise EasyDDTError("cell %d has a face counted twice "
                                   "(degenerate element)" % c1)
            internal.append((c1, c2, _outward(pts, n1, cc1)))
        else:
            raise EasyDDTError("a face is shared by %d cells: the mesh is "
                               "non-manifold or has duplicate elements"
                               % len(lst))
    stray = [k for k in facets if k not in fmap]
    if stray:
        pm.notes.append("WARNING: %d tagged boundary facets do not belong to "
                        "any cell and were ignored" % len(stray))
    inner_tagged = [k for k in facets if k in fmap and len(fmap[k]) == 2]
    if inner_tagged:
        pm.notes.append("WARNING: %d tagged facets lie inside the domain (not "
                        "on its boundary) and were ignored" % len(inner_tagged))

    internal.sort(key=lambda e: (e[0], e[1]))
    pm.faces = [e[2] for e in internal]
    pm.owner = [e[0] for e in internal]
    pm.neighbour = [e[1] for e in internal]

    order = list(patch_order)
    if DEFAULT_PATCH in boundary and DEFAULT_PATCH not in order:
        order.append(DEFAULT_PATCH)
        pm.notes.append(
            "WARNING: %d boundary faces carry no physical name and were put "
            "into patch '%s' (treated as wall)"
            % (len(boundary[DEFAULT_PATCH]), DEFAULT_PATCH))
    for name in order:
        flist = sorted(boundary.get(name, []), key=lambda e: (e[0], e[1]))
        if not flist:
            continue
        start = len(pm.faces)
        for ci, nodes in flist:
            pm.faces.append(nodes)
            pm.owner.append(ci)
        pm.patches.append((name, infer_patch_type(name, overrides), start,
                           len(flist)))
    if not pm.patches:
        raise EasyDDTError("the mesh has no boundary faces (is it closed "
                           "on all sides?)")
    if pm.is_2d is False:
        pm.h_min = min_edge_length(pts, pm.faces)


def check(pm, strict=True):
    """Geometric sanity checks; returns (volumes, centres) (cached)."""
    if getattr(pm, "geom", None) is not None:
        return pm.geom
    vol, ctr, closure = cell_geometry(pm)
    neg = [i for i, v in enumerate(vol) if v <= 0.0]
    if neg:
        raise EasyDDTError(
            "%d cells have zero or negative volume (first: cell %d). The "
            "mesh is degenerate or inverted." % (len(neg), neg[0]))
    worst = max(closure)
    if worst > 1e-6:
        raise EasyDDTError("cell %d is not closed (face-area sum error %.2e); "
                           "a face is missing or mis-oriented"
                           % (closure.index(worst), worst))
    pm.geom = (vol, ctr)
    return pm.geom
