# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for GDUTgrabber (Windows / macOS / Linux).

Run through ``scripts/build.py`` (it sets the environment variables and the
dist/work paths). Invoked directly as::

    python -m PyInstaller packaging/gdutgrabber.spec --noconfirm --clean

Result per platform:

* Windows - ``dist/GDUTgrabber.exe``            single-file, windowed (onefile)
* Linux   - ``dist/GDUTgrabber/``               one-folder bundle (GDUTgrabber + _internal/)
* macOS   - ``dist/GDUTgrabber.app``            ``.app`` bundle (one-folder inside)

Environment variables honoured:

* ``GDUTGRABBER_VERSION``       overrides the version read from pyproject.toml
* ``GDUTGRABBER_VERSION_FILE``  path to the generated Windows ``VSVersionInfo`` file
"""

import os
import sys
import tomllib
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, copy_metadata

SPEC_DIR = Path(SPECPATH).resolve()
ROOT = SPEC_DIR.parent
APP_NAME = "GDUTgrabber"
ICON_DIR = SPEC_DIR / "icons"

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")

if not (IS_WIN or IS_MAC or IS_LINUX):
    raise SystemExit(f"gdutgrabber.spec: unsupported build platform: {sys.platform}")

VERSION = os.environ.get("GDUTGRABBER_VERSION") or tomllib.loads(
    (ROOT / "pyproject.toml").read_text(encoding="utf-8")
)["project"]["version"]

print(
    f"[gdutgrabber.spec] GDUTgrabber {VERSION} on {sys.platform} "
    f"(python {sys.version.split()[0]}, frozen={getattr(sys, 'frozen', False)})",
    flush=True,
)

# --- sanity checks: fail early with a readable message -----------------------
REQUIRED_FILES = [
    ROOT / "src" / "gdutgrabber" / "__init__.py",
    ROOT / "web" / "index.html",
    ICON_DIR / "gdutgrabber.png",
    ICON_DIR / "gdutgrabber.ico",
    ICON_DIR / "gdutgrabber.icns",
]
for _required in REQUIRED_FILES:
    if not _required.is_file():
        raise SystemExit(f"gdutgrabber.spec: required file is missing: {_required}")


# --- data files ---------------------------------------------------------------
datas = [
    # The frontend. App code resolves it through gdutgrabber.paths.resource_path("web").
    (str(ROOT / "web"), "web"),
    # AGPL-3.0 requires shipping the licence with the binary.
    (str(ROOT / "LICENSE"), "."),
]

# gdutgrabber.app looks for its window icon at resource_path("packaging/icons/gdutgrabber.{ico,png}"),
# so keep the icons at the same relative location inside the bundle.
for _icon_name in ("gdutgrabber.ico", "gdutgrabber.png", "gdutgrabber.icns"):
    datas.append((str(ICON_DIR / _icon_name), "packaging/icons"))

# Distribution metadata: lets importlib.metadata / importlib_resources work in the
# frozen app (the app's version string, pywebview's version lookup, and PyGObject
# which some code paths query via importlib.metadata).
for _dist in ("gdutgrabber", "pywebview", "pygobject"):
    try:
        datas += copy_metadata(_dist)
    except Exception as _exc:  # package not installed as a distribution (or absent on this OS)
        print(f"[gdutgrabber.spec] metadata for {_dist!r} not collected: {_exc}", flush=True)

binaries = []
hiddenimports = []


# --- per-platform hidden imports / binary collection ---------------------------
excludes = [
    "tkinter",
    "pytest",
    "_pytest",
    "PyQt5",
    "PyQt6",
    "PySide2",
    "PySide6",
    "qtpy",
    "cefpython3",
    # pywebview picks its backend at runtime; only the one for this OS is needed.
    "webview.platforms.qt",
    "webview.platforms.cef",
    "webview.platforms.android",
    "webview.platforms.mshtml",
]

if IS_WIN:
    # EdgeChromium/WebView2 through pythonnet (WinForms).
    hiddenimports += [
        "webview",
        "webview.platforms.winforms",
        "webview.platforms.edgechromium",
        "webview.platforms.win32",
        "clr",
        "clr_loader",
        "pythonnet",
    ]
    excludes += ["gi", "cairo"]
    version_file = os.environ.get("GDUTGRABBER_VERSION_FILE") or ""
    version_file = version_file if version_file and os.path.isfile(version_file) else None

elif IS_MAC:
    # Cocoa backend (WKWebView) through PyObjC.
    hiddenimports += [
        "webview",
        "webview.platforms.cocoa",
        "objc",
        "PyObjCTools",
        "PyObjCTools.AppHelper",
        "AppKit",
        "Foundation",
        "WebKit",
        "Quartz",
        "Security",
        "UniformTypeIdentifiers",
        "CoreFoundation",
        "Cocoa",
    ]
    excludes += ["gi", "cairo"]
    # There are no PyInstaller hooks for PyObjC. Explicitly collect every
    # extension module / data file of the frameworks pywebview uses; static
    # analysis alone has been observed to miss them in frozen macOS builds.
    for _pyobjc_pkg in (
        "objc",
        "PyObjCTools",
        "AppKit",
        "Foundation",
        "WebKit",
        "Quartz",
        "Security",
        "UniformTypeIdentifiers",
        "CoreFoundation",
        "Cocoa",
    ):
        try:
            _datas, _binaries, _hidden = collect_all(_pyobjc_pkg)
        except Exception as _exc:
            print(f"[gdutgrabber.spec] PyObjC package {_pyobjc_pkg!r} not collected: {_exc}", flush=True)
            continue
        datas += _datas
        binaries += _binaries
        hiddenimports += _hidden

else:
    # GTK 3 + WebKit2 through PyGObject. gi.*/cairo are compiled extensions in the
    # build environment; PyInstaller's stock GI hooks (plus packaging/hooks for
    # WebKit2/JavaScriptCore) collect the typelibs and shared libraries.
    hiddenimports += [
        "webview",
        "webview.platforms.gtk",
        "gi",
        "gi.repository",
        "gi.repository.Gtk",
        "gi.repository.Gdk",
        "gi.repository.Gio",
        "gi.repository.GLib",
        "gi.repository.GObject",
        "gi.repository.WebKit2",
        "gi.repository.JavaScriptCore",
        "gi.repository.Soup",
        "gi.repository.Pango",
        "gi.repository.PangoCairo",
        "gi.repository.GdkPixbuf",
        "gi.repository.Atk",
        "cairo",
    ]


a = Analysis(
    [str(SPEC_DIR / "launcher.py")],
    pathex=[str(ROOT / "src"), str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[str(SPEC_DIR / "hooks")],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

if IS_LINUX:
    # Keep the GTK / GLib / WebKitGTK shared libraries out of the bundle on Linux.
    #
    # PyInstaller's stock GI hooks bundle libgtk-3, libglib, libsoup, ... from the
    # *build* machine. WebKitGTK, however, runs helper processes from the *target*
    # system's installation; those helpers inherit our LD_LIBRARY_PATH and would
    # then load older build-machine libraries than they were compiled against
    # (e.g. when the .deb built on Ubuntu 24.04 is installed on Debian 13, whose
    # GTK/GLib are newer than the build container's). Using the system's own
    # consistent GTK/GLib stack avoids that class of crash. The Python `gi`
    # binding, the `.typelib` files, and everything else remain bundled; the .deb
    # declares the required system packages in Depends
    # (packaging/linux/control.in). Supported baseline: Ubuntu 24.04+ / Debian 13+.
    _SYSTEM_LIB_PREFIXES = (
        "libgtk-3",
        "libgdk-3",
        "libatk-1.0",
        "libatk-bridge-2.0",
        "libcairo",
        "libpango",
        "libgdk_pixbuf",
        "libgobject-2.0",
        "libglib-2.0",
        "libgio-2.0",
        "libgmodule-2.0",
        "libgirepository-1.0",
        "libgirepository-2.0",
        "libffi",
        "libsoup-3.0",
        "libjson-glib",
        "libharfbuzz",
        "libwebkit2gtk",
        "libjavascriptcoregtk",
    )

    def _is_system_lib(entry):
        name = os.path.basename(entry[0])
        return name.startswith(_SYSTEM_LIB_PREFIXES)

    _before = len(a.binaries)
    a.binaries = [entry for entry in a.binaries if not _is_system_lib(entry)]
    print(
        f"[gdutgrabber.spec] Linux: leaving {_before - len(a.binaries)} system "
        f"GTK/GLib/WebKit shared libraries to the distribution "
        f"({len(a.binaries)} bundled binaries remain).",
        flush=True,
    )

pyz = PYZ(a.pure)

if IS_WIN:
    # Single-file, windowed executable: dist/GDUTgrabber.exe
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name=APP_NAME,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=str(ICON_DIR / "gdutgrabber.ico"),
        version=version_file,
    )

elif IS_LINUX:
    # One-folder, windowed: dist/GDUTgrabber/GDUTgrabber + dist/GDUTgrabber/_internal/
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name=APP_NAME,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=str(ICON_DIR / "gdutgrabber.png"),
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name=APP_NAME,
    )

else:
    # macOS: one-folder inside a .app bundle: dist/GDUTgrabber.app
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name=APP_NAME,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=str(ICON_DIR / "gdutgrabber.icns"),
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name=APP_NAME,
    )
    app = BUNDLE(
        coll,
        name=f"{APP_NAME}.app",
        icon=str(ICON_DIR / "gdutgrabber.icns"),
        bundle_identifier="io.github.oblivionis7999.gdutgrabber",
        version=VERSION,
        info_plist={
            "CFBundleDisplayName": APP_NAME,
            "CFBundleName": APP_NAME,
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
            "LSApplicationCategoryType": "public.app-category.education",
            "NSRequiresAquaSystemAppearance": False,
            "NSHumanReadableCopyright": (
                "Copyright (C) GDUTgrabber contributors. "
                "Based on GDUTCourseGrabber by GDUTMeow. Licensed under AGPL-3.0-only."
            ),
        },
    )
