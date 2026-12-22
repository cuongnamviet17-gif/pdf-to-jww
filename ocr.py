"""Nhận lại chữ từ nét (OCR) cho PDF mà chữ đã bị in thành nét vẽ (vd in qua CubePDF: 0 ký tự chữ).

Dùng bộ OCR có sẵn của Windows 10/11 (Windows.Media.Ocr qua các gói winrt-*), tiếng Nhật.
Mỗi dòng nhận được thành một "span" chữ giống PyMuPDF trả về (toạ độ trang chưa xoay), gắn vào trang
(page.ocr_blocks). text_dict()/text_plain() gộp các span này với chữ thật của trang, nên các bước sau –
đọc tỉ lệ, khung tên, nhận kích thước, hiệu chỉnh độ dài, xuất chữ – chạy như với PDF bình thường.
"""
from __future__ import annotations

import asyncio
import re
import threading
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import NamedTuple

import numpy as np
import pymupdf

ZOOM = 5.0            # 360 dpi: chữ cao ~1,6 mm trên giấy vẫn ~23 điểm ảnh
THICKEN = 1           # làm dày nét 1 điểm ảnh: nét 0,08 mm quá mảnh, số 6 bị đọc thành 5
FINE = 8.0            # lượt đọc thêm ở 576 dpi (chữ Nhật nhiều nét: 電, 鋼…)
MAX_PX = 9990         # OCR của Windows nhận ảnh tối đa 10000 điểm ảnh mỗi chiều
SHORT = 12.0          # nét ngắn hơn (pt) mới có thể là nét chữ
_lock = threading.Lock()
_engine_cache: list = []
_cache: dict = {}     # (file, mtime, trang) -> [Line]
_CJK = re.compile(r"[　-ヿ㐀-鿿＀-￯]")
_KANJI = "㐀-鿿"
_DIGIT_FIX = str.maketrans({"D": "0", "O": "0", "o": "0", "Q": "0", "]": "1", "[": "1", "l": "1", "I": "1",
                            "|": "1", "?": "7"})
_NUMLIKE = re.compile(r"[\d?DOoQ\[\]lI|]{2,}")
# lỗi quen của chữ CAD nét đơn: 図 bị đọc thành 国 / 医, 電 thành 屯, 会 thành △, 州 thành 少Ⅱ, っ thành つ
_WORD_FIX = (("面国", "面図"), ("面医", "面図"), ("国面", "図面"), ("医面", "図面"), ("付国", "付図"), ("付医", "付図"),
             ("屯盤", "電盤"), ("△社", "会社"), ("少Ⅱ", "州"), ("めつき", "めっき"), ("ゝ、", "△"),
             ("変史", "変更"), ("害拊", "割付"), ("ビッチ", "ピッチ"), ("バネル", "パネル"), ("サイス:", "サイズ:"),
             ("百面サイ", "画面サイ"))
# đầu/cuối dòng: đường dẫn chú thích (leader) hay bị đọc thành \ / 、; gạch ngang đứng tách riêng cũng vậy
_JUNK = {"\\", "/", "、", "'", "`", ",", "Ⅱ", "~", "_"}
_DASH = {"ー", "-", "一", "－"}
# ký tự hiếm gặp trong bản vẽ – dòng đọc ra chúng nhiều khả năng là đọc sai
_ODD = set("Ⅱ?¥\\|`'~^")


@dataclass
class Line:
    text: str
    rect: pymupdf.Rect      # toạ độ trang đã xoay (pt), như hình hiển thị
    angle: int              # 0: chữ ngang; 90: chữ dọc đọc từ dưới lên
    boxes: list             # khung từng ký tự OCR đọc được (chỉ nét trong các khung này mới bị ẩn)
    color: int = 0          # RGB của nét chữ


def _engine():
    if not _engine_cache:
        eng = None
        try:
            from winrt.windows.globalization import Language
            from winrt.windows.media.ocr import OcrEngine
            for tag in ("ja", "ja-JP"):
                if OcrEngine.is_language_supported(Language(tag)):
                    eng = OcrEngine.try_create_from_language(Language(tag))
                    break
        except Exception:
            eng = None
        _engine_cache.append(eng)
    return _engine_cache[0]


def available() -> bool:
    """Có OCR tiếng Nhật của Windows không."""
    return _engine() is not None


def needs_ocr(page: pymupdf.Page, drawings: list) -> bool:
    """Trang gần như không có chữ nhưng có rất nhiều nét ngắn (nét chữ) – chữ đã bị in thành nét."""
    if len(page.get_text("text").strip()) >= 20:
        return False
    short = sum(1 for d in drawings if d["rect"].width < 12 and d["rect"].height < 12)
    return short > 300


def _ocr_image(gray: np.ndarray):
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.storage.streams import DataWriter

    async def run():
        dw = DataWriter()
        dw.write_bytes(np.ascontiguousarray(gray).tobytes())
        bmp = SoftwareBitmap.create_copy_from_buffer(dw.detach_buffer(), BitmapPixelFormat.GRAY8,
                                                     gray.shape[1], gray.shape[0])
        return await _engine().recognize_async(bmp)
    with _lock:
        return asyncio.run(run())


def _thicken(g: np.ndarray, k: int) -> np.ndarray:
    """Làm dày nét tối (lọc min k điểm ảnh)."""
    out = g.copy()
    h, w = g.shape
    for dy in range(-k, k + 1):
        for dx in range(-k, k + 1):
            if dx or dy:
                ys, yd = (slice(dy, h), slice(0, h - dy)) if dy >= 0 else (slice(0, h + dy), slice(-dy, h))
                xs, xd = (slice(dx, w), slice(0, w - dx)) if dx >= 0 else (slice(0, w + dx), slice(-dx, w))
                np.minimum(out[yd, xd], g[ys, xs], out=out[yd, xd])
    return out


