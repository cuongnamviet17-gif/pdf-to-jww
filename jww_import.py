"""Chuyển file JWW (Jw_cad) sang DXF.

Toạ độ JWW là mm trên giấy (gốc ở tâm tờ giấy); DXF được ghi theo kích thước thật
như lệnh xuất DXF của Jw_cad: toạ độ × tỉ lệ của nhóm layer chứa đối tượng.
"""
from __future__ import annotations

import math
import re
import struct
from pathlib import Path

import ezdxf
from ezdxf.math import ConstructionEllipse, Vec2

import jww
from converter import Options, finalize_doc, new_doc, true_color_ok
from i18n import t as tr

# màu nét chuẩn của Jw_cad -> ACI (theo cách Jw_cad tự xuất DXF)
PEN_ACI = {1: 4, 2: 7, 3: 3, 4: 2, 5: 6, 6: 5, 7: 7, 8: 1, 9: 8}
SOLID_RGB_PEN = 10
SXF_BASE = 100

# kiểu nét Jw_cad -> (tên, mô tả, mẫu nét mm trên giấy; dương = nét, âm = khoảng hở, 0 = chấm)
# 2–9 lấy đúng như Jw_cad tự xuất DXF (C:\JWW\DXF_HDR.DAT): 点線1–3, 一点鎖1–2, 二点鎖1–2, 補助線種
JW_DXF_LTYPES = {
    2: ("DASHED1", "--  --  --  --  --  --  --  --  ", [1.25, -1.25]),
    3: ("DASHED2", "----    ----    ----    ----    ", [2.5, -2.5]),
    4: ("DASHED3", "------  ------  ------  ------  ", [3.75, -1.25]),
    5: ("CENTER1", "----- - ----- - ----- - ----- - ", [6.25, -1.25, 1.25, -1.25]),
    6: ("CENTER2", "----------  --  ----------  --  ", [12.5, -2.5, 2.5, -2.5]),
    7: ("PHANTOM1", "--- - - --- - - --- - - --- - - ", [3.25, -1.25, 1.25, -1.25, 1.25, -1.25]),
    8: ("PHANTOM2", "--------  -  -  --------  -  -  ", [10.0, -2.5, 1.25, -2.5, 1.25, -2.5]),
    9: ("DOT", "-   -   -   -   -   -   -   -   ", [0.625, -1.875]),
    # 11–15 ランダム線1–5, 16–20 倍長線種1–5 (cùng DXF_HDR.DAT; mục 10 là DUMMY)
    11: ("RAND1", "RANDOM 1", [1.0, -2.0, 3.0, -4.0]), 12: ("RAND2", "RANDOM 2", [2.0, -3.0, 4.0, -5.0]),
    13: ("RAND3", "RANDOM 3", [3.0, -4.0, 5.0, -6.0]), 14: ("RAND4", "RANDOM 4", [4.0, -5.0, 6.0, -7.0]),
    15: ("RAND5", "RANDOM 5", [5.0, -6.0, 7.0, -8.0]),
    16: ("LONG1", "----------  --  ----------  --  ", [32.5, -2.5, 2.5, -2.5]),
    17: ("LONG2", "--------  -  -  --------  -  -  ", [30.0, -2.5, 1.25, -2.5, 1.25, -2.5]),
    18: ("LONG3", "+++++++++++++++..+++++++++++++++", [37.5, -2.5]),
    19: ("LONG4", "+++++++++++++++..+++++++++++++++", [75.0, -5.0]),
    20: ("LONG5", "----------  --  ----------  --  ", [37.5, -7.5, 7.5, -7.5]),
    # SXF: 32 nét đứt, 33 nét đứt thưa, 34 chấm gạch dài, 35 hai chấm gạch dài, 37 chấm…
    32: ("JW_SXF32", "SXF dashed", [3.0, -1.0]), 33: ("JW_SXF33", "SXF dashed spaced", [3.0, -3.0]),
    34: ("JW_SXF34", "SXF long dashed dotted", [10.0, -1.5, 0.0, -1.5]),
    35: ("JW_SXF35", "SXF long dashed double-dotted", [10.0, -1.5, 0.0, -1.5, 0.0, -1.5]),
    36: ("JW_SXF36", "SXF long dashed triplicate-dotted", [10.0, -1.5, 0.0, -1.5, 0.0, -1.5, 0.0, -1.5]),
    37: ("JW_SXF37", "SXF dotted", [0.0, -1.0]), 38: ("JW_SXF38", "SXF chain", [10.0, -1.5, 3.0, -1.5]),
}
JW_LINETYPES = {k: v[2] for k, v in JW_DXF_LTYPES.items()}

