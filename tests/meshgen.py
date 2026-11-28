"""Helpers that write small Gmsh meshes (v2.2 / v4.1 ASCII) for the tests and
for the shipped example.  Pure standard library."""
from __future__ import print_function, division

# hex split into 6 tets (Kuhn); node order of the hexahedron as in gmsh
_HEX_TO_TETS = [(0, 1, 2, 6), (0, 2, 3, 6), (0, 3, 7, 6),
                (0, 7, 4, 6), (0, 4, 5, 6), (0, 5, 1, 6)]


def box(nx, ny, nz, lx, ly, lz, cell="hex"):
    """Structured box.  Returns (nodes, elements) with
    elements = [(dim, etype, physical tag, nodes)].  Physical surfaces:
    1 = walls (x/y faces), 2 = frontAndBack (z faces)  [volume tag 9]."""
    def nid(i, j, k):
        return 1 + i + (nx + 1) * (j + (ny + 1) * k)
    nodes = {}
    for k in range(nz + 1):
        for j in range(ny + 1):
            for i in range(nx + 1):
                nodes[nid(i, j, k)] = (lx * i / nx, ly * j / ny, lz * k / nz)
    els = []
    for k in range(nz):
        for j in range(ny):
            for i in range(nx):
                h = [nid(i, j, k), nid(i + 1, j, k), nid(i + 1, j + 1, k),
                     nid(i, j + 1, k), nid(i, j, k + 1), nid(i + 1, j, k + 1),
                     nid(i + 1, j + 1, k + 1), nid(i, j + 1, k + 1)]
                if cell == "hex":
                    els.append((3, 5, 9, h))
                elif cell == "tet":
                    for t in _HEX_TO_TETS:
                        els.append((3, 4, 9, [h[a] for a in t]))
                elif cell == "prism":
                    # split hex into two prisms along the diagonal of the
                    # bottom/top squares
                    els.append((3, 6, 9, [h[0], h[1], h[2], h[4], h[5], h[6]]))
                    els.append((3, 6, 9, [h[0], h[2], h[3], h[4], h[6], h[7]]))
    # boundary quads (split to triangles for tets / prisms)
    def quad(a, b, c, d, tag):
        if cell == "tet":
            els.append((2, 2, tag, [a, b, c]))
            els.append((2, 2, tag, [a, c, d]))
        else:
            els.append((2, 3, tag, [a, b, c, d]))
    if cell == "tet":
        # the Kuhn split puts a diagonal 0-2/0-6... on every boundary quad;
        # exact triangle match is not guaranteed, so tag boundary triangles
        # through the cells instead (done by the caller via untagged faces)
        return nodes, [e for e in els if e[0] == 3]
    for k in range(nz):
        for j in range(ny):
            quad(nid(0, j, k), nid(0, j + 1, k), nid(0, j + 1, k + 1),
                 nid(0, j, k + 1), 1)
            quad(nid(nx, j, k), nid(nx, j, k + 1), nid(nx, j + 1, k + 1),
                 nid(nx, j + 1, k), 1)
    for k in range(nz):
        for i in range(nx):
            quad(nid(i, 0, k), nid(i, 0, k + 1), nid(i + 1, 0, k + 1),
                 nid(i + 1, 0, k), 1)
            quad(nid(i, ny, k), nid(i + 1, ny, k), nid(i + 1, ny, k + 1),
                 nid(i, ny, k + 1), 1)
    if cell != "prism":
        for j in range(ny):
            for i in range(nx):
                quad(nid(i, j, 0), nid(i, j + 1, 0), nid(i + 1, j + 1, 0),
                     nid(i + 1, j, 0), 2)
                quad(nid(i, j, nz), nid(i + 1, j, nz), nid(i + 1, j + 1, nz),
                     nid(i, j + 1, nz), 2)
    return nodes, els


