"""Compatibility import for the UI implementation in ui/autoedit_dialog.py."""
import sys as _sys
from ui import autoedit_dialog as _implementation
_sys.modules[__name__] = _implementation

if __name__ == "__main__":
    from app_main import main
    raise SystemExit(main())
