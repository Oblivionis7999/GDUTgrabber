#!/usr/bin/env python3
"""Generate the GDUTgrabber icon set (Apple-style redesign) and the web logo.

Design
------
A flat Action Blue (#0066cc) continuous-corner squircle (superellipse n=5) with a
single pure-white glyph: a bold mortarboard + skullcap, with a lightning bolt
knocked out of the silhouette as negative space. No gradients, no shadows, no
second accent colour - the icon reads at 16 px and follows the same "one blue,
lots of whitespace" language as the rest of the product.

Outputs (all committed; CI never runs this script):

* ``gdutgrabber.png``     1024x1024 master (Linux / window icon)
* ``gdutgrabber.ico``     multi-size Windows icon (16..256)
* ``gdutgrabber.icns``    multi-size macOS icon (16..1024, PNG-based chunks)
* ``hicolor/<n>x<n>/apps/gdutgrabber.png``  freedesktop icon theme tree (16..512)
* ``../../web/assets/logo.svg``   the same mark as vector (header logo + favicon)
* ``../../web/assets/icon.png``   the same master PNG (preferred by app.py)
* ``../../web/assets/icon.ico``   the same multi-size ICO (preferred by app.py)

Everything is drawn at 4x supersampling and downscaled with Lanczos.

Requires Pillow (only needed when regenerating)::

    python -m pip install pillow
    python packaging/icons/generate_icons.py
"""

from __future__ import annotations

import math
import struct
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
WEB_ASSETS = HERE.parents[1] / "web" / "assets"

MASTER = 1024
SS = 4                      # supersampling factor for anti-aliased vector shapes
BIG = MASTER * SS

# Apple design tokens: one Action Blue, one paper white.
BLUE = (0, 102, 204, 255)   # #0066cc
WHITE = (255, 255, 255, 255)

# Flat continuous-corner square: a superellipse |x/a|^n + |y/a|^n = 1.
EXPONENT = 5.0
INSET = 96                  # transparent margin around the 832 px tile (macOS-like proportions)

ICO_SIZES = [16, 24, 32, 48, 64, 128, 256]
HICOLOR_SIZES = [16, 24, 32, 48, 64, 128, 256, 512]
# ICNS chunk type -> pixel size (PNG-based chunks; see Apple's Icon Image Format).
ICNS_CHUNKS = [
    (b"icp4", 16),
    (b"icp5", 32),
    (b"icp6", 64),
    (b"ic07", 128),
    (b"ic08", 256),
    (b"ic09", 512),
    (b"ic10", 1024),
    (b"ic11", 32),   # 16x16@2x
    (b"ic12", 64),   # 32x32@2x
    (b"ic13", 256),  # 128x128@2x
    (b"ic14", 512),  # 256x256@2x
]

# --- glyph geometry (master coordinates, 1024x1024) --------------------------
# Mortarboard board (wide diamond) and skullcap (rounded bowl), both pure white.
BOARD = [(512, 160), (820, 314), (512, 468), (204, 314)]
BOWL_BOX = (334, 342, 690, 632)     # x0, y0, x1, y1
BOWL_RADIUS = 116
GLYPH_CORNER_ROUNDING = 8           # px, subtle continuous corners on the white silhouette

# Classic 7-point bolt in a 100x150 box (x 10..92, y 0..150). It is cut out of the
# white silhouette (negative space), so the glyph stays a single white shape.
BOLT = [(62, 0), (10, 80), (42, 80), (30, 150), (92, 62), (56, 62), (76, 0)]
BOLT_SCALE = 2.32
BOLT_TOP = 276
BOLT_CX_SHIFT = -2
BOLT_CORNER_ROUNDING = 5


def _s(v: float) -> float:
    return v * SS


def _squircle_points(cx: float, cy: float, a: float, n: float, steps: int = 1440):
    """Parametric superellipse: continuous-curvature squircle, not a plain rounded rect."""
    pts = []
    for i in range(steps):
        t = 2 * math.pi * i / steps
        c, s = math.cos(t), math.sin(t)
        x = a * (abs(c) ** (2.0 / n)) * (1 if c >= 0 else -1)
        y = a * (abs(s) ** (2.0 / n)) * (1 if s >= 0 else -1)
        pts.append((cx + x, cy + y))
    return pts


