"""Gộp nhiều file JWW (Jw_cad) thành một file để chỉnh sửa chung.

- Mỗi bản vẽ nằm trong một ô riêng, xếp lưới trái → phải, trên → dưới theo thứ tự file; khổ giấy tự chọn cho vừa
  (4 tờ A3 → A1). Toạ độ JWW là mm trên giấy nên dời bản vẽ không đổi kích thước thật.
- Giữ nguyên nhóm layer (レイヤグループ) và layer của từng file: bản vẽ cùng dự án thường cùng quy ước (nhóm 0: bản vẽ,
  nhóm 1: khung tên…), cùng tên layer, trạng thái hiện / ẩn. Nhóm đã có bản vẽ tỉ lệ khác (1/50 gặp 1/200) thì chuyển
  sang nhóm trống – mỗi nhóm layer của Jw_cad chỉ có một tỉ lệ.
- Khối (ブロック) và số nhóm đường cong (曲線属性) được đánh số lại cho khỏi lẫn giữa các file.
- Header (màu bút, cài đặt…) lấy từ file có phiên bản JWW mới nhất (ưu tiên file đầu tiên); đối tượng của file cũ
  hơn được ghi theo phiên bản đó.
"""
from __future__ import annotations

import copy
import math
import struct
from pathlib import Path

import jww
from jww_import import _SETTING_TEXT
from jww_view import PAPERS

GROUP_SPAN = (-8, 140)        # byte của một nhóm layer trong header, quanh vị trí double tỉ lệ:
#                               trạng thái, layer đang ghi, tỉ lệ, khoá, 16 × (trạng thái, khoá) của layer
_BASE_KEYS = ("group", "style", "color", "width", "layer", "glayer", "flag")


def _scales(t: dict) -> list[float]:
    return [struct.unpack_from("<d", t["raw"], o)[0] or 1.0 for o in t["header"].scale_offsets]


def _paper(t: dict) -> tuple[int, str, float, float]:
    code = struct.unpack_from("<I", t["raw"], t["header"].zumen_offset)[0]
    code = code if code in PAPERS else 3
    return (code, *PAPERS[code])


def _setting(e: dict) -> bool:
    """Chữ cài đặt máy in Jw_cad 8 cất ở (0, -1000) ("Printer_PaperSize = 3"…): khổ giấy đổi nên bỏ đi."""
    if e["type"] != "CDataMoji":
        return False
    x, y = e["vals"][:2]
    return abs(x) < 1e-6 and abs(y + 1000) < 1e-6 and bool(_SETTING_TEXT.match(e["text"].decode("cp932", "replace")))


def _points(e: dict) -> list[tuple[float, float]]:
    t = e["type"]
    if t == "CDataSen":
        x1, y1, x2, y2 = e["pts"]
        return [(x1, y1), (x2, y2)]
    if t == "CDataEnko":
        cx, cy, r = e["vals"][:3]
        return [(cx - r, cy - r), (cx + r, cy + r)]
    if t == "CDataTen":
        return [e["pt"]]
    if t == "CDataMoji":
        x1, y1, x2, y2 = e["vals"][:4]
        return [(x1, y1), (x2, y2)]
    if t == "CDataSolid":
        p = e["pts"]
        return [(p[i], p[i + 1]) for i in range(0, 8, 2)]
    if t == "CDataSunpou":
        return _points(e["sen"]) + _points(e["moji"])
    if t == "CDataBlock":
        return [tuple(e["vals"][:2])]
    return []


def _extent(t: dict) -> tuple[float, float, float, float]:
    """Khung chứa bản vẽ (mm giấy): khổ giấy của file, nới ra nếu hình tràn ngoài khổ (bỏ vài điểm lạc rất xa)."""
    import numpy as np
    _, _, pw, ph = _paper(t)
    x0, y0, x1, y1 = -pw / 2, -ph / 2, pw / 2, ph / 2
    pts = [p for e in t["entities"] if not _setting(e) for p in _points(e)]
    if pts:
        a = np.asarray(pts, float)
        lo, hi = (np.percentile(a, 0.2, axis=0), np.percentile(a, 99.8, axis=0)) if len(a) > 500 else \
            (a.min(axis=0), a.max(axis=0))
        x0, y0, x1, y1 = min(x0, lo[0]), min(y0, lo[1]), max(x1, hi[0]), max(y1, hi[1])
    return x0, y0, x1, y1


