"""Tiny py2/py3 helpers (the project targets Python 2.7)."""
from __future__ import print_function, division

import os

try:
    xrange = xrange  # noqa  (Python 2)
except NameError:  # pragma: no cover
    xrange = range


def makedirs(path):
    """os.makedirs without exist_ok (not available in Python 2)."""
    if not os.path.isdir(path):
        os.makedirs(path)


def write_text(path, text):
    """Write ASCII text with LF line endings on every platform."""
    with open(path, "wb") as f:
        f.write(text.encode("ascii", "replace"))


def read_text(path):
    with open(path, "r") as f:
        return f.read()
