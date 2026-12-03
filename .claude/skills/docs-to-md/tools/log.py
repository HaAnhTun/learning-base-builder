"""log.py — Centralized logging for docs-to-md tools.

Default: WARNING+ → stderr (silent for normal use).
-v / -vv: INFO / DEBUG to stderr.

stdout is reserved for content (rendered MD, IR JSON) so tools can
be piped without log noise contaminating the output.
"""

from __future__ import annotations

import logging
import sys


_FMT = "%(levelname)s %(name)s: %(message)s"
_FMT_DEBUG = "%(levelname)s %(name)s:%(lineno)d: %(message)s"


def setup(verbosity: int = 0) -> None:
    if verbosity >= 2:
        level, fmt = logging.DEBUG, _FMT_DEBUG
    elif verbosity == 1:
        level, fmt = logging.INFO, _FMT
    else:
        level, fmt = logging.WARNING, _FMT
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter(fmt))
    root.addHandler(handler)
    root.setLevel(level)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
