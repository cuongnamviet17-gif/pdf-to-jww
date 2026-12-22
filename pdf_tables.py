"""Bảng trong PDF → Excel (.xlsx).

Bảng kẻ ô (鉄骨部材リスト, 基礎リスト, bảng trong 施工計画書…) được nhận bằng PyMuPDF `find_tables` (theo đường kẻ),
mỗi trang có bảng thành một sheet; ô gộp (柱 chiếm 4 dòng…) được gộp lại trong Excel, số ghi thành số (1,280 → 1280),
chữ giãn cách "部 位" → "部位". Khung bản vẽ + khung tên bao quanh bảng thật (find_tables cũng coi là bảng) bị bỏ.

File .xlsx được ghi trực tiếp (zip + XML theo chuẩn Office Open XML) – không cần thư viện Excel nào.
"""
from __future__ import annotations

import os
import re
import unicodedata
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import pymupdf

from i18n import t as tr

if hasattr(pymupdf, "no_recommend_layout"):     # không in lời khuyên cài pymupdf_layout mỗi lần tìm bảng
    pymupdf.no_recommend_layout()

_NUM = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?")
_NUM_COMMA = re.compile(r"-?[1-9]\d{0,2}(?:,\d{3})+(?:\.\d+)?")
_BAD_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def _is_cjk(c: str) -> bool:
    return unicodedata.east_asian_width(c) in ("W", "F")


def cell_value(s: str | None):
    """Chữ của ô -> chuỗi đã gọn, hoặc số (int / float) nếu cả ô là một con số."""
    if s is None:
        return None
    s = "\n".join(re.sub(r"[ \t　]+", " ", ln).strip() for ln in str(s).splitlines()).strip()
    if not s:
        return None
    if re.fullmatch(r"\S(?: \S)+", s) and all(_is_cjk(c) for c in s[::2]):
        s = s.replace(" ", "")                         # 部 位 -> 部位 (chữ giãn cách trong ô tiêu đề)
    x = unicodedata.normalize("NFKC", s)
    if _NUM.fullmatch(x) or _NUM_COMMA.fullmatch(x):
        v = float(x.replace(",", ""))
        return int(v) if v.is_integer() and abs(v) < 1e15 and "." not in x else v
    return s


def _inside(a, b, tol: float = 2.0) -> bool:
    return a[0] >= b[0] - tol and a[1] >= b[1] - tol and a[2] <= b[2] + tol and a[3] <= b[3] + tol


def _merges(tab) -> list[tuple[int, int, int, int]]:
    """Ô gộp (dòng đầu, cột đầu, dòng cuối, cột cuối) theo hình học của ô: ô cao / rộng phủ qua các dòng / cột sau."""
    rows = tab.rows
    ncol = tab.col_count
    colx: list[float | None] = [None] * ncol
    for r in rows:
        for j, c in enumerate(r.cells[:ncol]):
            if c is not None and (colx[j] is None or c[0] < colx[j]):
                colx[j] = c[0]
    rowy = [r.bbox[1] for r in rows]
    out = []
    for i, r in enumerate(rows):
        for j, c in enumerate(r.cells[:ncol]):
            if c is None:
                continue
            j1 = j
            while j1 + 1 < ncol and r.cells[j1 + 1] is None and colx[j1 + 1] is not None and colx[j1 + 1] < c[2] - 1:
                j1 += 1
            i1 = i
            while i1 + 1 < len(rows) and rows[i1 + 1].cells[j] is None and rowy[i1 + 1] < c[3] - 1:
                i1 += 1
            if i1 > i or j1 > j:
                out.append((i, j, i1, j1))
    return out


