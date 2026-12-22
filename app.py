"""PDF -> DXF Converter: giao diện đồ hoạ (chạy không tham số) hoặc dòng lệnh."""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

APP_TITLE = "ZCAD"
APP_SUBTITLE = "PDF ⇄ JWW / DXF"                # dòng phụ cạnh tên
APP_VERSION = "2.3"
APP_AUTHOR = "Ngô Kiên Cường"
APP_EMAIL = "mac.fun789@gmail.com"
OUTPUT_JWW = "JWW (Jw_cad)"
AUTO_SCALE = "tự động"


REQUIRED = ("pymupdf", "ezdxf")
# thư viện tuỳ chọn – thiếu thì vẫn chạy: {module: các gói pip}
OPTIONAL = {
    "tkinterdnd2": ("tkinterdnd2",),                     # kéo thả file vào cửa sổ
    "sv_ttk": ("sv_ttk",),                               # giao diện Windows 11 sáng/tối
    "winrt.windows.media.ocr": ("winrt-runtime", "winrt-Windows.Media.Ocr", "winrt-Windows.Graphics.Imaging",
                                "winrt-Windows.Storage.Streams", "winrt-Windows.Globalization",
                                "winrt-Windows.Foundation", "winrt-Windows.Foundation.Collections"),  # OCR của Windows
}


def _missing(mods) -> list[str]:
    out = []
    for mod in mods:
        try:
            __import__(mod)
        except ImportError:
            out.append(mod)
    return out


