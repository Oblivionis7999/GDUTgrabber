#!/usr/bin/env python3
"""Build GDUTgrabber release artifacts for the current platform.

Cross-platform orchestrator used by CI (``.github/workflows/build.yml``), and
usable locally from the project virtual environment::

    uv run --extra pack python scripts/build.py

It runs PyInstaller (``packaging/gdutgrabber.spec``) and then produces the
platform's distributable files:

* Windows x64 : ``dist/GDUTgrabber-<ver>-windows-x64-portable.exe`` (single file)
                ``dist/GDUTgrabber-<ver>-windows-x64-setup.exe``   (Inno Setup)
* macOS x64/arm64: ``dist/GDUTgrabber-<ver>-macOS-<x64|arm64>.dmg``
* Linux x64   : ``dist/GDUTgrabber-<ver>-linux-x64.tar.gz``
                ``dist/GDUTgrabber-<ver>-linux-x64.deb``
                (an optional AppImage is built by scripts/build_appimage.sh)

Useful options::

    --version X.Y.Z      override the version from pyproject.toml
    --print-version      print the effective version and exit
    --skip-installer     Windows: build only the portable .exe (skip Inno Setup)
    --skip-pyinstaller   reuse an existing PyInstaller output in dist/

The script never signs binaries: Windows/macOS artifacts are unsigned (see the
packaging notes in the project's pull request description).
"""

from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path
from typing import NoReturn

APP_NAME = "GDUTgrabber"
ROOT = Path(__file__).resolve().parent.parent
PACKAGING = ROOT / "packaging"
DIST = ROOT / "dist"
BUILD = ROOT / "build"
ICON_DIR = PACKAGING / "icons"

LINUX_ICON_SIZES = [16, 24, 32, 48, 64, 128, 256, 512]

WEBVIEW2_BOOTSTRAPPER_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
WEBVIEW2_BOOTSTRAPPER_NAME = "MicrosoftEdgeWebview2Setup.exe"


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def log(message: str) -> None:
    print(f"[build] {message}", flush=True)


