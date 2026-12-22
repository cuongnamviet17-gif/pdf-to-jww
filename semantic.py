"""Nhận biết ý nghĩa nét vẽ sau khi chuyển một trang PDF: kích thước (寸法), trục (通り芯),
chữ, nét đứt, vùng tô — để chia layer theo loại và dựng lại đối tượng kích thước.

Làm việc trên các entity ezdxf của một trang. `unit` = đơn vị bản vẽ trên 1 mm giấy,
`real_per_unit` = mm thật trên 1 đơn vị bản vẽ (để so với số ghi trên kích thước).
"""
from __future__ import annotations

import math
import re
import unicodedata

import ezdxf
import numpy as np
from ezdxf.math import Vec2

# loại -> (tên layer DXF R2010/JWW, tên layer DXF R12, (nhóm layer, layer) trong Jw_cad)
# Khung bản vẽ/khung tên ở nhóm 1 "図枠関連" (1-0 図面枠, 1-4 タイトル) như các bản vẽ Jw_cad của người dùng.
KINDS = {
    "grid": ("通り芯", "GRID", (0, 0)),
    "line": ("一般線", "LINE", (0, 1)),
    "dashed": ("破線", "DASHED", (0, 2)),
    "dim": ("寸法", "DIM", (0, 6)),
    "text": ("文字", "TEXT", (0, 7)),
    "fill": ("ソリッド", "FILL", (0, 11)),
    "image": ("画像", "IMAGE", (0, 12)),                  # ảnh dán trong PDF (bản scan, bản vẽ tham khảo)
    "frame": ("図面枠", "FRAME", (1, 0)),
    "title": ("タイトル", "TITLE", (1, 4)),
    "glyph": ("文字線(OCR前)", "OCR_GLYPH", (0, 15)),     # nét chữ gốc của trang đã OCR – layer ẩn
}
GLYPH_LAYERS = {KINDS["glyph"][0], KINDS["glyph"][1]}
GROUP_NAMES = {0: "PDF", 1: "図枠関連"}
_LABEL = re.compile(r"^(SCALE|縮尺|DATE|日付|NO\.?|図\s*番|図\s*面?\s*名|S?H?EE?T\s*[・･.\s]?\s*TITLE|"
                    r"PROJECT\s*[・･.\s]?\s*TITLE|DRAWING\s*(NO\.?|TITLE|NAME)|工\s*事\s*名(称)?|設\s*計|"
                    r"作\s*成|検\s*図|承\s*認|製\s*図)$", re.I)
# cờ thuộc tính của Jw_cad (m_sFlg) cho phần tử kích thước – như file Jw_cad tự vẽ
JW_FLAG_DIM_LINE = 0x2000
JW_FLAG_DIM_TEXT = 0x4010
JW_FLAG_DIM_POINT = 0x0040

CHAIN_STYLES = {"5", "6", "7", "8"}
DASH_STYLES = {"2", "3", "4"}
_NUM = re.compile(r"^\s*(\d{1,3}(?:,\s*\d{3})+|\d+)(\.\d+)?\s*$")
_LT_JW = re.compile(r"^PDF_JW(\d)_")
# tên kiểu nét chuẩn Jw_cad trong DXF xuất ra (DXF_HDR.DAT) -> số kiểu nét
_JW_NAMES = {"DASHED1": "2", "DASHED2": "3", "DASHED3": "4", "CENTER1": "5", "CENTER2": "6", "PHANTOM1": "7",
             "PHANTOM2": "8"}


def _jw_style(linetype: str) -> str | None:
    """Số kiểu nét Jw_cad của một linetype: PDF_JW<n>_… (bản nháp cho JWW) hoặc tên chuẩn DASHED1… (DXF)."""
    m = _LT_JW.match(linetype or "")
    return m.group(1) if m else _JW_NAMES.get((linetype or "").upper())


def side_data(doc) -> tuple[dict, dict]:
    """Dữ liệu kèm theo bản vẽ cho bước xuất JWW: màu RGB gốc và cờ Jw_cad theo handle."""
    if not hasattr(doc, "_pdf_rgb"):
        doc._pdf_rgb = {}
        doc._jw_flag = {}
    return doc._pdf_rgb, doc._jw_flag


