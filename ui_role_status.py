"""Compatibility import for the UI implementation in ui/role_status.py."""
import sys as _sys
from ui import role_status as _implementation
_sys.modules[__name__] = _implementation