def _clean(words: list[tuple[str, float, float]], height: float) -> str:
    """Ghép các chữ OCR trả về (chữ có giãn cách bị tách từng ký tự) thành một chuỗi; sửa lỗi quen của chữ số."""
    out = ""
    last = None
    for text, x0, x1 in words:
        if last is not None and x0 - last > 1.2 * height:        # khoảng trống thật (chữ CAD hay giãn cách)
            out += " "
        out += text
        last = x1
    out = out.replace(")(", "X").replace("）（", "X")              # X trong bóng trục

    def fix(m):                                                   # dãy gần như toàn số: D->0, ?->7, ]->1…
        s = m.group(0)
        if sum(c.isdigit() for c in s) < 0.5 * len(s):
            return s
        if len(s) > 2 and s[0] == "[" and s[-1] == "]":         # kích thước trong ngoặc vuông [1220]
            return "[" + s[1:-1].translate(_DIGIT_FIX) + "]"
        if s[0] == "D":                                           # thép gân D10, D13
            return "D" + s[1:].translate(_DIGIT_FIX)
        return s.translate(_DIGIT_FIX)
    # cạnh chữ số: う -> 5, 〇 -> 0, 。-> . (85〇, う0, PL4。5)
    out = re.sub(r"(?<=\d)[う〇]|[う〇](?=\d)", lambda m: "5" if m.group(0) == "う" else "0", out)
    out = re.sub(r"(?<=\d)。(?=\d)", ".", out)
    out = _NUMLIKE.sub(fix, out)
    for a, b in _WORD_FIX:
        out = out.replace(a, b)
    out = re.sub(r"[ユュ][こニ]ッ\s?ト", "ユニット", out)
    # gạch dài "ー" cạnh chữ Hán là chữ "一" (一式); "た" giữa các số ngày tháng là 7 (26・た24)
    out = re.sub(f"(?<=[{_KANJI}])ー|ー(?=[{_KANJI}])", "一", out)
    out = re.sub(r"(?<=[\d・])た(?=[\d・])", "7", out)
    out = re.sub(r"^[中Φ](?=\d)", "φ", out)                       # φ13 (đường kính) bị đọc thành 中13
    return out.strip()


def _trim(ws: list, h: float) -> list:
    """Bỏ "chữ" rác ở hai đầu dòng: đường dẫn chú thích đọc thành \\ / 、, gạch ngang đứng cách xa chữ."""
    def junk(i, j):         # ws[i] là rác? ws[j] là chữ bên cạnh
        t, r = ws[i]
        if t in _JUNK:
            return True
        o = ws[j][1]
        gap = max(o.x - (r.x + r.width), r.x - (o.x + o.width))
        return t in _DASH and gap > 0.5 * h
    while len(ws) > 1 and junk(0, 1):
        ws = ws[1:]
    while len(ws) > 1 and junk(-1, -2):
        ws = ws[:-1]
    return ws


def _line(ws: list, to_page, angle: int, src: str, sx: float = 1.0) -> dict | None:
    """Một dòng OCR từ các chữ (chuỗi, khung điểm ảnh): chuỗi, khung (toạ độ trang), khung từng ký tự, chiều cao
    ký tự / dòng (điểm ảnh). sx: ảnh bị kéo giãn ngang sx lần."""
    ws = sorted(ws, key=lambda x: x[1].x)
    if not ws:
        return None
    hs = sorted(r.height for _, r in ws)
    h = hs[len(hs) // 2]
    ws = _trim(ws, h * sx)
    words = [(t, r.x / sx, (r.x + r.width) / sx) for t, r in ws]
    x0 = min(r.x for _, r in ws)
    y0 = min(r.y for _, r in ws)
    x1 = max(r.x + r.width for _, r in ws)
    y1 = max(r.y + r.height for _, r in ws)
    text = _clean(words, h)
    if not re.search(r"[0-9A-Za-z]|" + _CJK.pattern, text):
        return None
    boxes = [to_page(r.x, r.y, r.x + r.width, r.y + r.height) for _, r in ws]
    # chỗ tách chữ (khoảng trống như _clean): để tách lại số bị lượt khác đọc dính (37.537.5 -> 37.5 37.5)
    cuts = [to_page(m, y0, m, y1) for (_, _, a1), (_, b0, _) in zip(words, words[1:]) if b0 - a1 > 1.2 * h
            for m in [(a1 + b0) / 2 * sx]]
    return dict(text=text, rect=to_page(x0, y0, x1, y1), boxes=boxes, h=h, line_h=y1 - y0, angle=angle, src=src,
                cuts=[c.tl for c in cuts])


def _lines_of(result, to_page, angle: int, src: str) -> list[dict]:
    """Các dòng trong một lượt OCR."""
    out = [_line([(w.text, w.bounding_rect) for w in ln.words], to_page, angle, src) for ln in result.lines]
    return [f for f in out if f]


def _gray(page: pymupdf.Page, zoom: float, clip=None) -> np.ndarray:
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, colorspace=pymupdf.csGRAY, alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w)


def _read(img: np.ndarray, zoom: float, angle: int, src: str, ox: float = 0.0, oy: float = 0.0) -> list[dict]:
    """Một lượt OCR ảnh img (độ phóng zoom, góc trên trái ở (ox, oy) trên trang hiển thị).

    angle 90: xoay ảnh 90° theo chiều kim đồng hồ để chữ dọc đọc từ dưới lên thành chữ ngang;
    điểm (x', y') của ảnh xoay ứng với (y', H - x') của ảnh gốc.
    """
    if angle == 0:
        out = _lines_of(_ocr_image(img), lambda x0, y0, x1, y1: pymupdf.Rect(
            ox + x0 / zoom, oy + y0 / zoom, ox + x1 / zoom, oy + y1 / zoom), 0, src)
    else:
        H = img.shape[0]
        out = _lines_of(_ocr_image(np.rot90(img, -1)), lambda x0, y0, x1, y1: pymupdf.Rect(
            ox + y0 / zoom, oy + (H - x1) / zoom, ox + y1 / zoom, oy + (H - x0) / zoom), 90, src)
    for f in out:                       # chiều cao chữ / dòng: điểm ảnh -> pt
        f["h"] /= zoom
        f["line_h"] /= zoom
    return out


