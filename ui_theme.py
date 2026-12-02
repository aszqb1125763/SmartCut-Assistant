"""Compatibility import for the UI implementation in ui/theme.py."""
import sys as _sys
from ui import theme as _implementation
_sys.modules[__name__] = _implementation
