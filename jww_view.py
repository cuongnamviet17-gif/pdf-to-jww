"""Vẽ file JWW (Jw_cad) thành một trang PDF để xem trước trong khung xem: phóng, kéo, đo, bắt điểm như PDF.

Trang PDF đúng khổ giấy của file (toạ độ JWW là mm trên giấy, gốc ở tâm tờ giấy), nên đo trên trang × tỉ lệ
nhóm layer = kích thước thật. Vẽ giống màn hình Jw_cad nền trắng: màu bút lấy trong chính file (header),
kiểu nét đứt theo mẫu Jw_cad, chữ đúng khung chữ của Jw_cad (rộng × cao, ký tự 1 byte rộng nửa ô),
layer / nhóm layer đang ẩn thì không vẽ, điểm tạm và chữ thiết lập máy in không vẽ.
"""
from __future__ import annotations

import math
import os
import struct
from collections import Counter
from pathlib import Path

import numpy as np
import pymupdf

import jww
from jwf import width_unit_mm
from jww_import import IMAGE_PREFIX, JW_LINETYPES, SOLID_RGB_PEN, _SETTING_TEXT, _Colors, jw_plain

PT = 72 / 25.4                       # pt trên 1 mm giấy
PAPERS = {0: ("A0", 1189, 841), 1: ("A1", 841, 594), 2: ("A2", 594, 420), 3: ("A3", 420, 297), 4: ("A4", 297, 210),
          8: ("2A", 1682, 1189), 9: ("3A", 2378, 1682), 10: ("4A", 3364, 2378), 11: ("5A", 4756, 3364),
          12: ("10m", 10000, 7071), 13: ("50m", 50000, 35355), 14: ("100m", 100000, 70711)}
LINE_W = 0.3                         # nét mặc định (pt) – Jw_cad in mọi màu bút cùng một độ dày nếu không đặt riêng
MIN_PRINT_W = 0.25                   # nét in mảnh nhất (pt ≈ 0,09 mm)
AUX_PEN = 9                          # màu bút 9: nét phụ (補助線) – hiện trên màn hình, không in
AUX_STYLE = 9
_FONT_FILES = (r"C:\Windows\Fonts\msgothic.ttc", r"C:\Windows\Fonts\YuGothM.ttc", r"C:\Windows\Fonts\meiryo.ttc")


def _font_file() -> str | None:
    """ＭＳ ゴシック (ký tự 1 byte rộng đúng nửa ô như Jw_cad); không có thì dùng font Nhật có sẵn của PyMuPDF."""
    windir = os.environ.get("WINDIR", r"C:\Windows")
    for f in _FONT_FILES:
        f = f.replace(r"C:\Windows", windir)
        if Path(f).is_file():
            return f
    return None


def _rgb(c: int, darken: bool = True) -> tuple[float, float, float]:
    """COLORREF 0x00BBGGRR -> (r, g, b) 0–1; màu quá nhạt trên nền trắng được làm đậm lại (nét, chữ – vùng tô thì
    giữ đúng màu như Jw_cad: vùng tô vàng nhạt làm đậm thành xám sẽ che mất nét bên dưới)."""
    r, g, b = c & 255, c >> 8 & 255, c >> 16 & 255
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    if darken and lum > 190:
        k = 190 / lum
        r, g, b = r * k, g * k, b * k
    return r / 255, g / 255, b / 255


def _print_rgb(c: int) -> tuple[float, float, float]:
    """Màu bút in (プリンタ出力) giữ đúng như Jw_cad in màu; chỉ màu gần trắng (in lên giấy trắng thì mất) đổi thành
    đen."""
    r, g, b = c & 255, c >> 8 & 255, c >> 16 & 255
    if 0.299 * r + 0.587 * g + 0.114 * b > 235:
        return 0.0, 0.0, 0.0
    return r / 255, g / 255, b / 255


