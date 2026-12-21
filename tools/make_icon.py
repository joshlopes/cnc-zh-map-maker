"""Draw the icon of the program.

    pip install Pillow
    python tools/make_icon.py                 # writes assets/icon.ico, icon.png and splash.png
    python tools/make_icon.py --sheet out.png # also a sheet of the sizes on light and dark ground

The icon is a hill on a map: contour lines in green on a dark square, and a
red start marker on the top of the hill. The script draws each size on its
own, 8 times larger, and makes it smaller: small sizes get fewer contour
lines and thicker strokes, so the mark stays clear at 16 x 16.

Pillow is a tool to make the files. The program does not need it.
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
PNG_SIZE = 256
SCALE = 8                      # draw 8 times larger, then make smaller

# The colours of the window (COLORS in gui.py).
NAVY = (18, 21, 28)            # #12151c
NAVY_EDGE = (42, 49, 66)       # #2a3142
GREEN = (16, 185, 129)         # #10b981
GREEN_DIM = (12, 120, 90)
RED = (255, 77, 109)           # #ff4d6d
WHITE = (240, 243, 247)

# The top of the hill and the start marker, as a part of the side of the icon.
PEAK = (0.56, 0.60)


def _contour(cx: float, cy: float, radius: float, phase: float, steps: int = 180) -> list:
    """A closed wavy ring around (cx, cy): the line of one height on the hill."""
    points = []
    for step in range(steps):
        angle = 2 * math.pi * step / steps
        r = radius * (1 + 0.10 * math.sin(2 * angle + phase) + 0.06 * math.sin(3 * angle - 0.7))
        points.append((cx + r * math.cos(angle), cy + r * 0.82 * math.sin(angle)))
    return points


def _rings(size: int) -> int:
    """How many contour lines a size can show."""
    if size <= 16:
        return 2
    if size <= 32:
        return 3
    return 4


def draw(size: int) -> Image.Image:
    """The icon at ``size`` x ``size`` pixels, with a clear (alpha) ground."""
    big = size * SCALE
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)

    # The tile: a dark square with round corners and a thin edge.
    margin = 0 if size <= 24 else big * 0.03
    corner = big * (0.18 if size <= 24 else 0.20)
    edge = max(SCALE, big * 0.012) if size > 24 else 0
    pen.rounded_rectangle((margin, margin, big - margin - 1, big - margin - 1), radius=corner,
                          fill=NAVY, outline=NAVY_EDGE if edge else None, width=int(edge))

    # The contour lines around the top of the hill. The outer lines are darker.
    cx, cy = big * PEAK[0], big * PEAK[1]
    rings = _rings(size)
    stroke = big * (0.075 if size <= 16 else 0.055 if size <= 32 else 0.038)
    outer = big * (0.40 if size <= 16 else 0.43)
    inner = big * (0.17 if size <= 16 else 0.13)
    for ring in range(rings):
        part = ring / (rings - 1)
        radius = outer + (inner - outer) * part
        colour = GREEN if ring >= rings - 2 else GREEN_DIM
        line = _contour(cx, cy - big * 0.03 * part, radius, phase=0.9 * ring)
        pen.line(line + line[:2], fill=colour, width=int(stroke), joint="curve")

    # The tile cuts off the lines that run past it.
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle((margin + edge, margin + edge, big - margin - edge - 1,
                                            big - margin - edge - 1), radius=corner, fill=255)
    tile = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    ImageDraw.Draw(tile).rounded_rectangle((margin, margin, big - margin - 1, big - margin - 1),
                                           radius=corner, fill=NAVY,
                                           outline=NAVY_EDGE if edge else None, width=int(edge))
    tile.paste(image, (0, 0), mask)
    image = tile
    pen = ImageDraw.Draw(image)

    # The start marker: a pin that stands on the top of the hill.
    tip = (cx, cy - big * 0.04)
    head = big * (0.17 if size <= 16 else 0.135)
    head_y = tip[1] - head * 2.05
    outline = big * (0.035 if size <= 32 else 0.022)
    _pin(pen, tip, head_y, head + outline, NAVY)
    _pin(pen, tip, head_y, head, RED)
    if size >= 24:
        hole = head * 0.42
        pen.ellipse((tip[0] - hole, head_y - hole, tip[0] + hole, head_y + hole), fill=WHITE)

    return image.resize((size, size), Image.LANCZOS)


def _pin(pen: ImageDraw.ImageDraw, tip: tuple, head_y: float, radius: float, colour) -> None:
    """A map pin: a circle and a point down to ``tip``."""
    x, y = tip
    pen.ellipse((x - radius, head_y - radius, x + radius, head_y + radius), fill=colour)
    # The two lines of the point touch the circle.
    distance = y - head_y
    angle = math.asin(min(1.0, radius / distance))
    side = radius * math.cos(angle)
    lift = radius * math.sin(angle)
    pen.polygon([(x - side, head_y + lift), (x + side, head_y + lift), (x, y + radius * 0.25)],
                fill=colour)


def write(folder: Path = ASSETS) -> tuple:
    """Write icon.ico (all the sizes), icon.png (256) and splash.png in ``folder``."""
    folder.mkdir(parents=True, exist_ok=True)
    images = {size: draw(size) for size in ICO_SIZES}
    ico = folder / "icon.ico"
    largest = images[max(ICO_SIZES)]
    largest.save(ico, format="ICO", sizes=[(s, s) for s in ICO_SIZES],
                 append_images=[images[s] for s in ICO_SIZES if s != max(ICO_SIZES)])
    png = folder / "icon.png"
    images[PNG_SIZE].save(png, format="PNG", optimize=True)
    start = folder / "splash.png"
    splash().save(start, format="PNG", optimize=True)
    return ico, png, start


SPLASH_SIZE = (480, 200)


def splash() -> Image.Image:
    """The picture that shows while the program starts (PyInstaller --splash).

    The one-file exe needs time to unpack before the window shows. The
    picture tells the person that the program is opening, in both languages.
    """
    width, height = SPLASH_SIZE
    picture = Image.new("RGB", SPLASH_SIZE, NAVY)
    pen = ImageDraw.Draw(picture)
    pen.rectangle((0, 0, width - 1, height - 1), outline=NAVY_EDGE, width=2)
    icon = draw(128)
    picture.paste(icon, (28, (height - 128) // 2), icon)
    left = 184
    pen.text((left, 52), "ZH Map Maker", font=ImageFont.load_default(34), fill=RED)
    pen.text((left, 104), "A abrir...", font=ImageFont.load_default(22), fill=WHITE)
    pen.text((left, 136), "Opening...", font=ImageFont.load_default(16), fill=(139, 148, 163))
    return picture


def sheet(path: Path) -> Path:
    """A picture of the icon at 16, 32, 48 and 256 pixels on a light and a dark ground.

    The small sizes show at their real size and also 4 times larger, pixel for
    pixel, so a person can see each pixel.
    """
    sizes = (16, 32, 48, 256)
    grounds = ((245, 246, 248), (32, 33, 36))
    gap = 24
    row_height = 256 + 2 * gap
    width = gap + sum(max(s, s * 4 if s < 256 else s) + gap for s in sizes) + sum(s + gap for s in sizes[:-1])
    picture = Image.new("RGB", (width, row_height * len(grounds)), grounds[0])
    for row, ground in enumerate(grounds):
        top = row * row_height
        ImageDraw.Draw(picture).rectangle((0, top, width, top + row_height), fill=ground)
        x = gap
        for size in sizes:
            icon = draw(size)
            y = top + (row_height - size) // 2
            picture.paste(icon, (x, y), icon)
            x += size + gap
            if size < 256:
                zoom = icon.resize((size * 4, size * 4), Image.NEAREST)
                picture.paste(zoom, (x, top + (row_height - size * 4) // 2), zoom)
                x += size * 4 + gap
    picture.save(path)
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--sheet", type=Path, help="also write a sheet of the sizes to this PNG")
    args = parser.parse_args()
    for path in write():
        print(path.relative_to(ROOT))
    if args.sheet:
        print(sheet(args.sheet))


if __name__ == "__main__":
    main()
