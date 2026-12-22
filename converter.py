"""Lõi chuyển đổi bản vẽ vector PDF sang DXF (dùng PyMuPDF + ezdxf)."""
from __future__ import annotations

import logging
import math
import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

import ezdxf
import numpy as np
import pymupdf

import ocr
import refine
from i18n import t
import semantic
from ezdxf import path as ezpath
from ezdxf.lldxf.const import VALID_DXF_LINEWEIGHTS
from ezdxf.math import Vec2

logging.getLogger("ezdxf").setLevel(logging.ERROR)  # ẩn cảnh báo $INSUNITS của R12

PT_TO_MM = 25.4 / 72.0
CJK_RE = re.compile(r"[\u3000-\u30ff\u3400-\u9fff\uac00-\ud7af\uff00-\uffef]")
JWCAD = "R12 (Jw_cad)"
# AutoCAD 2000: định dạng DXF thông dụng nhất – AutoCAD 2000 trở lên, BricsCAD, IJCAD, LibreCAD, Illustrator… đều đọc;
# chữ Nhật ghi bằng Shift-JIS ($DWGCODEPAGE ANSI_932) nên Jw_cad cũng đọc đúng (đã thử với Jw_cad 8.25).
# Từ R2007 DXF luôn là UTF-8: Jw_cad đọc ra chữ Nhật lỗi.
COMMON = "R2000"
DXF_VERSIONS = [COMMON, JWCAD, "R2004", "R2007", "R2010", "R2013", "R2018"]
SHIFT_JIS_VERSIONS = ("AC1009", "AC1015", "AC1018")      # R12, R2000, R2004: chữ theo bảng mã của file


def true_color_ok(doc) -> bool:
    """DXF có màu RGB (mã 420) từ R2004; bản cũ hơn chỉ có màu ACI."""
    return doc.dxfversion >= "AC1018"


@dataclass
class Options:
    scale: float = 1.0            # tỉ lệ bản vẽ 1:N -> toạ độ nhân N (đơn vị mm); 0 = tự nhận từ bản vẽ
    calibrate: bool = True        # hiệu chỉnh độ dài theo số đo trên các đường kích thước
    merge_dashes: bool = True     # gộp chuỗi gạch thành một nét đứt / nối đoạn thẳng liền nhau
    merge_text: bool = True       # gộp mẩu chữ bị cắt rời, nhận chữ dọc
    layer_mode: str = "kind"      # "kind": layer theo loại (通り芯, 寸法, 文字…); "color": mỗi màu một layer
    rebuild_dims: bool = True     # nhận kích thước; DXF R2000+ dựng lại thành DIMENSION
    pages: str = ""               # "" = tất cả, ví dụ "1-3,5"
    text: bool = True             # xuất chữ thành TEXT
    fills: bool = True            # xuất vùng tô thành HATCH
    dedupe: bool = True           # bỏ đường trùng lặp
    circles: bool = True          # dựng lại đường tròn/cung tròn -> CIRCLE/ARC
    explode_lines: bool = False   # tách polyline thành các LINE riêng lẻ
    layer_by_color: bool = True   # mỗi màu một layer
    merge_pages: bool = False     # gộp tất cả trang vào một file DXF
    raster_fallback: bool = True  # trang scan (không có vector) -> chèn ảnh nền
    images: bool = True           # ảnh dán trong trang -> file ảnh cạnh bản vẽ (JWW: ^@BM, DXF: IMAGE)
    raster_dpi: int = 200
    font: str = "msgothic.ttc"
    dxf_version: str = COMMON     # R2000 + Shift-JIS: thông dụng nhất, Jw_cad cũng đọc được; R12 cho Jw_cad cũ
    output: str = "dxf"           # "dxf" hoặc "jww" (file gốc của Jw_cad)
    jw_pens: str = "2,4,6"        # JWW: 線色 cho nét đen, từ nhóm nét mảnh nhất tới dày nhất
    title_names: bool = True      # tên file từng trang thêm số + tên bản vẽ đọc từ khung tên
    jww_template: str = ""        # file JWW của người dùng làm mẫu thiết lập (tên layer, màu…); "" = mẫu sẵn có
    # tỉ lệ đặt riêng từng trang {số trang tính từ 0: (N, hiệu chỉnh | None)} – thay cho tỉ lệ chung
    page_scales: dict = field(default_factory=dict)
    # hệ số độ dài đặt tay cho mọi trang (PDF in thu nhỏ/phóng to, vd A2 in vừa A3 = 1.4436); 0 = tự hiệu chỉnh
    length_factor: float = 0.0
    ocr: bool = True              # trang mà chữ đã bị in thành nét: nhận lại chữ bằng OCR của Windows
    curve_tolerance: float = 0.02  # sai số làm phẳng đường cong (mm trên giấy)


ProgressFn = Callable[[float, str], None]


def parse_pages(spec: str, count: int) -> list[int]:
    """'1-3,5' -> [0, 1, 2, 4] (chỉ số bắt đầu từ 0)."""
    spec = (spec or "").strip()
    if not spec or spec.lower() in ("all", "tất cả", "tat ca"):
        return list(range(count))
    result: list[int] = []
    for part in spec.replace(" ", "").split(","):
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            start = int(a) if a else 1
            end = int(b) if b else count
            result.extend(range(start - 1, min(end, count)))
        else:
            result.append(int(part) - 1)
    return [p for p in dict.fromkeys(result) if 0 <= p < count]


def parse_pens(spec: str) -> tuple[int, ...]:
    """'2,4,6' -> (2, 4, 6): 線色 Jw_cad (1–8) cho các nhóm nét đen từ mảnh tới dày."""
    pens = tuple(int(n) for n in re.findall(r"\d+", spec or "") if 1 <= int(n) <= 8)
    return pens or (2,)


# --------------------------------------------------------------------------- fonts

