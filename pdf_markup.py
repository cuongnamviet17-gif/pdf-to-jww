"""Ghi chú lên trang PDF: chữ, ký hiệu (✓ ✗ ○ ◎ △ ▽ ☆ ●, tam giác sửa đổi có số), khung, elip, mây sửa đổi
(雲マーク), đường thẳng / mũi tên, nét vẽ tay, tô màu vùng, bút dạ quang, ảnh chữ ký / con dấu 印鑑, dấu 承認 / 日付印.

Mỗi ghi chú là một dict, toạ độ theo trang đang hiện (đã xoay; pt, gốc trên trái, y hướng xuống):
    type   text | symbol | rect | ellipse | cloud | line | pen | fill | mark | image | stamp
    pts    [(x, y)…]: text / symbol / stamp: [tâm hoặc góc trên trái]; rect / ellipse / cloud / mark / image:
           [góc, góc đối]; line: [đầu, cuối]; pen / fill: các điểm
    color  "#rrggbb" (màu nét / chữ)        width  bề dày nét (pt)        opacity  0–1
    fill   "#rrggbb" | None (màu tô bên trong)  fill_opacity 0–1
    text, size (pt) – chữ; ký hiệu: size = bề cao ký hiệu, text = chữ / số bên trong
    bg     nền trắng sau chữ           frame  khung quanh chữ
    kind   ký hiệu: check cross circle dcircle triangle tri_down star dot square
           dấu: box | date | name | name_h | watermark | excel (dùng pdf_edit.draw_stamp)
    heads  line: 0 = đường thẳng, 1 = mũi tên ở cuối, 2 = mũi tên hai đầu
    data   ảnh PNG (bytes) của image, PDF (bytes) của dấu Excel; date, bottom – chữ của dấu

Ghi chú được vẽ thành nét / chữ thật của PDF (in ra, mở bằng mọi phần mềm đều thấy như nhau), qua trang phủ của
pdf_edit (trang xoay 90° vẫn đúng chiều). Bút dạ quang trộn kiểu Multiply: chữ đen bên dưới vẫn đen rõ.
Các ghi chú được lưu kèm trong lớp vẽ (pdf_edit.MARK_KEY): mở lại cửa sổ Ghi chú là sửa / dời / xoá được – read()
nạp lại, apply() bỏ lớp cũ rồi vẽ lớp mới.
"""
from __future__ import annotations

import io
import math
import re
from pathlib import Path

import pymupdf

import pdf_edit
from pdf_edit import MM, font_for, rgb_of

TYPES = ("text", "symbol", "rect", "ellipse", "cloud", "line", "pen", "fill", "mark", "image", "stamp")
SYMBOLS = ("check", "cross", "circle", "dcircle", "triangle", "tri_down", "star", "dot", "square")
LINE_H = 1.25                          # khoảng dòng của chữ nhiều dòng (× cỡ chữ)
_MUL = 0.01                            # độ đậm nét "mã" của bút dạ quang: tên ExtGState riêng để gắn /BM /Multiply


