"""Dịch trang tài liệu (sách, giáo trình, tài liệu scan…): mỗi đoạn văn được dịch cả đoạn và ghi lại vào đúng khung
của đoạn đó, tự ngắt dòng và thu cỡ chữ cho vừa.

Bản vẽ có chữ ngắn, rời rạc nên dịch từng dòng (translate.page_items). Trang tài liệu thì một câu tiếng Nhật trải qua
nhiều dòng – dịch từng dòng ra câu cụt – nên các dòng được gộp lại thành đoạn trước khi dịch.

Trang scan (một ảnh phủ cả trang): chữ được đọc lại bằng OCR tiếng Nhật của Windows. Lớp chữ ẩn có sẵn trong file
không dùng: máy scan hay OCR sai ngôn ngữ (sách scan bằng máy LANIER + Acrobat: chữ Nhật thành "l\\iJ(1f~ff~m!tt1…").
"""
from __future__ import annotations

import re
import statistics

import pymupdf

ZOOM = 4.0                 # 288 dpi: đủ cho chữ 9 pt của sách
LINE = 1.3                 # chiều cao dòng bản dịch / cỡ chữ
GLYPH = 0.88               # chiều cao chữ Hán (khung OCR) / cỡ chữ
_JP = re.compile(r"[぀-ヿ㐀-䶿一-鿿豈-﫿々〆ヵヶ]")
_ITEM = re.compile(r"\s*([・●○■□◆◇▪※＊*]|[①-⑳]|[（(]?[0-9０-９]{1,2}[）)]|[0-9０-９]{1,2}[－−‐-][0-9０-９]{1,2}|第.{1,3}[章節条])")
_JUNK = set("/\\|'′″`~^_、,.・:;\"")


def is_scan(page: pymupdf.Page) -> bool:
    """Trang là một ảnh phủ gần hết trang (bản scan)."""
    area = abs(page.rect)
    m = page.rotation_matrix                  # khung ảnh tính theo trang chưa xoay; page.rect là trang đã xoay
    for info in page.get_image_info():
        r = (pymupdf.Rect(info["bbox"]) * m) & page.rect
        if not r.is_empty and abs(r) >= 0.8 * area:
            return True
    return False


