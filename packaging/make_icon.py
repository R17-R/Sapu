"""Draw the Sapu PC icon (a simple broom) and save packaging/sapu.ico + frontend/favicon.png."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
INK = (24, 24, 27, 255)
PAPER = (255, 255, 255, 255)
STRAW = (229, 178, 76, 255)


def draw(size: int = 1024) -> Image.Image:
    s = size
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22), fill=INK)

    # Handle: diagonal from top-right towards the centre
    w = int(s * 0.075)
    d.line([(s * 0.74, s * 0.16), (s * 0.47, s * 0.50)], fill=PAPER, width=w)
    d.ellipse([s * 0.74 - w / 2, s * 0.16 - w / 2, s * 0.74 + w / 2, s * 0.16 + w / 2], fill=PAPER)

    # Binding band
    band = [(s * 0.40, s * 0.47), (s * 0.53, s * 0.58), (s * 0.49, s * 0.63), (s * 0.36, s * 0.52)]
    d.polygon(band, fill=PAPER)

    # Bristles: a fan sweeping down-left
    fan = [(s * 0.36, s * 0.53), (s * 0.49, s * 0.64), (s * 0.40, s * 0.86), (s * 0.14, s * 0.62)]
    d.polygon(fan, fill=STRAW)
    # Bristle lines
    for t in (0.25, 0.5, 0.75):
        x0 = s * (0.36 + (0.49 - 0.36) * t)
        y0 = s * (0.53 + (0.64 - 0.53) * t)
        x1 = s * (0.14 + (0.40 - 0.14) * t)
        y1 = s * (0.62 + (0.86 - 0.62) * t)
        d.line([(x0, y0), (x1, y1)], fill=INK, width=max(1, int(s * 0.012)))
    return img


def main() -> None:
    big = draw(1024)
    out_ico = ROOT / "packaging" / "sapu.ico"
    big.save(out_ico, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    big.resize((64, 64), Image.LANCZOS).save(ROOT / "frontend" / "favicon.png")
    big.resize((256, 256), Image.LANCZOS).save(ROOT / "packaging" / "sapu-256.png")
    print("wrote", out_ico)


if __name__ == "__main__":
    main()