class _Pens:
    """Màu bút 1–9 và màu SXF / RGB tuỳ ý của file. printing=False: màu màn hình (màu nhạt làm đậm cho nền trắng);
    printing=True: màu bút in của file (bảng プリンタ出力, như Jw_cad in màu) – màn hình nền đen có bút 2 màu trắng,
    còn bút in 2 là đen; setup (JWF): màu bút in 1–8 lấy theo file môi trường Jw_cad."""

    def __init__(self, t: dict, printing: bool = False, setup=None):
        h, raw = t["header"], t["raw"]
        if printing:
            self.pen = {i: _print_rgb(struct.unpack_from("<I", raw, h.prt_pen_offset + 16 * i)[0]) for i in range(10)}
            if setup is not None:
                self.pen.update({i: _print_rgb(r | g << 8 | b << 16) for i, (r, g, b, _, _) in setup.pens.items()})
        else:
            self.pen = {i: _rgb(struct.unpack_from("<I", raw, h.pen_offset + 8 * i)[0]) for i in range(10)}
        self.sxf = {k: _rgb(r | g << 8 | b << 16) for k, (r, g, b) in _Colors(t).sxf.items()}

    def __call__(self, color: int, rgb: int | None = None, fill: bool = False):
        if color == SOLID_RGB_PEN and rgb is not None:
            return _rgb(rgb, darken=not fill)
        if color in self.sxf:
            return self.sxf[color]
        return self.pen.get(color, (0.0, 0.0, 0.0))


def _layer_states(t: dict) -> tuple[set, set]:
    """(nhóm ẩn, (nhóm, layer) ẩn) – trạng thái 0 trong header là ẩn."""
    raw, h = t["raw"], t["header"]
    groups, layers = set(), set()
    for g, off in enumerate(h.scale_offsets):
        if struct.unpack_from("<I", raw, off - 8)[0] == 0:
            groups.add(g)
        for n in range(16):
            if struct.unpack_from("<I", raw, off + 12 + 8 * n)[0] == 0:
                layers.add((g, n))
    return groups, layers


class _Affine:
    """x' = a x + b y + e, y' = c x + d y + f (mm giấy)."""

    def __init__(self, a=1.0, b=0.0, c=0.0, d=1.0, e=0.0, f=0.0):
        self.m = (a, b, c, d, e, f)

    def __call__(self, x, y):
        a, b, c, d, e, f = self.m
        return a * x + b * y + e, c * x + d * y + f

    def then(self, o: "_Affine") -> "_Affine":
        """Biến đổi này rồi tới `o`."""
        a, b, c, d, e, f = self.m
        A, B, C, D, E, F = o.m
        return _Affine(A * a + B * c, A * b + B * d, C * a + D * c, C * b + D * d, A * e + B * f + E, C * e + D * f + F)

    @property
    def scale(self) -> float:
        a, b, c, d, _, _ = self.m
        return math.sqrt(abs(a * d - b * c))

    @property
    def angle(self) -> float:
        a, _, c, _, _, _ = self.m
        return math.degrees(math.atan2(c, a))

    @property
    def uniform(self) -> bool:
        a, b, c, d, _, _ = self.m
        return math.isclose(a, d, rel_tol=1e-6, abs_tol=1e-9) and math.isclose(b, -c, rel_tol=1e-6, abs_tol=1e-9)


_IDENT = _Affine()


DOT_R = 0.6                          # bán kính điểm thực khi xem trên màn hình (pt)


def _print_widths(t: dict, setup=None) -> dict[int, float]:
    """Độ dày nét khi in (pt) của màu bút 1–9 theo bảng プリンタ出力 trong file – hoặc theo file môi trường Jw_cad
    (JWF, setup) nếu có. Đơn vị theo 線描画の最大幅 của file / JWF: 1…100 là chấm máy in (600 dpi), -N là 1/N mm
    (giá trị lạ: số lớn hơn 12 coi là 1/100 mm). Nét mảnh quá được nới ra MIN_PRINT_W để PDF in không mất nét."""
    raw, h = t["raw"], t["header"]
    ws = {i: struct.unpack_from("<IId", raw, h.prt_pen_offset + 16 * i)[1] for i in range(1, 10)}
    unit = None
    if h.max_width_offset:
        unit = width_unit_mm(struct.unpack_from("<i", raw, h.max_width_offset)[0])
    if unit is None:
        unit = 0.01 if max(ws.values()) > 12 else 25.4 / 600                  # mm cho 1 đơn vị
    out = {i: w * unit for i, w in ws.items()}
    if setup is not None:
        out.update({i: setup.width_mm(i) for i in setup.pens})
    return {i: round(max(w * PT, MIN_PRINT_W), 3) for i, w in out.items()}