# ------------------------------------------------------------------ hình học
def _rect(item) -> pymupdf.Rect:
    (x0, y0), (x1, y1) = item["pts"][0], item["pts"][-1]
    return pymupdf.Rect(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def text_layout(item):
    """Chữ nhiều dòng: [(dòng, font, rộng)…], đệm, rộng, cao hộp chữ."""
    size = float(item.get("size", 12))
    lines = (item.get("text") or " ").split("\n")
    rows = []
    for s in lines:
        f = font_for(s or " ")
        rows.append((s, f, f.text_length(s, fontsize=size)))
    pad = size * 0.3 if item.get("bg") or item.get("frame") else size * 0.1
    w = max(r[2] for r in rows) + 2 * pad
    h = len(rows) * size * LINE_H + 2 * pad
    return rows, pad, w, h


def _star(c, r):
    pts = []
    for k in range(10):
        a = -math.pi / 2 + k * math.pi / 5
        rr = r if k % 2 == 0 else r * 0.4
        pts.append(pymupdf.Point(c.x + rr * math.cos(a), c.y + rr * math.sin(a)))
    return pts


def _tri(c, r, down=False):
    s = -1 if down else 1
    return [pymupdf.Point(c.x, c.y - s * r), pymupdf.Point(c.x + r * 0.866, c.y + s * r * 0.5),
            pymupdf.Point(c.x - r * 0.866, c.y + s * r * 0.5)]


def _arrow_head(p, q, width):
    """Tam giác đầu mũi tên tại q (hướng p -> q): (đỉnh, hai góc đáy, điểm giữa đáy)."""
    L = max(width * 5, 2.2 * MM)
    dx, dy = q.x - p.x, q.y - p.y
    n = math.hypot(dx, dy) or 1.0
    ux, uy = dx / n, dy / n
    L = min(L, n * 0.45)
    b = pymupdf.Point(q.x - ux * L, q.y - uy * L)
    hw = L * 0.38
    return q, pymupdf.Point(b.x - uy * hw, b.y + ux * hw), pymupdf.Point(b.x + uy * hw, b.y - ux * hw), b


def cloud_arcs(r: pymupdf.Rect, arc: float):
    """Các cung của mây sửa đổi quanh hình chữ nhật r: [(đầu, điều khiển 1, điều khiển 2, cuối)…] – nửa vòng tròn
    lồi ra ngoài, đường kính ~arc."""
    corners = [pymupdf.Point(r.x0, r.y0), pymupdf.Point(r.x1, r.y0), pymupdf.Point(r.x1, r.y1),
               pymupdf.Point(r.x0, r.y1)]
    out = []
    for k in range(4):
        p, q = corners[k], corners[(k + 1) % 4]
        L = math.hypot(q.x - p.x, q.y - p.y)
        if L < 1e-6:
            continue
        n = max(1, round(L / arc))
        dx, dy = (q.x - p.x) / L, (q.y - p.y) / L
        nx, ny = dy, -dx                               # pháp tuyến ra ngoài (đi theo chiều kim đồng hồ trên màn hình)
        seg = L / n
        k_ = seg / 2 * 4 / 3
        for j in range(n):
            a = pymupdf.Point(p.x + dx * seg * j, p.y + dy * seg * j)
            b = pymupdf.Point(p.x + dx * seg * (j + 1), p.y + dy * seg * (j + 1))
            out.append((a, pymupdf.Point(a.x + nx * k_, a.y + ny * k_), pymupdf.Point(b.x + nx * k_, b.y + ny * k_),
                        b))
    return out


def stamp_size(item, page_wh) -> tuple[float, float]:
    return pdf_edit.stamp_box(item.get("kind", "box"), item.get("text", ""), item.get("date", ""),
                              float(item.get("size", 14)), page_wh, item.get("data"))


def bbox(item, page_wh=(842.0, 595.0)) -> pymupdf.Rect:
    """Hộp bao (pt, trang đang hiện) – kể cả bề dày nét, đầu mũi tên, cung mây."""
    t = item["type"]
    w = float(item.get("width", 1.0))
    if t == "text":
        _, _, tw, th = text_layout(item)
        x, y = item["pts"][0]
        return pymupdf.Rect(x, y, x + tw, y + th)
    if t == "symbol":
        (x, y), r = item["pts"][0], float(item.get("size", 14)) / 2 + w
        return pymupdf.Rect(x - r, y - r, x + r, y + r)
    if t == "stamp":
        (x, y) = item["pts"][0]
        sw, sh = stamp_size(item, page_wh)
        return pymupdf.Rect(x - sw / 2, y - sh / 2, x + sw / 2, y + sh / 2)
    if t in ("rect", "ellipse", "mark", "image"):
        r = _rect(item)
        return r + (-w / 2, -w / 2, w / 2, w / 2) if t in ("rect", "ellipse") else r
    if t == "cloud":
        a = float(item.get("arc", 4 * MM))
        e = a * 0.75 + w
        return _rect(item) + (-e, -e, e, e)
    xs = [p[0] for p in item["pts"]]
    ys = [p[1] for p in item["pts"]]
    e = w / 2 + (max(w * 5, 2.2 * MM) * 0.4 if t == "line" and item.get("heads") else 0)
    return pymupdf.Rect(min(xs) - e, min(ys) - e, max(xs) + e, max(ys) + e)


def move(item, dx: float, dy: float) -> None:
    item["pts"] = [(x + dx, y + dy) for x, y in item["pts"]]


def _dist_seg(p, a, b) -> float:
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    u = 0.0 if L == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L))
    return math.hypot(p[0] - ax - u * dx, p[1] - ay - u * dy)