def _layer_rgb(doc, e) -> tuple | None:
    m = re.search(r"_([0-9A-F]{6})$", e.dxf.layer)
    if m:
        v = int(m.group(1), 16)
        return (v >> 16, v >> 8 & 255, v & 255)
    if e.dxf.hasattr("true_color"):
        return ezdxf.colors.int2rgb(e.dxf.true_color)
    return None


def _value(text: str) -> float | None:
    m = _NUM.match(unicodedata.normalize("NFKC", text))
    if not m:
        return None
    return float(re.sub(r"[,\s]", "", m.group(1)) + (m.group(2) or ""))


class _Text:
    def __init__(self, e, metrics):
        self.e = e
        self.h = e.dxf.height
        a = math.radians(e.dxf.rotation)
        self.u = Vec2(math.cos(a), math.sin(a))
        self.n = Vec2(-self.u.y, self.u.x)
        em = self.h / (metrics.cap_ratio if metrics else 0.72)
        w = metrics.width_em(e.dxf.text) if metrics else None
        self.length = (w if w else len(e.dxf.text) * 0.5) * em * e.dxf.get("width", 1.0)
        self.center = Vec2(e.dxf.insert) + self.u * (self.length / 2) + self.n * (self.h / 2)


def analyze_page(doc, entities: list, *, unit: float, real_per_unit: float, metrics=None,
                 layer_by_kind: bool = True, make_dims: bool = True, r12: bool = False,
                 for_jww: bool = False) -> dict:
    """Phân loại các entity của một trang; trả về số liệu {dims, grid}."""
    rgb_of, flag_of = side_data(doc)
    msp = doc.modelspace()
    entities = [e for e in entities if e.dxf.layer not in GLYPH_LAYERS]      # nét chữ đã OCR: giữ nguyên layer
    tol = 0.12 * unit                       # khớp điểm: ~3 bước làm tròn của PDF
    lines = [e for e in entities if e.dxftype() == "LINE"]
    circles = [e for e in entities if e.dxftype() == "CIRCLE"]
    texts = [_Text(e, metrics) for e in entities if e.dxftype() == "TEXT"]
    kind: dict = {}                          # handle -> (entity, loại)
    stats = {"dims": 0, "grid": 0}

    # ---- giữ màu gốc trước khi đổi layer
    for e in entities:
        rgb = _layer_rgb(doc, e)
        if rgb is not None:
            rgb_of[e.dxf.handle] = rgb

    # ---- kích thước: số đo + đường kích thước song song có độ dài khớp số đo
    line_geo = []
    for e in lines:
        a, b = Vec2(e.dxf.start), Vec2(e.dxf.end)
        L = a.distance(b)
        if L > 0:
            line_geo.append((e, a, b, L, (b - a) / L))
    dot_centers = [(Vec2(c.dxf.center), c) for c in circles if c.dxf.radius <= 1.0 * unit]
    break_cache: dict = {}
    # toạ độ mọi đường dạng mảng: tìm đường dóng cắt đường kích thước một lượt bằng numpy (trang 100 000 nét)
    geo_index = {id(g[0]): i for i, g in enumerate(line_geo)}
    P = np.array([(p.x, p.y) for _, p, _, _, _ in line_geo], float).reshape(-1, 2)
    Q = np.array([(q.x, q.y) for _, _, q, _, _ in line_geo], float).reshape(-1, 2)
    U = np.array([(w.x, w.y) for _, _, _, _, w in line_geo], float).reshape(-1, 2)

    def breaks(e, a, L, u) -> list[float]:
        """Các điểm chia trên đường kích thước: hai đầu, chấm, chỗ cắt/chạm đường dóng vuông góc."""
        if e.dxf.handle not in break_cache:
            pts = [0.0, L]
            n = Vec2(-u.y, u.x)
            for c, _ in dot_centers:
                rel = c - a
                if abs(rel.dot(n)) <= tol and -tol <= rel.dot(u) <= L + tol:
                    pts.append(rel.dot(u))
            # giao điểm của các đường dóng (gần vuông góc) với đường kích thước
            d1 = (P[:, 0] - a.x) * n.x + (P[:, 1] - a.y) * n.y
            d2 = (Q[:, 0] - a.x) * n.x + (Q[:, 1] - a.y) * n.y
            ok = (np.abs(U[:, 0] * u.x + U[:, 1] * u.y) <= 0.05) & ~((d1 > tol) & (d2 > tol))                 & ~((d1 < -tol) & (d2 < -tol))
            if id(e) in geo_index:
                ok[geo_index[id(e)]] = False
            idx = np.nonzero(ok)[0]
            if len(idx):
                dd = d1[idx] - d2[idx]
                f = np.where(np.abs(dd) > 1e-12, d1[idx] / np.where(np.abs(dd) > 1e-12, dd, 1.0), 0.0)
                x = P[idx] + (Q[idx] - P[idx]) * f[:, None]
                s_ = (x[:, 0] - a.x) * u.x + (x[:, 1] - a.y) * u.y
                pts += [float(v) for v in s_[(s_ >= -tol) & (s_ <= L + tol)]]
            pts = sorted(min(max(x, 0.0), L) for x in pts)
            merged = [pts[0]]
            for x in pts[1:]:
                if x - merged[-1] > tol:
                    merged.append(x)
            break_cache[e.dxf.handle] = merged
        return break_cache[e.dxf.handle]

    dims = []
    intervals: dict = {}          # handle đường kích thước -> [(t0, t1)] đã dùng
    for t in texts:
        v = _value(t.e.dxf.text)
        if v is None or v <= 0:
            continue
        best = None
        for e, a, b, L, u in line_geo:
            if abs(u.x * t.u.y - u.y * t.u.x) > 0.02:            # không song song với chữ
                continue
            rel = t.center - a
            along = rel.dot(u)
            dist = abs(rel.x * -u.y + rel.y * u.x)
            if not (0.1 * t.h <= dist <= 2.5 * t.h and 0 <= along <= L):
                continue
            bs = breaks(e, a, L, u)
            # khoảng giữa hai điểm chia chứa tâm chữ (kích thước nối tiếp dùng chung một đường)
            for t0, t1 in zip(bs, bs[1:]):
                if t0 <= along <= t1:
                    err = abs((t1 - t0) * real_per_unit - v)
                    if err <= 0.004 * v + 0.25 * unit * real_per_unit and (best is None or err < best[0]):
                        best = (err, e, a + u * t0, a + u * t1, u, (t0, t1))
                    break
        if best is None:
            continue
        _, e, a, b, u, iv = best
        if iv in intervals.get(e.dxf.handle, []):
            continue
        intervals.setdefault(e.dxf.handle, []).append(iv)
        members = {"line": e, "text": t, "marks": [], "ext": [], "interval": iv}
        for c, cent in ((c, Vec2(c.dxf.center)) for _, c in dot_centers):   # chấm ở hai đầu
            if min(cent.distance(a), cent.distance(b)) <= tol:
                members["marks"].append(c)
        for f, p, q, L2, u2 in line_geo:
            if f is e:
                continue
            perp = abs(u2.dot(u)) < 0.05
            if perp:                                           # đường dóng đi qua/chạm đầu kích thước
                n = Vec2(-u.y, u.x)
                for x in (a, b):
                    d1, d2 = (p - x).dot(n), (q - x).dot(n)
                    if abs((p - x).dot(u)) <= tol and (d1 * d2 <= 0 or min(abs(d1), abs(d2)) <= tol):
                        members["ext"].append(f)
                        break
            elif L2 <= 3.0 * unit:                             # gạch chéo / mũi tên ở đầu
                mid = (p + q) / 2
                if min(mid.distance(a), mid.distance(b)) <= L2 / 2 + tol:
                    members["marks"].append(f)
        dims.append((members, a, b, u))

    # ---- trục: nét chấm gạch + vòng tròn có ký hiệu trục bên trong
    for e in lines:
        if _jw_style(e.dxf.get("linetype", "")) in CHAIN_STYLES:
            kind[e.dxf.handle] = (e, "grid")
    for c in circles:
        r = c.dxf.radius / unit
        if 2.0 <= r <= 8.0:
            cc = Vec2(c.dxf.center)
            inside = [t for t in texts if t.e.dxf.text.strip() and len(t.e.dxf.text.strip()) <= 4
                      and t.center.distance(cc) <= c.dxf.radius * 0.8]
            if inside:
                kind[c.dxf.handle] = (c, "grid")
                for t in inside:
                    kind[t.e.dxf.handle] = (t.e, "grid")
                stats["grid"] += 1

    for members, a, b, u in dims:
        for x in [members["line"], members["text"].e] + members["marks"] + members["ext"]:
            kind[x.dxf.handle] = (x, "dim")
        flag_of[members["line"].dxf.handle] = JW_FLAG_DIM_LINE
        flag_of[members["text"].e.dxf.handle] = JW_FLAG_DIM_TEXT
        for x in members["ext"] + [m for m in members["marks"] if m.dxftype() == "LINE"]:
            flag_of[x.dxf.handle] = JW_FLAG_DIM_LINE
        for x in members["marks"]:
            if x.dxftype() == "CIRCLE":
                flag_of[x.dxf.handle] = JW_FLAG_DIM_POINT
    stats["dims"] = len(dims)

    # ---- khung bản vẽ và khung tên
    frame_ids, title_box = _frame_and_title(entities, texts, tol)
    stats["frame"] = len(frame_ids)

    # ---- các loại còn lại
    for e in entities:
        if e.dxf.handle in kind:
            continue
        t = e.dxftype()
        if e.dxf.handle in frame_ids:
            k = "frame"
        elif title_box and _inside(e, title_box):
            k = "title"
            stats["title"] = stats.get("title", 0) + 1
        elif t in ("TEXT", "MTEXT"):
            k = "text"
        elif t in ("SOLID", "HATCH"):
            k = "fill"
        else:
            lt = e.dxf.get("linetype", "")
            dashed = _jw_style(lt) in DASH_STYLES or lt.startswith("PDF_DASH")
            k = "dashed" if dashed else "line"
        kind[e.dxf.handle] = (e, k)

    if layer_by_kind:
        for e, k in kind.values():
            _set_layer(doc, e, k, rgb_of, r12)

    # ---- DXF R2000+: thay đường + chữ + chấm bằng đối tượng DIMENSION
    if make_dims and not r12 and not for_jww:
        cut: dict = {}
        for members, a, b, u in dims:          # dựng hết trước, xoá sau (chấm dùng chung giữa hai kích thước)
            _make_dimension(doc, msp, members, a, b, u, unit, rgb_of)
            line = members["line"]
            cut.setdefault(line.dxf.handle, (line, []))[1].append(members["interval"])
        for members, a, b, u in dims:
            for x in [members["text"].e] + members["marks"]:
                if x.is_alive and x.dxf.handle not in cut:
                    msp.delete_entity(x)
        for line, ivs in cut.values():
            _keep_rest(msp, line, ivs, tol)
    return stats