def _dot_radius(t: dict, widths: dict, setup=None) -> dict[int, float]:
    """Bán kính điểm thực khi in (pt): Jw_cad in điểm thực đường kính = bán kính × 2 + độ dày nét (bán kính mm theo
    bảng bút in của file / JWF)."""
    raw, h = t["raw"], t["header"]
    rs = {i: struct.unpack_from("<IId", raw, h.prt_pen_offset + 16 * i)[2] for i in range(1, 10)}
    if setup is not None:
        rs.update({i: setup.pens[i][4] for i in setup.pens})
    return {i: round(max(r, 0.0) * PT + widths.get(i, LINE_W) / 2, 3) if 0 <= r <= 10 else DOT_R
            for i, r in rs.items()}


class _Scene:
    """Các hình đã đổi sang toạ độ giấy, gom theo kiểu vẽ. printing=True: nét như khi in từ Jw_cad – độ dày theo
    bảng bút in của file, nét phụ / điểm phụ (màu bút 9, kiểu nét 9) không có."""

    def __init__(self, t: dict, printing: bool = False, setup=None):
        self.printing = printing
        self.prt_w = _print_widths(t, setup) if printing else {}
        self.dot_r = _dot_radius(t, self.prt_w, setup) if printing else {}
        self.pens = _Pens(t, printing, setup)
        self.paths: dict[tuple, list] = {}      # (màu, rộng, nét đứt) -> [điểm…]
        self.circles: dict[tuple, list] = {}    # (màu, rộng) -> [(tâm, bán kính)]
        self.fills: list = []                   # (màu, [điểm…])
        self.dots: dict[tuple, list] = {}       # (màu, bán kính pt) -> [điểm]
        self.texts: list = []                   # (chuỗi, gốc, cỡ, góc, độ dài, màu)
        self.images: list = []                  # (file ảnh | gzip BMP gói trong file, [4 góc giấy: trái dưới, phải dưới,
        #                                         phải trên, trái trên])
        self.embedded = jww.embedded_lookup(t.get("images", []))   # ảnh gói trong file (画像同梱): tên -> gzip BMP
        self.counts: Counter = Counter()
        self.blocks = {b["number"]: b["members"] for b in t["blocks"]}

    def style(self, e: dict) -> tuple | None:
        """(màu, độ dày pt, nét đứt) của nét; None = nét phụ khi in (không vẽ)."""
        color = self.pens(e["color"], e.get("rgb"))
        width = e["width"] / 100 * PT if e.get("width") else self.prt_w.get(e["color"], LINE_W)
        style = e["style"]
        if e["color"] == AUX_PEN or style == AUX_STYLE:          # nét phụ: xám nhạt, mảnh; in thì bỏ
            if self.printing:
                return None
            color, width = (0.72, 0.72, 0.72), 0.2
        pat = JW_LINETYPES.get(style)
        dashes = "[" + " ".join(f"{max(v if v > 0 else -v, 0.05) * PT:.2f}" for v in pat) + "] 0" if pat else None
        return color, round(width, 3), dashes

    def add(self, e: dict, tf: _Affine = _IDENT, depth: int = 0):
        kind = e["type"]
        if kind == "CDataSen":
            key = self.style(e)
            if key is None:
                return
            x1, y1, x2, y2 = e["pts"]
            self.paths.setdefault(key, []).append([tf(x1, y1), tf(x2, y2)])
            self.counts["line"] += 1
        elif kind == "CDataEnko":
            self.arc(e, tf)
        elif kind == "CDataTen":
            if not e["kari"] and not (self.printing and e["color"] == AUX_PEN):    # điểm tạm: không vẽ
                key = (self.pens(e["color"]), self.dot_r.get(e["color"], DOT_R))
                self.dots.setdefault(key, []).append(tf(*e["pt"]))
                self.counts["point"] += 1
        elif kind == "CDataMoji":
            self.text(e, tf)
        elif kind == "CDataSolid":
            p = e["pts"]
            pts = [tf(p[0], p[1]), tf(p[2], p[3]), tf(p[4], p[5]), tf(p[6], p[7])]     # Jw_cad nối theo thứ tự lưu
            self.fills.append((self.pens(e["color"], e.get("rgb"), fill=True), pts))
            self.counts["solid"] += 1
        elif kind == "CDataSunpou":                 # kích thước: đường kích thước, chữ, hai đường dóng
            self.add(e["sen"], tf, depth)
            self.add(e["moji"], tf, depth)
            for part in e.get("parts", [])[:2]:
                x1, y1, x2, y2 = part["pts"]
                if math.hypot(x2 - x1, y2 - y1) > 1e-9:
                    self.add(part, tf, depth)
            self.counts["dim"] += 1
        elif kind == "CDataBlock" and depth < 8:
            x, y, bx, by, rot = e["vals"]
            cs, sn = math.cos(rot), math.sin(rot)
            inner = _Affine(bx * cs, -by * sn, bx * sn, by * cs, x, y).then(tf)
            for m in self.blocks.get(e["number"], []):
                self.add(m, inner, depth + 1)
            self.counts["block"] += 1

    def arc(self, e: dict, tf: _Affine):
        cx, cy, r, start, sweep, tilt, flat = e["vals"]
        key = self.style(e)
        if key is None:
            return
        if e["full"] and math.isclose(flat, 1.0, abs_tol=1e-9) and tf.uniform and key[2] is None:
            self.circles.setdefault(key[:2], []).append((tf(cx, cy), r * tf.scale))
            self.counts["circle"] += 1
            return
        if e["full"]:
            start, sweep = 0.0, 2 * math.pi
        n = int(min(720, max(12, abs(sweep) * r * tf.scale * PT / 1.5)))
        ts = np.linspace(start, start + sweep, n + 1)
        ct, st = math.cos(tilt), math.sin(tilt)
        u, v = r * np.cos(ts), r * flat * np.sin(ts)
        xs, ys = cx + u * ct - v * st, cy + u * st + v * ct
        self.paths.setdefault(key, []).append([tf(x, y) for x, y in zip(xs.tolist(), ys.tolist())])
        self.counts["arc"] += 1

    def text(self, e: dict, tf: _Affine):
        x1, y1, x2, y2, _shu, sx, sy, sp, ang = e["vals"]
        s = e["text"].decode("cp932", "replace")
        if not s.strip() or sy <= 0:
            return
        if abs(x1) < 1e-6 and abs(y1 + 1000) < 1e-6 and _SETTING_TEXT.match(s):    # thiết lập máy in của Jw_cad 8
            return
        if s.startswith(IMAGE_PREFIX):              # ảnh chèn (^@BM tệp,rộng,cao[,…]): vẽ ảnh, không có thì khung
            ref = jww.parse_image_ref(s)
            if ref is None:
                return
            name, w, hh, _ = ref
            a = math.radians(ang)
            ca, sa = math.cos(a), math.sin(a)
            corners = [(x1 + u * ca - v * sa, y1 + u * sa + v * ca) for u, v in ((0, 0), (w, 0), (w, hh), (0, hh), (0, 0))]
            if name.lower().startswith(jww.IMAGE_TEMP):        # ảnh gói trong file
                src = self.embedded.get(name[len(jww.IMAGE_TEMP):].lower())
            else:
                src = Path(name) if Path(name).is_file() else None
            if src is not None:                     # có ảnh: vẽ ảnh (như Jw_cad), không thì khung chỗ ảnh
                self.images.append((src, [tf(*p) for p in corners[:4]]))
            else:
                self.paths.setdefault(((0.6, 0.6, 0.6), 0.3, "[3 2] 0"), []).append([tf(*p) for p in corners])
            self.counts["image"] += 1
            return
        s = jw_plain(s)
        length = math.hypot(x2 - x1, y2 - y1)
        if length <= 0:
            length = len(s.encode("cp932", "replace")) * sx / 2 + max(len(s) - 1, 0) * sp
        # Jw_cad vẽ chữ đúng cỡ ghi trong file (sy = cỡ font); điểm gốc (x1, y1) là đáy ô chữ, đường chân chữ cao
        # hơn jww.TEXT_BASE × sy (đo trực tiếp trên Jw_cad 8.25a)
        a = math.radians(ang)
        d = jww.TEXT_BASE * sy
        self.texts.append((s, tf(x1 - d * math.sin(a), y1 + d * math.cos(a)), sy * tf.scale, ang + tf.angle,
                           length * tf.scale, self.pens(e["color"])))
        self.counts["text"] += 1

    def points(self) -> np.ndarray:
        pts = [p for ps in self.paths.values() for line in ps for p in line]
        pts += [p for fs in self.fills for p in fs[1]]
        pts += [p for ds in self.dots.values() for p in ds]
        for cs in self.circles.values():
            for (x, y), r in cs:
                pts += [(x - r, y - r), (x + r, y + r)]
        for _, corners in self.images:
            pts += corners
        for s, (x, y), size, ang, length, _ in self.texts:
            a = math.radians(ang)
            pts += [(x, y), (x + length * math.cos(a), y + length * math.sin(a))]
        return np.array(pts, float).reshape(-1, 2)


