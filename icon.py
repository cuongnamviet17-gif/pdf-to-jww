"""Icon của ứng dụng: tờ bản vẽ có lưới trục (通り芯) trên nền xanh kỹ thuật, nhãn cam "JW" (Jw_cad).

Vẽ bằng Pillow ở 4× rồi thu nhỏ cho mịn; cỡ 16–24 px bỏ chi tiết lưới để vẫn rõ.
Chạy `python icon.py` để tạo lại app.ico và app.png.
"""
from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ICO = HERE / "app.ico"
PNG = HERE / "app.png"
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)

BG_TOP, BG_BOTTOM = (13, 71, 161), (25, 118, 210)      # xanh kỹ thuật
LINE = (21, 101, 192)
ACCENT = (255, 143, 0)                                  # cam


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for name in ("segoeuib.ttf", "arialbd.ttf"):
        p = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / name
        if p.is_file():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()


def render(size: int) -> Image.Image:
    k = 4                                               # vẽ lớn rồi thu nhỏ
    S = size * k
    u = S / 256                                         # toạ độ thiết kế theo khung 256
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    detail = size >= 32

    # nền bo góc, chuyển màu từ trên xuống
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    for y in range(S):
        t = y / (S - 1)
        gd.line([(0, y), (S, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(BG_TOP, BG_BOTTOM)) + (255,))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=round(52 * u), fill=255)
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)

    # tờ giấy có góc gấp
    x0, y0, x1, y1, fold = 44 * u, 30 * u, 196 * u, 222 * u, 40 * u
    shadow = [(x0 + 6 * u, y0 + 8 * u), (x1 - fold + 6 * u, y0 + 8 * u), (x1 + 6 * u, y0 + fold + 8 * u),
              (x1 + 6 * u, y1 + 8 * u), (x0 + 6 * u, y1 + 8 * u)]
    d.polygon(shadow, fill=(5, 30, 80, 90))
    d.polygon([(x0, y0), (x1 - fold, y0), (x1, y0 + fold), (x1, y1), (x0, y1)], fill=(255, 255, 255, 255))
    d.polygon([(x1 - fold, y0), (x1 - fold, y0 + fold), (x1, y0 + fold)], fill=(187, 222, 251, 255))

    if detail:
        # lưới trục: 2 trục dọc, 2 trục ngang, bóng trục ở đầu
        w = max(1, round(5 * u))
        gx = [86 * u, 150 * u]
        gy = [96 * u, 168 * u]
        for x in gx:
            d.line([(x, 70 * u), (x, 208 * u)], fill=LINE, width=w)
        for y in gy:
            d.line([(58 * u, y), (182 * u, y)], fill=LINE, width=w)
        r = 11 * u
        for x in gx:
            d.ellipse([x - r, 58 * u - r, x + r, 58 * u + r], outline=LINE, width=w)
        # dầm/cột: ô vuông đậm ở giao điểm
        c = 7 * u
        for x in gx:
            for y in gy:
                d.rectangle([x - c, y - c, x + c, y + c], fill=(13, 71, 161, 255))

    # nhãn cam "JW"
    bx0, by0, bx1, by1 = 118 * u, 150 * u, 238 * u, 236 * u
    if not detail:                                       # cỡ nhỏ: nhãn to hơn cho dễ nhìn
        bx0, by0 = 104 * u, 126 * u
    d.rounded_rectangle([bx0 + 4 * u, by0 + 6 * u, bx1 + 4 * u, by1 + 6 * u], radius=round(20 * u),
                        fill=(90, 40, 0, 110))
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=round(20 * u), fill=ACCENT + (255,))
    f = _font(round((by1 - by0) * 0.72))
    tb = d.textbbox((0, 0), "JW", font=f)
    tx = (bx0 + bx1) / 2 - (tb[0] + tb[2]) / 2
    ty = (by0 + by1) / 2 - (tb[1] + tb[3]) / 2
    d.text((tx, ty), "JW", font=f, fill=(255, 255, 255, 255))
    return img.resize((size, size), Image.LANCZOS)


def make_icon(ico: Path = ICO, png: Path = PNG) -> Path:
    imgs = [render(s) for s in SIZES]
    imgs[-1].save(png)
    imgs[-1].save(ico, sizes=[(s, s) for s in SIZES], append_images=imgs[:-1])
    return ico


def ensure_icon() -> Path | None:
    """Đường dẫn app.ico (tạo nếu chưa có); None nếu không tạo được."""
    try:
        return ICO if ICO.is_file() and PNG.is_file() else make_icon()
    except Exception:
        return None


if __name__ == "__main__":
    print(make_icon())