def fail(message: str) -> NoReturn:
    print(f"[build] ERROR: {message}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def run(cmd: list[str], *, env: dict[str, str] | None = None, cwd: Path | None = None) -> None:
    printable = " ".join(str(part) for part in cmd)
    log(f"$ {printable}")
    subprocess.run(cmd, check=True, env=env, cwd=str(cwd or ROOT))


def rmtree(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)


def read_pyproject_version() -> str:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = data["project"]["version"]
    if not isinstance(version, str) or not version:
        fail("pyproject.toml has no [project].version")
    return version


def windows_file_version(version: str) -> tuple[int, int, int, int]:
    """Turn a PEP 440 version into the 4-tuple Windows version resources require."""
    match = re.match(r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:\.(\d+))?", version)
    if not match:
        fail(f"cannot derive a numeric Windows file version from {version!r}")
    parts = [int(part) if part is not None else 0 for part in match.groups()]
    while len(parts) < 4:
        parts.append(0)
    return parts[0], parts[1], parts[2], parts[3]


def require_files(paths: list[Path], hint: str = "") -> None:
    missing = [str(path.relative_to(ROOT)) for path in paths if not path.exists()]
    if missing:
        fail("missing required input(s): " + ", ".join(missing) + (f"\n{hint}" if hint else ""))


# --------------------------------------------------------------------------- #
# preflight
# --------------------------------------------------------------------------- #
def preflight(version: str, *, skip_installer: bool) -> None:
    require_files(
        [
            ROOT / "src" / "gdutgrabber" / "__main__.py",
            ROOT / "web" / "index.html",
            PACKAGING / "launcher.py",
            PACKAGING / "gdutgrabber.spec",
            PACKAGING / "icons" / "gdutgrabber.png",
            PACKAGING / "icons" / "gdutgrabber.ico",
            PACKAGING / "icons" / "gdutgrabber.icns",
            ROOT / "LICENSE",
        ],
        hint="The application entry point / frontend must be present before packaging.",
    )

    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        fail(
            "PyInstaller is not installed in this Python environment. "
            "Run `uv sync --extra pack` (or `uv run --extra pack ...`)."
        )

    if sys.platform.startswith("linux") and sys.version_info < (3, 14):
        fail(
            "Linux packaging targets Python 3.14 with PyGObject >= 3.54 "
            f"(this environment is Python {sys.version.split()[0]})."
        )

    log(f"Building {APP_NAME} {version} on {sys.platform} ({platform.machine()}), Python {sys.version.split()[0]}")

    if sys.platform.startswith("linux"):
        if platform.machine() not in ("x86_64", "AMD64"):
            fail(f"Linux builds are only supported on x86_64, not {platform.machine()}")
        probe = (
            "import gi\n"
            "gi.require_version('Gtk', '3.0')\n"
            "try:\n"
            "    gi.require_version('WebKit2', '4.1')\n"
            "    webkit_version = '4.1'\n"
            "except ValueError:\n"
            "    gi.require_version('WebKit2', '4.0')\n"
            "    webkit_version = '4.0'\n"
            "from gi.repository import Gtk, WebKit2, Soup  # noqa: F401\n"
            "print('PyGObject', gi.__version__)\n"
            "print('Gtk', f'{Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()}')\n"
            "print('WebKit2', webkit_version, f'{WebKit2.get_major_version()}.{WebKit2.get_minor_version()}')\n"
            "# PyInstaller's GI hooks (GiModuleInfo) need the GIRepository typelib at build time.\n"
            "repo_version = None\n"
            "for _v in ('3.0', '2.0'):\n"
            "    try:\n"
            "        gi.require_version('GIRepository', _v)\n"
            "        from gi.repository import GIRepository  # noqa: F401\n"
            "        repo_version = _v\n"
            "        break\n"
            "    except ValueError:\n"
            "        pass\n"
            "print('GIRepository', repo_version or 'MISSING')\n"
            "if repo_version is None:\n"
            "    raise SystemExit('GIRepository typelib missing (install gir1.2-girepository-3.0)')\n"
        )
        result = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, cwd=str(ROOT))
        if result.stdout.strip():
            for line in result.stdout.strip().splitlines():
                log(f"  {line}")
        if result.returncode != 0:
            if result.stderr.strip():
                print(result.stderr.strip(), file=sys.stderr)
            fail(
                "PyGObject (gi) with Gtk 3.0 and WebKit2 is not importable in this environment.\n"
                "Linux builds target Ubuntu 24.04+ / Debian 13+ and need the PyGObject build\n"
                "dependencies before `uv sync --extra pack` (see .github/workflows/build.yml):\n"
                "  sudo apt-get install -y build-essential pkg-config libgirepository-2.0-dev \\\n"
                "      libglib2.0-dev libcairo2-dev libffi-dev gir1.2-gtk-3.0 \\\n"
                "      gir1.2-webkit2-4.1 gir1.2-soup-3.0 \\\n"
                "      gir1.2-girepository-3.0 gir1.2-girepository-2.0\n"
                "The gir1.2-girepository-* packages provide the GIRepository typelib that\n"
                "PyInstaller's GI hooks need at build time.\n"
                "PyGObject >= 3.54 is required on Python 3.14 (it builds against girepository-2.0,\n"
                "which Ubuntu 22.04 / Debian 12 do not provide)."
            )
    elif sys.platform == "win32":
        require_files([PACKAGING / "windows" / "gdutgrabber.iss", PACKAGING / "windows" / "version_info.txt.in"])
        if not skip_installer and not find_iscc():
            fail(
                "Inno Setup 6 (ISCC.exe) was not found. Install it (CI uses `choco install innosetup`) "
                "or pass --skip-installer to build only the portable exe."
            )
    elif sys.platform == "darwin":
        pass
    else:
        fail(f"unsupported platform: {sys.platform}")


# --------------------------------------------------------------------------- #
# Windows
# --------------------------------------------------------------------------- #
def find_iscc() -> Path | None:
    candidates: list[Path] = []
    for env_name in ("GDUTGRABBER_ISCC", "ISCC"):
        value = os.environ.get(env_name)
        if value:
            candidates.append(Path(value))
    which = shutil.which("ISCC.exe") or shutil.which("iscc")
    if which:
        candidates.append(Path(which))
    for base in (
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs",
    ):
        # CI pins Inno Setup 6.7.4; also accept a locally installed Inno Setup 7.
        for version_dir in ("Inno Setup 6", "Inno Setup 7"):
            candidates.append(base / version_dir / "ISCC.exe")
    for candidate in candidates:
        try:
            if candidate and candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def write_windows_version_file(version: str) -> Path:
    template = (PACKAGING / "windows" / "version_info.txt.in").read_text(encoding="utf-8")
    v0, v1, v2, v3 = windows_file_version(version)
    content = (
        template.replace("@VERSION@", version)
        .replace("@V0@", str(v0))
        .replace("@V1@", str(v1))
        .replace("@V2@", str(v2))
        .replace("@V3@", str(v3))
    )
    target = BUILD / "windows" / "version_info.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8", newline="\n")
    return target


