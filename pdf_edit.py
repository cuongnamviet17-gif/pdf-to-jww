"""Sửa file PDF: sắp xếp / xoay / xoá / nhân đôi / chèn trang, trích trang, tách file, giảm dung lượng, đánh số
trang, đóng dấu (khung chữ, dấu ngày 日付印, dấu tên 認印, chữ chìm), đặt / gỡ mật khẩu, xuất trang ra ảnh (PNG, JPG, TIFF).

- Trang được chép nguyên vẹn bằng MuPDF: nét vector, chữ, ảnh, liên kết, chú thích, ô nhập liệu giữ như cũ.
- Chữ / dấu thêm vào được vẽ trên một trang phủ theo đúng chiều trang đang hiện, rồi ghép lên trang – trang bị xoay
  90° vẫn thấy chữ đứng thẳng, đúng góc đã chọn.
- Mọi hàm ghi ra file tạm rồi mới đổi tên: lỗi giữa chừng không làm hỏng file cũ; ghi đè lên chính file gốc được.
"""
from __future__ import annotations

import base64
import datetime
import json
import math
import os
import re
import shutil
from functools import lru_cache
from pathlib import Path

import pymupdf

from i18n import t as tr
from pdf_merge import _cross_links, _file_toc, _fix_levels, _runs, page_source

POSITIONS = ("br", "bc", "bl", "tr", "tc", "tl", "c")      # dưới phải … trên trái, giữa trang
COLORS = {"red": (0.82, 0.05, 0.05), "blue": (0.05, 0.25, 0.75), "black": (0.0, 0.0, 0.0), "gray": (0.5, 0.5, 0.5)}
# mức nén: (ảnh trên … dpi thì giảm, xuống … dpi, chất lượng JPEG, đổi cả ảnh không nén mất dữ liệu (PNG…) sang JPEG)
COMPRESS = {"light": (250, 200, 85, False), "medium": (180, 150, 75, True), "strong": (120, 100, 60, True)}
MM = 72 / 25.4
FONT_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
_JP = {False: ("YuGothM.ttc", "meiryo.ttc", "msgothic.ttc"), True: ("YuGothB.ttc", "meiryob.ttc", "msgothic.ttc")}
_LATIN = {False: ("arial.ttf", "segoeui.ttf", "tahoma.ttf"), True: ("arialbd.ttf", "segoeuib.ttf", "tahomabd.ttf")}
# dấu tên (認印): nét bút lông như con dấu khắc – UD デジタル教科書体 Bold, không có thì Yu Mincho / Yu Gothic đậm
_NAME_FONTS = ("UDDigiKyokashoN-B.ttc", "yumindb.ttf", "YuGothB.ttc", "meiryob.ttc", "msgothic.ttc")
NAME_KINDS = ("name", "name_h")                 # dấu tên: chữ Nhật viết dọc / một dòng ngang
_VERT = str.maketrans({"ー": "｜", "－": "｜", "-": "｜", "—": "｜", "～": "≀", "〜": "≀"})   # chữ viết dọc


class PasswordError(ValueError):
    """File cần mật khẩu mở mà chưa có / sai mật khẩu."""


# ------------------------------------------------------------------ mở, ghi
def needs_password(path) -> bool:
    with pymupdf.open(path) as d:
        return bool(d.needs_pass)


def open_pdf(path, password: str | None = None) -> pymupdf.Document:
    doc = pymupdf.open(path)
    if doc.needs_pass and not doc.authenticate(password or ""):
        doc.close()
        raise PasswordError(tr("Sai mật khẩu hoặc chưa nhập mật khẩu của {f}.", f=Path(path).name))
    return doc


