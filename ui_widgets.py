"""Compatibility import for the UI implementation in ui/widgets.py."""
import sys as _sys
from ui import widgets as _implementation
_sys.modules[__name__] = _implementation