def _points(e) -> list:
    """Các điểm đặc trưng của entity (để biết nó nằm trong vùng nào)."""
    t = e.dxftype()
    if t == "LINE":
        return [Vec2(e.dxf.start), Vec2(e.dxf.end)]
    if t in ("CIRCLE", "ARC"):
        c, r = Vec2(e.dxf.center), e.dxf.radius
        return [c + Vec2(r, 0), c - Vec2(r, 0), c + Vec2(0, r), c - Vec2(0, r)]
    if t == "TEXT":
        return [Vec2(e.dxf.insert)]
    if t == "MTEXT":
        return [Vec2(e.dxf.insert)]
    if t == "LWPOLYLINE":
        return [Vec2(p[:2]) for p in e.get_points()]
    if t == "SOLID":
        return [Vec2(e.dxf.vtx0), Vec2(e.dxf.vtx1), Vec2(e.dxf.vtx2)]
    try:
        from ezdxf import bbox
        b = bbox.extents([e])
        return [Vec2(b.extmin), Vec2(b.extmax)] if b.has_data else []
    except Exception:
        return []


def _inside(e, box) -> bool:
    x0, y0, x1, y1 = box
    pts = _points(e)
    return bool(pts) and all(x0 <= p.x <= x1 and y0 <= p.y <= y1 for p in pts)


