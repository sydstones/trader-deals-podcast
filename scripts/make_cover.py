#!/usr/bin/env python3
"""Generate a flat 3000x3000 PLACEHOLDER cover. Replace it with real artwork (see README)."""
import argparse
from pathlib import Path

import yaml
from PIL import Image, ImageDraw, ImageFont
from PIL.PngImagePlugin import PngInfo

FONTS = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
         "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"]


def font(size):
    for f in FONTS:
        if Path(f).exists():
            return ImageFont.truetype(f, size)
    return ImageFont.load_default(size)


def fit(draw, text, width, start=900):
    size = start
    while size > 40:
        f = font(size)
        if draw.textlength(text, font=f) <= width:
            return f
        size -= 10
    return font(40)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/cover.png")
    ap.add_argument("--config", default=str(Path(__file__).resolve().parent.parent / "show.yaml"))
    ap.add_argument("--size", type=int, default=3000)
    a = ap.parse_args()
    title = yaml.safe_load(Path(a.config).read_text())["show"]["title"].upper()
    words = title.split()
    lines = [" ".join(words[: len(words) // 2 or 1]), " ".join(words[len(words) // 2 or 1:])] if len(words) > 1 else [title]
    S = a.size
    img = Image.new("RGB", (S, S), "#0E1116")
    d = ImageDraw.Draw(img)
    W = int(S * 0.84)
    fonts = [fit(d, ln, W, int(S * 0.3)) for ln in lines]
    size = min(f.size for f in fonts)
    fnt = font(size)
    total = size * len(lines) + int(S * 0.04) * (len(lines) - 1)
    y = (S - total) // 2 - int(S * 0.03)
    for i, ln in enumerate(lines):
        d.text(((S - d.textlength(ln, font=fnt)) // 2, y), ln, font=fnt, fill="#F4F1EA" if i == 0 else "#E85D2A")
        y += size + int(S * 0.04)
    d.rectangle([int(S * 0.08), int(S * 0.82), int(S * 0.92), int(S * 0.82) + 14], fill="#F4F1EA")
    small = font(int(S * 0.028))
    msg = "PLACEHOLDER ARTWORK - REPLACE BEFORE PUBLISHING"
    d.text(((S - d.textlength(msg, font=small)) // 2, int(S * 0.86)), msg, font=small, fill="#8A8F98")
    info = PngInfo()
    info.add_text("ugc-podcast-placeholder", "1")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    img.save(a.out, pnginfo=info, optimize=True)
    print(f"wrote placeholder cover {a.out} ({S}x{S})")


if __name__ == "__main__":
    main()