def _paper(t: dict) -> tuple[str, float, float]:
    code = struct.unpack_from("<I", t["raw"], t["header"].zumen_offset)[0]
    return PAPERS.get(code, PAPERS[3])


def _frame(scene: _Scene, pw: float, ph: float) -> tuple[float, float, float, float, bool]:
    """Khung trang (mm giấy): khổ giấy; hình tràn ra ngoài (bỏ vài điểm lạc quá xa) thì nới khung ra."""
    x0, y0, x1, y1 = -pw / 2, -ph / 2, pw / 2, ph / 2
    pts = scene.points()
    if len(pts):
        lo = np.percentile(pts, 0.2, axis=0) if len(pts) > 500 else pts.min(axis=0)
        hi = np.percentile(pts, 99.8, axis=0) if len(pts) > 500 else pts.max(axis=0)
        if lo[0] < x0 - 0.01 * pw or lo[1] < y0 - 0.01 * ph or hi[0] > x1 + 0.01 * pw or hi[1] > y1 + 0.01 * ph:
            m = 0.02 * max(pw, ph)
            return min(x0, lo[0] - m), min(y0, lo[1] - m), max(x1, hi[0] + m), max(y1, hi[1] + m), False
    return x0, y0, x1, y1, True


def build(path, printing: bool = False, setup=None) -> tuple[_Scene, dict]:
    """Đọc file JWW thành các hình trên giấy (layer / nhóm layer ẩn bỏ qua) và thông tin: khổ giấy, tỉ lệ, số hình.
    setup: thiết lập in đọc từ file môi trường Jw_cad (jwf.read_jwf) – thay bảng bút in lưu trong file."""
    t = jww.read_jww(path)
    raw, h = t["raw"], t["header"]
    scales = [struct.unpack_from("<d", raw, o)[0] or 1.0 for o in h.scale_offsets]
    hidden_groups, hidden_layers = _layer_states(t)
    scene = _Scene(t, printing, setup)
    used: Counter = Counter()
    skipped = 0
    for e in t["entities"]:
        g, lay = e["glayer"], e["layer"]
        if g in hidden_groups or (g, lay) in hidden_layers:
            skipped += 1
            continue
        used[g] += 1
        scene.add(e)
    name, pw, ph = _paper(t)
    main = max(used, key=used.get) if used else 0
    info = dict(paper=name, paper_mm=(pw, ph), scale=scales[main], scales=sorted({round(scales[g], 6) for g in used}),
                counts=dict(scene.counts), hidden=skipped, version=h.version)
    return scene, info


