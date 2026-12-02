"""Compatibility import for the UI implementation in ui/autoedit.py."""
import sys as _sys
from ui import autoedit as _implementation
_sys.modules[__name__] = _implementation