class FontMetrics:
    """Đo độ rộng chữ bằng fontTools để khớp độ dài chữ với PDF."""

    def __init__(self, font_name: str):
        self.cap_ratio = 0.72
        self._cmap = None
        self._hmtx = None
        self._upm = 1000
        font_path = self._find(font_name)
        if not font_path:
            return
        try:
            from fontTools.ttLib import TTFont

            kw = {"fontNumber": 0} if font_path.suffix.lower() == ".ttc" else {}
            tt = TTFont(str(font_path), lazy=True, **kw)
            self._upm = tt["head"].unitsPerEm
            self._cmap = tt.getBestCmap()
            self._hmtx = tt["hmtx"].metrics
            cap = getattr(tt["OS/2"], "sCapHeight", 0) or 0
            if not cap and "glyf" in tt and "H" in tt["glyf"]:
                cap = tt["glyf"]["H"].yMax
            if cap:
                self.cap_ratio = cap / self._upm
        except Exception:
            self._cmap = None

    @staticmethod
    def _find(name: str) -> Path | None:
        p = Path(name)
        if p.is_file():
            return p
        dirs = [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
                Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts"]
        for d in dirs:
            if (d / name).is_file():
                return d / name
        return None

    def width_em(self, text: str) -> float | None:
        """Độ rộng chuỗi tính theo em, None nếu không đo được."""
        if not self._cmap:
            return None
        total = 0
        for ch in text:
            glyph = self._cmap.get(ord(ch))
            if glyph is None:
                total += self._upm if CJK_RE.match(ch) else self._upm // 2
            else:
                total += self._hmtx[glyph][0]
        return total / self._upm


# --------------------------------------------------------------------------- page writer

class PageWriter:
    """Ghi nội dung một trang PDF vào modelspace của tài liệu DXF."""

    def __init__(self, doc, opts: Options, metrics: FontMetrics, stats: dict):
        self.doc = doc
        self.msp = doc.modelspace()
        self.opts = opts
        self.metrics = metrics
        self.stats = stats
        self.jw_images: dict[str, bytes] = {}           # ảnh gói trong file JWW: {"<tên>.bmp.gz": gzip BMP}
        self.k = PT_TO_MM * opts.scale
        self.unit = opts.scale        # đơn vị bản vẽ trên 1 mm giấy
        self.r12 = doc.dxfversion == "AC1009"
        self.seen: set = set()
        self.ltypes: dict[tuple, str] = {}
        self.jw_ltypes: set[str] = set()        # kiểu nét chuẩn Jw_cad đã tạo trong DXF
        self.jw_ltscale: float | None = None    # $LTSCALE của DXF (tỉ lệ trang đầu có nét đứt)
        self.pending: dict[tuple, list] = {}   # đoạn thẳng chờ gộp, theo thuộc tính

    # ----- helpers
    def setup_page(self, page: pymupdf.Page, offset_x: float, unit: float | None = None,
                   base_unit: float | None = None):
        """unit: đơn vị bản vẽ trên 1 mm giấy (tỉ lệ × hệ số hiệu chỉnh); base_unit: chưa hiệu chỉnh."""
        self.page = page
        self.m = page.rotation_matrix
        self._mc = tuple(self.m)                 # hệ số ma trận: đổi toạ độ từng điểm không qua đối tượng PyMuPDF
        self.h = page.rect.height
        self.ox = offset_x
        if unit is not None:
            self.unit = unit
            self.k = PT_TO_MM * unit
        self.k0 = PT_TO_MM * (base_unit if base_unit is not None else self.unit)
        self.cw, self.ch = page.rect.width / 2, page.rect.height / 2
        self.seen.clear()
        self.text_boxes: list | None = None
        self.glyph_color: dict = {}
        self.ocr_page = bool(getattr(page, "ocr_blocks", None))
        self.arc_tol_pt = ARC_TOL_PT

    def map_rot(self, x: float, y: float) -> Vec2:
        """Toạ độ trang đã xoay (pt, y hướng xuống) -> bản vẽ.

        Hiệu chỉnh độ dài co giãn quanh tâm trang, để bản vẽ vẫn nằm giữa tờ giấy
        (PDF in "vừa trang" bị thu nhỏ quanh tâm).
        """
        return Vec2(self.ox + self.cw * self.k0 + (x - self.cw) * self.k,
                    self.ch * self.k0 + (self.ch - y) * self.k)

    def tp(self, p) -> Vec2:
        a, b, c, d, e, f = self._mc
        x, y = p[0], p[1]
        return self.map_rot(x * a + y * c + e, x * b + y * d + f)

    # ----- chữ vẽ hai lần (chữ + hình nét chữ), vd PDF của DocuWorks
    GRID = 50.0

    def index_text_boxes(self):
        """Ghi lại khung các đoạn chữ để nhận ra hình nét chữ (glyph outline) vẽ chồng lên chữ."""
        self.text_boxes = []
        self.text_grid: dict = {}
        for b in ocr.text_dict(self.page)["blocks"]:
            for line in b.get("lines", []):
                for s in line["spans"]:
                    if not s["text"].strip():
                        continue
                    pad = 0.15 * s["size"]
                    # chữ OCR: khung từng ký tự đọc được – ký tự OCR bỏ sót vẫn giữ nét gốc, không mất chữ
                    for x0, y0, x1, y1 in s.get("ocr_boxes") or (s["bbox"],):
                        i = len(self.text_boxes)
                        self.text_boxes.append((x0 - pad, y0 - pad, x1 + pad, y1 + pad, s["size"],
                                                _box_key(s["bbox"])))
                        for gx in range(int((x0 - pad) // self.GRID), int((x1 + pad) // self.GRID) + 1):
                            for gy in range(int((y0 - pad) // self.GRID), int((y1 + pad) // self.GRID) + 1):
                                self.text_grid.setdefault((gx, gy), []).append(i)

    def glyph_of(self, r) -> tuple | None:
        """Khoá đoạn chữ nếu vùng tô r là một nét chữ nằm trong khung chữ đó."""
        for i in self.text_grid.get((int(r.x0 // self.GRID), int(r.y0 // self.GRID)), ()):
            x0, y0, x1, y1, size, key = self.text_boxes[i]
            if r.x0 >= x0 and r.y0 >= y0 and r.x1 <= x1 and r.y1 <= y1 and max(r.width, r.height) <= 1.5 * size:
                return key
        return None

    def layer(self, prefix: str, rgb: tuple | None, ocg: str | None) -> str:
        if ocg:
            name = re.sub(r'[<>/\\":;?*|=`]', "_", ocg)[:200] or prefix
            if self.r12:  # R12 chỉ cho phép A-Z 0-9 _ - $
                name = re.sub(r"[^A-Za-z0-9_$-]", "_", name).upper()[:31]
        elif self.opts.layer_by_color and rgb:
            name = f"{prefix}_{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"
        else:
            name = prefix
        if name not in self.doc.layers:
            lay = self.doc.layers.add(name)
            if rgb and not ocg and self.opts.layer_by_color and not _is_black(rgb):
                lay.color = _nearest_aci(rgb)
                if true_color_ok(self.doc):
                    lay.rgb = rgb
        return name

    def color_attribs(self, rgb) -> dict:
        """Màu riêng cho entity khi màu không nằm trong layer: màu ACI gần nhất (mọi bản DXF), thêm màu RGB
        đúng từ R2004."""
        if not rgb or _is_black(rgb):
            return {}
        att = {"color": _nearest_aci(rgb)}
        if true_color_ok(self.doc):
            att["true_color"] = ezdxf.colors.rgb2int(rgb)
        return att

    def attribs(self, prefix: str, color, width, dashes, ocg) -> dict:
        rgb = _rgb(color)
        att = {"layer": self.layer(prefix, rgb, ocg)}
        if ocg or not self.opts.layer_by_color:
            att.update(self.color_attribs(rgb))
        if width is not None:     # R12 không ghi ra file, nhưng JWW dùng để chọn 線色 theo độ dày
            att["lineweight"] = _lineweight(width * PT_TO_MM)
        lt = self.linetype(dashes)
        if lt:
            att["linetype"] = lt
        return att

    def linetype(self, dashes: str | None) -> str | None:
        if not dashes:
            return None
        nums = [float(n) for n in re.findall(r"[-+]?\d*\.?\d+", dashes.split("]")[0])]
        nums = [n for n in nums if n >= 0]
        if not nums or sum(nums) <= 0:
            return None
        if len(nums) % 2:
            nums = nums * 2
        pat = refine.dash_array_pattern(nums)
        if pat and self.opts.output != "jww":     # DXF: kiểu nét chuẩn Jw_cad như nét đứt đã gộp (xem pattern_linetype)
            return self.jw_linetype(pat.jw_style())
        key = tuple(round(n, 3) for n in nums)
        if key not in self.ltypes:
            # bản nháp cho JWW: tên mang số kiểu nét Jw_cad gần nhất (PDF_JW5_D1 = 一点鎖1)
            name = f"PDF_JW{pat.jw_style()}_D{len(self.ltypes) + 1}" if pat else f"PDF_DASH{len(self.ltypes) + 1}"
            pattern = []
            for i, n in enumerate(nums):
                v = n * self.k
                pattern.append(v if i % 2 == 0 else -v)
            total = sum(abs(v) for v in pattern)
            self.doc.linetypes.add(name, [total] + pattern, description=f"PDF dash {list(key)}")
            self.ltypes[key] = name
        return self.ltypes[key]

    def pattern_linetype(self, pat) -> str:
        """Kiểu nét cho nét đứt đã gộp.

        Xuất DXF: đúng tên và mẫu nét Jw_cad tự ghi khi xuất DXF (DASHED1–3, CENTER1–2, PHANTOM1–2; mm trên giấy)
        với $LTSCALE = tỉ lệ bản vẽ – Jw_cad nhận đúng 点線 / 一点鎖 / 二点鎖 (mẫu nét tự đặt theo PDF thì Jw_cad
        có khi đọc thành ランダム線 lượn sóng), AutoCAD và CAD khác cũng hiểu.
        Bản nháp để xuất JWW: tên PDF_JW<n>_… mang số kiểu nét Jw_cad, mẫu nét theo PDF."""
        if self.opts.output != "jww":
            return self.jw_linetype(pat.jw_style())
        key = ("merged",) + pat.key() + (round(self.unit, 6),)
        if key not in self.ltypes:
            style = pat.jw_style()
            name = f"PDF_JW{style}_{sum(1 for k in self.ltypes if k[0] == 'merged') + 1}"
            pattern = pat.dxf_pattern(self.unit)
            desc = {"dash": "nét đứt", "chain": "một chấm gạch", "chain2": "hai chấm gạch"}[pat.kind]
            self.doc.linetypes.add(name, [sum(abs(v) for v in pattern)] + pattern,
                                   description=f"PDF {desc} {pat.long:.1f}/{pat.gap:.1f} mm")
            self.ltypes[key] = name
        return self.ltypes[key]

    def jw_linetype(self, style: int) -> str:
        """Kiểu nét chuẩn Jw_cad (2–8) trong DXF; $LTSCALE lấy theo tỉ lệ của trang đầu tiên có nét đứt."""
        from jww_import import JW_DXF_LTYPES
        name, desc, pattern = JW_DXF_LTYPES[style]
        if self.jw_ltscale is None:
            self.jw_ltscale = self.unit
            self.doc.header["$LTSCALE"] = self.unit
        if name not in self.jw_ltypes:
            if name in self.doc.linetypes:          # DASHED2, CENTER2, PHANTOM2 chuẩn AutoCAD của ezdxf: thay
                self.doc.linetypes.remove(name)
            self.doc.linetypes.add(name, [sum(abs(v) for v in pattern)] + pattern, description=desc)
            self.jw_ltypes.add(name)
        return name

    def ltscale_attr(self) -> dict:
        """Trang có tỉ lệ khác trang đầu (gộp nhiều trang vào một file): hệ số mẫu nét riêng (R2000+)."""
        if self.jw_ltscale and not self.r12 and not math.isclose(self.unit, self.jw_ltscale, rel_tol=1e-6):
            return {"ltscale": self.unit / self.jw_ltscale}
        return {}

    def flush_lines(self):
        """Ghi các đoạn thẳng đang chờ, sau khi gộp nét đứt/nối đoạn liền nhau."""
        for key, segs in self.pending.items():
            att = dict(key)
            parts = refine.merge_collinear(segs, self.unit) if self.opts.merge_dashes else \
                [(a, b, None) for a, b in segs]
            for a, b, pat in parts:
                if pat is not None and "linetype" not in att:
                    lt = self.pattern_linetype(pat)
                    extra = self.ltscale_attr() if self.opts.output != "jww" else {}
                    self.msp.add_line(a, b, dxfattribs={**att, "linetype": lt, **extra})
                    self.stats["dashed"] += 1
                else:
                    self.msp.add_line(a, b, dxfattribs=att)
                    self.stats["line"] += 1
        self.pending.clear()

    def is_new(self, pts) -> bool:
        if not self.opts.dedupe:
            return True
        key = tuple((round(p.x, 3), round(p.y, 3)) for p in pts)
        rkey = key[::-1]
        if key in self.seen or rkey in self.seen:
            return False
        self.seen.add(key)
        return True

    # ----- vector graphics
    def subpaths(self, drawing) -> list:
        eps = 1e-6
        paths: list = []
        cur = None
        last = None
        for it in drawing["items"]:
            op = it[0]
            if op in ("re", "qu"):
                if op == "re":
                    r = it[1]
                    corners = [r.tl, r.tr, r.br, r.bl]
                else:
                    q = it[1]
                    corners = [q.ul, q.ur, q.lr, q.ll]
                pts = [self.tp(c) for c in corners]
                p = ezpath.Path(pts[0])
                for v in pts[1:]:
                    p.line_to(v)
                p.close()
                paths.append(p)
                cur = None
                continue
            a = self.tp(it[1])
            if cur is None or last is None or not last.isclose(a, abs_tol=eps):
                cur = ezpath.Path(a)
                paths.append(cur)
            if op == "l":
                b = self.tp(it[2])
                cur.line_to(b)
            elif op == "c":
                b = self.tp(it[4])
                cur.curve4_to(b, self.tp(it[2]), self.tp(it[3]))
            else:
                continue
            last = b
        if drawing.get("closePath") and cur is not None and len(cur):
            cur.close()
        return [p for p in paths if len(p)]

    def add_drawing(self, d):
        dtype = d.get("type") or ""
        if dtype == "f" and self.text_boxes:
            key = self.glyph_of(d["rect"])
            if key is not None:       # nét chữ trùng với chữ thật: bỏ, nhưng giữ màu cho chữ
                rgb = _rgb(d.get("fill"))
                if rgb:
                    votes = self.glyph_color.setdefault(key, {})
                    votes[rgb] = votes.get(rgb, 0) + 1
                self.stats["glyph"] += 1
                return
        paths = self.subpaths(d)
        if not paths:
            return
        ocg = d.get("layer")
        if "f" in dtype and self.opts.fills:
            rgb = _rgb(d.get("fill"))
            if rgb and not _is_white(rgb):
                # tam giác / tứ giác -> SOLID ở mọi bản DXF (Jw_cad đọc SOLID thành ソリッド nhưng không hiện HATCH);
                # hình cong / nhiều cạnh -> HATCH (R12 không có HATCH: bỏ)
                att = self.attribs("FILL", d.get("fill"), None, None, ocg)
                rest = []
                # nhiều đường bao (có thể có lỗ): HATCH giữ đúng lỗ; R12 không có HATCH nên vẫn tô từng phần
                solid_ok = len(paths) == 1 or self.r12
                for p in paths:
                    pts = [Vec2(v) for v in p.control_vertices()]
                    if len(pts) > 1 and pts[0].isclose(pts[-1], abs_tol=1e-6):
                        pts = pts[:-1]
                    if solid_ok and len(pts) in (3, 4) and not p.has_curves:
                        # thứ tự đỉnh SOLID: 1, 2, 4, 3
                        quad = [pts[0], pts[1], pts[-1], pts[2]] if len(pts) == 4 else pts
                        self.msp.add_solid(quad, dxfattribs=att)
                        self.stats["hatch"] += 1
                    else:
                        rest.append(p)
                if rest and not self.r12:
                    for hatch in ezpath.render_hatches(self.msp, rest, edge_path=False, dxfattribs=att):
                        hatch.dxf.solid_fill = 1
                        self.stats["hatch"] += 1
                elif rest:              # R12 / JWW chỉ có SOLID: cắt hình cong / nhiều cạnh (kể cả lỗ) thành tam giác
                    tol = self.opts.curve_tolerance * self.unit
                    n = 0
                    for tri in _triangles(rest, tol):
                        self.msp.add_solid(tri, dxfattribs=att)
                        n += 1
                    self.stats["hatch"] += bool(n)
        if "s" in dtype:
            att = self.attribs("PDF", d.get("color"), d.get("width"), d.get("dashes"), ocg)
            if self.ocr_page and self.text_boxes and self.glyph_of(d["rect"]) is not None:
                # nét của chữ đã được OCR nhận lại: giữ ở layer riêng (ẩn) để đối chiếu, không xoá
                att = {**att, "layer": self.glyph_layer(), **self.color_attribs(_rgb(d.get("color")))}
                self.stats["ocr_glyph"] += 1
            for p in paths:
                self.add_stroke(p, att)

    def glyph_layer(self) -> str:
        name = semantic.KINDS["glyph"][1 if self.r12 else 0]
        if name not in self.doc.layers:
            self.doc.layers.add(name).off()
        return name

    def add_stroke(self, p, att):
        tol = self.opts.curve_tolerance * self.unit
        if p.has_curves:
            pts = [Vec2(v) for v in p.flattening(distance=tol, segments=8)]
        else:
            pts = [Vec2(v) for v in p.control_vertices()]
        if len(pts) < 2:
            return
        if not self.opts.circles or len(pts) <= ARC_MIN_SEGS:
            self.add_chain(pts, att, p.has_curves)
            return
        # nhiều PDF vẽ đường tròn bằng hàng trăm đoạn thẳng ngắn -> dựng lại CIRCLE/ARC
        for part in find_arcs(pts, self.arc_tol_pt * self.k):
            kind = part[0]
            if kind == "lines":
                self.add_chain(part[1], att, p.has_curves)
            elif kind == "circle":
                _, c, r = part
                if self.is_new([Vec2(round(c.x, 3), round(c.y, 3)), Vec2(round(r, 3), 0)]):
                    self.msp.add_circle(c, r, dxfattribs=att)
                    self.stats["circle"] += 1
            else:
                _, c, r, start, end = part
                key = [Vec2(round(c.x, 3), round(c.y, 3)), Vec2(round(r, 3), 0),
                       Vec2(round(start, 2), round(end, 2))]
                if self.is_new(key):
                    self.msp.add_arc(c, r, start, end, dxfattribs=att)
                    self.stats["arc"] += 1

    def add_chain(self, pts, att, curved: bool):
        """Chuỗi đỉnh nối liền -> LINE hoặc LWPOLYLINE."""
        closed = len(pts) > 2 and pts[0].isclose(pts[-1], abs_tol=1e-6)
        if closed:
            pts = pts[:-1]
        if len(pts) < 2:
            return
        # R12/Jw_cad: chỉ dùng LINE (Jw_cad không có polyline)
        if len(pts) == 2 or self.r12 or (self.opts.explode_lines and not curved):
            segs = list(zip(pts, pts[1:] + ([pts[0]] if closed else [])))
            bucket = self.pending.setdefault(tuple(sorted(att.items())), [])
            for a, b in segs:
                if a.isclose(b, abs_tol=1e-9) or not self.is_new([a, b]):
                    continue
                bucket.append((a, b))     # ghi ở flush_lines() sau khi gộp
            return
        if not self.is_new(pts + [pts[0]] if closed else pts):
            return
        self.msp.add_lwpolyline(pts, close=closed, dxfattribs=att)
        self.stats["polyline"] += 1

    # ----- text
    def add_text(self, style: str):
        data = ocr.text_dict(self.page, "rawdict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE)
        items: list[dict] = []
        for block in data["blocks"]:
            spans = [dict(text=text, origin=origin, bbox=bbox, dir=tuple(line["dir"]), size=s["size"],
                          color=self.span_color(s),
                          line_h=(s.get("ascender", 0.86) - s.get("descender", -0.14)) * s["size"])
                     for line in block.get("lines", []) for s in line["spans"]
                     for text, origin, bbox in refine.span_pieces(s)]
            if self.opts.merge_text:
                n0 = len(spans)
                spans = refine.merge_spans(spans)
                self.stats["text_merged"] += n0 - len(spans)
            items.extend(s for s in spans if s["text"].strip())
        for s in items:
            c = ((s["bbox"].tl + s["bbox"].br) / 2) * self.m     # tâm chữ trên trang đã xoay
            s["center"] = (c.x, c.y)
        vertical: list[list[int]] = []
        if self.opts.merge_text and not self.r12 and self.opts.output != "jww":
            # chữ dọc -> một MTEXT xếp từng chữ xuống dòng (TEXT/Jw_cad không có chữ dọc tương ứng)
            vertical = refine.find_vertical(items)
        in_vertical = {i for g in vertical for i in g}
        for g in vertical:
            self.add_vertical_text([items[i] for i in g], style)
        for i, s in enumerate(items):
            if i not in in_vertical:
                self.add_text_item(s, style)

    def span_color(self, s: dict) -> int:
        """Màu chữ; nếu chữ có hình nét chữ vẽ chồng thì lấy màu của hình đó (màu người xem thấy)."""
        votes = self.glyph_color.get(_box_key(s["bbox"]))
        if votes:
            r, g, b = max(votes, key=votes.get)
            return r << 16 | g << 8 | b
        return s.get("color", 0)

    def text_attribs(self, s: dict, style: str) -> dict:
        rgb = _rgb_int(s["color"])
        att = {"layer": self.layer("TEXT", rgb, None), "style": style}
        if not self.opts.layer_by_color:
            att.update(self.color_attribs(rgb))
        return att

    def add_text_item(self, s: dict, style: str):
        text = s["text"].rstrip()
        size = s["size"]
        dx, dy = s["dir"]
        rv = pymupdf.Point(dx, dy) * self.m - pymupdf.Point(0, 0) * self.m
        att = self.text_attribs(s, style)
        att.update(height=size * self.metrics.cap_ratio * self.k, rotation=math.degrees(math.atan2(-rv.y, rv.x)))
        em = self.metrics.width_em(text)
        if em:
            pdf_len = _run_length(s["bbox"], dx, dy, s.get("line_h", size))
            wf = pdf_len / (em * size) if em * size else 1.0
            if 0.2 < wf < 5:
                att["width"] = round(wf, 3)
        ent = self.msp.add_text(text, dxfattribs=att)
        ent.dxf.insert = self.tp(s["origin"])
        self.stats["text"] += 1

    def add_vertical_text(self, chars: list[dict], style: str):
        first = chars[0]
        size = first["size"]
        top = min(c["center"][1] for c in chars) - size / 2
        x = sum(c["center"][0] for c in chars) / len(chars)
        att = self.text_attribs(first, style)
        att.update(char_height=size * self.metrics.cap_ratio * self.k, attachment_point=2)   # 2 = giữa trên
        mt = self.msp.add_mtext("\\P".join(c["text"].strip() for c in chars), dxfattribs=att)
        mt.dxf.insert = self.map_rot(x, top)
        self.stats["text"] += 1
        self.stats["vertical"] += 1

    # ----- raster
    def add_images(self, out_dir: Path, stem: str, page_no: int, jww: bool) -> int:
        """Ảnh dán trong trang (bản chỉ dẫn scan, bản vẽ tham khảo của hãng…): ghi ra file ảnh cạnh bản vẽ.

        JWW: ảnh gói ngay trong file (như [画像同梱] của Jw_cad: BMP 24 bit nén gzip ở cuối file), chữ điều khiển ảnh
        "^@BM%temp%<tên>.bmp,<rộng>,<cao>" (góc trái dưới ở điểm gốc) – mở ở máy khác không cần file ảnh, không có file
        BMP rời. DXF R2000+: đối tượng IMAGE (file PNG cạnh file DXF).

        Ảnh được vẽ lại từ một bản sao của trang đã xoá chữ và nét vector (chỉ còn ảnh – chữ, nét đã chuyển riêng):
        MuPDF tự áp mặt nạ (SMask, /Mask, mặt nạ tô 1 bit /ImageMask với đúng màu tô – bản scan chữ đen, con dấu
        đỏ), vùng cắt (ảnh tràn ra ngoài trang, ảnh bị cắt khuôn), hệ màu CMYK…; các ảnh chồng lên nhau (nền màu +
        lớp chữ của catalog) ghép thành một ảnh – BMP của Jw_cad không có trong suốt, để riêng thì ảnh trên che ảnh
        dưới. Ảnh đứng như trang đang xem, raster_dpi theo cỡ trên giấy. Trả về số ảnh đã thêm."""
        import numpy as np
        from PIL import Image
        page = self.page
        area = abs(page.rect)
        rot = page.rotation_matrix
        rects = []
        for info in page.get_image_info():
            v = (pymupdf.Rect(info["bbox"]) * rot) & page.rect             # phần nằm trên trang (toạ độ đã xoay)
            if not v.is_empty and abs(v) >= 0.005 * area:                  # ảnh nhỏ (logo, biểu tượng): bỏ
                rects.append(v)
        if not rects:
            return 0
        rects = _merge_overlapping(rects)
        src = _images_only(page)
        n = 0
        z = self.opts.raster_dpi / 72
        for view in rects:
            k = min(z, 9000 / max(view.width, view.height))                # BMP quá lớn: giới hạn cạnh dài
            pix = src.get_pixmap(matrix=pymupdf.Matrix(k, k), clip=view, colorspace=pymupdf.csRGB, alpha=False)
            arr = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3)
            if arr.size == 0 or arr.min() >= 250:
                continue                                    # trắng trơn: ảnh nền trắng, ảnh bị che / cắt mất hẳn
            img = Image.fromarray(arr.copy())
            a = arr.astype(np.int16)
            chroma = a.max(axis=2) - a.min(axis=2)
            if chroma.mean() < 4 and (chroma > 40).mean() < 0.0005:        # ảnh xám: BMP 8 bit nhẹ hơn (con dấu
                img = img.convert("L")                                     # đỏ nhỏ trên bản scan: giữ màu)
            n += 1
            if jww:
                import jww as jwwlib
                gz = jwwlib.bmp_gzip(img)
                name = jwwlib.image_name(gz)                    # theo nội dung: ảnh giống nhau dùng chung
                self.jw_images[name + ".gz"] = gz
            else:
                path = out_dir / f"{stem}_p{page_no + 1}_img{n}.png"
                img.save(path)
            a = self.map_rot(view.x0, view.y1)                  # góc trái dưới
            b = self.map_rot(view.x1, view.y0)
            w, h = b.x - a.x, b.y - a.y
            layer = semantic.KINDS["image"][1 if self.r12 else 0]
            if layer not in self.doc.layers:
                self.doc.layers.add(layer)
            if jww:
                ref = f"^@BM%temp%{name},{w:.4f},{h:.4f}"
                # chữ điều khiển: Jw_cad tự thu độ dài chuỗi cho ngắn hơn bề rộng ảnh
                size = max(0.5, min(2.5, 1.8 * w / max(len(ref.encode("cp932", "replace")), 1)))
                self.msp.add_text(ref, dxfattribs={"layer": layer, "height": size, "style": "PDF_TEXT",
                                                   "insert": (a.x, a.y)})
            else:
                image_def = self.doc.add_image_def(filename=path.name, size_in_pixel=img.size)
                self.msp.add_image(image_def, insert=(a.x, a.y), size_in_units=(w, h), dxfattribs={"layer": layer})
            self.stats["image"] += 1
        return n

    def add_raster(self, out_dir: Path, stem: str, page_no: int):
        dpi = self.opts.raster_dpi
        pix = self.page.get_pixmap(dpi=dpi)
        png = out_dir / f"{stem}_p{page_no + 1}.png"
        pix.save(str(png))
        image_def = self.doc.add_image_def(filename=png.name, size_in_pixel=(pix.width, pix.height))
        w = self.page.rect.width * self.k
        h = self.page.rect.height * self.k
        if "IMAGE" not in self.doc.layers:
            self.doc.layers.add("IMAGE")
        self.msp.add_image(image_def, insert=(self.ox, 0), size_in_units=(w, h),
                           dxfattribs={"layer": "IMAGE"})
        self.stats["image"] += 1


# --------------------------------------------------------------------------- public API

def _merge_overlapping(rects: list) -> list:
    """Gộp các khung ảnh chồng lên nhau (phần chung > 2 % khung nhỏ hơn) thành khung bao chung."""
    rects = [pymupdf.Rect(r) for r in rects]
    changed = True
    while changed:
        changed = False
        out: list = []
        for r in rects:
            for i, o in enumerate(out):
                common = r & o
                if not common.is_empty and abs(common) > 0.02 * min(abs(r), abs(o)):
                    out[i] = o | r
                    changed = True
                    break
            else:
                out.append(r)
        rects = out
    return rects


def _images_only(page):
    """Bản sao của trang chỉ còn ảnh (xoá chữ và nét vector bằng redaction). Lỗi thì dùng chính trang."""
    try:
        tmp = pymupdf.open()
        tmp.insert_pdf(page.parent, from_page=page.number, to_page=page.number)
        p = tmp[0]
        rot = p.rotation
        p.set_rotation(0)
        p.add_redact_annot(p.rect, fill=False)
        p.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                           graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
                           text=pymupdf.PDF_REDACT_TEXT_REMOVE)
        p.set_rotation(rot)
        return p
    except Exception:
        return page


def _run_length(b, dx: float, dy: float, h: float) -> float:
    """Độ dài dòng chữ theo hướng (dx, dy) từ khung bao thẳng trục của nó; h = chiều cao dòng (ascender - descender).

    Khung bao của dòng nghiêng góc a: rộng = L|cos a| + h|sin a|, cao = L|sin a| + h|cos a| – lấy phương trình
    theo trục gần hướng chữ hơn (chữ ngang/dọc: đúng bằng bề rộng/bề cao khung)."""
    c, s = abs(dx), abs(dy)
    return max((b.width - h * s) / c if c >= s else (b.height - h * c) / s, 0.0)


def _triangles(paths: list, tol: float):
    """Vùng tô cong / nhiều cạnh -> các tam giác (R12 và JWW chỉ có SOLID 3–4 đỉnh). Đường cong được làm phẳng; các
    đường bao xếp theo độ lồng nhau – lồng chẵn là phần tô, lồng lẻ là lỗ (quy tắc chẵn–lẻ, cũng đúng cho chữ có lỗ
    theo chiều ngược) – rồi cắt tam giác bằng earcut, giữ đúng lỗ (khung viền, chữ O…)."""
    from ezdxf.math import area, is_point_in_polygon_2d, triangulation
    polys = []
    for p in paths:
        pts = [Vec2(v) for v in p.flattening(tol)]
        if len(pts) > 1 and pts[0].isclose(pts[-1], abs_tol=1e-9):
            pts = pts[:-1]
        if len(pts) >= 3 and abs(area(pts)) > tol * tol:
            polys.append(pts)
    if len(polys) > 400:                 # hình quá phức tạp (vd cả trang chữ vẽ bằng nét): bỏ, như trước
        return
    inside = [[j != i and is_point_in_polygon_2d(polys[i][0], polys[j]) > 0 for j in range(len(polys))]
              for i in range(len(polys))]
    depth = [sum(row) for row in inside]
    for i, outer in enumerate(polys):
        if depth[i] % 2:
            continue
        holes = [polys[j] for j in range(len(polys)) if depth[j] == depth[i] + 1 and inside[j][i]]
        try:
            yield from triangulation.mapbox_earcut_2d(outer, holes)
        except Exception:                # đường bao tự cắt / suy biến: bỏ phần đó
            continue


def new_doc(opts: Options):
    version = opts.dxf_version.split()[0]
    doc = ezdxf.new(version, setup=True)
    if doc.dxfversion in SHIFT_JIS_VERSIONS:
        # Jw_cad đọc chữ theo Shift-JIS; R2007+ luôn là UTF-8. Ký tự ngoài Shift-JIS (chữ Việt có dấu) được ezdxf
        # ghi thành \U+XXXX – cách chuẩn của AutoCAD
        doc.encoding = "cp932"
        doc.header["$DWGCODEPAGE"] = "ANSI_932"
    if doc.dxfversion != "AC1009":
        doc.units = ezdxf.units.MM
    doc.header["$MEASUREMENT"] = 1
    doc.header["$LTSCALE"] = 1.0
    doc.styles.add("PDF_TEXT", font=opts.font)
    return doc


def purge_layers(doc) -> None:
    """Xoá layer không còn đối tượng nào (vd layer theo màu sau khi đã chia layer theo loại)."""
    used = {e.dxf.layer for e in doc.modelspace()}
    for blk in doc.blocks:
        used |= {e.dxf.layer for e in blk}
    for lay in list(doc.layers):
        name = lay.dxf.name
        if name not in used and name.upper() not in ("0", "DEFPOINTS"):
            doc.layers.remove(name)


def finalize_doc(doc) -> None:
    """Ghi phạm vi bản vẽ thật vào header và zoom vừa khung.

    ezdxf để $EXTMIN/$EXTMAX = ±1e20; Jw_cad dùng giá trị này để co bản vẽ vào
    khổ giấy nên bản vẽ bị thu nhỏ đến mức trông như file trống.
    """
    from ezdxf import appsettings, zoom

    msp = doc.modelspace()
    # lúc lưu ezdxf chép extents/limits từ modelspace sang header, nên phải đặt ở cả hai nơi
    ext = appsettings.update_extents(doc)
    if not ext.has_data:
        return
    msp.dxf.limmin = (ext.extmin.x, ext.extmin.y)
    msp.dxf.limmax = (ext.extmax.x, ext.extmax.y)
    doc.header["$LIMMIN"] = msp.dxf.limmin
    doc.header["$LIMMAX"] = msp.dxf.limmax
    zoom.extents(msp, factor=1.02)


def parse_page_scales(spec: str) -> dict[int, float]:
    """'1=40, 2-6=30, 7=1/5' -> {0: 40, 1: 30, …, 5: 30, 6: 5} (số trang tính từ 0)."""
    out: dict[int, float] = {}
    for a, b, n in re.findall(r"(\d+)\s*(?:-\s*(\d+))?\s*=\s*(?:1\s*[/:]\s*)?(\d+(?:\.\d+)?)", spec or ""):
        for p in range(int(a), int(b or a) + 1):
            out[p - 1] = float(n)
    return out


def page_scale(page, drawings, scale: float, calibrate: bool, pno: int, warnings: list,
               fixed: tuple | None = None, info: dict | None = None, factor: float = 0.0) -> tuple[float, float]:
    """Tỉ lệ 1:N của trang (tự nhận khi scale <= 0) và hệ số hiệu chỉnh độ dài.

    fixed: tỉ lệ người dùng đặt riêng cho trang – (N, hiệu chỉnh) khi đặt bằng thước đo,
    (N, None) khi chỉ nhập 1:N (vẫn hiệu chỉnh theo số đo kích thước nếu bật).
    info["how"]: "fixed" | "user" | "auto" | "none" – tỉ lệ đến từ đâu.
    """
    info = {} if info is None else info
    info["how"] = "fixed" if fixed else "user" if scale and scale > 0 else ""
    if fixed:
        scale, calib = fixed
        if calib:
            warnings.append(t("Trang {p}: tỉ lệ đặt theo số đo 1/{s} ×{c}.", p=pno + 1, s=f"{scale:g}",
                              c=f"{calib:.5f}"))
            return scale, calib
        warnings.append(t("Trang {p}: tỉ lệ đặt tay 1/{s}.", p=pno + 1, s=f"{scale:g}"))
    if not scale or scale <= 0:
        scale = refine.detect_scale(page)
        how = "theo chữ ghi trên bản vẽ"
        if not scale:
            scale = refine.scale_from_dimensions(page, drawings)
            how = "theo số đo kích thước"
        if scale:
            info["how"] = "auto"
            warnings.append(t("Trang {p}: tự nhận tỉ lệ 1/{s} ({how}).", p=pno + 1, s=f"{scale:g}", how=t(how)))
        else:
            info["how"] = "none"
            scale = 1.0
            warnings.append(t("Trang {p}: không nhận được tỉ lệ – dùng 1:1 (mm trên giấy).", p=pno + 1))
    if factor and factor > 0:          # hệ số in đặt tay (PDF không có số kích thước để tự hiệu chỉnh)
        warnings.append(t("Trang {p}: hệ số độ dài ×{c} (đặt tay).", p=pno + 1, c=f"{factor:.5f}"))
        return scale, factor
    calib = 1.0
    if calibrate and info["how"] != "none":     # không biết tỉ lệ (1:1): không có gì để so số đo kích thước
        calib, n = refine.calibrate(page, scale, drawings)
        if calib != 1.0:
            warnings.append(t("Trang {p}: hiệu chỉnh độ dài ×{c} theo {n} kích thước (PDF in lệch {d} % so với tỉ lệ).",
                              p=pno + 1, c=f"{calib:.5f}", n=n, d=f"{abs(calib - 1) * 100:.3f}"))
    return scale, calib


def convert_pdf(pdf_path: str | Path, out_dir: str | Path | None = None,
                opts: Options | None = None, progress: ProgressFn | None = None) -> list[dict]:
    """Chuyển một file PDF. Trả về danh sách {file, stats, warning} cho từng DXF đã ghi."""
    opts = opts or Options()
    original_scale = opts.scale
    to_jww = opts.output == "jww"
    if to_jww:
        # dựng bản vẽ ở mm trên giấy bằng chế độ R12 (chỉ LINE/CIRCLE/ARC/TEXT/SOLID), rồi chuyển sang JWW;
        # tỉ lệ 1:N được ghi vào nhóm layer của Jw_cad
        opts = replace(opts, scale=1.0, dxf_version=JWCAD, raster_fallback=False)
    pdf_path = Path(pdf_path)
    out_dir = Path(out_dir) if out_dir else pdf_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    progress = progress or (lambda f, m: None)
    metrics = FontMetrics(opts.font)
    ext = ".jww" if to_jww else ".dxf"
    first_page_size = None

    results: list[dict] = []
    with pymupdf.open(pdf_path) as pdf:
        if pdf.needs_pass:
            raise ValueError(t("PDF có mật khẩu, không thể mở."))
        pages = parse_pages(opts.pages, pdf.page_count)
        if not pages:
            raise ValueError(t("Không có trang nào hợp lệ để chuyển."))
        single_file = opts.merge_pages or len(pages) == 1
        doc = writer = stats = None
        offset_x = 0.0
        warnings: list[str] = []

        for i, pno in enumerate(pages):
            progress(i / len(pages), f"{pdf_path.name}: trang {pno + 1}/{pdf.page_count}")
            if doc is None or not single_file:
                doc = new_doc(opts)
                stats = dict.fromkeys(("line", "dashed", "polyline", "circle", "arc", "hatch", "text",
                                       "text_merged", "vertical", "dims", "grid", "glyph", "ocr", "ocr_glyph", "image"), 0)
                writer = PageWriter(doc, opts, metrics, stats)
                offset_x = 0.0
                warnings = []
                first_page_size = None
                group_scale = None
                frame = None
            page = pdf[pno]
            if first_page_size is None:
                first_page_size = (page.rect.width * PT_TO_MM, page.rect.height * PT_TO_MM)
            drawings = page.get_drawings()
            if opts.ocr and opts.text:          # chữ đã bị in thành nét -> nhận lại bằng OCR (trước khi đọc tỉ lệ…)
                n_ocr = ocr.attach(page, drawings, pdf_path)
                if n_ocr:
                    stats["ocr"] += n_ocr
                    warnings.append(t("Trang {p}: chữ đã bị in thành nét – nhận lại {n} dòng chữ bằng OCR; nét chữ "
                                      "gốc để ở layer ẩn 文字線(OCR前).", p=pno + 1, n=n_ocr))
            n_scale, calib = page_scale(page, drawings, original_scale, opts.calibrate, pno, warnings,
                                        opts.page_scales.get(pno), factor=opts.length_factor)
            if group_scale is None:
                group_scale = n_scale
            # JWW lưu toạ độ mm trên giấy (tỉ lệ ghi vào nhóm layer); DXF lưu kích thước thật
            base = 1.0 if to_jww else n_scale
            writer.setup_page(page, offset_x, base * calib, base)
            if frame is None:     # khung trang trong toạ độ bản vẽ: để vẽ lại kết quả khớp đúng trang PDF
                a, b = writer.map_rot(0, page.rect.height), writer.map_rot(page.rect.width, 0)
                frame = (a.x, a.y, b.x, b.y)
            if opts.text:
                writer.index_text_boxes()
            # toạ độ thô (vd DocuWorks ~200 dpi): đường tròn bậc thang cần dung sai lớn hơn
            writer.arc_tol_pt = max(ARC_TOL_PT, 0.8 * refine.coord_quantum(drawings))
            first_entity = len(doc.modelspace())
            for d in drawings:
                writer.add_drawing(d)
            writer.flush_lines()
            has_text = bool(ocr.text_plain(page).strip())
            if opts.text:
                writer.add_text("PDF_TEXT")
            if opts.layer_mode == "kind" or opts.rebuild_dims:
                found = semantic.analyze_page(
                    doc, list(doc.modelspace())[first_entity:], unit=writer.unit,
                    real_per_unit=n_scale if to_jww else 1.0, metrics=metrics,
                    layer_by_kind=opts.layer_mode == "kind", make_dims=opts.rebuild_dims,
                    r12=writer.r12, for_jww=to_jww)
                stats["dims"] += found["dims"] if opts.rebuild_dims else 0
                stats["grid"] += found["grid"]
            n_img = 0
            if opts.images and page.get_image_info():
                if to_jww or not writer.r12:
                    n_img = writer.add_images(out_dir, pdf_path.stem, pno, to_jww)
                    if n_img and to_jww:
                        warnings.append(t("Trang {p}: {n} ảnh dán trong PDF – đã gói trong file JWW (layer 画像), "
                                          "mở ở máy khác không cần file ảnh.", p=pno + 1, n=n_img))
                    elif n_img:
                        warnings.append(t("Trang {p}: {n} ảnh dán trong PDF → file PNG cạnh file DXF (IMAGE).",
                                          p=pno + 1, n=n_img))
                else:
                    warnings.append(t("Trang {p} có ảnh dán trong PDF – DXF R12 không chứa được ảnh, hãy chọn "
                                      "R2000 trở lên hoặc JWW.", p=pno + 1))
            if not drawings and not has_text and not n_img:
                if to_jww:
                    warnings.append(t("Trang {p} là ảnh scan (không có nét vector) – JWW không có gì để chuyển.",
                                      p=pno + 1))
                elif opts.raster_fallback and writer.r12:
                    warnings.append(t("Trang {p} là ảnh scan – DXF R12 (Jw_cad) không chứa được ảnh, "
                                      "hãy chọn R2000 trở lên để chèn ảnh nền.", p=pno + 1))
                elif opts.raster_fallback:
                    writer.add_raster(out_dir, pdf_path.stem, pno)
                    warnings.append(t("Trang {p} là ảnh scan (không có nét vector) – đã chèn ảnh nền.", p=pno + 1))
                else:
                    warnings.append(t("Trang {p} không có nét vector.", p=pno + 1))
            offset_x += page.rect.width * writer.k * 1.05

            last_page = i == len(pages) - 1
            if not single_file or last_page:
                if opts.merge_pages or pdf.page_count == 1:
                    name = f"{pdf_path.stem}{ext}"
                else:          # mỗi trang một file, kể cả khi chỉ chọn một trang (không ghi đè lẫn nhau)
                    name = f"{pdf_path.stem}_p{pno + 1}"
                    if opts.title_names:
                        title = refine.safe_name("_".join(t for t in refine.drawing_title(page) if t))
                        if title:
                            name += f"_{title}"
                    name += ext
                out = out_dir / name
                if to_jww:
                    from jww_export import save_jww
                    save_jww(doc, out, first_page_size, group_scale=group_scale,
                             metrics=metrics, warnings=warnings, pens=parse_pens(opts.jw_pens),
                             template=opts.jww_template or None, images=list(writer.jw_images.items()))
                else:
                    purge_layers(doc)
                    finalize_doc(doc)
                    doc.saveas(out)
                results.append({"file": str(out), "stats": dict(stats), "warnings": list(warnings),
                                "frame": frame})
    progress(1.0, f"{pdf_path.name}: xong")
    return results


# --------------------------------------------------------------------------- utils

def _rgb(color) -> tuple | None:
    if not color:
        return None
    return tuple(max(0, min(255, round(c * 255))) for c in color[:3])


def _box_key(bbox) -> tuple:
    return tuple(round(v, 1) for v in bbox)


def _rgb_int(value: int) -> tuple:
    return (value >> 16) & 255, (value >> 8) & 255, value & 255


def _is_black(rgb) -> bool:
    return max(rgb) < 30


def _is_white(rgb) -> bool:
    return min(rgb) > 245


_LW = sorted(v for v in VALID_DXF_LINEWEIGHTS if v >= 0)


def _lineweight(mm: float) -> int:
    v = mm * 100
    return min(_LW, key=lambda x: abs(x - v))


_ACI_RGB = {i: ezdxf.colors.aci2rgb(i) for i in range(1, 256)}


def _nearest_aci(rgb) -> int:
    if _is_black(rgb) or _is_white(rgb):
        return 7
    return min(_ACI_RGB, key=lambda i: sum((a - b) ** 2 for a, b in zip(_ACI_RGB[i], rgb)))


# ----- nhận diện cung tròn từ chuỗi đoạn thẳng

ARC_MIN_SEGS = 6                 # cung phải có ít nhất 6 đoạn
ARC_MAX_SEG_ANGLE = math.radians(25)  # trung vị góc mỗi đoạn ≤ 25° (loại bát giác, lục giác…)
ARC_MIN_SPAN = math.radians(30)  # cung phải dài ít nhất 30°
ARC_TOL_PT = 0.2                 # sai lệch cho phép (pt), > bước làm tròn 1/600 inch của PDF
ARC_MAX_VERTICES = 3000


def _circle_fit(P: np.ndarray):
    """Khớp đường tròn bình phương tối thiểu (Kåsa). Trả về (cx, cy, r, sai lệch lớn nhất)."""
    o = P.mean(axis=0)
    Q = P - o
    A = np.c_[2 * Q, np.ones(len(Q))]
    b = (Q * Q).sum(axis=1)
    try:
        (cx, cy, c), *_ = np.linalg.lstsq(A, b, rcond=None)
    except np.linalg.LinAlgError:
        return None
    r2 = c + cx * cx + cy * cy
    if r2 <= 0:
        return None
    r = math.sqrt(r2)
    res = np.abs(np.hypot(Q[:, 0] - cx, Q[:, 1] - cy) - r).max()
    return cx + o[0], cy + o[1], r, res


def _arc_run(P: np.ndarray, tol: float):
    """Kiểm tra P có nằm trên một cung tròn không. Trả về (cx, cy, r, góc quét có dấu) hoặc None."""
    fit = _circle_fit(P)
    if fit is None:
        return None
    cx, cy, r, res = fit
    if res > tol + 0.01 * r:
        return None
    seg = np.hypot(*np.diff(P, axis=0).T)
    if seg.min() <= 0:
        return None
    # máy in PDF hay xen vài dây cung dài -> xét trung vị, chỉ chặn cứng đoạn > 60°
    seg_ang = 2 * np.arcsin(np.minimum(seg / (2 * r), 1.0))
    if np.median(seg_ang) > ARC_MAX_SEG_ANGLE or seg_ang.max() > math.radians(60):
        return None
    ang = np.arctan2(P[:, 1] - cy, P[:, 0] - cx)
    d = (np.diff(ang) + math.pi) % (2 * math.pi) - math.pi
    if not (np.all(d > 0) or np.all(d < 0)):  # phải quay một chiều quanh tâm
        return None
    span = float(d.sum())
    if abs(span) > 2 * math.pi + 0.05:
        return None
    return cx, cy, r, span


def find_arcs(pts: list, tol: float) -> list[tuple]:
    """Tách chuỗi đỉnh thành các phần: ('lines', [đỉnh…]), ('arc', tâm, r, góc đầu, góc cuối), ('circle', tâm, r)."""
    n = len(pts)
    if n > ARC_MAX_VERTICES:
        return [("lines", pts)]
    V = np.array([(p.x, p.y) for p in pts], dtype=float)
    # cả chuỗi khép kín là một đường tròn (xét chung tất cả các đỉnh thì sai số làm tròn triệt tiêu tốt hơn)
    if n > 2 * ARC_MIN_SEGS and pts[0].isclose(pts[-1], abs_tol=tol):
        whole = _arc_run(V, tol)
        if whole and abs(whole[3]) >= 2 * math.pi - 0.1:
            return [("circle", Vec2(whole[0], whole[1]), whole[2])]
    parts: list[tuple] = []
    line_run = [pts[0]]
    i = 0
    while i < n - 1:
        j = i + ARC_MIN_SEGS
        best = _arc_run(V[i:j + 1], tol) if j <= n - 1 else None
        if best:
            while j + 1 <= n - 1:
                nxt = _arc_run(V[i:j + 2], tol)
                if not nxt:
                    break
                best, j = nxt, j + 1
        if best and abs(best[3]) >= ARC_MIN_SPAN:
            cx, cy, r, span = best
            if len(line_run) > 1:
                parts.append(("lines", line_run))
            c = Vec2(cx, cy)
            if abs(span) >= 2 * math.pi - 0.1 and pts[i].isclose(pts[j], abs_tol=tol + 0.01 * r):
                parts.append(("circle", c, r))
            else:
                a0 = math.degrees(math.atan2(V[i, 1] - cy, V[i, 0] - cx))
                a1 = math.degrees(math.atan2(V[j, 1] - cy, V[j, 0] - cx))
                # ARC trong DXF luôn đi ngược chiều kim đồng hồ từ góc đầu đến góc cuối
                parts.append(("arc", c, r, a0, a1) if span > 0 else ("arc", c, r, a1, a0))
            line_run = [pts[j]]
            i = j
        else:
            line_run.append(pts[i + 1])
            i += 1
    if len(line_run) > 1:
        parts.append(("lines", line_run))
    return parts