def hit(item, p, tol: float, page_wh=(842.0, 595.0)) -> bool:
    """Điểm p (pt) có trúng ghi chú không (tol: sai số pt). Đường / nét vẽ tay: gần nét; khung không tô: gần cạnh."""
    t = item["type"]
    if t in ("line", "pen"):
        pts = item["pts"]
        if len(pts) == 1:
            return math.hypot(p[0] - pts[0][0], p[1] - pts[0][1]) <= tol
        return any(_dist_seg(p, pts[k], pts[k + 1]) <= tol + item.get("width", 1) / 2 for k in range(len(pts) - 1))
    r = bbox(item, page_wh)
    if not (r + (-tol, -tol, tol, tol)).contains(pymupdf.Point(p)):
        return False
    if t in ("rect", "ellipse", "cloud") and not item.get("fill"):
        inner = r + (tol, tol, -tol, -tol)
        return inner.is_empty or not inner.contains(pymupdf.Point(p))
    return True


# ------------------------------------------------------------------ ảnh chữ ký / con dấu
def prepare_image(data: bytes, remove_white: bool = True, max_px: int = 1600) -> tuple[bytes, int, int]:
    """Ảnh chữ ký / con dấu -> PNG: thu nhỏ nếu quá lớn, nền trắng (giấy quét) thành trong suốt.
    Trả (png, rộng, cao)."""
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im.load()
    im = im.convert("RGBA")
    if max(im.size) > max_px:
        f = max_px / max(im.size)
        im = im.resize((max(1, round(im.width * f)), max(1, round(im.height * f))), Image.LANCZOS)
    if remove_white:
        import numpy as np
        a = np.asarray(im).astype(np.float32)
        rgb = a[:, :, :3]
        light = rgb.min(axis=2)                       # điểm sáng nhất kênh tối nhất: giấy trắng ~255
        # 235… trở lên: trong suốt hẳn; 170–235: mờ dần (viền mực mượt, không răng cưa)
        k = np.clip((235.0 - light) / 65.0, 0.0, 1.0)
        a[:, :, 3] = a[:, :, 3] * k
        # bù màu nền trắng đã trộn ở viền: mực đậm hơn, không bị viền xám
        safe = np.maximum(k, 1e-3)[:, :, None]
        a[:, :, :3] = np.clip(255.0 - (255.0 - rgb) / safe, 0, 255) * (k[:, :, None] > 0) + rgb * (k[:, :, None] == 0)
        im = Image.fromarray(a.clip(0, 255).astype(np.uint8), "RGBA")
        box = im.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
        if box:                                       # cắt bỏ lề trong suốt
            im = im.crop(box)
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue(), im.width, im.height


def _image_with_opacity(data: bytes, opacity: float) -> bytes:
    if opacity >= 0.999:
        return data
    from PIL import Image
    im = Image.open(io.BytesIO(data)).convert("RGBA")
    a = im.getchannel("A").point(lambda v: int(v * opacity))
    im.putalpha(a)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


# ------------------------------------------------------------------ vẽ
def _paint(sh, item, path, *, fill=None, close=True, cap=0, join=0, fill_opacity=None, stroke=True,
           multiply=False) -> bool:
    """Tô rồi vẽ nét cho hình do path() vẽ. Tô trong suốt dùng kiểu trộn Multiply (nét bản vẽ bên dưới vẫn đen rõ,
    như tô bút màu lên giấy); tô đặc 100 % thì che hẳn (tô trắng để xoá). multiply=True: luôn Multiply.
    Trả True nếu có dùng Multiply (cần gọi _multiply sau commit)."""
    op = float(item.get("opacity", 1.0))
    f = fill if fill is not None else item.get("fill")
    a = op * float(item.get("fill_opacity", 0.35) if fill_opacity is None else fill_opacity)
    mul = False
    if f:
        path()
        if a < 0.99 or multiply:
            sh.finish(color=None, fill=rgb_of(f), closePath=close, width=0, stroke_opacity=_MUL,
                      fill_opacity=min(max(a, 0.02), 1.0))
            mul = True
        else:
            sh.finish(color=None, fill=rgb_of(f), closePath=close, width=0)
    if stroke:
        path()
        sh.finish(color=rgb_of(item.get("color", "#d00000")), width=float(item.get("width", 1.0)), fill=None,
                  closePath=close, lineCap=cap, lineJoin=join, stroke_opacity=op)
    return mul


