"""Gộp nhiều file PDF (và ảnh JPG/PNG/TIFF…) thành một file PDF.

Trang PDF được chép nguyên vẹn (insert_pdf): nét vector, chữ, ảnh, liên kết, chú thích, ô nhập liệu và hướng xoay
giữ như file gốc – không vẽ lại thành ảnh. Mục lục (bookmark) của từng file được giữ, xếp dưới một mục mang tên file.
"""
from __future__ import annotations

import os
from pathlib import Path

import pymupdf

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".gif"}
MERGE_EXT = {".pdf"} | IMAGE_EXT
A4 = pymupdf.paper_rect("a4")
_PAGE_MIN, _PAGE_MAX = 144.0, 3400.0     # khổ ảnh hợp lí (pt): 2 inch … khổ A0; ngoài khoảng này: đặt vừa khổ A4


def is_image(path) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXT


def open_source(path) -> pymupdf.Document:
    """Mở file PDF, hoặc ảnh (đổi thành PDF: mỗi ảnh / mỗi trang TIFF một trang)."""
    path = Path(path)
    if not is_image(path):
        return pymupdf.open(path)
    with pymupdf.open(path) as img:
        return pymupdf.open("pdf", img.convert_to_pdf())


def page_count(path) -> int:
    with open_source(path) as d:
        return 0 if d.needs_pass else d.page_count


def page_source(path) -> pymupdf.Document:
    """Như open_source, nhưng trang ảnh đã có khổ giấy cuối cùng (ảnh chụp 72 dpi đặt vừa A4) – đúng các trang sẽ chép."""
    src = open_source(path)
    if not is_image(path):
        return src
    doc = pymupdf.open()
    with src:
        _add_image_pages(doc, src)
    return doc


def _runs(pages: list[int]) -> list[tuple[int, int]]:
    """[0,1,2,5,6] -> [(0,2),(5,6)]: chép từng đoạn trang liền nhau một lần."""
    runs = []
    for p in pages:
        if runs and p == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], p)
        else:
            runs.append((p, p))
    return runs


def _add_image_pages(doc: pymupdf.Document, src: pymupdf.Document) -> None:
    """Trang ảnh: giữ khổ theo độ phân giải của ảnh nếu hợp lí (bản scan 300 dpi khổ A4 -> A4), ngược lại
    (ảnh chụp 72 dpi rộng 4000 px, ảnh nhỏ) đặt vừa khổ A4 đứng / nằm theo chiều ảnh."""
    for i, page in enumerate(src):
        r = page.rect
        if _PAGE_MIN <= max(r.width, r.height) <= _PAGE_MAX:
            doc.insert_pdf(src, from_page=i, to_page=i)
            continue
        w, h = (A4.height, A4.width) if r.width > r.height else (A4.width, A4.height)
        doc.new_page(width=w, height=h).show_pdf_page(pymupdf.Rect(0, 0, w, h), src, i)


def _cross_links(doc: pymupdf.Document, src: pymupdf.Document, sel: list[int], start: int) -> None:
    """insert_pdf chỉ giữ liên kết trỏ trong cùng đoạn trang chép một lần – nối lại liên kết sang đoạn khác
    (vd lấy trang 1 và 3: liên kết trang 1 -> trang 3)."""
    runs = _runs(sel)
    if len(runs) < 2:
        return
    run_of = {p: j for j, (a, b) in enumerate(runs) for p in range(a, b + 1)}
    where = {p: start + i for i, p in enumerate(sel)}
    for p in sel:
        for link in src[p].get_links():
            to = link.get("page", -1)
            if link.get("kind") == pymupdf.LINK_GOTO and to in where and run_of[to] != run_of[p]:
                new = {k: v for k, v in link.items() if k not in ("xref", "id")}
                new["page"] = where[to]
                try:
                    doc[where[p]].insert_link(new)
                except Exception:
                    pass


def _file_toc(src: pymupdf.Document, where: dict[int, int], base: int) -> list[list]:
    """Mục lục của một file, đổi số trang sang file gộp; mục trỏ vào trang không lấy thì bỏ."""
    out = []
    try:
        toc = src.get_toc(simple=True)
    except Exception:
        return out
    for lvl, title, pno, *_ in toc:
        if pno - 1 in where:
            out.append([lvl + base, title, where[pno - 1] + 1])
    return out


