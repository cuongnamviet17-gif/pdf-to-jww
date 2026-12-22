"""Đọc/ghi file JWW (định dạng gốc của Jw_cad).

JWW là dữ liệu tuần tự hoá kiểu MFC CArchive (little-endian): phần header cố định,
danh sách đối tượng hình (CDataSen, CDataEnko, CDataMoji, CDataSolid…), danh sách
định nghĩa khối, và từ Ver.7.00 là phần ảnh đính kèm. Bố cục theo jwwlib của LibreCAD.

Khi ghi, header và phần cuối file được chép nguyên từ một file JWW mẫu do chính
Jw_cad lưu (template.jww), chỉ thay danh sách hình — nên các thiết lập mà jwwlib
không mô tả hết vẫn đúng như Jw_cad mong đợi.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from pathlib import Path

SIGNATURE = b"JwwData."


# --------------------------------------------------------------------------- đọc

class _Buf:
    def __init__(self, data: bytes, pos: int = 0):
        self.data = data
        self.pos = pos

    def take(self, fmt: str):
        v = struct.unpack_from("<" + fmt, self.data, self.pos)
        self.pos += struct.calcsize("<" + fmt)
        return v[0] if len(v) == 1 else v

    def string(self) -> bytes:
        n = self.take("B")
        if n == 0xFF:
            n = self.take("H")
            if n == 0xFFFF:
                n = self.take("I")
        s = self.data[self.pos:self.pos + n]
        self.pos += n
        return s

    def count(self) -> int:
        n = self.take("H")
        return self.take("I") if n == 0xFFFF else n


@dataclass
class Header:
    version: int
    end: int                                         # vị trí kết thúc header
    scale_offsets: list = field(default_factory=list)  # vị trí double tỉ lệ của 16 nhóm layer
    zumen_offset: int = 0                            # vị trí DWORD khổ giấy
    layer_name_span: tuple = (0, 0)                  # [đầu, cuối) của 256 tên layer + 16 tên nhóm
    group_names: list = field(default_factory=list)
    layer_names: list = field(default_factory=list)
    pen_offset: int = 0                              # 10 × (màu màn hình, độ rộng) của màu nét 0–9
    prt_pen_offset: int = 0                          # 10 × (màu in, độ rộng, bán kính điểm)
    max_width_offset: int = 0                        # 線描画の最大幅 (đơn vị độ dày nét in)
    sxf_color_offset: int = 0                        # 257 × (màu, độ rộng) của màu SXF 100–356


def read_header(data: bytes) -> Header:
    if data[:8] != SIGNATURE:
        raise ValueError("Không phải file JWW")
    b = _Buf(data, 8)
    ver = b.take("I")
    if ver < 300:
        raise ValueError(f"JWW phiên bản {ver} quá cũ")
    h = Header(version=ver, end=0)
    D, F = (lambda: b.take("I")), (lambda: b.take("d"))
    b.string()                      # ghi chú file
    h.zumen_offset = b.pos
    D()                             # khổ giấy
    D()                             # nhóm layer đang ghi
    for _ in range(16):
        D(); D()
        h.scale_offsets.append(b.pos)
        F(); D()
        for _ in range(16):
            D(); D()
    for _ in range(14 + 5 + 1):
        D()
    h.max_width_offset = b.pos
    D()                             # 線描画の最大幅: 1–100 độ dày in tính bằng chấm máy in, -N: 1/N mm
    F(); F(); F(); D(); D(); F(); F(); F(); F(); F()
    start = b.pos
    h.layer_names = [b.string() for _ in range(256)]
    h.group_names = [b.string() for _ in range(16)]
    h.layer_name_span = (start, b.pos)
    F(); F(); D(); F(); F(); F()    # bóng đổ, thiên không đồ
    D(); F(); F(); F(); F(); F(); F()
    for _ in range(8):
        F(); F(); F(); D()
    F(); F(); F(); D(); F(); F(); F(); D()
    for _ in range(11):
        F()
    h.pen_offset = b.pos
    for _ in range(10):
        D(); D()
    h.prt_pen_offset = b.pos
    for _ in range(10):
        D(); D(); F()
    for _ in range(8 + 4):
        D(); D(); D(); D()
    for _ in range(5):
        D(); D(); D(); D(); D()
    for _ in range(11 + 5):
        D()
    for _ in range(5 + 4):
        F()
    D(); D()
    if ver >= 420:
        h.sxf_color_offset = b.pos
        for _ in range(257):
            D(); D()
        for _ in range(257):
            b.string(); D(); D(); F()
        for _ in range(33):
            D(); D(); D(); D()
        for _ in range(33):
            b.string(); D()
            for _ in range(10):
                F()
    for _ in range(10):
        F(); F(); F(); D()
    F(); F(); F(); D(); D(); F(); F(); D()
    for _ in range(6):
        F()
    h.end = b.pos
    return h


_BASE = "<IBHHHHH"   # nhóm, kiểu nét, màu, độ rộng (>=351), layer, nhóm layer, cờ
_BASE_OLD = "<IBHHHH"


def _read_base(b: _Buf, ver: int) -> dict:
    if ver >= 351:
        g, style, color, width, lay, glay, flg = b.take(_BASE[1:])
    else:
        g, style, color, lay, glay, flg = b.take(_BASE_OLD[1:])
        width = 0
    return dict(group=g, style=style, color=color, width=width, layer=lay, glayer=glay, flag=flg)


def _read_object(b: _Buf, name: str, ver: int) -> dict:
    o = _read_base(b, ver)
    o["type"] = name
    if name == "CDataSen":
        o["pts"] = b.take("4d")
    elif name == "CDataEnko":
        o["vals"] = b.take("7d")
        o["full"] = b.take("I")
    elif name == "CDataTen":
        o["pt"] = b.take("2d")
        o["kari"] = b.take("I")
        if o["style"] == 100:
            o["code"] = b.take("I"); o["ang"] = b.take("d"); o["mag"] = b.take("d")
    elif name == "CDataMoji":
        o["vals"] = b.take("4dI4d")
        o["font"] = b.string()
        o["text"] = b.string()
    elif name == "CDataSolid":
        o["pts"] = b.take("8d")
        if o["color"] == 10:
            o["rgb"] = b.take("I")
    elif name == "CDataSunpou":
        o["sen"] = _read_object(b, "CDataSen", ver)
        o["moji"] = _read_object(b, "CDataMoji", ver)
        if ver >= 420:
            o["sxf"] = b.take("H")
            o["parts"] = [_read_object(b, n, ver) for n in
                          ("CDataSen", "CDataSen", "CDataTen", "CDataTen", "CDataTen", "CDataTen")]
    elif name == "CDataBlock":
        o["vals"] = b.take("5d")
        o["number"] = b.take("I")
    elif name == "CDataList":
        o["number"], o["used"], o["time"] = b.take("3I")
        o["name"] = b.string()
    else:
        raise ValueError(f"Lớp JWW chưa hỗ trợ: {name}")
    return o


class _ObjReader:
    """Giải mã thẻ lớp/đối tượng của MFC CArchive."""

    def __init__(self, b: _Buf, ver: int):
        self.b, self.ver = b, ver
        self.classes: dict[int, str] = {}
        self.schema: dict[str, int] = {}
        self.index = 1

    def read(self) -> dict | None:
        b = self.b
        tag = b.take("H")
        if tag == 0xFFFF:
            schema = b.take("H")
            n = b.take("H")
            name = b.data[b.pos:b.pos + n].decode("ascii")
            b.pos += n
            self.classes[self.index] = name
            self.schema[name] = schema
            self.index += 1
        elif tag == 0x7FFF:
            d = b.take("I")
            if not d & 0x80000000:
                raise ValueError("Tham chiếu đối tượng lặp lại chưa hỗ trợ")
            name = self.classes[d & 0x7FFFFFFF]
        elif tag & 0x8000:
            name = self.classes[tag & 0x7FFF]
        elif tag == 0:
            return None
        else:
            raise ValueError("Tham chiếu đối tượng lặp lại chưa hỗ trợ")
        self.index += 1
        return _read_object(b, name, self.ver)


def read_jww(path) -> dict:
    """Đọc file JWW. Trả về header, danh sách hình, định nghĩa khối và vị trí các phần."""
    data = Path(path).read_bytes()
    h = read_header(data)
    b = _Buf(data, h.end)
    r = _ObjReader(b, h.version)
    entities = [r.read() for _ in range(b.count())]
    data_end = b.pos
    blocks = []
    for _ in range(b.count()):
        lst = r.read()
        lst["members"] = [r.read() for _ in range(b.count())]
        blocks.append(lst)
    lists_end = b.pos
    return dict(header=h, entities=entities, blocks=blocks, schema=r.schema,
                data_end=data_end, lists_end=lists_end, size=len(data), raw=data,
                images=_read_images(data, lists_end, h.version))


# --------------------------------------------------------------------------- ảnh gói trong file (画像同梱)
# Jw_cad Ver.7.00+: sau danh sách khối là DWORD số ảnh, rồi mỗi ảnh: CString tên ("<tên>.bmp.gz"), DWORD cỡ, dữ liệu
# gzip của một file BMP 24 bit (đã thử: Jw_cad 8.25a [画像編集] → [画像同梱] rồi lưu). Chữ ảnh trong bản vẽ trỏ tới
# "^@BM%temp%<tên>.bmp,rộng,cao": khi mở file, Jw_cad giải nén ảnh vào thư mục tạm của nó – máy khác không cần file ảnh.
IMAGE_TEMP = "%temp%"


def _read_images(data: bytes, pos: int, ver: int) -> list[tuple[str, bytes]]:
    """[(tên "xxx.bmp.gz", dữ liệu gzip)] của các ảnh gói trong file; file cũ / không có ảnh: []."""
    if ver < 700 or pos + 4 > len(data):
        return []
    try:
        b = _Buf(data, pos)
        out = []
        for _ in range(b.take("I")):
            name = b.string().decode("cp932", "replace")
            n = b.take("I")
            out.append((name, data[b.pos:b.pos + n]))
            b.pos += n
        return out
    except (struct.error, IndexError):
        return []


def _pack_images(images: list[tuple[str, bytes]]) -> bytes:
    out = [struct.pack("<I", len(images))]
    for name, gz in images:
        out.append(_string(name.encode("cp932", "replace")) + struct.pack("<I", len(gz)) + gz)
    return b"".join(out)


def bmp_gzip(image) -> bytes:
    """Ảnh (đường dẫn, bytes của file ảnh, hoặc PIL.Image) -> gzip của BMP 24 bit, như Jw_cad gói."""
    import gzip
    import io

    from PIL import Image
    if isinstance(image, (str, Path)):
        image = Image.open(image)
    elif isinstance(image, (bytes, bytearray)):
        image = Image.open(io.BytesIO(image))
    buf = io.BytesIO()
    image.convert("RGB").save(buf, "BMP")
    return gzip.compress(buf.getvalue(), compresslevel=6, mtime=0)


def image_name(gz: bytes) -> str:
    """Tên ảnh gói theo nội dung (ảnh giống nhau dùng chung, gộp nhiều file không trùng tên): "PDF2JWW_<băm>.bmp"."""
    import hashlib
    return f"PDF2JWW_{hashlib.sha1(gz).hexdigest()[:16]}.bmp"


def gunzip_image(gz: bytes) -> bytes:
    """Dữ liệu ảnh gói -> bytes của file BMP."""
    import gzip
    return gzip.decompress(gz)


IMAGE_PREFIX = "^@BM"


def parse_image_ref(text: str) -> tuple[str, float, float, list[str]] | None:
    """"^@BM<tệp>,rộng,cao[,tham số Jw_cad…]" -> (tệp, rộng, cao, [tham số còn lại]); không phải ảnh: None.
    Jw_cad 8 tự thêm tham số khi lưu (",60,30,0,0,1,0,255,255,255"): rộng / cao là hai số ngay sau tên tệp."""
    if not text.startswith(IMAGE_PREFIX):
        return None
    parts = text[len(IMAGE_PREFIX):].split(",")
    if len(parts) < 3:
        return None
    try:
        return parts[0], float(parts[1]), float(parts[2]), parts[3:]
    except ValueError:
        return None


def embedded_lookup(images: list[tuple[str, bytes]]) -> dict[str, bytes]:
    """{tên ảnh viết thường, không ".gz"} -> gzip BMP, để tra "%temp%<tên>" trong chữ ảnh."""
    out = {}
    for name, gz in images:
        key = name[:-3] if name.lower().endswith(".gz") else name
        out[key.lower()] = gz
    return out


def embed_images(path, out=None) -> dict:
    """Gói các ảnh mà file JWW đang trỏ ra ngoài ("^@BMC:\...\a.bmp,…") vào chính file đó, như [画像同梱] của
    Jw_cad: mở ở máy khác không cần file ảnh. Ảnh đọc được mọi dạng PIL mở được, lưu thành BMP 24 bit nén gzip.
    Đường dẫn tương đối tính từ thư mục file JWW. Ghi đè `path` (hoặc ghi ra `out`) qua file tạm.

    An toàn: thân file được đọc ra rồi ghi lại bằng cùng bộ ghi – nếu ghi lại không ra đúng từng byte như bản gốc
    (đối tượng lạ chưa hỗ trợ), file được để nguyên. Trả về {embedded, missing, kept, skipped}."""
    path = Path(path)
    out = Path(out) if out else path
    t = read_jww(path)
    h, raw = t["header"], t["raw"]
    res = dict(embedded=0, missing=[], kept=len(t["images"]), skipped=None)
    if h.version < 700:
        res["skipped"] = "version"                # Jw_cad chỉ gói ảnh được ở dạng JWW Ver.7 trở lên
        return res
    body = raw[h.end:t["lists_end"]]
    if pack_body(h.version, t["schema"], t["entities"], t["blocks"]) != body:
        res["skipped"] = "roundtrip"
        return res
    images = list(t["images"])
    names = {n.lower() for n, _ in images}
    done: dict[str, str] = {}                     # tệp ảnh -> tên ảnh gói

    def fix(o: dict):
        if o.get("type") == "CDataSunpou":
            fix(o["moji"])
            return
        if o.get("type") != "CDataMoji":
            return
        s = o["text"].decode("cp932", "replace")
        ref = parse_image_ref(s)
        if not ref or ref[0].lower().startswith(IMAGE_TEMP):
            return
        src = Path(ref[0])
        if not src.is_absolute():
            src = path.parent / src
        key = str(src).lower()
        if key not in done:
            if not src.is_file():
                res["missing"].append(ref[0])
                return
            try:
                gz = bmp_gzip(src)
            except Exception:
                res["missing"].append(ref[0])
                return
            name = image_name(gz)
            if (name + ".gz").lower() not in names:
                images.append((name + ".gz", gz))
                names.add((name + ".gz").lower())
            done[key] = name
            res["embedded"] += 1
        tail = s[len(IMAGE_PREFIX) + len(ref[0]):]            # ",rộng,cao[,…]" giữ nguyên
        o["text"] = (IMAGE_PREFIX + IMAGE_TEMP + done[key] + tail).encode("cp932")

    for e in t["entities"]:
        fix(e)
    for b in t["blocks"]:
        for m in b["members"]:
            fix(m)
    if not res["embedded"]:
        return res
    data = raw[:h.end] + pack_body(h.version, t["schema"], t["entities"], t["blocks"]) + _pack_images(images)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_bytes(data)
    check = read_jww(tmp)                          # đọc lại được, đủ hình, đủ ảnh: mới thay file
    if len(check["entities"]) != len(t["entities"]) or len(check["images"]) != len(images):
        tmp.unlink()
        raise ValueError("Ghi lại file không khớp – giữ nguyên file gốc")
    tmp.replace(out)
    return res


# --------------------------------------------------------------------------- ghi

def _string(s: bytes) -> bytes:
    if len(s) >= 0xFF:
        return struct.pack("<BH", 0xFF, len(s)) + s
    return struct.pack("<B", len(s)) + s


def _count(n: int) -> bytes:
    return struct.pack("<H", n) if n < 0xFFFF else struct.pack("<HI", 0xFFFF, n)


def _base(o: dict, ver: int) -> bytes:
    if ver >= 351:
        return struct.pack(_BASE, o.get("group", 0), o.get("style", 1), o.get("color", 1),
                           o.get("width", 0), o.get("layer", 0), o.get("glayer", 0), o.get("flag", 0))
    return struct.pack(_BASE_OLD, o.get("group", 0), o.get("style", 1), o.get("color", 1),
                       o.get("layer", 0), o.get("glayer", 0), o.get("flag", 0))


def _object(o: dict, ver: int) -> bytes:
    t = o["type"]
    out = _base(o, ver)
    if t == "CDataSen":
        return out + struct.pack("<4d", *o["pts"])
    if t == "CDataEnko":
        return out + struct.pack("<7dI", *o["vals"], o["full"])
    if t == "CDataTen":
        out += struct.pack("<2dI", *o["pt"], o["kari"])
        if o.get("style") == 100:
            out += struct.pack("<Idd", o["code"], o["ang"], o["mag"])
        return out
    if t == "CDataMoji":
        return out + struct.pack("<4dI4d", *o["vals"]) + _string(o["font"]) + _string(o["text"])
    if t == "CDataSolid":
        out += struct.pack("<8d", *o["pts"])
        if o.get("color") == 10:
            out += struct.pack("<I", o["rgb"])
        return out
    if t == "CDataSunpou":
        out += _object(o["sen"], ver) + _object(o["moji"], ver)
        if ver >= 420:
            out += struct.pack("<H", o["sxf"]) + b"".join(_object(p, ver) for p in o["parts"])
        return out
    if t == "CDataBlock":
        return out + struct.pack("<5dI", *o["vals"], o["number"])
    if t == "CDataList":
        return out + struct.pack("<3I", o["number"], o["used"], o["time"]) + _string(o["name"])
    raise ValueError(t)


class _ObjWriter:
    def __init__(self, ver: int, schema: dict[str, int]):
        self.ver, self.schema = ver, schema
        self.classes: dict[str, int] = {}
        self.index = 1

    def write(self, o: dict) -> bytes:
        name = o["type"]
        if name not in self.classes:
            self.classes[name] = self.index
            self.index += 1
            n = name.encode("ascii")
            tag = struct.pack("<HHH", 0xFFFF, self.schema.get(name, self.ver), len(n)) + n
        else:
            ci = self.classes[name]
            tag = struct.pack("<H", 0x8000 | ci) if ci < 0x7FFF else struct.pack("<HI", 0x7FFF, 0x80000000 | ci)
        self.index += 1
        return tag + _object(o, self.ver)


def write_jww(path, entities: list[dict], template, *, group_scale: float | None = None,
              layer_names: dict[tuple[int, int], str] | None = None,
              group_names: dict[int, str] | None = None,
              images: list[tuple[str, bytes]] | None = None) -> None:
    """Ghi file JWW: header + phần cuối lấy từ template, thân là `entities`.

    template: đường dẫn file JWW mẫu (không có khối) hoặc kết quả read_jww().
    group_scale: mẫu số tỉ lệ (vd 200 cho 1/200) gán cho cả 16 nhóm layer.
    layer_names: {(nhóm, layer): tên}, group_names: {nhóm: tên} — tên mã hoá Shift-JIS.
    images: ảnh gói trong file [(tên "xxx.bmp.gz", gzip BMP)] – chữ ảnh trỏ tới "^@BM%temp%xxx.bmp,…".
    """
    t = template if isinstance(template, dict) else read_jww(template)
    if t["blocks"]:
        raise ValueError("File mẫu JWW không được chứa khối (block)")
    h: Header = t["header"]
    raw = t["raw"]
    head = bytearray(raw[:h.end])
    if group_scale:
        for off in h.scale_offsets:
            struct.pack_into("<d", head, off, float(group_scale))
    if layer_names or group_names:
        lays = list(h.layer_names)
        grps = list(h.group_names)
        for (g, l), name in (layer_names or {}).items():
            lays[g * 16 + l] = name.encode("cp932", "replace")
        for g, name in (group_names or {}).items():
            grps[g] = name.encode("cp932", "replace")
        s, e = h.layer_name_span
        head[s:e] = b"".join(_string(x) for x in lays + grps)
    if h.version >= 700:                          # ảnh gói (Ver.7.00+): của file này, không lấy ảnh của file mẫu
        tail = _pack_images(images or [])
    else:
        tail = raw[t["lists_end"]:]
    Path(path).write_bytes(bytes(head) + pack_body(h.version, t["schema"], entities) + tail)


def pack_body(ver: int, schema: dict[str, int], entities: list[dict], blocks: list[dict] = ()) -> bytes:
    """Thân file JWW: danh sách hình rồi danh sách định nghĩa khối (CDataList, mỗi khối có "members")."""
    w = _ObjWriter(ver, schema)
    body = [_count(len(entities))]
    body += [w.write(o) for o in entities]
    body.append(_count(len(blocks)))
    for b in blocks:
        body.append(w.write(b))
        body.append(_count(len(b["members"])))
        body += [w.write(o) for o in b["members"]]
    return b"".join(body)


# --------------------------------------------------------------------------- tạo hình

def sen(x1, y1, x2, y2, **attr) -> dict:
    return dict(type="CDataSen", pts=(x1, y1, x2, y2), **attr)


def enko(cx, cy, r, start_deg=0.0, end_deg=360.0, **attr) -> dict:
    """Cung tròn ngược chiều kim đồng hồ từ start_deg đến end_deg; đủ 360° là đường tròn."""
    sweep = (end_deg - start_deg) % 360.0
    full = sweep == 0.0 or math.isclose(sweep, 360.0)
    if full:
        start, sweep = 0.0, 2 * math.pi
    else:
        start, sweep = math.radians(start_deg % 360.0), math.radians(sweep)
    return dict(type="CDataEnko", vals=(cx, cy, r, start, sweep, 0.0, 1.0), full=int(full), **attr)


# ký hiệu ngoài Shift-JIS (bảng mã của Jw_cad) -> ký tự gần nhất có trong bảng mã, thay vì "?"
_CP932_ALT = str.maketrans({"▶": "＞", "►": "＞", "▷": "＞", "◀": "＜", "◄": "＜", "◁": "＜", "➡": "→",
                            "•": "・", "∙": "・", "—": "―", "¦": "｜", "µ": "μ", "˚": "°", "♦": "◆",
                            "✓": "レ", "✔": "レ", "✕": "×", "✖": "×"})


def sjis(text: str) -> bytes:
    """Chuỗi -> Shift-JIS cho Jw_cad: ký hiệu ngoài bảng mã đổi sang ký tự gần nhất (▶ -> ＞, • -> ・…) hoặc dạng
    chuẩn hoá NFKC; không có nữa mới thành "?"."""
    import unicodedata
    out = []
    for c in text.translate(_CP932_ALT):
        for cand in (c, unicodedata.normalize("NFKC", c)):
            try:
                out.append(cand.encode("cp932"))
                break
            except UnicodeEncodeError:
                continue
        else:
            out.append(b"?")
    return b"".join(out)


# Chữ Jw_cad (đo trực tiếp trên Jw_cad 8.25a, font ＭＳ ゴシック): cỡ chữ size_y là cỡ font (em) – Jw_cad vẽ đúng
# cỡ ghi trong file, ký tự toàn góc rộng size_x; điểm gốc (x, y) là góc trái dưới ô chữ, đường chân chữ cao hơn gốc
# TEXT_BASE × size_y. Chiều cao chữ hoa của ＭＳ ゴシック = MSG_CAP × em (TEXT của DXF ghi chiều cao chữ hoa).
TEXT_BASE = 0.135
MSG_CAP = 0.68


def moji(text: str, x, y, size_x, size_y, angle_deg=0.0, spacing=0.0, font="ＭＳ ゴシック",
         moji_shu=0, **attr) -> dict:
    """Chữ: (x, y) là góc trái dưới ô chữ (dưới đường chân chữ TEXT_BASE × size_y); size_x/size_y là bề rộng
    ký tự toàn góc / cỡ chữ (em), mm trên giấy."""
    enc = sjis(text)
    a = math.radians(angle_deg)
    # độ dài chuỗi: ký tự 2 byte rộng size_x, ký tự 1 byte rộng size_x/2
    length = len(enc) * size_x / 2 + max(len(text) - 1, 0) * spacing
    x2, y2 = x + length * math.cos(a), y + length * math.sin(a)
    return dict(type="CDataMoji", vals=(x, y, x2, y2, moji_shu, size_x, size_y, spacing, angle_deg),
                font=font.encode("cp932", "replace"), text=enc, **attr)


def solid(p1, p2, p3, p4, rgb: int | None = None, **attr) -> dict:
    """Tô đặc tứ giác p1-p2-p3-p4 (theo thứ tự quanh viền). rgb = 0xBBGGRR khi dùng màu tuỳ ý.

    Jw_cad nối 4 điểm theo đúng thứ tự lưu trong file (đã thử trên Jw_cad; các file mẫu của Jw_cad cũng lưu
    quanh viền) – không phải thứ tự 1,4,2,3 như jwwlib ghi, lưu thế thì hình chữ nhật thành hình nơ."""
    o = dict(type="CDataSolid", pts=(*p1, *p2, *p3, *p4), **attr)
    if rgb is not None:
        o["color"] = 10
        o["rgb"] = rgb
    return o
