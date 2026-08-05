"""Dev-only helper: draws a simple placeholder house photo for manually
exercising the /api/edit pipeline without a real uploaded photo. Not used
by the app itself."""
import base64
import io
import os

from PIL import Image, ImageDraw

OUT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "test_house.jpg")

W, H = 900, 700
SKY = (152, 200, 235)
GRASS = (120, 170, 90)
WALL = (214, 190, 160)
ROOF = (120, 60, 50)
DOOR = (90, 55, 35)
WINDOW = (170, 210, 225)


def main():
    img = Image.new("RGB", (W, H), SKY)
    d = ImageDraw.Draw(img)

    # ground
    d.rectangle([0, 470, W, H], fill=GRASS)

    # house body
    house_x0, house_y0, house_x1, house_y1 = 220, 300, 700, 480
    d.rectangle([house_x0, house_y0, house_x1, house_y1], fill=WALL)

    # roof (triangle)
    d.polygon(
        [(house_x0 - 30, house_y0), (house_x1 + 30, house_y0), ((house_x0 + house_x1) / 2, 180)],
        fill=ROOF,
    )

    # door
    d.rectangle([420, 380, 480, 480], fill=DOOR)

    # windows
    d.rectangle([270, 340, 340, 400], fill=WINDOW)
    d.rectangle([560, 340, 630, 400], fill=WINDOW)
    for wx in (270, 560):
        d.line([(wx, 340), (wx, 400)], fill=(255, 255, 255), width=3)
        d.line([(wx, 370), (wx + 70, 370)], fill=(255, 255, 255), width=3)

    img.save(OUT_PATH, format="JPEG", quality=90)
    with open(OUT_PATH, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    print(f"wrote {OUT_PATH}")
    print(f"b64_len={len(b64)}")
    with open(OUT_PATH + ".b64.txt", "w") as f:
        f.write(b64)


if __name__ == "__main__":
    main()
