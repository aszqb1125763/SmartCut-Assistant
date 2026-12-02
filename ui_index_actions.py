"""Compatibility import for the UI implementation in ui/index_actions.py."""
import sys as _sys
from ui import index_actions as _implementation
_sys.modules[__name__] = _implementation
