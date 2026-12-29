#!/usr/bin/env python3
"""Regenerate the GDUTgrabber icon assets.

Outputs (all committed to the repository; CI never runs this script):

* ``gdutgrabber.png``  - 1024x1024 master, used on Linux and by the window icon code
* ``gdutgrabber.ico``  - multi-size Windows icon (16..256)
* ``gdutgrabber.icns`` - multi-size macOS icon (16..1024, PNG-based chunks)
* ``hicolor/<n>x<n>/apps/gdutgrabber.png`` - ready-to-install freedesktop icon theme tree

Requires Pillow (only needed when regenerating)::

    python -m pip install pillow
    python packaging/icons/generate_icons.py
"""

from __future__ import annotations

import struct
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

HERE = Path(__file__).resolve().parent
MASTER = 1024
SS = 4  # supersampling factor for anti-aliased vector shapes

# Purple gradient palette.
COLOR_TOP = (139, 92, 246)      # violet-500
COLOR_BOTTOM = (76, 29, 149)    # violet-900
COLOR_GLOW = (196, 181, 253)    # violet-300
COLOR_CAP = (255, 255, 255)
COLOR_CAP_SHADE = (237, 233, 254)  # violet-100
COLOR_TASSEL = (251, 191, 36)   # amber-400
COLOR_TASSEL_DARK = (217, 119, 6)
COLOR_BOLT = (253, 224, 71)     # yellow-300
COLOR_BOLT_EDGE = (250, 204, 21)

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


def _rounded_mask(size: int, box: tuple[int, int, int, int], radius: int) -> Image.Image:
    big = Image.new("L", (size * SS, size * SS), 0)
    draw = ImageDraw.Draw(big)
    scaled = tuple(v * SS for v in box)
    draw.rounded_rectangle(scaled, radius=radius * SS, fill=255)
    return big.resize((size, size), Image.Resampling.LANCZOS)


def _background(size: int) -> Image.Image:
    """Vertical purple gradient with a soft highlight in the upper-left corner."""
    top = Image.new("RGB", (size, size), COLOR_TOP)
    bottom = Image.new("RGB", (size, size), COLOR_BOTTOM)
    ramp = Image.linear_gradient("L").resize((size, size), Image.Resampling.BICUBIC)
    # linear_gradient is black at the top and white at the bottom; bias it so the
    # lighter half dominates and the bottom stays rich.
    ramp = ramp.point(lambda v: max(0, min(255, int((v - 30) * 1.25))))
    base = Image.composite(bottom, top, ramp)

    glow = Image.radial_gradient("L").resize((size, size), Image.Resampling.BICUBIC)
    glow = ImageOps.invert(glow)  # bright in the centre, dark at the edges
    glow = glow.point(lambda v: int(v * 0.32))
    base = Image.composite(Image.new("RGB", (size, size), COLOR_GLOW), base, glow)
    return base


def _s(v: float) -> int:
    return int(round(v * SS))