def _frame_and_title(entities, texts, tol) -> tuple[set, tuple | None]:
    """Khung bản vẽ: nét ngang/dọc dài ≥ 70 % bản vẽ nằm sát mép (kể cả hình chữ nhật polyline).
    Khung tên: vùng góc phải dưới, từ nét ngang gần nhất phía trên cụm nhãn (SCALE, DATE, NO, TITLE…)
    chạy tới mép phải khung, xuống tới mép dưới khung. Trả về (handle nét khung, (x0, y0, x1, y1) | None)."""
    segs = []                                    # (handle, a, b)
    for e in entities:
        if e.dxftype() == "LINE":
            segs.append((e.dxf.handle, Vec2(e.dxf.start), Vec2(e.dxf.end)))
        elif e.dxftype() == "LWPOLYLINE":
            pts = [Vec2(p[:2]) for p in e.get_points()]
            pts += pts[:1] if e.closed else []
            segs += [(e.dxf.handle, a, b) for a, b in zip(pts, pts[1:])]
    if not segs:
        return set(), None
    xs = [p.x for _, a, b in segs for p in (a, b)]
    ys = [p.y for _, a, b in segs for p in (a, b)]
    X0, X1, Y0, Y1 = min(xs), max(xs), min(ys), max(ys)
    W, H = X1 - X0, Y1 - Y0
    if W <= 0 or H <= 0:
        return set(), None
    horiz = [(h, min(a.x, b.x), max(a.x, b.x), (a.y + b.y) / 2) for h, a, b in segs if abs(a.y - b.y) <= tol]
    vert = [(h, min(a.y, b.y), max(a.y, b.y), (a.x + b.x) / 2) for h, a, b in segs if abs(a.x - b.x) <= tol]
    edge_w, edge_h = 0.08 * W, 0.08 * H
    top = [s for s in horiz if s[2] - s[1] >= 0.7 * W and (s[3] <= Y0 + edge_h or s[3] >= Y1 - edge_h)]
    side = [s for s in vert if s[2] - s[1] >= 0.7 * H and (s[3] <= X0 + edge_w or s[3] >= X1 - edge_w)]
    if not top or not side:                      # không có khung
        return set(), None
    frame = {s[0] for s in top + side}
    # mép trong của khung (khung đôi: lấy đường phía trong)
    bottom = max((s[3] for s in top if s[3] <= Y0 + edge_h), default=Y0)
    right = min((s[3] for s in side if s[3] >= X1 - edge_w), default=X1)

    labels = [t for t in texts if _LABEL.match(unicodedata.normalize("NFKC", t.e.dxf.text).strip())
              and t.center.x >= X0 + 0.5 * W and t.center.y <= Y0 + 0.5 * H]
    if len(labels) < 2:
        return frame, None
    # cụm nhãn gần góc phải dưới nhất: nhãn cùng cỡ chữ, gần nhau (bảng "No." trong bản vẽ không tính)
    labels.sort(key=lambda t: (right - t.center.x) + (t.center.y - bottom))
    first = labels[0]
    core = [t for t in labels if t.center.distance(first.center) <= 0.12 * max(W, H)
            and max(t.h, first.h) <= 1.5 * min(t.h, first.h)]
    if len(core) < 2:
        return frame, None
    label_top = max(t.center.y + t.h for t in core)
    label_left = min(t.center.x for t in core)
    cands = [s for s in horiz if s[3] >= label_top - tol and s[2] >= right - 3 * tol and s[1] <= label_left
             and s[0] not in frame]
    if not cands:
        return frame, None
    _, x_left, _, y_top = min(cands, key=lambda s: s[3])
    # tới mép ngoài cùng của bản vẽ: con dấu… có thể thò ra ngoài khung
    return frame, (x_left - tol, Y0 - tol, X1 + tol, y_top + tol)


