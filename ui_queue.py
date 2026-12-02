"""Compatibility import for the UI implementation in ui/queue.py."""
import sys as _sys
from ui import queue as _implementation
_sys.modules[__name__] = _implementation
