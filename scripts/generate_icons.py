"""One-time asset generator — creates the app icon set from the brand colors.

Not a runtime dependency: run once with `pip install Pillow` and
`python scripts/generate_icons.py`, then commit the resulting PNGs in
static/icons/. Re-run any time the logo mark changes.
"""
import math
import os

from PIL import Image, ImageDraw, ImageFont

OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "icons")
SIZES = [16, 32, 152, 167, 180, 192, 512]

GOLD_TOP = (245, 192, 48)
GOLD_BOTTOM = (196, 122, 10)
GREEN_DARK = (15, 30, 15)


def make_icon(size):
    ss = 4  # supersample factor for clean anti-aliased edges
    big = size * ss
    img = Image.new("RGB", (big, big), GREEN_DARK)
    px = img.load()
    for y in range(big):
        t = y / max(1, big - 1)
        r = round(GOLD_TOP[0] + (GOLD_BOTTOM[0] - GOLD_TOP[0]) * t)
        g = round(GOLD_TOP[1] + (GOLD_BOTTOM[1] - GOLD_TOP[1]) * t)
        b = round(GOLD_TOP[2] + (GOLD_BOTTOM[2] - GOLD_TOP[2]) * t)
        for x in range(big):
            px[x, y] = (r, g, b)

    # Rounded-square mask so iOS's own corner-radius mask looks intentional underneath
    radius = round(big * 0.22)
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, big - 1, big - 1], radius=radius, fill=255)

    # Leaf glyph: a wide ellipse rotated to a point, drawn on its own layer then
    # composited so the rotation doesn't clip.
    leaf_w, leaf_h = round(big * 0.62), round(big * 0.40)
    leaf_layer = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    ld = ImageDraw.Draw(leaf_layer)
    lx0, ly0 = (big - leaf_w) / 2, (big - leaf_h) / 2
    ld.ellipse([lx0, ly0, lx0 + leaf_w, ly0 + leaf_h], fill=(255, 255, 255, 255))
    # center vein
    vein_w = max(1, round(big * 0.012))
    ld.line(
        [lx0 + leaf_w * 0.12, big / 2, lx0 + leaf_w * 0.88, big / 2],
        fill=GOLD_BOTTOM,
        width=vein_w,
    )
    leaf_layer = leaf_layer.rotate(-38, resample=Image.BICUBIC, center=(big / 2, big / 2))
    # shift up slightly and add a stem below it
    offset = round(big * 0.06)
    shifted = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    shifted.paste(leaf_layer, (0, -offset), leaf_layer)

    draw_stem = ImageDraw.Draw(shifted)
    stem_w = max(2, round(big * 0.022))
    stem_top = (big / 2 - big * 0.06, big / 2 + big * 0.12)
    stem_bot = (big / 2 - big * 0.02, big / 2 + big * 0.30)
    draw_stem.line([stem_top, stem_bot], fill=(255, 255, 255, 255), width=stem_w)

    img = img.convert("RGBA")
    img.alpha_composite(shifted)

    out_big = Image.new("RGBA", (big, big))
    out_big.paste(img, (0, 0), mask)
    return out_big.resize((size, size), Image.LANCZOS)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    for size in SIZES:
        icon = make_icon(size)
        path = os.path.join(OUT_DIR, f"icon-{size}.png")
        icon.save(path)
        print(f"wrote {path}")

    # favicon.ico (multi-size) for browser tabs
    favicon_sizes = [16, 32]
    favicon_imgs = [make_icon(s) for s in favicon_sizes]
    favicon_imgs[0].save(
        os.path.join(OUT_DIR, "..", "favicon.ico"),
        format="ICO",
        sizes=[(s, s) for s in favicon_sizes],
    )
    print("wrote favicon.ico")


if __name__ == "__main__":
    main()
