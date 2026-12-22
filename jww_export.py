"""Chuyển bản vẽ ezdxf (mm trên giấy, dựng ở chế độ R12) sang file JWW của Jw_cad."""
from __future__ import annotations

import math
import re
import struct
from collections import Counter
from pathlib import Path

import ezdxf

import jww
import semantic
from i18n import t as tr

TEMPLATE = Path(__file__).with_name("jww_template.jww")

# khổ giấy Jw_cad: mã -> (rộng, cao) mm, khổ ngang
PAPER_SIZES = {0: (1189, 841), 1: (841, 594), 2: (594, 420), 3: (420, 297), 4: (297, 210)}
BLACK_PEN = 2          # màu nét chuẩn số 2 (đen khi in)
SOLID_RGB_PEN = 10     # màu 10: SOLID tô bằng RGB tuỳ ý
SXF_BASE = 100         # màu SXF mở rộng: 100 + chỉ số trong bảng màu của header
# Cỡ chữ Jw_cad = cỡ font (em) của chữ trong PDF; điểm gốc là đáy ô chữ – xem jww.TEXT_BASE
# (đo trực tiếp trên Jw_cad: PDF -> JWW -> Jw_cad khớp khung chữ với PDF).
FONT = "ＭＳ ゴシック"

_LAYER_RGB = re.compile(r"_([0-9A-F]{6})$")


def load_template(path=None) -> dict:
    """File JWW mẫu cho file xuất ra.

    Mặc định là jww_template.jww. File của người dùng (bản vẽ JWW bất kỳ) thì chỉ giữ phần thiết lập
    trong header – tên layer, màu và độ dày nét in, màu SXF, …; bỏ hết hình, khối và ảnh đính kèm.
    """
    if not path:
        return jww.read_jww(TEMPLATE)
    t = jww.read_jww(path)
    raw = bytearray(t["raw"][:t["lists_end"]] + (struct.pack("<I", 0) if t["header"].version >= 700 else b""))
    # nhóm layer/layer đang ẩn (0) hay chỉ hiện (1) -> 編集可能 (2), bỏ khoá; 3 = đang ghi thì giữ.
    # Để hình xuất ra không bị ẩn trong layer người dùng đang tắt.
    def editable(pos):
        if struct.unpack_from("<I", raw, pos)[0] < 2:
            struct.pack_into("<I", raw, pos, 2)

    for off in t["header"].scale_offsets:          # [trạng thái][layer ghi][tỉ lệ][khoá] + 16 × [trạng thái][khoá]
        editable(off - 8)
        struct.pack_into("<I", raw, off + 8, 0)
        for n in range(16):
            editable(off + 12 + 8 * n)
            struct.pack_into("<I", raw, off + 16 + 8 * n, 0)
    t["raw"] = bytes(raw)
    t["blocks"] = []
    t["entities"] = []
    return t


def _half_extent(objs: list[dict]) -> tuple[float, float]:
    """Nửa bề rộng / chiều cao (mm giấy, tính từ tâm tờ giấy) mà nét và đường tròn chiếm."""
    ax = ay = 0.0
    for o in objs:
        if o["type"] == "CDataSen":
            x1, y1, x2, y2 = o["pts"]
            ax, ay = max(ax, abs(x1), abs(x2)), max(ay, abs(y1), abs(y2))
        elif o["type"] == "CDataEnko":
            cx, cy, r, start, sweep = o["vals"][:5]
            if o["full"]:
                ax, ay = max(ax, abs(cx) + r), max(ay, abs(cy) + r)
                continue
            # cung: hai đầu mút và các điểm cực (0°, 90°, 180°, 270°) nằm trong cung – không phải cả đường tròn
            angles = [start, start + sweep] + [k * math.pi / 2 for k in range(8)
                                               if 0 <= (k * math.pi / 2 - start) % (2 * math.pi) <= sweep]
            for a in angles:
                ax, ay = max(ax, abs(cx + r * math.cos(a))), max(ay, abs(cy + r * math.sin(a)))
    return ax, ay


def paper_code(w: float, h: float) -> int:
    """Mã khổ giấy A0–A4 nhỏ nhất chứa trọn trang w × h (mm). Khổ giấy Jw_cad luôn nằm ngang: trang A4 dọc
    (210 × 297) cần khung A3 – khung A4 ngang (297 × 210) để bản vẽ thò ra ngoài 43 mm ở cả trên lẫn dưới."""
    for code in (4, 3, 2, 1, 0):
        pw, ph = PAPER_SIZES[code]
        if w <= pw + 5 and h <= ph + 5:
            return code
    return 0


