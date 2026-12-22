"""Chuyển file DXF sang JWW (Jw_cad).

DXF lưu kích thước thật; JWW lưu mm trên giấy (gốc ở tâm tờ giấy) kèm tỉ lệ của nhóm layer.
Khối (INSERT), kích thước (DIMENSION), polyline… được tách thành nét/cung/chữ trước khi ghi.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

import ezdxf
from ezdxf import bbox, disassemble
from ezdxf.math import Vec2

import jww
from i18n import t as tr
from jww_export import PAPER_SIZES, _Palette, load_template
from refine import STANDARD_SCALES

FONT = "ＭＳ ゴシック"
# ACI -> màu nét chuẩn Jw_cad (ngược với bảng Jw_cad dùng khi xuất DXF)
ACI_PEN = {4: 1, 7: 2, 3: 3, 2: 4, 6: 5, 5: 6, 1: 8, 8: 9, 9: 9, 250: 9, 251: 9, 252: 9, 253: 9}
INSUNITS_MM = {1: 25.4, 2: 304.8, 4: 1.0, 5: 10.0, 6: 1000.0, 14: 100.0}   # inch, feet, mm, cm, m, dm
STANDARD_LTYPES = {"DASHED": 3, "HIDDEN": 2, "HIDDEN2": 2, "DOT": 2, "DOT2": 2, "CENTER": 5,
                   "DASHDOT": 5, "PHANTOM": 7, "DIVIDE": 7, "BORDER": 7, "CENTER2": 6,
                   # tên kiểu nét Jw_cad tự ghi khi xuất DXF (DXF_HDR.DAT) -> đúng kiểu nét Jw_cad
                   "DASHED1": 2, "DASHED2": 3, "DASHED3": 4, "CENTER1": 5, "PHANTOM1": 7, "PHANTOM2": 8,
                   "RAND1": 11, "RAND2": 12, "RAND3": 13, "RAND4": 14, "RAND5": 15,
                   "LONG1": 16, "LONG2": 17, "LONG3": 18, "LONG4": 19, "LONG5": 20}


def choose_scale(width_mm: float, height_mm: float, scale: float, paper: int | None) -> tuple[float, int]:
    """Tỉ lệ 1:N và khổ giấy sao cho bản vẽ (kích thước thật) nằm gọn trong khổ giấy."""
    long_side, short_side = max(width_mm, height_mm), min(width_mm, height_mm)

    def fits(s, code):
        pw, ph = PAPER_SIZES[code]
        return long_side / s <= 1.005 * pw and short_side / s <= 1.005 * ph   # khung tên thường choán cả tờ

    if scale and scale > 0:
        if paper is not None:
            return scale, paper
        for code in (4, 3, 2, 1, 0):
            if fits(scale, code):
                return scale, code
        return scale, 0
    code = 3 if paper is None else paper          # mặc định A3 như bản vẽ in thường dùng
    for s in STANDARD_SCALES:
        if fits(s, code):
            return float(s), code
    return float(STANDARD_SCALES[-1]), code


def _jw_style(doc, name: str) -> int:
    m = re.match(r"^PDF_JW(\d)_", name or "")
    if m:
        return int(m.group(1))
    up = (name or "").upper()
    if up in ("", "CONTINUOUS", "BYLAYER", "BYBLOCK"):
        return 1
    base = re.sub(r"_[\d_]+$", "", up)              # kiểu nét theo tỉ lệ của bản R12: DASHED1_200
    if base == "DOT":       # DOT của Jw_cad (補助線種) là gạch 1 : hở 3; DOT của AutoCAD là chấm (gạch 0)
        try:
            pat = [v.value for v in doc.linetypes.get(name).pattern_tags.tags if v.code == 49]
            if len(pat) == 2 and pat[0] > 0 and math.isclose(-pat[1], 3 * pat[0], rel_tol=0.02):
                return 9
        except Exception:
            pass
    if up in STANDARD_LTYPES:
        return STANDARD_LTYPES[up]
    if base in STANDARD_LTYPES:
        return STANDARD_LTYPES[base]
    m = re.match(r"^JW_SXF(\d+)", up)
    if m:
        return int(m.group(1))
    if up.startswith("JW_LT"):
        try:
            return int(re.sub(r"\D.*", "", up[5:]) or 1)
        except ValueError:
            return 1
    try:           # đoán theo mẫu nét: 2 phần tử -> nét đứt, có chấm -> chấm gạch
        pattern = [v for v in doc.linetypes.get(name).pattern_tags.tags if v.code == 49]
        dots = sum(1 for v in pattern if abs(v.value) < 1e-9)
        return 3 if dots == 0 else 5 if dots == 1 else 7
    except Exception:
        return 3


def convert_dxf(path, out_dir=None, opts=None, progress=None) -> list[dict]:
    """Chuyển một file DXF sang JWW. opts.scale: 1:N (0 = tự chọn để vừa khổ A3)."""
    progress = progress or (lambda f, m: None)
    path = Path(path)
    out_dir = Path(out_dir) if out_dir else path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    progress(0.0, f"{path.name}: đọc DXF")
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()
    k = INSUNITS_MM.get(doc.header.get("$INSUNITS", 4), 1.0)    # đơn vị DXF -> mm
    warnings: list[str] = []
    ext = bbox.extents(msp, fast=True)
    if not ext.has_data:
        raise ValueError(tr("File DXF không có đối tượng nào trong modelspace."))
    scale, paper = choose_scale(ext.size.x * k, ext.size.y * k, getattr(opts, "scale", 0), None)
    if not getattr(opts, "scale", 0):
        warnings.append(tr("Tự chọn tỉ lệ 1/{s} để bản vẽ vừa khổ A{p}.", s=f"{scale:g}", p=paper))
    f = k / scale                                       # đơn vị DXF -> mm trên giấy
    cx, cy = ext.center.x, ext.center.y                 # đặt tâm bản vẽ vào tâm tờ giấy

    def P(v) -> tuple[float, float]:
        return ((v.x - cx) * f, (v.y - cy) * f)

    t = load_template(getattr(opts, "jww_template", "") or None)
    pal = _Palette(t)
    layer_ids: dict[str, tuple[int, int]] = {}
    stats = dict.fromkeys(("line", "circle", "arc", "ellipse", "point", "text", "solid"), 0)
    out: list[dict] = []
    skipped: dict[str, int] = {}

    def attr(e) -> dict:
        lay = e.dxf.get("layer", "0")
        if lay not in layer_ids:
            n = len(layer_ids)
            layer_ids[lay] = (min(n // 16, 15), n % 16)
        g, l = layer_ids[lay]
        if e.dxf.hasattr("true_color"):
            color = pal.pen(ezdxf.colors.int2rgb(e.dxf.true_color))
        else:
            aci = e.dxf.get("color", 256)
            if aci == 256:          # BYLAYER
                layer = doc.layers.get(lay) if lay in doc.layers else None
                aci = abs(layer.dxf.color) if layer else 7
                if layer is not None and layer.rgb:
                    return dict(color=pal.pen(layer.rgb), layer=l, glayer=g, style=_style(e))
            color = ACI_PEN.get(aci) or pal.pen(ezdxf.colors.aci2rgb(aci)) if 1 <= aci <= 255 else 2
        return dict(color=color, layer=l, glayer=g, style=_style(e))

    def _style(e) -> int:
        lt = e.dxf.get("linetype", "BYLAYER")
        if lt.upper() == "BYLAYER":
            lay = e.dxf.get("layer", "0")
            lt = doc.layers.get(lay).dxf.linetype if lay in doc.layers else "CONTINUOUS"
        return _jw_style(doc, lt)

    def add(e):
        kind = e.dxftype()
        if kind == "LINE":
            out.append(jww.sen(*P(e.dxf.start), *P(e.dxf.end), **attr(e)))
            stats["line"] += 1
        elif kind == "CIRCLE":
            out.append(jww.enko(*P(e.dxf.center), e.dxf.radius * f, **attr(e)))
            stats["circle"] += 1
        elif kind == "ARC":
            out.append(jww.enko(*P(e.dxf.center), e.dxf.radius * f, e.dxf.start_angle, e.dxf.end_angle, **attr(e)))
            stats["arc"] += 1
        elif kind == "ELLIPSE":
            add_ellipse(e)
        elif kind == "POINT":
            x, y = P(e.dxf.location)
            o = dict(type="CDataTen", pt=(x, y), kari=0, **attr(e))
            o["style"] = 1
            out.append(o)
            stats["point"] += 1
        elif kind in ("TEXT", "ATTRIB"):
            add_text(e, e.dxf.text, e.dxf.height, e.dxf.get("width", 1.0), e.dxf.rotation, text_anchor(e))
        elif kind == "MTEXT":
            add_mtext(e)
        elif kind in ("SOLID", "TRACE", "3DFACE"):
            v = [e.dxf.vtx0, e.dxf.vtx1, e.dxf.vtx3, e.dxf.vtx2] if kind != "3DFACE" else \
                [e.dxf.vtx0, e.dxf.vtx1, e.dxf.vtx2, e.dxf.vtx3]
            add_solid(e, [Vec2(p) for p in v])
        elif kind == "HATCH":
            add_hatch(e)
        elif kind in ("LWPOLYLINE", "POLYLINE", "SPLINE", "LEADER", "MLINE", "HELIX"):
            try:
                if kind == "SPLINE" or kind == "HELIX":
                    pts = list(e.flattening(0.01 / f))
                    for p0, p1 in zip(pts, pts[1:]):
                        out.append(jww.sen(*P(p0), *P(p1), **attr(e)))
                        stats["line"] += 1
                else:
                    for sub in e.virtual_entities():
                        add(sub)
            except Exception:
                skipped[kind] = skipped.get(kind, 0) + 1
        else:
            skipped[kind] = skipped.get(kind, 0) + 1

    def add_ellipse(e):
        c = Vec2(e.dxf.center)
        major = Vec2(e.dxf.major_axis)
        r = major.magnitude
        tilt = math.atan2(major.y, major.x)
        start, end = e.dxf.start_param, e.dxf.end_param
        sweep = (end - start) % (2 * math.pi) or 2 * math.pi
        full = math.isclose(sweep, 2 * math.pi)
        o = dict(type="CDataEnko", vals=(*P(c), r * f, 0.0 if full else start, 2 * math.pi if full else sweep,
                                         tilt, e.dxf.ratio), full=int(full), **attr(e))
        out.append(o)
        stats["ellipse"] += 1

    def text_anchor(e) -> Vec2:
        """Điểm trái-chân chữ của TEXT (Jw_cad lấy gốc chữ ở đó)."""
        ins = Vec2(e.dxf.insert)
        h = e.dxf.get("halign", 0)
        v = e.dxf.get("valign", 0)
        if h == 0 and v == 0:
            return ins
        p = Vec2(e.dxf.get("align_point", e.dxf.insert))
        a = math.radians(e.dxf.rotation)
        u, n = Vec2(math.cos(a), math.sin(a)), Vec2(-math.sin(a), math.cos(a))
        length = _text_len(e.dxf.text, e.dxf.height, e.dxf.get("width", 1.0))
        if h in (3, 5):            # ALIGNED / FIT: chữ trải giữa insert và align_point
            return ins
        shift = {0: 0.0, 1: length / 2, 2: length, 4: length / 2}.get(h, 0.0)
        drop = {0: 0.0, 1: 0.0, 2: e.dxf.height / 2, 3: e.dxf.height}.get(v, 0.0)
        if h == 4:                 # MIDDLE: giữa theo cả hai chiều
            drop = e.dxf.height / 2
        return p - u * shift - n * drop

    def add_text(e, text: str, height: float, width: float, rot: float, anchor: Vec2):
        text = text.replace("\t", " ")
        if not text.strip() or height <= 0:
            return
        sy = height / jww.MSG_CAP * f        # Jw_cad: cỡ chữ = cỡ font (em); DXF ghi chiều cao chữ hoa
        length = _text_len(text, height, width) * f
        enc = text.encode("cp932", "replace")
        sx = 2 * length / len(enc) if enc else sy
        x, y = P(anchor)                     # đường chân chữ -> đáy ô chữ của Jw_cad
        r, d = math.radians(rot), (0.0 if text.startswith(jww.IMAGE_PREFIX) else jww.TEXT_BASE * sy)
        out.append(jww.moji(text, x + d * math.sin(r), y - d * math.cos(r), sx, sy, rot, font=FONT,
                            **{**attr(e), "style": 1}))
        stats["text"] += 1

    def add_mtext(e):
        lines = e.plain_text(split=True)
        h = e.dxf.char_height
        a = math.radians(e.dxf.get("rotation", 0.0))
        if e.dxf.hasattr("text_direction"):
            d = Vec2(e.dxf.text_direction)
            a = math.atan2(d.y, d.x)
        u, n = Vec2(math.cos(a), math.sin(a)), Vec2(-math.sin(a), math.cos(a))
        step = h * e.dxf.get("line_spacing_factor", 1.0) * 5 / 3
        ap = e.dxf.get("attachment_point", 1)
        col, row = (ap - 1) % 3, (ap - 1) // 3          # 0 trái/trên, 1 giữa, 2 phải/dưới
        total = h + step * (len(lines) - 1)
        top = Vec2(e.dxf.insert) + n * {0: 0.0, 1: total / 2, 2: total}[row]
        for i, line in enumerate(lines):
            length = _text_len(line, h, 1.0)
            base = top - n * (h + i * step) - u * {0: 0.0, 1: length / 2, 2: length}[col]
            add_text(e, line, h, 1.0, math.degrees(a), base)

    def add_solid(e, v: list[Vec2], rgb=None):
        a = attr(e)
        if rgb is None:
            rgb = pal_rgb(e)
        out.append(jww.solid(*[P(p) for p in v], rgb=rgb[0] | rgb[1] << 8 | rgb[2] << 16,
                             layer=a["layer"], glayer=a["glayer"]))
        stats["solid"] += 1

    def pal_rgb(e) -> tuple:
        if e.dxf.hasattr("true_color"):
            return ezdxf.colors.int2rgb(e.dxf.true_color)
        aci = e.dxf.get("color", 256)
        if aci == 256 and e.dxf.get("layer", "0") in doc.layers:
            layer = doc.layers.get(e.dxf.layer)
            if layer.rgb:
                return layer.rgb
            aci = abs(layer.dxf.color)
        return (0, 0, 0) if aci in (0, 7, 256) else ezdxf.colors.aci2rgb(aci)

    def add_hatch(e):
        from ezdxf.math.triangulation import mapbox_earcut_2d
        if e.dxf.solid_fill:
            for poly in _hatch_polygons(e):
                if len(poly) < 3:
                    continue
                for tri in mapbox_earcut_2d(poly):
                    add_solid(e, [tri[0], tri[1], tri[2], tri[2]])
        else:
            try:
                from ezdxf.render import hatching
                for a_, b_ in hatching.hatch_entity(e):
                    out.append(jww.sen(*P(a_), *P(b_), **attr(e)))
                    stats["line"] += 1
            except Exception:
                skipped["HATCH"] = skipped.get("HATCH", 0) + 1

    def _hatch_polygons(e):
        from ezdxf import path as ezpath
        for p in ezpath.from_hatch(e):
            yield [Vec2(v) for v in p.flattening(0.05 / f)]

    progress(0.1, f"{path.name}: tách khối, kích thước, polyline")
    prims = list(disassemble.recursive_decompose(msp))
    for i, e in enumerate(prims):
        if i % 5000 == 0:
            progress(0.1 + 0.8 * i / max(len(prims), 1), f"{path.name}: {i}/{len(prims)} đối tượng")
        if e.dxftype() in ("INSERT", "DIMENSION", "ARC_DIMENSION", "LARGE_RADIAL_DIMENSION", "ACAD_TABLE"):
            continue   # đã được recursive_decompose tách thành phần tử con
        if e.dxf.get("layer", "0").upper() == "DEFPOINTS":
            continue   # layer không in của AutoCAD (điểm gốc của kích thước)
        try:
            add(e)
        except Exception:
            skipped[e.dxftype()] = skipped.get(e.dxftype(), 0) + 1
    if skipped:
        warnings.append(tr("Bỏ qua: ") + ", ".join(f"{k} ×{v}" for k, v in skipped.items()))
    if len(layer_ids) > 256:
        warnings.append(tr("Có hơn 256 layer: các layer còn lại dồn vào nhóm F."))

    raw = bytearray(t["raw"])
    import struct
    struct.pack_into("<I", raw, t["header"].zumen_offset, paper)
    t["raw"] = bytes(raw)
    names = {gl: name[:30] for name, gl in layer_ids.items()}
    out_path = out_dir / f"{path.stem}.jww"
    jww.write_jww(out_path, out, t, group_scale=scale, layer_names=names)
    progress(1.0, f"{path.name}: xong")
    return [{"file": str(out_path), "stats": {k_: v for k_, v in stats.items() if v}, "warnings": warnings}]


def _text_len(text: str, height: float, width: float) -> float:
    """Độ dài chuỗi với font ＭＳ ゴシック: ký tự 2 byte rộng 1 em, 1 byte rộng 0,5 em; em = cao chữ hoa / 0,68."""
    em = height / jww.MSG_CAP
    return len(text.encode("cp932", "replace")) / 2 * em * width