def _box(pts) -> tuple[float, float, float, float]:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def draw(page: pymupdf.Page, scene: _Scene, region, at=(0.0, 0.0), k: float = PT, *, mono: bool = False,
         cull: bool = False) -> int:
    """Vẽ các hình của scene lên page: góc trên trái của vùng region (x0, y0, x1, y1 – mm giấy, y lên trên) đặt ở
    at (pt), k pt cho 1 mm giấy. Độ dày nét, mẫu nét đứt giữ nguyên pt (như Jw_cad in thu nhỏ: nét không mảnh đi).
    mono: nét, chữ, điểm màu đen (vùng tô, ảnh giữ màu). cull: chỉ vẽ hình chạm vùng region. Trả về số hình vẽ."""
    x0, y0, x1, y1 = region
    ox, oy = at
    black = (0.0, 0.0, 0.0)

    def P(p) -> pymupdf.Point:                       # mm giấy (y lên trên) -> pt trang (y xuống dưới)
        return pymupdf.Point(ox + (p[0] - x0) * k, oy + (y1 - p[1]) * k)

    def inside(bx0, by0, bx1, by1) -> bool:
        return not cull or (bx1 >= x0 and bx0 <= x1 and by1 >= y0 and by0 <= y1)

    n = 0
    shape = page.new_shape()
    for color, pts in scene.fills:
        if inside(*_box(pts)):
            shape.draw_polyline([P(p) for p in pts])
            shape.finish(fill=color, color=None, closePath=True)
            n += 1
    shape.commit()                                   # vùng tô (nền trang, ô màu) xuống dưới cùng
    for src, corners in scene.images:               # ảnh đè lên nền như trong PDF / Jw_cad, nét và chữ đè lên ảnh
        if not inside(*_box(corners)):
            continue
        pts = [P(c) for c in corners]
        rect = pymupdf.Rect(min(q.x for q in pts), min(q.y for q in pts), max(q.x for q in pts), max(q.y for q in pts))
        try:
            if isinstance(src, bytes):
                page.insert_image(rect, stream=jww.gunzip_image(src), keep_proportion=False)
            else:
                page.insert_image(rect, filename=str(src), keep_proportion=False)
            n += 1
        except Exception:                            # file ảnh hỏng / dạng PyMuPDF không đọc: bỏ qua ảnh đó
            continue
    # nét, đường tròn, điểm: ghi thẳng lệnh vẽ PDF (Shape.draw_polyline chậm với vài chục nghìn nét)
    H = page.rect.height
    ax, bx, by = k, ox - x0 * k, H - oy - y1 * k     # x_pdf = ax·x + bx, y_pdf = ax·y + by (gốc dưới trái)
    ops: list[str] = []

    def rgb(c) -> str:
        c = black if mono else c
        return f"{c[0]:.4g} {c[1]:.4g} {c[2]:.4g}"

    for (color, width, dashes), lines in scene.paths.items():
        seg: list[str] = []
        for line in lines:
            if cull:
                if len(line) == 2:
                    (xa, ya), (xb, yb) = line
                    if max(xa, xb) < x0 or min(xa, xb) > x1 or max(ya, yb) < y0 or min(ya, yb) > y1:
                        continue
                elif not inside(*_box(line)):
                    continue
            x, y = line[0]
            seg.append(f"{ax * x + bx:.3f} {ax * y + by:.3f} m")
            seg += [f"{ax * x + bx:.3f} {ax * y + by:.3f} l" for x, y in line[1:]]
            n += 1
        if seg:
            ops.append(f"{rgb(color)} RG {width:.4g} w {dashes or '[] 0'} d {1 if dashes else 0} J 0 j")
            ops += seg
            ops.append("S")
    kc = 0.5523                                      # Bézier xấp xỉ 1/4 đường tròn

    def circle(cx, cy, r) -> str:                      # 4 đoạn Bézier
        X, Y, R = ax * cx + bx, ax * cy + by, r
        q = R * kc
        return (f"{X + R:.3f} {Y:.3f} m {X + R:.3f} {Y + q:.3f} {X + q:.3f} {Y + R:.3f} {X:.3f} {Y + R:.3f} c "
                f"{X - q:.3f} {Y + R:.3f} {X - R:.3f} {Y + q:.3f} {X - R:.3f} {Y:.3f} c "
                f"{X - R:.3f} {Y - q:.3f} {X - q:.3f} {Y - R:.3f} {X:.3f} {Y - R:.3f} c "
                f"{X + q:.3f} {Y - R:.3f} {X + R:.3f} {Y - q:.3f} {X + R:.3f} {Y:.3f} c h")

    for (color, width), cs in scene.circles.items():
        seg = [circle(c[0], c[1], r * k) for c, r in cs if inside(c[0] - r, c[1] - r, c[0] + r, c[1] + r)]
        if seg:
            ops.append(f"{rgb(color)} RG {width:.4g} w [] 0 d 0 J")
            ops += seg
            ops.append("S")
            n += len(seg)
    for (color, rad), ds in scene.dots.items():
        seg = [circle(d[0], d[1], rad) for d in ds if inside(d[0], d[1], d[0], d[1])]
        if seg:
            ops.append(f"{rgb(color)} rg")
            ops += seg
            ops.append("f")
            n += len(seg)
    if ops:
        doc = page.parent
        xref = doc.get_new_xref()
        doc.update_object(xref, "<<>>")
        doc.update_stream(xref, ("q\n" + "\n".join(ops) + "\nQ\n").encode(), new=True)
        doc.xref_set_key(page.xref, "Contents", "[" + " ".join(f"{x} 0 R" for x in [*page.get_contents(), xref])
                         + "]")
    shape = page.new_shape()

    # chữ: cùng một Shape, ghi vào trang một lần (chèn từng chữ vào trang thì mỗi lần PyMuPDF quét lại cả trang)
    font = _font_file()
    fname = "jwgothic" if font else "japan"
    for s, base, size, ang, length, color in scene.texts:
        fs = size * k
        if fs < 0.3 or not inside(base[0], base[1], base[0], base[1]):
            continue
        natural = pymupdf.get_text_length(s, fontname="japan", fontsize=fs) if not font else _width(s) * fs
        stretch = length * k / natural if natural > 0 and length > 0 else 1.0
        p = P(base)
        m = pymupdf.Matrix(stretch, 0, 0, 1, 0, 0) * pymupdf.Matrix(ang)
        try:
            shape.insert_text(p, s, fontsize=fs, fontname=fname, fontfile=font, color=black if mono else color,
                              morph=(p, m))
            n += 1
        except Exception:                            # ký tự font không có: bỏ qua chữ đó, không làm hỏng cả trang
            continue
    shape.commit()
    return n