def scan_lines(page: pymupdf.Page) -> tuple[list[dict], object]:
    """OCR tiếng Nhật cả trang scan: [{text, rect (toạ độ trang đã xoay), h (chiều cao chữ, pt)}], ảnh xám đã đọc."""
    import numpy as np

    import ocr
    zoom = min(ZOOM, 9990 / max(page.rect.width, page.rect.height))
    gray = ocr._gray(page, zoom)
    out = []
    for ln in ocr._ocr_image(gray).lines:
        ws = list(ln.words)
        if not ws:
            continue
        hs = sorted(w.bounding_rect.height for w in ws)
        h = hs[len(hs) // 2]
        words = [(w.text, w.bounding_rect.x, w.bounding_rect.x + w.bounding_rect.width) for w in ws]
        rect = pymupdf.Rect(min(w.bounding_rect.x for w in ws), min(w.bounding_rect.y for w in ws),
                            max(w.bounding_rect.x + w.bounding_rect.width for w in ws),
                            max(w.bounding_rect.y + w.bounding_rect.height for w in ws)) / zoom
        out.append(dict(text=_fix(ocr._clean(words, h)), rect=rect, h=h / zoom))
    return out, (np.asarray(gray), zoom)


def _fix(s: str) -> str:
    """Lỗi quen của OCR sách: "。" cuối câu đọc thành 0, 力 (lực) đọc thành カ."""
    s = re.sub(r"(?<=[)぀-ゟ])0$", "。", s)
    s = re.sub(r"(?<=[一-鿿])カ", "力", s)
    return s


def text_lines(page: pymupdf.Page) -> list[dict]:
    """Dòng chữ thật của trang (toạ độ trang đã xoay), như scan_lines."""
    import refine
    m = page.rotation_matrix
    out = []
    for b in page.get_text("rawdict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE)["blocks"]:
        for ln in b.get("lines", []):
            if abs(ln["dir"][1]) > 0.1:                         # chữ dọc, chữ xoay: để dịch từng dòng
                continue
            # các mẩu chữ của dòng (bỏ dấu cách đầu / cuối; chữ của hai ô bảng cạnh nhau – cách nhau bằng cả dãy dấu
            # cách – là hai dòng riêng; chữ giãn cách "測　定　方　法" ghép lại)
            pieces = sorted((pc for s in ln["spans"] for pc in refine.span_pieces(s, join_letters=True)),
                            key=lambda pc: pc[2].x0)
            if not pieces:
                continue
            size = statistics.median(s["size"] for s in ln["spans"])
            runs = [[pieces[0]]]
            for pc in pieces[1:]:
                prev = runs[-1][-1][2]
                if pc[2].x0 - prev.x1 > 1.0 * size:
                    runs.append([pc])
                else:
                    runs[-1].append(pc)
            for run in runs:
                text = run[0][0]
                for (_, _, pr), (t, _, r) in zip(run, run[1:]):  # hai mẩu cách nhau: giữ một dấu cách
                    text += (" " if r.x0 - pr.x1 > 0.25 * r.height else "") + t
                text = text.strip()
                if not text:
                    continue
                rect = pymupdf.Rect(run[0][2])
                for pc in run[1:]:
                    rect |= pc[2]
                out.append(dict(text=text, rect=rect * m, h=size * GLYPH))
    return _join_letters(out)


def _join_letters(lines: list[dict]) -> list[dict]:
    """Chữ giãn cách mà mỗi chữ là một dòng PDF riêng ("レ　ベ　ル", "鋼　製　巻　尺" trong ô bảng): các chữ đứng một
    mình cùng hàng, cách nhau ≤ 4 cỡ chữ, ghép thành một từ."""
    out: list[dict] = []
    for ln in sorted(lines, key=lambda x: (round(x["rect"].y0), x["rect"].x0)):
        p = out[-1] if out else None
        if (p is not None and len(ln["text"]) == 1 and p.get("letters", len(p["text"]) == 1)
                and min(p["rect"].y1, ln["rect"].y1) - max(p["rect"].y0, ln["rect"].y0) >= 0.7 * ln["rect"].height
                and 0 <= ln["rect"].x0 - p["rect"].x1 <= 4 * ln["h"] / GLYPH):
            p["text"] += ln["text"]
            p["rect"] = p["rect"] | ln["rect"]
            p["letters"] = True
        else:
            out.append(dict(ln))
    return out


def is_document(page: pymupdf.Page) -> bool:
    """Trang tài liệu – không phải bản vẽ: trang scan; trang có nhiều dòng chữ Nhật dài; trang mà câu văn (≥ 10 chữ,
    có 、 。) chiếm từ 20 % số dòng chữ Nhật – catalog, tờ hướng dẫn chia cột hẹp; hoặc trang nhiều chữ mà ít nét vẽ –
    bảng Excel, mục lục, văn bản kèm bảng nhỏ (bản vẽ CAD có hàng nghìn nét: 380 trang bản vẽ thử không trang nào
    lọt vào). Bản vẽ có ô ghi chú (câu văn chỉ vài phần trăm số dòng) vẫn dịch từng dòng."""
    if is_scan(page):
        return True
    lines = [ln for ln in text_lines(page) if _JP.search(ln["text"])]
    if sum(1 for ln in lines if ln["rect"].width > 0.35 * page.rect.width) >= 8:
        return True
    sentences = sum(1 for ln in lines if len(_JP.findall(ln["text"])) >= 10 and re.search(r"[、。]", ln["text"]))
    if sentences >= 6 and sentences >= 0.2 * len(lines):
        return True
    if len(lines) >= 15 and sum(len(_JP.findall(ln["text"])) for ln in lines) >= 150:
        try:
            paths = len(page.get_cdrawings())
        except Exception:
            return False
        return paths <= max(300, 2 * len(lines))
    return False


def rules(page: pymupdf.Page, limit: int = 6000) -> list[tuple[float, float, float, float]]:
    """Đường kẻ ngang / dọc của trang (viền ô bảng, khung chữ) – (x0, y0, x1, y1), toạ độ trang đã xoay. Bản dịch
    không tràn qua các đường này sang ô bên cạnh. Trang quá nhiều nét (bản vẽ): bỏ qua."""
    try:
        paths = page.get_drawings()
    except Exception:
        return []
    if len(paths) > limit:
        return []
    m = page.rotation_matrix
    out = []
    for path in paths:
        for it in path["items"]:
            if it[0] == "l":
                segs = [(it[1] * m, it[2] * m)]
            elif it[0] == "re":
                q = pymupdf.Rect(it[1]) * m
                segs = [(q.tl, q.tr), (q.bl, q.br), (q.tl, q.bl), (q.tr, q.br)]
            elif it[0] == "qu":
                q = it[1] * m
                segs = [(q.ul, q.ur), (q.ll, q.lr), (q.ul, q.ll), (q.ur, q.lr)]
            else:
                continue
            for a, b in segs:
                if abs(a.y - b.y) <= 0.5 and abs(a.x - b.x) >= 3:
                    out.append((min(a.x, b.x), a.y, max(a.x, b.x), a.y))
                elif abs(a.x - b.x) <= 0.5 and abs(a.y - b.y) >= 3:
                    out.append((a.x, min(a.y, b.y), a.x, max(a.y, b.y)))
    return out


def needs_ocr(page: pymupdf.Page) -> bool:
    """Trang scan có ít chữ thật (< 300 chữ Nhật): đọc chữ bằng OCR. Trang ảnh có nhiều chữ thật (catalog dàn trang
    trên nền ảnh) thì dùng chữ thật – chính xác hơn OCR."""
    return is_scan(page) and len(_JP.findall(page.get_text())) < 300


def junk(text: str) -> bool:
    """Dòng OCR đọc nhầm từ con dấu, hình vẽ: toàn dấu câu, nét gạch."""
    s = re.sub(r"\s", "", text)
    return not s or sum(c in _JUNK for c in s) >= max(2.0, 0.3 * len(s)) or not re.search(r"[\w぀-鿿]", s)


def paragraphs(lines: list[dict], rule_segs: list | None = None) -> list[dict]:
    """Gộp các dòng chữ ngang thành đoạn văn: dòng sau nằm ngay dưới, cùng cỡ chữ, cùng cột; dòng trước phải là dòng
    dài chạy tới lề phải (dòng ngắn = hết đoạn); dòng thụt đầu = đoạn mới. Mỗi đoạn: {text, rect, h, lines, room,
    room_up, room_x, clip}. rule_segs (rules()): đường kẻ bảng – chỗ trống và ô che của đoạn dừng ở viền ô chứa nó."""
    # dòng mục lục, ô giữa bảng: cùng hàng có chữ ở cả bên trái (số mục) và bên phải (số trang) – không gộp
    for ln in lines:
        r, h = ln["rect"], ln["h"]
        row = [o["rect"] for o in lines if o is not ln
               and min(o["rect"].y1, r.y1) - max(o["rect"].y0, r.y0) >= 0.5 * min(o["rect"].height, r.height)]
        ln["cell"] = any(o.x1 <= r.x0 + 0.5 * h for o in row) and any(o.x0 >= r.x1 - 0.5 * h for o in row)
        # đầu mục: dòng bắt đầu bằng số mục / dấu đầu dòng, hoặc có số mục đứng riêng ngay bên trái (mục lục
        # "1−1）  適用範囲…") – luôn là đoạn mới
        ln["item"] = bool(_ITEM.match(ln["text"])) or any(
            r.x0 - 4 * h <= o.x1 <= r.x0 + 0.2 * h and o.width <= 4 * h for o in row)
    segs = rule_segs or []
    lines = sorted((ln for ln in lines if not junk(ln["text"])), key=lambda ln: (ln["rect"].y0, ln["rect"].x0))
    ends = [ln["rect"].x1 for ln in lines]
    blocks: list[dict] = []
    for ln in lines:
        r, h = ln["rect"], ln["h"]
        target = None
        for b in reversed(blocks):
            p = b["lines"][-1]
            pr = p["rect"]
            bh = statistics.median(x["h"] for x in b["lines"])
            # dòng toàn chữ hiragana thấp hơn dòng có chữ Hán: so với cỡ chữ của cả đoạn, không chỉ dòng trước
            if not (0 < r.y0 - pr.y0 <= 2.6 * bh and r.y0 >= pr.y1 - 0.3 * bh) or abs(bh - h) > 0.35 * bh:
                continue
            left = min(x["rect"].x0 for x in b["lines"])
            right = max(x["rect"].x1 for x in b["lines"])
            if min(r.x1, right) - max(r.x0, left) < 0.5 * min(r.width, right - left):
                continue                                        # cột khác
            # lề trái của đoạn; đoạn mới có một dòng thì chưa biết dòng đó có thụt đầu không (đoạn nối từ trang trước
            # thì không): chỉ dòng sau thụt vào so với nó mới là đoạn mới
            # mục thụt treo ("(1)　本工事の…" rồi các dòng sau thẳng hàng với chữ, không thẳng với số mục): lề là lề
            # của các dòng sau dòng đầu
            first = b["lines"][0]
            if len(b["lines"]) > 1:
                margin = min(x["rect"].x0 for x in b["lines"][1:]) if first["item"] else left
            else:
                margin = pr.x0
            hanging = len(b["lines"]) == 1 and first["item"] and pr.x0 < r.x0 <= pr.x0 + 6 * bh
            # dòng "đầy": chạy tới lề phải của cột chữ – lề mà ít nhất 3 dòng trên trang cùng kết thúc ở đó (các dòng
            # mục lục, danh sách dài ngắn so le: không gộp)
            full = (pr.width >= 8 * bh and pr.x1 >= max(right, r.x1) - 1.5 * bh
                    and sum(abs(x - pr.x1) <= 1.2 * bh for x in ends) >= 3)
            if (full and (r.x0 <= margin + 0.6 * bh or hanging) and not p["cell"] and not ln["cell"]
                    and not ln["item"] and not _ruled_between(pr, r, segs)):
                target = b              # dòng trước dài tới lề phải, dòng này không thụt đầu: cùng đoạn
            break                       # dòng trước ngắn (hết đoạn) hoặc dòng này thụt đầu (đoạn mới)
        if target is None:
            blocks.append(dict(lines=[ln]))
        else:
            target["lines"].append(ln)
    for b in blocks:
        text = ""
        for ln in b["lines"]:
            t = ln["text"].strip()
            if text and re.match(r"[0-9A-Za-z(]", t) and re.search(r"[0-9A-Za-z.,)]$", text):
                text += " "                                     # chữ Latinh / số nối dòng: cần dấu cách
            text += t
        b["text"] = text
        b["rect"] = pymupdf.Rect(b["lines"][0]["rect"])
        for ln in b["lines"][1:]:
            b["rect"] |= ln["rect"]
        b["h"] = statistics.median(ln["h"] for ln in b["lines"])
    # chỗ trống bên dưới (tới đoạn kế tiếp cùng cột) và bên phải (tới chữ kế bên cùng hàng, hoặc lề phải của trang
    # chữ): bản dịch dài hơn được tràn sang
    edge = max((ln["rect"].x1 for ln in lines), default=0)
    for b in blocks:
        r, h = b["rect"], b["h"]
        cy, tol = (r.y0 + r.y1) / 2, 0.25 * h
        # viền ô chứa đoạn: đường dọc gần nhất hai bên (cắt ngang giữa đoạn), đường ngang gần nhất trên / dưới
        # (chồng lên bề ngang đoạn)
        v = [x0 for x0, y0, x1, y1 in segs if x0 == x1 and y0 <= cy <= y1]
        hz = [y0 for x0, y0, x1, y1 in segs if y0 == y1 and min(x1, r.x1) - max(x0, r.x0) >= min(h, r.width / 2)]
        c_right = min((x for x in v if x >= r.x1 - tol), default=None)
        c_left = max((x for x in v if x <= r.x0 + tol), default=None)
        c_below = min((y for y in hz if y >= r.y1 - tol), default=None)
        c_above = max((y for y in hz if y <= r.y0 + tol), default=None)
        below = [o["rect"].y0 for o in blocks if o is not b and o["rect"].y0 >= r.y1 - 1
                 and min(o["rect"].x1, r.x1) - max(o["rect"].x0, r.x0) > 0]
        if c_below is not None:
            below.append(c_below - 0.15 * h)
        b["room"] = max(min(below, default=r.y1 + 3 * h) - r.y1, 0.0)
        above = [o["rect"].y1 for o in blocks if o is not b and o["rect"].y1 <= r.y0 + 1
                 and min(o["rect"].x1, r.x1) - max(o["rect"].x0, r.x0) > 0]
        if c_above is not None:
            above.append(c_above + 0.15 * h)
        b["room_up"] = max(r.y0 - max(above, default=r.y0 - 3 * h), 0.0)
        right = [o["rect"].x0 for o in blocks if o is not b and o["rect"].x0 >= r.x1 - 1
                 and min(o["rect"].y1, r.y1) - max(o["rect"].y0, r.y0) > 0]
        limit = min(right, default=max(edge, r.x1)) - 0.5 * h
        if c_right is not None:
            limit = min(limit, c_right - 0.2 * h)
        b["room_x"] = max(limit - r.x1, 0.0)
        # ô che bản gốc không phủ lên đường kẻ (giữ nguyên lưới bảng)
        inf = 1e6
        b["clip"] = pymupdf.Rect(min(c_left + 0.6, r.x0) if c_left is not None else -inf,
                                 min(c_above + 0.6, r.y0) if c_above is not None else -inf,
                                 max(c_right - 0.6, r.x1) if c_right is not None else inf,
                                 max(c_below - 0.6, r.y1) if c_below is not None else inf)
    return blocks


def _ruled_between(a: pymupdf.Rect, b: pymupdf.Rect, segs: list) -> bool:
    """Có đường kẻ ngang nằm giữa dòng a (trên) và dòng b (dưới), chồng lên bề ngang của chúng: hai ô bảng khác nhau."""
    lo, hi = a.y1 - 0.2 * a.height, b.y0 + 0.2 * b.height
    x0, x1 = max(a.x0, b.x0), min(a.x1, b.x1)
    return any(y0 == y1 and lo <= y0 <= hi and min(sx1, x1) - max(sx0, x0) > 0 for sx0, y0, sx1, y1 in segs)


def wrap_height(text: str, font: pymupdf.Font, fs: float, width: float) -> float:
    """Chiều cao khi ghi `text` cỡ fs, ngắt dòng trong bề rộng `width` (ngắt ở dấu cách; chữ liền như tiếng Trung,
    Thái: ngắt ở bất kỳ ký tự nào)."""
    space = font.text_length(" ", fontsize=fs)
    n, cur = 1, 0.0
    for word in text.split(" "):
        w = font.text_length(word, fontsize=fs)
        if w > width:                                           # từ dài hơn cả dòng: ngắt giữa từ
            for ch in word:
                cw = font.text_length(ch, fontsize=fs)
                if cur + cw > width and cur > 0:
                    n, cur = n + 1, 0.0
                cur += cw
            cur += space
            continue
        if cur > 0 and cur + w > width:
            n, cur = n + 1, 0.0
        cur += w + space
    return n * fs * LINE


def fit(text: str, font: pymupdf.Font, width: float, height: float, fs0: float, lo: float = 0.45
        ) -> tuple[float, float]:
    """Cỡ chữ lớn nhất (tối đa fs0, tối thiểu lo·fs0) để `text` vừa khung width × height; trả về (cỡ chữ, chiều cao
    cần) – không vừa ở cỡ nhỏ nhất thì chiều cao cần lớn hơn height. Chừa 3 % bề rộng: vừa khít thì sai số làm
    tròn của bộ dàn chữ đã đẩy từ cuối xuống dòng."""
    width *= 0.97
    if wrap_height(text, font, fs0, width) <= height:
        return fs0, wrap_height(text, font, fs0, width)
    a, b = lo * fs0, fs0
    if wrap_height(text, font, a, width) > height:
        return a, wrap_height(text, font, a, width)
    for _ in range(14):
        m = (a + b) / 2
        if wrap_height(text, font, m, width) <= height:
            a = m
        else:
            b = m
    return a, wrap_height(text, font, a, width)


def page_rgb(page: pymupdf.Page, zoom: float = 1.0):
    """Ảnh màu của trang (độ phân giải thấp) để lấy màu nền dưới mỗi đoạn văn."""
    import numpy as np
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, 3), zoom


def background(rect: pymupdf.Rect, rgb) -> tuple[float, float, float]:
    """Màu nền dưới đoạn văn (giấy scan hơi xám / ngả vàng, bìa màu, ô bảng tô màu): màu sáng nhất phổ biến trong
    khung – bỏ qua nét chữ tối – để ô che không lộ."""
    if rgb is None:
        return (1.0, 1.0, 1.0)
    import numpy as np
    img, zoom = rgb
    x0, y0 = max(int(rect.x0 * zoom), 0), max(int(rect.y0 * zoom), 0)
    x1, y1 = min(int(rect.x1 * zoom) + 1, img.shape[1]), min(int(rect.y1 * zoom) + 1, img.shape[0])
    if x1 <= x0 or y1 <= y0:
        return (1.0, 1.0, 1.0)
    px = img[y0:y1, x0:x1].reshape(-1, 3).astype(float)
    light = px[px.sum(axis=1) >= np.percentile(px.sum(axis=1), 70)]       # điểm ảnh nền (không phải nét chữ)
    return tuple(float(v) / 255 for v in np.median(light, axis=0))