class _Palette:
    """Chọn màu Jw_cad gần nhất cho một màu RGB của PDF."""

    def __init__(self, t: dict):
        raw, h = t["raw"], t["header"]
        self.sxf = []
        if h.sxf_color_offset:
            for n in range(1, 17):   # 16 màu SXF chuẩn
                c = struct.unpack_from("<I", raw, h.sxf_color_offset + 8 * n)[0]
                self.sxf.append((SXF_BASE + n, (c & 255, c >> 8 & 255, c >> 16 & 255)))
        self.cache: dict = {}

    def pen(self, rgb) -> int:
        if rgb is None or max(rgb) < 40 or min(rgb) > 235:   # đen (và trắng – thường là nét đen đảo màu)
            return BLACK_PEN
        if rgb not in self.cache:
            cands = [(n, c) for n, c in self.sxf if 40 <= max(c) and min(c) <= 235]
            self.cache[rgb] = min(cands, key=lambda nc: sum((a - b) ** 2 for a, b in zip(nc[1], rgb)))[0] \
                if cands else BLACK_PEN
        return self.cache[rgb]


_JW_LTYPE = re.compile(r"^PDF_JW(\d)_")


def _jw_style(linetype: str) -> int:
    """Kiểu nét Jw_cad: nét đứt đã gộp mang sẵn số (PDF_JW5_… = 一点鎖1); nét đứt gốc của PDF -> 点線2."""
    m = _JW_LTYPE.match(linetype or "")
    if m:
        return int(m.group(1))
    return 3 if (linetype or "").startswith("PDF_DASH") else 1


def _entity_rgb(e) -> tuple | None:
    m = _LAYER_RGB.search(e.dxf.layer)
    if m:
        v = int(m.group(1), 16)
        return (v >> 16, v >> 8 & 255, v & 255)
    aci = e.dxf.get("color", 256)
    if 1 <= aci <= 255 and aci != 7:
        return ezdxf.colors.aci2rgb(aci)
    return None


def width_pens(entities, pens: tuple) -> dict[int, int]:
    """Độ dày nét (lineweight, 1/100 mm) -> 線色 cho nét đen.

    Các độ dày chiếm ≥1% số nét là một nhóm; nhóm mảnh nhất nhận pens[0], nhóm dày hơn lần lượt
    nhận các số sau (thừa nhóm thì dồn vào số cuối). Độ dày lẻ tẻ theo nhóm gần nhất.
    """
    counts = Counter(e.dxf.lineweight for e in entities
                     if e.dxftype() in ("LINE", "CIRCLE", "ARC") and e.dxf.get("lineweight", -1) > 0)
    total = sum(counts.values())
    classes = sorted(w for w, n in counts.items() if n >= 0.01 * total)
    if not classes:
        return {}
    rank = {w: min(range(len(classes)), key=lambda i: abs(classes[i] - w)) for w in counts}
    return {w: pens[min(r, len(pens) - 1)] for w, r in rank.items()}


