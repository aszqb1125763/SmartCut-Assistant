"""Compatibility import for the UI implementation in ui/main.py."""
import sys as _sys
from ui import main as _implementation
_sys.modules[__name__] = _implementation

if __name__ == "__main__":
    from app_main import main
    raise SystemExit(main())
