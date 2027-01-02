"""Draws the QSTEM icon (qstem.png 1024 px, qstem.ico): a converging electron probe above a crystal lattice."""
import math
from PIL import Image, ImageDraw, ImageFilter

S = 1024
def icon():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    # rounded square with a vertical gradient
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    top, bot = (18, 52, 86), (22, 120, 110)
    for y in range(S):
        t = y / (S - 1)
        gd.line([(0, y), (S, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bot)) + (255,))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([40, 40, S - 40, S - 40], radius=200, fill=255)
    img.paste(grad, (0, 0), mask)
    # converging beam (cone) with a glow
    beam = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bd = ImageDraw.Draw(beam)
    focus = (S // 2, 560)
    bd.polygon([(S // 2 - 260, 110), (S // 2 + 260, 110), focus], fill=(255, 214, 102, 120))
    bd.polygon([(S // 2 - 120, 110), (S // 2 + 120, 110), focus], fill=(255, 236, 170, 150))
    beam = beam.filter(ImageFilter.GaussianBlur(6))
    img.alpha_composite(beam)
    # lattice of atoms (three rows), the probe focused on the middle atom of the top row
    d = ImageDraw.Draw(img)
    for row, (y, r, n) in enumerate([(600, 58, 5), (745, 52, 5), (880, 46, 5)]):
        dx = 170
        x0 = S // 2 - dx * (n - 1) // 2 + (dx // 2 if row == 1 else 0)
        for i in range(n):
            x = x0 + i * dx
            if x - r < 70 or x + r > S - 70:
                continue
            d.ellipse([x - r, y - r, x + r, y + r], fill=(235, 245, 250, 255))
            d.ellipse([x - r * 0.55 - r * 0.15, y - r * 0.55 - r * 0.25, x + r * 0.2, y - r * 0.05],
                      fill=(255, 255, 255, 255))
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([focus[0] - 70, focus[1] - 30, focus[0] + 70, focus[1] + 70], fill=(255, 220, 120, 170))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(18)))
    return img.crop((0, 0, S, S))

im = icon()
im.save("qstem.png")
im.save("qstem.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
im.resize((256, 256), Image.LANCZOS).save("/tmp/qstem_icon_256.png")
