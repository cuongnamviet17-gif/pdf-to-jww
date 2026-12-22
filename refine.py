"""Hậu xử lý bản vẽ chuyển từ PDF: gộp nét đứt, nhận tỉ lệ, hiệu chỉnh độ dài, gộp chữ.

Mọi ngưỡng tính theo mm trên giấy; `unit` = số đơn vị bản vẽ trên 1 mm giấy.
"""
from __future__ import annotations

import math
import re
import statistics
import unicodedata

import pymupdf
from ezdxf.math import Vec2

import ocr

PT_TO_MM = 25.4 / 72.0

# --------------------------------------------------------------------------- 1. nét đứt

ANG_TOL = 0.004        # rad: các đoạn lệch hướng dưới ~0,2° coi là song song
OFF_TOL = 0.02         # mm: lệch ngang tối đa để coi là cùng một đường (< bước làm tròn 0,042 mm của PDF:
                       # nét đậm thường là nhiều nét song song cách nhau đúng một bước đó)
JOIN_GAP = 0.02        # mm: khe nhỏ hơn mức này -> nối liền thành một nét
MAX_GAP = 3.0          # mm: khe lớn nhất giữa hai gạch của nét đứt
MAX_DASH = 25.0        # mm: gạch dài nhất của nét đứt
DOT_MAX = 1.2          # mm: chấm của nét chấm gạch không dài hơn mức này


class DashPattern:
    """Kiểu nét đứt nhận được: kind = 'dash' | 'chain' (一点鎖) | 'chain2' (二点鎖)."""

    def __init__(self, kind: str, long: float, dot: float, gap: float):
        self.kind, self.long, self.dot, self.gap = kind, long, dot, gap

    def jw_style(self) -> int:
        """Số kiểu nét chuẩn của Jw_cad gần nhất (theo độ dài gạch trên giấy, mm)."""
        if self.kind == "dash":
            return 2 if self.long <= 1.0 else 3 if self.long <= 3.0 else 4
        if self.kind == "chain":
            return 5 if self.long <= 8.0 else 6
        return 7 if self.long <= 8.0 else 8

    def dxf_pattern(self, unit: float) -> list[float]:
        L, D, G = self.long * unit, self.dot * unit, self.gap * unit
        if self.kind == "dash":
            return [L, -G]
        if self.kind == "chain":
            return [L, -G, D, -G]
        return [L, -G, D, -G, D, -G]

    def key(self) -> tuple:
        return (self.kind, round(self.long, 1), round(self.dot, 1), round(self.gap, 1))


def dash_array_pattern(nums: list[float]) -> DashPattern | None:
    """Mẫu gạch PDF vẽ sẵn (dash array, pt: gạch, hở, gạch, hở…) -> kiểu nét, đo trên giấy (mm)."""
    mm = [n * 25.4 / 72 for n in nums]
    ons, offs = mm[0::2], mm[1::2]
    if not ons or not offs or max(ons) <= 0:
        return None
    long = max(ons)
    dots = [v for v in ons if v < 0.35 * long and v <= DOT_MAX]
    kind = "dash" if not dots or len(dots) == len(ons) else "chain" if len(dots) == 1 else "chain2"
    return DashPattern(kind, long, min(dots) if dots else 0.0, statistics.median(offs))


def _classify(pieces: list[tuple[float, float]], gaps: list[float], unit: float) -> DashPattern | None:
    """pieces = [(t đầu, t cuối)] các gạch theo thứ tự; trả về kiểu nét, hoặc None nếu không đều."""
    lens = [(b - a) / unit for a, b in pieces]
    gaps = [g / unit for g in gaps]
    inner = lens[1:-1] if len(lens) >= 4 else lens      # gạch đầu/cuối hay bị cắt ngắn
    lmax = max(inner)
    is_dot = [l < 0.35 * lmax and l <= DOT_MAX for l in lens]
    longs = [l for l, d in zip(inner, is_dot[1:-1] if len(lens) >= 4 else is_dot) if not d] or [lmax]
    dots = [l for l, d in zip(lens, is_dot) if d]
    gmed = statistics.median(gaps)
    if gmed <= 0 or max(gaps) > 3 * gmed + 0.1 or min(gaps) < gmed / 3 - 0.1:
        return None                                       # khe không đều: không phải nét đứt
    # số chấm nằm giữa hai gạch dài liên tiếp
    counts, run = [], 0
    seen_long = False
    for d in is_dot:
        if d:
            run += 1
        else:
            if seen_long:
                counts.append(run)
            seen_long, run = True, 0
    n_dots = statistics.mode(counts) if counts else 0
    kind = "dash" if n_dots == 0 else "chain" if n_dots == 1 else "chain2"
    long = statistics.median(longs)
    if kind != "dash" and long < 2 * max(dots, default=0):
        kind = "dash"
    return DashPattern(kind, long, statistics.median(dots) if dots else 0.0, gmed)