def _bolt_points(scale: float, top: float, cx_shift: float):
    return [(512 + cx_shift + (px - 51) * scale, top + py * scale) for px, py in BOLT]


def _mask(draw_fn) -> Image.Image:
    m = Image.new("L", (BIG, BIG), 0)
    draw_fn(ImageDraw.Draw(m))
    return m


def _soft_round(mask: Image.Image, radius: float) -> Image.Image:
    """Round the corners of a hard mask (radius in master px) via blur + threshold.

    A gaussian blur followed by a 50% threshold moves every edge by a fixed
    amount and turns convex corners into small arcs; downsampling afterwards
    gives clean anti-aliased edges.
    """
    if radius <= 0:
        return mask
    blurred = mask.filter(ImageFilter.GaussianBlur(radius * SS))
    return blurred.point(lambda v: 255 if v >= 128 else 0)


def _blue_tile() -> Image.Image:
    tile = Image.new("RGBA", (BIG, BIG), (0, 0, 0, 0))
    blue = Image.new("RGBA", (BIG, BIG), BLUE)
    mask = _mask(
        lambda d: d.polygon(
            [(_s(x), _s(y)) for x, y in _squircle_points(MASTER / 2, MASTER / 2, MASTER / 2 - INSET, EXPONENT)],
            fill=255,
        )
    )
    tile.paste(blue, (0, 0), mask)
    return tile


def render_master() -> Image.Image:
    """Render the 1024x1024 RGBA master icon."""
    tile = _blue_tile()

    # White silhouette: board + bowl union, with subtle continuous corners.
    board = _soft_round(
        _mask(lambda d: d.polygon([(_s(x), _s(y)) for x, y in BOARD], fill=255)),
        GLYPH_CORNER_ROUNDING,
    )
    x0, y0, x1, y1 = BOWL_BOX
    bowl = _mask(
        lambda d: d.rounded_rectangle([_s(x0), _s(y0), _s(x1), _s(y1)], radius=_s(BOWL_RADIUS), fill=255)
    )
    glyph = _soft_round(ImageChops.lighter(board, bowl), GLYPH_CORNER_ROUNDING)

    # Knock the bolt out of the white silhouette (Action Blue shows through).
    cut = _soft_round(
        _mask(lambda d: d.polygon([(_s(x), _s(y)) for x, y in _bolt_points(BOLT_SCALE, BOLT_TOP, BOLT_CX_SHIFT)], fill=255)),
        BOLT_CORNER_ROUNDING,
    )
    white_alpha = ImageChops.multiply(glyph, ImageChops.invert(cut))

    white = Image.new("RGBA", (BIG, BIG), (255, 255, 255, 0))
    white.putalpha(white_alpha)
    master_big = Image.alpha_composite(tile, white)
    return master_big.resize((MASTER, MASTER), Image.Resampling.LANCZOS)


def downsample(master: Image.Image, size: int) -> Image.Image:
    if size == master.width:
        return master.copy()
    return master.resize((size, size), Image.Resampling.LANCZOS)


def write_ico(master: Image.Image, path: Path) -> None:
    """Multi-size ICO (16..256) written by Pillow from the master artwork."""
    master.save(path, format="ICO", sizes=[(s, s) for s in ICO_SIZES])


def write_icns(master: Image.Image, path: Path) -> None:
    """Write a PNG-based ICNS container by hand (no macOS tooling required)."""
    chunks = []
    for kind, px in ICNS_CHUNKS:
        buf = BytesIO()
        downsample(master, px).save(buf, format="PNG", optimize=True)
        data = buf.getvalue()
        chunks.append(kind + struct.pack(">I", len(data) + 8) + data)
    body = b"".join(chunks)
    path.write_bytes(b"icns" + struct.pack(">I", len(body) + 8) + body)


