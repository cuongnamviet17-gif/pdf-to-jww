"""Giao diện: danh sách file, duyệt trang PDF (ảnh thu nhỏ + chọn trang), xem trước PDF/kết quả/so sánh, chuyển đổi.

Chữ hiển thị qua t() (i18n): tiếng Việt hoặc tiếng Nhật, đổi ngay bằng nút 🌐 – giao diện được dựng lại tại chỗ.
"""
from __future__ import annotations

import base64
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import webbrowser
from dataclasses import replace
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

import pymupdf

import i18n
import jww_view
from jw_embed import JwEmbed
import ocr
import refine
import translate
import updater
from app import APP_AUTHOR, APP_EMAIL, APP_SUBTITLE, APP_TITLE, APP_VERSION, AUTO_SCALE, OUTPUT_JWW, collect_pdfs, convert_file, format_stats
from converter import COMMON, DXF_VERSIONS, JWCAD, Options, parse_page_scales
from i18n import t
from icon import ICO, PNG as ICON_PNG, ensure_icon
from jww_export import load_template
from pdfview import PdfView, align_pages
import bugreport

try:                                   # giao diện Windows 11 sáng/tối (thư viện tuỳ chọn)
    import sv_ttk
except Exception:
    sv_ttk = None

HERE = Path(__file__).resolve().parent
THUMB_W = 130
LEFT_W = 340          # bề rộng cột trái (px) – phần còn lại dành cho bản vẽ
# (mã, nhãn) – nhãn tiếng Việt là khoá dịch; mã lưu trong thiết lập, không đổi theo ngôn ngữ
MEASURE_MODES = (("dist", "Khoảng cách", "Đo khoảng cách"), ("area", "Diện tích", "Đo diện tích"),
                 ("angle", "Góc", "Đo góc"))
LAYER_MODES = (("kind", "theo loại nét"), ("color", "theo màu"))
VIEWS = (("pdf", "PDF"), ("result", "Kết quả"), ("overlay", "Chồng hình"), ("compare", "So sánh bản cũ"))
AUTO_WORDS = {"", "auto", "tu dong", AUTO_SCALE, "自動"}
SETTINGS = Path(os.environ.get("APPDATA") or Path.home()) / "PDF2JWW" / "settings.json"   # thiết lập lần trước
FONT = "Segoe UI"
# màu cho các widget tk thường (canvas, ô nhật ký…) – ttk theo theme
LIGHT = dict(canvas="#e3e5e8", field="#ffffff", text="#1b1b1b", muted="#666666", accent="#005fb8",
             border="#d4d4d4", ok="#107c10", warn="#9d5d00", err="#c42b1c")
DARK = dict(canvas="#161616", field="#272727", text="#e6e6e6", muted="#a0a0a0", accent="#4cc2ff",
            border="#3c3c3c", ok="#6ccb5f", warn="#fce100", err="#ff99a4")
SHORTCUTS = (
    ("Ctrl+O", "Thêm file"), ("Ctrl+Shift+O", "Thêm thư mục"), ("Ctrl+Enter", "Chuyển các trang đã chọn"),
    ("Ctrl+E", "Sửa trang PDF (sắp xếp, xoay, xoá, chèn)"), ("Ctrl+M", "Gộp file PDF thành 1"),
    ("Ctrl+G", "Ghi chú, ký hiệu, tô màu lên trang PDF"),
    ("Ctrl+P", "In JWW ra PDF hàng loạt (tự khớp bản vẽ)"),
    ("Ctrl+F", "Tìm chữ trong bản vẽ"), ("F3 / Shift+F3", "Chỗ tìm thấy sau / trước"),
    ("Page Up / Page Down", "Trang trước / trang sau"), ("F", "Vừa trang"), ("+ / −", "Phóng to / thu nhỏ"),
    ("Lăn chuột", "Phóng to / thu nhỏ quanh con trỏ"), ("Kéo chuột", "Di chuyển (khi đo: chuột phải/giữa)"),
    ("M", "Bật/tắt đo"), ("1 2 3 4", "Xem PDF / Kết quả / Chồng hình / So sánh"),
    ("F11", "Mở rộng khung bản vẽ (ẩn hai cột trái)"),
    ("Enter / nhấp đúp", "Khép vùng khi đo diện tích"), ("Backspace", "Bỏ điểm đo vừa bấm"),
    ("Esc", "Huỷ phép đo đang dở"), ("F1", "Bảng phím tắt này"),
)


def _png_image(png: bytes) -> tk.PhotoImage:
    return tk.PhotoImage(data=base64.b64encode(png))


_showerror = messagebox.showerror


def _showerror_logged(title=None, message=None, **kw):
    """messagebox.showerror: lỗi xảy ra trong khối except thì ghi kèm traceback vào nhật ký lỗi (để gửi báo lỗi)."""
    exc = sys.exc_info()[1]
    if exc is not None:
        bugreport.note(exc, str(message or "")[:160])
    return _showerror(title, message, **kw)


messagebox.showerror = _showerror_logged


def _size(n: int) -> str:
    return f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{max(1, round(n / 1e3))} KB"


def _windows_setup():
    """Windows: chữ nét trên màn hình độ phân giải cao; thanh tác vụ hiện icon của ứng dụng (không phải của Python)."""
    if sys.platform != "win32":
        return
    import ctypes
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PDF2JWW.Converter")
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def _dark_title_bar(root: tk.Tk, dark: bool):
    """Thanh tiêu đề tối/sáng theo giao diện (Windows 10 20H1+)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        val = ctypes.c_int(1 if dark else 0)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass


def _flash(root: tk.Tk):
    """Nhấp nháy nút trên thanh tác vụ cho tới khi người dùng quay lại cửa sổ (Windows)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        class FLASHWINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("hwnd", ctypes.c_void_p), ("dwFlags", ctypes.c_uint),
                        ("uCount", ctypes.c_uint), ("dwTimeout", ctypes.c_uint)]
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, 3 | 12, 0, 0)   # FLASHW_ALL | FLASHW_TIMERNOFG
        ctypes.windll.user32.FlashWindowEx(ctypes.byref(info))
    except Exception:
        pass


class _Cancelled(Exception):
    pass


def create_shortcut(folder: Path | None = None) -> Path:
    """Tạo lối tắt "ZCAD.lnk" (mang icon của ứng dụng) trong `folder`; None = màn hình Desktop."""
    exe = Path(sys.executable)
    if getattr(sys, "frozen", False):            # bản EXE: lối tắt trỏ thẳng vào file EXE (icon nằm sẵn trong đó)
        if exe.with_name(updater.EXE_NAME).exists():     # chạy từ file tên cũ: lối tắt trỏ vào ZCAD.exe
            exe = exe.with_name(updater.EXE_NAME)
        target, args, workdir, icon = exe, "", exe.parent, exe
    else:
        target = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe
        args, workdir, icon = f"\"{HERE / 'app.py'}\" --update", HERE, ICO

    def q(p) -> str:
        return str(p).replace("'", "''")
    where = f"'{q(folder)}'" if folder else "[Environment]::GetFolderPath('Desktop')"
    ps = (f"$d={where}; $p=Join-Path $d '{q(APP_TITLE)}.lnk'; "
          f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut($p); "
          f"$s.TargetPath='{q(target)}'; $s.Arguments='{q(args)}'; "
          f"$s.WorkingDirectory='{q(workdir)}'; $s.IconLocation='{q(icon)},0'; "
          f"$s.Description='{q(APP_TITLE)}'; $s.Save(); Write-Output $p")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=60,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True)
    return Path(out.stdout.strip().splitlines()[-1])


def render_result(path: Path, pno: int, opts: Options) -> tuple[bytes, str]:
    """Chuyển thử một trang sang DXF (thư mục tạm) rồi vẽ lại thành một trang PDF đúng khung trang gốc,
    để xem/phóng/đo và chồng lên trang gốc."""
    import ezdxf
    from ezdxf.addons.drawing import Frontend, RenderContext, layout
    from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration, LinePolicy
    from ezdxf.addons.drawing.pymupdf import PyMuPdfBackend
    from ezdxf.math import BoundingBox2d

    with tempfile.TemporaryDirectory() as tmp:
        o = replace(opts, pages=str(pno + 1), output="dxf", dxf_version="R2010", merge_pages=False)
        r = convert_file(path, tmp, o)[0]
        doc = ezdxf.readfile(r["file"])
    with pymupdf.open(path) as d:
        rect = d[pno].rect
    backend = PyMuPdfBackend()
    cfg = Configuration(line_policy=LinePolicy.ACCURATE, background_policy=BackgroundPolicy.WHITE,
                        color_policy=ColorPolicy.BLACK, lineweight_scaling=1.0)
    Frontend(RenderContext(doc), backend, config=cfg).draw_layout(doc.modelspace(), finalize=True)
    x0, y0, x1, y1 = r["frame"]
    page = layout.Page(rect.width * 25.4 / 72, rect.height * 25.4 / 72, layout.Units.mm)
    pdf = backend.get_pdf_bytes(page, settings=layout.Settings(fit_page=True),
                                render_box=BoundingBox2d([(x0, y0), (x1, y1)]))
    return pdf, format_stats(r["stats"])


def dxf_label(v: str) -> str:
    """Nhãn trong ô "Xuất ra": R2000 ghi rõ là thông dụng nhất; R2007+ là UTF-8 (Jw_cad đọc chữ Nhật bị lỗi)."""
    code = v.split()[0]
    if code == COMMON:
        return f"DXF {COMMON} – {t('thông dụng nhất')}"
    if v == JWCAD:
        return f"DXF {JWCAD}"
    return f"DXF {code}" + (" (UTF-8)" if code >= "R2007" else "")


def dxf_code(label: str) -> str:
    """"DXF R2000 – …" -> "R2000"."""
    return label.removeprefix("DXF ").split()[0]


def output_label(value: str) -> str:
    """Giá trị đã lưu (JWW, mã hoặc nhãn DXF ở ngôn ngữ nào cũng được) -> nhãn hiện tại."""
    if not value.startswith("DXF"):
        return OUTPUT_JWW
    code = dxf_code(value)
    return next((dxf_label(v) for v in DXF_VERSIONS if v.split()[0] == code), dxf_label(COMMON))


