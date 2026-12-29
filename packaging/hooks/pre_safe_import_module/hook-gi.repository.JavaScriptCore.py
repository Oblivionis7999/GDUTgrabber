"""Register ``gi.repository.JavaScriptCore`` as a runtime (in-memory) module.

See ``hook-gi.repository.WebKit2.py`` for the rationale; WebKit2's typelib
depends on JavaScriptCore, and neither namespace has a stock PyInstaller hook.
"""


def pre_safe_import_module(api):
    api.add_runtime_module(api.module_name)
