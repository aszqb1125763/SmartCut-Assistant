"""Compatibility import for the UI implementation in ui/settings.py."""
import sys as _sys
from ui import settings as _implementation
_sys.modules[__name__] = _implementation