def clip_to(page: pymupdf.Page, rect: pymupdf.Rect):
    """Mọi thứ đã vẽ trên page chỉ hiện trong rect (pt) – hình chạm mép vùng in bị cắt như khi in từ Jw_cad."""
    doc = page.parent
    h = page.rect.height
    pre, post = doc.get_new_xref(), doc.get_new_xref()
    for x, data in ((pre, f"q {rect.x0:.3f} {h - rect.y1:.3f} {rect.width:.3f} {rect.height:.3f} re W n\n"),
                    (post, "\nQ\n")):
        doc.update_object(x, "<<>>")
        doc.update_stream(x, data.encode(), new=True)
    xs = [pre, *page.get_contents(), post]
    doc.xref_set_key(page.xref, "Contents", "[" + " ".join(f"{x} 0 R" for x in xs) + "]")


def render_jww(path) -> tuple[bytes, dict]:
    """Vẽ file JWW thành PDF một trang. Trả về (PDF, thông tin: khổ giấy, tỉ lệ chính, số hình…)."""
    scene, info = build(path)
    pw, ph = info["paper_mm"]
    x0, y0, x1, y1, on_paper = _frame(scene, pw, ph)
    info["on_paper"] = on_paper
    doc = pymupdf.open()
    page = doc.new_page(width=(x1 - x0) * PT, height=(y1 - y0) * PT)
    if not on_paper:                                 # hình tràn khổ giấy: vẽ viền giấy cho dễ nhận
        shape = page.new_shape()
        shape.draw_rect(pymupdf.Rect(((-pw / 2) - x0) * PT, (y1 - ph / 2) * PT, (pw / 2 - x0) * PT,
                                     (y1 + ph / 2) * PT))
        shape.finish(color=(0.75, 0.75, 0.75), width=0.5, dashes="[4 3] 0")
        shape.commit()
    draw(page, scene, (x0, y0, x1, y1))
    if _font_file():
        doc.subset_fonts()
    pdf = doc.tobytes(deflate=True)
    doc.close()
    return pdf, info


def _width(s: str) -> float:
    """Độ rộng chuỗi theo ＭＳ ゴシック (em): ký tự 1 byte nửa ô, 2 byte một ô."""
    return sum(0.5 if len(c.encode("cp932", "replace")) == 1 else 1.0 for c in s)


def describe(info: dict) -> str:
    """Một dòng mô tả cho khung xem."""
    from i18n import t as tr
    c = info["counts"]
    parts = [tr("khổ {p}", p=info["paper"]), tr("tỉ lệ 1/{s}", s=f"{info['scale']:g}")]
    if len(info["scales"]) > 1:
        parts[-1] += " (" + ", ".join(f"1/{s:g}" for s in info["scales"]) + ")"
    names = (("line", "nét"), ("arc", "cung"), ("circle", "tròn"), ("text", "chữ"), ("dim", "kích thước"),
             ("solid", "tô"), ("point", "điểm"), ("block", "khối"), ("image", "ảnh"))
    parts.append(", ".join(f"{c[k]} {tr(v)}" for k, v in names if c.get(k)))
    if info["hidden"]:
        parts.append(tr("{n} hình ở layer ẩn không vẽ", n=info["hidden"]))
    return "  ·  ".join(parts)
