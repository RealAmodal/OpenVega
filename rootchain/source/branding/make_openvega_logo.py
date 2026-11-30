#!/usr/bin/env python3
"""Build the 152x128 transparent launcher wordmark used by OpenVega."""

from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont


WIDTH = 152
HEIGHT = 128
SCALE = 4
FONT = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
REGULAR_FONT = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"
WHITE = (255, 255, 255, 255)


def fitted_font(text: str, maximum_width: int, maximum_height: int) -> ImageFont.FreeTypeFont:
    size = 10
    while True:
        candidate = ImageFont.truetype(FONT, (size + 1) * SCALE)
        left, top, right, bottom = candidate.getbbox(text)
        if right - left > maximum_width * SCALE or bottom - top > maximum_height * SCALE:
            return ImageFont.truetype(FONT, size * SCALE)
        size += 1


def build(output: Path) -> None:
    image = Image.new("RGBA", (WIDTH * SCALE, HEIGHT * SCALE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    bold = ImageFont.truetype(FONT, 29 * SCALE)
    regular = ImageFont.truetype(REGULAR_FONT, 29 * SCALE)
    open_box = draw.textbbox((0, 0), "Open", font=bold)
    vega_box = draw.textbbox((0, 0), "Vega", font=regular)
    gap = SCALE
    width = open_box[2] - open_box[0] + vega_box[2] - vega_box[0] + gap
    height = max(open_box[3] - open_box[1], vega_box[3] - vega_box[1])
    x = (WIDTH * SCALE - width) / 2
    y = (HEIGHT * SCALE - height) / 2
    draw.text((x - open_box[0], y - open_box[1]), "Open", font=bold, fill=WHITE)
    x += open_box[2] - open_box[0] + gap
    draw.text((x - vega_box[0], y - vega_box[1]), "Vega", font=regular, fill=WHITE)
    output.parent.mkdir(parents=True, exist_ok=True)
    image.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS).save(output, optimize=True)


if __name__ == "__main__":
    destination = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("openvega-logo.png")
    build(destination)
