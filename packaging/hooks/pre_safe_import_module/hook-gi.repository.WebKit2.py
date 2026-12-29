"""Register ``gi.repository.WebKit2`` as a runtime (in-memory) module.

PyGObject builds ``gi.repository.<Namespace>`` modules dynamically from the
``.typelib`` database. PyInstaller only runs the matching hook when the module
node exists in the import graph, so the module must first be marked as a
runtime module (the stock PyInstaller hooks do the same for Gtk, Soup, ...).
WebKit2 has no stock hook, hence this file.
"""


def pre_safe_import_module(api):
    api.add_runtime_module(api.module_name)
