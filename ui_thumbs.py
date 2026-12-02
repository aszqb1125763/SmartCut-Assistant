"""Compatibility import for the UI implementation in ui/thumbs.py."""
import sys as _sys
from ui import thumbs as _implementation
_sys.modules[__name__] = _implementation