def find_webview2_bootstrapper() -> Path | None:
    candidates = []
    env_value = os.environ.get("GDUTGRABBER_WEBVIEW2_BOOTSTRAPPER")
    if env_value:
        candidates.append(Path(env_value))
    candidates.append(BUILD / "windows" / WEBVIEW2_BOOTSTRAPPER_NAME)
    for candidate in candidates:
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate
    return None


def package_windows(version: str, *, skip_installer: bool) -> list[Path]:
    raw_exe = DIST / f"{APP_NAME}.exe"
    if not raw_exe.is_file():
        fail(f"PyInstaller did not produce {raw_exe}")

    portable = DIST / f"{APP_NAME}-{version}-windows-x64-portable.exe"
    shutil.copy2(raw_exe, portable)
    log(f"Portable executable: {portable.relative_to(ROOT)} ({portable.stat().st_size / 1e6:.1f} MB)")
    outputs = [portable]

    if skip_installer:
        log("--skip-installer given: not building the Inno Setup installer.")
        return outputs

    iscc = find_iscc()
    if iscc is None:
        fail("ISCC.exe not found")

    defines = [f"/DAppVersion={version}", f"/DRepoRoot={ROOT}"]
    bootstrapper = find_webview2_bootstrapper()
    if bootstrapper is not None:
        defines.append(f"/DWebView2Bootstrapper={bootstrapper}")
        log(f"Embedding WebView2 bootstrapper: {bootstrapper} ({bootstrapper.stat().st_size / 1e6:.1f} MB)")
    else:
        log(
            "WebView2 bootstrapper not found; the installer will only show a download hint "
            f"when the runtime is missing (put it at {BUILD / 'windows' / WEBVIEW2_BOOTSTRAPPER_NAME} to embed it)."
        )

    run([str(iscc), "/Qp", *defines, f"/O{DIST}", str(PACKAGING / "windows" / "gdutgrabber.iss")])

    setup = DIST / f"{APP_NAME}-{version}-windows-x64-setup.exe"
    if not setup.is_file():
        fail(f"Inno Setup did not produce {setup}")
    log(f"Installer: {setup.relative_to(ROOT)} ({setup.stat().st_size / 1e6:.1f} MB)")
    outputs.append(setup)

    # The un-suffixed single-file exe is an intermediate; keep dist/ unambiguous.
    raw_exe.unlink()
    return outputs


# --------------------------------------------------------------------------- #
# macOS
# --------------------------------------------------------------------------- #
def package_macos(version: str) -> list[Path]:
    app = DIST / f"{APP_NAME}.app"
    if not app.is_dir():
        fail(f"PyInstaller did not produce {app}")

    machine = platform.machine()
    arch = "arm64" if machine == "arm64" else "x64" if machine in ("x86_64", "AMD64") else machine
    dmg = DIST / f"{APP_NAME}-{version}-macOS-{arch}.dmg"

    staging = BUILD / "dmg"
    rmtree(staging)
    staging.mkdir(parents=True, exist_ok=True)
    # copytree keeps symlinks and permissions (signature intact).
    shutil.copytree(app, staging / f"{APP_NAME}.app", symlinks=True)
    applications = staging / "Applications"
    if not applications.exists():
        applications.symlink_to("/Applications")

    run(
        [
            "hdiutil",
            "create",
            "-volname",
            f"{APP_NAME} {version}",
            "-srcfolder",
            str(staging),
            "-ov",
            "-format",
            "UDZO",
            "-fs",
            "HFS+",
            str(dmg),
        ]
    )
    if not dmg.is_file() or dmg.stat().st_size == 0:
        fail(f"hdiutil did not produce {dmg}")
    run(["hdiutil", "verify", str(dmg)])
    log(f"Disk image: {dmg.relative_to(ROOT)} ({dmg.stat().st_size / 1e6:.1f} MB)")
    return [dmg]


