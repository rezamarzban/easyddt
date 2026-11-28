"""Mixture registry.

ddtFoam does not solve for arbitrary chemistry: the solver sources hard-code
the species H2, O2 and N2 and read two pre-computed tables (cTable: burnt
state, tignTable: auto-ignition delay) indexed by the H2 mass fraction fH of
the fresh gas, the pressure and the fresh-gas temperature.  A mixture can be
used with easyddt only if such tables exist for it.  Currently that is the
H2-air family (any H2 content inside the tabulated range).
"""
from __future__ import print_function, division

import os

from . import EasyDDTError
from .tables import LookupTable

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

M_H2 = 2.01588
M_O2 = 31.9988
M_N2 = 28.0134
Y_O2_AIR = 0.23295          # value used by the solver (chemistryProperties)


class H2Air(object):
    name = "H2-air"
    data_dir = os.path.join(DATA_DIR, "h2-air")
    inert = "N2"
    species = ["O2", "H", "OH", "O", "H2", "H2O", "N2", "HO2", "H2O2"]
    y_o2_air = Y_O2_AIR
    mech_files = ["OConaire.inp", "therm_extended.dat"]
    c_table = "cTable"
    tign_table = "tignTable"
    # tabulated validity ranges (checked against the table files on load)
    x_min = 0.010     # tignTable: fH >= 0.00071
    x_max = 0.600     # both tables: fH <= 0.09487

    def __init__(self):
        inv = Y_O2_AIR / M_O2 + (1.0 - Y_O2_AIR) / M_N2
        self.m_air = 1.0 / inv
        self.x_o2_air = (Y_O2_AIR / M_O2) / inv
        self._ctable = None

    # --- composition -----------------------------------------------------
    def x_from_phi(self, phi):
        r = 2.0 * phi * self.x_o2_air         # mol H2 per mol air
        return r / (1.0 + r)

    def fh_from_x(self, x):
        return x * M_H2 / (x * M_H2 + (1.0 - x) * self.m_air)

    def unburnt_Y(self, fh):
        """Fresh-gas mass fractions {species: Y} (same as lookupc.H)."""
        y = dict((s, 0.0) for s in self.species)
        y["H2"] = fh
        y["O2"] = Y_O2_AIR * (1.0 - fh)
        y["N2"] = 1.0 - y["H2"] - y["O2"]
        return y

    # --- tables ----------------------------------------------------------
    @property
    def ctable(self):
        if self._ctable is None:
            self._ctable = LookupTable(os.path.join(self.data_dir, self.c_table))
        return self._ctable

    def burnt_Y(self, fh, p, tu):
        """Burnt-gas mass fractions from cTable at (fH, p, Tu)."""
        t = self.ctable
        vals = t.lookup([fh, p, tu])
        y = dict((s, max(vals[s], 0.0)) for s in self.species)
        y["N2"] = max(0.0, 1.0 - sum(v for k, v in y.items() if k != "N2"))
        return y

    def check_state(self, x, p, t):
        if not (self.x_min <= x <= self.x_max):
            raise EasyDDTError(
                "H2 mole fraction %.4f is outside the tabulated range "
                "%.3f .. %.3f (phi %.3f .. %.3f) of the %s tables"
                % (x, self.x_min, self.x_max,
                   self._phi(self.x_min), self._phi(self.x_max), self.name))
        if not (1.0e4 <= p <= 1.0e7):
            raise EasyDDTError("pressure %g Pa is outside the tabulated range "
                               "1e4 .. 1e7 Pa" % p)
        if not (250.0 <= t <= 1590.0):
            raise EasyDDTError("temperature %g K is outside the tabulated "
                               "range 250 .. 1590 K" % t)

    def _phi(self, x):
        return (x / (1.0 - x)) / (2.0 * self.x_o2_air)


_REGISTRY = {"h2-air": H2Air}
_ALIASES = {"h2/air": "h2-air", "h2air": "h2-air", "h2_air": "h2-air",
            "hydrogen-air": "h2-air", "air-h2": "h2-air"}


def available():
    return sorted(c.name for c in _REGISTRY.values())


def get(name):
    key = name.strip().lower().replace(" ", "")
    key = _ALIASES.get(key, key)
    if key not in _REGISTRY:
        raise EasyDDTError(
            "mixture '%s' has no lookup tables. ddtFoam needs a cTable and a "
            "tignTable for every mixture; available: %s"
            % (name, ", ".join(available())))
    return _REGISTRY[key]()
