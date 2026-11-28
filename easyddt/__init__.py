"""easyddt - generate ready-to-run ddtFoam cases from one parameter file
and one Gmsh mesh.  Python 2.7 compatible, standard library only."""

__version__ = "0.1.0"


class EasyDDTError(Exception):
    """User-facing error: bad input, unsupported mesh, out-of-range value."""