def _keep_rest(msp, line, ivs: list, tol: float):
    """Xoá đường kích thước, chỉ giữ lại các đoạn không thuộc kích thước nào."""
    a, b = Vec2(line.dxf.start), Vec2(line.dxf.end)
    L = a.distance(b)
    u = (b - a) / L
    pos = 0.0
    for t0, t1 in sorted(ivs):
        if t0 - pos > tol:
            msp.add_line(a + u * pos, a + u * t0, dxfattribs=line.dxfattribs(drop={"handle", "owner"}))
        pos = max(pos, t1)
    if L - pos > tol:
        msp.add_line(a + u * pos, b, dxfattribs=line.dxfattribs(drop={"handle", "owner"}))
    msp.delete_entity(line)


def _set_layer(doc, e, k: str, rgb_of: dict, r12: bool):
    rgb = rgb_of.get(e.dxf.handle)
    if rgb is not None and max(rgb) >= 30:                   # giữ màu khi rời layer theo màu
        if r12:
            e.dxf.color = _nearest_aci(rgb)
        else:
            e.rgb = rgb
    name = KINDS[k][1] if r12 else KINDS[k][0]
    if name not in doc.layers:
        doc.layers.add(name)
    e.dxf.layer = name


_ACI = None
_ACI_OF: dict = {}          # màu đã tra (một trang chỉ có vài màu nhưng hàng chục nghìn nét)


