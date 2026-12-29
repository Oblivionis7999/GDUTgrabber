"""PyInstaller hook for the WebKit2 GI namespace (used by pywebview's GTK backend).

PyInstaller ships hooks for Gtk, Gdk, Soup and friends, but not for WebKit2 (nor
JavaScriptCore). Without this hook the ``WebKit2-4.x.typelib`` file is missing
from the frozen app and pywebview fails with "Namespace WebKit2 not available".

Only the typelib is bundled: libwebkit2gtk/libjavascriptcoregtk stay system
libraries, because WebKitGTK spawns helper processes from its installed
location. The Debian package in ``packaging/linux`` declares the matching
runtime dependencies.
"""

import os

from PyInstaller.utils.hooks.gi import GiModuleInfo

# pywebview's GTK backend prefers WebKit2 4.1 and falls back to 4.0.
_WEBKIT_VERSIONS = ("4.1", "4.0")

# Shared libraries that must NOT be copied into the bundle.
_SYSTEM_LIB_PREFIXES = ("libwebkit2gtk", "libjavascriptcoregtk")

_available_version = None
_module_info = None
for _version in _WEBKIT_VERSIONS:
    _info = GiModuleInfo("WebKit2", _version)
    if _info.available:
        _available_version = _version
        _module_info = _info
        break

if _module_info is None:
    print(
        "[gdutgrabber.spec] WARNING: WebKit2 GI typelib not found. "
        "Install gir1.2-webkit2-4.1 (Ubuntu/Debian) before building.",
        flush=True,
    )
    binaries, datas, hiddenimports = [], [], []
else:
    print(
        f"[gdutgrabber.spec] Using WebKit2 GI {_available_version}: {_module_info.typelib}",
        flush=True,
    )
    _binaries, datas, hiddenimports = _module_info.collect_typelib_data()
    binaries = [
        (src, dst)
        for src, dst in _binaries
        if not os.path.basename(src).startswith(_SYSTEM_LIB_PREFIXES)
    ]
