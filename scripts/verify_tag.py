#!/usr/bin/env python3
"""Verify that a pushed git tag matches the project version.

Release artifacts are named after ``[project].version`` in pyproject.toml, so a
tag such as ``v4.0.0`` must equal ``v`` + that version. Failing early avoids
publishing a release whose assets carry a different version than the tag.

Usage::

    python3 scripts/verify_tag.py v4.0.0
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def project_version() -> str:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return data["project"]["version"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag", help="git tag name, e.g. v4.0.0")
    args = parser.parse_args(argv)

    version = project_version()
    expected = f"v{version}"
    if args.tag != expected:
        print(
            f"::error::Tag {args.tag!r} does not match the project version. "
            f"Expected {expected!r} (pyproject.toml [project].version = {version!r}). "
            "Bump the version and re-tag, or push the correctly named tag.",
            file=sys.stderr,
        )
        return 1
    print(f"Tag {args.tag!r} matches pyproject.toml version {version!r}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
