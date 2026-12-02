"""Compatibility import for the UI implementation in ui/queuepanel.py."""
import sys as _sys
from ui import queuepanel as _implementation
_sys.modules[__name__] = _implementation