def _nearest_aci(rgb) -> int:
    global _ACI
    key = tuple(rgb)
    if key in _ACI_OF:
        return _ACI_OF[key]
    if _ACI is None:
        _ACI = {i: ezdxf.colors.aci2rgb(i) for i in range(1, 256)}
    if max(rgb) < 30 or min(rgb) > 235:
        aci = 7
    else:
        aci = min(_ACI, key=lambda i: sum((x - y) ** 2 for x, y in zip(_ACI[i], rgb)))
    _ACI_OF[key] = aci
    return aci


def _make_dimension(doc, msp, members, a: Vec2, b: Vec2, u: Vec2, unit: float, rgb_of: dict) -> bool:
    t = members["text"]
    marks = members["marks"]
    dots = [m for m in marks if m.dxftype() == "CIRCLE"]
    if dots:
        arrow, size = "DOTSMALL", max(m.dxf.radius for m in dots) * 2
    elif marks:
        arrow, size = "OBLIQUE", max(Vec2(m.dxf.start).distance(Vec2(m.dxf.end)) for m in marks) / 1.414
    else:
        arrow, size = "NONE", 0.0
    key = f"PDF_DIM_{arrow}_{round(t.h / unit, 2)}_{round(size / unit, 2)}".replace(".", "_")
    if key not in doc.dimstyles:
        doc.dimstyles.new(key, dxfattribs={
            "dimtxt": t.h, "dimasz": max(size, 1e-6), "dimblk": arrow,
            "dimexo": 0, "dimexe": 0, "dimse1": 1, "dimse2": 1, "dimgap": 0.3 * unit, "dimtad": 0,
            "dimtih": 0, "dimtoh": 0, "dimdec": 0, "dimclrd": 0, "dimclrt": 0, "dimscale": 1,
            "dimtxsty": t.e.dxf.style, "dimtmove": 2})
    angle = math.degrees(math.atan2(u.y, u.x))
    att = {"layer": members["line"].dxf.layer}
    rgb = rgb_of.get(members["line"].dxf.handle)
    dim = msp.add_linear_dim(base=a, p1=a, p2=b, angle=angle, text=t.e.dxf.text, dimstyle=key, dxfattribs=att)
    dim.set_location(t.center, leader=False, relative=False)
    r = dim.render()
    if rgb is not None and max(rgb) >= 30:
        r.dimension.rgb = rgb
    return True