def merge_collinear(segs: list[tuple[Vec2, Vec2]], unit: float) -> list[tuple[Vec2, Vec2, DashPattern | None]]:
    """Gộp các đoạn thẳng cùng một đường: nối đoạn chạm nhau, gộp chuỗi gạch đều thành một nét đứt.

    Trả về [(đầu, cuối, kiểu nét hoặc None)].
    """
    items = []
    for a, b in segs:
        d = b - a
        if d.magnitude <= 1e-12:
            continue
        th = math.atan2(d.y, d.x) % math.pi
        if th > math.pi - ANG_TOL:
            th -= math.pi
        items.append((th, a, b))
    items.sort(key=lambda x: x[0])
    out: list = []
    # cụm theo hướng
    i = 0
    while i < len(items):
        j = i + 1
        while j < len(items) and items[j][0] - items[i][0] <= ANG_TOL:   # cả cụm lệch hướng <= ANG_TOL
            j += 1
        cluster = items[i:j]
        i = j
        wsum = sum((b - a).magnitude for _, a, b in cluster)
        th = sum(t * (b - a).magnitude for t, a, b in cluster) / wsum
        u = Vec2(math.cos(th), math.sin(th))
        n = Vec2(-u.y, u.x)
        rows = []
        for _, a, b in cluster:
            ta, tb = u.dot(a), u.dot(b)
            if ta > tb:
                a, b, ta, tb = b, a, tb, ta
            rows.append((n.dot((a + b) * 0.5), ta, tb, a, b))
        rows.sort(key=lambda r: r[0])
        # cụm theo vị trí ngang (cùng một đường thẳng)
        k = 0
        while k < len(rows):
            m = k + 1
            while m < len(rows) and rows[m][0] - rows[k][0] <= OFF_TOL * unit:
                m += 1
            out.extend(_merge_line(sorted(rows[k:m], key=lambda r: r[1]), unit))
            k = m
    return out


def _merge_line(rows, unit: float) -> list:
    out = []
    run_pieces: list[list] = []   # [t đầu, t cuối, điểm đầu, điểm cuối]
    run_gaps: list[float] = []

    def flush():
        if not run_pieces:
            return
        if len(run_pieces) >= 3:
            pat = _classify([(p[0], p[1]) for p in run_pieces], run_gaps, unit)
            if pat:
                out.append((run_pieces[0][2], run_pieces[-1][3], pat))
                return
        out.extend((p[2], p[3], None) for p in run_pieces)

    for _, ta, tb, a, b in rows:
        if run_pieces:
            last = run_pieces[-1]
            gap = ta - last[1]
            if gap <= JOIN_GAP * unit:                    # chạm/chồng nhau: nối dài gạch hiện tại
                if tb > last[1]:
                    last[1], last[3] = tb, b
                continue
            if (gap <= MAX_GAP * unit and last[1] - last[0] <= MAX_DASH * unit
                    and tb - ta <= MAX_DASH * unit):
                run_pieces.append([ta, tb, a, b])
                run_gaps.append(gap)
                continue
            flush()
            run_pieces, run_gaps = [], []
        run_pieces.append([ta, tb, a, b])
    flush()
    return out


def coord_quantum(drawings) -> float:
    """Bước làm tròn toạ độ của PDF (pt), đo từ các đoạn thẳng ngắn.

    PDF in qua máy in 600 dpi làm tròn theo 0,12 pt; PDF của DocuWorks ~200 dpi theo 0,36 pt,
    khi đó đường tròn thành bậc thang lệch tới ~0,25 pt khỏi đường tròn thật.
    """
    steps: dict = {}
    n = 0
    for d in drawings:
        for it in d["items"]:
            if it[0] != "l":
                continue
            dx, dy = abs(it[2].x - it[1].x), abs(it[2].y - it[1].y)
            for v in (dx, dy):
                if 0.05 < v < 1.0:
                    k = round(v, 2)
                    steps[k] = steps.get(k, 0) + 1
                    n += 1
            if n > 20000:
                break
    if n < 200:
        return 0.0
    q, cnt = max(steps.items(), key=lambda kv: kv[1])
    return q if cnt >= 0.2 * n else 0.0


