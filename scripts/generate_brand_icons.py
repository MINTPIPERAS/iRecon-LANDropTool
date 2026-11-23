#!/usr/bin/env python
"""Generate the XMU-branded iRecon icon set from vector sources.

The XMU seal is extracted from ``logo/xmulogo/xmu-logo.pdf`` as pure SVG
paths (MuPDF renders the text as outlines), then composed with a white disc
and the original iRecon download badge in the bottom-right corner.

The composed SVG is the single source of truth.  Every native icon size is
rendered directly from the vector at that size (4x supersampled, then
downsampled) instead of shrinking one large bitmap, which is what keeps the
16-32px title bar / taskbar / tray icons sharp.

Run from the repository root::

    python -I scripts/generate_brand_icons.py

Outputs:
    src-tauri/icons/app-icon.svg           1024px master (38% badge)
    src-tauri/icons/app-icon-tiny.svg      16-20px variant (boldest badge)
    src-tauri/icons/app-icon-small.svg     24-32px variant (larger badge)
    src-tauri/icons/app-icon-mid.svg       40-48px variant
    src-tauri/icons/tray.svg               tray variant for 24-48px
    src/frontend/assets/xmu-logo.svg       30px sidebar mark
    src-tauri/icons/icon.ico               16..256 multi-size ICO
    src-tauri/icons/{32x32,64x64,128x128,128x128@2x,icon}.png
    src-tauri/icons/tray-{16,20,24,28,32,36,40,48}.png
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import pymupdf
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
LOGO_PDF = ROOT / "logo" / "xmulogo" / "xmu-logo.pdf"
ICON_DIR = ROOT / "src-tauri" / "icons"
FRONTEND_ASSETS = ROOT / "src" / "frontend" / "assets"

APP_SVG = ICON_DIR / "app-icon.svg"
APP_TINY_SVG = ICON_DIR / "app-icon-tiny.svg"
APP_SMALL_SVG = ICON_DIR / "app-icon-small.svg"
APP_MID_SVG = ICON_DIR / "app-icon-mid.svg"
TRAY_SVG = ICON_DIR / "tray.svg"
UI_SVG = FRONTEND_ASSETS / "xmu-logo.svg"

BADGE_GREEN = "#287f60"
BADGE_WHITE = "#ffffff"

ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
TRAY_SIZES = (16, 20, 24, 28, 32, 36, 40, 48)


@lru_cache(maxsize=1)
def seal_inner_svg() -> str:
    """Return the PDF page as an SVG fragment with text converted to paths."""
    doc = pymupdf.open(LOGO_PDF)
    svg = doc[0].get_svg_image(text_as_path=True)
    # Drop the XML/SVG wrapper; the fragment is placed under our own <svg>.
    start = svg.index(">", svg.index("<svg")) + 1
    end = svg.rindex("</svg>")
    inner = svg[start:end]
    for forbidden in ("<image", "<font", 'href="http', "url(http"):
        if forbidden in inner:
            raise SystemExit(f"PDF SVG contains an external/unsupported reference: {forbidden}")
    return inner


def badge_svg(x: float, y: float, block: float, ring: float, stroke_scale: float) -> str:
    """Original iRecon mark as vector paths, scaled into the bottom-right block."""
    inner = block - ring * 2
    scale = inner / 1024.0
    outer_radius = inner * 0.215 + ring
    inner_radius = inner * 0.215
    arrow = 84.0 * stroke_scale
    tray = 68.0 * stroke_scale
    return f"""  <g id="irecon-badge">
    <rect x="{x:.3f}" y="{y:.3f}" width="{block:.3f}" height="{block:.3f}" rx="{outer_radius:.3f}" fill="{BADGE_WHITE}"/>
    <rect x="{x + ring:.3f}" y="{y + ring:.3f}" width="{inner:.3f}" height="{inner:.3f}" rx="{inner_radius:.3f}" fill="{BADGE_GREEN}"/>
    <g transform="translate({x + ring:.3f},{y + ring:.3f}) scale({scale:.8f})">
      <path d="M512 188v415M512 603L350 441M512 603L674 441" fill="none" stroke="{BADGE_WHITE}" stroke-width="{arrow:.3f}" stroke-linecap="round" stroke-linejoin="round"/>
      <path d="M284 704v81h456v-81" fill="none" stroke="{BADGE_WHITE}" stroke-width="{tray:.3f}" stroke-linecap="round" stroke-linejoin="round"/>
    </g>
  </g>"""


def build_svg(canvas: int = 1024, seal_ratio: float = 0.96, badge_ratio: float = 0.38,
              ring_ratio: float = 0.022, margin_ratio: float = 0.024,
              stroke_scale: float = 1.0) -> str:
    """Compose the seal and badge into one self-contained SVG document."""
    seal = canvas * seal_ratio
    offset = (canvas - seal) / 2.0
    block = canvas * badge_ratio
    ring = canvas * ring_ratio
    margin = canvas * margin_ratio
    badge_x = badge_y = canvas - block - margin
    centre = canvas / 2.0
    return f"""<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"
     xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
     width="{canvas}" height="{canvas}" viewBox="0 0 {canvas} {canvas}"
     shape-rendering="geometricPrecision">
  <defs>
    <clipPath id="xmu-seal-clip">
      <circle cx="{centre:.3f}" cy="{centre:.3f}" r="{seal / 2:.3f}"/>
    </clipPath>
  </defs>
  <circle cx="{centre:.3f}" cy="{centre:.3f}" r="{seal / 2:.3f}" fill="{BADGE_WHITE}"/>
  <g clip-path="url(#xmu-seal-clip)">
    <g transform="translate({offset:.3f},{offset:.3f}) scale({seal / 800.0:.8f})">
{seal_inner_svg()}
    </g>
  </g>
{badge_svg(badge_x, badge_y, block, ring, stroke_scale)}
</svg>
"""


def render(svg_text: str, size: int) -> Image.Image:
    """Rasterise the SVG at exactly ``size`` pixels (4x supersampled)."""
    supersample = 4 if size <= 64 else 2 if size <= 256 else 1
    target = size * supersample
    doc = pymupdf.open(stream=svg_text.encode("utf-8"), filetype="svg")
    scale = target / doc[0].rect.width
    pix = doc[0].get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=True)
    image = Image.frombytes("RGBA", (pix.width, pix.height), pix.samples)
    if image.size != (size, size):
        image = image.resize((size, size), Image.LANCZOS)
    return image


def save_png(image: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="PNG", optimize=True)


def main() -> None:
    for directory in (ICON_DIR, FRONTEND_ASSETS):
        directory.mkdir(parents=True, exist_ok=True)

    # One SVG per size class.  The smaller the rendered size, the larger and
    # bolder the badge must be for the download mark to survive.
    svgs = {
        "app": build_svg(badge_ratio=0.38, ring_ratio=0.022, margin_ratio=0.024,
                         stroke_scale=1.0),
        "tiny": build_svg(badge_ratio=0.54, ring_ratio=0.016, margin_ratio=0.008,
                          stroke_scale=1.50),
        "small": build_svg(badge_ratio=0.48, ring_ratio=0.018, margin_ratio=0.015,
                           stroke_scale=1.25),
        "mid": build_svg(badge_ratio=0.42, ring_ratio=0.020, margin_ratio=0.020,
                         stroke_scale=1.10),
        "tray": build_svg(badge_ratio=0.50, ring_ratio=0.018, margin_ratio=0.012,
                          stroke_scale=1.30),
        "ui": build_svg(badge_ratio=0.46, ring_ratio=0.022, margin_ratio=0.024,
                        stroke_scale=1.0),
    }
    for name, path in (("app", APP_SVG), ("tiny", APP_TINY_SVG),
                       ("small", APP_SMALL_SVG), ("mid", APP_MID_SVG),
                       ("tray", TRAY_SVG), ("ui", UI_SVG)):
        path.write_text(svgs[name], encoding="utf-8", newline="\n")

    # Render every ICO frame from the vector at its native pixel size.
    frames: dict[int, Image.Image] = {}
    for size in ICO_SIZES:
        if size <= 20:
            source = svgs["tiny"]
        elif size <= 32:
            source = svgs["small"]
        elif size <= 48:
            source = svgs["mid"]
        else:
            source = svgs["app"]
        frames[size] = render(source, size)

    # Standard Tauri/Windows PNG outputs.
    save_png(frames[32], ICON_DIR / "32x32.png")
    save_png(frames[64], ICON_DIR / "64x64.png")
    save_png(frames[128], ICON_DIR / "128x128.png")
    save_png(frames[256], ICON_DIR / "128x128@2x.png")
    save_png(render(svgs["app"], 512), ICON_DIR / "icon.png")

    # Multi-size ICO.  PNG-compressed frames are supported by Windows 10/11
    # and keep the executable resource compact.
    ico_sizes = [(size, size) for size in ICO_SIZES]
    frames[256].save(
        ICON_DIR / "icon.ico",
        format="ICO",
        sizes=ico_sizes,
        append_images=[frames[size] for size in ICO_SIZES if size != 256],
    )

    # Tray icons at every Windows DPI step (16px * 100%..300%).
    for size in TRAY_SIZES:
        source = svgs["tiny"] if size <= 20 else svgs["tray"]
        save_png(render(source, size), ICON_DIR / f"tray-{size}.png")

    # Remove the superseded raster masters once the SVG pipeline is in place.
    for stale in (ICON_DIR / "app-icon.png", ICON_DIR / "tray.png",
                  FRONTEND_ASSETS / "xmu-logo.png"):
        if stale.exists():
            stale.unlink()

    print("generated:")
    for path in (APP_SVG, APP_TINY_SVG, APP_SMALL_SVG, APP_MID_SVG,
                 TRAY_SVG, UI_SVG, ICON_DIR / "icon.ico", ICON_DIR / "icon.png"):
        print(f"  {path.relative_to(ROOT)}")
    print(f"  {ICON_DIR.relative_to(ROOT)}/tray-{{{','.join(map(str, TRAY_SIZES))}}}.png")


if __name__ == "__main__":
    main()