def rect2d(nx, ny, lx, ly, tri=False, names=True):
    """2-D rectangle (z = 0).  Physical curve 1 = walls, surface tag 7."""
    def nid(i, j):
        return 1 + i + (nx + 1) * j
    nodes = dict((nid(i, j), (lx * i / nx, ly * j / ny, 0.0))
                 for j in range(ny + 1) for i in range(nx + 1))
    els = []
    for j in range(ny):
        for i in range(nx):
            q = [nid(i, j), nid(i + 1, j), nid(i + 1, j + 1), nid(i, j + 1)]
            if tri:
                els.append((2, 2, 7, [q[0], q[1], q[2]]))
                els.append((2, 2, 7, [q[0], q[2], q[3]]))
            else:
                els.append((2, 3, 7, q))
    tag = 1 if names else 0
    for i in range(nx):
        els.append((1, 1, tag, [nid(i, 0), nid(i + 1, 0)]))
        els.append((1, 1, tag, [nid(i + 1, ny), nid(i, ny)]))
    for j in range(ny):
        els.append((1, 1, tag, [nid(0, j + 1), nid(0, j)]))
        els.append((1, 1, tag, [nid(nx, j), nid(nx, j + 1)]))
    return nodes, els


_NN = {1: 2, 2: 3, 3: 4, 4: 4, 5: 8, 6: 6, 7: 5}


def write_v2(path, nodes, els, names):
    with open(path, "w") as f:
        f.write("$MeshFormat\n2.2 0 8\n$EndMeshFormat\n")
        if names:
            f.write("$PhysicalNames\n%d\n" % len(names))
            for (d, t), n in sorted(names.items()):
                f.write('%d %d "%s"\n' % (d, t, n))
            f.write("$EndPhysicalNames\n")
        f.write("$Nodes\n%d\n" % len(nodes))
        for i in sorted(nodes):
            f.write("%d %.12g %.12g %.12g\n" % ((i,) + nodes[i]))
        f.write("$EndNodes\n$Elements\n%d\n" % len(els))
        for n, (d, et, ph, ids) in enumerate(els, 1):
            f.write("%d %d 2 %d %d %s\n" % (n, et, ph, ph,
                                            " ".join(str(x) for x in ids)))
        f.write("$EndElements\n")


def write_v41(path, nodes, els, names):
    """MSH 4.1 ASCII: one entity per (dim, physical tag)."""
    groups = {}
    for d, et, ph, ids in els:
        groups.setdefault((d, ph, et), []).append(ids)
    ents = sorted(set((d, ph) for d, ph, _ in groups))
    with open(path, "w") as f:
        f.write("$MeshFormat\n4.1 0 8\n$EndMeshFormat\n")
        if names:
            f.write("$PhysicalNames\n%d\n" % len(names))
            for (d, t), n in sorted(names.items()):
                f.write('%d %d "%s"\n' % (d, t, n))
            f.write("$EndPhysicalNames\n")
        bydim = dict((d, [e for e in ents if e[0] == d]) for d in range(4))
        f.write("$Entities\n0 %d %d %d\n" % (len(bydim[1]), len(bydim[2]),
                                             len(bydim[3])))
        for d in (1, 2, 3):
            for (_, ph) in bydim[d]:
                if ph:
                    f.write("%d 0 0 0 1 1 1 1 %d 0\n" % (ph, ph))
                else:
                    f.write("%d 0 0 0 1 1 1 0 0\n" % (100 + d))
        f.write("$EndEntities\n")
        ids_sorted = sorted(nodes)
        f.write("$Nodes\n1 %d %d %d\n" % (len(nodes), ids_sorted[0], ids_sorted[-1]))
        f.write("3 1 0 %d\n" % len(nodes))
        for i in ids_sorted:
            f.write("%d\n" % i)
        for i in ids_sorted:
            f.write("%.12g %.12g %.12g\n" % nodes[i])
        f.write("$EndNodes\n")
        f.write("$Elements\n%d %d 1 %d\n" % (len(groups), len(els), len(els)))
        n = 0
        for (d, ph, et), lst in sorted(groups.items()):
            tag = ph if ph else 100 + d
            f.write("%d %d %d %d\n" % (d, tag, et, len(lst)))
            for ids in lst:
                n += 1
                f.write("%d %s\n" % (n, " ".join(str(x) for x in ids)))
        f.write("$EndElements\n")