def _grid(sizes: list[tuple[float, float]], cols: int) -> tuple[list[float], list[float]]:
    """Bề rộng từng cột, chiều cao từng hàng khi xếp các ô `sizes` theo hàng, mỗi hàng `cols` ô."""
    rows = math.ceil(len(sizes) / cols)
    colw = [max(w for i, (w, _) in enumerate(sizes) if i % cols == c) for c in range(min(cols, len(sizes)))]
    rowh = [max(h for i, (_, h) in enumerate(sizes) if i // cols == r) for r in range(rows)]
    return colw, rowh


def _layout(sizes: list[tuple[float, float]]) -> tuple[int, int]:
    """(mã khổ giấy, số cột) nhỏ nhất xếp vừa các bản vẽ cỡ `sizes` (mm giấy)."""
    best = None
    for cols in range(1, len(sizes) + 1):
        colw, rowh = _grid(sizes, cols)
        w, h = sum(colw), sum(rowh)
        for code, (_, pw, ph) in PAPERS.items():
            if w <= pw + 0.5 and h <= ph + 0.5:
                key = (pw * ph, abs(math.log((w / h) / (pw / ph))))
                if best is None or key < best[0]:
                    best = (key, code, cols)
    if best is None:                              # không khổ nào đủ: khổ lớn nhất, lưới gần vuông
        return 14, math.ceil(math.sqrt(len(sizes)))
    return best[1:]


def _remap(e: dict, gmap: dict, curve: int, blocks: dict, dx: float, dy: float) -> dict:
    """Bản sao của hình: nhóm layer mới, số nhóm đường cong và số khối mới, dời (dx, dy) mm giấy."""
    e = copy.deepcopy(e)

    def fix(o: dict, move: bool):
        o["glayer"] = gmap.get(o.get("glayer", 0), o.get("glayer", 0))
        if o.get("group"):
            o["group"] += curve
        t = o["type"]
        if t == "CDataBlock":
            o["number"] = blocks.get(o["number"], o["number"])
        if t == "CDataSunpou":
            for sub in [o["sen"], o["moji"], *o.get("parts", [])]:
                fix(sub, move)
        if not move:
            return
        if t == "CDataSen":
            x1, y1, x2, y2 = o["pts"]
            o["pts"] = (x1 + dx, y1 + dy, x2 + dx, y2 + dy)
        elif t == "CDataEnko":
            v = list(o["vals"])
            v[0] += dx
            v[1] += dy
            o["vals"] = tuple(v)
        elif t == "CDataTen":
            o["pt"] = (o["pt"][0] + dx, o["pt"][1] + dy)
        elif t == "CDataMoji":
            v = list(o["vals"])
            v[0] += dx
            v[1] += dy
            v[2] += dx
            v[3] += dy
            o["vals"] = tuple(v)
        elif t == "CDataSolid":
            p = list(o["pts"])
            for i in range(0, 8, 2):
                p[i] += dx
                p[i + 1] += dy
            o["pts"] = tuple(p)
        elif t == "CDataBlock":
            v = list(o["vals"])
            v[0] += dx
            v[1] += dy
            o["vals"] = tuple(v)
    fix(e, dx != 0 or dy != 0)
    return e


def _upgrade(e: dict, ver: int) -> dict:
    """Kích thước (寸法) của file JWW cũ (< 4.20) chưa có 2 đường dóng + 4 điểm: thêm vào (độ dài 0, điểm phụ)."""
    if e["type"] == "CDataSunpou" and ver >= 420 and "parts" not in e:
        x1, y1, x2, y2 = e["sen"]["pts"]
        base = {k: e["sen"].get(k, 0) for k in _BASE_KEYS}
        e["sxf"] = 0
        e["parts"] = [dict(base, type="CDataSen", pts=(x1, y1, x1, y1)), dict(base, type="CDataSen", pts=(x2, y2, x2, y2))]
        e["parts"] += [dict(base, type="CDataTen", pt=p, kari=1) for p in ((x1, y1), (x2, y2), (x1, y1), (x2, y2))]
    return e


def _take_images(src: list[tuple[str, bytes]], images: dict[str, bytes]) -> dict[str, str]:
    """Thêm ảnh gói của một file vào `images`. Trùng tên mà khác nội dung: đặt tên mới theo nội dung. Trả về
    {tên cũ (viết thường, không ".gz"): tên mới} cho các ảnh phải đổi tên."""
    lower = {n.lower(): n for n in images}
    rename = {}
    for name, gz in src:
        have = lower.get(name.lower())
        if have is None:
            images[name] = gz
            lower[name.lower()] = name
        elif images[have] != gz:
            new = jww.image_name(gz)
            images.setdefault(new + ".gz", gz)
            lower[(new + ".gz").lower()] = new + ".gz"
            rename[name[:-3].lower() if name.lower().endswith(".gz") else name.lower()] = new
    return rename


def _rename_image(o: dict, rename: dict[str, str]):
    """Chữ ảnh "^@BM%temp%<tên cũ>,…" -> tên mới."""
    if o.get("type") == "CDataSunpou":
        _rename_image(o["moji"], rename)
        return
    if o.get("type") != "CDataMoji" or not o["text"].startswith(b"^@BM"):
        return
    s = o["text"].decode("cp932", "replace")
    ref = jww.parse_image_ref(s)
    if not ref or not ref[0].lower().startswith(jww.IMAGE_TEMP):
        return
    new = rename.get(ref[0][len(jww.IMAGE_TEMP):].lower())
    if new:
        o["text"] = (jww.IMAGE_PREFIX + jww.IMAGE_TEMP + new + s[len(jww.IMAGE_PREFIX) + len(ref[0]):]).encode("cp932")


def merge_jww(paths, out) -> dict:
    """Gộp các file JWW `paths` (theo thứ tự) thành `out`. Trả về thông tin để ghi nhật ký."""
    from i18n import t as tr
    paths = [Path(p) for p in paths]
    if len(paths) < 2:
        raise ValueError(tr("Cần ít nhất 2 file JWW để gộp."))
    out = Path(out)
    if any(out.resolve() == p.resolve() for p in paths):
        raise ValueError(tr("Không ghi đè lên file gốc – hãy chọn tên khác."))
    files = [jww.read_jww(p) for p in paths]
    ver = max(f["header"].version for f in files)
    base = next(i for i, f in enumerate(files) if f["header"].version == ver)
    tmpl = files[base]
    h = tmpl["header"]
    warnings: list[str] = []

    # nhóm layer: giữ số nhóm của file; nhóm đã có tỉ lệ khác -> nhóm trống
    claimed: dict[int, tuple[int, int, float]] = {}      # nhóm mới -> (file, nhóm gốc, tỉ lệ)
    gmaps: list[dict[int, int]] = []
    moved = []
    for k, f in enumerate(files):
        sc = _scales(f)
        used = sorted({e["glayer"] for e in f["entities"]} | {m["glayer"] for b in f["blocks"] for m in b["members"]})
        m: dict[int, int] = {}
        for g in used:
            s = sc[g]
            if g not in claimed:
                claimed[g] = (k, g, s)
                m[g] = g
            elif math.isclose(claimed[g][2], s):
                m[g] = g
            else:
                same = [G for G, (_, gg, ss) in claimed.items() if gg == g and math.isclose(ss, s)]
                free = [G for G in range(16) if G not in claimed]
                if same:
                    m[g] = same[0]
                elif free:
                    claimed[free[0]] = (k, g, s)
                    m[g] = free[0]
                    moved.append((paths[k].name, g, free[0], s))
                else:
                    raise ValueError(tr("Các file có quá nhiều tỉ lệ khác nhau – Jw_cad chỉ có 16 nhóm layer."))
        gmaps.append(m)

    # xếp lưới: mỗi bản vẽ một ô (cột rộng bằng bản vẽ rộng nhất của cột, hàng cao bằng bản vẽ cao nhất của hàng),
    # lưới đặt giữa khổ giấy mới
    boxes = [_extent(f) for f in files]
    sizes = [(b[2] - b[0], b[3] - b[1]) for b in boxes]
    code, cols = _layout(sizes)
    colw, rowh = _grid(sizes, cols)
    W, H = sum(colw), sum(rowh)

    entities, blocks = [], []
    images: dict[str, bytes] = {}                  # ảnh gói của file gộp: "<tên>.bmp.gz" -> gzip BMP
    curve = 0
    next_block = 1
    for k, f in enumerate(files):
        r, c = divmod(k, cols)
        x0, y0, x1, y1 = boxes[k]
        dx = -W / 2 + sum(colw[:c]) + colw[c] / 2 - (x0 + x1) / 2
        dy = H / 2 - sum(rowh[:r]) - rowh[r] / 2 - (y0 + y1) / 2
        bmap = {}
        for b in f["blocks"]:
            bmap[b["number"]] = next_block
            next_block += 1
        for b in f["blocks"]:                      # thành phần khối: toạ độ trong khối, không dời
            nb = _remap({k_: v for k_, v in b.items() if k_ != "members"}, gmaps[k], curve, bmap, 0, 0)
            nb["number"] = bmap[b["number"]]
            nb["members"] = [_upgrade(_remap(o, gmaps[k], curve, bmap, 0, 0), ver) for o in b["members"]]
            blocks.append(nb)
        rename = _take_images(f.get("images", []), images)       # ảnh gói (画像同梱) của từng file: gộp theo tên
        new = [_upgrade(_remap(e, gmaps[k], curve, bmap, dx, dy), ver) for e in f["entities"] if not _setting(e)]
        if rename:
            for e in new:
                _rename_image(e, rename)
            for b in blocks[len(blocks) - len(f["blocks"]):]:
                for m in b["members"]:
                    _rename_image(m, rename)
        entities += new
        curve = max([curve] + [e["group"] + curve for e in f["entities"] if e.get("group")])

    # header: của file mẫu; từng nhóm layer đã dùng lấy từ file của nhóm đó (tỉ lệ, hiện / ẩn, tên)
    head = bytearray(tmpl["raw"][:h.end])
    lays, grps = list(h.layer_names), list(h.group_names)
    for G, (k, g, _) in claimed.items():
        src = files[k]
        so, to = src["header"].scale_offsets[g], h.scale_offsets[G]
        head[to + GROUP_SPAN[0]:to + GROUP_SPAN[1]] = src["raw"][so + GROUP_SPAN[0]:so + GROUP_SPAN[1]]
        lays[G * 16:G * 16 + 16] = src["header"].layer_names[g * 16:g * 16 + 16]
        grps[G] = src["header"].group_names[g]
    struct.pack_into("<I", head, h.zumen_offset, code)
    s, e = h.layer_name_span
    head[s:e] = b"".join(jww._string(x) for x in lays + grps)
    tail = jww._pack_images(list(images.items())) if ver >= 700 else tmpl["raw"][tmpl["lists_end"]:]
    out.write_bytes(bytes(head) + jww.pack_body(ver, tmpl["schema"], entities, blocks) + tail)
    return dict(out=out, files=len(files), entities=len(entities), blocks=len(blocks), paper=PAPERS[code][0],
                cols=cols, rows=len(rowh), scales=sorted({s for _, _, s in claimed.values()}), moved=moved,
                warnings=warnings)


def embed_report(path: Path, r: dict) -> tuple[str, str]:
    """(dòng báo cáo, kiểu ok / warn / err / skip) cho một file sau jww.embed_images (gói ảnh vào JWW)."""
    from i18n import t as tr
    if r.get("skipped") == "version":
        return tr("{f}: file JWW dạng cũ (trước Ver.7) – Jw_cad không gói ảnh được, hãy lưu lại bằng Jw_cad 7 trở lên.",
                  f=path.name), "warn"
    if r.get("skipped") == "roundtrip":
        return tr("{f}: có đối tượng chưa hỗ trợ – để nguyên file.", f=path.name), "warn"
    miss = ", ".join((r.get("missing") or [])[:3])
    if not r.get("embedded"):
        if miss:
            return tr("{f}: không tìm thấy file ảnh: {m}", f=path.name, m=miss), "err"
        return tr("{f}: không có ảnh trỏ ra ngoài (ảnh đã gói: {k}).", f=path.name, k=r.get("kept", 0)), "skip"
    line = tr("{f}: đã gói {n} ảnh vào file.", f=path.name, n=r["embedded"])
    if miss:
        return line + " " + tr("Không tìm thấy: {m}", m=miss), "warn"
    return line, "ok"