def _multiply(tp) -> None:
    """Gắn kiểu trộn Multiply cho ExtGState của bút dạ quang (nhận ra nhờ độ đậm nét "mã" _MUL)."""
    doc = tp.parent
    kind, val = doc.xref_get_key(tp.xref, "Resources")
    res, pre = (int(val.split()[0]), "") if kind == "xref" else (tp.xref, "Resources/")
    kind, val = doc.xref_get_key(res, pre + "ExtGState")
    if kind == "xref":
        res, pre = int(val.split()[0]), ""
        val = doc.xref_object(res)
    else:
        pre += "ExtGState/"
    for name in set(re.findall(r"/(fitzca%02d\d\d)" % round(_MUL * 100), val)):
        doc.xref_set_key(res, f"{pre}{name}/BM", "/Multiply")


def draw(tp: pymupdf.Page, item: dict, dx: float = 0.0, dy: float = 0.0, page_wh=None) -> None:
    """Vẽ một ghi chú lên trang tp (trang phủ theo chiều nhìn thấy), dời thêm (dx, dy)."""
    t = item["type"]
    P = lambda q: pymupdf.Point(q[0] + dx, q[1] + dy)                     # noqa: E731
    rgb = rgb_of(item.get("color", "#d00000"))
    op = float(item.get("opacity", 1.0))
    w = float(item.get("width", 1.0))
    page_wh = page_wh or (tp.rect.width, tp.rect.height)
    if t == "text":
        rows, pad, tw, th = text_layout(item)
        x, y = P(item["pts"][0])
        size = float(item.get("size", 12))
        if item.get("bg") or item.get("frame"):
            sh = tp.new_shape()
            sh.draw_rect(pymupdf.Rect(x, y, x + tw, y + th))
            sh.finish(color=rgb if item.get("frame") else None, width=max(size * 0.06, 0.6),
                      fill=(1, 1, 1) if item.get("bg") else None, stroke_opacity=op, fill_opacity=op)
            sh.commit()
        cy = y + pad
        for s, f, lw in rows:
            if s.strip():
                lh = size * LINE_H
                base = cy + (lh - (f.ascender - f.descender) * size) / 2 + f.ascender * size
                pdf_edit._write(tp, s, f, size, x + pad, base, rgb, op)
            cy += size * LINE_H
        return
    if t == "symbol":
        c = P(item["pts"][0])
        s = float(item.get("size", 14))
        r = s / 2
        kind = item.get("kind", "check")
        sh = tp.new_shape()
        if kind == "check":
            mul = _paint(sh, item, lambda: sh.draw_polyline([
                pymupdf.Point(c.x - r * 0.8, c.y), pymupdf.Point(c.x - r * 0.25, c.y + r * 0.6),
                pymupdf.Point(c.x + r * 0.85, c.y - r * 0.75)]), fill=False, close=False, cap=1, join=1)
        elif kind == "cross":
            k = r * 0.75

            def path():
                sh.draw_line(pymupdf.Point(c.x - k, c.y - k), pymupdf.Point(c.x + k, c.y + k))
                sh.draw_line(pymupdf.Point(c.x + k, c.y - k), pymupdf.Point(c.x - k, c.y + k))
            mul = _paint(sh, item, path, fill=False, close=False, cap=1)
        elif kind in ("circle", "dcircle"):
            mul = _paint(sh, item, lambda: sh.draw_circle(c, r))
            if kind == "dcircle":
                _paint(sh, item, lambda: sh.draw_circle(c, r * 0.62), fill=False)
        elif kind in ("triangle", "tri_down"):
            mul = _paint(sh, item, lambda: sh.draw_polyline(_tri(c, r, kind == "tri_down")), join=1)
        elif kind == "star":
            mul = _paint(sh, item, lambda: sh.draw_polyline(_star(c, r)), join=1)
        elif kind == "dot":
            mul = _paint(sh, item, lambda: sh.draw_circle(c, r * 0.55), fill=item.get("color", "#d00000"),
                         fill_opacity=1, stroke=False)
        else:                                                   # square
            mul = _paint(sh, item, lambda: sh.draw_rect(
                pymupdf.Rect(c.x - r * 0.85, c.y - r * 0.85, c.x + r * 0.85, c.y + r * 0.85)))
        sh.commit()
        if mul:
            _multiply(tp)
        label = (item.get("text") or "").strip()
        if label and kind not in ("check", "cross", "dot"):
            f = font_for(label, bold=True)
            cy = c.y + (r * 0.22 if kind == "triangle" else -r * 0.22 if kind == "tri_down" else 0)
            room = r * (0.95 if kind in ("triangle", "tri_down") else 1.25 if kind in ("circle", "square") else
                        0.8 if kind == "dcircle" else 0.75)
            z = pdf_edit._fit(f, label, r * (0.85 if kind in ("triangle", "tri_down") else 1.0), room)
            lw = f.text_length(label, fontsize=z)
            pdf_edit._write(tp, label, f, z, c.x - lw / 2, cy + (f.ascender + f.descender) * z / 2, rgb, op)
        return
    if t == "stamp":
        c = P(item["pts"][0])
        pdf_edit.draw_stamp(tp, item.get("kind", "box"), item.get("text", ""), item.get("date", ""),
                            item.get("bottom", ""), (c.x, c.y), float(item.get("size", 14)), rgb, op,
                            page_wh=page_wh, data=item.get("data"))
        return
    if t == "image":
        r = _rect(item)
        tp.insert_image(r + (dx, dy, dx, dy), stream=_image_with_opacity(item["data"], op), keep_proportion=False)
        return
    sh = tp.new_shape()
    mul = False
    if t == "rect":
        mul = _paint(sh, item, lambda: sh.draw_rect(_rect(item) + (dx, dy, dx, dy)))
    elif t == "ellipse":
        mul = _paint(sh, item, lambda: sh.draw_oval(_rect(item) + (dx, dy, dx, dy)))
    elif t == "cloud":
        arcs = cloud_arcs(_rect(item) + (dx, dy, dx, dy), float(item.get("arc", 4 * MM)))

        def path():
            for a, b, c_, d in arcs:
                sh.draw_bezier(a, b, c_, d)
        mul = _paint(sh, item, path, join=1)
    elif t in ("mark", "fill"):                                 # bút dạ quang, tô màu vùng: Multiply
        if t == "fill" and len(item["pts"]) < 3:
            return
        path = ((lambda: sh.draw_rect(_rect(item) + (dx, dy, dx, dy))) if t == "mark" else
                (lambda: sh.draw_polyline([P(q) for q in item["pts"]])))
        mul = _paint(sh, item, path, fill=item.get("color", "#ffe000"), fill_opacity=1, stroke=False,
                     multiply=True)
    elif t == "pen":
        pts = [P(q) for q in item["pts"]]
        if len(pts) == 1:
            pts.append(pymupdf.Point(pts[0].x + 0.01, pts[0].y))
        _paint(sh, item, lambda: sh.draw_polyline(pts), fill=False, close=False, cap=1, join=1)
    elif t == "line":
        p, q = P(item["pts"][0]), P(item["pts"][-1])
        heads = int(item.get("heads", 0))
        a, b = p, q
        tips = []
        if heads >= 1 and p.distance_to(q) > 0.5:
            tips.append(_arrow_head(p, q, w))
            b = tips[-1][3]
        if heads >= 2 and p.distance_to(q) > 0.5:
            tips.append(_arrow_head(q, p, w))
            a = tips[-1][3]
        _paint(sh, item, lambda: sh.draw_line(a, b), fill=False, close=False, cap=0 if heads else 1)
        for tip, l, rr, _ in tips:
            sh.draw_polyline([tip, l, rr])
            sh.finish(color=rgb, fill=rgb, width=w * 0.5, closePath=True, stroke_opacity=op, fill_opacity=op,
                      lineJoin=1)
    else:
        return
    sh.commit()
    if mul:
        _multiply(tp)