def _strokes(page: pymupdf.Page, drawings: list) -> tuple[np.ndarray, list]:
    """Các nét ngắn (có thể là nét chữ): khung theo toạ độ trang hiển thị xếp theo x0, và nét tương ứng."""
    m = page.rotation_matrix
    short = [d for d in drawings if max(d["rect"].width, d["rect"].height) < SHORT]
    a = np.array([tuple(d["rect"] * m) for d in short], float).reshape(-1, 4)
    order = np.argsort(a[:, 0], kind="stable")
    return a[order], [short[i] for i in order]


def _residual(g: np.ndarray, zoom: float, rects: np.ndarray) -> np.ndarray:
    """Ảnh trang chỉ giữ chỗ các nét chữ chưa đọc được (tô trắng phần còn lại): bỏ vòng bóng trục, đường dẫn,
    gạch chân và chữ đã đọc – chữ bị che lấp được đọc riêng."""
    keep = np.zeros(g.shape, bool)
    h, w = g.shape
    for x0, y0, x1, y1 in np.rint(rects * zoom + (-2, -2, 2, 2)).astype(int):
        keep[max(y0, 0):min(y1, h), max(x0, 0):min(x1, w)] = True
    return np.where(keep, g, np.uint8(255))


class _Box(NamedTuple):
    """Khung chữ trong ảnh ghép (cùng dạng bounding_rect của OCR)."""
    x: float
    y: float
    width: float
    height: float


def _components(mask: np.ndarray) -> np.ndarray:
    """Đánh số vùng liên thông (8 hướng) của ảnh nhị phân theo từng đoạn chạy trên mỗi hàng; 0 = nền."""
    parent: list[int] = [0]

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    runs = []
    prev: list = []
    pad = np.zeros(1, np.int8)
    for y in range(mask.shape[0]):
        row = mask[y]
        if not row.any():
            prev = []
            continue
        d = np.diff(np.concatenate((pad, row.view(np.int8), pad)))
        cur = []
        j = 0
        for s0, e0 in zip(np.nonzero(d == 1)[0].tolist(), np.nonzero(d == -1)[0].tolist()):
            rid = len(parent)
            parent.append(rid)
            while j < len(prev) and prev[j][1] < s0:     # đoạn hàng trên kết thúc trước s0 - 1: không chạm
                j += 1
            k = j
            while k < len(prev) and prev[k][0] <= e0:
                ra, rb = find(rid), find(prev[k][2])
                if ra != rb:
                    parent[ra] = rb
                k += 1
            cur.append((s0, e0, rid))
            runs.append((y, s0, e0, rid))
        prev = cur
    lab = np.zeros(mask.shape, np.int32)
    for y, s0, e0, rid in runs:
        lab[y, s0:e0] = find(rid)
    return lab