def page_tables(page: pymupdf.Page) -> list[dict]:
    """Các bảng của trang: {rows: [[giá trị | None]…], merges: [(r0, c0, r1, c1)…], bbox}, theo thứ tự trên → dưới,
    trái → phải."""
    try:
        found = list(page.find_tables().tables)
    except Exception:
        return []
    out = []
    for tab in found:
        raw = tab.extract()
        cells = [c for row in raw for c in row]
        filled = sum(1 for c in cells if c and str(c).strip())
        if not filled or len(raw) < 1:
            continue
        holds_other = any(o is not tab and _inside(o.bbox, tab.bbox) for o in found)
        if holds_other and filled / max(len(cells), 1) < 0.5:
            continue                                  # khung bản vẽ / khung tên bao quanh bảng thật
        rows = [[cell_value(c) for c in row] for row in raw]
        out.append(dict(rows=rows, merges=_merges(tab), bbox=tuple(tab.bbox)))
    out.sort(key=lambda d: (round(d["bbox"][1] / 20), d["bbox"][0]))
    return out


# ------------------------------------------------------------------ ghi .xlsx
def _col(n: int) -> str:
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _ref(r: int, c: int) -> str:
    return f"{_col(c)}{r + 1}"


def _text_width(v) -> float:
    s = str(v)
    return max((sum(2 if _is_cjk(c) else 1 for c in ln) for ln in s.splitlines()), default=0)


def _sheet_xml(rows: list[list], merges: list[tuple], styles: dict[tuple[int, int], int]) -> str:
    ncol = max((len(r) for r in rows), default=0)
    widths = [8.0] * ncol
    wide = {(a, b) for a, b, c, d in merges if d > b}           # ô gộp nhiều cột: không nới riêng cột đầu
    for i, r in enumerate(rows):
        for j, v in enumerate(r):
            if v is not None and styles.get((i, j)) != 2 and (i, j) not in wide:
                widths[j] = max(widths[j], min(60.0, _text_width(v) * 1.1 + 2))
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
           '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">']
    if ncol:
        out.append("<cols>" + "".join(f'<col min="{j + 1}" max="{j + 1}" width="{w:.1f}" customWidth="1"/>'
                                      for j, w in enumerate(widths)) + "</cols>")
    out.append("<sheetData>")
    for i, r in enumerate(rows):
        cells = []
        for j, v in enumerate(r):
            st = styles.get((i, j), 0)
            ref = _ref(i, j)
            if v is None:
                if st:
                    cells.append(f'<c r="{ref}" s="{st}"/>')
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                cells.append(f'<c r="{ref}" s="{st}"><v>{v!r}</v></c>')
            else:
                txt = escape(_BAD_XML.sub("", str(v))[:32000])
                cells.append(f'<c r="{ref}" s="{st}" t="inlineStr"><is><t xml:space="preserve">{txt}</t></is></c>')
        if cells:
            out.append(f'<row r="{i + 1}">' + "".join(cells) + "</row>")
    out.append("</sheetData>")
    if merges:
        out.append(f'<mergeCells count="{len(merges)}">' +
                   "".join(f'<mergeCell ref="{_ref(a, b)}:{_ref(c, d)}"/>' for a, b, c, d in merges) +
                   "</mergeCells>")
    out.append("</worksheet>")
    return "".join(out)


_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<fonts count="2"><font><sz val="10"/><name val="Yu Gothic"/><family val="3"/><charset val="128"/></font>\
<font><b/><sz val="10"/><name val="Yu Gothic"/><family val="3"/><charset val="128"/></font></fonts>
<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>
<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border>\
<border><left style="thin"><color auto="1"/></left><right style="thin"><color auto="1"/></right>\
<top style="thin"><color auto="1"/></top><bottom style="thin"><color auto="1"/></bottom><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>\
<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1">\
<alignment vertical="top" wrapText="1"/></xf>\
<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


def _sheet_name(name: str, used: set) -> str:
    base = re.sub(r"[\[\]:*?/\\]", "_", name).strip("'") or "Sheet"
    base = base[:31]
    n, out = 2, base
    while out.lower() in used:
        suffix = f" ({n})"
        out = base[:31 - len(suffix)] + suffix
        n += 1
    used.add(out.lower())
    return out


