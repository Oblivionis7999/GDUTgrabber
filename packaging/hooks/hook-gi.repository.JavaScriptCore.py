"""PyInstaller hook for the JavaScriptCore GI namespace (WebKit2's JS engine).

Same situation as WebKit2: no stock hook exists. Only the typelib is bundled;
``libjavascriptcoregtk`` is a system library (shipped as a dependency of
libwebkit2gtk).
"""

import os

from PyInstaller.utils.hooks.gi import GiModuleInfo

_JS_VERSIONS = ("4.1", "4.0")
_SYSTEM_LIB_PREFIXES = ("libjavascriptcoregtk",)

_module_info = None
for _version in _JS_VERSIONS:
    _info = GiModuleInfo("JavaScriptCore", _version)
    if _info.available:
        _module_info = _info
        break

if _module_info is None:
    print(
        "[gdutgrabber.spec] WARNING: JavaScriptCore GI typelib not found "
        "(normally pulled in by gir1.2-webkit2-4.1).",
        flush=True,
    )
    binaries, datas, hiddenimports = [], [], []
else:
    _binaries, datas, hiddenimports = _module_info.collect_typelib_data()
    binaries = [
        (src, dst)
        for src, dst in _binaries
        if not os.path.basename(src).startswith(_SYSTEM_LIB_PREFIXES)
    ]