def _clusters(rects: np.ndarray, gx: float, gy: float, cell: float = 0.5) -> list[np.ndarray]:
    """Gom các khung nét cách nhau ≤ gx theo chiều ngang, ≤ gy theo chiều dọc thành cụm (chỉ số nét mỗi cụm)."""
    if not len(rects):
        return []
    x0, y0 = rects[:, 0].min() - gx, rects[:, 1].min() - gy
    g = np.floor((rects - (x0, y0, x0, y0) + (-gx / 2, -gy / 2, gx / 2, gy / 2)) / cell).astype(int)
    mask = np.zeros((g[:, 3].max() + 2, g[:, 2].max() + 2), bool)
    for a0, b0, a1, b1 in g.tolist():
        mask[b0:b1 + 1, a0:a1 + 1] = True
    lab = _components(mask)
    cx = ((g[:, 0] + g[:, 2]) // 2)
    cy = ((g[:, 1] + g[:, 3]) // 2)
    ids = lab[cy, cx]
    order = np.argsort(ids, kind="stable")
    cuts = np.nonzero(np.diff(ids[order]))[0] + 1
    return np.split(order, cuts)


def _text_lines(rects: np.ndarray, glyphs: list[np.ndarray], med: float, angle: int) -> list[np.ndarray]:
    """Nối các ký tự (cụm nét sát nhau) cùng hàng thành dòng chữ: chồng nhau ≥ 1/2 chiều cao, cỡ gần bằng nhau,
    cách nhau ≤ 1,3 lần chiều cao (chữ CAD hay giãn cách: 姿 図, X 1). angle 90: dòng chữ dọc."""
    r = rects if angle == 0 else rects[:, [1, 0, 3, 2]]          # chữ dọc: đổi trục, dòng chạy theo x
    box = np.array([(r[g, 0].min(), r[g, 1].min(), r[g, 2].max(), r[g, 3].max()) for g in glyphs], float)
    h = box[:, 3] - box[:, 1]
    ok = np.nonzero((h >= 0.4 * med) & (h <= 3 * med))[0]
    ok = ok[np.argsort(box[ok, 0], kind="stable")]
    parent = {int(i): int(i) for i in ok}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    B = box.tolist()
    for a, i in enumerate(ok.tolist()):
        x0, y0, x1, y1 = B[i]
        hi = y1 - y0
        for j in ok[a + 1:].tolist():
            u0, v0, u1, v1 = B[j]
            hj = v1 - v0
            if u0 - x1 > 1.3 * max(hi, 3 * med):            # xếp theo x0: các ký tự sau còn xa hơn
                break
            if u0 - x1 <= 1.3 * max(hi, hj) and min(y1, v1) - max(y0, v0) >= 0.5 * min(hi, hj) \
                    and max(hi, hj) <= 1.6 * min(hi, hj):
                ra, rb = find(i), find(j)
                if ra != rb:
                    parent[ra] = rb
    lines: dict = {}
    for i in ok.tolist():
        lines.setdefault(find(i), []).append(glyphs[i])
    return [np.concatenate(v) for v in lines.values()]


def _segments(paths: list, m: pymupdf.Matrix) -> np.ndarray:
    """Các đoạn thẳng (x0, y0, x1, y1) của nét, toạ độ trang hiển thị; đường cong chia thành 8 đoạn."""
    out = []
    for d in paths:
        for it in d["items"]:
            if it[0] == "l":
                pts = [it[1] * m, it[2] * m]
            elif it[0] == "c":
                p0, p1, p2, p3 = (np.array(tuple(q * m)) for q in it[1:5])
                t = np.linspace(0, 1, 9)[:, None]
                pts = (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t ** 2 * p2 + t ** 3 * p3
            else:                                   # "re" / "qu"
                q = (it[1].quad if it[0] == "re" else it[1]) * m
                pts = [q.ul, q.ur, q.lr, q.ll, q.ul]
            pts = np.array([tuple(p) for p in pts], float)
            out.extend(np.hstack([pts[:-1], pts[1:]]).tolist())
    return np.array(out, float).reshape(-1, 4)


def _raster(segs: np.ndarray, shape: tuple) -> np.ndarray:
    """Vẽ các đoạn thẳng (toạ độ điểm ảnh) nét 1 điểm ảnh lên nền trắng."""
    img = np.full(shape, 255, np.uint8)
    if not len(segs):
        return img
    x0, y0, x1, y1 = segs.T
    n = np.ceil(np.hypot(x1 - x0, y1 - y0) * 2).astype(int) + 2
    k = np.repeat(np.arange(len(segs)), n)
    t = (np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)) / np.repeat(n - 1, n)
    xs = np.clip(np.rint(x0[k] + (x1 - x0)[k] * t).astype(int), 0, shape[1] - 1)
    ys = np.clip(np.rint(y0[k] + (y1 - y0)[k] * t).astype(int), 0, shape[0] - 1)
    img[ys, xs] = 0
    return img


# đọc riêng cụm nét còn sót: ảnh kéo giãn ngang (font CAD hẹp – "X1" trong bóng trục, 塔時計 – OCR không đọc được
# ở tỉ lệ thật); chữ Hán to (姿 図) thì không kéo giãn mới đọc được.
# (điểm ảnh/pt theo chiều đọc, điểm ảnh/pt theo chiều cao chữ, độ dày nét điểm ảnh)
STRETCH = ((12.0, 6.0, 2), (12.0, 6.0, 3), (16.0, 8.0, 3), (8.0, 8.0, 3), (6.0, 6.0, 3))
_MOSAIC_W = 2500      # ảnh ghép hẹp: mỗi hàng ít cụm, OCR tách dòng ổn định hơn


def _bold(img: np.ndarray, px: int) -> np.ndarray:
    """Nét 1 điểm ảnh -> px điểm ảnh (2: lọc min 2×2, 3: lọc min 3×3)."""
    if px >= 3:
        return _thicken(img, (px - 1) // 2)
    if px == 2:
        out = img.copy()
        np.minimum(out[:, 1:], img[:, :-1], out=out[:, 1:])
        np.minimum(out[1:], out[:-1].copy(), out=out[1:])
        return out
    return img


def _mosaic(items: list, angle: int, zx: float, zy: float, k: int, pad: float, src: str) -> list[dict]:
    """Ghép các cụm nét (x0, y0, x1, y1, đoạn thẳng) thành ảnh, cách nhau pad (pt); OCR; mỗi dòng tách theo cụm.

    angle 90: cụm chữ dọc đọc từ dưới lên được vẽ xoay thành chữ ngang (u = y1 - y, v = x - x0)."""
    out: list[dict] = []
    cells: list = []
    X = Y = row = 0

    def flush():
        if not cells:
            return
        H = max(c[1] + c[3] for c in cells)
        segs = []
        for cx, cy, _, _, (x0, y0, x1, y1, s) in cells:
            if angle == 0:
                u0, v0, u1, v1 = s[:, 0] - x0, s[:, 1] - y0, s[:, 2] - x0, s[:, 3] - y0
            else:
                u0, v0, u1, v1 = y1 - s[:, 1], s[:, 0] - x0, y1 - s[:, 3], s[:, 2] - x0
            segs.append(np.column_stack([cx + (pad + u0) * zx, cy + (pad + v0) * zy,
                                         cx + (pad + u1) * zx, cy + (pad + v1) * zy]))
        img = _bold(_raster(np.vstack(segs), (H, _MOSAIC_W)), k)
        boxes = np.array([(c[0], c[1], c[0] + c[2], c[1] + c[3]) for c in cells], float)
        # mỗi cụm là một dòng chữ: gom các chữ OCR theo cụm (OCR hay tách chữ giãn cách như 姿 図 thành hai dòng),
        # rồi tách hàng nếu cụm có hai dòng
        by_cell: dict = {}
        for ln in _ocr_image(img).lines:
            for w in ln.words:
                r = w.bounding_rect
                mx, my = r.x + r.width / 2, r.y + r.height / 2
                hit = np.nonzero((boxes[:, 0] <= mx) & (mx < boxes[:, 2]) & (boxes[:, 1] <= my) & (my < boxes[:, 3]))[0]
                if len(hit):
                    by_cell.setdefault(int(hit[0]), []).append((w.text, _Box(r.x, r.y, r.width, r.height)))
        for ci, words in by_cell.items():
            cx, cy, _, _, (x0, y0, x1, y1, _) = cells[ci]

            def to_page(a0, b0, a1, b1, cx=cx, cy=cy, x0=x0, y0=y0, y1=y1):
                u0, u1 = (a0 - cx) / zx - pad, (a1 - cx) / zx - pad
                v0, v1 = (b0 - cy) / zy - pad, (b1 - cy) / zy - pad
                if angle == 0:
                    return pymupdf.Rect(x0 + u0, y0 + v0, x0 + u1, y0 + v1)
                return pymupdf.Rect(x0 + v0, y1 - u1, x0 + v1, y1 - u0)
            rows: list[list] = []
            for w in sorted(words, key=lambda w: w[1].y + w[1].height / 2):
                c = w[1].y + w[1].height / 2
                if rows and abs(c - rows[-1][0]) < 0.5 * w[1].height:
                    rows[-1][1].append(w)
                else:
                    rows.append([c, [w]])
            for _, ws in rows:
                f = _line(ws, to_page, angle, src, sx=zx / zy)
                if f:
                    f["h"] /= zy
                    f["line_h"] /= zy
                    out.append(f)
        cells.clear()

    for it in items:
        x0, y0, x1, y1 = it[:4]
        lu, lv = (x1 - x0, y1 - y0) if angle == 0 else (y1 - y0, x1 - x0)
        cw, ch = int((lu + 2 * pad) * zx) + 1, int((lv + 2 * pad) * zy) + 1
        if cw > _MOSAIC_W:
            continue
        if X + cw > _MOSAIC_W:
            X, Y, row = 0, Y + row, 0
        if Y + ch > MAX_PX:
            flush()
            X = Y = row = 0
        cells.append((X, Y, cw, ch, it))
        X, row = X + cw, max(row, ch)
    flush()
    return out


def _leftovers(page: pymupdf.Page, strokes: np.ndarray, paths: list, rest: np.ndarray, med: float) -> list[dict]:
    """Đọc riêng các cụm nét giống chữ chưa đọc được (cao cỡ một dòng chữ, ít nhất 2 nét), ảnh kéo giãn ngang."""
    def circle(d):          # vòng tròn nhỏ quanh số (①, bóng chi tiết): không phải nét chữ, bỏ để đọc số bên trong
        r, its = d["rect"], d["items"]
        return len(its) >= 4 and all(it[0] == "c" for it in its) and r.height > 0 and \
            0.85 <= r.width / r.height <= 1.15
    idx = np.array([i for i in np.nonzero(rest)[0] if not circle(paths[i])], int)
    if not len(idx):
        return []
    rects = strokes[idx]
    m = page.rotation_matrix
    items: dict = {0: [], 90: []}
    glyphs = _clusters(rects, 0.3 * med, 0.3 * med)
    for angle in (0, 90):
        for grp in _text_lines(rects, glyphs, med, angle):
            if len(grp) < 2:
                continue
            r = rects[grp]
            x0, y0, x1, y1 = r[:, 0].min(), r[:, 1].min(), r[:, 2].max(), r[:, 3].max()
            lu, lv = (x1 - x0, y1 - y0) if angle == 0 else (y1 - y0, x1 - x0)
            if 0.5 * med <= lv <= 3 * med and 0.3 * med <= lu <= 60 * med and (lu >= 0.75 * lv or angle == 0):
                items[angle].append((x0, y0, x1, y1, _segments([paths[idx[i]] for i in grp], m)))
    out = []
    for angle, its in items.items():
        if its:
            for zx, zy, k in STRETCH:
                out += _mosaic(its, angle, zx, zy, k, 1.5 * med, f"cell{zx:g}x{zy:g}k{k}")
    return out


def _inside(strokes: np.ndarray, boxes, pad: float = 0.6) -> set:
    """Chỉ số các nét nằm trọn trong một trong các khung."""
    out: set = set()
    if not len(strokes):
        return out
    xs = strokes[:, 0]
    for b in boxes:
        i0, i1 = np.searchsorted(xs, b.x0 - pad), np.searchsorted(xs, b.x1 + pad, side="right")
        s = strokes[i0:i1]
        idx = np.nonzero((s[:, 1] >= b.y0 - pad) & (s[:, 2] <= b.x1 + pad) & (s[:, 3] <= b.y1 + pad))[0]
        out.update((idx + i0).tolist())
    return out


def _numeric(text: str) -> bool:
    al = [c for c in text if c.isalnum()]
    return bool(al) and sum(c.isdigit() for c in al) >= 0.6 * len(al)


_SIG = re.compile(r"[0-9A-Za-z]|" + _CJK.pattern)


def _garbage(text: str) -> bool:
    """Các "chữ" lẻ cách quãng (事 事 物, 4 物): ký hiệu bu lông, nét gạch chéo bị đọc thành chữ."""
    toks = text.split()
    return len(toks) >= 2 and 2 * sum(len(t) == 1 for t in toks) >= len(toks) and not _numeric(text)


def _confirmed(f: dict, found: list[dict]) -> bool:
    """Một lượt khác cũng đọc ra (gần như) cùng chữ ở cùng chỗ."""
    a = re.sub(r"\s", "", f["text"])
    for o in found:
        if o["src"] == f["src"] or o["angle"] != f["angle"]:
            continue
        if (o["rect"] & f["rect"]).get_area() < 0.5 * min(o["rect"].get_area(), f["rect"].get_area()):
            continue
        if SequenceMatcher(None, a, re.sub(r"\s", "", o["text"])).ratio() >= 0.6:
            return True
    return False


def _rare(c: str) -> bool:
    """Ký tự ít gặp trong bản vẽ: ký tự lạ (Ⅱ ? ¥ …) hoặc chữ Hán ngoài JIS cấp 1 (喆, 凵…) – thường là đọc sai."""
    if c in _ODD:
        return True
    if not ("㐀" <= c <= "鿿"):
        return False
    try:
        return c.encode("cp932") >= bytes((0x98, 0x9F))      # JIS cấp 1: 0x889F–0x9872 (Shift-JIS)
    except UnicodeEncodeError:
        return True


def _trusted(f: dict, found: list[dict]) -> bool:
    """Lượt làm dày và khung tên giữ như trước; các lượt khác chỉ nhận dòng không phải rác, dòng 1 ký tự hoặc có
    chữ hiếm phải được lượt khác xác nhận."""
    if f["src"] in ("title", "title-thick"):
        return True
    if _implausible(f["text"]):
        return False
    if f["src"] == "thick":
        return True
    if _garbage(f["text"]):
        return False
    if len(_SIG.findall(f["text"])) >= 2 and not any(map(_rare, f["text"])):
        return True
    return _confirmed(f, found)


# nét kẻ, ký hiệu (bu lông, mũi tên, gạch chéo) hay bị đọc thành các chữ toàn nét thẳng này
_SHAPES = set("一二三丁下上十工土士王口日田目〇ロコユヨエニこEFTLIl|ー-=")
_UNIT = re.compile(r"[A-Z]{1,3}\d+[A-Za-z]?|\d+")
_PUNCT = set("・:：;'`\"^_|\\/、。,.~-ー=")


def _implausible(text: str) -> bool:
    """Dòng ngắn gần như toàn chữ "nét thẳng" (下丁, 〇〇, こEヨ三王三) hoặc nhiều dấu hơn chữ (に・・当, :コE:C:)."""
    s = re.sub(r"\s", "", text)
    sig = _SIG.findall(s)
    if not sig:
        return True
    if not _numeric(s) and sum(c in _PUNCT for c in s) > 0.4 * len(s):
        return True
    shape = sum(c in _SHAPES for c in sig)
    return shape * 2 > len(sig) and (len(sig) <= 4 or shape >= 0.8 * len(sig)) and not _UNIT.fullmatch(s)


def _cell_ok(f: dict, found: list[dict]) -> bool:
    """Dòng đọc từ cụm nét còn sót: không rác, không chữ hiếm, và lượt khác đọc giống hệt (2 lượt nếu chỉ một
    ký tự – phải là chữ/số Latin như bóng trục A, 1; một chữ Hán lẻ thường là ký hiệu bu lông, mũi tên…).
    Mỗi cụm là một dòng chữ theo hình học nên hai chữ giãn cách (tiêu đề 姿 図) vẫn nhận."""
    text = f["text"]
    if len(text.split()) > 2 and _garbage(text) or any(map(_rare, text)) or _implausible(text):
        return False
    sig = _SIG.findall(text)
    if not sig or len(sig) == 1 and _CJK.match(sig[0]):
        return False
    key = _key(text)
    votes = {o["src"] for o in found if o["src"] != f["src"] and _key(o["text"]) == key and _overlap(f, o)}
    return len(votes) >= (1 if len(sig) >= 2 else 2)


def _key(text: str) -> str:
    return re.sub(r"\s", "", text)


def _overlap(f: dict, o: dict, k: float = 0.5) -> bool:
    return o["angle"] == f["angle"] and         (o["rect"] & f["rect"]).get_area() >= k * min(o["rect"].get_area(), f["rect"].get_area())


def _score(f: dict, found: list[dict]) -> float:
    """Dòng tốt = phủ được nhiều nét chữ và được nhiều lượt đọc giống hệt; ký tự hiếm thường là đọc sai.
    Hoà nhau: số theo lượt làm dày (lượt không làm dày hay đọc 6 thành 5), chữ theo lượt không làm dày."""
    n = len(f["hit"]) or 0.1 * len(f["text"])
    key = _key(f["text"])
    votes = {o["src"] for o in found if o["src"] != f["src"] and _key(o["text"]) == key and _overlap(f, o)}
    thick = f["src"].endswith("thick")
    tie = 1.001 if thick == _numeric(f["text"]) else 1.0
    return n * (1 + 0.1 * len(votes)) * 0.85 ** sum(map(_rare, f["text"])) * tie


_DIGITS = re.compile(r"\d+")


def _vote_digits(f: dict, found: list[dict]) -> str:
    """Các nhóm chữ số của dòng: lấy theo đa số các lượt đọc cùng chỗ có cùng số nhóm và độ dài nhóm
    (hoà thì giữ của dòng được chọn)."""
    text = f["text"]
    runs = _DIGITS.findall(text)
    if not runs:
        return text
    shape = [len(r) for r in runs]
    alts = {f["src"]: runs}
    for o in found:
        if o["src"] not in alts and _overlap(f, o):
            oruns = _DIGITS.findall(o["text"])
            if [len(r) for r in oruns] == shape:
                alts[o["src"]] = oruns
    best = []
    for i, r in enumerate(runs):
        cnt: dict = {}
        for v in alts.values():
            cnt[v[i]] = cnt.get(v[i], 0) + 1
        top = max(cnt.values())
        best.append(r if cnt[r] == top else max(cnt, key=cnt.get))
    it = iter(best)
    return _DIGITS.sub(lambda m: next(it), text)


def _split_numbers(f: dict, text: str, found: list[dict]) -> str:
    """Số đọc dính liền (37.537.5, 38020) nhưng lượt khác thấy khoảng trống ở giữa: tách lại tại vị trí đó
    (ước theo độ rộng ký tự đều)."""
    if " " in text or not _numeric(text) or len(text) < 3:
        return text
    best = max((o for o in found if o is not f and o.get("cuts") and _overlap(f, o) and
                all(re.search(r"\d|\?", t) for t in o["text"].split())),
               key=lambda o: len(o["cuts"]), default=None)
    if best is None:
        return text
    r = f["rect"]
    cuts = []
    for c in best["cuts"]:
        t = (c.x - r.x0) / max(r.width, 1e-6) if f["angle"] == 0 else (r.y1 - c.y) / max(r.height, 1e-6)
        i = round(t * len(text))
        # cắt ở chỗ gần nhất mà hai bên đều là số hợp lệ (ưu tiên 1 chữ số thập phân: 37.5|37.5, không 37.53|7.5)
        for pat in (_NUM1, _NUMTOK):
            ok = [j for j in range(i - 2, i + 3) if 0 < j < len(text) and
                  pat.fullmatch(text[(cuts[-1] if cuts else 0):j]) and pat.fullmatch(text[j:].split(" ")[0])]
            if ok:
                cuts.append(min(ok, key=lambda j: abs(j - i)))
                break
    for j in sorted(cuts, reverse=True):
        text = text[:j] + " " + text[j:]
    return text


_NUM1 = re.compile(r"\d+(?:\.\d)?")
_NUMTOK = re.compile(r"[\[(]?[A-Za-zφ]?\d+(?:\.\d+)?[\])]?")


def _select(found: list[dict], strokes: np.ndarray) -> list[dict]:
    """Chọn dòng từ các lượt OCR: điểm cao hơn thắng; dòng trùng (chung nét / chồng khung) bị bỏ."""
    for f in found:
        if "hit" not in f:
            f["hit"] = _inside(strokes, f["boxes"])
    found = sorted(found, key=lambda f: _score(f, found), reverse=True)
    chosen: list[dict] = []
    for f in found:
        rect, hit = f["rect"], f["hit"]
        if any(len(hit & c["hit"]) > 0.3 * min(len(hit), len(c["hit"])) if hit and c["hit"] else
               (rect & c["rect"]).get_area() > 0.4 * min(rect.get_area(), c["rect"].get_area()) for c in chosen):
            continue
        chosen.append(f)
    return chosen


def _passes(page: pymupdf.Page, g: np.ndarray, z: float) -> list[dict]:
    """Các lượt OCR cả trang (ảnh g, độ phóng z): làm dày (đọc số tốt) và không làm dày (đọc chữ Nhật tốt),
    ngang và dọc; một lượt ngang độ phân giải cao hơn; khung tên ở 720 dpi."""
    W, Hp = page.rect.width, page.rect.height
    gt = _thicken(g, THICKEN)
    found = []
    for angle in (0, 90):
        found += _read(gt, z, angle, "thick")
        found += _read(g, z, angle, "plain")
    del gt
    zf = min(FINE, MAX_PX / max(W, Hp))
    if zf > 1.3 * z:
        found += _read(_gray(page, zf), zf, 0, "fine")
    # khung tên (góc phải dưới): chữ nhỏ (tỉ lệ 1/5, tên bản vẽ); chữ khung tên thường nét dày hơn
    clip = pymupdf.Rect(W * 0.55, Hp * 0.82, W, Hp)
    z2 = min(ZOOM * 2, MAX_PX / max(clip.width, clip.height))
    g2 = _gray(page, z2, clip)
    found += _read(g2, z2, 0, "title", clip.x0, clip.y0)
    found += _read(_thicken(g2, THICKEN), z2, 0, "title-thick", clip.x0, clip.y0)
    return found


def recognize(page: pymupdf.Page, drawings: list) -> list[Line]:
    """OCR cả trang qua nhiều lượt, chọn dòng tốt nhất cho mỗi chỗ chữ; rồi đọc riêng những nét chữ còn sót."""
    z = min(ZOOM, MAX_PX / max(page.rect.width, page.rect.height))
    g = _gray(page, z)
    found = _passes(page, g, z)
    if not found:
        return []
    # chữ nằm sai hướng ở mỗi lượt cho ra dòng "cao" bất thường (ký tự xếp chồng) -> bỏ (trừ khung tên: chữ to)
    hs = sorted(f["h"] for f in found if f["src"] == "thick")
    med = hs[len(hs) // 2] if hs else 1.0

    def usable(lines):
        lines = [f for f in lines if f["src"].startswith("title") or
                 (f["line_h"] <= 1.8 * med and f["h"] <= 2.2 * med)]
        return [f for f in lines if _trusted(f, lines)]
    keep = usable(found)
    strokes, paths = _strokes(page, drawings)
    chosen = _select(keep, strokes)

    def leftover():
        done = set().union(*(f["hit"] for f in chosen)) if chosen else set()
        return np.array([i not in done for i in range(len(strokes))], bool)
    # ảnh chỉ còn những nét chữ chưa đọc được (chữ cạnh đường dẫn / gạch chân, ký hiệu cao độ ▽GL…)
    rest = leftover()
    if rest.any():
        r = _residual(g, z, strokes[rest])
        more = []
        for angle in (0, 90):
            more += _read(_thicken(r, THICKEN), z, angle, "rest-thick")
            more += _read(r, z, angle, "rest")
        keep += usable(more)
        chosen = _select(keep, strokes)
        rest = leftover()
    # cuối cùng: từng cụm nét giống chữ còn sót, ảnh kéo giãn ngang (chữ trong bóng trục X1, Y2…)
    if rest.any():
        cells = _leftovers(page, strokes, paths, rest, med)      # cỡ cụm đã giới hạn ≤ 3 lần cỡ chữ
        keep += [f for f in cells if _cell_ok(f, cells)]
        chosen = _select(keep, strokes)
    lines = [ln for f in chosen for ln in _split_line(
        Line(_split_numbers(f, _vote_digits(f, keep), keep), f["rect"], f["angle"], f["boxes"]))]
    _colors(page, drawings, lines)
    return lines


def _split_line(ln: Line) -> list[Line]:
    """Dòng gồm nhiều số kích thước cách quãng (380 20, 20 450) -> mỗi số một chữ riêng để nhận kích thước;
    khung chia theo số ký tự."""
    toks = ln.text.split(" ")
    if len(toks) < 2 or not all(_NUMTOK.fullmatch(t) and sum(c.isdigit() for c in t) >= 2 for t in toks):
        return [ln]
    r, n = ln.rect, len(ln.text)
    out, pos = [], 0
    for t in toks:
        a, b = pos / n, (pos + len(t)) / n
        pos += len(t) + 1
        if ln.angle == 0:
            sub = pymupdf.Rect(r.x0 + a * r.width, r.y0, r.x0 + b * r.width, r.y1)
        else:                                   # đọc từ dưới lên
            sub = pymupdf.Rect(r.x0, r.y1 - b * r.height, r.x1, r.y1 - a * r.height)
        boxes = [x for x in ln.boxes if (x.tl + x.br) / 2 in sub] or [sub]
        out.append(Line(t, sub, ln.angle, boxes, ln.color))
    return out


def _colors(page: pymupdf.Page, drawings: list, lines: list[Line]):
    """Màu chữ = màu nét chiếm đa số trong khung chữ."""
    if not drawings or not lines:
        return
    m = page.rotation_matrix
    rects = np.array([tuple(d["rect"] * m) for d in drawings if d.get("color") is not None])
    cols = [d["color"] for d in drawings if d.get("color") is not None]
    if not len(rects):
        return
    for ln in lines:
        r = ln.rect
        idx = np.nonzero((rects[:, 0] >= r.x0 - 1) & (rects[:, 1] >= r.y0 - 1) &
                         (rects[:, 2] <= r.x1 + 1) & (rects[:, 3] <= r.y1 + 1))[0]
        if len(idx):
            votes: dict = {}
            for i in idx:
                c = tuple(round(v * 255) for v in cols[i][:3])
                votes[c] = votes.get(c, 0) + 1
            rgb = max(votes, key=votes.get)
            ln.color = rgb[0] << 16 | rgb[1] << 8 | rgb[2]


def _blocks(page: pymupdf.Page, lines: list[Line]) -> list[dict]:
    """Các dòng OCR theo định dạng page.get_text("dict") (toạ độ trang chưa xoay)."""
    derot = page.derotation_matrix
    o = pymupdf.Point(0, 0) * derot
    blocks = []
    for ln in lines:
        r = ln.rect
        cjk = bool(_CJK.search(ln.text))
        if ln.angle == 0:
            h = r.height
            em = h / (0.88 if cjk else 0.72)
            origin = pymupdf.Point(r.x0, r.y1 - (0.12 * em if cjk else 0.0))
            d = pymupdf.Point(1, 0)
        else:                                   # đọc từ dưới lên: chân chữ ở cạnh phải
            h = r.width
            em = h / (0.88 if cjk else 0.72)
            origin = pymupdf.Point(r.x1 - (0.12 * em if cjk else 0.0), r.y1)
            d = pymupdf.Point(0, -1)
        dd = d * derot - o
        bbox = r * derot
        span = dict(text=ln.text, bbox=tuple(bbox), origin=tuple(origin * derot), size=em, color=ln.color,
                    font="OCR", flags=0, ascender=0.88, descender=-0.12,
                    ocr_boxes=[tuple(b * derot) for b in ln.boxes])
        blocks.append(dict(type=0, bbox=tuple(bbox), lines=[dict(bbox=tuple(bbox), dir=(dd.x, dd.y), wmode=0,
                                                                 spans=[span])]))
    return blocks


def attach(page: pymupdf.Page, drawings: list | None = None, source=None) -> int:
    """OCR trang nếu chữ đã bị in thành nét; gắn kết quả vào page.ocr_blocks. Trả về số dòng chữ nhận được.

    drawings: page.get_drawings() nếu đã có (None = tự đọc khi cần).
    source: đường dẫn file để ghi nhớ kết quả (khung xem, ảnh thu nhỏ và bộ chuyển đổi dùng chung).
    """
    if getattr(page, "ocr_blocks", None) is not None:
        return len(page.ocr_blocks)
    if len(page.get_text("text").strip()) >= 20 or not available():     # có chữ thật: không cần OCR
        return 0
    if drawings is None:
        drawings = page.get_drawings()
    if not needs_ocr(page, drawings):
        return 0
    key = None
    if source:
        p = Path(source)
        key = (str(p.resolve()), p.stat().st_mtime, page.number)
    lines = _cache.get(key) if key else None
    if lines is None:
        lines = recognize(page, drawings)
        if key:
            _cache[key] = lines
    page.ocr_blocks = _blocks(page, lines)
    return len(lines)


def text_dict(page: pymupdf.Page, kind: str = "dict", **kw) -> dict:
    """page.get_text("dict") (hoặc "rawdict": có từng ký tự) kèm các dòng OCR (nếu có – span của OCR có "text")."""
    d = page.get_text(kind, **kw)
    extra = getattr(page, "ocr_blocks", None)
    if extra:
        d["blocks"] = list(d["blocks"]) + extra
    return d


def text_plain(page: pymupdf.Page) -> str:
    """page.get_text("text") kèm các dòng OCR (nếu có)."""
    s = page.get_text("text")
    extra = getattr(page, "ocr_blocks", None)
    if extra:
        s += "\n" + "\n".join(sp["text"] for b in extra for ln in b["lines"] for sp in ln["spans"])
    return s