def write_xlsx(path, sheets: list[dict]) -> Path:
    """sheets: [{name, rows: [[giá trị | None]…], merges, styles: {(dòng, cột): 1 viền | 2 đậm}}…] -> file .xlsx
    (ghi ra file tạm rồi đổi tên)."""
    path = Path(path)
    used: set = set()
    names = [_sheet_name(s["name"], used) for s in sheets]
    ct = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/xl/workbook.xml" '
          'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
          '<Override PartName="/xl/styles.xml" '
          'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>']
    ct += [f'<Override PartName="/xl/worksheets/sheet{k}.xml" '
           f'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
           for k in range(1, len(sheets) + 1)]
    ct.append("</Types>")
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'officeDocument" Target="xl/workbook.xml"/></Relationships>')
    wb = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
          '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>' +
          "".join(f'<sheet name="{escape(n, {chr(34): "&quot;"})}" sheetId="{k}" r:id="rId{k}"/>'
                  for k, n in enumerate(names, 1)) + "</sheets></workbook>")
    wrels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
             '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
             "".join(f'<Relationship Id="rId{k}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                     f'relationships/worksheet" Target="worksheets/sheet{k}.xml"/>' for k in range(1, len(sheets) + 1))
             + f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
               'relationships/styles" Target="styles.xml"/></Relationships>')
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", "".join(ct))
            z.writestr("_rels/.rels", rels)
            z.writestr("xl/workbook.xml", wb)
            z.writestr("xl/_rels/workbook.xml.rels", wrels)
            z.writestr("xl/styles.xml", _STYLES)
            for k, s in enumerate(sheets, 1):
                z.writestr(f"xl/worksheets/sheet{k}.xml", _sheet_xml(s["rows"], s.get("merges", []),
                                                                      s.get("styles", {})))
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return path


# ------------------------------------------------------------------ PDF -> .xlsx
def tables_to_xlsx(src, out, *, pages: list[int] | None = None, titles: list[str] | None = None,
                   password: str | None = None, progress=None) -> dict:
    """Mỗi trang có bảng -> một sheet (tên: p<trang> + tên bản vẽ); trang có nhiều bảng: các bảng xếp dưới nhau, mỗi
    bảng có dòng tiêu đề "Bảng k (dòng × cột)". Trả về {tables, sheets, pages, file}."""
    src, out = Path(src), Path(out)
    doc = pymupdf.open(src)
    try:
        if doc.needs_pass and not doc.authenticate(password or ""):
            raise ValueError(tr("Sai mật khẩu hoặc chưa nhập mật khẩu của {f}.", f=src.name))
        targets = list(range(doc.page_count)) if pages is None else [i for i in pages if 0 <= i < doc.page_count]
        sheets, n_tables = [], 0
        for k, i in enumerate(targets):
            if progress:
                progress(k / max(len(targets), 1), tr("Đang tìm bảng trong {f} (trang {p}/{n})…", f=src.name,
                                                       p=k + 1, n=len(targets)))
            tabs = page_tables(doc[i])
            if not tabs:
                continue
            rows, merges, styles = [], [], {}
            for j, tab in enumerate(tabs):
                if len(tabs) > 1:
                    if rows:
                        rows.append([])
                    styles[(len(rows), 0)] = 2
                    rows.append([tr("Bảng {k} ({r} × {c})", k=j + 1, r=len(tab["rows"]),
                                    c=max(len(r) for r in tab["rows"]))])
                top = len(rows)
                for r_i, r in enumerate(tab["rows"]):
                    for c_i in range(len(r)):
                        styles[(top + r_i, c_i)] = 1
                    rows.append(r)
                merges += [(a + top, b, c + top, d) for a, b, c, d in tab["merges"]]
                n_tables += 1
            title = titles[i] if titles and i < len(titles) and titles[i] else ""
            sheets.append(dict(name=f"p{i + 1}" + (f" {title}" if title else ""), rows=rows, merges=merges,
                               styles=styles))
        if not sheets:
            return dict(tables=0, sheets=0, pages=len(targets), file=None)
        write_xlsx(out, sheets)
        return dict(tables=n_tables, sheets=len(sheets), pages=len(targets), file=out)
    finally:
        doc.close()