def ensure_dependencies(upgrade: bool = False) -> None:
    """Tự cài (hoặc cập nhật lên bản mới nhất) PyMuPDF, ezdxf và các thư viện tuỳ chọn nếu cần."""
    missing = _missing(REQUIRED)
    if missing or upgrade or _missing(OPTIONAL):
        exe = Path(sys.executable)
        if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():
            exe = exe.with_name("python.exe")  # pip cần stdout, pythonw không có
        extra = [pkg for pkgs in OPTIONAL.values() for pkg in pkgs]
        cmd = [str(exe), "-m", "pip", "install", "--upgrade", "--quiet", *REQUIRED, *extra]
        try:
            subprocess.run(cmd, check=bool(missing), timeout=600 if missing else 120,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as exc:
            if missing:
                raise SystemExit(f"Không cài được thư viện cần thiết: {exc}")


# --------------------------------------------------------------------------- CLI

def run_cli(argv: list[str]) -> int:
    from converter import COMMON, DXF_VERSIONS, Options, parse_page_scales

    ap = argparse.ArgumentParser(description="Chuyển bản vẽ PDF (vector) sang JWW (Jw_cad) hoặc DXF.")
    ap.add_argument("inputs", nargs="+", help="File PDF/JWW hoặc thư mục chứa chúng (JWW luôn xuất ra DXF)")
    ap.add_argument("-o", "--out", help="Thư mục xuất (mặc định: cạnh file PDF)")
    ap.add_argument("-s", "--scale", type=float, default=0,
                    help="Tỉ lệ bản vẽ 1:N; mặc định 0 = tự nhận từ chữ \"S=1/200\" hoặc số đo kích thước")
    ap.add_argument("-p", "--pages", default="", help='Trang cần chuyển, ví dụ "1-3,5"')
    ap.add_argument("--no-text", action="store_true", help="Không xuất chữ")
    ap.add_argument("--no-fill", action="store_true", help="Không xuất vùng tô (HATCH)")
    ap.add_argument("--no-images", action="store_true",
                    help="Không xuất ảnh dán trong PDF (mặc định: ghi thành file BMP/PNG cạnh bản vẽ)")
    ap.add_argument("--keep-duplicates", action="store_true", help="Giữ đường trùng lặp")
    ap.add_argument("--explode", action="store_true", help="Tách polyline thành LINE riêng lẻ")
    ap.add_argument("--merge-pages", action="store_true", help="Gộp các trang vào một file DXF")
    ap.add_argument("--no-merge-dashes", action="store_true", help="Giữ nét đứt là từng gạch riêng")
    ap.add_argument("--no-calibrate", action="store_true", help="Không hiệu chỉnh độ dài theo số đo kích thước")
    ap.add_argument("--no-merge-text", action="store_true", help="Không gộp chữ bị cắt rời / chữ dọc")
    ap.add_argument("--font", default="msgothic.ttc", help="Font chữ cho TEXT")
    ap.add_argument("-f", "--format", default="jww", choices=["jww", "dxf"],
                    help="jww = file gốc Jw_cad (mặc định); dxf = DXF")
    ap.add_argument("--dxf-version", default=COMMON, choices=[v.split()[0] for v in DXF_VERSIONS],
                    help="R2000 = thông dụng nhất (mặc định; AutoCAD, BricsCAD… và cả Jw_cad đọc được); "
                         "R12 cho Jw_cad / CAD rất cũ; R2007+ là UTF-8 – Jw_cad đọc chữ Nhật bị lỗi")
    ap.add_argument("--pens", default="2,4,6",
                    help="JWW: 線色 cho nét đen theo độ dày, từ mảnh tới dày (mặc định 2,4,6)")
    ap.add_argument("--no-title-name", action="store_true",
                    help="Tên file từng trang chỉ là <tên>_p<số trang>, không thêm tên bản vẽ từ khung tên")
    ap.add_argument("--page-scale", default="",
                    help='Tỉ lệ riêng từng trang, ví dụ "1=40,2-6=30,7=5" (trang 1 là 1/40, trang 2–6 là 1/30…)')
    ap.add_argument("--no-ocr", action="store_true",
                    help="Không nhận lại chữ bằng OCR khi chữ trong PDF đã bị in thành nét")
    ap.add_argument("--length-factor", type=float, default=0.0,
                    help="Hệ số độ dài cho mọi trang khi PDF bị in thu nhỏ/phóng to mà không có số kích thước "
                         "để tự hiệu chỉnh, vd 1.4436 (bản A2 in vừa khổ A3)")
    ap.add_argument("--translate-pdf", metavar="LANG",
                    choices=["vi", "en", "id", "my", "tl", "th", "km", "lo", "ne", "hi", "bn", "si", "mn", "uz",
                             "zh-CN", "zh-TW", "ko", "pt", "es"],
                    help="Không chuyển đổi: ghi PDF đã dịch <tên>_<LANG>.pdf (ô vàng có bản dịch phủ lên chữ Nhật). "
                         "LANG: vi, en, id (Indonesia), my (Myanmar), tl (Philippines), th, km, lo, ne, hi, bn, si, "
                         "mn, uz, zh-CN, zh-TW, ko, pt, es")
    ap.add_argument("--merge-jww", metavar="OUT.jww",
                    help="Không chuyển đổi: gộp các file JWW đầu vào (theo thứ tự) thành một file – mỗi bản vẽ một ô, "
                         "giữ tỉ lệ, nhóm layer, layer")
    ap.add_argument("--merge-pdf", metavar="OUT.pdf",
                    help="Không chuyển đổi: gộp các file PDF / ảnh đầu vào (theo thứ tự; thư mục: mọi PDF theo tên) "
                         "thành một file PDF, mỗi file một mục lục (bookmark)")
    ap.add_argument("--compress-pdf", metavar="LEVEL", choices=["light", "medium", "strong"],
                    help="Không chuyển đổi: giảm dung lượng PDF (nén lại ảnh scan / ảnh chụp; nét vector, chữ giữ "
                         "nguyên) -> <tên>_nen.pdf. LEVEL: light (200 dpi), medium (150 dpi), strong (100 dpi)")
    ap.add_argument("--split-pdf", metavar="MODE",
                    help='Không chuyển đổi: tách PDF vào thư mục <tên>_tach. MODE: each (mỗi trang một file), '
                         'every:N (mỗi N trang), toc (theo mục lục cấp 1) hoặc khoảng trang "1-3,4-10,11-"')
    ap.add_argument("--number-pages", metavar="FMT", nargs="?", const="{n} / {N}",
                    help='Không chuyển đổi: đánh số trang (giữa, dưới trang) -> <tên>_sotrang.pdf. FMT mặc định '
                         '"{n} / {N}" ({n} = số trang, {N} = số cuối); -p: chỉ đánh các trang này')
    ap.add_argument("--stamp-pdf", metavar="TEXT",
                    help="Không chuyển đổi: đóng dấu TEXT lên trang -> <tên>_dau.pdf (kiểu: --stamp-kind); TEXT là "
                         "tên một dấu đã lưu (PDF ▸ Đóng dấu ▸ Lưu dấu) thì dùng đúng dấu đó; -p: chỉ các trang này")
    ap.add_argument("--stamp-kind", default="date", choices=["date", "box", "name", "name_h", "watermark"],
                    help="Kiểu dấu cho --stamp-pdf: date = dấu ngày tròn 日付印 (ngày hôm nay, góc trên phải), "
                         "box = khung chữ có ngày, name = dấu tên tròn 認印 (chữ Nhật viết dọc, Ø 12 mm), "
                         "name_h = dấu tên chữ ngang, watermark = chữ chìm chéo trang")
    ap.add_argument("--pdf-to-image", metavar="FMT", choices=["png", "jpg", "tif"],
                    help="Không chuyển đổi: mỗi trang PDF -> một ảnh (png, jpg, tif) trong thư mục <tên>_anh (hoặc -o); "
                         "độ phân giải: --dpi; -p: chỉ các trang này")
    ap.add_argument("--dpi", type=int, default=200, help="Độ phân giải cho --pdf-to-image (mặc định 200)")
    ap.add_argument("--gray", action="store_true", help="--pdf-to-image: ảnh xám (đen trắng)")
    ap.add_argument("--tables-xlsx", action="store_true",
                    help="Không chuyển đổi: các bảng kẻ ô trong PDF (部材リスト…) -> <tên>_bang.xlsx (mỗi trang có bảng "
                         "một sheet, ô gộp giữ nguyên); -p: chỉ các trang này")
    ap.add_argument("--find", metavar="TEXT",
                    help="Không chuyển đổi: tìm chữ trong các file PDF / JWW / DXF (không phân biệt toàn cỡ / nửa cỡ, "
                         "hoa / thường, dấu cách), in ra file, trang và dòng chữ của từng chỗ cùng tổng số")
    ap.add_argument("--print-pdf", metavar="MODE", choices=["file", "sheet", "merge"],
                    help="Không chuyển đổi: in các file JWW đầu vào ra PDF, tự khớp bản vẽ vào trang (tự nhận khung bản "
                         "vẽ 図枠 – mỗi khung một trang, đúng khổ, đúng tỉ lệ như in từ Jw_cad). MODE: file (mỗi file "
                         "JWW một PDF), sheet (mỗi bản vẽ một PDF), merge (gộp tất cả thành một PDF có mục lục). "
                         "-o: thư mục ra (merge: tên file .pdf); mặc định thư mục PDF cạnh file JWW đầu tiên")
    ap.add_argument("--print-area", default="auto", choices=["auto", "frame", "paper", "all"],
                    help="--print-pdf: vùng in – auto (khung bản vẽ / tờ giấy, mặc định), frame (từng khung bản vẽ), "
                         "paper (tờ giấy của file như Jw_cad), all (cả bản vẽ trên một trang)")
    ap.add_argument("--paper", default="file", choices=["file", "A0", "A1", "A2", "A3", "A4"],
                    help="--print-pdf: khổ giấy PDF – file (theo khổ của file JWW, mặc định) hoặc A0–A4 "
                         "(thu / phóng theo tỉ lệ khổ giấy: A1 → A3 = 50 %%)")
    ap.add_argument("--fit", action="store_true", help="--print-pdf: phóng vừa khít trang (bỏ tỉ lệ khổ chuẩn)")
    ap.add_argument("--color", action="store_true", help="--print-pdf: in màu (mặc định đen trắng như Jw_cad)")
    ap.add_argument("--jwf", metavar="FILE.JWF|builtin|file", default="builtin",
                    help="--print-pdf: bút in (màu, độ dày nét in, điểm thực) – builtin: CHECK(白赤4）.JWF tích hợp sẵn "
                         "trong phần mềm (mặc định); file: theo bảng bút in lưu trong từng file JWW; hoặc đường dẫn "
                         "một file môi trường Jw_cad *.JWF")
    ap.add_argument("--embed-images", action="store_true",
                    help="Không chuyển đổi: gói các ảnh mà file JWW đầu vào đang trỏ ra ngoài (^@BM…) vào chính file đó "
                         "(như 画像同梱 của Jw_cad) – mở ở máy khác không cần file ảnh. Ghi đè file JWW; thư mục: mọi JWW")
    args = ap.parse_args(argv)
    if args.embed_images:
        return embed_images_cli(args.inputs)
    if args.print_pdf:
        return print_pdf_cli(args)
    if args.merge_jww:
        return merge_jww_cli(args.inputs, args.merge_jww)
    if args.merge_pdf:
        return merge_pdf_cli(args.inputs, args.merge_pdf)
    if args.find:
        return find_cli(args.inputs, args.find)
    if args.compress_pdf or args.split_pdf or args.number_pages or args.stamp_pdf or args.pdf_to_image             or args.tables_xlsx:
        return pdf_tool_cli(args)
    if args.translate_pdf:
        return translate_pdfs(collect_pdfs(args.inputs), args.out, args.translate_pdf, args.pages, not args.no_ocr)
    page_scales = {p: (n, None) for p, n in parse_page_scales(args.page_scale).items()}

    opts = Options(scale=args.scale, pages=args.pages, text=not args.no_text,
                   fills=not args.no_fill, images=not args.no_images, dedupe=not args.keep_duplicates,
                   explode_lines=args.explode, merge_pages=args.merge_pages,
                   font=args.font, dxf_version=args.dxf_version, output=args.format,
                   merge_dashes=not args.no_merge_dashes, calibrate=not args.no_calibrate,
                   merge_text=not args.no_merge_text, jw_pens=args.pens, page_scales=page_scales,
                   title_names=not args.no_title_name, length_factor=args.length_factor, ocr=not args.no_ocr)
    files = collect_pdfs(args.inputs)
    if not files:
        print("Không tìm thấy file PDF/JWW nào.")
        return 1
    errors = 0
    for f in files:
        try:
            for r in convert_file(f, args.out, opts):
                print(f"OK  {r['file']}  {format_stats(r['stats'])}")
                for w in r["warnings"]:
                    print(f"    ! {w}")
        except Exception as exc:
            errors += 1
            print(f"LỖI {f}: {exc}")
    return 1 if errors else 0


def merge_jww_cli(inputs, out) -> int:
    """--merge-jww: gộp các file JWW (theo thứ tự trên dòng lệnh; thư mục: theo tên file)."""
    import jww_merge
    files = jww_files(inputs)
    try:
        r = jww_merge.merge_jww(files, out)
    except Exception as exc:
        print(f"LỖI {exc}")
        return 1
    print(f"OK  {r['out']}  {r['files']} file, khổ {r['paper']}, {r['cols']}×{r['rows']} ô, {r['entities']} hình")
    for name, g, new, s in r["moved"]:
        print(f"    {name}: nhóm layer {g:X} -> {new:X} (tỉ lệ 1/{s:g})")
    for w in r["warnings"]:
        print(f"    ! {w}")
    return 0


def print_pdf_cli(args) -> int:
    """--print-pdf: in các file JWW ra PDF (mỗi file / mỗi bản vẽ một PDF, hoặc gộp)."""
    import jww_print
    from pdf_merge import file_size
    files = jww_files(args.inputs)
    if not files:
        print("Không tìm thấy file JWW nào.")
        return 1
    mode = args.print_pdf
    out = Path(args.out) if args.out else files[0].parent / "PDF"
    if mode == "merge" and out.suffix.lower() != ".pdf":
        out = out / f"{files[0].stem}_gop{len(files)}.pdf"
    setup = None
    if args.jwf and args.jwf.lower() != "file":
        try:
            setup = jww_print.setup_of(args.jwf)
        except (OSError, ValueError) as exc:
            print(f"LỖI {args.jwf}: {exc}")
            return 1
        print(f"    Bút in theo {setup.path.name}{' (tích hợp sẵn)' if setup.builtin else ''}: "
              f"nét in {setup.describe()}")
    r = jww_print.print_jww(files, out, mode, area=args.print_area, paper=args.paper, fit=args.fit,
                            mono=not args.color, jwf=setup)
    for name, n, kind, outside, sheets in r["report"]:
        sizes = ", ".join(sorted({f"{pn} {s * 100:.0f}%" for _, pn, s in sheets}))
        print(f"    {name}: {n} bản vẽ ({jww_print.KIND_TEXT[kind]}) -> {sizes}"
              + (f"; {outside} hình ngoài vùng in" if outside else ""))
    for f in r["outs"]:
        print(f"OK  {f}")
    for name, why in r["skipped"]:
        print(f"LỖI {name}: {why}")
    print(f"Tổng: {r['files']} file JWW -> {len(r['outs'])} file PDF, {r['pages']} trang, {file_size(r['size'])}")
    return 1 if r["skipped"] or not r["outs"] else 0


def merge_pdf_cli(inputs, out) -> int:
    """--merge-pdf: gộp PDF / ảnh (theo thứ tự trên dòng lệnh; thư mục: mọi PDF trong đó, theo tên)."""
    import pdf_merge
    files = []
    for p in map(Path, inputs):
        files += (sorted(p.glob("*.pdf"), key=lambda f: f.name.lower()) if p.is_dir() else
                  [p] if p.suffix.lower() in pdf_merge.MERGE_EXT else [])
    try:
        r = pdf_merge.merge_pdfs([(f, None) for f in files], out)
    except Exception as exc:
        print(f"LỖI {exc}")
        return 1
    print(f"OK  {r['out']}  {r['files']} file, {r['pages']} trang, {pdf_merge.file_size(r['size'])}")
    for name, why in r["skipped"]:
        print(f"    ! bỏ qua {name}: {why}")
    for w in r["warnings"]:
        print(f"    ! {w}")
    return 1 if r["skipped"] else 0


def pdf_tool_cli(args) -> int:
    """--compress-pdf / --split-pdf / --number-pages / --stamp-pdf / --pdf-to-image / --tables-xlsx cho các file PDF
    đầu vào (thư mục: mọi PDF).
    File ra ghi cạnh file gốc (hoặc vào -o); file gốc không bị sửa."""
    import pdf_edit
    from pdf_merge import file_size
    files = [f for f in collect_pdfs(args.inputs) if f.suffix.lower() == ".pdf"]
    if not files:
        print("Không tìm thấy file PDF nào.")
        return 1
    errors = 0
    for f in files:
        dest = Path(args.out) if args.out else f.parent
        try:
            pages = None
            if args.pages:
                with pdf_edit.open_pdf(f) as d:
                    pages = sorted({i for g in pdf_edit.parse_ranges(args.pages, d.page_count) for i in g})
            if args.compress_pdf:
                r = pdf_edit.compress(f, dest / f"{f.stem}_nen.pdf", args.compress_pdf)
                if r["kept"]:
                    print(f"OK  {r['out']}  không giảm thêm được ({file_size(r['before'])}) – giữ nguyên")
                else:
                    print(f"OK  {r['out']}  {file_size(r['before'])} -> {file_size(r['after'])} "
                          f"({round(100 * r['after'] / r['before'])}%)")
                for i in r["restored"]:
                    print(f"    ! trang {i}: ghi lại ảnh làm khác nội dung – giữ nguyên trang gốc")
            elif args.split_pdf:
                mode, kw = args.split_pdf.strip(), {}
                if mode.lower() in ("each", "toc"):
                    mode = mode.lower()
                elif mode.lower().startswith("every:"):
                    mode, kw = "every", {"n": int(mode.split(":", 1)[1])}
                else:
                    mode, kw = "ranges", {"ranges": mode}
                folder = dest / f"{f.stem}_tach"
                outs = pdf_edit.split(f, folder, mode, **kw)
                print(f"OK  {folder}  {len(outs)} file")
            elif args.pdf_to_image:
                folder = Path(args.out) if args.out else f.parent / f"{f.stem}_anh"
                r = pdf_edit.to_images(f, folder, fmt=args.pdf_to_image, dpi=args.dpi, pages=pages, gray=args.gray)
                print(f"OK  {folder}  {len(r['files'])} ảnh {args.pdf_to_image.upper()} {args.dpi} dpi")
                for i, real in r["reduced"]:
                    print(f"    ! trang {i} quá lớn: xuất ở {real} dpi")
            elif args.tables_xlsx:
                import pdf_tables
                out = dest / f"{f.stem}_bang.xlsx"
                r = pdf_tables.tables_to_xlsx(f, out, pages=pages)
                if r["tables"]:
                    print(f"OK  {out}  {r['tables']} bảng ({r['sheets']} trang có bảng)")
                else:
                    errors += 1
                    print(f"LỖI {f}: không tìm thấy bảng kẻ ô nào trong {r['pages']} trang")
            elif args.number_pages:
                r = pdf_edit.number_pages(f, dest / f"{f.stem}_sotrang.pdf", fmt=args.number_pages, pages=pages)
                print(f"OK  {r['out']}  đánh số {r['pages']} trang")
            else:
                import stamp_lib
                saved = stamp_lib.get(args.stamp_pdf)
                if saved is not None:
                    kw = {k: saved.get(k) for k in ("kind", "text", "date", "bottom", "size", "color", "opacity",
                                                    "data")}
                else:
                    k = args.stamp_kind
                    kw = dict(kind=k, text=args.stamp_pdf, date=pdf_edit.today() if k in ("date", "box") else "",
                              size=0 if k == "watermark" else 12 if k in pdf_edit.NAME_KINDS else 14,
                              opacity=0.2 if k == "watermark" else 1.0)
                r = pdf_edit.stamp(f, dest / f"{f.stem}_dau.pdf", pages=pages, **kw)
                print(f"OK  {r['out']}  đóng dấu {r['pages']} trang"
                      + (f" (dấu đã lưu “{saved['name']}”)" if saved is not None else ""))
        except Exception as exc:
            errors += 1
            print(f"LỖI {f}: {exc}")
    return 1 if errors else 0


def find_cli(inputs, text: str) -> int:
    """--find: in từng chỗ tìm thấy (file, trang, dòng chữ) và tổng số; trả về 0 nếu có, 1 nếu không thấy."""
    import pdf_search
    q = pdf_search.normalize(text)
    files = [f for f in collect_pdfs(inputs) if f.suffix.lower() in pdf_search.SUPPORTED]
    if not q or not files:
        print("Không có chữ để tìm hoặc không có file PDF / JWW / DXF nào.")
        return 1
    total, notext, pages = 0, 0, set()
    for f in files:
        try:
            if f.suffix.lower() == ".pdf":
                for pno, hits in pdf_search.search_pdf(f, q):
                    if hits is None:
                        notext += 1
                    for _, line in hits or []:
                        print(f"{f.name}	p{pno + 1}	{line}")
                        total += 1
                        pages.add((f, pno))
            else:
                for line in pdf_search.search_cad(f, q):
                    print(f"{f.name}	-	{line}")
                    total += 1
                    pages.add((f, 0))
        except Exception as exc:
            print(f"LỖI {f}: {exc}")
    print(f"Tổng: {total} chỗ, {len(pages)} trang, {len({f for f, _ in pages})} file"
          + (f"; {notext} trang không có lớp chữ (chữ đã thành nét / ảnh scan) – không tìm được" if notext else ""))
    return 0 if total else 1


def jww_files(inputs) -> list[Path]:
    """Các file JWW trong danh sách đầu vào (thư mục: mọi file .jww trong đó, theo tên)."""
    files = []
    for p in map(Path, inputs):
        files += sorted(p.glob("*.jww")) if p.is_dir() else [p] if p.suffix.lower() == ".jww" else []
    return files


def embed_images_cli(inputs) -> int:
    """--embed-images: gói ảnh vào các file JWW (ghi đè)."""
    import jww
    from jww_merge import embed_report
    files = jww_files(inputs)
    if not files:
        print("Không tìm thấy file JWW nào.")
        return 1
    bad = 0
    for f in files:
        try:
            line, kind = embed_report(f, jww.embed_images(f))
        except Exception as exc:
            line, kind = f"{f.name}: {exc}", "err"
        bad += kind == "err"
        print(("OK  " if kind in ("ok", "skip") else "!   ") + line)
    return 1 if bad else 0


def translate_pdfs(files: list[Path], out_dir, lang: str, pages: str = "", use_ocr: bool = True) -> int:
    """--translate-pdf: ghi <tên>_<lang>.pdf cho mỗi file PDF (bỏ qua JWW / DXF)."""
    import pymupdf

    import translate
    from converter import parse_pages
    files = [f for f in files if f.suffix.lower() == ".pdf"]
    if not files:
        print("Không tìm thấy file PDF nào.")
        return 1
    errors = 0
    for f in files:
        out = Path(out_dir or f.parent) / f"{f.stem}_{lang}.pdf"
        try:
            with pymupdf.open(f) as d:
                n = len(d)
            pnos = parse_pages(pages, n) if pages else list(range(n))
            out.parent.mkdir(parents=True, exist_ok=True)
            r = translate.translated_pdf(f, pnos, out, lang, use_ocr)
            print(f"OK  {out}  {r['lines']} dòng chữ, {r['pages']} trang")
            for line in translate.summary(r["result"], translate.lang_name(lang)):
                print(f"    ! {line}")
            for pg, msg in r["failed"]:
                print(f"    ! trang {pg} lỗi, giữ nguyên bản gốc: {msg}")
        except Exception as exc:
            errors += 1
            print(f"LỖI {f}: {exc}")
    return 1 if errors else 0


INPUT_TYPES = (".pdf", ".jww", ".dxf")


def _is_output(x: Path) -> bool:
    """File JWW/DXF là kết quả đã chuyển từ PDF bên cạnh: <tên>.jww hoặc <tên>_p<số>[_tên bản vẽ].jww."""
    if x.with_suffix(".pdf").exists():
        return True
    m = re.match(r"(.+)_p\d+(?:_.*)?$", x.stem)
    return bool(m) and (x.parent / f"{m.group(1)}.pdf").exists()


def collect_pdfs(paths) -> list[Path]:
    """File PDF/JWW/DXF từ danh sách đường dẫn. Trong thư mục, bỏ JWW/DXF nằm cạnh PDF cùng tên (là kết quả đã chuyển)."""
    files: list[Path] = []
    for p in map(Path, paths):
        if p.is_dir():
            for x in sorted(p.rglob("*")):
                suf = x.suffix.lower()
                if suf == ".pdf" or (suf in (".jww", ".dxf") and not _is_output(x)):
                    files.append(x)
        elif p.suffix.lower() in INPUT_TYPES and p.is_file():
            files.append(p)
    return list(dict.fromkeys(files))


def convert_file(f: Path, out_dir, opts, progress=None) -> list[dict]:
    """PDF -> JWW/DXF; JWW -> DXF (chọn "JWW" thì file JWW được xuất ra DXF R2000); DXF -> JWW."""
    from dataclasses import replace

    from converter import convert_pdf
    if f.suffix.lower() == ".dxf":
        from dxf_to_jww import convert_dxf
        return convert_dxf(f, out_dir, opts, progress)
    if f.suffix.lower() == ".jww":
        from jww_import import convert_jww
        if opts.output == "jww":                 # ô "Xuất ra" là JWW: file JWW ra DXF thông dụng nhất
            from converter import COMMON
            opts = replace(opts, dxf_version=COMMON)
        return convert_jww(f, out_dir, opts, progress)
    return convert_pdf(f, out_dir, opts, progress)


def format_stats(s: dict) -> str:
    from i18n import t
    names = {"hatch": "VÙNG TÔ", "image": "ẢNH", "block": "KHỐI", "dashed": "NÉT ĐỨT",
             "text_merged": "CHỮ ĐÃ GỘP", "vertical": "CHỮ DỌC",
             "dims": "KÍCH THƯỚC", "grid": "BÓNG TRỤC",
             "glyph": "HÌNH NÉT CHỮ ĐÃ BỎ", "ocr": "CHỮ OCR", "ocr_glyph": "NÉT CHỮ ẨN (OCR)"}
    return ", ".join(f"{t(names.get(k, k.upper()))}: {v}" for k, v in s.items() if v)


# --------------------------------------------------------------------------- GUI

def run_gui() -> None:
    import bugreport
    bugreport.context["version"] = APP_VERSION
    try:
        import gui
        gui.run(sys.argv[1:])     # file/thư mục kéo thả vào app.py hoặc file .bat
    except Exception:             # không mở được giao diện: ghi lại, hỏi gửi báo lỗi
        bugreport.unexpected(*sys.exc_info(), where="khởi động")
        bugreport.startup_crash(sys.exc_info()[1])
        sys.exit(1)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    upgrade = "--update" in sys.argv
    argv = [a for a in sys.argv[1:] if a != "--update"]
    if not getattr(sys, "frozen", False):        # bản EXE (PyInstaller) đã kèm sẵn thư viện, không có pip
        ensure_dependencies(upgrade)
    if argv and (argv[0] == "--cli" or argv[0].startswith("-") and argv[0] not in ("--gui",)):
        # ghi ra file/pipe: UTF-8 (bảng mã cp932 của Windows tiếng Nhật không có chữ Việt);
        # cửa sổ lệnh thật thì Python tự hiển thị Unicode
        # NUL (> nul) cũng là "tty" nhưng mang bảng mã cp932: không bao giờ để việc in chữ làm hỏng (bản EXE
        # dạng cửa sổ sẽ hiện hộp thoại lỗi và treo)
        for stream in (sys.stdout, sys.stderr):
            if stream is not None:
                if stream.isatty():
                    stream.reconfigure(errors="replace")
                else:
                    stream.reconfigure(encoding="utf-8", errors="replace")
        sys.exit(run_cli([a for a in argv if a != "--cli"]))
    sys.argv = [sys.argv[0]] + [a for a in argv if a != "--gui"]
    run_gui()
