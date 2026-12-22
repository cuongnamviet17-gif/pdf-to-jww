"""Tìm chữ trong bản vẽ: PDF (có vị trí từng chỗ để tô sáng trên khung xem), JWW, DXF.

So khớp "rộng tay" cho bản vẽ Nhật:
- chữ toàn cỡ = nửa cỡ (Ｈ－３００ = H-300, ＰＬ = PL, ｱﾝｶｰﾎﾞﾙﾄ = アンカーボルト), hoa = thường;
- bỏ qua dấu cách (部 位 = 部位, H - 300 = H-300);
- x giữa hai chữ số = × (350x350 tìm ra 350×350, 350 x 350; X1 không lẫn với ×100), Φ = φ = ø = ⌀, các kiểu gạch ngang − – — ‐ = -.
Chữ của trang PDF được ghép lại theo dòng: các mẩu chữ cùng hàng, sát nhau (CAD hay cắt rời "H-300" / "×150") được
nối thành một dòng trước khi tìm. Trang không có lớp chữ (chữ đã thành nét, ảnh scan) thì không tìm được – được đếm
riêng để báo cho người dùng.
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import pymupdf

_FOLD = {"✕": "×", "╳": "×", "ø": "φ", "⌀": "φ", "ϕ": "φ", "−": "-", "‐": "-", "‑": "-", "‒": "-",
         "–": "-", "—": "-", "―": "-", "〜": "~", "～": "~"}
_MARKS = {"゙", "゚"}            # dấu ゛ ゜ dạng ghép (từ kana nửa cỡ ｶﾞ) – ghép lại thành ガ
_SETTING_TEXT = re.compile(r"^[A-Za-z0-9_]+ = ")
SUPPORTED = (".pdf", ".jww", ".dxf")


def _fold(chars) -> list[list]:
    """Dãy ký tự -> [[ký tự đã chuẩn hoá, chỉ số ký tự gốc đầu, cuối]…] (bỏ dấu cách)."""
    out: list[list] = []
    for i, c in enumerate(chars):
        for x in unicodedata.normalize("NFKC", c).casefold():
            if x.isspace():
                continue
            x = _FOLD.get(x, x)
            if x in _MARKS and out:
                comp = unicodedata.normalize("NFC", out[-1][0] + x)
                if len(comp) == 1:
                    out[-1][0], out[-1][2] = comp, i
                    continue
            out.append([x, i, i])
    for k, e in enumerate(out):              # 350x350 = 350×350 = 350 x 350, nhưng X1 (trục) không lẫn với ×100
        if e[0] == "x" and 0 < k < len(out) - 1 and out[k - 1][0].isdigit() and out[k + 1][0].isdigit():
            e[0] = "×"
    return out


def normalize(text: str) -> str:
    """Chuỗi tìm đã chuẩn hoá (rỗng = không có gì để tìm)."""
    return "".join(x[0] for x in _fold(text))


def count_in(text: str, q: str) -> int:
    return normalize(text).count(q) if q else 0


# ------------------------------------------------------------------ dòng chữ của trang PDF
def _runs(page: pymupdf.Page) -> list[dict]:
    runs = []
    for b in page.get_text("rawdict")["blocks"]:
        for ln in b.get("lines", []):
            chars = [(c["c"], c["bbox"]) for s in ln["spans"] for c in s["chars"]]
            if not any(not c.isspace() for c, _ in chars):
                continue
            size = max((s["size"] for s in ln["spans"]), default=1.0) or 1.0
            runs.append(dict(chars=chars, dir=(round(ln["dir"][0], 2), round(ln["dir"][1], 2)), bbox=ln["bbox"],
                             size=size))
    return runs


def page_lines(page: pymupdf.Page) -> list[dict]:
    """Các dòng chữ của trang: {chars: [(ký tự, bbox | None)…], text}. Mẩu chữ cùng hướng, cùng hàng, cách nhau
    không quá một cỡ chữ được nối lại (chèn dấu cách nếu có khe)."""
    groups: dict[tuple, list] = {}
    for r in _runs(page):
        groups.setdefault(r["dir"], []).append(r)
    lines = []
    for (dx, dy), rs in groups.items():
        nx, ny = -dy, dx
        for r in rs:
            x0, y0, x1, y1 = r["bbox"]
            proj = [x * dx + y * dy for x, y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))]
            r["a0"], r["a1"] = min(proj), max(proj)
            r["c"] = (x0 + x1) / 2 * nx + (y0 + y1) / 2 * ny
        rs.sort(key=lambda r: (r["c"], r["a0"]))
        rows: list[list] = []
        for r in rs:
            if rows and abs(r["c"] - rows[-1][0]["c"]) < 0.35 * min(r["size"], rows[-1][0]["size"]):
                rows[-1].append(r)
            else:
                rows.append([r])
        for row in rows:
            row.sort(key=lambda r: r["a0"])
            cur = None
            for r in row:
                h = r["size"]
                if cur is not None and -0.3 * h <= r["a0"] - cur["a1"] <= 1.0 * h:
                    if r["a0"] - cur["a1"] > 0.25 * h:
                        cur["chars"].append((" ", None))
                    cur["chars"].extend(r["chars"])
                    cur["a1"] = max(cur["a1"], r["a1"])
                    continue
                cur = dict(chars=list(r["chars"]), a1=r["a1"])
                lines.append(cur)
    for ln in lines:
        ln["text"] = re.sub(r"\s+", " ", "".join(c for c, _ in ln["chars"])).strip()
    return lines


def _context(text: str, a: int, width: int = 90) -> str:
    """Dòng chữ dài: chỉ lấy đoạn quanh chỗ tìm thấy (vị trí a)."""
    if len(text) <= width:
        return text
    lo = max(0, min(a - width // 3, len(text) - width))
    return ("…" if lo else "") + text[lo:lo + width] + ("…" if lo + width < len(text) else "")


def find_in_lines(lines: list[dict], q: str, matrix: pymupdf.Matrix | None = None) -> list[tuple]:
    """[(Rect theo toạ độ trang đang hiện (đã xoay), dòng chữ)…] cho mọi chỗ có q (đã chuẩn hoá)."""
    out = []
    if not q:
        return out
    for ln in lines:
        f = _fold([c for c, _ in ln["chars"]])
        s = "".join(x[0] for x in f)
        k = s.find(q)
        while k >= 0:
            i0, i1 = f[k][1], f[k + len(q) - 1][2]
            boxes = [bb for _, bb in ln["chars"][i0:i1 + 1] if bb]
            r = pymupdf.Rect(min(b[0] for b in boxes), min(b[1] for b in boxes),
                             max(b[2] for b in boxes), max(b[3] for b in boxes))
            if matrix is not None:
                r = (r * matrix).normalize()
            pos = len(re.sub(r"\s+", " ", "".join(c for c, _ in ln["chars"][:i0])).lstrip())
            out.append((r, _context(ln["text"], pos)))
            k = s.find(q, k + len(q))
    return out


def find_in_page(page: pymupdf.Page, q: str) -> list[tuple]:
    return find_in_lines(page_lines(page), q, page.rotation_matrix)


def search_pdf(path, q: str, password: str | None = None, stop=None):
    """Sinh (trang, [(Rect, dòng chữ)…] | None) cho từng trang; None = trang không có lớp chữ."""
    doc = pymupdf.open(path)
    try:
        if doc.needs_pass and not doc.authenticate(password or ""):
            raise ValueError("password")
        for i in range(doc.page_count):
            if stop and stop():
                return
            page = doc[i]
            lines = page_lines(page)
            yield i, (find_in_lines(lines, q, page.rotation_matrix) if lines else None)
    finally:
        doc.close()


# ------------------------------------------------------------------ JWW, DXF
def jww_texts(path) -> list[str]:
    """Mọi chữ của file JWW (cả chữ của kích thước 寸法図形 và trong khối), đã bỏ mã điều khiển của Jw_cad."""
    import jww
    from jww_import import IMAGE_PREFIX, jw_plain
    d = jww.read_jww(path)
    raw = []

    def walk(ents):
        for e in ents:
            if e.get("type") == "CDataMoji":
                raw.append(e["text"])
            elif e.get("type") == "CDataSunpou":
                raw.append(e["moji"]["text"])
    walk(d["entities"])
    for b in d["blocks"]:
        walk(b.get("members", []))
    out = []
    for b in raw:
        s = b.decode("cp932", "replace")
        if s.startswith(IMAGE_PREFIX) or _SETTING_TEXT.match(s):
            continue
        s = jw_plain(s).strip()
        if s:
            out.append(s)
    return out


def dxf_texts(path) -> list[str]:
    """Chữ của file DXF: TEXT, MTEXT, thuộc tính khối (ATTRIB), chữ ghi đè của DIMENSION – ở model space."""
    from ezdxf import recover
    doc, _ = recover.readfile(str(path))
    out = []
    for e in doc.modelspace():
        kind = e.dxftype()
        try:
            if kind == "TEXT":
                out.append(e.plain_text())
            elif kind == "MTEXT":
                out.append(e.plain_text())
            elif kind == "INSERT":
                out.extend(a.dxf.text for a in e.attribs)
            elif kind == "DIMENSION" and e.dxf.get("text", "") not in ("", "<>", " "):
                out.append(e.dxf.text.replace("<>", ""))
        except Exception:
            continue
    return [s.strip() for s in out if s and s.strip()]


def search_cad(path, q: str) -> list[str]:
    """Các dòng chữ của file JWW / DXF có q (mỗi chỗ một mục: dòng có q hai lần thì có hai mục)."""
    path = Path(path)
    texts = jww_texts(path) if path.suffix.lower() == ".jww" else dxf_texts(path)
    out = []
    for s in texts:
        out.extend([re.sub(r"\s+", " ", s)] * count_in(s, q))
    return out