# chữ điều khiển của Jw_cad trong chuỗi (trợ giúp Jw_cad: 文字 – 制御文字 / 特殊文字)
_CTRL = re.compile(r"\^\$[1-9]|\^[!/_\-#\"&%*ucdowbBn1-9]")
IMAGE_PREFIX = "^@BM"          # "^@BMC:\...\a.BMP,100,114.82": ảnh chèn – không phải chữ


def jw_plain(text: str) -> str:
    """Chuỗi hiển thị của chữ Jw_cad: bỏ mã kiểu chữ / màu (^! ^$3…) và mã chữ đặc biệt (^u chỉ số trên, ^w chữ
    trong vòng…) – giữ chính các ký tự; "^^" là dấu ^."""
    return _CTRL.sub("", text.replace("^^", "\0")).replace("\0", "^")
FONT_FILES = {"ＭＳ ゴシック": "msgothic.ttc", "ＭＳ Ｐゴシック": "msgothic.ttc", "MS Gothic": "msgothic.ttc",
              "ＭＳ 明朝": "msmincho.ttc", "ＭＳ Ｐ明朝": "msmincho.ttc", "MS Mincho": "msmincho.ttc"}
_SETTING_TEXT = re.compile(r"^[A-Za-z0-9_]+ = ")


class _Colors:
    def __init__(self, t: dict):
        raw, h = t["raw"], t["header"]
        self.sxf = {}
        if h.sxf_color_offset:
            for n in range(257):
                c = struct.unpack_from("<I", raw, h.sxf_color_offset + 8 * n)[0]
                self.sxf[SXF_BASE + n] = (c & 255, c >> 8 & 255, c >> 16 & 255)

    def attribs(self, color: int, rgb_value: int | None = None, aci_only: bool = False) -> dict:
        """Màu ACI (mọi bản DXF); màu SXF / RGB thêm màu thật khi bản DXF có (R2004+)."""
        if color == SOLID_RGB_PEN and rgb_value is not None:
            rgb = (rgb_value & 255, rgb_value >> 8 & 255, rgb_value >> 16 & 255)
        elif color in self.sxf:
            rgb = self.sxf[color]
        else:
            return {"color": PEN_ACI.get(color, 7)}
        if max(rgb) < 40 or min(rgb) > 235:   # đen / trắng -> màu 7 (đen trên nền trắng, trắng trên nền đen)
            return {"color": 7}
        att = {"color": _nearest_aci(rgb)}
        if not aci_only:
            att["true_color"] = ezdxf.colors.rgb2int(rgb)
        return att


_ACI = {i: ezdxf.colors.aci2rgb(i) for i in range(1, 256)}


def _nearest_aci(rgb) -> int:
    return min(_ACI, key=lambda i: sum((a - b) ** 2 for a, b in zip(_ACI[i], rgb)))


def _layer_name(g: int, l: int, names, r12: bool) -> str:
    name = f"{g:X}-{l:X}"
    extra = names[g * 16 + l].decode("cp932", "replace").strip() if names else ""
    if extra and not r12:
        name += "_" + re.sub(r'[<>/\\":;?*|=`]', "_", extra)
    return name