# --------------------------------------------------------------------------- #
# Linux
# --------------------------------------------------------------------------- #
def verify_linux_bundle(bundle: Path) -> None:
    internal = bundle / "_internal"
    problems: list[str] = []
    if not (bundle / APP_NAME).is_file() or not os.access(bundle / APP_NAME, os.X_OK):
        problems.append(f"missing executable {bundle / APP_NAME}")
    if not (internal / "web" / "index.html").is_file():
        problems.append("missing _internal/web/index.html")
    if not list((internal / "packaging" / "icons").glob("gdutgrabber.png")):
        problems.append("missing _internal/packaging/icons/gdutgrabber.png")
    if not list(internal.glob("gi_typelibs/WebKit2-*.typelib")):
        problems.append("missing WebKit2 typelib in _internal/gi_typelibs")
    if not list(internal.glob("gi/_gi*.so")):
        problems.append("missing PyGObject extension module gi/_gi*.so")
    if not list(internal.glob("gi/_gi_cairo*.so")) and not list(internal.glob("gi/_gi*.so")):
        problems.append("missing PyGObject extension modules")
    if problems:
        fail(
            "the frozen Linux bundle is incomplete:\n  - " + "\n  - ".join(problems) + "\n"
            "Check the PyInstaller warnings above (missing GI typelibs usually mean the "
            "gir1.2-* packages were not installed at build time)."
        )
    typelibs = sorted(path.name for path in (internal / "gi_typelibs").glob("WebKit2-*.typelib"))
    log(f"Frozen bundle checks passed (typelibs: {', '.join(typelibs)})")


def build_linux_tarball(version: str, bundle: Path) -> Path:
    top = f"{APP_NAME}-{version}-linux-x64"
    target = DIST / f"{APP_NAME}-{version}-linux-x64.tar.gz"
    with tarfile.open(target, "w:gz", compresslevel=6) as tar:
        tar.add(bundle, arcname=top)
        tar.add(ROOT / "LICENSE", arcname=f"{top}/LICENSE")
        tar.add(PACKAGING / "linux" / "README.txt", arcname=f"{top}/README-linux.txt")
    log(f"Tarball: {target.relative_to(ROOT)} ({target.stat().st_size / 1e6:.1f} MB)")
    return target