def save_jww(doc, path, page_size_mm: tuple, *, group_scale: float = 1.0, metrics=None,
             warnings: list | None = None, pens: tuple = (BLACK_PEN,), template=None, images=None) -> dict:
    """Ghi modelspace của `doc` (đơn vị mm trên giấy, gốc ở góc trái dưới trang) thành file JWW.

    template: file JWW mẫu của người dùng (lấy thiết lập), None = mẫu đi kèm ứng dụng.
    images: ảnh gói trong file [("<tên>.bmp.gz", gzip BMP)] cho các chữ "^@BM%temp%<tên>.bmp,…".
    """
    t = load_template(template)
    pal = _Palette(t)
    by_width = width_pens(doc.modelspace(), pens)
    w, h = page_size_mm
    cx, cy = w / 2, h / 2      # gốc toạ độ của Jw_cad là tâm tờ giấy
    layers: dict[str, int] = {}
    rgb_of, flag_of = semantic.side_data(doc)
    # layer theo loại nằm đúng chỗ quen dùng trong Jw_cad (0-0 通り芯, 0-6 寸法, 0-7 文字, 1-0 図面枠…)
    fixed = {n: slot for names in semantic.KINDS.values() for n, slot in ((names[0], names[2]), (names[1], names[2]))}
    jp_name = {names[1]: names[0] for names in semantic.KINDS.values()}      # tên R12 -> tên tiếng Nhật
    free = [(0, i) for i in range(16) if (0, i) not in fixed.values()]

    def layer_index(name: str) -> tuple[int, int]:
        """(nhóm layer, layer) của một layer DXF."""
        if name not in layers:
            if name in fixed:
                layers[name] = fixed[name]
            else:
                taken = set(layers.values())
                layers[name] = next((s for s in free if s not in taken), (0, 14))   # 0-F là layer ẩn của nét chữ OCR
        return layers[name]

    def color_of(e):
        rgb = rgb_of.get(e.dxf.handle)
        return rgb if rgb is not None else _entity_rgb(e)

    def attr(e, rgb=None) -> dict:
        pen = pal.pen(rgb if rgb is not None else color_of(e))
        if pen == BLACK_PEN and e.dxftype() != "TEXT":
            pen = by_width.get(e.dxf.get("lineweight", -1), BLACK_PEN)
        g, lay = layer_index(e.dxf.layer)
        return dict(color=pen, layer=lay, glayer=g,
                    style=_jw_style(e.dxf.get("linetype", "")), flag=flag_of.get(e.dxf.handle, 0))

    out = []
    skipped = 0
    for e in doc.modelspace():
        kind = e.dxftype()
        if kind == "LINE":
            s, t_ = e.dxf.start, e.dxf.end
            out.append(jww.sen(s.x - cx, s.y - cy, t_.x - cx, t_.y - cy, **attr(e)))
        elif kind == "CIRCLE":
            c = e.dxf.center
            out.append(jww.enko(c.x - cx, c.y - cy, e.dxf.radius, **attr(e)))
        elif kind == "ARC":
            c = e.dxf.center
            out.append(jww.enko(c.x - cx, c.y - cy, e.dxf.radius, e.dxf.start_angle, e.dxf.end_angle, **attr(e)))
        elif kind == "TEXT":
            out.append(_moji(e, cx, cy, metrics, attr(e)))
        elif kind == "SOLID":
            v = [e.dxf.vtx0, e.dxf.vtx1, e.dxf.vtx3, e.dxf.vtx2]   # thứ tự SOLID 1,2,4,3 -> quanh viền
            rgb = color_of(e) or (0, 0, 0)
            a = attr(e)
            a["color"] = SOLID_RGB_PEN
            out.append(jww.solid(*[(p.x - cx, p.y - cy) for p in v],
                                 rgb=rgb[0] | rgb[1] << 8 | rgb[2] << 16, **{k: a[k] for k in ("layer", "glayer")}))
        else:
            skipped += 1
    if skipped and warnings is not None:
        warnings.append(tr("Bỏ qua {n} đối tượng Jw_cad không hỗ trợ.", n=skipped))
    if len(set(layers.values())) < len(layers) and warnings is not None:
        warnings.append(tr("Có hơn 16 layer: các layer còn lại dồn vào layer E."))

    # khổ giấy theo phần bản vẽ thật sự chiếm (bản in thu nhỏ đã được phóng lại có thể lớn hơn trang PDF)
    ax, ay = _half_extent(out)
    raw = bytearray(t["raw"])
    struct.pack_into("<I", raw, t["header"].zumen_offset, paper_code(max(w, 2 * ax), max(h, 2 * ay)))
    for name in semantic.GLYPH_LAYERS & set(layers):     # nét chữ gốc (đã OCR): layer ẩn
        g, lay = layers[name]
        struct.pack_into("<I", raw, t["header"].scale_offsets[g] + 12 + 8 * lay, 0)
    t["raw"] = bytes(raw)
    names = {}
    for name, slot in layers.items():
        names.setdefault(slot, jp_name.get(name, name)[:30])
    groups = {g: n for g, n in semantic.GROUP_NAMES.items() if any(s[0] == g for s in layers.values())}
    jww.write_jww(path, out, t, group_scale=group_scale, layer_names=names, group_names=groups, images=images)
    return {"entities": len(out)}


def _moji(e, cx, cy, metrics, a: dict) -> dict:
    text = e.dxf.text
    cap_ratio = metrics.cap_ratio if metrics else 0.72
    em = e.dxf.height / cap_ratio                       # cỡ chữ (em) trên giấy
    wf = e.dxf.get("width", 1.0)
    width_em = metrics.width_em(text) if metrics else None
    enc = jww.sjis(text)
    length = (width_em if width_em else len(enc) / 2) * em * wf
    size_x = 2 * length / len(enc) if enc else em      # ký tự toàn góc rộng size_x
    ins = e.dxf.insert                                  # đường chân chữ -> đáy ô chữ của Jw_cad
    r = math.radians(e.dxf.rotation)
    d = 0.0 if text.startswith(jww.IMAGE_PREFIX) else jww.TEXT_BASE * em     # chữ ảnh: điểm gốc = góc ảnh
    return jww.moji(text, ins.x - cx + d * math.sin(r), ins.y - cy - d * math.cos(r), size_x, em,
                    e.dxf.rotation, font=FONT, **a)