def _same(a, b) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _save(doc: pymupdf.Document, out, *, garbage: int = 3, **kw) -> int:
    """Ghi ra <out>.tmp rồi đổi tên (out có thể là chính file đang mở: doc được đóng trước khi thay)."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    try:
        doc.save(tmp, garbage=garbage, deflate=True, use_objstms=1, **kw)
    except Exception:
        doc.close()
        tmp.unlink(missing_ok=True)
        raise
    doc.close()
    try:
        os.replace(tmp, out)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise
    return out.stat().st_size


def safe_name(s: str, limit: int = 60) -> str:
    """Tên file hợp lệ trên Windows từ tên bản vẽ / mục lục."""
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", s).strip(" ._")
    return re.sub(r"\s+", " ", s)[:limit].rstrip(" ._")


def parse_ranges(text: str, n: int) -> list[list[int]]:
    """"1-3, 4, 7-9" -> [[0,1,2],[3],[6,7,8]] (chỉ số từ 0); "8-" = trang 8 tới cuối. Sai cú pháp: ValueError."""
    groups = []
    for part in re.split(r"[,、;]+", text.replace("～", "-").replace("~", "-").replace("–", "-")):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d+)\s*(?:-\s*(\d*))?", part)
        if not m:
            raise ValueError(tr("Khoảng trang không hợp lệ: {s}", s=part))
        a = int(m.group(1))
        b = a if m.group(2) is None else int(m.group(2)) if m.group(2) else n
        if not 1 <= a <= n or not 1 <= b <= n:
            raise ValueError(tr("Trang {p} không có (file có {n} trang).", p=a if not 1 <= a <= n else b, n=n))
        groups.append(list(range(a - 1, b)) if a <= b else list(range(a - 1, b - 2, -1)))
    if not groups:
        raise ValueError(tr("Chưa nhập khoảng trang."))
    return groups


# ------------------------------------------------------------------ sắp xếp, trích, tách
def organize(src, items, out, *, password: str | None = None) -> dict:
    """Dựng lại file theo items = [(file | None, trang, xoay thêm, (rộng, cao))] theo thứ tự mới.

    file None: trang trắng khổ (rộng, cao) pt. Trang của file khác (PDF / ảnh) được chép vào. Trang của file gốc
    giữ liên kết, chú thích; mục lục trỏ theo vị trí mới (trang bị xoá thì mục của nó bỏ đi)."""
    src = Path(src)
    doc = open_pdf(src, password)
    n0 = doc.page_count
    toc = doc.get_toc(simple=True)
    base, order = {}, []
    try:
        for path, pno, _, size in items:
            if path is None:
                doc.new_page(width=size[0], height=size[1])
                order.append(doc.page_count - 1)
                continue
            if _same(path, src):
                if not 0 <= pno < n0:
                    raise ValueError(tr("Trang {p} không có (file có {n} trang).", p=pno + 1, n=n0))
                order.append(pno)
                continue
            key = os.path.normcase(os.path.abspath(path))
            if key not in base:
                with page_source(path) as s:
                    if s.needs_pass:
                        raise PasswordError(tr("{f}: file có mật khẩu – mở bằng mật khẩu rồi lưu lại không mật khẩu",
                                               f=Path(path).name))
                    base[key] = (doc.page_count, s.page_count)
                    doc.insert_pdf(s)
            start, count = base[key]
            if not 0 <= pno < count:
                raise ValueError(tr("Trang {p} không có (file có {n} trang).", p=pno + 1, n=count))
            order.append(start + pno)
        if not order:
            raise ValueError(tr("File phải còn ít nhất một trang."))
        # trang nhân đôi: chép thành trang thật riêng – select() với chỉ số lặp cho hai vị trí dùng chung một đối
        # tượng trang, mục lục / liên kết trỏ vào đó thành mập mờ (đọc lại nhảy sang bản sau)
        seen = set()
        for i, o in enumerate(order):
            if o in seen:
                doc.fullcopy_page(o)
                order[i] = doc.page_count - 1
            seen.add(order[i])
        doc.select(order)
        for i, (_, _, rot, _) in enumerate(items):
            if rot % 360:
                page = doc[i]
                page.set_rotation((page.rotation + rot) % 360)
        first = {}
        for i, o in enumerate(order):
            if o < n0:
                first.setdefault(o, i)
        try:
            doc.set_toc(_fix_levels([[lvl, title, first[p - 1] + 1] for lvl, title, p, *_ in toc if p - 1 in first]))
        except Exception:
            pass
    except Exception:
        doc.close()
        raise
    pages = doc.page_count
    return {"out": Path(out), "pages": pages, "size": _save(doc, out)}


def extract(src, pages: list[int], out, *, password: str | None = None) -> dict:
    """Ghi các trang (chỉ số từ 0, theo thứ tự đã cho) ra file mới."""
    return organize(src, [(src, p, 0, None) for p in pages], out, password=password)


def _part(doc: pymupdf.Document, sel: list[int]) -> pymupdf.Document:
    part = pymupdf.open()
    runs = _runs(sel) if sel == sorted(sel) else [(p, p) for p in sel]
    for j, (a, b) in enumerate(runs):
        part.insert_pdf(doc, from_page=a, to_page=b, final=j == len(runs) - 1)
    if sel == sorted(sel):
        _cross_links(part, doc, sel, 0)
    toc = _file_toc(doc, {p: i for i, p in enumerate(sel)}, 0)
    if toc:
        try:
            part.set_toc(_fix_levels(toc))
        except Exception:
            pass
    return part


def split(src, out_dir, mode: str = "each", *, n: int = 1, ranges: str = "", titles: list[str] | None = None,
          password: str | None = None, progress=None) -> list[Path]:
    """Tách file: mode each = mỗi trang một file (titles: tên bản vẽ từng trang thêm vào tên file), every = mỗi n
    trang, toc = theo mục lục cấp 1, ranges = theo khoảng trang "1-3, 4-10". Trả về các file đã ghi."""
    src, out_dir = Path(src), Path(out_dir)
    doc = open_pdf(src, password)
    try:
        total = doc.page_count
        w = len(str(total))
        groups: list[tuple[list[int], str]] = []
        if mode == "each":
            for i in range(total):
                title = safe_name(titles[i]) if titles and i < len(titles) and titles[i] else ""
                groups.append(([i], f"p{i + 1:0{w}d}" + (f"_{title}" if title else "")))
        elif mode == "every":
            n = max(1, int(n))
            for a in range(0, total, n):
                b = min(a + n, total)
                groups.append((list(range(a, b)), f"p{a + 1:0{w}d}-{b:0{w}d}" if b - a > 1 else f"p{a + 1:0{w}d}"))
        elif mode == "ranges":
            for sel in parse_ranges(ranges, total):
                a, b = sel[0] + 1, sel[-1] + 1
                groups.append((sel, f"p{a:0{w}d}-{b:0{w}d}" if len(sel) > 1 else f"p{a:0{w}d}"))
        elif mode == "toc":
            marks = sorted({p - 1: title for lvl, title, p, *_ in reversed(doc.get_toc(simple=True))
                            if lvl == 1 and 1 <= p <= total}.items())
            if not marks:
                raise ValueError(tr("File không có mục lục (bookmark) để tách."))
            if marks[0][0] > 0:
                marks.insert(0, (0, ""))
            k = len(str(len(marks)))
            for j, (a, title) in enumerate(marks):
                b = marks[j + 1][0] if j + 1 < len(marks) else total
                groups.append((list(range(a, b)), f"{j + 1:0{k}d}" + (f"_{safe_name(title)}" if title else "")))
        else:
            raise ValueError(mode)
        out_dir.mkdir(parents=True, exist_ok=True)
        files = []
        for j, (sel, suffix) in enumerate(groups):
            if progress:
                progress(j / len(groups), tr("Đang tách {f} ({i}/{n})…", f=src.name, i=j + 1, n=len(groups)))
            out = out_dir / f"{src.stem}_{suffix}.pdf"
            if _same(out, src):
                raise ValueError(tr("Không ghi đè lên file gốc – hãy chọn tên khác."))
            _save(_part(doc, sel), out)
            files.append(out)
        return files
    finally:
        doc.close()


# ------------------------------------------------------------------ xuất ảnh
IMAGE_FORMATS = {"png": ".png", "jpg": ".jpg", "tif": ".tif"}
MAX_PIXELS = 89e6            # ~270 MB bộ nhớ (RGB), dưới ngưỡng cảnh báo của Pillow: A0 300 dpi -> ~240 dpi


def to_images(src, out_dir, *, fmt: str = "png", dpi: int = 200, pages: list[int] | None = None, gray: bool = False,
              titles: list[str] | None = None, password: str | None = None, progress=None) -> dict:
    """Mỗi trang -> một file ảnh <tên>_p<trang>[_<tên bản vẽ>].png / .jpg / .tif ở độ phân giải dpi (ghi dpi vào
    ảnh nên in ra đúng khổ giấy). Trang quá lớn (> 89 triệu điểm ảnh) được hạ dpi cho vừa bộ nhớ.
    Trả về {files, reduced: [(trang, dpi thật)…]}."""
    src, out_dir = Path(src), Path(out_dir)
    fmt = fmt.lower().lstrip(".").replace("jpeg", "jpg").replace("tiff", "tif")
    if fmt not in IMAGE_FORMATS:
        raise ValueError(fmt)
    doc = open_pdf(src, password)
    try:
        total = doc.page_count
        targets = list(range(total)) if pages is None else [i for i in pages if 0 <= i < total]
        w = len(str(total))
        out_dir.mkdir(parents=True, exist_ok=True)
        files, reduced = [], []
        for k, i in enumerate(targets):
            if progress:
                progress(k / max(len(targets), 1), tr("Đang xuất ảnh {f} (trang {p}/{n})…", f=src.name, p=k + 1,
                                                       n=len(targets)))
            page = doc[i]
            z = dpi / 72
            px = page.rect.width * page.rect.height * z * z
            if px > MAX_PIXELS:
                z = math.sqrt(MAX_PIXELS / (page.rect.width * page.rect.height))
                reduced.append((i + 1, int(z * 72)))
            pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False,
                                  colorspace=pymupdf.csGRAY if gray else pymupdf.csRGB)
            real = int(round(z * 72))
            pix.set_dpi(real, real)
            title = safe_name(titles[i]) if titles and i < len(titles) and titles[i] else ""
            out = out_dir / f"{src.stem}_p{i + 1:0{w}d}{'_' + title if title else ''}{IMAGE_FORMATS[fmt]}"
            tmp = out.with_name(out.stem + ".tmp" + out.suffix)
            try:
                if fmt == "png":
                    pix.save(tmp)
                elif fmt == "jpg":
                    pix.save(tmp, jpg_quality=92)
                else:
                    pix.pil_save(tmp, format="TIFF", compression="tiff_lzw", dpi=(real, real))
                os.replace(tmp, out)
            except Exception:
                tmp.unlink(missing_ok=True)
                raise
            files.append(out)
        return dict(files=files, reduced=reduced)
    finally:
        doc.close()


# ------------------------------------------------------------------ giảm dung lượng
def _rewrite_options(threshold: int, target: int, quality: int, lossless_to_jpeg: bool):
    """Tuỳ chọn ghi lại ảnh của MuPDF: lấy mẫu lại bicubic (giảm về đúng dpi đích – cách mặc định chỉ chia đôi, ảnh
    scan 300 dpi với đích 200 dpi bị bỏ qua), chỉ thay khi ảnh mới nhỏ hơn; ảnh đen trắng (FAX/JBIG2) giữ nguyên.
    Ảnh không nén mất dữ liệu (PNG…) chỉ đổi sang JPEG ở mức vừa / mạnh."""
    m = pymupdf.mupdf
    o = m.PdfImageRewriterOptions()
    for kind in ("color", "gray"):
        for cat in ("lossy", "lossless"):
            pre = f"{kind}_{cat}_image_"
            setattr(o, pre + "subsample_method", m.FZ_SUBSAMPLE_BICUBIC)
            setattr(o, pre + "subsample_threshold", threshold)
            setattr(o, pre + "subsample_to", target)
            jpeg = cat == "lossy" or lossless_to_jpeg
            setattr(o, pre + "recompress_method", m.FZ_RECOMPRESS_JPEG if jpeg else m.FZ_RECOMPRESS_LOSSLESS)
            setattr(o, pre + "recompress_quality", str(quality))
    o.bitonal_image_recompress_method = m.FZ_RECOMPRESS_NEVER
    o.recompress_when = m.FZ_RECOMPRESS_WHEN_SMALLER
    return o


def compress(src, out, level: str = "medium", *, password: str | None = None) -> dict:
    """Giảm độ phân giải / nén lại ảnh trong PDF, dọn đối tượng thừa (trùng lặp, không dùng). Nét vector và chữ
    không đổi. Không nhỏ hơn bản gốc thì giữ nguyên bản gốc. Trả về {before, after, kept}."""
    src, out = Path(src), Path(out)
    before = src.stat().st_size
    thr, target, quality, lossless = COMPRESS[level]
    doc = open_pdf(src, password)
    restored = []
    with open_pdf(src, password) as ref:
        before_sig = [_signature(page) for page in ref]
        try:
            doc.rewrite_images(options=_rewrite_options(thr, target, quality, lossless))
        except Exception:
            pass                                         # PDF có ảnh lạ: vẫn dọn đối tượng thừa
        # rewrite_images viết lại luồng nội dung mọi trang; gặp chỗ lỗi cú pháp (ảnh inline có không gian màu lạ…)
        # MuPDF bỏ luôn phần sau – trang 187 file TSF mất hết chữ. Trang nào khác bản gốc: trả lại nội dung gốc.
        for i, sig in enumerate(before_sig):
            if _signature(doc[i]) != sig:
                _restore_page(doc, ref, i)
                restored.append(i + 1)
    # KHÔNG subset_fonts(): MuPDF làm hỏng font CID Shift-JIS (…-90ms-RKSJ-H) – trang 187 file TSF mất cả tiêu đề
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    try:
        doc.save(tmp, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, use_objstms=1)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    finally:
        doc.close()
    after = tmp.stat().st_size
    if after < before * 0.98:
        os.replace(tmp, out)
        return {"out": out, "before": before, "after": after, "kept": False, "restored": restored}
    tmp.unlink(missing_ok=True)                            # không nhỏ đi: giữ bản gốc
    if not _same(src, out):
        shutil.copyfile(src, out)
    return {"out": out, "before": before, "after": before, "kept": True, "restored": restored}


def _signature(page) -> tuple:
    """Dấu vết nội dung trang để biết trang có bị đổi khi ghi lại ảnh: chữ, số nét vẽ, số ảnh (cả ảnh inline)."""
    try:
        return page.get_text("text"), len(page.get_cdrawings()), len(page.get_image_info())
    except Exception:
        return None


def _restore_page(doc: pymupdf.Document, ref: pymupdf.Document, i: int) -> None:
    """Trả trang i của doc về đúng nội dung của ref (cùng một file mở hai lần nên số đối tượng trùng nhau):
    đối tượng trang, luồng nội dung, bảng tài nguyên. Ảnh XObject đã nén lại vẫn dùng bản mới."""
    xref = ref[i].xref
    for c in ref[i].get_contents():
        doc.update_stream(c, ref.xref_stream(c))
    kind, val = ref.xref_get_key(xref, "Resources")
    if kind == "xref":
        rx = int(val.split()[0])
        doc.update_object(rx, ref.xref_object(rx, compressed=False))
    doc.update_object(xref, ref.xref_object(xref, compressed=False))


# ------------------------------------------------------------------ chữ, dấu phủ lên trang
def _is_cjk(c: str) -> bool:
    o = ord(c)
    return 0x2E80 <= o <= 0x9FFF or 0xF900 <= o <= 0xFAFF or 0xFF00 <= o <= 0xFFEF or 0x3000 <= o <= 0x303F


@lru_cache(maxsize=8)
def _font_file(name: str) -> pymupdf.Font:
    return pymupdf.Font(fontfile=str(FONT_DIR / name))


def font_for(text: str, bold: bool = False) -> pymupdf.Font:
    """Font Windows có đủ chữ: chữ Nhật -> Yu Gothic / Meiryo / MS Gothic; tiếng Việt -> Arial…; ASCII -> Helvetica."""
    if any(_is_cjk(c) for c in text):
        names = _JP[bold]
    elif all(ord(c) < 128 for c in text):
        return pymupdf.Font("hebo" if bold else "helv")
    else:
        names = _LATIN[bold]
    for name in names:
        if (FONT_DIR / name).is_file():
            return _font_file(name)
    return pymupdf.Font("hebo" if bold else "helv")


def _metrics(font: pymupdf.Font, text: str, size: float) -> tuple[float, float, float]:
    """(rộng, phần trên đường chân chữ, phần dưới) – theo pt."""
    return font.text_length(text, fontsize=size), font.ascender * size, -font.descender * size


def _write(tp, text: str, font, size: float, x: float, y: float, color, opacity: float = 1.0, morph=None):
    tw = pymupdf.TextWriter(tp.rect)
    tw.append((x, y), text, font=font, fontsize=size)
    tw.write_text(tp, color=color, opacity=opacity, morph=morph)


def _anchor(pos, W: float, H: float, w: float, h: float, margin: float) -> tuple[float, float]:
    """Góc trên trái của hộp w×h đặt ở vị trí pos (cách mép margin) trên trang W×H nhìn thấy. pos là mã góc ("tr"…)
    hoặc (x, y) = tâm hộp theo pt (đặt bằng cách kéo trên hình xem trước)."""
    if not isinstance(pos, str):
        return pos[0] - w / 2, pos[1] - h / 2
    x = margin if pos[-1] == "l" else W - margin - w if pos[-1] == "r" else (W - w) / 2
    y = margin if pos[0] == "t" else H - margin - h if pos[0] == "b" else (H - h) / 2
    return x, y


def _overlay(doc: pymupdf.Document, targets: list[int], draw, tags=None) -> None:
    """Vẽ draw(trang_phủ, thứ_tự, số_trang) trên trang phủ cùng khổ trang nhìn thấy, rồi ghép lên từng trang đích.
    Các trang phủ nằm chung một tài liệu: font chỉ nhúng một lần cho cả file. tags(thứ_tự, số_trang) -> danh sách
    ghi chú (dict) hoặc None: lưu kèm vào lớp vừa ghép để lần sau mở cửa sổ Ghi chú là sửa / xoá lại được."""
    tmp = pymupdf.open()
    for k, i in enumerate(targets):
        r = doc[i].rect
        draw(tmp.new_page(width=r.width, height=r.height), k, i)
    try:
        tmp.subset_fonts()
    except Exception:
        pass
    for k, i in enumerate(targets):
        page = doc[i]
        rot = page.rotation
        if rot:
            page.set_rotation(0)                       # trang phủ vẽ theo chiều nhìn thấy: xoay theo trang
        page.show_pdf_page(page.rect, tmp, k, rotate=rot)
        if rot:
            page.set_rotation(rot)
        items = tags(k, i) if tags is not None else None
        if items:
            _tag_layer(doc, doc[i], items)
    tmp.close()


# ------------------------------------------------------------------ lớp ghi chú sửa lại được
# Lớp ghi chú / con dấu là một Form XObject (show_pdf_page) được gọi bằng luồng nội dung riêng " q /fzFrmN Do Q ".
# Trong từ điển của Form đó có khoá riêng MARK_KEY trỏ tới luồng JSON chứa các ghi chú (toạ độ theo trang nhìn thấy,
# kèm góc xoay, khổ trang lúc lưu). Mở lại: bỏ lớp đó khỏi trang, nạp các ghi chú để sửa, lưu thì vẽ lại lớp mới.
# Lớp và dữ liệu nằm trong tài nguyên của trang nên đi theo trang khi chép / gộp / sắp xếp trang.
MARK_KEY = "PDF2JWWMarkup"
_DO = re.compile(rb"\s*q\s*/([^\s/\[\]<>()]+)\s+Do\s*Q\s*")


def markup_payload(items: list[dict], page: pymupdf.Page) -> bytes:
    """JSON các ghi chú (ảnh / dữ liệu bytes -> base64) + góc xoay, khổ trang nhìn thấy."""
    out = []
    for it in items:
        d = {}
        for k, v in it.items():
            if isinstance(v, (bytes, bytearray)):
                d[k] = {"b64": base64.b64encode(bytes(v)).decode("ascii")}
            elif k == "pts":
                d[k] = [[float(q[0]), float(q[1])] for q in v]
            else:
                d[k] = v
        out.append(d)
    return json.dumps({"app": "PDF to JWW", "v": 1, "rot": page.rotation,
                       "wh": [round(page.rect.width, 2), round(page.rect.height, 2)], "items": out},
                      ensure_ascii=False).encode("utf-8")


def _payload_items(data: bytes, page: pymupdf.Page) -> list[dict] | None:
    """Ghi chú trong JSON; None nếu hỏng hoặc trang đã bị xoay / đổi khổ sau khi lưu (toạ độ không còn khớp)."""
    try:
        d = json.loads(data.decode("utf-8"))
        if d.get("rot", 0) != page.rotation or any(abs(a - b) > 0.6 for a, b in
                                                   zip(d.get("wh", (0, 0)), (page.rect.width, page.rect.height))):
            return None
        items = []
        for it in d["items"]:
            it = {k: base64.b64decode(v["b64"]) if isinstance(v, dict) and "b64" in v else v for k, v in it.items()}
            it["pts"] = [tuple(q) for q in it.get("pts", [])]
            items.append(it)
        return items
    except Exception:
        return None


def _xobjects(doc: pymupdf.Document, page: pymupdf.Page) -> tuple[int, list[tuple[str, int]]]:
    """(xref của object chứa từ điển XObject của trang, [(tên, xref)…])."""
    holder = page.xref
    t, v = doc.xref_get_key(page.xref, "Resources")
    if t == "xref":
        holder = int(v.split()[0])
        t, v = doc.xref_get_key(holder, "XObject")
    else:
        t, v = doc.xref_get_key(page.xref, "Resources/XObject")
    if t == "xref":
        holder = int(v.split()[0])
        v = doc.xref_object(holder)
    elif t != "dict":
        return holder, []
    return holder, [(n, int(x)) for n, x in re.findall(r"/([^\s/<>\[\]()]+)\s+(\d+)\s+0\s+R", v)]


def markup_layers(doc: pymupdf.Document, page: pymupdf.Page) -> list[tuple[str, int, int]]:
    """Các lớp ghi chú sửa lại được của trang: [(tên XObject, xref Form, xref JSON)…]."""
    out = []
    for name, fx in _xobjects(doc, page)[1]:
        try:
            t, v = doc.xref_get_key(fx, MARK_KEY)
        except Exception:
            continue
        if t == "xref":
            out.append((name, fx, int(v.split()[0])))
    return out


def _tag_layer(doc: pymupdf.Document, page: pymupdf.Page, items: list[dict]) -> bool:
    """Gắn JSON ghi chú vào lớp vừa ghép (luồng nội dung cuối " q /fzFrmN Do Q ")."""
    cs = page.get_contents()
    m = _DO.fullmatch(doc.xref_stream(cs[-1]) or b"") if cs else None
    if not m:
        return False
    name = m.group(1).decode("latin-1")
    fx = dict(_xobjects(doc, page)[1]).get(name)
    if fx is None:
        return False
    jx = doc.get_new_xref()
    doc.update_object(jx, "<<>>")
    doc.update_stream(jx, markup_payload(items, page), compress=True)
    doc.xref_set_key(fx, MARK_KEY, f"{jx} 0 R")
    return True


def read_markups(doc: pymupdf.Document, pno: int) -> list[dict]:
    """Các ghi chú đã lưu (sửa lại được) của trang pno."""
    page = doc[pno]
    out = []
    for _, _, jx in markup_layers(doc, page):
        items = _payload_items(doc.xref_stream(jx) or b"", page)
        if items:
            out += items
    return out


def strip_markups(doc: pymupdf.Document, pno: int) -> int:
    """Bỏ các lớp ghi chú sửa lại được khỏi trang pno (trong bộ nhớ; lưu file thì phần thừa được dọn). Lớp mà dữ
    liệu không còn khớp trang (trang xoay / đổi khổ sau khi lưu) được giữ nguyên như nét thường."""
    page = doc[pno]
    layers = [(n, fx) for n, fx, jx in markup_layers(doc, page)
              if _payload_items(doc.xref_stream(jx) or b"", page) is not None]
    if not layers:
        return 0
    names = {n for n, _ in layers}
    t, v = doc.xref_get_key(page.xref, "Contents")
    cs = page.get_contents()
    keep = [c for c in cs if not ((m := _DO.fullmatch(doc.xref_stream(c) or b"")) and
                                  m.group(1).decode("latin-1") in names)]
    if t == "array" and len(keep) != len(cs):
        doc.xref_set_key(page.xref, "Contents", "[" + " ".join(f"{c} 0 R" for c in keep) + "]")
    holder = _xobjects(doc, page)[0]
    obj = doc.xref_object(holder)
    for name, fx in layers:
        obj = re.sub(rf"/{re.escape(name)}\s+{fx}\s+0\s+R", "", obj, count=1)
        doc.update_stream(fx, b" ")                    # phòng khi lệnh vẽ lớp đã bị gộp vào luồng khác
        doc.xref_set_key(fx, "Resources", "<<>>")
        doc.xref_set_key(fx, MARK_KEY, "null")
    doc.update_object(holder, obj)
    return len(layers)


def _targets(doc, pages, first: int = 1) -> list[int]:
    keep = None if pages is None else set(pages)
    return [i for i in range(doc.page_count) if i >= first - 1 and (keep is None or i in keep)]


def number_pages(src, out, *, fmt: str = "{n} / {N}", pos: str = "bc", size: float = 10.0, start: int = 1,
                 first: int = 1, pages=None, color: str = "black", margin_mm: float = 8.0,
                 password: str | None = None) -> dict:
    """Đánh số trang: {n} = số trang, {N} = số cuối. first: bắt đầu đánh từ trang này (bìa không đánh số);
    pages: chỉ các trang này (chỉ số từ 0). Số chạy liên tục trên các trang được đánh."""
    doc = open_pdf(src, password)
    try:
        targets = _targets(doc, pages, first)
        last = start + len(targets) - 1
        rgb = COLORS.get(color, COLORS["black"])

        def draw(tp, k, _):
            text = fmt.replace("{n}", str(start + k)).replace("{N}", str(last))
            font = font_for(text)
            w, asc, desc = _metrics(font, text, size)
            x, y = _anchor(pos, tp.rect.width, tp.rect.height, w, asc + desc, margin_mm * MM)
            _write(tp, text, font, size, x, y + asc, rgb)

        _overlay(doc, targets, draw)
    except Exception:
        doc.close()
        raise
    return {"out": Path(out), "pages": len(targets), "size": _save(doc, out)}


def today() -> str:
    return datetime.date.today().strftime("%Y.%m.%d")


def _fit(font, text: str, size: float, width: float) -> float:
    w = font.text_length(text, fontsize=1)
    return min(size, width / w) if w > 0 else size


def _box_layout(lines: list[str], size: float):
    fonts = [font_for(s, bold=j == 0) for j, s in enumerate(lines)]
    sizes = [size if j == 0 else size * 0.6 for j in range(len(lines))]
    widths = [f.text_length(s, fontsize=z) for f, s, z in zip(fonts, lines, sizes)]
    pad = size * 0.35
    heights = [z * 1.2 for z in sizes]
    return fonts, sizes, widths, heights, pad, max(widths) + 2 * pad, sum(heights) + 2 * pad * 0.6


def _draw_box(tp, lines: list[str], pos, size, rgb, opacity, margin):
    """Khung chữ nhật viền màu, các dòng chữ căn giữa (vd 承認 / 2026.12.03)."""
    fonts, sizes, widths, heights, pad, w, h = _box_layout(lines, size)
    x, y = _anchor(pos, tp.rect.width, tp.rect.height, w, h, margin)
    sh = tp.new_shape()
    sh.draw_rect(pymupdf.Rect(x, y, x + w, y + h))
    sh.finish(color=rgb, width=max(size * 0.07, 0.8), stroke_opacity=opacity)
    sh.commit()
    cy = y + pad * 0.6
    for f, s, z, lw, lh in zip(fonts, lines, sizes, widths, heights):
        base = cy + (lh - (f.ascender - f.descender) * z) / 2 + f.ascender * z
        _write(tp, s, f, z, x + (w - lw) / 2, base, rgb, opacity)
        cy += lh


def _draw_date_stamp(tp, top: str, date: str, bottom: str, pos, size, rgb, opacity, margin):
    """Dấu ngày (日付印): vòng tròn đỏ, hai vạch ngang; trên: chữ (承認…), giữa: ngày, dưới: tên."""
    R = size * 2.6
    x, y = _anchor(pos, tp.rect.width, tp.rect.height, 2 * R, 2 * R, margin)
    c = pymupdf.Point(x + R, y + R)
    d = R * 0.34                                       # nửa bề cao dải giữa
    half = math.sqrt(R * R - d * d)
    lw = max(R * 0.045, 0.8)
    sh = tp.new_shape()
    sh.draw_circle(c, R)
    sh.draw_line(pymupdf.Point(c.x - half, c.y - d), pymupdf.Point(c.x + half, c.y - d))
    sh.draw_line(pymupdf.Point(c.x - half, c.y + d), pymupdf.Point(c.x + half, c.y + d))
    sh.finish(color=rgb, width=lw, stroke_opacity=opacity)
    sh.commit()
    seg = R - d                                        # bề cao phần trên / dưới
    for text, mid, avail_h, middle in ((top, c.y - d - seg * 0.47, seg * 0.62, False), (date, c.y, 2 * d * 0.7, True),
                                       (bottom, c.y + d + seg * 0.47, seg * 0.62, False)):
        if not text:
            continue
        f = font_for(text, bold=True)
        off = abs(mid - c.y) + avail_h / 2             # chỗ hẹp nhất của dải chữ
        width = 2 * half * 0.9 if middle else 2 * math.sqrt(max(R * R - off * off, 0)) * 0.9
        z = _fit(f, text, avail_h / (f.ascender - f.descender), width)
        tw = f.text_length(text, fontsize=z)
        base = mid + (f.ascender + f.descender) * z / 2   # tâm hộp chữ (ascender … descender) ở giữa dải
        _write(tp, text, f, z, c.x - tw / 2, base, rgb, opacity)


def _wm_layout(text: str, size: float, W: float, H: float):
    """Chữ chìm trên trang W×H: (font, cỡ, rộng chữ, góc, rộng / cao hộp bao của chữ xoay)."""
    f = font_for(text, bold=True)
    angle = math.degrees(math.atan2(H, W))
    diag = math.hypot(W, H)
    z = size if size > 0 else min(_fit(f, text, 400, diag * 0.62), min(W, H) * 0.2)
    w = f.text_length(text, fontsize=z)
    th = (f.ascender - f.descender) * z
    a = math.radians(angle)
    return f, z, w, angle, abs(w * math.cos(a)) + abs(th * math.sin(a)), abs(w * math.sin(a)) + abs(th * math.cos(a))


def _draw_watermark(tp, text: str, size, rgb, opacity, pos=None, page_wh=None):
    """Chữ chìm lớn nằm chéo (từ góc dưới trái lên góc trên phải), giữa trang hoặc tâm ở pos (x, y).
    page_wh: khổ trang thật dùng để tính góc / cỡ (khi vẽ riêng con dấu ra ảnh xem trước)."""
    W, H = page_wh or (tp.rect.width, tp.rect.height)
    f, z, w, angle, _, _ = _wm_layout(text, size, W, H)
    c = pymupdf.Point(*(pos if pos is not None and not isinstance(pos, str) else
                        (tp.rect.width / 2, tp.rect.height / 2)))
    base = c.y + (f.ascender + f.descender) * z / 2
    _write(tp, text, f, z, c.x - w / 2, base, rgb, opacity, morph=(c, pymupdf.Matrix(angle)))


def rgb_of(color) -> tuple[float, float, float]:
    """Tên màu (red…), "#rrggbb" hoặc bộ (r, g, b) 0–1 -> (r, g, b) 0–1."""
    if isinstance(color, (tuple, list)):
        return tuple(color)
    if isinstance(color, str) and color.startswith("#") and len(color) == 7:
        return tuple(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return COLORS.get(color, COLORS["red"])


def name_font(text: str) -> pymupdf.Font:
    if any(_is_cjk(c) for c in text):
        for name in _NAME_FONTS:
            if (FONT_DIR / name).is_file():
                return _font_file(name)
    return font_for(text, bold=True)


_INK: dict = {}


def _ink(font: pymupdf.Font, s: str):
    """Hộp mực thật của chuỗi s ở cỡ chữ 1, gốc tại đầu đường chân chữ, y hướng xuống: (x0, y0, x1, y1);
    None nếu không có mực. (Font.glyph_bbox chỉ cho hộp chung của cả font.)"""
    key = (font.name, s)
    if key not in _INK:
        import numpy as np
        z = 100.0
        doc = pymupdf.open()
        try:
            page = doc.new_page(width=font.text_length(s, fontsize=z) + 2 * z, height=3 * z)
            _write(page, s, font, z, z, 2 * z, (0, 0, 0))
            pix = page.get_pixmap(colorspace=pymupdf.csGRAY, alpha=False)
        finally:
            doc.close()
        a = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, -1)[:, :pix.w]
        ys, xs = np.nonzero(a < 160)
        _INK[key] = None if not len(xs) else (
            (xs.min() - z) / z, (ys.min() - 2 * z) / z, (xs.max() + 1 - z) / z, (ys.max() + 1 - 2 * z) / z)
    return _INK[key]


def _name_r(size: float) -> float:
    """Bán kính dấu tên (pt): cỡ = đường kính theo mm (認印 thường 10,5–12 mm)."""
    return (size if size > 0 else 12.0) * MM / 2


def _draw_name_stamp(tp, text: str, pos, size, rgb, opacity, margin, horizontal: bool = False):
    """Dấu tên (認印 / 三文判): vòng tròn, tên ở trong. Tên chữ Nhật từ 2 chữ viết dọc từ trên xuống, mỗi chữ cao bằng
    nhau và kéo ngang cho vừa lòng vòng tròn như con dấu khắc (vd クオン); từ 5 chữ hoặc có dấu cách (グエン クオン):
    hai cột, cột phải đọc trước. Chữ Latin hoặc horizontal: một dòng ngang. Mỗi chữ được đặt riêng (khoảng cách chữ
    theo font, không theo bảng độ rộng chữ của PDF – vài font TTC bị sai)."""
    R = _name_r(size)
    x, y = _anchor(pos, tp.rect.width, tp.rect.height, 2 * R, 2 * R, margin)
    c = pymupdf.Point(x + R, y + R)
    lw = max(R * 0.08, 0.6)
    sh = tp.new_shape()
    sh.draw_circle(c, R - lw / 2)
    sh.finish(color=rgb, width=lw, stroke_opacity=opacity)
    sh.commit()
    parts = text.split()
    s = "".join(parts)
    if not s:
        return
    ri = R - lw - R * 0.07                             # lòng dấu dành cho chữ
    f = name_font(s)
    if not horizontal and len(s) >= 2 and any(_is_cjk(ch) for ch in s):
        if len(parts) == 2 and len(s) >= 3:
            cols = parts                               # グエン クオン: hai cột theo dấu cách
        elif len(s) >= 5:
            m = (len(s) + 1) // 2
            cols = [s[:m], s[m:]]
        else:
            cols = [s]
        m = max(len(col) for col in cols)
        hc = 2 * ri * ({2: 0.84, 3: 0.9}.get(m, 0.92) if len(cols) == 1 else 0.86)   # bề cao cột chữ
        cell = hc / m
        gap = ri * 0.14
        for j, col in enumerate(cols):
            top = c.y - len(col) * cell / 2
            for k, ch in enumerate(col.translate(_VERT)):
                ink = _ink(f, ch)
                if ink is None:
                    continue
                iw, ih = ink[2] - ink[0], ink[3] - ink[1]
                z = cell * 0.92 / max(ih, 0.75)        # chữ cao ~ 92 % ô (chữ nhỏ ッ ャ… vẫn nhỏ)
                cy = top + (k + 0.5) * cell
                off = abs(cy - c.y) + ih * z / 2       # mép chữ xa tâm nhất
                half = math.sqrt(max(ri * ri - off * off, 0.0)) * 0.94
                if len(cols) == 1:
                    cx, avail = c.x, 2 * half
                else:                                  # cột phải (j = 0) rồi cột trái
                    lo, hi = gap / 2, max(half, gap)
                    cx = c.x + (lo + hi) / 2 * (1 if j == 0 else -1)
                    avail = hi - lo
                sx = min(max(avail / max(iw * z, 1e-6), 0.55), 1.6)
                _write(tp, ch, f, z, cx - (ink[0] + ink[2]) / 2 * z, cy - (ink[1] + ink[3]) / 2 * z, rgb, opacity,
                       morph=(pymupdf.Point(cx, cy), pymupdf.Matrix(sx, 0, 0, 1, 0, 0)))
        return
    # dòng ngang (tên Latin 2 từ, vd "Nguyen Cuong": hai dòng); từng chữ đặt theo độ rộng chữ của font
    lines = parts if len(parts) == 2 and not any(_is_cjk(ch) for ch in s) and len(s) > 6 else [" ".join(parts)]
    if horizontal and len(lines) == 1:
        lines = [s] if any(_is_cjk(ch) for ch in s) else lines
    rows = []
    for line in lines:
        adv, placed = 0.0, []
        for ch in line:
            ink = _ink(f, ch) if not ch.isspace() else None
            placed.append((ch, adv, ink))
            adv += f.text_length(ch, fontsize=1)
        boxes = [(a + k[0], k[1], a + k[2], k[3]) for _, a, k in placed if k]
        if boxes:
            rows.append((placed, (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes),
                                  max(b[3] for b in boxes))))
    if not rows:
        return
    n = len(rows)
    ih = max(k[3] - k[1] for _, k in rows)             # bề cao dòng (đơn vị em)
    lead = 0.3                                         # khoảng cách dòng / bề cao dòng
    if len(s) == 1:
        z = 1.3 * ri / max(rows[0][1][2] - rows[0][1][0], ih)   # một chữ (vd 印): vuông trong vòng tròn
    else:
        z0 = z = (0.9 if n == 1 else 0.62) * ri / ih
        for _ in range(4):                             # mỗi dòng vừa dây cung ở mép xa tâm của nó
            zs = [z0]
            for j, (_, k) in enumerate(rows):
                cy = (j - (n - 1) / 2) * ih * z * (1 + lead)
                off = abs(cy) + ih * z / 2
                chord = 2 * math.sqrt(max(ri * ri - off * off, 0.0)) * 0.92
                zs.append(z * chord / max((k[2] - k[0]) * z, 1e-6))
            z = min(zs)
    for j, (placed, k) in enumerate(rows):
        cy = c.y + (j - (n - 1) / 2) * ih * z * (1 + lead)
        x0 = c.x - (k[0] + k[2]) / 2 * z
        base = cy - (k[1] + k[3]) / 2 * z
        for ch, a, ink in placed:
            if ink:
                _write(tp, ch, f, z, x0 + a * z, base, rgb, opacity)


EXCEL_KIND = "excel"            # dấu vẽ trong Excel (excel_stamp): PDF một trang, vector; cỡ = bề rộng (mm)


@lru_cache(maxsize=16)
def _pdf_stamp_wh(data: bytes) -> tuple[float, float]:
    with pymupdf.open("pdf", data) as d:
        r = d[0].rect
    return r.width, r.height


def _pdf_stamp_box(data, size: float) -> tuple[float, float]:
    """Cỡ dấu Excel (pt): rộng = size mm (0 = cỡ thật như trong Excel), cao theo tỉ lệ."""
    if not data:
        return 20 * MM, 10 * MM
    w0, h0 = _pdf_stamp_wh(bytes(data))
    w = size * MM if size > 0 else w0
    return w, w * h0 / max(w0, 1e-6)


def _draw_pdf_stamp(tp, data, pos, size, margin):
    w, h = _pdf_stamp_box(data, size)
    x, y = _anchor(pos, tp.rect.width, tp.rect.height, w, h, margin)
    if not data:
        return
    with pymupdf.open("pdf", bytes(data)) as src:
        tp.show_pdf_page(pymupdf.Rect(x, y, x + w, y + h), src, 0, keep_proportion=False)


def stamp_box(kind: str, text: str, date: str, size: float, page_wh: tuple[float, float],
              data: bytes | None = None) -> tuple[float, float]:
    """Bề rộng, bề cao (pt) của con dấu – để đặt / kéo trên hình xem trước."""
    if kind == EXCEL_KIND:
        return _pdf_stamp_box(data, size)
    if kind in NAME_KINDS:
        return 2 * _name_r(size), 2 * _name_r(size)
    if kind == "date":
        return 2 * size * 2.6, 2 * size * 2.6
    if kind == "watermark":
        return _wm_layout(text or " ", size, *page_wh)[4:]
    return _box_layout([s for s in (text, date) if s] or [" "], size)[5:]


def draw_stamp(tp, kind: str, text: str, date: str, bottom: str, pos, size: float, color, opacity: float = 1.0,
               margin: float = 10 * MM, page_wh=None, data: bytes | None = None):
    """Vẽ một con dấu lên trang tp (theo chiều nhìn thấy). pos: mã góc hoặc tâm (x, y) theo pt. data: PDF của dấu
    Excel (giữ nguyên màu như trong Excel)."""
    rgb = rgb_of(color)
    if kind == EXCEL_KIND:
        _draw_pdf_stamp(tp, data, pos, size, margin)
    elif kind == "date":
        _draw_date_stamp(tp, text, date, bottom, pos, size, rgb, opacity, margin)
    elif kind in NAME_KINDS:
        _draw_name_stamp(tp, text, pos, size, rgb, opacity, margin, kind == "name_h")
    elif kind == "watermark":
        _draw_watermark(tp, text, size, rgb, opacity, None if isinstance(pos, str) else pos, page_wh)
    else:
        _draw_box(tp, [s for s in (text, date) if s], pos, size, rgb, opacity, margin)


def stamp_png(kind: str, text: str, date: str, bottom: str, size: float, color, opacity: float,
              page_wh: tuple[float, float], zoom: float, data: bytes | None = None) -> tuple[bytes, float, float]:
    """Riêng con dấu thành ảnh PNG nền trong suốt ở mức phóng zoom: (png, rộng pt, cao pt) – xem trước, kéo thả."""
    w, h = stamp_box(kind, text, date, size, page_wh, data)
    pad = max(min(size, 40) * 0.15, 2.0)
    tmp = pymupdf.open()
    try:
        tp = tmp.new_page(width=w + 2 * pad, height=h + 2 * pad)
        draw_stamp(tp, kind, text, date, bottom, (w / 2 + pad, h / 2 + pad), size, color, opacity, page_wh=page_wh,
                   data=data)
        pix = tp.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=True)
        return pix.tobytes("png"), w + 2 * pad, h + 2 * pad
    finally:
        tmp.close()


def stamp(src, out, *, kind: str = "box", text: str = "承認", date: str = "", bottom: str = "", pos: str = "tr",
          size: float = 14.0, color: str = "red", opacity: float = 1.0, pages=None, margin_mm: float = 10.0,
          at: tuple[float, float] | None = None, data: bytes | None = None, password: str | None = None) -> dict:
    """Đóng dấu lên các trang (pages: chỉ số từ 0, None = mọi trang).

    kind box = khung chữ (text, dòng dưới: date); date = dấu ngày tròn 日付印 (text / date / bottom);
    name = dấu tên tròn 認印 (text: tên – chữ Nhật viết dọc; size = đường kính mm), name_h = dấu tên chữ ngang;
    watermark = chữ chìm chéo giữa trang (size 0 = tự vừa trang, opacity nên 0.15–0.3);
    excel = dấu vẽ trong Excel (data: PDF một trang từ excel_stamp; size = bề rộng mm).
    Con dấu được lưu kèm thành ghi chú sửa lại được (mở cửa sổ Ghi chú là dời / sửa / xoá được).
    at = (fx, fy): tâm con dấu ở phân số bề rộng / bề cao trang nhìn thấy (đặt bằng cách kéo trên hình xem trước) –
    các trang khác khổ đặt cùng chỗ tương đối; at bỏ qua pos."""
    doc = open_pdf(src, password)
    try:
        targets = _targets(doc, pages)
        margin = margin_mm * MM

        centers = {}

        def draw(tp, k, _):
            W, H = tp.rect.width, tp.rect.height
            if at:
                c = (at[0] * W, at[1] * H)
            elif kind == "watermark":
                c = (W / 2, H / 2)
            else:
                sw, sh = stamp_box(kind, text, date, size, (W, H), data)
                x, y = _anchor(pos, W, H, sw, sh, margin)
                c = (x + sw / 2, y + sh / 2)
            centers[k] = c
            draw_stamp(tp, kind, text, date, bottom, c, size, color, opacity, margin, page_wh=(W, H), data=data)

        def tag(k, _):                                 # mở cửa sổ Ghi chú là sửa / dời / xoá được con dấu này
            r, g, b = rgb_of(color)
            return [dict(type="stamp", pts=[centers[k]], kind=kind, text=text, date=date, bottom=bottom,
                         size=float(size), color="#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255)),
                         opacity=float(opacity), width=1.0, **({"data": bytes(data)} if data else {}))]

        _overlay(doc, targets, draw, tags=tag)
    except Exception:
        doc.close()
        raise
    return {"out": Path(out), "pages": len(targets), "size": _save(doc, out)}


# ------------------------------------------------------------------ mật khẩu
def is_encrypted(path) -> bool:
    with pymupdf.open(path) as d:
        return bool(d.needs_pass or d.metadata.get("encryption"))


def protect(src, out, *, user_pw: str = "", owner_pw: str = "", allow_print: bool = True, allow_copy: bool = True,
            allow_edit: bool = True, password: str | None = None) -> dict:
    """Đặt mật khẩu AES-256. user_pw: mật khẩu mở file (trống: ai cũng mở được, chỉ bị giới hạn quyền);
    owner_pw: mật khẩu chủ để đổi quyền (trống: dùng user_pw)."""
    owner = owner_pw or user_pw
    if not owner:
        raise ValueError(tr("Chưa nhập mật khẩu."))
    perm = pymupdf.PDF_PERM_ACCESSIBILITY
    if allow_print:
        perm |= pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_PRINT_HQ
    if allow_copy:
        perm |= pymupdf.PDF_PERM_COPY
    if allow_edit:
        perm |= pymupdf.PDF_PERM_MODIFY | pymupdf.PDF_PERM_ANNOTATE | pymupdf.PDF_PERM_FORM | pymupdf.PDF_PERM_ASSEMBLE
    doc = open_pdf(src, password)
    return {"out": Path(out), "size": _save(doc, out, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw=owner,
                                            user_pw=user_pw, permissions=perm)}


def unprotect(src, out, *, password: str | None = None) -> dict:
    """Bỏ mật khẩu / giới hạn quyền (cần mật khẩu mở file nếu file có)."""
    if not is_encrypted(src):
        raise ValueError(tr("File không có mật khẩu."))
    doc = open_pdf(src, password)
    return {"out": Path(out), "size": _save(doc, out, encryption=pymupdf.PDF_ENCRYPT_NONE)}