# --------------------------------------------------------------------------- 2. tỉ lệ

STANDARD_SCALES = (1, 2, 3, 5, 10, 20, 25, 30, 40, 50, 60, 100, 150, 200, 250, 300, 400, 500, 600,
                   1000, 1500, 2000, 2500, 3000, 5000)
MIN_CALIBRATION = 0.001   # bỏ qua độ lệch dưới 0,1 % (không phân biệt được với nhiễu làm tròn của PDF)
# số có thể bị tách bởi dấu cách ("S=1 : 2 5"), nhưng không vượt qua xuống dòng
_SCALE_RE = re.compile(r"(?:\bS|SCALE|縮尺|尺度)[ \t]*[=:]?[ \t]*1[ \t]*/[ \t]*(\d(?:[ \t]?\d){0,4}(?:\.\d+)?)", re.I)
_SCALE_ALONE = re.compile(r"^1\s*/\s*(\d{1,4})$")     # "1/40" đứng riêng một ô (khung tên ghi 尺度 ở ô bên)
_NUMBER_RE = re.compile(r"^\s*(\d{1,3}(?:[,\s]\s*\d{3})+|\d+)(?:\.(\d+))?\s*$")


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s)


def scale_from_measure(paper_mm: float, real_mm: float) -> tuple[float, float]:
    """Tỉ lệ từ một đoạn đã biết chiều dài thật: (tỉ lệ chuẩn gần nhất, hệ số hiệu chỉnh).

    Lệch quá 5 % so với mọi tỉ lệ chuẩn thì dùng luôn tỉ lệ đo được (làm tròn), hiệu chỉnh phần còn lại.
    """
    eff = real_mm / paper_mm
    n = min(STANDARD_SCALES, key=lambda s: abs(math.log(eff / s)))
    if abs(eff / n - 1) > 0.05:
        n = float(f"{eff:.3g}")
    return n, eff / n


def detect_scale(page: pymupdf.Page) -> float | None:
    """Tìm tỉ lệ ghi trên bản vẽ: "S=1/200", "SCALE 1:100", "縮尺 1/50", "尺度 1/40"…

    Không có thì lấy chữ chỉ gồm "1/N" (N là tỉ lệ chuẩn) – khung tên thường để số tỉ lệ ở ô riêng.
    """
    # "1/N" đứng riêng ở khung tên (góc phải dưới) là tỉ lệ chính – hình chi tiết trong bản vẽ có "S=1/5"… riêng
    alone = []
    W, H = page.rect.width, page.rect.height
    for s, r, _ in _spans(page):
        m = _SCALE_ALONE.match(_norm(s["text"]).strip().replace(":", "/"))
        if m and int(m.group(1)) in STANDARD_SCALES:
            alone.append((r.x1 / W + r.y1 / H, float(m.group(1))))
    corner = [v for score, v in alone if score > 1.6]
    if corner:
        return max((score, v) for score, v in alone if v in corner)[1]
    text = _norm(ocr.text_plain(page)).replace(":", "/")
    found = [float(re.sub(r"[ \t]", "", m)) for m in _SCALE_RE.findall(text)]
    found = [v for v in found if v > 0] or [v for _, v in alone]
    if not found:
        return None
    return statistics.mode(found)


def _spans(page: pymupdf.Page):
    """Các đoạn chữ, toạ độ trang đã xoay (pt, trục y hướng xuống)."""
    m = page.rotation_matrix
    o = pymupdf.Point(0, 0) * m
    for block in ocr.text_dict(page)["blocks"]:
        for line in block.get("lines", []):
            d = pymupdf.Point(line["dir"]) * m - o
            for s in line["spans"]:
                yield s, pymupdf.Rect(s["bbox"]) * m, (d.x, d.y)


# --------------------------------------------------------------------------- khung tên

