"""Reader for ddtFoam's interpolationLookUpTable files (cTable, tignTable).

File layout (see src/interpolationLookUpTable in the ddtFoam sources):
  fields  - the independent variables, each with min / max / N (N intervals)
  output  - names of the dependent variables
  values  - one flat list per field and per output, row-major, the *first*
            field varies slowest.  The first len(fields) lists repeat the
            grid coordinates, the rest are the tabulated outputs.
"""
from __future__ import print_function, division

import bisect
import re

from . import EasyDDTError
from .compat import xrange


class LookupTable(object):

    def __init__(self, path):
        self.path = path
        with open(path, "r") as f:
            text = f.read()
        self.logarithmic = bool(re.search(r"logarithmic\s+(true|on|yes)\s*;", text))

        head, sep, tail = text.partition("\nvalues")
        if not sep:
            raise EasyDDTError("%s: no 'values' section" % path)

        fblock = head.split("\nfields", 1)[1].split("\noutput", 1)
        self.field_names = []
        self.dims = []
        for m in re.finditer(
                r"name\s+(\w+)\s*;\s*min\s+([^;\s]+)\s*;[^}]*?max\s+([^;\s]+)"
                r"\s*;[^}]*?N\s+(\d+)\s*;", fblock[0]):
            self.field_names.append(m.group(1))
            self.dims.append(int(m.group(4)) + 1)  # N intervals -> N+1 points
        self.output_names = re.findall(r"name\s+(\w+)\s*;", fblock[1])
        nin = len(self.field_names)
        nout = len(self.output_names)
        if nin == 0 or nout == 0:
            raise EasyDDTError("%s: cannot parse fields/output sections" % path)

        tail = re.sub(r"//[^\n]*", "", tail)
        tok = re.findall(r"[()]|[^\s()]+", tail)
        pos = 0
        nlists = int(tok[pos])
        pos += 1
        if nlists != nin + nout or tok[pos] != "(":
            raise EasyDDTError("%s: expected %d value lists, found %d"
                               % (path, nin + nout, nlists))
        pos += 1
        total = 1
        for d in self.dims:
            total *= d
        cols = []
        for _ in xrange(nlists):
            count = int(tok[pos])
            if tok[pos + 1] != "(" or count != total:
                raise EasyDDTError("%s: value list has %d entries, grid has %d"
                                   % (path, count, total))
            cols.append([float(x) for x in tok[pos + 2:pos + 2 + count]])
            pos += 2 + count
            if tok[pos] != ")":
                raise EasyDDTError("%s: malformed value list" % path)
            pos += 1

        # grid axes from the coordinate columns
        self.axes = []
        stride = total
        for i in xrange(nin):
            stride //= self.dims[i]
            self.axes.append([cols[i][k * stride] for k in xrange(self.dims[i])])
        self.strides = []
        s = total
        for d in self.dims:
            s //= d
            self.strides.append(s)
        self.data = dict((n, cols[nin + j])
                         for j, n in enumerate(self.output_names))

    def lo(self, name):
        return self.axes[self.field_names.index(name)][0]

    def hi(self, name):
        return self.axes[self.field_names.index(name)][-1]

    def lookup(self, coords, tol=1e-9):
        """Multilinear interpolation; coords in the order of field_names.

        Raises EasyDDTError if a coordinate is outside the tabulated range.
        Returns {output name: value}."""
        idx = []
        frac = []
        for ax, x, name in zip(self.axes, coords, self.field_names):
            span = ax[-1] - ax[0]
            if x < ax[0] - tol * span or x > ax[-1] + tol * span:
                raise EasyDDTError(
                    "%s = %g is outside the range of %s (%g .. %g)"
                    % (name, x, self.path.replace("\\", "/").split("/")[-1],
                       ax[0], ax[-1]))
            i = min(max(bisect.bisect_right(ax, x) - 1, 0), len(ax) - 2)
            w = (x - ax[i]) / (ax[i + 1] - ax[i])
            idx.append(i)
            frac.append(min(max(w, 0.0), 1.0))
        result = {}
        n = len(idx)
        for name, col in self.data.items():
            acc = 0.0
            for corner in xrange(1 << n):
                w = 1.0
                off = 0
                for d in xrange(n):
                    up = (corner >> d) & 1
                    w *= frac[d] if up else 1.0 - frac[d]
                    off += (idx[d] + up) * self.strides[d]
                if w:
                    acc += w * col[off]
            result[name] = acc
        return result
