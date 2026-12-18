"""Генерация PNG-иконок «Конвертика» (PWA и apple-touch-icon).

Запуск:  python scripts/make_icons.py
Требуется Pillow (используется только этим скриптом, не сайтом).
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "static" / "img"

SIZE = 1024
BG_START = (18, 163, 127)   # #12a37f
BG_END = (10, 94, 76)       # #0a5e4c
COIN = (201, 242, 126)      # #c9f27e
COIN_INK = (6, 75, 59)      # #064b3b
FLAP = (13, 131, 104)       # #0d8368
WHITE = (255, 255, 255)

FONT_CANDIDATES = (
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "segoeuib.ttf",
    "arialbd.ttf",
    "DejaVuSans-Bold.ttf",
)


def load_font(size):
    for candidate in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(candidate, size), True
        except OSError:
            continue
    return ImageFont.load_default(), False


def make_background():
    """Диагональный градиент, построенный на маленькой картинке и растянутый."""
    small = 128
    gradient = Image.new("RGB", (small, small))
    pixels = gradient.load()
    last = small - 1
    for y in range(small):
        for x in range(small):
            t = (x + y) / (2 * last)
            pixels[x, y] = tuple(
                round(BG_START[i] + (BG_END[i] - BG_START[i]) * t) for i in range(3)
            )
    return gradient.resize((SIZE, SIZE), Image.Resampling.BICUBIC).convert("RGBA")


def draw_icon():
    base = make_background()

    # Мягкие цветные блики
    glow = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([SIZE * 0.62, -SIZE * 0.14, SIZE * 1.06, SIZE * 0.3], fill=COIN + (52,))
    gd.ellipse([-SIZE * 0.16, SIZE * 0.66, SIZE * 0.26, SIZE * 1.08], fill=(94, 234, 212, 42))
    glow = glow.filter(ImageFilter.GaussianBlur(70))
    base = Image.alpha_composite(base, glow)

    # Тень конверта
    shadow = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle([228, 320, 796, 720], radius=58, fill=(5, 56, 44, 95))
    shadow = shadow.filter(ImageFilter.GaussianBlur(26))
    base = Image.alpha_composite(base, shadow)

    draw = ImageDraw.Draw(base)

    # Конверт
    draw.rounded_rectangle([228, 300, 796, 700], radius=58, fill=WHITE + (255,))
    draw.line([(264, 340), (512, 532), (760, 340)], fill=FLAP + (255,), width=36, joint="curve")
    for point in ((264, 340), (512, 532), (760, 340)):
        r = 18
        draw.ellipse([point[0] - r, point[1] - r, point[0] + r, point[1] + r], fill=FLAP + (255,))

    # Монетка с рублём
    cx, cy, r = 722, 654, 126
    draw.ellipse([cx - r - 14, cy - r - 2, cx + r + 14, cy + r + 26], fill=(5, 56, 44, 70))
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=COIN + (255,), outline=WHITE + (255,), width=24)

    font, has_font = load_font(168)
    if has_font:
        text = "₽"
        box = draw.textbbox((0, 0), text, font=font)
        tx = cx - (box[0] + box[2]) / 2
        ty = cy - (box[1] + box[3]) / 2
        draw.text((tx, ty), text, font=font, fill=COIN_INK + (255,))
    else:
        # Запасной вариант, если не нашёлся шрифт с символом рубля
        w = 14
        draw.line([(cx, cy - 52), (cx, cy + 52)], fill=COIN_INK + (255,), width=w)
        draw.line([(cx - 44, cy), (cx + 44, cy)], fill=COIN_INK + (255,), width=w)

    return base


def rounded(image, radius_ratio):
    mask = Image.new("L", image.size, 0)
    md = ImageDraw.Draw(mask)
    radius = int(image.size[0] * radius_ratio)
    md.rounded_rectangle([0, 0, image.size[0] - 1, image.size[1] - 1], radius=radius, fill=255)
    result = image.copy()
    result.putalpha(mask)
    return result


def resize(image, size, mode="RGBA"):
    return image.resize((size, size), Image.Resampling.LANCZOS).convert(mode)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    icon = draw_icon()

    targets = [
        ("icon-512.png", rounded(icon, 0.225), 512, "RGBA"),
        ("icon-192.png", rounded(icon, 0.225), 192, "RGBA"),
        ("icon-maskable-512.png", icon, 512, "RGB"),
        ("apple-touch-icon.png", icon, 180, "RGB"),
    ]
    for name, image, size, mode in targets:
        result = resize(image, size, mode)
        path = OUT_DIR / name
        result.save(path, format="PNG", optimize=True)
        print(f"  {name}: {result.size[0]}x{result.size[1]}")


if __name__ == "__main__":
    main()