_TITLE_LABEL = re.compile(r"^(図\s*面?\s*名(称)?|名\s*称|S?H?EE?T\s*[・･.\s]?\s*TITLE|DRAWING\s*(TITLE|NAME)|TITLE)$", re.I)
_NO_LABEL = re.compile(r"^(図\s*面?\s*番\s*号?|図\s*番|DWG\.?\s*NO\.?|DRAWING\s*NO\.?|SHEET\s*NO\.?|NO\.?)$", re.I)
_ANY_LABEL = re.compile(r"^(PROJECT\s*[・･.\s]?\s*TITLE|工事名(称)?|DATE|日付|SCALE|縮尺|設計|作成|検図|承認|"
                        r"S?H?EE?T\s*[・･.\s]?\s*TITLE|TITLE|NO\.?)", re.I)
_BAD_NAME = re.compile(r'[\\/:*?"<>|\r\n\t]+')


def drawing_title(page: pymupdf.Page) -> tuple[str, str]:
    """(số bản vẽ, tên bản vẽ) đọc từ khung tên; chuỗi rỗng khi không tìm thấy.

    Tìm nhãn ("図面名", "SHEET TITLE", "図番", "NO"…) rồi lấy chữ lớn hơn nằm cùng hàng bên phải nhãn
    (hoặc ngay bên dưới). Chữ nhỏ cỡ nhãn (DATE, SCALE…) bị bỏ qua.
    """
    spans = [(_norm(s["text"]).strip(), r, s["size"]) for s, r, _ in _spans(page) if s["text"].strip()]

    def value_near(label_rect, size) -> str:
        return value_and_rect(label_rect, size)[0]

    def value_and_rect(label_rect, size) -> tuple[str, pymupdf.Rect | None]:
        cy = (label_rect.y0 + label_rect.y1) / 2
        # cùng hàng, kéo dài sang phải nhãn (tên dài có thể bắt đầu đè lên vùng nhãn)
        right = [(r.x0, t, r, sz) for t, r, sz in spans
                 if sz >= size * 1.3 and r.x0 >= label_rect.x0 and r.x1 > label_rect.x1 + 2
                 and r.x0 - label_rect.x1 < 60 * size / 3.4
                 and abs((r.y0 + r.y1) / 2 - cy) < max(sz, size) * 0.9 and not _ANY_LABEL.match(t)]
        if not right:      # hoặc ngay bên dưới nhãn
            right = [(r.x0, t, r, sz) for t, r, sz in spans
                     if sz >= size * 1.3 and 0 <= r.y0 - label_rect.y1 < 3 * sz
                     and 0 <= r.x0 - label_rect.x0 < 20 and not _ANY_LABEL.match(t)]
        out, last, first = [], None, None
        # khoá rõ ràng: hai ô cùng x, cùng chữ thì so tiếp Rect – Rect không so sánh được (TypeError)
        for x0, t, r, sz in sorted(right, key=lambda v: (v[0], v[2].y0, v[1])):
            if last is not None and r.x0 - last > 1.6 * sz:      # khoảng trống lớn: sang ô khác
                break
            out.append(t)
            last = r.x1
            first = first or r
        return "".join(out).strip(), first

    def row_below(r, size) -> str:
        """Dòng ngay dưới r, bắt đầu gần cùng chỗ: ô "名称" ghi tên công trình rồi mới đến tên bản vẽ."""
        cy = (r.y0 + r.y1) / 2
        rows = [(rr.y0, rr.x0, t) for t, rr, sz in spans
                if sz >= size * 1.1 and 0.5 * r.height < (rr.y0 + rr.y1) / 2 - cy < 2.5 * sz
                and -2 <= rr.x0 - r.x0 < 40 and not _ANY_LABEL.match(t)
                and not _SCALE_ALONE.match(t.replace(":", "/")) and not _NUMBER_RE.match(t)]
        if not rows:
            return ""
        y = min(rows)[0]
        return "".join(t for _, _, t in sorted(x for x in rows if x[0] - y < 2))

    title = number = ""
    for t, r, size in spans:
        head = re.sub(r"\s+", " ", t)
        if not title and _TITLE_LABEL.match(head) and not head.upper().startswith("PROJECT"):
            title, first = value_and_rect(r, size)
            if first is not None and re.match(r"^名\s*称$", head):
                title = row_below(first, size) or title
        elif not number and _NO_LABEL.match(head):
            number = value_near(r, size)
        elif not number and (m := re.match(r"^(?:図\s*)?番\s*([0-9A-Z][0-9A-Z\-()/ ]{3,})$", head)):
            number = m.group(1).strip()          # nhãn 図番 xếp dọc, OCR đọc dính với số bản vẽ
    return number, title


