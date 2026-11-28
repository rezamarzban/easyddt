"""Writes examples/channel2d/mesh.msh: a 200 x 40 mm planar quad mesh
(2 mm cells), physical curve 'walls', physical surface 'domain'."""
import os, sys
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "..", "tests"))
import meshgen
nodes, els = meshgen.rect2d(100, 20, 200.0, 40.0)
meshgen.write_v2(os.path.join(here, "..", "examples", "channel2d", "mesh.msh"),
                 nodes, els, {(1, 1): "walls", (2, 7): "domain"})