def build_linux_deb(version: str, bundle: Path) -> Path:
    machine = platform.machine()
    if machine not in ("x86_64", "AMD64"):
        fail(f".deb builds are only supported for amd64, not {machine}")

    deb_root = BUILD / "deb" / "gdutgrabber"
    rmtree(deb_root)
    debian_dir = deb_root / "DEBIAN"
    opt_dir = deb_root / "opt" / "gdutgrabber"
    debian_dir.mkdir(parents=True, exist_ok=True)
    opt_dir.parent.mkdir(parents=True, exist_ok=True)

    shutil.copytree(bundle, opt_dir, symlinks=True)

    # /usr/bin/gdutgrabber -> /opt/gdutgrabber/GDUTgrabber
    bin_dir = deb_root / "usr" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    launcher = bin_dir / "gdutgrabber"
    if not launcher.exists():
        launcher.symlink_to(f"/opt/gdutgrabber/{APP_NAME}")

    # Desktop entry
    applications_dir = deb_root / "usr" / "share" / "applications"
    applications_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PACKAGING / "linux" / "gdutgrabber.desktop", applications_dir / "gdutgrabber.desktop")
    os.chmod(applications_dir / "gdutgrabber.desktop", 0o644)

    # Icons (pre-generated hicolor tree; no Pillow needed at build time)
    missing_icons = []
    for size in LINUX_ICON_SIZES:
        source = ICON_DIR / "hicolor" / f"{size}x{size}" / "apps" / "gdutgrabber.png"
        if not source.is_file():
            missing_icons.append(str(source.relative_to(ROOT)))
            continue
        target_dir = deb_root / "usr" / "share" / "icons" / "hicolor" / f"{size}x{size}" / "apps"
        target_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target_dir / "gdutgrabber.png")
        os.chmod(target_dir / "gdutgrabber.png", 0o644)
    if missing_icons:
        fail(
            "missing icon file(s): " + ", ".join(missing_icons) + "\n"
            "Run `python packaging/icons/generate_icons.py` to regenerate packaging/icons/hicolor/."
        )

    # Documentation
    doc_dir = deb_root / "usr" / "share" / "doc" / "gdutgrabber"
    doc_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PACKAGING / "linux" / "copyright", doc_dir / "copyright")
    shutil.copyfile(ROOT / "LICENSE", doc_dir / "LICENSE")
    os.chmod(doc_dir / "copyright", 0o644)
    os.chmod(doc_dir / "LICENSE", 0o644)

    # DEBIAN/control
    installed_bytes = 0
    for path in deb_root.rglob("*"):
        if path.is_file() and not path.is_symlink():
            installed_bytes += path.stat().st_size
    installed_size_kib = max(1, installed_bytes // 1024)
    control = (PACKAGING / "linux" / "control.in").read_text(encoding="utf-8")
    control = control.replace("@VERSION@", version).replace("@INSTALLED_SIZE@", str(installed_size_kib))
    control_path = debian_dir / "control"
    control_path.write_text(control, encoding="utf-8", newline="\n")
    os.chmod(control_path, 0o644)

    # Normalise permissions for maintainer scripts / directories.
    os.chmod(debian_dir, 0o755)
    os.chmod(deb_root, 0o755)
    for root_dir, dirs, files in os.walk(deb_root):
        os.chmod(root_dir, 0o755)
        for name in files:
            path = Path(root_dir) / name
            if path.is_symlink():
                continue
            current = stat.S_IMODE(path.stat().st_mode)
            path.chmod(current | 0o644)
            if name == APP_NAME and path.parent == opt_dir:
                path.chmod(0o755)

    target = DIST / f"{APP_NAME}-{version}-linux-x64.deb"
    run(["dpkg-deb", "--root-owner-group", "--build", str(deb_root), str(target)])
    if not target.is_file():
        fail(f"dpkg-deb did not produce {target}")
    log(f"Debian package: {target.relative_to(ROOT)} ({target.stat().st_size / 1e6:.1f} MB, Installed-Size {installed_size_kib} KiB)")
    return target


def package_linux(version: str) -> list[Path]:
    bundle = DIST / APP_NAME
    if not bundle.is_dir():
        fail(f"PyInstaller did not produce the bundle directory {bundle}")
    verify_linux_bundle(bundle)
    outputs = [build_linux_tarball(version, bundle), build_linux_deb(version, bundle)]
    return outputs


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build GDUTgrabber release artifacts for this platform.")
    parser.add_argument("--version", default=None, help="override the version from pyproject.toml")
    parser.add_argument("--print-version", action="store_true", help="print the effective version and exit")
    parser.add_argument("--skip-installer", action="store_true", help="Windows: skip the Inno Setup installer")
    parser.add_argument("--skip-pyinstaller", action="store_true", help="reuse the existing PyInstaller output in dist/")
    parser.add_argument("--no-clean", action="store_true", help="do not wipe dist/ and build/pyinstaller before building")
    return parser.parse_args(argv)


def effective_version(cli_version: str | None) -> str:
    return cli_version or os.environ.get("GDUTGRABBER_VERSION") or read_pyproject_version()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    version = effective_version(args.version)

    if args.print_version:
        print(version)
        return 0

    preflight(version, skip_installer=args.skip_installer)

    if not args.skip_pyinstaller:
        if not args.no_clean:
            rmtree(DIST)
            rmtree(BUILD / "pyinstaller")
        DIST.mkdir(parents=True, exist_ok=True)
        BUILD.mkdir(parents=True, exist_ok=True)

        env = dict(os.environ)
        env["GDUTGRABBER_VERSION"] = version
        if sys.platform == "win32":
            env["GDUTGRABBER_VERSION_FILE"] = str(write_windows_version_file(version))

        run(
            [
                sys.executable,
                "-m",
                "PyInstaller",
                "--noconfirm",
                "--clean",
                "--log-level=INFO",
                "--distpath",
                str(DIST),
                "--workpath",
                str(BUILD / "pyinstaller"),
                str(PACKAGING / "gdutgrabber.spec"),
            ],
            env=env,
        )

    if sys.platform == "win32":
        outputs = package_windows(version, skip_installer=args.skip_installer)
    elif sys.platform == "darwin":
        outputs = package_macos(version)
    elif sys.platform.startswith("linux"):
        outputs = package_linux(version)
    else:
        fail(f"unsupported platform: {sys.platform}")
        return 1  # unreachable

    log("Done. Release artifacts:")
    for output in outputs:
        log(f"  {output.relative_to(ROOT)}  ({output.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