def _read_settings() -> dict:
    try:
        data = json.loads(SETTINGS.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


class App:
    def __init__(self, root: tk.Tk, initial: list[str]):
        self.root = root
        self.files: list[Path] = []
        self.pages: dict[Path, list[tk.BooleanVar]] = {}     # chọn trang cho từng PDF
        self.page_count: dict[Path, int] = {}
        self.page_titles: dict[Path, list[str]] = {}          # tên bản vẽ đọc từ khung tên, từng trang
        self.page_scales: dict[Path, dict[int, tuple]] = {}  # tỉ lệ đặt riêng: {trang: (N, hiệu chỉnh | None)}
        self.factors: dict[Path, float] = {}                 # hệ số in cho mọi trang của file (PDF in thu nhỏ)
        self.events: queue.Queue = queue.Queue()
        self.thumbs: list[tk.PhotoImage] = []
        self.result_cache: dict[tuple, tuple[bytes, str]] = {}   # kết quả chuyển thử: (pdf, thống kê)
        # file JWW/DXF được vẽ thành trang PDF tạm để xem: {file: (thời điểm sửa, PDF tạm, mô tả)}
        self.cad_views: dict[Path, tuple] = {}
        self.cad_scale: dict[Path, float] = {}                    # PDF tạm -> tỉ lệ nhóm layer chính của file
        self.cad_dir = Path(tempfile.mkdtemp(prefix="pdf2jww_view_"))
        self.compare_file: Path | None = None                     # PDF bản cũ để so sánh
        self.old_titles: dict[Path, list] = {}                    # (số, tên bản vẽ) từng trang của bản cũ
        self.align_cache: dict[tuple, tuple] = {}                 # (file, trang, bản cũ) -> (trang cũ, dời, cách tìm)
        self.current: Path | None = None
        self.current_page = 0
        self.token = 0                                       # bỏ kết quả cũ khi người dùng đã chọn trang khác
        self.last_out_dir: Path | None = None
        self.last_file: Path | None = None                   # file vừa chuyển xong (mở bằng Jw_cad)
        self.links = 0
        self.log_lines: list[tuple] = []                     # (chữ, kiểu, file) – giữ lại khi dựng lại giao diện
        self.log_mark = ""                                   # dấu trên tab Nhật ký khi có dòng mới chưa xem
        self.dark_var = tk.BooleanVar(value=False)
        self.view_var = tk.StringVar(value="pdf")
        self.jw_view_var = tk.BooleanVar(value=False)        # xem file JWW/DXF bằng chính Jw_cad (gắn vào khung)
        # 文A Dịch: chỉ dịch khi người dùng bấm nút – dịch đúng trang đang xem (trans_page); sang trang khác, đổi ngôn
        # ngữ thì tắt, không tự gửi chữ đi dịch. Không lưu vào thiết lập: mở app lên luôn ở trạng thái tắt.
        self.trans_view_var = tk.BooleanVar(value=False)
        self.trans_lang_var = tk.StringVar(value=translate.lang_label("vi"))   # ngôn ngữ dịch (menu Dịch)
        # cập nhật phiên bản mới (GitHub): tự kiểm tra khi mở, tải nền, cài khi đóng chương trình
        self.auto_update_var = tk.BooleanVar(value=True)
        self.update_rel = None                               # bản mới hơn tìm thấy (updater.Release)
        self.update_stage: Path | None = None                # bản mới đã tải, giải nén – chờ cài
        self.update_busy = False
        self.update_restart = False
        self.update_checked = 0.0                            # lần kiểm tra gần nhất (lưu trong thiết lập)
        self.update_dlg = None
        self.update_fixed: list[str] = []                    # mã báo lỗi của máy này đã được sửa trong bản mới
        # báo lỗi: nhật ký lỗi trên máy; lỗi ngoài dự kiến -> hỏi gửi báo lỗi cho người phát triển (Trợ giúp)
        self.bug_dlg = None
        self.bug_count = 0                                   # số lỗi ngoài dự kiến trong phiên
        self.bug_asked = False
        self.bug_hinted = False
        bugreport.context.update(version=APP_VERSION)
        bugreport.on_unexpected = lambda s: self.events.put(("bug", s))
        root.report_callback_exception = self.on_tk_error
        self.trans_page: tuple | None = None
        self.trans_cache: dict[tuple, tuple] = {}            # (file, trang, ngôn ngữ, từ điển, OCR) -> bản dịch
        self.trans_pending: set = set()
        self.organizers: dict = {}                           # cửa sổ Sửa trang PDF đang mở: {file: PageOrganizer}
        self.markups: dict = {}                              # cửa sổ Ghi chú đang mở: {file: MarkupEditor}
        self.pdf_passwords: dict[Path, str] = {}             # mật khẩu PDF đã nhập – chỉ nhớ trong phiên, không lưu
        self.search_dlg = None                               # hộp thoại Tìm chữ (Ctrl+F) đang mở
        self.print_dlg = None                                # hộp thoại In JWW ra PDF (Ctrl+P) đang mở
        self.print_prefs: dict = {}                          # lựa chọn in lần trước (lưu trong settings.json)
        self.find_query: str | None = None                   # chữ đang tìm (đã chuẩn hoá) – tô sáng trên khung xem
        self.find_focus: tuple | None = None                 # chỗ vừa chọn trong danh sách, chờ trang hiện để phóng tới
        self.last_find = ""
        self.app_title = APP_TITLE
        self.accent_style = sv_ttk is not None
        self.jw = None
        self.view_trace = None
        self.recent: list[str] = []                          # file mở gần đây
        self.cancel = threading.Event()
        self.running = False
        self.started = 0.0
        self.built = False
        i18n.set_lang(_read_settings().get("lang", "vi"))
        self.build()
        if initial:
            self.add(initial)
        self.poll()

    # ------------------------------------------------------------------ dựng giao diện
    def build(self):
        root = self.root
        root.title(f"{APP_TITLE} v{APP_VERSION} – {APP_SUBTITLE}")
        if not self.built:
            root.geometry("1360x820")
            root.minsize(1000, 600)
            try:
                root.state("zoomed")          # Windows: mở toàn màn hình, không bị thanh tác vụ che
            except tk.TclError:
                pass
        self.icon_img = None
        if ensure_icon():
            try:
                self.icon_img = tk.PhotoImage(file=str(ICON_PNG))
                if sys.platform == "win32":
                    root.iconbitmap(default=str(ICO))      # .ico nhiều cỡ: nét ở thanh tiêu đề và thanh tác vụ
                else:
                    root.iconphoto(True, self.icon_img)
            except tk.TclError:
                pass
        self.style = ttk.Style()
        if sv_ttk:
            sv_ttk.set_theme("dark" if self.dark_var.get() else "light")
        else:
            try:
                self.style.theme_use("vista")
            except tk.TclError:
                pass
        self.status = tk.StringVar(value=t("Thêm file PDF / JWW / DXF để bắt đầu."))
        self.cursor_var = tk.StringVar(value="")
        self.lang_var = tk.StringVar(value=i18n.lang())
        self.build_menu()
        self.build_header()
        bar = ttk.Frame(root, padding=(12, 2))
        bar.pack(fill="x", side="bottom")
        ttk.Label(bar, textvariable=self.status, style="Muted.TLabel").pack(side="left")
        ttk.Label(bar, textvariable=self.cursor_var, style="Muted.TLabel").pack(side="right")
        ttk.Separator(root).pack(fill="x", side="bottom")

        # khung bản vẽ được ưu tiên: hai cột trái hẹp, cột phải chiếm phần còn lại
        self.pw = ttk.PanedWindow(root, orient="horizontal")
        self.pw.pack(fill="both", expand=True, padx=8, pady=(0, 4))
        self.left = ttk.Frame(self.pw, width=330, padding=(2, 2, 8, 0))
        self.mid = ttk.Frame(self.pw, width=THUMB_W + 50, padding=(4, 2, 4, 0))
        self.right = ttk.Frame(self.pw, padding=(6, 2, 0, 0))
        self.pw.add(self.left, weight=0)
        self.pw.add(self.mid, weight=0)
        self.pw.add(self.right, weight=1)
        self.panels_hidden = False
        self.build_left(self.left)
        self.build_pages(self.mid)
        self.build_preview(self.right)
        self.sashes_placed = False
        self.pw.bind("<Configure>", self._on_pw_configure, add="+")
        self.load_settings()
        self.ver_var.trace_add("write", lambda *a: self.update_run_label())
        self.use_ocr = self.vars["ocr"].get()
        self.vars["ocr"].trace_add("write", lambda *a: setattr(self, "use_ocr", self.vars["ocr"].get()))
        self.apply_theme()
        self.bind_keys()
        self.register_dnd()
        for msg, tag, path in self.log_lines:
            self._insert_log(msg, tag, path)
        self.refresh()
        self.show_pages()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        if not self.built and not getattr(sys, "frozen", False) and not (HERE / f"{APP_TITLE}.lnk").exists():
            # lối tắt có icon, cạnh file .bat (bản EXE thì không cần)
            threading.Thread(target=self._quiet_shortcut, daemon=True).start()
        if not self.built:
            self.root.after(6000, self.auto_check_update)
        self.built = True

    def rebuild(self):
        """Dựng lại toàn bộ giao diện (đổi ngôn ngữ); danh sách file, trang đã chọn, nhật ký được giữ."""
        self.pdfview.close()
        if self.jw:
            self.jw.close()
        if self.view_trace:
            self.view_var.trace_remove("write", self.view_trace)
            self.view_trace = None
        if self.search_dlg:
            self.search_dlg.token += 1
            self.search_dlg = None
        self.print_dlg = None                            # cửa sổ con bị huỷ theo; việc in đang chạy vẫn báo kết quả
        self.find_query = self.find_focus = None
        for ed in list(self.organizers.values()) + list(self.markups.values()):   # cửa sổ con bị đóng theo
            ed.closed = True
            if hasattr(ed, "wake"):
                ed.wake.set()
        self.organizers.clear()
        self.markups.clear()
        for w in self.root.winfo_children():
            w.destroy()
        self.cells, self.page_checks, self.captions = [], [], []
        self.build()

    def _quiet_shortcut(self):
        try:
            create_shortcut(HERE)
        except Exception:
            pass

    def register_dnd(self):
        """Kéo thả file vào cửa sổ (cần tkinterdnd2 và cửa sổ gốc TkinterDnD.Tk)."""
        try:
            from tkinterdnd2 import DND_FILES
        except Exception:
            return
        for w in (self.root, self.tree, self.thumb_canvas, self.preview):
            try:
                w.drop_target_register(DND_FILES)
                w.dnd_bind("<<Drop>>", self.on_drop)
            except Exception:
                return

    def build_menu(self):
        """Thanh menu theo nhóm – mỗi lệnh nằm đúng một chỗ: Tệp · Xem · PDF · JWW · Công cụ · Trợ giúp."""
        m = tk.Menu(self.root)
        f = tk.Menu(m, tearoff=False)
        f.add_command(label=t("Thêm file…"), accelerator="Ctrl+O", command=self.add_files)
        f.add_command(label=t("Thêm thư mục…"), accelerator="Ctrl+Shift+O", command=self.add_folder)
        self.recent_menu = tk.Menu(f, tearoff=False)
        f.add_cascade(label=t("Mở gần đây"), menu=self.recent_menu)
        f.add_separator()
        f.add_command(label=t("Chuyển các trang đã chọn"), accelerator="Ctrl+Enter", command=self.start)
        f.add_command(label=t("Chỉ chuyển trang đang xem"), command=self.convert_current)
        f.add_separator()
        f.add_command(label=t("Mở thư mục kết quả"), command=self.open_out_dir)
        f.add_command(label=t("Mở file vừa chuyển bằng Jw_cad"), command=self.open_last)
        f.add_separator()
        f.add_command(label=t("Tạo lối tắt trên Desktop"), command=self.desktop_shortcut)
        f.add_separator()
        f.add_command(label=t("Thoát"), command=self.on_close)
        m.add_cascade(label=t("Tệp"), menu=f)
        v = tk.Menu(m, tearoff=False)
        for n, (val, txt) in enumerate(VIEWS, 1):
            v.add_radiobutton(label=t(txt), value=val, accelerator=str(n), command=self.show_preview,
                              variable=self.view_var)
        v.add_separator()
        v.add_command(label=t("Vừa trang"), accelerator="F", command=lambda: self.pdfview.fit())
        v.add_command(label=t("Phóng to"), accelerator="+", command=lambda: self.pdfview.zoom_by(1.5))
        v.add_command(label=t("Thu nhỏ"), accelerator="−", command=lambda: self.pdfview.zoom_by(1 / 1.5))
        v.add_command(label=t("Mở rộng khung bản vẽ"), accelerator="F11", command=self.toggle_panels)
        v.add_separator()
        v.add_command(label=t("Trang trước"), accelerator="Page Up", command=lambda: self.step_page(-1))
        v.add_command(label=t("Trang sau"), accelerator="Page Down", command=lambda: self.step_page(1))
        if sv_ttk:
            v.add_separator()
            v.add_checkbutton(label=t("Giao diện tối"), variable=self.dark_var, command=self.apply_theme)
        m.add_cascade(label=t("Xem"), menu=v)
        m.add_cascade(label="PDF", menu=self.pdf_menu(m))
        m.add_cascade(label="JWW", menu=self.jww_menu(m))
        tl = tk.Menu(m, tearoff=False)
        tl.add_command(label=t("Tìm chữ trong bản vẽ…"), accelerator="Ctrl+F", command=self.open_search)
        tl.add_separator()
        self.fill_measure_menu(tl)
        tl.add_separator()
        tl.add_command(label=t("Chọn PDF bản cũ để so sánh…"), command=self.pick_compare)
        m.add_cascade(label=t("Công cụ"), menu=tl)
        h = tk.Menu(m, tearoff=False)
        h.add_command(label=t("Hướng dẫn sử dụng"), command=lambda: self.open_file(HERE / "README.md"))
        h.add_command(label=t("Phím tắt"), accelerator="F1", command=self.show_shortcuts)
        h.add_separator()
        h.add_command(label=t("Kiểm tra cập nhật…"), command=lambda: self.check_update(manual=True))
        h.add_checkbutton(label=t("Tự động cập nhật"), variable=self.auto_update_var,
                          command=self.on_auto_update)
        h.add_separator()
        h.add_command(label=t("Gửi báo lỗi…"), command=self.show_report)
        h.add_command(label=t("Mở thư mục nhật ký lỗi"), command=self.open_log_dir)
        h.add_separator()
        h.add_command(label=t("Giới thiệu"), command=self.about)
        m.add_cascade(label=t("Trợ giúp"), menu=h)
        self.root.configure(menu=m)

    def fill_measure_menu(self, menu: tk.Menu):
        """Đo và tỉ lệ (menu Công cụ và nút 📐 trên khung xem)."""
        for code, _, label in MEASURE_MODES:
            menu.add_command(label=t(label), command=lambda c=code: self.measure(c))
        menu.add_command(label=t("Xoá số đo"), command=lambda: self.pdfview.clear_measures())
        menu.add_command(label=t("Lưu số đo ra Excel (CSV)…"), command=self.export_measures)
        menu.add_separator()
        menu.add_command(label=t("Đặt tỉ lệ theo số đo…"), command=self.scale_from_measure)
        menu.add_command(label=t("Tỉ lệ riêng cho trang này…"), command=self.ask_page_scale)

    def jww_menu(self, parent) -> tk.Menu:
        m = tk.Menu(parent, tearoff=False)
        m.add_command(label=t("In JWW ra PDF (hàng loạt)…"), accelerator="Ctrl+P", command=self.open_print)
        m.add_command(label=t("Gộp file JWW…"), command=self.merge_jww_files)
        m.add_command(label=t("Gói ảnh vào JWW"), command=self.embed_jww_images)
        return m

    def translate_menu(self, parent) -> tk.Menu:
        """Google Dịch (menu PDF ▸ Dịch và nút ▾ cạnh 文A Dịch). Chỉ dịch khi người dùng bấm."""
        m = tk.Menu(parent, tearoff=False)
        m.add_checkbutton(label=t("Dịch trang đang xem"), variable=self.trans_view_var,
                          command=self.toggle_translation)
        langs = tk.Menu(m, tearoff=False)
        for c in translate.LANGS:
            langs.add_radiobutton(label=translate.lang_label(c), value=translate.lang_label(c),
                                  variable=self.trans_lang_var, command=self.stop_translation)
        m.add_cascade(label=t("Dịch sang"), menu=langs)
        m.add_separator()
        m.add_command(label=t("Lưu PDF đã dịch…"), command=self.save_translated_pdf)
        m.add_command(label=t("Dịch mọi PDF"), command=self.translate_all)
        m.add_command(label=t("Từ điển riêng…"), command=self.edit_glossary)
        return m

    def build_header(self):
        """Một dòng gọn: icon, tên, (bản mới), ngôn ngữ, phiên bản – dành chỗ cho bản vẽ."""
        h = ttk.Frame(self.root, padding=(12, 4, 12, 2))
        h.pack(fill="x")
        if self.icon_img:
            self.header_icon = self.icon_img.subsample(9)
            ttk.Label(h, image=self.header_icon).pack(side="left")
        ttk.Label(h, text=APP_TITLE, style="Title.TLabel").pack(side="left", padx=(8, 8))
        ttk.Label(h, text=APP_SUBTITLE, style="Muted.TLabel").pack(side="left", padx=(0, 12))
        ttk.Label(h, text=f"v{APP_VERSION}", style="Muted.TLabel").pack(side="right", padx=(12, 0))
        lang_btn = ttk.Menubutton(h, text="🌐 " + i18n.LANGS[i18n.lang()])
        lang_menu = tk.Menu(lang_btn, tearoff=False)
        for code, name in i18n.LANGS.items():
            lang_menu.add_radiobutton(label=name, value=code, variable=self.lang_var,
                                      command=lambda c=code: self.set_language(c))
        lang_btn.configure(menu=lang_menu)
        lang_btn.pack(side="right", padx=(12, 0))
        # có bản mới: nút hiện ở đây (ẩn khi không có)
        self.update_btn = ttk.Button(h, text="", command=self.show_update,
                                     style="Accent.TButton" if sv_ttk else "TButton")
        self.update_shown = False
        self.update_header = h
        self.refresh_update_button()
        # gặp lỗi ngoài dự kiến: nút Báo lỗi hiện ở đây
        self.bug_btn = ttk.Button(h, text=t("⚠ Báo lỗi"), command=self.show_report)
        self.bug_shown = False
        self.refresh_bug_button()

    def build_left(self, f):
        ttk.Label(f, text=t("Tệp"), style="Section.TLabel").pack(anchor="w")
        head = ttk.Frame(f)
        head.pack(fill="x", pady=(4, 0))
        head.columnconfigure((0, 1, 2, 3), weight=1)
        for i, (txt, cmd) in enumerate((("＋ File", self.add_files), ("＋ Thư mục", self.add_folder),
                                        ("Xoá", self.remove_sel), ("Xoá hết", self.clear))):
            ttk.Button(head, text=t(txt), command=cmd).grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 3, 0))
        box = ttk.Frame(f)
        box.pack(fill="x", pady=(6, 0))
        self.tree = ttk.Treeview(box, columns=("name", "kind", "pages"), show="headings", height=5,
                                 selectmode="extended")
        for col, txt, w, stretch in (("name", "Tên file", 170, True), ("kind", "Loại", 46, False),
                                     ("pages", "Trang", 62, False)):
            self.tree.heading(col, text=t(txt), anchor="w")
            self.tree.column(col, width=w, stretch=stretch, anchor="w")
        sb = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.on_select_file())
        self.empty_hint = ttk.Label(box, text=t("Kéo thả file PDF / JWW / DXF vào đây\nhoặc bấm ＋ File (Ctrl+O)"),
                                    style="Muted.TLabel", justify="center")

        act = ttk.Frame(f)
        act.pack(fill="x", pady=(10, 0))
        self.btn_run = ttk.Button(act, text=t("▶  Chuyển"), command=self.start,
                                  style="Accent.TButton" if sv_ttk else "TButton")
        self.btn_run.pack(fill="x", ipady=3)
        two = ttk.Frame(act)
        two.pack(fill="x", pady=(6, 0))
        two.columnconfigure((0, 1), weight=1, uniform="b")
        self.btn_open = ttk.Button(two, text=t("Mở thư mục"), command=self.open_out_dir,
                                   state="normal" if self.last_out_dir else "disabled")
        self.btn_open.grid(row=0, column=0, sticky="ew", padx=(0, 3))
        self.btn_jw = ttk.Button(two, text=t("Mở bằng Jw_cad"), command=self.open_last,
                                 state="normal" if self.last_file and self.last_file.suffix.lower() == ".jww"
                                 else "disabled")
        self.btn_jw.grid(row=0, column=1, sticky="ew", padx=(3, 0))
        self.pbar = ttk.Progressbar(act, mode="determinate", maximum=1.0)
        self.pbar.pack(fill="x", pady=(8, 0))

        # tuỳ chọn và nhật ký chung một ô tab: nhật ký ít khi xem nên không chiếm chỗ
        self.nb = ttk.Notebook(f)
        self.nb.pack(fill="both", expand=True, pady=(10, 0))
        tabs = []
        for name in ("Xuất", "Nhận dạng", "Jw_cad", "Nhật ký"):
            tab = ttk.Frame(self.nb, padding=(10, 10, 10, 8))
            tab.columnconfigure(1, weight=1)
            self.nb.add(tab, text=t(name))
            tabs.append(tab)
        self.log_tab = tabs[3]
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self.on_tab())
        self.out_var = tk.StringVar()
        self.scale_var = tk.StringVar(value=t(AUTO_SCALE))
        self.ver_var = tk.StringVar(value=OUTPUT_JWW)
        self.font_var = tk.StringVar(value="msgothic.ttc")
        self.layer_var = tk.StringVar(value=t(LAYER_MODES[0][1]))
        self.pens_var = tk.StringVar(value="2,4,6")
        self.template_var = tk.StringVar()
        self.vars = {}

        def row(tab, r, label, widget, button=None, hint=None):
            ttk.Label(tab, text=t(label)).grid(row=r, column=0, sticky="w", pady=3, padx=(0, 8))
            widget.grid(row=r, column=1, sticky="ew", pady=3)
            if button:
                button.grid(row=r, column=2, padx=(4, 0))
            if hint:
                ttk.Label(tab, text=t(hint), style="Hint.TLabel", wraplength=175, justify="left").grid(
                    row=r + 1, column=1, columnspan=2, sticky="w")

        def checks(tab, r, items, cols=1):
            frm = ttk.Frame(tab)
            frm.grid(row=r, column=0, columnspan=3, sticky="ew", pady=(6, 0))
            for i, (key, label, default) in enumerate(items):
                self.vars[key] = tk.BooleanVar(value=default)
                ttk.Checkbutton(frm, text=t(label), variable=self.vars[key],
                                command=self.update_run_label).grid(row=i // cols, column=i % cols, sticky="w",
                                                                    pady=1, padx=(0, 10))

        t1, t2, t3, t4 = tabs
        row(t1, 0, "Xuất ra", ttk.Combobox(t1, textvariable=self.ver_var, state="readonly", width=16,
                                           values=[OUTPUT_JWW] + [dxf_label(v) for v in DXF_VERSIONS]))
        self.ver_var.set(output_label(self.ver_var.get()))     # đổi ngôn ngữ / thiết lập cũ: nhãn theo bảng mới
        row(t1, 1, "Tỉ lệ 1 :", ttk.Combobox(t1, textvariable=self.scale_var, width=16,
                                             values=[t(AUTO_SCALE), "1", "20", "30", "50", "100", "200", "300",
                                                     "500"]))
        row(t1, 2, "Thư mục xuất", ttk.Entry(t1, textvariable=self.out_var, width=16),
            ttk.Button(t1, text="…", width=3,
                       command=lambda: self.out_var.set(filedialog.askdirectory() or self.out_var.get())),
            "Để trống = lưu cạnh file gốc.")
        checks(t1, 4, [("title_names", "Tên file theo khung tên", True),
                       ("merge_pages", "Gộp các trang vào 1 file", False)])
        row(t2, 0, "Layer", ttk.Combobox(t2, textvariable=self.layer_var, state="readonly", width=16,
                                         values=[t(label) for _, label in LAYER_MODES]))
        checks(t2, 1, [("merge_dashes", "Gộp gạch thành nét đứt", True), ("rebuild_dims", "Nhận kích thước (寸法)", True),
                       ("calibrate", "Hiệu chỉnh độ dài", True), ("merge_text", "Gộp chữ bị cắt rời", True),
                       ("circles", "Đường tròn, cung tròn", True), ("dedupe", "Bỏ nét trùng", True),
                       ("text", "Xuất chữ", True), ("fills", "Xuất vùng tô", True),
                       ("images", "Xuất ảnh dán trong PDF", True),
                       ("explode_lines", "Tách polyline thành LINE", False),
                       ("ocr", "Nhận chữ từ nét (OCR)", True)])
        row(t3, 0, "線色 mảnh→dày", ttk.Combobox(t3, textvariable=self.pens_var, width=16,
                                                 values=["2,4,6", "2,3,4,5", "1,2,3,4", "2"]),
            hint="Nét đen mảnh nhất → số đầu, dày hơn → các số sau.")
        row(t3, 2, "JWW mẫu", ttk.Entry(t3, textvariable=self.template_var, width=16),
            ttk.Button(t3, text="…", width=3, command=self.pick_template),
            "Trống = mẫu sẵn có. Chọn 1 file JWW của bạn để dùng tên layer, màu nét của file đó.")
        row(t3, 4, "Font chữ", ttk.Combobox(t3, textvariable=self.font_var, width=16,
                                            values=["msgothic.ttc", "msmincho.ttc", "meiryo.ttc", "YuGothM.ttc"]))
        ttk.Label(t3, text=t("In JWW ra PDF, gộp file JWW, gói ảnh vào JWW: menu JWW."), style="Hint.TLabel",
                  wraplength=295, justify="left").grid(row=5, column=0, columnspan=3, sticky="w", pady=(10, 0))
        t4.rowconfigure(0, weight=1)
        self.log = tk.Text(t4, height=6, wrap="word", state="disabled", font=("Consolas", 9), relief="flat",
                           borderwidth=0, highlightthickness=1, padx=6, pady=4)
        lsb = ttk.Scrollbar(t4, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=lsb.set)
        self.log.grid(row=0, column=0, columnspan=2, sticky="nsew")
        lsb.grid(row=0, column=2, sticky="ns")
        t4.columnconfigure(0, weight=1)
        ttk.Label(t4, text=t("Nhấp đúp tên file để mở."), style="Hint.TLabel").grid(row=1, column=0, sticky="w",
                                                                                pady=(4, 0))

    def build_pages(self, f):
        top = ttk.Frame(f)
        top.pack(fill="x")
        ttk.Label(top, text=t("Trang"), style="Section.TLabel").pack(side="left")
        ttk.Button(top, text=t("Tất cả"), width=5, command=lambda: self.select_pages(True)).pack(side="right")
        ttk.Button(top, text=t("Bỏ hết"), width=5, command=lambda: self.select_pages(False)).pack(side="right",
                                                                                               padx=3)
        self.sel_label = tk.StringVar(value="")
        ttk.Label(f, textvariable=self.sel_label, style="Muted.TLabel").pack(fill="x", pady=(2, 4))
        holder = ttk.Frame(f)
        holder.pack(fill="both", expand=True)
        self.thumb_canvas = tk.Canvas(holder, width=THUMB_W + 26, highlightthickness=0, borderwidth=0)
        sb = ttk.Scrollbar(holder, orient="vertical", command=self.thumb_canvas.yview)
        self.thumb_canvas.configure(yscrollcommand=sb.set)
        self.thumb_canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.thumb_frame = ttk.Frame(self.thumb_canvas)
        self.thumb_canvas.create_window((0, 0), window=self.thumb_frame, anchor="nw")
        self.thumb_frame.bind("<Configure>",
                              lambda e: self.thumb_canvas.configure(scrollregion=self.thumb_canvas.bbox("all")))
        self.thumb_canvas.bind("<MouseWheel>", self._thumb_wheel)

    def _thumb_wheel(self, e):
        self.thumb_canvas.yview_scroll(-e.delta // 120, "units")

    def build_preview(self, f):
        # hàng 1: chế độ xem · tên bản vẽ · chuyển trang
        bar = ttk.Frame(f)
        bar.pack(fill="x")
        self.view_buttons = {}
        for val, txt in VIEWS:                  # nút đang chọn tô màu nhấn
            b = ttk.Button(bar, text=t(txt), command=lambda v=val: self.set_view(v))
            b.pack(side="left", padx=(0, 3))
            self.view_buttons[val] = b
        self.view_trace = self.view_var.trace_add("write", lambda *a: self.style_view_buttons())
        self.style_view_buttons()
        edit_btn = ttk.Menubutton(bar, text=t("✎ PDF"))
        edit_btn.configure(menu=self.pdf_menu(edit_btn))
        edit_btn.pack(side="left", padx=(10, 0))
        # bản dịch phủ lên chữ Nhật – dùng được ở mọi chế độ xem (PDF, kết quả, chồng hình, so sánh)
        ttk.Checkbutton(bar, text=t("文A Dịch"), variable=self.trans_view_var, style="Toolbutton",
                        command=self.toggle_translation).pack(side="left", padx=(6, 0))
        tr_btn = ttk.Menubutton(bar, text="", width=0)
        tr_btn.configure(menu=self.translate_menu(tr_btn))
        tr_btn.pack(side="left")
        ttk.Button(bar, text=t("🔍 Tìm"), command=self.open_search).pack(side="left", padx=(6, 0))
        nav = ttk.Frame(bar)
        nav.pack(side="right")
        self.page_pos = tk.StringVar(value="– / –")
        ttk.Button(nav, text="◀", width=3, command=lambda: self.step_page(-1)).pack(side="left")
        ttk.Label(nav, textvariable=self.page_pos, width=8, anchor="center").pack(side="left")
        ttk.Button(nav, text="▶", width=3, command=lambda: self.step_page(1)).pack(side="left")
        self.page_title = tk.StringVar(value="")
        ttk.Label(bar, textvariable=self.page_title, style="Section.TLabel", anchor="w").pack(
            side="left", fill="x", expand=True, padx=(14, 0))

        # hàng 2: phóng · đo · tỉ lệ · mở rộng
        tools = ttk.Frame(f)
        tools.pack(fill="x", pady=(5, 0))
        self.zoom_var = tk.StringVar(value="")
        ttk.Button(tools, text=t("Vừa trang"), command=lambda: self.pdfview.fit()).pack(side="left")
        ttk.Button(tools, text="−", width=3, command=lambda: self.pdfview.zoom_by(1 / 1.5)).pack(side="left",
                                                                                              padx=(6, 0))
        ttk.Label(tools, textvariable=self.zoom_var, width=7, anchor="center").pack(side="left")
        ttk.Button(tools, text="+", width=3, command=lambda: self.pdfview.zoom_by(1.5)).pack(side="left")
        ttk.Separator(tools, orient="vertical").pack(side="left", fill="y", padx=10)
        self.measure_var = tk.BooleanVar(value=False)
        self.mode_var = tk.StringVar(value=t(MEASURE_MODES[0][1]))
        ttk.Checkbutton(tools, text=t("📏 Đo"), variable=self.measure_var, style="Toolbutton",
                        command=self.on_measure_mode).pack(side="left", padx=(0, 4))
        mode_box = ttk.Combobox(tools, textvariable=self.mode_var, values=[t(m[1]) for m in MEASURE_MODES],
                                width=10, state="readonly")
        mode_box.pack(side="left")
        mode_box.bind("<<ComboboxSelected>>", lambda e: (self.measure_var.set(True), self.on_measure_mode()))
        mb = ttk.Menubutton(tools, text=t("📐 Số đo, tỉ lệ"))
        mm = tk.Menu(mb, tearoff=False)
        self.fill_measure_menu(mm)
        mb.configure(menu=mm)
        mb.pack(side="left", padx=(6, 0))
        self.btn_expand = ttk.Button(tools, text=t("⛶ Mở rộng"), command=self.toggle_panels)
        self.btn_expand.pack(side="right")
        self.btn_jwview = ttk.Checkbutton(tools, text=t("▣ Xem bằng Jw_cad"), variable=self.jw_view_var,
                                          style="Toolbutton", command=self.on_jw_toggle,
                                          state="normal" if JwEmbed.available() else "disabled")
        self.btn_jwview.pack(side="right", padx=(0, 6))

        self.preview = tk.Canvas(f, highlightthickness=0, borderwidth=0, cursor="fleur")
        self.preview.pack(fill="both", expand=True, pady=(6, 0))
        self.preview.bind("<Configure>", lambda e: self.show_preview(delay=True))
        self.jw_host = tk.Frame(f, background="#808080")      # cửa sổ Jw_cad gắn vào đây, phủ lên khung xem
        self.jw = JwEmbed(self.jw_host, on_state=self.on_jw_state)
        self.preview_info = tk.StringVar(value="")
        ttk.Label(f, textvariable=self.preview_info, style="Muted.TLabel").pack(fill="x", pady=(3, 0))
        self.pdfview = PdfView(self.root, self.preview, self.preview_info, self.zoom_var,
                               user_scale=self.user_scale, calibrate_on=lambda: self.vars["calibrate"].get(),
                               fixed_scale=self.effective_scale,
                               on_cursor=self.cursor_var.set, ocr_on=lambda: self.vars["ocr"].get())
        self.use_ocr = True          # bản sao của ô "OCR" cho luồng nền (luồng nền không được đọc biến Tk)
        self.pdfview.on_show = self.on_page_shown

    # ------------------------------------------------------------------ giao diện sáng/tối, ngôn ngữ, phím tắt
    def apply_theme(self):
        dark = bool(self.dark_var.get()) and sv_ttk is not None
        if sv_ttk:
            sv_ttk.set_theme("dark" if dark else "light")
        c = self.colors = DARK if dark else LIGHT
        st = self.style
        st.configure("Title.TLabel", font=(FONT, 12, "bold"))
        st.configure("Section.TLabel", font=(FONT, 10, "bold"))
        st.configure("Muted.TLabel", foreground=c["muted"])
        st.configure("Hint.TLabel", foreground=c["muted"], font=(FONT, 8))
        st.configure("Sel.TButton", font=(FONT, 9, "bold"))
        bg = st.lookup("TFrame", "background") or c["field"]
        self.thumb_canvas.configure(background=bg)
        self.preview.configure(background=c["canvas"])
        self.log.configure(background=c["field"], foreground=c["text"], insertbackground=c["text"],
                           selectbackground=c["accent"], highlightbackground=c["border"], highlightcolor=c["border"])
        for tag in ("ok", "warn", "err"):
            self.log.tag_configure(tag, foreground=c[tag])
        self.log.tag_configure("link", underline=True)
        self.highlight_thumbs()
        if self.current is None:
            self.draw_welcome()
        _dark_title_bar(self.root, dark)

    def set_language(self, lang: str):
        if lang == i18n.lang():
            return
        if self.running:
            messagebox.showinfo(APP_TITLE, t("Đang chuyển đổi – đổi ngôn ngữ sau khi xong."))
            return
        if any(ed.dirty() for ed in list(self.organizers.values()) + list(self.markups.values())):
            messagebox.showinfo(APP_TITLE, t("Còn thay đổi chưa lưu ở cửa sổ Sửa trang / Ghi chú – lưu hoặc đóng "
                                             "cửa sổ đó trước khi đổi ngôn ngữ."))
            return
        self.save_settings()
        i18n.set_lang(lang)
        self.save_settings()
        self.rebuild()

    def _on_pw_configure(self, e):
        """Đặt thanh chia một lần, khi cửa sổ đã có kích thước thật (đặt sớm hơn thì bị kẹp về 0)."""
        if not self.sashes_placed and e.width > LEFT_W + THUMB_W + 400:
            self.sashes_placed = True
            self.root.after_idle(self.place_sashes)

    def place_sashes(self):
        """Cột trái và cột ảnh trang hẹp cố định (nội dung bên trong không được đẩy rộng ra)."""
        if self.panels_hidden:
            return
        try:
            self.pw.sashpos(0, LEFT_W)
            self.pw.sashpos(1, LEFT_W + THUMB_W + 56)
        except tk.TclError:
            pass

    def toggle_panels(self):
        """Ẩn/hiện hai cột trái để khung bản vẽ chiếm cả cửa sổ."""
        if self.panels_hidden:
            self.pw.insert(0, self.left, weight=0)
            self.pw.insert(1, self.mid, weight=0)
            self.root.after(60, self.place_sashes)      # chạy khi panels_hidden đã đảo lại bên dưới
        else:
            self.pw.forget(self.left)
            self.pw.forget(self.mid)
        self.panels_hidden = not self.panels_hidden
        self.btn_expand.configure(text=t("⛶ Thu lại") if self.panels_hidden else t("⛶ Mở rộng"))

    def bind_keys(self):
        r = self.root
        r.bind("<Control-o>", lambda e: self.add_files())
        r.bind("<Control-O>", lambda e: self.add_folder())
        r.bind("<Control-Return>", lambda e: self.start())
        r.bind("<Control-m>", lambda e: self.merge_pdf_files())
        r.bind("<Control-e>", lambda e: self.open_page_organizer())
        r.bind("<Control-g>", lambda e: self.open_markup())
        r.bind("<Control-p>", lambda e: self.open_print())
        r.bind("<Control-f>", lambda e: self.open_search())
        r.bind("<Control-F>", lambda e: self.open_search())
        r.bind("<F3>", lambda e: self.find_step(1))
        r.bind("<Shift-F3>", lambda e: self.find_step(-1))
        r.bind("<F1>", lambda e: self.show_shortcuts())
        r.bind("<F11>", lambda e: self.toggle_panels())
        keys = {"Prior": lambda: self.step_page(-1), "Next": lambda: self.step_page(1),
                "f": lambda: self.pdfview.fit(), "plus": lambda: self.pdfview.zoom_by(1.5),
                "equal": lambda: self.pdfview.zoom_by(1.5), "KP_Add": lambda: self.pdfview.zoom_by(1.5),
                "minus": lambda: self.pdfview.zoom_by(1 / 1.5), "KP_Subtract": lambda: self.pdfview.zoom_by(1 / 1.5),
                "m": self.toggle_measure}
        for n, (val, _) in enumerate(VIEWS, 1):
            keys[str(n)] = lambda v=val: self.set_view(v)
        for key, fn in keys.items():
            r.bind(f"<Key-{key}>", self._plain(fn))

    @staticmethod
    def _plain(fn):
        """Phím tắt một chữ: bỏ qua khi đang gõ trong ô nhập."""
        def handler(e):
            if isinstance(e.widget, (tk.Entry, ttk.Entry, tk.Text, tk.Spinbox)):
                return None
            fn()
            return "break"
        return handler

    def set_view(self, v: str):
        self.view_var.set(v)
        self.show_preview()

    def style_view_buttons(self):
        cur = self.view_var.get()
        for v, b in self.view_buttons.items():
            b.configure(style=("Accent.TButton" if sv_ttk else "Sel.TButton") if v == cur else "TButton")

    def toggle_measure(self):
        self.measure_var.set(not self.measure_var.get())
        self.on_measure_mode()

    def mode_code(self) -> str:
        v = self.mode_var.get()
        return next((code for code, label, _ in MEASURE_MODES if v in (label, t(label))), "dist")

    def measure(self, code: str):
        self.mode_var.set(t(next(label for c, label, _ in MEASURE_MODES if c == code)))
        self.measure_var.set(True)
        self.on_measure_mode()

    def layer_code(self) -> str:
        v = self.layer_var.get()
        return next((code for code, label in LAYER_MODES if v in (code, label, t(label))), "kind")

    def show_shortcuts(self):
        win = tk.Toplevel(self.root)
        win.title(t("Phím tắt"))
        win.resizable(False, False)
        win.transient(self.root)
        frm = ttk.Frame(win, padding=20)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text=t("Phím tắt"), style="Section.TLabel").grid(row=0, column=0, columnspan=2, sticky="w",
                                                                       pady=(0, 8))
        for r, (key, desc) in enumerate(SHORTCUTS, 1):
            ttk.Label(frm, text=t(key), font=(FONT, 9, "bold")).grid(row=r, column=0, sticky="w", padx=(0, 18),
                                                                    pady=2)
            ttk.Label(frm, text=t(desc)).grid(row=r, column=1, sticky="w", pady=2)
        ttk.Button(frm, text=t("Đóng"), command=win.destroy).grid(row=len(SHORTCUTS) + 1, column=1, sticky="e",
                                                                   pady=(14, 0))
        win.bind("<Escape>", lambda e: win.destroy())
        _dark_title_bar(win, bool(self.dark_var.get()) and sv_ttk is not None)

    def about(self):
        """Giới thiệu: tên, phiên bản, tác giả."""
        win = tk.Toplevel(self.root)
        win.title(t("Giới thiệu"))
        win.resizable(False, False)
        win.transient(self.root)
        frm = ttk.Frame(win, padding=(40, 24))
        frm.pack(fill="both", expand=True)
        if self.icon_img:
            self.about_icon = self.icon_img.subsample(2)
            ttk.Label(frm, image=self.about_icon).pack()
        ttk.Label(frm, text=APP_TITLE, style="Title.TLabel").pack(pady=(10, 0))
        ttk.Label(frm, text=t("Phiên bản {v}", v=APP_VERSION), style="Muted.TLabel").pack()
        ttk.Label(frm, text=t("Tác giả: {a}", a=APP_AUTHOR)).pack(pady=(14, 0))
        mail = ttk.Label(frm, text=APP_EMAIL, foreground=self.colors["accent"], cursor="hand2",
                         font=(FONT, 10, "underline"))
        mail.pack(pady=(2, 0))
        mail.bind("<Button-1>", lambda e: webbrowser.open(f"mailto:{APP_EMAIL}"))
        ttk.Button(frm, text=t("Đóng"), command=win.destroy, style="Accent.TButton" if sv_ttk else "TButton").pack(
            pady=(18, 0))
        win.bind("<Escape>", lambda e: win.destroy())
        _dark_title_bar(win, bool(self.dark_var.get()) and sv_ttk is not None)
        win.grab_set()

    # ------------------------------------------------------------------ cập nhật phiên bản mới (GitHub Releases)
    def on_auto_update(self):
        self.save_settings()
        if self.auto_update_var.get() and not updater.disabled():
            self.check_update(manual=False)

    def auto_check_update(self):
        """Mở chương trình: tự kiểm tra (nhiều nhất một lần / 20 giờ) nếu bật Tự động cập nhật."""
        if updater.disabled() or not self.auto_update_var.get() or self.update_rel is not None:
            return
        if time.time() - self.update_checked < updater.CHECK_EVERY:
            return
        self.check_update(manual=False)

    def check_update(self, manual: bool):
        if self.update_busy:
            if manual:
                messagebox.showinfo(APP_TITLE, t("Đang kiểm tra / tải bản mới – chờ chút."))
            return
        if manual and self.update_rel is not None:
            self.show_update()
            return
        self.update_busy = True
        if manual:
            self.status.set(t("Đang kiểm tra bản mới trên GitHub…"))

        def work():
            try:
                self.events.put(("update", manual, updater.latest(), None))
            except Exception as exc:
                self.events.put(("update", manual, None, str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def on_update_info(self, manual: bool, rel, err):
        self.update_busy = False
        if err:
            if manual:
                self.status.set("")
                messagebox.showerror(APP_TITLE, t("Không kiểm tra được bản mới: {e}", e=err))
            return
        self.update_checked = time.time()
        if rel is None or not updater.newer(rel.version, APP_VERSION):
            if manual:
                self.status.set("")
                messagebox.showinfo(APP_TITLE, t("Bạn đang dùng bản mới nhất (v{v}).", v=APP_VERSION))
            return
        self.update_rel = rel
        self.update_fixed = bugreport.fixed_in(rel.notes)
        self.refresh_update_button()
        self.write(t("Có bản mới v{v} – bấm nút ⬆ ở góc trên bên phải để xem và cập nhật.", v=rel.version), "ok")
        if self.update_fixed:
            self.write(t("Bản v{v} đã sửa lỗi bạn báo ({ids}).", v=rel.version, ids=", ".join(self.update_fixed)),
                       "ok")
            if not manual and bugreport.mark_notified(rel.version):      # nhắc một lần
                self.root.after(500, self.show_update)
        if manual:
            self.status.set("")
            self.show_update()
        elif self.auto_update_var.get() and updater.can_install(rel) and not updater.is_git():
            self.download_update(then_apply=False)          # tải nền, cài khi đóng chương trình

    def download_update(self, then_apply: bool):
        rel = self.update_rel
        if rel is None or self.update_busy:
            return
        self.update_busy = True
        self.refresh_update_button()
        if updater.is_git():
            def pull():
                try:
                    self.events.put(("update_pulled", updater.git_pull(), None))
                except Exception as exc:
                    self.events.put(("update_pulled", "", str(exc)))
            threading.Thread(target=pull, daemon=True).start()
            return

        def work():
            try:
                stage = updater.download(rel, progress=lambda f: self.events.put(("update_prog", f)))
                self.events.put(("update_ready", then_apply, stage, None))
            except Exception as exc:
                self.events.put(("update_ready", then_apply, None, str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def on_update_ready(self, then_apply: bool, stage, err):
        self.update_busy = False
        self.status.set("")
        if err:
            msg = t("Không tải được bản mới: {e}", e=err)
            self.write(msg, "err")
            self.refresh_update_button()
            if then_apply:
                messagebox.showerror(APP_TITLE, msg)
            return
        self.update_stage = stage
        self.refresh_update_button()
        if then_apply:
            self.install_update()
        else:
            self.write(t("Đã tải bản mới v{v} – tự cài khi đóng chương trình (bấm nút ⬆ để cài ngay).",
                         v=self.update_rel.version), "ok")

    def on_update_pulled(self, out: str, err):
        self.update_busy = False
        if err:
            messagebox.showerror(APP_TITLE, t("Không cập nhật được bằng git: {e}", e=err))
            self.refresh_update_button()
            return
        self.write(t("Đã cập nhật mã nguồn (git pull): {o}", o=out.splitlines()[-1] if out else ""), "ok")
        if messagebox.askyesno(APP_TITLE, t("Đã cập nhật lên bản mới. Mở lại chương trình ngay để dùng bản mới?")):
            exe = Path(sys.executable)
            w = exe.with_name("pythonw.exe")
            subprocess.Popen([str(w if w.exists() else exe), str(HERE / "app.py")], cwd=str(HERE))
            self.on_close()

    def install_update(self):
        """Cài ngay: đóng chương trình, chép bản mới đè lên, mở lại."""
        if self.update_stage is None:
            self.download_update(then_apply=True)
            return
        self.update_restart = True
        self.on_close()
        try:
            alive = self.root.winfo_exists()
        except tk.TclError:
            alive = False
        if alive:                                  # người dùng không đồng ý thoát (đang chuyển đổi)
            self.update_restart = False

    def refresh_update_button(self):
        btn, rel = getattr(self, "update_btn", None), self.update_rel
        if btn is None:
            return
        if rel is None:
            if self.update_shown:
                btn.pack_forget()
                self.update_shown = False
            return
        text = (t("⬆ Đang tải v{v}…", v=rel.version) if self.update_busy else
                t("⬆ Cài bản v{v}", v=rel.version) if self.update_stage else t("⬆ Có bản mới v{v}", v=rel.version))
        btn.configure(text=text)
        if not self.update_shown:
            btn.pack(side="right", padx=(12, 0))
            self.update_shown = True

    def show_update(self):
        rel = self.update_rel
        if rel is None:
            return
        if self.update_dlg is not None:
            try:
                self.update_dlg.lift()
                return
            except tk.TclError:
                self.update_dlg = None
        win = self.update_dlg = tk.Toplevel(self.root)
        win.title(t("Cập nhật phiên bản mới"))
        win.transient(self.root)
        win.resizable(False, False)
        frm = ttk.Frame(win, padding=20)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text=t("Có bản mới v{v}", v=rel.version), style="Title.TLabel").pack(anchor="w")
        ttk.Label(frm, text=t("Bạn đang dùng v{v}.", v=APP_VERSION), style="Muted.TLabel").pack(anchor="w")
        if self.update_fixed:
            ttk.Label(frm, text="✔ " + t("Bản này đã sửa lỗi bạn báo ({ids}).", ids=", ".join(self.update_fixed)),
                      foreground=self.colors["ok"], font=(FONT, 10, "bold")).pack(anchor="w", pady=(8, 0))
        if rel.notes.strip():
            box = tk.Text(frm, width=72, height=min(14, rel.notes.count("\n") + 2), wrap="word", relief="flat",
                          font=(FONT, 9), padx=8, pady=6, background=self.colors["field"],
                          foreground=self.colors["text"], highlightthickness=1,
                          highlightbackground=self.colors["border"])
            box.insert("1.0", rel.notes.strip())
            box.configure(state="disabled")
            box.pack(fill="x", pady=(10, 0))
        how = (t("Mã nguồn là bản sao git: cập nhật bằng git pull.") if updater.is_git() else
               t("Chương trình sẽ tải bản mới, tự đóng, chép đè rồi mở lại (file của bạn không bị đụng tới).")
               if updater.can_install(rel) else
               t("Bản phát hành này chưa có file cài đặt – mở trang GitHub để tải về."))
        ttk.Label(frm, text=how, style="Hint.TLabel", wraplength=520, justify="left").pack(anchor="w", pady=(10, 0))
        link = ttk.Label(frm, text=t("Xem trên GitHub"), style="Muted.TLabel", cursor="hand2",
                         font=(FONT, 9, "underline"))
        link.pack(anchor="w", pady=(4, 0))
        link.bind("<Button-1>", lambda e: webbrowser.open(rel.page))
        bb = ttk.Frame(frm)
        bb.pack(fill="x", pady=(16, 0))

        def go():
            close()
            if updater.can_install(rel):
                self.install_update() if not updater.is_git() else self.download_update(then_apply=True)
            else:
                webbrowser.open(rel.page)

        def close():
            self.update_dlg = None
            win.destroy()

        ttk.Button(bb, text=t("Để sau"), command=close).pack(side="right")
        ttk.Button(bb, text=t("Cập nhật ngay") if updater.can_install(rel) else t("Mở trang tải về"), command=go,
                   style="Accent.TButton" if sv_ttk else "TButton").pack(side="right", padx=(0, 8))
        win.protocol("WM_DELETE_WINDOW", close)
        win.bind("<Escape>", lambda e: close())
        _dark_title_bar(win, bool(self.dark_var.get()) and sv_ttk is not None)

    def desktop_shortcut(self):
        try:
            p = create_shortcut(None)
            messagebox.showinfo(APP_TITLE, t("Đã tạo lối tắt có icon:\n{p}", p=p))
        except Exception as exc:
            messagebox.showerror(APP_TITLE, t("Không tạo được lối tắt:\n{e}", e=exc))

    def draw_welcome(self):
        """Màn hình chờ trong khung xem khi chưa có file."""
        cv = self.preview
        cv.delete("all")
        w, h = max(cv.winfo_width(), 400), max(cv.winfo_height(), 300)
        if self.icon_img:
            self.welcome_icon = self.icon_img.subsample(2)
            cv.create_image(w / 2, h / 2 - 70, image=self.welcome_icon, tags="welcome")
        cv.create_text(w / 2, h / 2 + 30, text=t("Kéo thả file PDF / JWW / DXF vào cửa sổ"),
                       fill=self.colors["text"], font=(FONT, 14, "bold"), tags="welcome")
        cv.create_text(w / 2, h / 2 + 60, text=t("hoặc bấm ＋ File (Ctrl+O)  ·  F1: phím tắt"),
                       fill=self.colors["muted"], font=(FONT, 10), tags="welcome")

    # ------------------------------------------------------------------ báo lỗi (gửi cho người phát triển)
    def on_tk_error(self, exc_type, exc, tb):
        """Lỗi trong một lệnh của giao diện (bấm nút, menu…): ghi lại, hỏi gửi báo lỗi."""
        traceback.print_exception(exc_type, exc, tb)
        bugreport.unexpected(exc_type, exc, tb, "giao diện")

    def on_bug(self, summary: str):
        self.bug_count += 1
        self.write(t("✘ Lỗi ngoài dự kiến: {s}", s=summary), "err")
        self.write("   " + t("Bấm ⚠ Báo lỗi (góc trên bên phải) để gửi cho người phát triển."), "warn")
        self.refresh_bug_button()
        if self.bug_asked or self.bug_dlg is not None:
            return
        self.bug_asked = True                     # chỉ hỏi lần đầu trong phiên
        if messagebox.askyesno(APP_TITLE, t("Chương trình vừa gặp lỗi ngoài dự kiến:\n{s}\n\nGửi báo lỗi cho người "
                                            "phát triển để được sửa?", s=summary[:300])):
            self.show_report()

    def refresh_bug_button(self):
        btn = getattr(self, "bug_btn", None)
        if btn is None or self.bug_shown or not self.bug_count:
            return
        btn.pack(side="right", padx=(12, 0))
        self.bug_shown = True

    def open_log_dir(self):
        bugreport.LOG_DIR.mkdir(parents=True, exist_ok=True)
        self.open_file(bugreport.LOG_DIR)

    def reveal(self, path: Path):
        """Mở Explorer, chọn sẵn file."""
        try:
            subprocess.Popen(["explorer", "/select,", str(path)])
        except OSError:
            self.open_file(path.parent)

    def bug_context(self):
        """Tình trạng chương trình gửi kèm báo lỗi (tên file, không có đường dẫn)."""
        cur = self.current
        bugreport.context.update(
            version=APP_VERSION, lang=i18n.lang(),
            file=f"{cur.name} ({_size(cur.stat().st_size)})" if cur and cur.exists() else "",
            page=self.current_page + 1 if cur else "",
            view=self.view_var.get(), files=len(self.files),
            output=self.ver_var.get(), scale=self.scale_var.get(),
            running=self.running, dark=bool(self.dark_var.get()),
            screen=f"{self.root.winfo_screenwidth()}x{self.root.winfo_screenheight()}",
            window=f"{self.root.winfo_width()}x{self.root.winfo_height()}",
            update=self.update_rel.version if self.update_rel else "")

    def show_report(self):
        if self.bug_dlg is not None:
            try:
                self.bug_dlg.lift()
                return
            except tk.TclError:
                self.bug_dlg = None
        shot = None
        try:                                       # chụp cửa sổ chương trình trước khi mở hộp thoại
            self.root.update_idletasks()
            shot = bugreport.capture_window(int(self.root.wm_frame(), 16))
        except (tk.TclError, ValueError):
            pass
        self.bug_context()
        rid = bugreport.new_id()
        state = bugreport.load_state()
        log = bugreport.error_log()
        n_err = bugreport.error_count(log)
        cur = self.current if self.current and self.current.exists() else None
        cur_size = cur.stat().st_size if cur else 0

        win = self.bug_dlg = tk.Toplevel(self.root)
        win.title(t("Gửi báo lỗi"))
        win.transient(self.root)
        win.resizable(False, False)
        frm = ttk.Frame(win, padding=20)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text=t("Gửi báo lỗi"), style="Title.TLabel").pack(anchor="w")
        ttk.Label(frm, text=t("Báo cáo được gửi riêng cho người phát triển để sửa lỗi. Khi có bản sửa, chương trình "
                              "sẽ báo và tự cập nhật."), style="Muted.TLabel", wraplength=540,
                  justify="left").pack(anchor="w")
        if self.update_rel is not None:
            row = ttk.Frame(frm)
            row.pack(fill="x", pady=(10, 0))
            ttk.Label(row, text="⬆ " + t("Đã có bản mới v{v} – có thể lỗi này đã được sửa.", v=self.update_rel.version),
                      foreground=self.colors["warn"]).pack(side="left")
            ttk.Button(row, text=t("Cập nhật trước"), command=lambda: (close(), self.show_update())).pack(side="right")
        ttk.Label(frm, text=t("Mô tả lỗi: bạn đã làm gì, chương trình báo gì, bạn mong muốn thế nào?")).pack(
            anchor="w", pady=(12, 4))
        desc = tk.Text(frm, width=72, height=7, wrap="word", relief="flat", font=(FONT, 10), padx=8, pady=6,
                       background=self.colors["field"], foreground=self.colors["text"],
                       insertbackground=self.colors["text"], highlightthickness=1,
                       highlightbackground=self.colors["border"], highlightcolor=self.colors["accent"])
        desc.pack(fill="x")
        name_var = tk.StringVar(value=state.get("name", ""))
        nr = ttk.Frame(frm)
        nr.pack(fill="x", pady=(10, 0))
        ttk.Label(nr, text=t("Tên của bạn (để hỏi lại, không bắt buộc):")).pack(side="left")
        ttk.Entry(nr, textvariable=name_var, width=28).pack(side="left", padx=(8, 0), fill="x", expand=True)

        log_var = tk.BooleanVar(value=True)
        shot_var = tk.BooleanVar(value=shot is not None)
        file_var = tk.BooleanVar(value=False)
        opts = ttk.Frame(frm)
        opts.pack(fill="x", pady=(10, 0))
        ttk.Checkbutton(opts, variable=log_var,
                        text=t("Kèm nhật ký lỗi ({n} lỗi gần đây)", n=n_err) if n_err else
                        t("Kèm nhật ký lỗi (chưa ghi lỗi nào)")).pack(anchor="w")
        ttk.Checkbutton(opts, variable=shot_var, text=t("Kèm ảnh chụp cửa sổ chương trình"),
                        state="normal" if shot else "disabled").pack(anchor="w")
        if cur is None:
            ftext, fstate = t("Kèm file đang xem (chưa mở file nào)"), "disabled"
        elif cur_size > bugreport.ATTACH_MAX:
            ftext, fstate = t("Kèm file đang xem: {f} – quá lớn ({size})", f=cur.name, size=_size(cur_size)), \
                "disabled"
        else:
            ftext, fstate = t("Kèm file đang xem: {f} ({size}) – giúp tìm lỗi nhanh hơn", f=cur.name,
                              size=_size(cur_size)), "normal"
        ttk.Checkbutton(opts, variable=file_var, text=ftext, state=fstate).pack(anchor="w")

        def make():
            name = name_var.get().strip()
            if name != state.get("name", ""):
                st = bugreport.load_state()
                st["name"] = name
                bugreport.save_state(st)
            app_log = "\n".join(m for m, _, _ in self.log_lines[-400:])
            return bugreport.build(desc.get("1.0", "end"), name, include_log=log_var.get(),
                                   screenshot=shot if shot_var.get() else None,
                                   files=[cur] if cur and file_var.get() else [], app_log=app_log, rid=rid)

        def preview():
            rep = make()
            pv = tk.Toplevel(win)
            pv.title(t("Nội dung sẽ gửi"))
            pv.transient(win)
            box = tk.Text(pv, width=100, height=30, wrap="none", font=("Consolas", 9), padx=8, pady=6,
                          background=self.colors["field"], foreground=self.colors["text"])
            sb = ttk.Scrollbar(pv, orient="vertical", command=box.yview)
            box.configure(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y")
            box.pack(fill="both", expand=True)
            import zipfile as _zf, io as _io
            names = _zf.ZipFile(_io.BytesIO(rep["zip"])).namelist()
            box.insert("1.0", rep["text"] + "\n\n" + t("Các file trong báo cáo: {f}", f=", ".join(names)) +
                       ("\n\n--- errors.log ---\n" + bugreport.scrub(bugreport.error_log()) if log_var.get() else ""))
            box.configure(state="disabled")
            pv.bind("<Escape>", lambda e: pv.destroy())
            _dark_title_bar(pv, bool(self.dark_var.get()) and sv_ttk is not None)

        link = ttk.Label(frm, text=t("Xem nội dung sẽ gửi"), style="Muted.TLabel", cursor="hand2",
                         font=(FONT, 9, "underline"))
        link.pack(anchor="w", pady=(8, 0))
        link.bind("<Button-1>", lambda e: preview())
        ttk.Label(frm, style="Hint.TLabel", wraplength=540, justify="left",
                  text=t("Tên đăng nhập, tên máy trong đường dẫn được ẩn đi. Mã báo lỗi: {id}", id=rid)).pack(
            anchor="w", pady=(8, 0))
        bb = ttk.Frame(frm)
        bb.pack(fill="x", pady=(16, 0))

        def close():
            self.bug_dlg = None
            win.destroy()

        def save_as():
            rep = make()
            out = filedialog.asksaveasfilename(parent=win, title=t("Lưu báo cáo lỗi"), defaultextension=".zip",
                                               initialdir=str(Path.home() / "Desktop"),
                                               initialfile=f"ZCAD-bao-loi-{rid}.zip",
                                               filetypes=[("ZIP", "*.zip")])
            if not out:
                return
            path = bugreport.save_zip(rep, Path(out).parent)
            if Path(out).name != path.name:
                path = path.replace(Path(out))
            close()
            self.write(t("Đã lưu báo cáo lỗi {id}: {f}", id=rid, f=path.name), "ok", path)
            self.reveal(path)

        def send():
            rep = make()
            for w in bb.winfo_children():
                w.configure(state="disabled")
            win.configure(cursor="watch")
            self.status.set(t("Đang gửi báo lỗi {id}…", id=rid))

            def work():
                try:
                    self.events.put(("bug_sent", rep, bugreport.send(rep), None))
                except Exception as exc:
                    self.events.put(("bug_sent", rep, None, str(exc)))
            threading.Thread(target=work, daemon=True).start()

        ttk.Button(bb, text=t("Huỷ"), command=close).pack(side="right")
        ttk.Button(bb, text=t("Lưu ra file…"), command=save_as).pack(side="right", padx=(0, 8))
        ttk.Button(bb, text=t("Gửi báo lỗi"), command=send,
                   style="Accent.TButton" if sv_ttk else "TButton").pack(side="right", padx=(0, 8))
        win.protocol("WM_DELETE_WINDOW", close)
        win.bind("<Escape>", lambda e: close())
        _dark_title_bar(win, bool(self.dark_var.get()) and sv_ttk is not None)
        desc.focus_set()

    def on_bug_sent(self, rep: dict, rid, err):
        self.status.set("")
        dlg, self.bug_dlg = self.bug_dlg, None
        if dlg is not None:
            try:
                dlg.destroy()
            except tk.TclError:
                pass
        if err is None:
            self.write(t("Đã gửi báo lỗi {id} cho người phát triển.", id=rid), "ok")
            messagebox.showinfo(APP_TITLE, t("Đã gửi báo lỗi {id}. Cảm ơn bạn!\nKhi lỗi được sửa, chương trình sẽ báo và "
                                             "tự cập nhật bản mới.", id=rid))
            return
        self.write(t("Không gửi được báo lỗi: {e}", e=err), "err")
        if messagebox.askyesno(APP_TITLE, t("Không gửi được báo lỗi: {e}\n\nLưu báo cáo thành file trên Desktop để "
                                            "gửi tay (email, Zalo…)?", e=err)):
            path = bugreport.save_zip(rep)
            self.write(t("Đã lưu báo cáo lỗi {id}: {f}", id=rep["id"], f=path.name), "ok", path)
            self.reveal(path)

    # ------------------------------------------------------------------ file
    def add(self, paths):
        paths = list(paths)
        if paths:
            self.remember(paths)
        for p in collect_pdfs(paths):
            if p in self.files:
                continue
            if p.suffix.lower() == ".pdf":
                try:
                    with pymupdf.open(p) as d:
                        locked = d.needs_pass              # chưa nhập mật khẩu thì không đọc trang (MuPDF hỏng đối tượng)
                        n = 0 if locked else d.page_count
                    if locked:
                        p = self.unlock_copy(p)
                        if p is None or p in self.files:
                            continue
                        with pymupdf.open(p) as d:
                            n = d.page_count
                except Exception as exc:
                    self.write(f"✘ {p.name}: {exc}", "err")
                    continue
                self.page_count[p] = n
                self.pages[p] = [tk.BooleanVar(value=True) for _ in range(n)]
                self.page_titles[p] = [""] * n
            self.files.append(p)
        self.refresh()
        if self.files and self.current is None:
            self.tree.selection_set("0")
            self.on_select_file()

    def refresh(self):
        sel = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        for i, p in enumerate(self.files):
            n = self.page_count.get(p)
            pages = f"{sum(v.get() for v in self.pages[p])}/{n}" if n else t("cả file")
            self.tree.insert("", "end", iid=str(i), values=(p.name, p.suffix[1:].upper(), pages))
        if self.current in self.files and not sel:
            sel = (str(self.files.index(self.current)),)
        keep = [i for i in sel if self.tree.exists(i)]
        if keep:
            self.tree.selection_set(keep)
        if self.files:
            self.empty_hint.place_forget()
        else:
            self.empty_hint.place(relx=0.5, rely=0.55, anchor="center")
        self.status.set(t("{n} file", n=len(self.files)) if self.files
                        else t("Thêm file PDF / JWW / DXF để bắt đầu."))
        self.update_run_label()

    def update_run_label(self):
        if self.running:                         # đang chạy: nút là "Dừng"
            return
        n_pages = sum(sum(v.get() for v in self.pages[p]) for p in self.files if p in self.pages)
        n_jww = sum(1 for p in self.files if p.suffix.lower() == ".jww")
        n_dxf = sum(1 for p in self.files if p.suffix.lower() == ".dxf")
        # PDF -> JWW hoặc DXF theo lựa chọn; file JWW luôn ra DXF, file DXF luôn ra JWW
        parts = [(t("{n} trang PDF", n=n_pages), "JWW" if self.ver_var.get() == OUTPUT_JWW else "DXF"),
                 (t("{n} file JWW", n=n_jww), "DXF"), (t("{n} file DXF", n=n_dxf), "JWW")]
        parts = [p for p, n in zip(parts, (n_pages, n_jww, n_dxf)) if n]
        if len(parts) == 1:
            text = t("▶  Chuyển {what} sang {target}", what=parts[0][0], target=parts[0][1])
        elif parts:
            text = t("▶  Chuyển {what}", what=" + ".join(f"{w} → {tg}" for w, tg in parts))
        else:
            text = t("▶  Chuyển")
        self.btn_run.configure(text=text)

    def on_drop(self, e):
        """File/thư mục kéo thả vào cửa sổ."""
        n = len(self.files)
        self.add(self.root.tk.splitlist(e.data))
        if len(self.files) == n:
            self.status.set(t("Không có file PDF / JWW / DXF nào trong những gì vừa thả vào."))
        return e.action

    def add_files(self):
        self.add(filedialog.askopenfilenames(
            title=t("Chọn file"), filetypes=[("PDF, JWW, DXF", "*.pdf *.jww *.dxf"), ("PDF", "*.pdf"),
                                            ("JWW", "*.jww"), ("DXF", "*.dxf")]))

    def add_folder(self):
        d = filedialog.askdirectory(title=t("Chọn thư mục"))
        if d:
            self.add([d])

    def remove_sel(self):
        for i in sorted((int(x) for x in self.tree.selection()), reverse=True):
            p = self.files.pop(i)
            for d in (self.pages, self.page_count, self.page_scales, self.page_titles, self.factors):
                d.pop(p, None)
            if p == self.current:
                self.current = None
        self.tree.selection_set(())
        self.refresh()
        self.show_pages()

    def clear(self):
        for d in (self.files, self.pages, self.page_count, self.page_scales, self.page_titles, self.factors):
            d.clear()
        self.current = None
        self.refresh()
        self.show_pages()

    def on_select_file(self):
        sel = self.tree.selection()
        if not sel:
            return
        p = self.files[int(sel[0])]
        if p != self.current:
            self.current = p
            self.current_page = 0
            self.show_pages()

    # ------------------------------------------------------------------ trang
    def show_pages(self):
        for w in self.thumb_frame.winfo_children():
            w.destroy()
        self.thumbs.clear()
        self.cells, self.page_checks, self.captions = [], [], []
        self.token += 1
        p = self.current
        self.update_jw_button()
        self.preview.delete("welcome")
        if p is None:
            self.sel_label.set("")
            self.page_title.set("")
            self.page_pos.set("– / –")
            self.pdfview.deactivate()
            self.draw_welcome()
            return
        if p not in self.pages:          # JWW/DXF: một "trang", vẽ lại như màn hình Jw_cad để xem / đo
            self.sel_label.set(t("File JWW/DXF – chuyển cả file"))
            self.page_title.set(p.name)
            self.page_pos.set("1 / 1")
            if self.jw_view_var.get() and JwEmbed.available():
                self.show_jw(p)
            else:
                self.hide_jw()
                self.show_cad(p)
            return
        self.hide_jw()
        n = self.page_count[p]
        self.update_sel_label()
        c = self.colors
        for i in range(n):
            cell = ttk.Frame(self.thumb_frame, padding=(3, 5))
            cell.grid(row=i, column=0, sticky="ew")
            img = tk.Label(cell, text=t("trang {n}", n=i + 1), background="white", foreground="#888",
                           width=THUMB_W // 8, height=6, borderwidth=0, highlightthickness=1,
                           highlightbackground=c["border"], cursor="hand2")
            img.pack()
            chk = ttk.Checkbutton(cell, text=self.page_label(p, i), variable=self.pages[p][i],
                                  command=self.on_page_toggle)
            chk.pack(pady=(3, 0))
            cap = ttk.Label(cell, text=self.page_titles[p][i], style="Hint.TLabel", wraplength=THUMB_W,
                            justify="center")
            cap.pack()
            for w in (cell, img, chk, cap):
                w.bind("<MouseWheel>", self._thumb_wheel)
            img.bind("<Button-1>", lambda e, i=i: self.goto_page(i))
            cap.bind("<Button-1>", lambda e, i=i: self.goto_page(i))
            self.cells.append(img)
            self.page_checks.append(chk)
            self.captions.append(cap)
        token = self.token
        threading.Thread(target=self.load_thumbs, args=(p, n, token), daemon=True).start()
        self.goto_page(min(self.current_page, n - 1))

    def load_thumbs(self, p: Path, n: int, token: int):
        """Ảnh thu nhỏ rồi tên bản vẽ (khung tên) của từng trang, chạy nền."""
        try:
            with pymupdf.open(p) as doc:
                for i in range(n):
                    if token != self.token:
                        return
                    page = doc[i]
                    z = THUMB_W / page.rect.width
                    png = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False).tobytes("png")
                    self.events.put(("thumb", token, i, png))
                for i in range(n):
                    if token != self.token:
                        return
                    if self.page_titles.get(p, [""] * n)[i]:
                        continue
                    page = doc[i]                              # mỗi lần doc[i] là một đối tượng trang mới
                    if self.use_ocr:
                        ocr.attach(page, source=p)            # chữ đã thành nét: đọc khung tên bằng OCR
                    number, title = refine.drawing_title(page)
                    self.events.put(("title", token, p, i, "  ".join(x for x in (number, title) if x)))
        except Exception as exc:
            bugreport.note(exc, "đọc tên trang")
            self.events.put(("log", f"✘ {p.name}: {exc}", "err"))

    def highlight_thumbs(self):
        c = getattr(self, "colors", LIGHT)
        for j, cell in enumerate(getattr(self, "cells", [])):
            sel = j == self.current_page
            cell.configure(highlightbackground=c["accent"] if sel else c["border"], highlightthickness=3 if sel else 1)

    def on_page_toggle(self):
        self.update_sel_label()
        self.refresh()

    def update_sel_label(self):
        p = self.current
        if p in self.pages:
            k = sum(v.get() for v in self.pages[p])
            self.sel_label.set(t("Đã chọn {k}/{n} trang", k=k, n=len(self.pages[p])))

    def select_pages(self, value: bool):
        if self.current in self.pages:
            for v in self.pages[self.current]:
                v.set(value)
            self.on_page_toggle()

    def step_page(self, d: int):
        p = self.current
        if p in self.page_count:
            i = min(max(self.current_page + d, 0), self.page_count[p] - 1)
            if i != self.current_page:
                self.goto_page(i)
                self.see_thumb(i)

    def see_thumb(self, i: int):
        """Cuộn cột ảnh thu nhỏ cho thấy trang i."""
        n = self.page_count.get(self.current, 0)
        if n:
            top, bottom = self.thumb_canvas.yview()
            if not top <= (i + 0.5) / n <= bottom:
                self.thumb_canvas.yview_moveto(max(0.0, i / n - (bottom - top) / 3))

    # ------------------------------------------------------------------ thiết lập
    def setting_vars(self) -> dict[str, tk.Variable]:
        return {"out": self.out_var, "output": self.ver_var, "font": self.font_var,
                "pens": self.pens_var, "template": self.template_var,
                "dark": self.dark_var, "jw_view": self.jw_view_var, "auto_update": self.auto_update_var,
                **{f"opt_{k}": v for k, v in self.vars.items()}}

    def load_settings(self):
        data = _read_settings()
        self.recent = [r for r in data.get("recent", []) if isinstance(r, str)][:10]
        self.update_recent_menu()
        for key, var in self.setting_vars().items():
            if key in data:
                try:
                    var.set(data[key])
                except tk.TclError:
                    pass
        self.ver_var.set(output_label(self.ver_var.get()))
        scale = str(data.get("scale", ""))
        self.scale_var.set(t(AUTO_SCALE) if scale.strip().lower() in AUTO_WORDS else scale)
        layer = str(data.get("layer", "kind"))
        code = next((c for c, label in LAYER_MODES
                     if layer in (c, label) or any(layer == i18n.translate(label, x) for x in i18n.LANGS)), "kind")
        self.layer_var.set(t(dict(LAYER_MODES)[code]))
        code = data.get("trans_lang")
        self.trans_lang_var.set(translate.lang_label(code if code in translate.LANGUAGES else "vi"))
        prefs = data.get("jww_print")
        self.print_prefs = prefs if isinstance(prefs, dict) else {}
        try:
            self.update_checked = float(data.get("update_checked", 0))
        except (TypeError, ValueError):
            self.update_checked = 0.0

    def save_settings(self):
        try:
            SETTINGS.parent.mkdir(parents=True, exist_ok=True)
            data = {k: v.get() for k, v in self.setting_vars().items()}
            raw = self.scale_var.get().strip()
            data["scale"] = "auto" if raw.lower() in AUTO_WORDS or raw == t(AUTO_SCALE) else raw
            data["layer"] = self.layer_code()
            data["trans_lang"] = self.trans_lang_code()
            data["lang"] = i18n.lang()
            data["recent"] = self.recent
            data["jww_print"] = self.print_prefs
            data["update_checked"] = self.update_checked
            SETTINGS.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    def on_close(self):
        if self.running and not messagebox.askyesno(APP_TITLE, t("Đang chuyển đổi. Dừng lại và thoát?")):
            return
        self.cancel.set()
        self.save_settings()
        if self.update_stage is not None and (self.update_restart or self.auto_update_var.get()):
            try:                              # chờ chương trình đóng hẳn rồi chép bản mới (và mở lại nếu cần)
                updater.apply(self.update_stage, restart=self.update_restart)
            except Exception:
                pass
        self.pdfview.close()
        if self.jw:
            self.jw.close()
        shutil.rmtree(self.cad_dir, ignore_errors=True)
        self.root.destroy()

    def remember(self, paths):
        for p in paths:
            s = str(Path(p))
            if s in self.recent:
                self.recent.remove(s)
            self.recent.insert(0, s)
        del self.recent[10:]
        self.update_recent_menu()

    def update_recent_menu(self):
        m = self.recent_menu
        m.delete(0, "end")
        if not self.recent:
            m.add_command(label=t("(trống)"), state="disabled")
            return
        for s in self.recent:
            m.add_command(label=s if len(s) < 90 else "…" + s[-88:], command=lambda s=s: self.open_recent(s))
        m.add_separator()
        m.add_command(label=t("Xoá danh sách"), command=lambda: (self.recent.clear(), self.update_recent_menu()))

    def open_recent(self, s: str):
        if not Path(s).exists():
            messagebox.showwarning(APP_TITLE, t("Không còn file/thư mục:\n{p}", p=s))
            self.recent.remove(s)
            self.update_recent_menu()
            return
        self.add([s])

    def pick_template(self):
        f = filedialog.askopenfilename(title=t("Chọn file JWW mẫu"), filetypes=[("JWW", "*.jww")])
        if not f:
            return
        try:
            load_template(f)
        except Exception as exc:
            messagebox.showerror(APP_TITLE, t("Không đọc được file JWW mẫu:\n{e}", e=exc))
            return
        self.template_var.set(f)

    def on_measure_mode(self):
        self.pdfview.set_measure(self.measure_var.get(), self.mode_code())

    def export_measures(self):
        if not self.pdfview.measures:
            messagebox.showinfo(APP_TITLE, t("Chưa có số đo nào trên trang này."))
            return
        stem = f"{self.current.stem}_p{self.current_page + 1}_so_do" if self.current else "so_do"
        path = filedialog.asksaveasfilename(title=t("Lưu số đo"), defaultextension=".csv", initialfile=stem,
                                            filetypes=[("CSV (Excel)", "*.csv")])
        if path:
            self.pdfview.export_measures(path)
            self.write(t("✔ Đã lưu {n} số đo: {p}", n=len(self.pdfview.measures), p=path), "ok", Path(path))

    def page_label(self, p: Path, i: int) -> str:
        fixed = self.effective_scale(p, i)
        if not fixed:
            return t("Trang {n}", n=i + 1)
        return t("Trang {n}", n=i + 1) + f"  · 1/{fixed[0]:g}" + (f" ×{fixed[1]:.3f}" if fixed[1] else "")

    # ------------------------------------------------------------------ tỉ lệ riêng từng trang
    def set_page_scale(self, value: tuple | None):
        p, i = self.current, self.current_page
        scales = self.page_scales.setdefault(p, {})
        if value is None:
            scales.pop(i, None)
        else:
            scales[i] = value
        if i < len(self.page_checks):
            self.page_checks[i].configure(text=self.page_label(p, i))
        self.pdfview.refresh_scale()

    def effective_scale(self, path: Path, pno: int) -> tuple | None:
        """Tỉ lệ đặt riêng của trang (N, hiệu chỉnh | None), kèm hệ số in của file nếu có."""
        if path in self.cad_scale:                       # trang vẽ lại từ JWW: tỉ lệ ghi trong file, không hiệu chỉnh
            return self.cad_scale[path], 1.0
        fixed = self.page_scales.get(path, {}).get(pno)
        f = self.factors.get(path)
        if not f or (fixed and fixed[1]):
            return fixed
        n = fixed[0] if fixed else self.global_scale()
        return (n, f) if n else None

    def refresh_page_labels(self):
        p = self.current
        for i, chk in enumerate(self.page_checks):
            chk.configure(text=self.page_label(p, i))

    def scale_from_measure(self):
        if self.current not in self.page_count:
            return
        paper = self.pdfview.last_measure_mm()
        if not paper:
            messagebox.showinfo(APP_TITLE, t("Bật 📏 Đo khoảng cách và đo một đoạn đã biết chiều dài thật "
                                             "(ví dụ khoảng cách hai trục, hoặc một kích thước có ghi số) trước."))
            return
        real = simpledialog.askfloat(APP_TITLE, t("Đoạn vừa đo dài {p} mm trên giấy.\n\nChiều dài thật của đoạn "
                                                  "này (mm):", p=f"{paper:.2f}"), parent=self.root, minvalue=0.001)
        if not real:
            return
        p, i = self.current, self.current_page
        own = self.page_scales.get(p, {}).get(i)
        n = own[0] if own else self.global_scale()
        calib = real / paper / n if n else 0.0
        if n and 0.2 <= calib <= 5:
            # trang đã có tỉ lệ (ghi trong khung tên): giữ tỉ lệ đó, phần lệch là do PDF in thu nhỏ/phóng to
            if messagebox.askyesno(APP_TITLE, t("Trang {p} có tỉ lệ 1/{n}: bản in lệch ×{c} so với tỉ lệ đó.\n\n"
                                                "Áp dụng hệ số ×{c} cho mọi trang của file này?\n"
                                                "(Có = mọi trang có tỉ lệ; Không = chỉ trang này)",
                                                p=i + 1, n=f"{n:g}", c=f"{calib:.4f}")):
                self.factors[p] = calib
                self.page_scales.setdefault(p, {})[i] = (n, None)      # tỉ lệ của trang, hệ số lấy theo file
                self.refresh_page_labels()
                self.pdfview.refresh_scale()
                self.write(t("Hệ số in ×{c} cho mọi trang của {name} (đo {paper} mm giấy = {real} mm thật ở 1/{n}).",
                             c=f"{calib:.4f}", name=p.name, paper=f"{paper:.2f}", real=f"{real:,.0f}", n=f"{n:g}"),
                           "ok")
                return
        else:
            n, calib = refine.scale_from_measure(paper, real)
        self.set_page_scale((n, calib))
        self.write(t("Trang {p}: đặt tỉ lệ 1/{n} ×{c} theo số đo ({paper} mm giấy = {real} mm thật).",
                     p=i + 1, n=f"{n:g}", c=f"{calib:.4f}", paper=f"{paper:.2f}", real=f"{real:,.0f}"), "ok")

    def ask_page_scale(self):
        if self.current not in self.page_count:
            return
        cur = self.page_scales.get(self.current, {}).get(self.current_page)
        raw = simpledialog.askstring(APP_TITLE, t("Tỉ lệ 1 : N riêng cho trang {p}\n(để trống = dùng tỉ lệ chung / "
                                                  "tự nhận)\n\nNhiều trang một lần: 1=40, 2-6=30, 7=5",
                                                  p=self.current_page + 1),
                                     initialvalue=f"{cur[0]:g}" if cur else "", parent=self.root)
        if raw is None:
            return
        if "=" in raw:                       # nhiều trang: "1=40, 2-6=30, 7=5" (như ghi trong khung tên)
            p, n_pages = self.current, self.page_count[self.current]
            spec = {i: n for i, n in parse_page_scales(raw).items() if 0 <= i < n_pages}
            if not spec:
                messagebox.showerror(APP_TITLE, t("Tỉ lệ phải là số dương, ví dụ 50 hoặc 1/200."))
                return
            scales = self.page_scales.setdefault(p, {})
            for i, n in spec.items():
                scales[i] = (n, None)
            self.refresh_page_labels()
            self.pdfview.refresh_scale()
            self.write(t("Đặt tỉ lệ cho {k} trang: {spec}", k=len(spec), spec=raw.strip()), "ok")
            return
        raw = raw.strip().replace(",", ".").replace(":", "/").split("/")[-1].strip()
        if not raw:
            self.set_page_scale(None)
            return
        try:
            n = float(raw)
            if n <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror(APP_TITLE, t("Tỉ lệ phải là số dương, ví dụ 50 hoặc 1/200."))
            return
        self.set_page_scale((n, None))

    def goto_page(self, i: int):
        self.current_page = i
        self.highlight_thumbs()
        p = self.current
        if p in self.page_count:
            self.page_pos.set(f"{i + 1} / {self.page_count[p]}")
            self.goto_page_title()
        self.show_preview()

    def goto_page_title(self):
        p, i = self.current, self.current_page
        if p in self.page_count:
            title = self.page_titles[p][i]
            self.page_title.set(t("{name}  —  trang {n}", name=p.name, n=i + 1) + (f"  ·  {title}" if title else ""))

    # ------------------------------------------------------------------ xem trước
    def show_preview(self, delay: bool = False):
        if delay:                     # gom các lần đổi kích thước cửa sổ
            if getattr(self, "_resize_job", None):
                self.root.after_cancel(self._resize_job)
            self._resize_job = self.root.after(300, self.show_preview)
            return
        p, i = self.current, self.current_page
        if p is None:
            self.draw_welcome()
            return
        if p not in self.page_count:
            return
        mode = self.view_var.get()
        if mode == "pdf":
            self.preview_key = None
            self.pdfview.show(p, i)     # phóng/di chuyển/đo nằm trong PdfView
            return
        if mode == "compare":
            if self.compare_file is None:
                self.pick_compare()
                return
            key = (p, i, self.compare_file)
            self.preview_key = key
            if key in self.align_cache:
                self.show_compare(key)
            else:
                self.preview_info.set(t("Đang tìm trang tương ứng trong bản cũ và căn hai trang cho trùng nhau…"))
                threading.Thread(target=self._align, args=(key,), daemon=True).start()
            return
        opts = self.options(silent=True)
        if not opts:
            return
        key = (p, i, repr(opts))        # kết quả phụ thuộc mọi tuỳ chọn (tỉ lệ, gộp nét…)
        self.preview_key = key
        if key in self.result_cache:
            self.show_result(key)
            return
        self.preview_info.set(t("Đang chuyển thử trang này để xem kết quả… (vài giây)"))
        threading.Thread(target=self._render_result, args=(key, p, i, opts), daemon=True).start()

    # ------------------------------------------------------------------ so sánh bản sửa đổi
    def pick_compare(self):
        f = filedialog.askopenfilename(title=t("Chọn PDF bản cũ để so sánh"), filetypes=[("PDF", "*.pdf")])
        if not f:
            if self.view_var.get() == "compare" and self.compare_file is None:
                self.set_view("pdf")
            return
        self.compare_file = Path(f)
        self.set_view("compare")

    def match_page(self, p: Path, i: int, old: Path) -> tuple[int, str]:
        """Trang của bản cũ ứng với trang i: cùng số + tên bản vẽ trong khung tên, rồi cùng tên, rồi cùng số trang."""
        def title_of(page, source):
            if self.use_ocr:
                ocr.attach(page, source=source)      # chữ đã thành nét: đọc khung tên bằng OCR
            return refine.drawing_title(page)

        with pymupdf.open(p) as d:
            title = title_of(d[i], p)
        if old not in self.old_titles:
            with pymupdf.open(old) as d:
                self.old_titles[old] = [title_of(pg, old) for pg in d]
        titles = self.old_titles[old]
        if title[1]:
            for j, ti in enumerate(titles):
                if ti == title:
                    return j, "cùng số và tên bản vẽ"
            for j, ti in enumerate(titles):
                if ti[1] == title[1]:
                    return j, "cùng tên bản vẽ"
        return min(i, len(titles) - 1), "cùng số trang"

    def _align(self, key):
        p, i, old = key
        try:
            j, how = self.match_page(p, i, old)
            shift = align_pages(p, i, old, j)
            self.events.put(("aligned", key, (j, shift, how)))
        except Exception as exc:
            bugreport.note(exc, "so sánh với bản cũ")
            self.events.put(("preview_err", key, str(exc)))

    def show_compare(self, key):
        p, i, old = key
        j, (dx, dy), how = self.align_cache[key]
        mm = 25.4 / 72
        caption = t("So sánh với {name} trang {j} ({how}; dời {dx}, {dy} mm) — đỏ = chỉ bản này có, "
                    "xanh = chỉ bản cũ có, xám = giống nhau", name=old.name, j=j + 1, how=t(how),
                    dx=f"{dx * mm:.1f}", dy=f"{dy * mm:.1f}")
        self.pdfview.show(p, i, compare=(old, j, (dx, dy)), caption=caption)

    # ------------------------------------------------------------------ xem file JWW / DXF bằng chính Jw_cad
    def show_jw(self, p: Path):
        self.pdfview.deactivate()
        self.jw_host.place(in_=self.preview, x=0, y=0, relwidth=1, relheight=1)
        self.jw_host.lift()
        self.jw.open(p)

    def hide_jw(self):
        if self.jw and self.jw.active:
            self.jw.close()
        if self.jw_host.winfo_manager():
            self.jw_host.place_forget()

    def on_jw_toggle(self):
        if self.current is not None and self.current not in self.pages:
            self.show_pages()
        elif self.jw_view_var.get():
            self.preview_info.set(t("Chọn một file JWW / DXF trong danh sách để xem bằng Jw_cad."))

    def on_jw_state(self, state: str, path: Path):
        if path != self.current:
            return
        if state == "loading":
            self.preview_info.set(t("Đang mở {name} bằng Jw_cad…", name=path.name))
        elif state == "shown":
            self.preview_info.set(t("Đang xem bằng Jw_cad: {name} – dùng chuột, phím tắt và các nút của Jw_cad "
                                    "(không có thanh menu). Bỏ chọn ▣ để quay về khung xem của chương trình.",
                                    name=path.name))
        elif state == "failed":
            self.hide_jw()
            self.show_cad(path)
            self.root.after(100, lambda: self.preview_info.set(
                t("Không mở được Jw_cad – xem bằng khung xem của chương trình.")))

    # ------------------------------------------------------------------ Google Dịch
    def trans_lang_code(self) -> str:
        v = self.trans_lang_var.get()
        return next((c for c in translate.LANGS if v in (c, translate.lang_label(c), translate.LANGUAGES[c][1])),
                    "vi")

    def toggle_translation(self):
        """Nút 文A Dịch (người dùng bấm): bật = dịch trang đang xem và phủ bản dịch lên chữ Nhật; tắt = bỏ bản dịch."""
        pv = self.pdfview
        if self.trans_view_var.get() and pv.path is not None and pv.active:
            self.trans_page = (pv.path, pv.pno)
            self.request_translation()
        else:
            self.stop_translation()

    def stop_translation(self):
        """Tắt 文A Dịch, bỏ bản dịch đang phủ – không dịch gì thêm."""
        self.trans_view_var.set(False)
        self.trans_page = None
        if self.pdfview.trans is not None:
            self.pdfview.set_translations(None, None)

    def on_page_shown(self):
        """Khung xem vừa hiện một trang: cùng trang đã bấm dịch (phóng to, đổi chế độ xem) thì giữ bản dịch; trang
        khác thì tắt 文A Dịch – phần mềm không tự dịch, chỉ dịch khi bấm nút. Đang tìm chữ thì tô sáng các chỗ tìm thấy."""
        self.update_find_marks()
        pv = self.pdfview
        if not self.trans_view_var.get():
            if pv.trans is not None:
                pv.set_translations(None, None)
            return
        if pv.path is None or not pv.active or (pv.path, pv.pno) != self.trans_page:
            self.stop_translation()
            return
        self.request_translation(start=False)        # chỉ hiện lại bản đã dịch, không gửi đi dịch lại

    def request_translation(self, start: bool = True):
        """Dịch trang đã bấm 文A Dịch (trans_page) ở luồng nền, nhớ theo trang; đã dịch rồi thì hiện lại ngay.
        start=False: chỉ hiện bản đã có (vẽ lại trang), không bắt đầu dịch."""
        pv = self.pdfview
        if not self.trans_view_var.get() or pv.path is None or not pv.active or (pv.path, pv.pno) != self.trans_page:
            return
        lang = self.trans_lang_code()
        key = (pv.path, pv.pno, lang, translate.get(lang).stamp(), self.vars["ocr"].get())
        if key in self.trans_cache:
            self.show_translation(key, *self.trans_cache[key])
            return
        if start and key not in self.trans_pending:
            self.trans_pending.add(key)
            pv.info.set(t("Đang dịch chữ trên trang… (lần đầu cần Internet; trang chữ nét phải OCR trước)"))
            threading.Thread(target=self._translate_page, args=(key,), daemon=True).start()

    def _translate_page(self, key):
        path, pno, lang, _, use_ocr = key
        try:
            with pymupdf.open(path) as d:            # bản vẽ: từng dòng; trang tài liệu / scan: từng đoạn văn
                found, res, n = translate.translate_page(d[pno], lang, path, use_ocr)
            items = [dict(x0=f["view"].x0, y0=f["view"].y0, x1=f["view"].x1, y1=f["view"].y1, angle=f["angle"],
                          src=f["text"], dst=f["dst"], fs=f.get("fs"), bg=f.get("bg")) for f in found]
            self.events.put(("trans", key, items, n, res.local, res.online, res.error))
        except Exception as exc:
            bugreport.note(exc, "dịch trang")
            self.events.put(("trans", key, [], 0, 0, 0, str(exc)))

    def on_translated(self, key, items, n_found, n_local, n_online, error):
        self.trans_pending.discard(key)
        if n_found:
            note = t("Đã dịch {n}/{m} dòng chữ ({l} theo từ điển, {g} bằng Google Dịch). Rê chuột lên ô vàng để xem "
                     "chữ gốc; bỏ chọn 文A Dịch để tắt. Trang khác: bấm 文A Dịch để dịch.", n=len(items), m=n_found,
                     l=n_local, g=n_online)
        else:
            note = t("Trang này không có chữ tiếng Nhật để dịch.")
        if error:                              # lỗi mạng: không nhớ, lần sau dịch lại
            note = t("Không kết nối được Google Dịch ({e}).", e=error) + " " + note
        else:
            self.trans_cache[key] = (items, note)
        pv = self.pdfview
        if (self.trans_view_var.get() and pv.path is not None and key[:2] == (pv.path, pv.pno) == self.trans_page
                and key[2] == self.trans_lang_code()):
            self.show_translation(key, items, note)

    def show_translation(self, key, items, note):
        self.pdfview.set_translations(key[:2], items, note, family=translate.tk_family(key[2]))

    def edit_glossary(self):
        """Mở file từ điển riêng (tạo mới nếu chưa có) bằng trình soạn thảo mặc định."""
        lang = self.trans_lang_code()
        path = translate.user_glossary(lang)
        try:
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(translate.glossary_header(lang), encoding="utf-8")
            os.startfile(path)
        except OSError as exc:
            messagebox.showerror(APP_TITLE, str(exc))

    def save_translated_pdf(self):
        """Lưu bản PDF có bản dịch phủ lên chữ Nhật: các trang đã chọn của PDF, hoặc bản vẽ JWW / DXF đang xem."""
        p = self.current
        if p is None:
            messagebox.showinfo(APP_TITLE, t("Chọn một file trong danh sách trước."))
            return
        if p.suffix.lower() == ".pdf":
            src = p
            pages = [i for i, v in enumerate(self.pages.get(p, [])) if v.get()] or [self.current_page]
        else:
            view = self.cad_views.get(p)
            if not view:
                messagebox.showinfo(APP_TITLE, t("Đang vẽ file để xem – thử lại sau giây lát."))
                return
            src, pages = view[1], [0]
        lang = self.trans_lang_code()
        out = filedialog.asksaveasfilename(title=t("Lưu PDF đã dịch…"), defaultextension=".pdf",
                                           filetypes=[("PDF", "*.pdf")], initialdir=str(p.parent),
                                           initialfile=f"{p.stem}_{lang}.pdf")
        if not out:
            return
        out = Path(out)
        if out.resolve() == Path(src).resolve():
            messagebox.showerror(APP_TITLE, t("Không ghi đè lên file gốc – hãy chọn tên khác."))
            return
        self.status.set(t("Đang dịch {name}…", name=p.name))
        threading.Thread(target=self._save_translated, args=(src, pages, out, lang, self.vars["ocr"].get()),
                         daemon=True).start()

    def _save_translated(self, src, pages, out: Path, lang: str, use_ocr: bool):
        try:
            r = translate.translated_pdf(src, pages, out, lang, use_ocr,
                                         progress=lambda f, m: self.events.put(("progress", f, m)))
            res = r["result"]
            self.events.put(("logfile", t("Đã lưu PDF đã dịch: {f} – {n} dòng chữ, {p} trang.", f=out.name,
                                          n=r["lines"], p=r["pages"]), "ok", out))
            for line in translate.summary(res, translate.lang_name(lang)):
                self.events.put(("log", "    " + line, ""))
            for pg, msg in r["failed"]:
                self.events.put(("log", "    ⚠ " + t("Trang {p} lỗi, giữ nguyên bản gốc: {e}", p=pg, e=msg), "warn"))
            self.events.put(("progress", 1.0, t("Đã lưu PDF đã dịch: {f}", f=out.name)))
        except Exception as exc:
            bugreport.note(exc, "lưu PDF đã dịch")
            self.events.put(("log", t("Lỗi khi lưu PDF đã dịch: ") + str(exc), "err"))

    def translate_all(self):
        """Dịch mọi file PDF trong danh sách (các trang đã chọn) thành <tên>_<ngôn ngữ>.pdf ở thư mục xuất."""
        if self.running:
            return
        jobs = [(p, pages) for p, pages in self.jobs() if p.suffix.lower() == ".pdf"]
        if not jobs:
            messagebox.showinfo(APP_TITLE, t("Chưa có file PDF hoặc chưa chọn trang nào."))
            return
        lang = self.trans_lang_code()
        self.save_settings()
        self.running = True
        self.cancel.clear()
        self.started = time.time()
        self.btn_run.configure(text=t("■  Dừng"), command=self.stop)
        self.pbar["value"] = 0
        self.write(t("— Dịch PDF sang {lang}: {f} file, {n} trang —", lang=translate.lang_name(lang), f=len(jobs),
                     n=sum(len(s.split(",")) for _, s in jobs)))
        threading.Thread(target=self.translate_worker,
                         args=(jobs, self.out_var.get().strip() or None, lang, self.vars["ocr"].get()),
                         daemon=True).start()

    def translate_worker(self, jobs, out_dir, lang: str, use_ocr: bool):
        written = err = 0
        for idx, (f, pages) in enumerate(jobs):
            if self.cancel.is_set():
                break

            def prog(frac, msg, idx=idx):
                if self.cancel.is_set():
                    raise _Cancelled
                self.events.put(("progress", (idx + frac) / len(jobs), msg))
            out = Path(out_dir or f.parent) / f"{f.stem}_{lang}.pdf"
            try:
                out.parent.mkdir(parents=True, exist_ok=True)
                r = translate.translated_pdf(f, [int(x) - 1 for x in pages.split(",")], out, lang, use_ocr,
                                             progress=prog)
                self.events.put(("logfile", f"✔ {out.name}  —  " + t("{n} dòng chữ, {p} trang", n=r["lines"],
                                                                     p=r["pages"]), "ok", out))
                for line in translate.summary(r["result"], translate.lang_name(lang)):
                    self.events.put(("log", "   " + line, "warn" if r["result"].error else ""))
                for pg, msg in r["failed"]:
                    self.events.put(("log", "   ⚠ " + t("Trang {p} lỗi, giữ nguyên bản gốc: {e}", p=pg, e=msg), "warn"))
                written += 1
            except _Cancelled:
                break
            except Exception as exc:
                bugreport.note(exc, "dịch file")
                err += 1
                self.events.put(("log", f"✘ {f.name}: {exc}", "err"))
        self.events.put(("done", written, err))

    # ------------------------------------------------------------------ gộp file JWW
    def merge_jww_files(self):
        """Gộp các file JWW đang chọn trong danh sách (chọn dưới 2 file: mọi file JWW) thành một file để sửa chung."""
        sel = [self.files[int(i)] for i in self.tree.selection()]
        files = [p for p in sel if p.suffix.lower() == ".jww"]
        if len(files) < 2:
            files = [p for p in self.files if p.suffix.lower() == ".jww"]
        if len(files) < 2:
            messagebox.showinfo(APP_TITLE, t("Cần ít nhất 2 file JWW trong danh sách để gộp."))
            return
        first = files[0]
        out = filedialog.asksaveasfilename(title=t("Gộp file JWW…"), defaultextension=".jww",
                                           filetypes=[("JWW", "*.jww")],
                                           initialdir=self.out_var.get().strip() or str(first.parent),
                                           initialfile=f"{first.stem}_gop{len(files)}.jww")
        if not out:
            return
        self.status.set(t("Đang gộp {n} file JWW…", n=len(files)))
        threading.Thread(target=self._merge_jww, args=(files, Path(out)), daemon=True).start()

    def embed_jww_images(self):
        """Gói ảnh vào các file JWW đang chọn trong danh sách (không chọn: mọi file JWW) – ghi đè file JWW."""
        sel = [self.files[int(i)] for i in self.tree.selection()]
        files = [p for p in sel if p.suffix.lower() == ".jww"] or [p for p in self.files if p.suffix.lower() == ".jww"]
        if not files:
            messagebox.showinfo(APP_TITLE, t("Thêm file JWW vào danh sách trước."))
            return
        if not messagebox.askokcancel(APP_TITLE, t("Gói ảnh vào {n} file JWW? File JWW được ghi lại (chỉ thêm ảnh vào, "
                                                   "hình vẽ giữ nguyên); file ảnh BMP vẫn để nguyên.", n=len(files))):
            return
        self.status.set(t("Đang gói ảnh vào {n} file JWW…", n=len(files)))
        threading.Thread(target=self._embed_jww, args=(files,), daemon=True).start()

    def _embed_jww(self, files: list[Path]):
        import jww
        from jww_merge import embed_report
        done = 0
        for f in files:
            try:
                line, kind = embed_report(f, jww.embed_images(f))
            except Exception as exc:
                bugreport.note(exc, "gói ảnh vào JWW")
                line, kind = f"{f.name}: {exc}", "err"
            done += kind == "ok"
            self.events.put(("log", ("✔ " if kind == "ok" else "   " if kind == "skip" else "⚠ ") + line,
                             {"ok": "ok", "skip": "", "warn": "warn", "err": "err"}[kind]))
        msg = t("Đã gói ảnh vào {d}/{n} file JWW.", d=done, n=len(files))
        self.events.put(("log", msg, "ok"))
        self.events.put(("progress", 1.0, msg))

    def _merge_jww(self, files: list[Path], out: Path):
        try:
            import jww_merge
            self.events.put(("merged", jww_merge.merge_jww(files, out)))
        except Exception as exc:
            bugreport.note(exc, "gộp file JWW")
            self.events.put(("log", t("Lỗi khi gộp file JWW: ") + str(exc), "err"))
            self.events.put(("progress", 0.0, t("Lỗi khi gộp file JWW: ") + str(exc)))

    def on_merged(self, r: dict):
        out = r["out"]
        msg = t("Đã gộp {n} file JWW thành {f}: khổ {p}, {c}×{rw} ô, {e} hình.", n=r["files"], f=out.name,
                p=r["paper"], c=r["cols"], rw=r["rows"], e=r["entities"])
        self.write("✔ " + msg, "ok", out)
        for name, g, new, s in r["moved"]:
            self.write("   " + t("{f}: nhóm layer {g} → {G} (tỉ lệ 1/{s} khác file trước)", f=name, g=f"{g:X}",
                                 G=f"{new:X}", s=f"{s:g}"), "")
        for w in r["warnings"]:
            self.write(f"   ⚠ {w}", "warn")
        self.last_file, self.last_out_dir = out, out.parent
        self.btn_open.configure(state="normal")
        self.add([out])                                  # thêm vào danh sách và xem luôn
        if out in self.files:
            self.tree.selection_set(str(self.files.index(out)))
            self.on_select_file()
        self.update_jw_button()
        self.status.set(msg)

    # ------------------------------------------------------------------ gộp file PDF
    def merge_pdf_files(self):
        """Hộp thoại gộp PDF: các PDF đang chọn trong danh sách (chọn dưới 2 file: mọi PDF), đổi thứ tự, thêm file
        PDF / ảnh, rồi ghi thành một file PDF."""
        import pdf_merge
        sel = [self.files[int(i)] for i in self.tree.selection()]
        start = [p for p in sel if p.suffix.lower() == ".pdf"]
        if len(start) < 2:
            start = [p for p in self.files if p.suffix.lower() == ".pdf"]
        entries = []                                    # {path, n, ticked: trang đang tick (None: cả file)}
        for p in start:
            n = self.page_count.get(p, 0)
            ticked = [i for i, v in enumerate(self.pages.get(p, [])) if v.get()]
            entries.append({"path": p, "n": n, "ticked": None if len(ticked) in (0, n) else ticked})
        partial = any(e["ticked"] is not None for e in entries)

        win = tk.Toplevel(self.root)
        win.title(t("Gộp file PDF thành 1"))
        win.transient(self.root)
        win.minsize(560, 380)
        frm = ttk.Frame(win, padding=16)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(0, weight=1)
        frm.rowconfigure(1, weight=1)
        ttk.Label(frm, text=i18n.wrap_cjk(t("Thứ tự từ trên xuống là thứ tự trang trong file gộp – kéo thả dòng hoặc "
                                            "bấm ▲ ▼ để đổi. Trang được chép nguyên vẹn (nét vector, chữ, ảnh, liên kết).")),
                  style="Muted.TLabel", wraplength=640, justify="left").grid(row=0, column=0, columnspan=2,
                                                                              sticky="w", pady=(0, 8))
        box = ttk.Frame(frm)
        box.grid(row=1, column=0, sticky="nsew")
        tv = ttk.Treeview(box, columns=("no", "name", "pages", "dir"), show="headings", selectmode="extended",
                          height=12)
        for col, txt, w, stretch in (("no", "#", 34, False), ("name", "Tên file", 240, True),
                                     ("pages", "Trang", 70, False), ("dir", "Thư mục", 150, True)):
            tv.heading(col, text=t(txt), anchor="w")
            tv.column(col, width=w, stretch=stretch, anchor="w")
        vsb = ttk.Scrollbar(box, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=vsb.set)
        tv.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        only_var = tk.BooleanVar(value=partial)
        bm_var = tk.BooleanVar(value=True)
        info = tk.StringVar()

        def refresh(select=()):
            tv.delete(*tv.get_children())
            total = 0
            for i, e in enumerate(entries):
                if pdf_merge.is_image(e["path"]):
                    pages, n = t("{n} ảnh", n=e["n"]), e["n"]
                elif e["ticked"] is not None and only_var.get():
                    pages, n = f"{len(e['ticked'])}/{e['n']}", len(e["ticked"])
                else:
                    pages, n = str(e["n"]), e["n"]
                total += n
                tv.insert("", "end", iid=str(i), values=(i + 1, e["path"].name, pages, e["path"].parent.name))
            keep = [str(i) for i in select if 0 <= i < len(entries)]
            if keep:
                tv.selection_set(keep)
                tv.see(keep[0])
            info.set(t("{f} file · {p} trang", f=len(entries), p=total))

        def move(delta):
            idx = sorted(int(i) for i in tv.selection())
            if not idx or (idx[0] + delta < 0 if delta < 0 else idx[-1] + delta >= len(entries)):
                return "break"
            for i in (idx if delta < 0 else idx[::-1]):
                entries[i + delta], entries[i] = entries[i], entries[i + delta]
            refresh([i + delta for i in idx])
            return "break"

        def by_name():
            entries.sort(key=lambda e: (e["path"].name.lower(), str(e["path"]).lower()))
            refresh()

        def add_more():
            names = filedialog.askopenfilenames(
                parent=win, title=t("Thêm file PDF / ảnh"),
                filetypes=[(t("PDF, ảnh"), " ".join(f"*{x}" for x in sorted(pdf_merge.MERGE_EXT))), ("PDF", "*.pdf"),
                           (t("Ảnh"), " ".join(f"*{x}" for x in sorted(pdf_merge.IMAGE_EXT)))])
            first = len(entries)
            for name in names:
                p = Path(name)
                try:
                    n = pdf_merge.page_count(p)
                except Exception:
                    messagebox.showerror(APP_TITLE, t("{f}: không mở được – file hỏng hoặc không phải PDF / ảnh",
                                                      f=p.name), parent=win)
                    continue
                if not n:
                    messagebox.showwarning(APP_TITLE, t("{f}: file có mật khẩu – mở bằng mật khẩu rồi lưu lại "
                                                        "không mật khẩu", f=p.name), parent=win)
                    continue
                entries.append({"path": p, "n": n, "ticked": None})
            refresh(range(first, len(entries)))

        def remove():
            for i in sorted((int(x) for x in tv.selection()), reverse=True):
                entries.pop(i)
            refresh()
            return "break"

        drag = {}

        def on_press(e):
            drag["row"] = tv.identify_row(e.y)

        def on_drag(e):
            src, dst = drag.get("row"), tv.identify_row(e.y)
            if src and dst and src != dst:
                i, j = int(src), int(dst)
                entries.insert(j, entries.pop(i))
                refresh([j])
                drag["row"] = str(j)

        def do_merge():
            if len(entries) < 2:
                messagebox.showinfo(APP_TITLE, t("Cần ít nhất 2 file để gộp."), parent=win)
                return
            first = entries[0]["path"]
            out = filedialog.asksaveasfilename(parent=win, title=t("Lưu file PDF gộp"), defaultextension=".pdf",
                                               filetypes=[("PDF", "*.pdf")],
                                               initialdir=self.out_var.get().strip() or str(first.parent),
                                               initialfile=f"{first.stem}_gop{len(entries)}.pdf")
            if not out:
                return
            out = Path(out)
            if any(out.resolve() == e["path"].resolve() for e in entries):
                messagebox.showerror(APP_TITLE, t("Không ghi đè lên file gốc – hãy chọn tên khác."), parent=win)
                return
            if any(out.resolve() == p.resolve() for p in self.files):
                messagebox.showerror(APP_TITLE, t("File này đang có trong danh sách – hãy chọn tên khác hoặc bỏ "
                                                  "nó ra khỏi danh sách trước."), parent=win)
                return
            items = [(e["path"], e["ticked"] if only_var.get() else None) for e in entries]
            win.destroy()
            self.pbar["value"] = 0
            self.status.set(t("Đang gộp {n} file PDF…", n=len(items)))
            threading.Thread(target=self._merge_pdf, args=(items, out, bm_var.get()), daemon=True).start()

        side = ttk.Frame(frm)
        side.grid(row=1, column=1, sticky="n", padx=(10, 0))
        for txt, cmd in (("▲ Lên", lambda: move(-1)), ("▼ Xuống", lambda: move(1)), ("Sắp theo tên", by_name),
                         (None, None), ("＋ Thêm…", add_more), ("Bỏ ra", remove)):
            if txt is None:
                ttk.Separator(side, orient="horizontal").pack(fill="x", pady=6)
            else:
                ttk.Button(side, text=t(txt), command=cmd, width=14).pack(fill="x", pady=(0, 4))
        opts = ttk.Frame(frm)
        opts.grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 0))
        if partial:
            ttk.Checkbutton(opts, text=t("Chỉ lấy các trang đang tick (bỏ tick: lấy cả file)"), variable=only_var,
                            command=lambda: refresh([int(i) for i in tv.selection()])).pack(anchor="w", pady=1)
        ttk.Checkbutton(opts, text=t("Thêm mục lục (bookmark) mang tên từng file"), variable=bm_var).pack(
            anchor="w", pady=1)
        bottom = ttk.Frame(frm)
        bottom.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        ttk.Label(bottom, textvariable=info, style="Muted.TLabel").pack(side="left")
        ttk.Button(bottom, text=t("Huỷ"), command=win.destroy).pack(side="right")
        ttk.Button(bottom, text=t("Gộp…"), command=do_merge,
                   style="Accent.TButton" if sv_ttk else "TButton").pack(side="right", padx=(0, 6))
        tv.bind("<ButtonPress-1>", on_press, add="+")
        tv.bind("<B1-Motion>", on_drag, add="+")
        tv.bind("<Delete>", lambda e: remove())
        for key, d in (("Up", -1), ("Down", 1)):
            tv.bind(f"<Control-{key}>", lambda e, d=d: move(d))
            tv.bind(f"<Alt-{key}>", lambda e, d=d: move(d))
        win.bind("<Escape>", lambda e: win.destroy())
        refresh([0] if entries else ())
        _dark_title_bar(win, bool(self.dark_var.get()) and sv_ttk is not None)
        win.grab_set()
        tv.focus_set()
        if not entries:                                 # danh sách chưa có PDF: chọn file luôn
            win.after(50, add_more)

    def _merge_pdf(self, items, out: Path, bookmarks: bool):
        import pdf_merge
        try:
            r = pdf_merge.merge_pdfs(items, out, bookmarks=bookmarks,
                                     progress=lambda f, m: self.events.put(("progress", f, m)))
            self.events.put(("pdf_merged", r))
        except Exception as exc:
            msg = t("Lỗi khi gộp file PDF: ") + (t("file đang mở ở chương trình khác – đóng file đó rồi thử lại.")
                                                if isinstance(exc, PermissionError) else str(exc))
            self.events.put(("log", msg, "err"))
            self.events.put(("progress", 0.0, msg))
            self.events.put(("error_box", msg))

    def on_pdf_merged(self, r: dict):
        import pdf_merge
        out = r["out"]
        msg = t("Đã gộp {n} file thành {f}: {p} trang, {s}.", n=r["files"], f=out.name, p=r["pages"],
                s=pdf_merge.file_size(r["size"]))
        self.write("✔ " + msg, "ok", out)
        skipped = [t("Bỏ qua {f}: {e}", f=name, e=why) for name, why in r["skipped"]]
        for line in skipped + r["warnings"]:
            self.write("   ⚠ " + line, "warn")
        self.pbar["value"] = 1.0
        self.last_file, self.last_out_dir = out, out.parent
        self.btn_open.configure(state="normal")
        self.add([out])                                  # thêm vào danh sách và xem luôn
        if out in self.files:
            self.tree.selection_set(str(self.files.index(out)))
            self.on_select_file()
        self.update_jw_button()
        self.status.set(msg)
        if skipped or r["warnings"]:
            messagebox.showwarning(APP_TITLE, msg + "\n\n" + "\n".join(skipped + r["warnings"]))

    # ------------------------------------------------------------------ in JWW ra PDF (Ctrl+P)
    def open_print(self):
        """Hộp thoại In JWW ra PDF: các file JWW đang chọn trong danh sách (chọn dưới 2 file: mọi file JWW)."""
        import print_ui
        dlg = self.print_dlg
        try:
            if dlg and not dlg.closed and dlg.win.winfo_exists():
                dlg.win.deiconify()
                dlg.win.lift()
                return
        except tk.TclError:
            pass
        sel = [self.files[int(i)] for i in self.tree.selection()]
        files = [p for p in sel if p.suffix.lower() == ".jww"]
        if len(files) < 2:                              # chọn dưới 2 file: mọi file JWW trong danh sách
            files = [p for p in self.files if p.suffix.lower() == ".jww"]
        self.print_dlg = print_ui.PrintDialog(self, files)

    def on_jww_printed(self, r: dict):
        import print_ui
        from pdf_merge import file_size
        if "error" in r:
            msg = t("Lỗi khi in JWW ra PDF: ") + r["error"]
            self.write("✘ " + msg, "err")
            self.status.set(msg)
            messagebox.showerror(APP_TITLE, msg)
            return
        outs = r["outs"]
        msg = t("Đã in {n} file JWW ra {k} file PDF: {p} trang, {s}.", n=r["files"], k=len(outs), p=r["pages"],
                s=file_size(r["size"]))
        if r.get("cancelled"):
            msg = t("Đã dừng.") + " " + msg
        self.write(("■ " if r.get("cancelled") else "✔ ") + msg, "ok" if outs else "warn",
                   outs[0].parent if len(outs) > 1 else outs[0] if outs else None)
        if r.get("jwf"):
            name = Path(r["jwf"]).name + (t(" (tích hợp sẵn)") if r.get("jwf_builtin") else "")
            self.write("   " + t("Bút in theo file môi trường Jw_cad: {f}", f=name), "")
        kinds = {"frame": "khung bản vẽ", "paper": "tờ giấy của file", "all": "cả bản vẽ"}
        warns = []
        for name, n, kind, outside, sheets in r["report"]:
            sizes = ", ".join(sorted({f"{pn} {s * 100:.0f}%" for _, pn, s in sheets}))
            self.write("   " + t("{f}: {n} trang ({k}) → {s}", f=name, n=n, k=t(kinds.get(kind, kind)), s=sizes), "")
            if outside:
                warns.append(t("{f}: {n} hình nằm ngoài vùng in – không in", f=name, n=outside))
        for f in outs[:30]:
            self.write("   → " + f.name, "", f)
        if len(outs) > 30:
            self.write("   … " + t("{n} file khác trong {d}", n=len(outs) - 30, d=str(outs[0].parent)), "",
                       outs[0].parent)
        skipped = [t("Bỏ qua {f}: {e}", f=name, e=print_ui._err(why)) for name, why in r["skipped"]]
        for w in warns + skipped:
            self.write("   ⚠ " + w, "warn")
        self.pbar["value"] = 1.0
        self.status.set(msg)
        if outs:
            self.last_file, self.last_out_dir = outs[0], outs[0].parent
            self.btn_open.configure(state="normal")
            if r.get("mode") == "merge" and len(outs) == 1:
                self.show_output(outs[0])            # file gộp: thêm vào danh sách và xem luôn
        if skipped:
            messagebox.showwarning(APP_TITLE, msg + "\n\n" + "\n".join(skipped[:12]))

    # ------------------------------------------------------------------ sửa PDF
    # ------------------------------------------------------------------ tìm chữ (Ctrl+F)
    def open_search(self):
        import search_ui
        dlg = self.search_dlg
        try:
            if dlg and dlg.win.winfo_exists():
                dlg.focus()
                return
        except tk.TclError:
            pass
        self.search_dlg = search_ui.SearchDialog(self)

    def find_step(self, d: int):
        if self.search_dlg:
            self.search_dlg.step(d)

    def show_find_hit(self, p: Path, pno: int, rect, text: str, nth: int = 0):
        """Một dòng trong danh sách Tìm chữ được chọn: mở file / trang đó, phóng tới chỗ tìm thấy."""
        if p not in self.files:
            return
        self.find_focus = (p, pno, rect, text, nth)
        switched = p in self.page_count and self.view_var.get() != "pdf"
        if switched:                                    # kết quả / chồng hình / so sánh: chậm – về trang gốc
            self.view_var.set("pdf")
        if p != self.current:
            self.tree.selection_set(str(self.files.index(p)))
            self.tree.see(str(self.files.index(p)))
            self.on_select_file()
        if p in self.page_count:
            if switched or pno != self.current_page:
                self.goto_page(pno)
            else:
                self.update_find_marks()
            self.see_thumb(pno)
        else:
            self.update_find_marks()                    # JWW / DXF: vẽ xong thì on_page_shown phóng tới

    def update_find_marks(self):
        """Tô sáng các chỗ có chữ đang tìm trên trang đang xem (PDF, hoặc bản vẽ JWW / DXF đã vẽ ra trang PDF)."""
        import pdf_search
        pv = self.pdfview
        q = self.find_query
        if not q or not pv.active or pv.path is None:
            pv.set_marks(None, None)
            return
        key = (pv.path, pv.pno)
        try:
            with pymupdf.open(pv.path) as d:
                hits = pdf_search.find_in_page(d[pv.pno], q)
        except Exception:
            hits = []
        rects = [tuple(r) for r, _ in hits]
        cur = pv.marks[2] if pv.marks and pv.marks[0] == key else None
        f = self.find_focus
        if f:
            fp, fpno, frect, ftext, nth = f
            cad = self.cad_views.get(fp)
            if (pv.path, pv.pno) == (fp, fpno) or (fp not in self.page_count and fp == self.current and cad
                                                    and pv.path == cad[1]):
                self.find_focus = None
                if frect is None:                       # JWW / DXF: chỗ thứ nth có cùng dòng chữ
                    want = pdf_search.normalize(ftext)
                    same = [tuple(r) for r, s in hits if want in pdf_search.normalize(s)
                            or pdf_search.normalize(s) in want]
                    frect = same[min(nth, len(same) - 1)] if same else (rects[0] if rects else None)
                cur = tuple(frect) if frect else None
                pv.set_marks(key, rects, cur)
                if cur:
                    pv.focus_rect(cur)
                return
        pv.set_marks(key, rects, cur)

    def pdf_menu(self, parent) -> tk.Menu:
        """Menu PDF (thanh menu và nút ✎ PDF trên khung xem)."""
        m = tk.Menu(parent, tearoff=False)
        m.add_command(label=t("Sửa trang (sắp xếp, xoay, xoá, chèn)…"), accelerator="Ctrl+E",
                      command=self.open_page_organizer)
        m.add_command(label=t("Ghi chú, ký hiệu, tô màu, chữ ký…"), accelerator="Ctrl+G", command=self.open_markup)
        m.add_command(label=t("Trích các trang đang tick ra file…"), command=self.extract_ticked)
        m.add_command(label=t("Gộp file PDF thành 1…"), accelerator="Ctrl+M", command=self.merge_pdf_files)
        m.add_command(label=t("Tách file PDF…"), command=lambda: self.open_pdf_tools("split"))
        m.add_separator()
        m.add_command(label=t("Đánh số trang…"), command=lambda: self.open_pdf_tools("number"))
        m.add_command(label=t("Đóng dấu (日付印, khung chữ, chữ chìm)…"), command=lambda: self.open_pdf_tools("stamp"))
        m.add_command(label=t("Giảm dung lượng…"), command=lambda: self.open_pdf_tools("compress"))
        m.add_command(label=t("Đặt / gỡ mật khẩu…"), command=lambda: self.open_pdf_tools("password"))
        m.add_separator()
        m.add_command(label=t("Xuất trang ra ảnh (PNG, JPG, TIFF)…"), command=lambda: self.open_pdf_tools("image"))
        m.add_command(label=t("Bảng → Excel…"), command=lambda: self.open_pdf_tools("table"))
        m.add_separator()
        m.add_cascade(label=t("Dịch (Google Dịch)"), menu=self.translate_menu(m))
        return m

    def dialog_chrome(self, win):
        _dark_title_bar(win, bool(self.dark_var.get()) and sv_ttk is not None)

    def current_pdf(self) -> Path | None:
        p = self.current
        if p is None or p.suffix.lower() != ".pdf":
            messagebox.showinfo(APP_TITLE, t("Chọn một file PDF trong danh sách trước."))
            return None
        return p

    def pdf_password(self, p: Path, parent=None):
        """Mật khẩu mở file: None = file không cần; False = người dùng huỷ / nhập sai 3 lần. Chỉ nhớ trong phiên."""
        import pdf_edit
        try:
            if not pdf_edit.needs_password(p):
                return None
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"{p.name}: {exc}", parent=parent or self.root)
            return False
        pw = self.pdf_passwords.get(p)
        for _ in range(4):
            if pw is not None:
                try:
                    pdf_edit.open_pdf(p, pw).close()
                    self.pdf_passwords[p] = pw
                    return pw
                except pdf_edit.PasswordError:
                    pass
            pw = simpledialog.askstring(APP_TITLE, t("{f} có mật khẩu. Nhập mật khẩu mở file:", f=p.name),
                                        show="•", parent=parent or self.root)
            if pw is None:
                return False
        messagebox.showerror(APP_TITLE, t("Sai mật khẩu hoặc chưa nhập mật khẩu của {f}.", f=p.name))
        return False

    def unlock_copy(self, p: Path):
        """PDF có mật khẩu mở file: hỏi mật khẩu rồi lưu một bản không mật khẩu <tên>_bomatkhau.pdf cạnh file gốc –
        xem, chuyển đổi, dịch, sửa đều dùng bản đó. Bản đã có và mới hơn file gốc thì dùng lại. None = bỏ qua."""
        import pdf_edit
        out = p.with_name(p.stem + "_bomatkhau.pdf")
        try:
            if out.exists() and out.stat().st_mtime >= p.stat().st_mtime and not pdf_edit.is_encrypted(out):
                self.write("🔓 " + t("{f}: dùng bản không mật khẩu đã có → {g}", f=p.name, g=out.name), "ok", out)
                return out
        except Exception:
            pass
        pw = self.pdf_passwords.get(p)
        for _ in range(4):
            if pw is None:
                pw = simpledialog.askstring(
                    APP_TITLE, t("{f} có mật khẩu mở file.\nNhập mật khẩu – chương trình lưu một bản không mật khẩu "
                                 "({g}) cạnh file gốc để xem, chuyển đổi và sửa:", f=p.name, g=out.name),
                    show="•", parent=self.root)
                if pw is None:
                    self.write("✘ " + t("{f}: file có mật khẩu – đã bỏ qua.", f=p.name), "err")
                    return None
            try:
                pdf_edit.unprotect(p, out, password=pw)
            except pdf_edit.PasswordError:
                pw = None
                continue
            except Exception as exc:
                self.write(f"✘ {p.name}: " + (t("file đang mở ở chương trình khác – đóng file đó rồi thử lại.")
                                               if isinstance(exc, PermissionError) else str(exc)), "err")
                return None
            self.pdf_passwords[p] = pw
            self.write("🔓 " + t("{f}: đã gỡ mật khẩu → {g}", f=p.name, g=out.name), "ok", out)
            return out
        messagebox.showerror(APP_TITLE, t("Sai mật khẩu hoặc chưa nhập mật khẩu của {f}.", f=p.name))
        return None

    def open_page_organizer(self):
        p = self.current_pdf()
        if not p:
            return
        if p in self.organizers:
            win = self.organizers[p].win
            win.deiconify()
            win.lift()
            return
        pw = self.pdf_password(p)
        if pw is False:
            return
        import pdf_editor_ui
        try:
            self.organizers[p] = pdf_editor_ui.PageOrganizer(self, p, pw)
        except Exception as exc:
            messagebox.showerror(APP_TITLE, t("Không mở được {f}: {e}", f=p.name, e=exc))

    def open_markup(self):
        p = self.current_pdf()
        if not p:
            return
        if p in self.markups:
            win = self.markups[p].win
            win.deiconify()
            win.lift()
            return
        pw = self.pdf_password(p)
        if pw is False:
            return
        import markup_ui
        page = self.current_page if p == self.current else 0
        try:
            self.markups[p] = markup_ui.MarkupEditor(self, p, pw, page)
        except Exception as exc:
            messagebox.showerror(APP_TITLE, t("Không mở được {f}: {e}", f=p.name, e=exc))

    def open_pdf_tools(self, tab: str = "number"):
        p = self.current_pdf()
        if not p:
            return
        pw = self.pdf_password(p)
        if pw is False:
            return
        import pdf_editor_ui
        try:
            pdf_editor_ui.PdfTools(self, p, tab, pw)
        except Exception as exc:
            messagebox.showerror(APP_TITLE, t("Không mở được {f}: {e}", f=p.name, e=exc))

    def extract_ticked(self):
        import pdf_edit
        p = self.current_pdf()
        if not p:
            return
        pages = [i for i, v in enumerate(self.pages.get(p, [])) if v.get()]
        if not pages:
            messagebox.showinfo(APP_TITLE, t("Chưa tick trang nào."))
            return
        pw = self.pdf_password(p)
        if pw is False:
            return
        out = filedialog.asksaveasfilename(title=t("Trích các trang đang tick ra file…"), defaultextension=".pdf",
                                           filetypes=[("PDF", "*.pdf")], initialdir=str(p.parent),
                                           initialfile=f"{p.stem}_trich.pdf")
        if not out:
            return
        out = Path(out)
        if pdf_edit._same(out, p):
            messagebox.showerror(APP_TITLE, t("Không ghi đè lên file gốc – hãy chọn tên khác."))
            return

        def fn(progress):
            r = pdf_edit.extract(p, pages, out, password=pw)
            return {"msg": t("Đã trích {n} trang → {f}", n=r["pages"], f=out.name), "files": [out]}
        self.run_pdf_task(t("Trích trang"), fn)

    def run_pdf_task(self, label: str, fn):
        """Chạy một việc sửa PDF ở luồng nền; fn(progress) trả về {msg, files, warnings, folder}."""
        self.pbar["value"] = 0
        self.status.set(label + "…")

        def work():
            try:
                self.events.put(("pdf_task", fn(lambda f, m: self.events.put(("progress", f, m)))))
            except Exception as exc:
                bugreport.note(exc, "sửa PDF")
                msg = f"{label}: " + (t("file đang mở ở chương trình khác – đóng file đó rồi thử lại.")
                                      if isinstance(exc, PermissionError) else str(exc))
                self.events.put(("log", "✘ " + msg, "err"))
                self.events.put(("progress", 0.0, msg))
                self.events.put(("error_box", msg))
        threading.Thread(target=work, daemon=True).start()

    def on_pdf_task(self, res: dict):
        files = [Path(f) for f in res.get("files", [])]
        locked = Path(res["locked"]) if res.get("locked") else None
        output = Path(res["output"]) if res.get("output") else None      # file không phải PDF (Excel…)
        self.write("✔ " + res["msg"], "ok", res.get("folder") or (files[0] if files else locked or output))
        if not files and (res.get("folder") or output):
            self.last_out_dir = Path(res["folder"]) if res.get("folder") else output.parent
        if res.get("open"):
            self.open_file(Path(res["open"]))
        if locked:                                   # vừa đặt mật khẩu: không mở được để xem nên không thêm vào danh sách
            if locked in self.files:
                self.tree.selection_set(str(self.files.index(locked)))
                self.remove_sel()
            self.last_file, self.last_out_dir = locked, locked.parent
            self.btn_open.configure(state="normal")
        warns = res.get("warnings", [])
        for w in warns:
            self.write("   ⚠ " + w, "warn")
        self.pbar["value"] = 1.0
        if len(files) == 1:
            self.show_output(files[0])
        elif files:
            self.last_file, self.last_out_dir = files[0], files[0].parent
            self.btn_open.configure(state="normal")
        self.status.set(res["msg"])
        if warns and not res.get("quiet_warnings"):
            messagebox.showwarning(APP_TITLE, res["msg"] + "\n\n" + "\n".join(warns))

    def show_output(self, out: Path):
        """File PDF vừa ghi: có trong danh sách thì đọc lại, chưa có thì thêm vào; rồi chọn và xem."""
        out = Path(out)
        if out in self.files:
            self.reload_file(out)
        else:
            self.add([out])
        if out in self.files:
            self.tree.selection_set(str(self.files.index(out)))
            self.on_select_file()
        self.last_file, self.last_out_dir = out, out.parent
        self.btn_open.configure(state="normal")
        self.update_jw_button()

    def after_pdf_saved(self, out: Path, replaced: bool, msg: str):
        """Cửa sổ Sửa trang vừa lưu xong."""
        self.write("✔ " + msg, "ok", out)
        self.status.set(msg)
        self.show_output(out)

    def reload_file(self, p: Path):
        """File trong danh sách vừa được ghi lại (sửa trang, đánh số…): đọc lại số trang, ảnh thu nhỏ, bỏ các kết quả
        chuyển thử / so sánh / bản dịch cũ của file đó."""
        try:
            with pymupdf.open(p) as d:
                locked = d.needs_pass
                n = 0 if locked else d.page_count
        except Exception as exc:
            self.write(f"✘ {p.name}: {exc}", "err")
            return
        if locked:                                   # đã bị đặt mật khẩu: bỏ khỏi danh sách
            self.tree.selection_set(str(self.files.index(p)))
            self.remove_sel()
            return
        self.page_count[p] = n
        self.pages[p] = [tk.BooleanVar(value=True) for _ in range(n)]
        self.page_titles[p] = [""] * n
        self.page_scales.pop(p, None)
        for cache in (self.result_cache, self.align_cache, self.trans_cache):
            for k in [k for k in cache if isinstance(k, tuple) and k and k[0] == p]:
                del cache[k]
        if self.trans_page and self.trans_page[0] == p:
            self.stop_translation()
        self.pdfview.view = None
        if p == self.current:
            self.current_page = min(self.current_page, max(n - 1, 0))
            self.show_pages()
        self.refresh()

    # ------------------------------------------------------------------ xem file JWW / DXF
    def show_cad(self, p: Path):
        """Xem file JWW (hoặc DXF – đổi sang JWW trước) như màn hình Jw_cad: phóng, kéo, đo như trang PDF."""
        try:
            mtime = p.stat().st_mtime
        except OSError as exc:
            self.preview_info.set(t("Lỗi xem trước: ") + str(exc))
            return
        cached = self.cad_views.get(p)
        if cached and cached[0] == mtime:
            self.pdfview.show(cached[1], 0, caption=cached[2])
            return
        self.pdfview.deactivate()
        self.preview.delete("all")
        self.preview_info.set(t("Đang vẽ {name} để xem trước…", name=p.name))
        opts = Options(output="jww", scale=self.global_scale() or 0.0)   # DXF: tỉ lệ như khi chuyển
        threading.Thread(target=self._render_cad, args=(p, mtime, opts), daemon=True).start()

    def _render_cad(self, p: Path, mtime: float, opts: Options):
        try:
            src = p
            with tempfile.TemporaryDirectory() as tmp:
                if p.suffix.lower() == ".dxf":
                    from dxf_to_jww import convert_dxf
                    src = Path(convert_dxf(p, tmp, opts)[0]["file"])
                pdf, info = jww_view.render_jww(src)
            out = self.cad_dir / f"{time.time_ns()}_{p.stem}.pdf"
            out.write_bytes(pdf)
            kind = t("Bản vẽ DXF (đã đổi sang JWW)") if src is not p else t("Bản vẽ JWW")
            self.events.put(("cad", p, mtime, out, f"{kind}: {jww_view.describe(info)}", info["scale"]))
        except Exception as exc:
            bugreport.note(exc, "xem bằng Jw_cad")
            self.events.put(("cad_err", p, str(exc)))

    def show_result(self, key):
        pdf, info = self.result_cache[key]
        overlay = self.view_var.get() == "overlay"
        caption = (t("Chồng hình (xám = PDF gốc, đỏ = kết quả)") if overlay else t("Kết quả")) + f": {info}"
        self.pdfview.show(key[0], key[1], data=pdf, overlay=overlay, caption=caption)

    def _render_result(self, key, p, i, opts):
        try:
            pdf, info = render_result(p, i, opts)
            self.events.put(("result", key, pdf, info))
        except Exception as exc:
            bugreport.note(exc, "xem trước kết quả")
            self.events.put(("preview_err", key, str(exc)))

    # ------------------------------------------------------------------ chuyển đổi
    def user_scale(self) -> float:
        """Tỉ lệ người dùng nhập (0 = tự nhận) – dùng cho phép đo trên trang PDF."""
        return self.global_scale()

    def global_scale(self) -> float | None:
        """Tỉ lệ chung ở ô "Tỉ lệ 1 :": 0 = tự nhận, None = nhập sai."""
        raw = self.scale_var.get().strip()
        if raw.lower() in AUTO_WORDS or raw == t(AUTO_SCALE):
            return 0.0
        try:
            scale = float(raw.replace(",", "."))
            return scale if scale > 0 else None
        except ValueError:
            return None

    def file_scales(self, p: Path) -> dict:
        """Tỉ lệ đặt riêng (kèm hệ số in) của mọi trang trong file, để chuyển đổi."""
        out = {}
        for i in range(self.page_count.get(p, 0)):
            fixed = self.effective_scale(p, i)
            if fixed:
                out[i] = fixed
        return out

    def options(self, silent=False) -> Options | None:
        scale = self.global_scale()
        if scale is None:
            if not silent:
                messagebox.showerror(APP_TITLE, t("Tỉ lệ phải là số dương (vd 50, 200) hoặc \"{auto}\".",
                                                  auto=t(AUTO_SCALE)))
            return None
        ver = self.ver_var.get()
        return Options(scale=scale, font=self.font_var.get().strip() or "msgothic.ttc",
                       dxf_version=dxf_code(ver) if ver != OUTPUT_JWW else COMMON,
                       output="jww" if ver == OUTPUT_JWW else "dxf", layer_mode=self.layer_code(),
                       jw_pens=self.pens_var.get(), page_scales=self.file_scales(self.current),
                       jww_template=self.template_var.get().strip(),
                       **{k: v.get() for k, v in self.vars.items()})

    def jobs(self, only_current=False) -> list[tuple[Path, str]]:
        """[(file, chuỗi trang)] – trang đánh số từ 1; '' = cả file JWW/DXF."""
        out = []
        files = [self.current] if only_current else self.files
        for p in files:
            if p is None:
                continue
            if p in self.pages:
                if only_current:
                    out.append((p, str(self.current_page + 1)))
                    continue
                sel = [str(i + 1) for i, v in enumerate(self.pages[p]) if v.get()]
                if sel:
                    out.append((p, ",".join(sel)))
            else:
                out.append((p, ""))
        return out

    def start(self, only_current=False):
        if self.running:
            return
        opts = self.options()
        if opts is None:
            return
        jobs = self.jobs(only_current)
        if not jobs:
            messagebox.showinfo(APP_TITLE, t("Chưa có file hoặc chưa chọn trang nào."))
            return
        if opts.jww_template and not Path(opts.jww_template).is_file():
            messagebox.showerror(APP_TITLE, t("Không tìm thấy file JWW mẫu:\n{p}", p=opts.jww_template))
            return
        self.save_settings()
        self.running = True
        self.cancel.clear()
        self.started = time.time()
        self.btn_run.configure(text=t("■  Dừng"), command=self.stop)
        self.pbar["value"] = 0
        n_pages = sum(len(s.split(",")) if s else 1 for _, s in jobs)
        self.write(t("— Bắt đầu: {f} file, {n} trang (tỉ lệ {s}) —", f=len(jobs), n=n_pages,
                     s=t("tự nhận") if not opts.scale else f"1:{opts.scale:g}"))
        scales = {p: self.file_scales(p) for p, _ in jobs}
        threading.Thread(target=self.worker, args=(jobs, self.out_var.get().strip() or None, opts, scales),
                         daemon=True).start()

    def convert_current(self):
        self.start(only_current=True)

    def stop(self):
        self.cancel.set()
        self.btn_run.configure(text=t("Đang dừng sau trang hiện tại…"), state="disabled")

    def worker(self, jobs, out_dir, opts, scales):
        # mỗi trang một lượt: nhật ký hiện ngay từng file, dừng được sau trang đang chạy
        units = []
        for f, pages in jobs:
            if pages and not opts.merge_pages:
                units += [(f, pg) for pg in pages.split(",")]
            else:
                units.append((f, pages))
        written = err = 0
        n = len(units)
        for idx, (f, pages) in enumerate(units):
            if self.cancel.is_set():
                break

            def prog(frac, msg, idx=idx):
                if self.cancel.is_set():
                    raise _Cancelled
                self.events.put(("progress", (idx + frac) / n, msg))
            try:
                for r in convert_file(f, out_dir, replace(opts, pages=pages, page_scales=scales[f]), prog):
                    self.events.put(("logfile", f"✔ {Path(r['file']).name}  —  {format_stats(r['stats'])}", "ok",
                                     Path(r["file"])))
                    for w in r["warnings"]:
                        self.events.put(("log", f"   ⚠ {w}", "warn"))
                    written += 1
            except _Cancelled:
                break
            except Exception as exc:
                bugreport.note(exc, "chuyển đổi")
                err += 1
                where = t(" trang {p}", p=pages) if pages and "," not in pages else ""
                self.events.put(("log", f"✘ {f.name}{where}: {exc}", "err"))
        self.events.put(("done", written, err))

    def open_file(self, path: Path):
        try:
            os.startfile(path)
        except OSError:
            jw = Path(r"C:\JWW\Jw_win.exe")
            if path.suffix.lower() == ".jww" and jw.exists():
                subprocess.Popen([str(jw), str(path)])
            else:
                messagebox.showerror(APP_TITLE, t("Không mở được {p}", p=path))

    def open_out_dir(self):
        if self.last_out_dir and self.last_out_dir.exists():
            os.startfile(self.last_out_dir)

    def open_last(self):
        """Mở bằng Jw_cad: file JWW đang xem, không thì file vừa xuất."""
        p = self.current if self.current and self.current.suffix.lower() == ".jww" else self.last_file
        if p and p.exists():
            self.open_file(p)

    def update_jw_button(self):
        ok = any(p and p.suffix.lower() == ".jww" for p in (self.current, self.last_file))
        self.btn_jw.configure(state="normal" if ok else "disabled")

    # ------------------------------------------------------------------ nhật ký (một tab)
    def write(self, msg: str, tag: str = "", path: Path | None = None):
        self.log_lines.append((msg, tag, path))
        self._insert_log(msg, tag, path)
        if self.nb.select() != str(self.log_tab):       # đang xem tab khác: đánh dấu tab Nhật ký
            mark = "⚠" if tag == "err" or self.log_mark == "⚠" else "•"
            if mark != self.log_mark:
                self.log_mark = mark
                self.nb.tab(self.log_tab, text=f"{t('Nhật ký')} {mark}")

    def _insert_log(self, msg: str, tag: str, path: Path | None):
        self.log.configure(state="normal")
        tags = (tag,) if tag else ()
        if path is not None:                     # dòng có file: nhấp đúp để mở
            self.links += 1
            link = f"file{self.links}"
            tags += ("link", link)
            self.log.tag_bind(link, "<Double-Button-1>", lambda e, p=path: self.open_file(p))
            self.log.tag_bind(link, "<Enter>", lambda e: self.log.configure(cursor="hand2"))
            self.log.tag_bind(link, "<Leave>", lambda e: self.log.configure(cursor=""))
        self.log.insert("end", msg + "\n", tags)
        self.log.see("end")
        self.log.configure(state="disabled")

    def on_tab(self):
        if self.nb.select() == str(self.log_tab) and self.log_mark:
            self.log_mark = ""
            self.nb.tab(self.log_tab, text=t("Nhật ký"))

    def poll(self):
        try:
            while True:
                ev = self.events.get_nowait()
                kind = ev[0]
                if kind == "thumb":
                    _, token, i, png = ev
                    if token == self.token and i < len(self.cells):
                        img = _png_image(png)
                        self.thumbs.append(img)
                        self.cells[i].configure(image=img, text="", width=0, height=0)
                elif kind == "title":
                    _, token, p, i, text = ev
                    if p in self.page_titles:
                        self.page_titles[p][i] = text
                    if token == self.token and i < len(self.captions):
                        self.captions[i].configure(text=text)
                        if i == self.current_page:
                            self.goto_page_title()
                elif kind == "aligned":
                    _, key, val = ev
                    self.align_cache[key] = val
                    if key == getattr(self, "preview_key", None):
                        self.show_compare(key)
                elif kind == "result":
                    _, key, pdf, info = ev
                    while len(self.result_cache) >= 6:          # giữ vài trang gần nhất
                        self.result_cache.pop(next(iter(self.result_cache)))
                    self.result_cache[key] = (pdf, info)
                    if key == getattr(self, "preview_key", None):
                        self.show_result(key)
                elif kind == "preview_err":
                    _, key, msg = ev
                    if key == getattr(self, "preview_key", None):
                        self.preview_info.set(t("Lỗi xem trước: ") + msg)
                elif kind == "cad":
                    _, p, mtime, pdf, caption, scale = ev
                    self.cad_views[p] = (mtime, pdf, caption)
                    self.cad_scale[pdf] = scale
                    self.pdfview.scale_notes[pdf] = "theo file JWW"
                    if p == self.current:
                        self.pdfview.show(pdf, 0, caption=caption)
                elif kind == "trans":
                    self.on_translated(*ev[1:])
                elif kind == "merged":
                    self.on_merged(ev[1])
                elif kind == "pdf_merged":
                    self.on_pdf_merged(ev[1])
                elif kind == "pdf_task":
                    self.on_pdf_task(ev[1])
                elif kind == "jww_printed":
                    self.on_jww_printed(ev[1])
                elif kind == "error_box":
                    messagebox.showerror(APP_TITLE, ev[1])
                elif kind == "cad_err":
                    _, p, msg = ev
                    if p == self.current:
                        self.preview_info.set(t("Lỗi xem trước: ") + msg)
                elif kind == "progress":
                    self.pbar["value"] = ev[1]
                    self.status.set(ev[2])
                elif kind == "log":
                    self.write(ev[1], ev[2])
                elif kind == "update":
                    self.on_update_info(*ev[1:])
                elif kind == "bug":
                    self.on_bug(ev[1])
                elif kind == "bug_sent":
                    self.on_bug_sent(*ev[1:])
                elif kind == "update_prog":
                    self.status.set(t("Đang tải bản mới… {p} %", p=round(ev[1] * 100)))
                elif kind == "update_ready":
                    self.on_update_ready(*ev[1:])
                elif kind == "update_pulled":
                    self.on_update_pulled(*ev[1:])
                elif kind == "logfile":
                    _, msg, tag, path = ev
                    self.write(msg, tag, path)
                    self.last_file, self.last_out_dir = path, path.parent
                    self.btn_open.configure(state="normal")
                    self.update_jw_button()
                elif kind == "done":
                    self.running = False
                    self.btn_run.configure(command=self.start, state="normal")
                    self.update_run_label()
                    secs = time.time() - self.started
                    took = t("{m} phút {s} giây", m=int(secs // 60), s=f"{secs % 60:.0f}") if secs >= 60 \
                        else t("{s} giây", s=f"{secs:.1f}")
                    if self.cancel.is_set():
                        msg = t("Đã dừng: đã ghi {n} file kết quả, {e} lỗi ({took}).", n=ev[1], e=ev[2], took=took)
                    else:
                        self.pbar["value"] = 1.0
                        msg = t("Hoàn tất: {n} file kết quả, {e} lỗi – {took}.", n=ev[1], e=ev[2], took=took)
                    self.status.set(msg)
                    self.write(msg, "err" if ev[2] else "ok")
                    if ev[2] and not self.bug_hinted:
                        self.bug_hinted = True
                        self.write(t("Nghĩ là lỗi do chương trình? Trợ giúp → Gửi báo lỗi… (nhật ký lỗi được gửi kèm)."),
                                   "warn")
                    if self.root.focus_displayof() is None:      # đang ở cửa sổ khác: nhấp nháy thanh tác vụ
                        _flash(self.root)
        except queue.Empty:
            pass
        except tk.TclError:                    # widget vừa bị huỷ khi dựng lại giao diện
            pass
        self.root.after(80, self.poll)


def run(initial: list[str]):
    _windows_setup()
    bugreport.install_hooks()
    updater.hide_legacy()
    try:                                   # kéo thả file vào cửa sổ (thư viện tuỳ chọn)
        from tkinterdnd2 import TkinterDnD
        root = TkinterDnD.Tk()
    except Exception:
        root = tk.Tk()
    App(root, initial)
    root.mainloop()