_scratch = {"doc": None, "n": 0}


def _scratch_page(w: float, h: float) -> pymupdf.Page:
    """Trang nháp để vẽ xem trước. Dùng chung một tài liệu: font Nhật (~14 MB) chỉ nhúng một lần, lần sau vẽ chữ
    gần như tức thì. Làm mới tài liệu sau 300 lần cho khỏi phình bộ nhớ. Chỉ gọi từ luồng giao diện."""
    if _scratch["doc"] is None or _scratch["n"] >= 300:
        if _scratch["doc"] is not None:
            _scratch["doc"].close()
        _scratch["doc"], _scratch["n"] = pymupdf.open(), 0
    _scratch["n"] += 1
    return _scratch["doc"].new_page(width=max(w, 1), height=max(h, 1))


def _drop(page: pymupdf.Page) -> None:
    page.parent.delete_page(page.number)


def render_png(item: dict, zoom: float, page_wh=(842.0, 595.0), clip: pymupdf.Rect | None = None):
    """Riêng một ghi chú thành ảnh PNG nền trong suốt (xem trước đúng như khi lưu): (png, Rect pt của ảnh)."""
    r = bbox(item, page_wh) + (-2, -2, 2, 2)
    if clip is not None:
        r = r & clip
        if r.is_empty:
            return None, r
    tp = _scratch_page(r.width, r.height)
    try:
        draw(tp, item, -r.x0, -r.y0, page_wh)
        pix = tp.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=True)
        return pix.tobytes("png"), r
    finally:
        _drop(tp)