def convert_jww(path, out_dir=None, opts: Options | None = None, progress=None) -> list[dict]:
    """Chuyển một file JWW sang DXF. Trả về [{file, stats, warnings}] như convert_pdf."""
    opts = opts or Options()
    progress = progress or (lambda f, m: None)
    path = Path(path)
    out_dir = Path(out_dir) if out_dir else path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    progress(0.0, f"{path.name}: đọc file JWW")

    t = jww.read_jww(path)
    h = t["header"]
    raw = t["raw"]
    scales = [struct.unpack_from("<d", raw, o)[0] or 1.0 for o in h.scale_offsets]
    doc = new_doc(opts)
    r12 = doc.dxfversion == "AC1009"
    aci_only = not true_color_ok(doc)
    msp = doc.modelspace()
    colors = _Colors(t)
    stats = dict.fromkeys(("line", "circle", "arc", "ellipse", "point", "text", "solid", "block"), 0)
    warnings: list[str] = []
    embedded = jww.embedded_lookup(t.get("images", []))    # ảnh gói trong file (画像同梱)
    pngs: dict[str, tuple] = {}                           # ảnh -> (file PNG cạnh DXF, cỡ điểm ảnh)
    no_image = 0
    styles: dict[str, str] = {}
    ltypes: dict[tuple, str] = {}

    def style_for(font: bytes) -> str:
        name = font.decode("cp932", "replace")
        if name not in styles:
            sname = f"JW_FONT{len(styles) + 1}"
            doc.styles.add(sname, font=FONT_FILES.get(name, opts.font))
            styles[name] = sname
        return styles[name]

    # mẫu nét tính theo mm trên giấy: mọi nhóm layer cùng tỉ lệ (thường gặp) thì đặt $LTSCALE = tỉ lệ như
    # Jw_cad; khác tỉ lệ thì nhân riêng từng đối tượng (R12 không có: tạo một kiểu nét cho mỗi tỉ lệ)
    used_scales = {round(scales[e["glayer"]], 6) for e in t["entities"]}
    common = used_scales.pop() if len(used_scales) == 1 else None
    if common:
        doc.header["$LTSCALE"] = common

    def linetype(style: int, s: float) -> str | None:
        spec = JW_DXF_LTYPES.get(style)
        if not spec:
            return None
        name, desc, pattern = spec
        k = 1.0 if common or not r12 else s
        key = (style, k)
        if key not in ltypes:
            if k != 1.0:
                name += f"_{k:g}".replace(".", "_")
            pat = [v * k for v in pattern]
            if name in doc.linetypes:            # DASHED2, CENTER2, PHANTOM2, DOT chuẩn AutoCAD: thay bằng mẫu Jw_cad
                doc.linetypes.remove(name)
            doc.linetypes.add(name, [sum(abs(v) for v in pat)] + pat, description=desc)
            ltypes[key] = name
        return ltypes[key]

    def base(e: dict, s: float) -> dict:
        lay = _layer_name(e["glayer"], e["layer"], h.layer_names, r12)
        if lay not in doc.layers:
            doc.layers.add(lay)
        att = {"layer": lay, **colors.attribs(e["color"], e.get("rgb"), aci_only)}
        lt = linetype(e["style"], s)
        if lt:
            att["linetype"] = lt
            if not r12 and not common:
                att["ltscale"] = s
        return att

    def add(e: dict, layout, s: float, ox=0.0, oy=0.0):
        """Thêm một hình JWW vào layout; s = tỉ lệ, (ox, oy) = dịch gốc."""
        T = lambda x, y: Vec2(x * s + ox, y * s + oy)
        kind = e["type"]
        if kind == "CDataSen":
            x1, y1, x2, y2 = e["pts"]
            layout.add_line(T(x1, y1), T(x2, y2), dxfattribs=base(e, s))
            stats["line"] += 1
        elif kind == "CDataEnko":
            cx, cy, r, start, sweep, tilt, flat = e["vals"]
            att = base(e, s)
            c = T(cx, cy)
            if math.isclose(flat, 1.0, abs_tol=1e-9):
                if e["full"]:
                    layout.add_circle(c, r * s, dxfattribs=att)
                    stats["circle"] += 1
                else:
                    a0 = math.degrees(start + tilt)
                    layout.add_arc(c, r * s, a0, a0 + math.degrees(sweep), dxfattribs=att)
                    stats["arc"] += 1
            else:
                el = ConstructionEllipse(center=(c.x, c.y), major_axis=(r * s * math.cos(tilt), r * s * math.sin(tilt)),
                                         ratio=flat, start_param=0 if e["full"] else start,
                                         end_param=2 * math.pi if e["full"] else start + sweep) \
                    if flat < 1 else \
                    ConstructionEllipse(center=(c.x, c.y),
                                        major_axis=(-r * flat * s * math.sin(tilt), r * flat * s * math.cos(tilt)),
                                        ratio=1 / flat,
                                        start_param=0 if e["full"] else start - math.pi / 2,
                                        end_param=2 * math.pi if e["full"] else start + sweep - math.pi / 2)
                if r12:
                    layout.add_polyline2d([v.vec2 for v in el.vertices(el.params(73))], dxfattribs=att)
                else:
                    layout.add_ellipse(el.center, el.major_axis, el.ratio, el.start_param, el.end_param,
                                       dxfattribs=att)
                stats["ellipse"] += 1
        elif kind == "CDataTen":
            if e["kari"]:          # điểm tạm: không in ra
                return
            layout.add_point(T(*e["pt"]), dxfattribs=base(e, s))
            stats["point"] += 1
        elif kind == "CDataMoji":
            add_text(e, layout, s, T)
        elif kind == "CDataSolid":
            p = e["pts"]                             # Jw_cad: 4 điểm quanh viền (xem jww.solid)
            att = base(e, s)
            att.pop("linetype", None); att.pop("ltscale", None)
            layout.add_solid([T(*p[0:2]), T(*p[2:4]), T(*p[6:8]), T(*p[4:6])], dxfattribs=att)   # SOLID 1,2,4,3
            stats["solid"] += 1
        elif kind == "CDataSunpou":
            add(e["sen"], layout, s, ox, oy)
            add(e["moji"], layout, s, ox, oy)
            for part in e.get("parts", [])[:2]:      # hai đường dóng
                x1, y1, x2, y2 = part["pts"]
                if math.hypot(x2 - x1, y2 - y1) > 1e-9:
                    add(part, layout, s, ox, oy)
        elif kind == "CDataBlock":
            x, y, bx, by, rot = e["vals"]
            name = block_names.get(e["number"])
            if name:
                p = T(x, y)
                layout.add_blockref(name, p, dxfattribs={**base(e, s), "xscale": bx * s, "yscale": by * s,
                                                          "rotation": math.degrees(rot)})
                stats["block"] += 1

    def add_image(text: str, x1: float, y1: float, ang: float, layout, s: float, T, e: dict):
        """Ảnh chèn (^@BM…, gói trong file hoặc file ngoài) -> file PNG cạnh DXF + đối tượng IMAGE."""
        nonlocal no_image
        from io import BytesIO

        from PIL import Image
        ref = jww.parse_image_ref(text)
        if ref is None:
            return
        name, w, h, _ = ref
        if r12:
            no_image += 1
            return
        key = name.lower()
        if key not in pngs:
            try:
                if key.startswith(jww.IMAGE_TEMP):
                    gz = embedded.get(key[len(jww.IMAGE_TEMP):])
                    if gz is None:
                        raise FileNotFoundError(name)
                    im = Image.open(BytesIO(jww.gunzip_image(gz)))
                else:
                    src = Path(name) if Path(name).is_absolute() else path.parent / name
                    im = Image.open(src)
                png = out_dir / f"{path.stem}_img{len(pngs) + 1}.png"
                im.convert("RGB").save(png)
                pngs[key] = (png.name, im.size)
            except Exception:
                no_image += 1
                return
        fname, size = pngs[key]
        img_def = doc.add_image_def(filename=fname, size_in_pixel=size)
        att = base(e, s)
        att.pop("linetype", None); att.pop("ltscale", None)
        layout.add_image(img_def, insert=T(x1, y1), size_in_units=(w * s, h * s), rotation=ang, dxfattribs=att)
        stats["image"] = stats.get("image", 0) + 1

    def add_text(e: dict, layout, s: float, T):
        x1, y1, x2, y2, shu, sx, sy, sp, ang = e["vals"]
        text = e["text"].decode("cp932", "replace")
        if text.startswith(IMAGE_PREFIX):            # ảnh chèn: IMAGE + file PNG cạnh DXF (R12 không có IMAGE)
            add_image(text, x1, y1, ang, layout, s, T, e)
            return
        if not text.strip() or sy <= 0:
            return
        # Jw_cad 8 cất thiết lập máy in/hiển thị ("Printer_PaperSize = 0"…) thành chữ ở (0, -1000) trên giấy
        if abs(x1) < 1e-6 and abs(y1 + 1000) < 1e-6 and _SETTING_TEXT.match(text):
            return
        text = jw_plain(text)
        em = sy                                      # Jw_cad: cỡ chữ là cỡ font (em) – xem jww.moji
        nbytes = len(text.encode("cp932", "replace"))
        length = math.hypot(x2 - x1, y2 - y1)        # độ dài chuỗi Jw_cad (mm trên giấy)
        if length <= 0:
            length = nbytes * sx / 2 + max(len(text) - 1, 0) * sp
        natural = nbytes / 2 * em                    # độ dài với font ＭＳ ゴシック, hệ số rộng 1
        att = base(e, s)
        att.pop("linetype", None); att.pop("ltscale", None)
        att.update(style=style_for(e["font"]), height=em * jww.MSG_CAP * s, rotation=ang)   # DXF: cao chữ hoa
        if natural > 0 and length > 0:
            att["width"] = round(min(max(length / natural, 0.1), 10.0), 4)
        a, d = math.radians(ang), jww.TEXT_BASE * sy             # đáy ô chữ -> đường chân chữ
        layout.add_text(text, dxfattribs=att).dxf.insert = T(x1 - d * math.sin(a), y1 + d * math.cos(a))
        stats["text"] += 1

    # định nghĩa khối (chưa có file mẫu chứa khối để kiểm chứng)
    block_names: dict[int, str] = {}
    for b in t["blocks"]:
        name = f"JW_BLOCK{b['number']}"
        block_names[b["number"]] = name
    for b in t["blocks"]:
        blk = doc.blocks.new(block_names[b["number"]])
        for m in b["members"]:
            add(m, blk, 1.0)
    if t["blocks"]:
        warnings.append(tr("Có {n} định nghĩa khối – phần khối chưa được kiểm chứng với Jw_cad.", n=len(t['blocks'])))

    n = len(t["entities"])
    for i, e in enumerate(t["entities"]):
        if i % 5000 == 0:
            progress(i / max(n, 1) * 0.9, f"{path.name}: {i}/{n} đối tượng")
        add(e, msp, scales[e["glayer"]])

    if no_image:
        warnings.append(tr("{n} ảnh không chuyển được (DXF R12 không chứa ảnh, hoặc không tìm thấy file ảnh).", n=no_image))

    out = out_dir / f"{path.stem}.dxf"
    finalize_doc(doc)
    doc.saveas(out)
    used = {e["glayer"] for e in t["entities"]}
    if len({round(scales[g], 6) for g in used}) > 1:
        warnings.append(tr("Các nhóm layer có tỉ lệ khác nhau – mỗi đối tượng được nhân theo tỉ lệ nhóm của nó."))
    progress(1.0, f"{path.name}: xong")
    return [{"file": str(out), "stats": {k: v for k, v in stats.items() if v}, "warnings": warnings}]