def _fmt(v: float) -> str:
    """Compact number formatting for SVG output."""
    text = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _rounded_polygon_path(points, radius: float, k: float) -> str:
    """SVG path for a polygon with softly rounded convex corners (quadratic Beziers)."""
    pts = [(x * k, y * k) for x, y in points]
    n = len(pts)
    cmds = []
    for i in range(n):
        prev, cur, nxt = pts[(i - 1) % n], pts[i], pts[(i + 1) % n]
        v1 = (prev[0] - cur[0], prev[1] - cur[1])
        v2 = (nxt[0] - cur[0], nxt[1] - cur[1])
        l1, l2 = math.hypot(*v1), math.hypot(*v2)
        r = min(radius, l1 / 2, l2 / 2)
        p1 = (cur[0] + v1[0] / l1 * r, cur[1] + v1[1] / l1 * r)
        p2 = (cur[0] + v2[0] / l2 * r, cur[1] + v2[1] / l2 * r)
        cmds.append(f"{'M' if i == 0 else 'L'} {_fmt(p1[0])},{_fmt(p1[1])}")
        cmds.append(f"Q {_fmt(cur[0])},{_fmt(cur[1])} {_fmt(p2[0])},{_fmt(p2[1])}")
    return " ".join(cmds) + " Z"


def render_logo_svg() -> str:
    """The same mark as a small vector SVG (64x64 viewBox), for the web header and favicon.

    The squircle is emitted as a high-resolution superellipse outline; the white
    cap silhouette is a board polygon + rounded bowl, with the bolt knocked out
    through an SVG mask (browsers and WebView engines all support masks).
    """
    k = 64.0 / MASTER
    a = MASTER / 2 - INSET
    # 160 points keeps the file small while staying perfectly smooth at 16-56 px.
    # _squircle_points already returns coordinates in the 64x64 viewBox space.
    squircle = " ".join(f"{_fmt(x)},{_fmt(y)}" for x, y in _squircle_points(32, 32, a * k, EXPONENT, steps=160))
    board = _rounded_polygon_path(BOARD, GLYPH_CORNER_ROUNDING * k, k)
    x0, y0, x1, y1 = BOWL_BOX
    bolt = " ".join(f"{_fmt(x * k)},{_fmt(y * k)}" for x, y in _bolt_points(BOLT_SCALE, BOLT_TOP, BOLT_CX_SHIFT))

    return "\n".join(
        [
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64" role="img" aria-label="GDUTgrabber 标志">',
            "  <title>GDUTgrabber</title>",
            "  <defs>",
            '    <mask id="bolt-cut" maskUnits="userSpaceOnUse" x="0" y="0" width="64" height="64">',
            '      <rect width="64" height="64" fill="#ffffff"/>',
            f'      <path d="M {bolt} Z" fill="#000000"/>',
            "    </mask>",
            "  </defs>",
            f'  <path d="M {squircle} Z" fill="#0066cc"/>',
            '  <g fill="#ffffff" mask="url(#bolt-cut)">',
            f'    <path d="{board}"/>',
            f'    <rect x="{_fmt(x0 * k)}" y="{_fmt(y0 * k)}" width="{_fmt((x1 - x0) * k)}" height="{_fmt((y1 - y0) * k)}" rx="{_fmt(BOWL_RADIUS * k)}"/>',
            "  </g>",
            "</svg>",
            "",
        ]
    )


def main() -> int:
    master = render_master()

    # --- packaging/icons ---------------------------------------------------------
    master.save(HERE / "gdutgrabber.png", format="PNG", optimize=True)
    write_ico(master, HERE / "gdutgrabber.ico")
    write_icns(master, HERE / "gdutgrabber.icns")

    for size in HICOLOR_SIZES:
        out_dir = HERE / "hicolor" / f"{size}x{size}" / "apps"
        out_dir.mkdir(parents=True, exist_ok=True)
        downsample(master, size).save(out_dir / "gdutgrabber.png", format="PNG", optimize=True)

    # --- web/assets (app.py prefers icon.ico / icon.png here) ---------------------
    if WEB_ASSETS.is_dir():
        (WEB_ASSETS / "logo.svg").write_text(render_logo_svg(), encoding="utf-8", newline="\n")
        master.save(WEB_ASSETS / "icon.png", format="PNG", optimize=True)
        write_ico(master, WEB_ASSETS / "icon.ico")
    else:
        print(f"WARNING: {WEB_ASSETS} not found; skipped web logo/icon assets.")

    print("Regenerated GDUTgrabber icon assets (Apple-style redesign):")
    print(f"  {HERE / 'gdutgrabber.png'} (1024), gdutgrabber.ico ({', '.join(map(str, ICO_SIZES))}), gdutgrabber.icns")
    print(f"  {HERE / 'hicolor'} ({', '.join(f'{s}x{s}' for s in HICOLOR_SIZES)})")
    print(f"  {WEB_ASSETS / 'logo.svg'}, icon.png, icon.ico")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
