"""Stable entry point for PyInstaller builds.

The frozen executables import this module instead of pointing PyInstaller at
``gdutgrabber/__main__.py`` directly, so the packaging setup does not depend on
how the application's command line entry point is structured internally.
"""

from __future__ import annotations

from gdutgrabber.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