def _fix_levels(toc: list[list]) -> list[list]:
    """set_toc đòi mục đầu cấp 1 và mỗi bước xuống chỉ một cấp (mục cha bị bỏ vì trang không được lấy)."""
    prev = 0
    for e in toc:
        e[0] = max(1, min(e[0], prev + 1))
        prev = e[0]
    return toc


def merge_pdfs(items, out, *, bookmarks: bool = True, progress=None) -> dict:
    """Gộp items = [(file, trang)] thành out theo đúng thứ tự.

    trang: các chỉ số trang (từ 0) cần lấy, None = cả file. File ảnh luôn lấy hết.
    bookmarks: thêm một mục lục mang tên mỗi file (mục lục sẵn có của file xếp bên dưới).
    progress(phần, chữ): báo tiến độ. Trả về {out, files, pages, size, skipped [(tên, lí do)], warnings}.
    """
    from i18n import t as tr
    out = Path(out)
    items = [(Path(p), pages) for p, pages in items]
    if len(items) < 2:
        raise ValueError(tr("Cần ít nhất 2 file để gộp."))
    if any(out.resolve() == p.resolve() for p, _ in items):
        raise ValueError(tr("Không ghi đè lên file gốc – hãy chọn tên khác."))
    doc = pymupdf.open()
    toc, skipped, warnings, files = [], [], [], 0
    for k, (path, pages) in enumerate(items):
        if progress:
            progress(0.9 * k / len(items), tr("Đang gộp {f} ({i}/{n})…", f=path.name, i=k + 1, n=len(items)))
        try:
            src = open_source(path)
        except Exception:
            skipped.append((path.name, tr("không mở được – file hỏng hoặc không phải PDF / ảnh")
                            if path.exists() else tr("không tìm thấy file")))
            continue
        with src:
            if src.needs_pass:
                skipped.append((path.name, tr("file có mật khẩu – mở bằng mật khẩu rồi lưu lại không mật khẩu")))
                continue
            n = src.page_count
            sel = list(range(n)) if pages is None or is_image(path) else sorted({i for i in pages if 0 <= i < n})
            if not sel:
                skipped.append((path.name, tr("không có trang nào được chọn")))
                continue
            start = doc.page_count
            try:
                if is_image(path):
                    _add_image_pages(doc, src)
                else:
                    runs = _runs(sel)
                    for j, (a, b) in enumerate(runs):   # final=0: các đoạn cùng file dùng chung font, ảnh
                        doc.insert_pdf(src, from_page=a, to_page=b, final=j == len(runs) - 1)
                    _cross_links(doc, src, sel, start)
            except Exception as exc:
                while doc.page_count > start:          # bỏ phần dở của file lỗi
                    doc.delete_page(-1)
                skipped.append((path.name, str(exc)))
                continue
            files += 1
            if bookmarks:
                toc.append([1, path.stem, start + 1])
            if not is_image(path):
                toc += _file_toc(src, {p: start + i for i, p in enumerate(sel)}, 1 if bookmarks else 0)
    if not doc.page_count:
        doc.close()
        raise ValueError(tr("Không có trang nào để gộp.") + "".join(f"\n{f}: {why}" for f, why in skipped))
    if toc:
        try:
            doc.set_toc(_fix_levels(toc))
            if bookmarks:
                doc.set_pagemode("UseOutlines")        # mở file là thấy cột mục lục
        except Exception as exc:
            warnings.append(tr("Không ghi được mục lục: {e}", e=exc))
    doc.set_metadata({"title": out.stem, "creator": "PDF2JWW", "producer": f"PyMuPDF {pymupdf.VersionBind}"})
    if progress:
        progress(0.92, tr("Đang ghi {f}…", f=out.name))
    pages = doc.page_count
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    try:                                               # ghi ra file tạm rồi đổi tên: lỗi giữa chừng không hỏng file cũ
        doc.save(tmp, garbage=3, deflate=True, use_objstms=1)
        doc.close()
        os.replace(tmp, out)
    except Exception:
        doc.close()
        tmp.unlink(missing_ok=True)
        raise
    return {"out": out, "files": files, "pages": pages, "size": out.stat().st_size, "skipped": skipped,
            "warnings": warnings}


def file_size(n: int) -> str:
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(1, round(n / 1024))} KB"