def safe_name(text: str, limit: int = 40) -> str:
    """Chuỗi dùng được làm tên file Windows."""
    text = _BAD_NAME.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    return text[:limit].rstrip(" .")


_PAIR_CACHE: dict = {}
_CELL = 40.0   # pt: ô lưới để tìm nhanh đường gần chữ


def _dimension_pairs(page: pymupdf.Page, drawings=None) -> list[tuple[float, list[float]]]:
    """[(số ghi, [độ dài mm giấy của các đường song song nằm ngay dưới/trên số đó])] – không phụ thuộc tỉ lệ."""
    key = (id(page.parent), page.number)
    if key in _PAIR_CACHE:
        return _PAIR_CACHE[key]
    a_, b_, c_, d_, e_, f_ = page.rotation_matrix
    grid: dict = {}
    lines = []
    for dr in drawings if drawings is not None else page.get_drawings():
        for it in dr["items"]:
            if it[0] != "l":
                continue
            p, q = it[1], it[2]
            ax, ay = p.x * a_ + p.y * c_ + e_, p.x * b_ + p.y * d_ + f_
            bx, by = q.x * a_ + q.y * c_ + e_, q.x * b_ + q.y * d_ + f_
            L = math.hypot(bx - ax, by - ay)
            if L <= 2:   # pt
                continue
            i = len(lines)
            lines.append((ax, ay, (bx - ax) / L, (by - ay) / L, L))
            for gx in range(int(min(ax, bx) // _CELL), int(max(ax, bx) // _CELL) + 1):
                for gy in range(int(min(ay, by) // _CELL), int(max(ay, by) // _CELL) + 1):
                    grid.setdefault((gx, gy), []).append(i)
    pairs = []
    for sp, bbox, (dx, dy) in _spans(page):
        mt = _NUMBER_RE.match(_norm(sp["text"]))
        if not mt:
            continue
        value = float(re.sub(r"[,\s]", "", mt.group(1)) + ("." + mt.group(2) if mt.group(2) else ""))
        if value < 50:
            continue
        size = sp["size"]
        cx, cy = (bbox.x0 + bbox.x1) / 2, (bbox.y0 + bbox.y1) / 2
        r = 2.0 * size
        cand = set()
        for gx in range(int((cx - r) // _CELL), int((cx + r) // _CELL) + 1):
            for gy in range(int((cy - r) // _CELL), int((cy + r) // _CELL) + 1):
                cand.update(grid.get((gx, gy), ()))
        lens = []
        for i in cand:
            ax, ay, ux, uy, L = lines[i]
            if abs(ux * dy - uy * dx) > 0.02:                       # không song song với chữ
                continue
            t = (cx - ax) * ux + (cy - ay) * uy
            dist = abs((cx - ax) * -uy + (cy - ay) * ux)
            if 0 < dist <= r and -0.2 * L <= t <= 1.2 * L:
                lens.append(L * PT_TO_MM)
        if lens:
            pairs.append((value, lens))
    if len(_PAIR_CACHE) > 64:
        _PAIR_CACHE.clear()
    _PAIR_CACHE[key] = pairs
    return pairs


def calibrate(page: pymupdf.Page, scale: float, drawings=None) -> tuple[float, int]:
    """So số đo ghi trên các đường kích thước với độ dài đo được.

    Trả về (hệ số hiệu chỉnh, số kích thước dùng). Hệ số > 1 nghĩa là PDF bị in nhỏ hơn tỉ lệ ghi.
    """
    pairs = _dimension_pairs(page, drawings)
    ratios = []
    for value, lens in pairs:
        rs = [value / (L * scale) for L in lens]
        rs = [r for r in rs if 0.9 < r < 1.1]
        if rs:
            ratios.append(min(rs, key=lambda r: abs(r - 1)))
    if len(ratios) < 5:
        return _print_ratio(pairs, scale) or (1.0, len(ratios))
    rs = sorted(ratios)
    med = statistics.median(rs)
    mad = statistics.median(abs(r - med) for r in rs)
    good = [r for r in rs if abs(r - med) <= max(3 * mad, 2e-4)]
    if len(good) < 5:
        return 1.0, len(ratios)
    c = statistics.median(good)
    # sai số chuẩn của trung vị; toạ độ PDF làm tròn 0,042 mm nên mỗi kích thước lệch ngẫu nhiên ~0,1–0,4 %.
    # Chỉ hiệu chỉnh khi độ lệch rõ ràng lớn hơn nhiễu (vd PDF in "vừa trang" 97 %), không thì giữ nguyên.
    spread = statistics.pstdev(good) if len(good) > 1 else 0.0
    se = 1.25 * spread / math.sqrt(len(good))
    if abs(c - 1) < max(MIN_CALIBRATION, 3 * se):
        return 1.0, len(good)
    return c, len(good)


def _print_ratio(pairs: list, scale: float) -> tuple[float, int] | None:
    """Bản in thu nhỏ/phóng to nhiều (vd bản A2 in vừa khổ A3: ×1,44): tìm tỉ số mà nhiều kích thước cùng khớp.

    Mỗi kích thước chọn đường gần cụm nhất; nhận cụm có ≥ 6 kích thước và ≥ 30 % số kích thước, lệch nhau ≤ 0,6 %.
    """
    per_dim = [[value / (L * scale) for L in lens if 0.25 < value / (L * scale) < 4] for value, lens in pairs]
    per_dim = [rs for rs in per_dim if rs]
    if len(per_dim) < 6:
        return None
    tol = math.log(1.006)
    best = (0, 1.0)
    for r in {r for rs in per_dim for r in rs}:
        lr = math.log(r)
        n = sum(1 for rs in per_dim if any(abs(math.log(x) - lr) <= tol for x in rs))
        if n > best[0]:
            best = (n, r)
    n, r0 = best
    if n < max(6, 0.3 * len(per_dim)):
        return None
    members = [min(rs, key=lambda x: abs(math.log(x / r0))) for rs in per_dim
               if any(abs(math.log(x / r0)) <= tol for x in rs)]
    c = statistics.median(members)
    # chỉ nhận tỉ số đổi khổ giấy (√2^k: A2 in ra A3 ×1,41, A1 ra A3 ×2…; in "vừa trang" lệch thêm vài %) – tỉ số
    # khác (×2,48, ×3,12…) là do tỉ lệ nhận sai hoặc số liệu tình cờ khớp, phóng cả trang theo đó là sai
    k = round(math.log(c) / math.log(math.sqrt(2)))
    if k == 0 or abs(math.log(c) - k * math.log(math.sqrt(2))) > math.log(1.06):
        return None
    return c, n


def scale_from_dimensions(page: pymupdf.Page, drawings=None) -> float | None:
    """Đoán tỉ lệ chuẩn gần nhất khi bản vẽ không ghi tỉ lệ (dựa vào số đo kích thước).

    Cần ít nhất 8 kích thước khớp, để bảng số liệu không bị nhận nhầm là bản vẽ có tỉ lệ.
    """
    best = None
    for s in STANDARD_SCALES:
        c, n = calibrate(page, s, drawings)
        # chọn tỉ lệ khớp được nhiều kích thước nhất (bằng nhau thì lệch ít hơn)
        if n >= 8 and abs(c - 1) < 0.05 and (best is None or (n, -abs(c - 1)) > (best[1], -abs(best[2] - 1))):
            best = (s, n, c)
    return float(best[0]) if best else None


# --------------------------------------------------------------------------- 3. chữ

_CJK = re.compile(r"[　-ヿ㐀-鿿＀-￯]")


def span_pieces(s: dict, split: bool = True, join_letters: bool = False
                ) -> list[tuple[str, pymupdf.Point, pymupdf.Rect]]:
    """Span -> các đoạn chữ liền (chữ, điểm gốc, khung): bỏ dấu cách đầu / cuối, tách ở chỗ có từ 2 dấu cách liền.
    PDF xuất từ Excel căn chữ bằng dấu cách rộng cả một ô chữ Hán; Jw_cad tính dấu cách nửa ô – để nguyên thì phần
    chữ thật bị kéo giãn và lệch khỏi chỗ (bảng kiểm tra 鉄骨工事: lệch tới 25 mm); chữ của hai ô bảng cạnh nhau
    nằm chung một span cũng được tách. Span của OCR (không có từng ký tự): giữ nguyên. split=False: chỉ bỏ dấu cách
    đầu / cuối. join_letters (dịch): các chữ đứng một mình giãn cách liền nhau ("測　定　方　法") ghép lại thành một
    từ ("測定方法")."""
    chars = s.get("chars")
    if chars is None:
        return [(s["text"], pymupdf.Point(s["origin"]), pymupdf.Rect(s["bbox"]))]
    out, cur, pend = [], [], []

    def flush():
        if cur:
            r = pymupdf.Rect(cur[0]["bbox"])
            for c in cur[1:]:
                r |= c["bbox"]
            out.append(("".join(c["c"] for c in cur), pymupdf.Point(cur[0]["origin"]), r))

    for c in chars:
        if c["c"].isspace():
            pend.append(c)
            continue
        if cur and len(pend) >= 2 and split:
            flush()
            cur = []
        elif cur:
            cur.extend(pend)
        pend = []
        cur.append(c)
    flush()
    if join_letters and len(out) > 1:
        joined = [out[0]]
        letters = len(out[0][0]) == 1                 # mẩu trước toàn chữ đứng một mình (đã ghép)
        for text, origin, r in out[1:]:
            if letters and len(text) == 1:
                pt, po, pr = joined[-1]
                joined[-1] = (pt + text, po, pr | r)
            else:
                joined.append((text, origin, r))
                letters = len(text) == 1
        out = joined
    return out


def merge_spans(spans: list[dict]) -> list[dict]:
    """Gộp các mẩu chữ liền nhau trên cùng một dòng (cùng cỡ, màu, hướng).

    Mỗi phần tử: {text, origin(Point), bbox(Rect), dir(dx,dy), size, color} theo toạ độ PDF chưa xoay.
    """
    out: list[dict] = []
    for s in spans:
        if not s["text"].strip():
            continue
        p = out[-1] if out else None
        if p and _joinable(p, s):
            p["text"] = p["text"] + s["text"]
            p["bbox"] = p["bbox"] | s["bbox"]
            p["merged"] = p.get("merged", 1) + 1
            continue
        out.append(dict(s))
    return out


def _along(p: dict, s: dict) -> float:
    """Khoảng trống theo chiều dòng chữ từ cuối p đến đầu s (pt)."""
    dx, dy = p["dir"]
    if abs(dx) >= abs(dy):
        return (s["bbox"].x0 - p["bbox"].x1) if dx > 0 else (p["bbox"].x0 - s["bbox"].x1)
    return (s["bbox"].y0 - p["bbox"].y1) if dy > 0 else (p["bbox"].y0 - s["bbox"].y1)


def _joinable(p: dict, s: dict) -> bool:
    if p["dir"] != s["dir"] or p["color"] != s["color"]:
        return False
    if p["text"][-1:].isspace() or s["text"][:1].isspace():    # có dấu cách: hai chữ riêng
        return False
    if abs(p["size"] - s["size"]) > 0.05 * max(p["size"], s["size"]):
        return False
    dx, dy = p["dir"]
    # cùng đường chân chữ
    off = (s["origin"].x - p["origin"].x) * -dy + (s["origin"].y - p["origin"].y) * dx
    if abs(off) > 0.15 * p["size"]:
        return False
    # chỉ nối mẩu sát nhau (một chữ bị cắt); hai số kích thước đứng gần nhau vẫn cách ~0,3 em trở lên
    gap = _along(p, s)
    return -0.2 * p["size"] <= gap <= 0.15 * p["size"]


def find_vertical(items: list[dict], max_step: float = 1.3) -> list[list[int]]:
    """Nhóm các chữ CJK đơn lẻ xếp thẳng hàng từ trên xuống (chữ dọc). Trả về danh sách chỉ số.

    max_step: khoảng cách tâm hai chữ liền nhau tối đa, tính theo cỡ chữ."""
    singles = [i for i, s in enumerate(items) if len(s["text"].strip()) == 1 and _CJK.match(s["text"].strip())]
    used: set = set()
    groups = []
    singles.sort(key=lambda i: (round(items[i]["center"][0], 1), items[i]["center"][1]))
    for i in singles:
        if i in used:
            continue
        grp = [i]
        for j in singles:
            if j in used or j in grp:
                continue
            a, b = items[grp[-1]], items[j]
            size = a["size"]
            if (b["color"] == a["color"] and abs(b["size"] - size) <= 0.05 * size
                    and abs(b["center"][0] - a["center"][0]) <= 0.2 * size
                    and 0.8 * size <= b["center"][1] - a["center"][1] <= max_step * size):
                grp.append(j)
        if len(grp) >= 2:
            used.update(grp)
            groups.append(grp)
    return groups
