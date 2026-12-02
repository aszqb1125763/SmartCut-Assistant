"""Compatibility import for the UI implementation in ui/cards.py."""
import sys as _sys
from ui import cards as _implementation
_sys.modules[__name__] = _implementation
