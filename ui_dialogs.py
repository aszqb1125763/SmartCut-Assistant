"""Compatibility import for the UI implementation in ui/dialogs.py."""
import sys as _sys
from ui import dialogs as _implementation
_sys.modules[__name__] = _implementation