def _foreground(size: int) -> Image.Image:
    """Graduation cap + lightning bolt, drawn supersampled and downscaled."""
    big = Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 0))
    draw = ImageDraw.Draw(big)

    # --- Soft drop shadow under the cap/bolt ---------------------------------
    shadow = Image.new("RGBA", big.size, (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow)
    sdraw.polygon([(_s(512), _s(236)), (_s(160), _s(400)), (_s(512), _s(570)), (_s(864), _s(400))],
                  fill=(30, 10, 70, 70))
    sdraw.rounded_rectangle([_s(344), _s(430), _s(680), _s(668)], radius=_s(86), fill=(30, 10, 70, 70))
    shadow = shadow.filter(ImageFilter.GaussianBlur(_s(18)))
    big = Image.alpha_composite(big, shadow)
    draw = ImageDraw.Draw(big)

    # --- Cap body (below the board) ------------------------------------------
    draw.rounded_rectangle([_s(336), _s(430), _s(688), _s(668)], radius=_s(90), fill=COLOR_CAP_SHADE)
    # subtle lower band
    draw.rounded_rectangle([_s(336), _s(600), _s(688), _s(668)], radius=_s(90), fill=(221, 214, 254, 255))
    draw.rectangle([_s(336), _s(600), _s(688), _s(614)], fill=(221, 214, 254, 255))

    # --- Mortarboard top (diamond) -------------------------------------------
    diamond = [(_s(512), _s(196)), (_s(148), _s(372)), (_s(512), _s(548)), (_s(876), _s(372))]
    draw.polygon(diamond, fill=COLOR_CAP)
    # thin underside edge to give the board some depth
    draw.line([(_s(148), _s(384)), (_s(512), _s(560)), (_s(876), _s(384))],
              fill=(196, 181, 253, 255), width=_s(14), joint="curve")

    # --- Tassel ---------------------------------------------------------------
    draw.line([(_s(876), _s(372)), (_s(898), _s(560))], fill=COLOR_TASSEL, width=_s(24))
    draw.ellipse([_s(898 - 42), _s(596 - 42), _s(898 + 42), _s(596 + 42)], fill=COLOR_TASSEL)
    draw.ellipse([_s(898 - 42), _s(596 - 42), _s(898 + 42), _s(596 + 42)],
                 outline=COLOR_TASSEL_DARK, width=_s(8))
    # button on the board
    draw.ellipse([_s(512 - 26), _s(372 - 26), _s(512 + 26), _s(372 + 26)], fill=COLOR_TASSEL)
    draw.ellipse([_s(512 - 26), _s(372 - 26), _s(512 + 26), _s(372 + 26)],
                 outline=COLOR_TASSEL_DARK, width=_s(7))

    # --- Lightning bolt (foreground) -----------------------------------------
    bolt = [
        (_s(596), _s(392)),
        (_s(356), _s(672)),
        (_s(482), _s(672)),
        (_s(414), _s(862)),
        (_s(692), _s(566)),
        (_s(560), _s(566)),
        (_s(664), _s(392)),
    ]
    draw.polygon(bolt, fill=COLOR_BOLT, outline=COLOR_BOLT_EDGE, width=_s(10))

    return big.resize((size, size), Image.Resampling.LANCZOS)


def render_master(size: int = MASTER) -> Image.Image:
    mask = _rounded_mask(size, (48, 48, 976, 976), radius=228)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.paste(_background(size), (0, 0), mask)

    # thin inner highlight along the top edge of the squircle
    ring = Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 0))
    rdraw = ImageDraw.Draw(ring)
    rdraw.rounded_rectangle([_s(48) + _s(10), _s(48) + _s(10), _s(976) - _s(10), _s(976) - _s(10)],
                            radius=_s(218), outline=(255, 255, 255, 46), width=_s(8))
    canvas = Image.alpha_composite(canvas, ring.resize((size, size), Image.Resampling.LANCZOS))
    canvas = Image.alpha_composite(canvas, _foreground(size))
    return canvas


def write_icns(master: Image.Image, path: Path) -> None:
    """Write a PNG-based ICNS container by hand (no macOS tooling required)."""
    chunks = []
    for kind, px in ICNS_CHUNKS:
        from io import BytesIO

        buf = BytesIO()
        master.resize((px, px), Image.Resampling.LANCZOS).save(buf, format="PNG", optimize=True)
        data = buf.getvalue()
        chunks.append(kind + struct.pack(">I", len(data) + 8) + data)
    body = b"".join(chunks)
    path.write_bytes(b"icns" + struct.pack(">I", len(body) + 8) + body)


def main() -> int:
    master = render_master(MASTER)

    master.save(HERE / "gdutgrabber.png", format="PNG", optimize=True)

    ico_sizes = [(s, s) for s in ICO_SIZES]
    master.save(HERE / "gdutgrabber.ico", format="ICO", sizes=ico_sizes)

    write_icns(master, HERE / "gdutgrabber.icns")

    for size in HICOLOR_SIZES:
        out_dir = HERE / "hicolor" / f"{size}x{size}" / "apps"
        out_dir.mkdir(parents=True, exist_ok=True)
        master.resize((size, size), Image.Resampling.LANCZOS).save(
            out_dir / "gdutgrabber.png", format="PNG", optimize=True
        )

    print("Wrote gdutgrabber.png, gdutgrabber.ico, gdutgrabber.icns and hicolor/ tree to", HERE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