def layer_png(items: list[dict], page_wh, zoom: float, clip: pymupdf.Rect) -> bytes:
    """Các ghi chú của một trang thành một ảnh PNG trong suốt cho vùng clip (pt) ở mức phóng zoom."""
    tp = _scratch_page(*page_wh)
    try:
        for it in items:
            draw(tp, it, page_wh=page_wh)
        return tp.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, alpha=True).tobytes("png")
    finally:
        _drop(tp)


def read(src, password: str | None = None) -> dict[int, list[dict]]:
    """Các ghi chú đã lưu (sửa lại được) trong file: {trang: [ghi chú…]}."""
    with pdf_edit.open_pdf(src, password) as doc:
        return {i: its for i in range(doc.page_count) if (its := pdf_edit.read_markups(doc, i))}


def strip_all(doc: pymupdf.Document) -> int:
    """Bỏ mọi lớp ghi chú sửa lại được (trong bộ nhớ) – để vẽ trang gốc khi đang sửa ghi chú."""
    return sum(pdf_edit.strip_markups(doc, i) for i in range(doc.page_count))


def apply(src, out, items_by_page: dict[int, list[dict]], *, password: str | None = None) -> dict:
    """Ghi các ghi chú (chỉ số trang từ 0) rồi lưu ra out (out có thể là chính src). Các ghi chú đã lưu trước đó
    (sửa lại được) được thay bằng đúng danh sách này: ghi chú bị xoá khỏi danh sách thì mất khỏi file."""
    doc = pdf_edit.open_pdf(src, password)
    try:
        removed = strip_all(doc)
        targets = sorted(i for i, its in items_by_page.items() if its and 0 <= i < doc.page_count)

        def paint(tp, _k, i):
            wh = (tp.rect.width, tp.rect.height)
            for it in items_by_page[i]:
                draw(tp, it, page_wh=wh)

        if targets:
            pdf_edit._overlay(doc, targets, paint, tags=lambda _k, i: items_by_page[i])
        n = sum(len(items_by_page[i]) for i in targets)
    except Exception:
        doc.close()
        raise
    return {"out": Path(out), "pages": len(targets), "items": n, "removed": removed,
            "size": pdf_edit._save(doc, out)}
