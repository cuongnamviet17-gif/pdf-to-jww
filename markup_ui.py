"""Cửa sổ "Ghi chú, ký hiệu, tô màu" cho một file PDF: viết chữ, đặt ký hiệu (✓ ✗ ○ ◎ △ ☆ …), vẽ khung / elip /
mây sửa đổi / mũi tên / nét tay, tô màu vùng, bút dạ quang, chèn ảnh chữ ký – con dấu, đóng dấu 承認 / 日付印.

Mọi ghi chú hiện ngay trên trang đúng như khi lưu (vẽ bằng chính pdf_markup), chọn lại được để dời, đổi cỡ, đổi màu,
xoá; Hoàn tác / Làm lại. Bấm Lưu mới ghi vào file (vẽ thành nét / chữ thật của PDF – mở bằng phần mềm nào cũng thấy).
"""
from __future__ import annotations

import base64
import copy
import math
import queue
import threading
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk

import pymupdf

import pdf_edit
import pdf_markup as M
import pdf_merge
from stamp_lib import to_hex as stamp_lib_hex
from i18n import t, wrap_cjk
from pdf_editor_ui import STAMP_KINDS, STAMP_TEXTS, UNRESTRICTED, StampShelf, app_has_accent, saved_name_text
import bugreport

MIN_Z, MAX_Z = 0.05, 40.0
SIDE_W = 268                       # bề rộng cột công cụ / thuộc tính (px)
PALETTE = ("#d00000", "#0040c0", "#008000", "#000000", "#e07000", "#ffe000", "#c000c0", "#00a0e0", "#808080",
           "#ffffff")
# (mã, nhãn nút, phím tắt)
TOOLS = (("select", "↖ Chọn, dời", "V"), ("text", "T  Chữ", "T"), ("symbol", "✓ Ký hiệu", "K"),
         ("rect", "□ Khung", "R"), ("ellipse", "◯ Elip", "E"), ("cloud", "☁ Mây sửa đổi", "C"),
         ("line", "╱ Đường thẳng", "L"), ("arrow", "→ Mũi tên", "A"), ("pen", "✎ Vẽ tay", "P"),
         ("fill", "▰ Tô màu vùng", "G"), ("mark", "▌ Bút dạ quang", "H"), ("image", "✍ Chữ ký / ảnh", "I"),
         ("stamp", "㊞ Đóng dấu", "S"))
SYMBOL_LABELS = (("check", "✓ Đúng"), ("cross", "✗ Sai"), ("circle", "○ Tròn"), ("dcircle", "◎ Tròn kép"),
                 ("triangle", "△ Tam giác (sửa đổi)"), ("tri_down", "▽ Tam giác ngược"), ("star", "☆ Sao"),
                 ("dot", "● Chấm"), ("square", "□ Vuông"))
HINTS = {
    "select": "Bấm chọn ghi chú, kéo để dời; kéo ô vuông nhỏ để đổi cỡ; nhấp đúp để sửa chữ. Kéo chỗ trống / chuột "
              "phải: di chuyển trang, lăn chuột: phóng to. Delete: xoá, mũi tên: nhích.",
    "text": "Bấm vào trang để viết chữ (nhiều dòng được).",
    "symbol": "Bấm để đặt ký hiệu; bấm rồi kéo để đặt kèm cỡ. Tam giác / tròn có thể ghi số bên trong.",
    "rect": "Kéo để vẽ khung (giữ Shift: hình vuông). Tick 'Tô bên trong' để tô màu.",
    "ellipse": "Kéo để vẽ elip (giữ Shift: hình tròn).",
    "cloud": "Kéo để vẽ mây sửa đổi (雲マーク) bao quanh chỗ sửa.",
    "line": "Kéo từ điểm đầu tới điểm cuối (giữ Shift: ngang / dọc / 45°).",
    "arrow": "Kéo từ đuôi tới đầu mũi tên (giữ Shift: ngang / dọc / 45°).",
    "pen": "Giữ chuột trái và vẽ.",
    "fill": "Bấm lần lượt các góc của vùng cần tô; nhấp đúp / Enter / bấm lại điểm đầu để khép vùng. "
            "Backspace: bỏ điểm vừa bấm, Esc: huỷ.",
    "mark": "Kéo qua chữ cần đánh dấu (bút dạ quang – chữ bên dưới vẫn đen rõ).",
    "image": "Bấm vào trang để đặt ảnh chữ ký / con dấu đã chọn (nền trắng của ảnh quét được bỏ).",
    "stamp": "Bấm vào trang để đóng dấu; chọn kiểu dấu (dấu ngày, dấu tên 認印 – vd クオン, khung chữ), chữ, ngày ở "
             "cột bên phải; Lưu dấu để dùng lại lần sau.",
}
# kiểu mặc định của từng công cụ: color, width (mm), size (pt), opacity (%), fill, fill_on, fill_op (%)
_BASE = dict(color="#d00000", width=0.35, size=12.0, opacity=100, fill="#ffe000", fill_on=False, fill_op=35,
             bg=False, frame=False, kind="check", label="", heads2=False, white=True,
             st_kind="date", st_text="承認", st_date="", st_bottom="")
DEFAULTS = {
    "text": dict(size=12.0), "symbol": dict(size=16.0, width=0.35), "rect": {}, "ellipse": {}, "cloud": {},
    "line": {}, "arrow": {}, "pen": dict(width=0.5), "fill": dict(color="#ffe000", opacity=45),
    "mark": dict(color="#ffe000", opacity=60), "image": {}, "stamp": dict(size=12.0),
}
SHOW = {          # khung thuộc tính hiện theo loại
    "color": {"text", "symbol", "rect", "ellipse", "cloud", "line", "arrow", "pen", "fill", "mark", "stamp"},
    "width": {"symbol", "rect", "ellipse", "cloud", "line", "arrow", "pen"},
    "size": {"text", "symbol", "stamp"},
    "fill": {"symbol", "rect", "ellipse", "cloud"},
    "textopt": {"text"}, "symopt": {"symbol"}, "arrowopt": {"arrow"}, "imgopt": {"image"}, "stampopt": {"stamp"},
}


def tool_of(item) -> str:
    t_ = item["type"]
    if t_ == "line":
        return "arrow" if item.get("heads") else "line"
    return t_


def geo(item) -> pymupdf.Rect:
    xs = [p[0] for p in item["pts"]]
    ys = [p[1] for p in item["pts"]]
    return pymupdf.Rect(min(xs), min(ys), max(xs), max(ys))


def _snap45(p0, p):
    dx, dy = p[0] - p0[0], p[1] - p0[1]
    L = math.hypot(dx, dy)
    a = round(math.atan2(dy, dx) / (math.pi / 4)) * (math.pi / 4)
    return p0[0] + L * math.cos(a), p0[1] + L * math.sin(a)


def ui_font() -> str:
    fams = set(tkfont.families())
    return next((f for f in ("Yu Gothic UI", "Meiryo UI", "Segoe UI") if f in fams), "TkDefaultFont")


def ask_text(parent, title: str, initial: str = "", dark: bool = False) -> str | None:
    """Hộp nhập chữ nhiều dòng (Ctrl+Enter = OK). None = huỷ."""
    win = tk.Toplevel(parent)
    win.title(title)
    win.transient(parent)
    res = {"v": None}
    frm = ttk.Frame(win, padding=12)
    frm.pack(fill="both", expand=True)
    txt = tk.Text(frm, width=46, height=6, wrap="word", undo=True, font=(ui_font(), 11),
                  background="#272727" if dark else "#ffffff", foreground="#e6e6e6" if dark else "#1b1b1b",
                  insertbackground="#e6e6e6" if dark else "#1b1b1b", relief="solid", borderwidth=1)
    txt.pack(fill="both", expand=True)
    txt.insert("1.0", initial)
    ttk.Label(frm, text=t("Enter: xuống dòng · Ctrl+Enter: xong"), style="Muted.TLabel").pack(anchor="w", pady=(6, 0))
    bar = ttk.Frame(frm)
    bar.pack(fill="x", pady=(8, 0))

    def ok(_e=None):
        res["v"] = txt.get("1.0", "end-1c").rstrip()
        win.destroy()
        return "break"
    ttk.Button(bar, text=t("Huỷ"), command=win.destroy).pack(side="right")
    ttk.Button(bar, text="OK", command=ok).pack(side="right", padx=(0, 6))
    win.bind("<Control-Return>", ok)
    win.bind("<Escape>", lambda e: win.destroy())
    txt.focus_set()
    win.grab_set()
    win.wait_window()
    return res["v"] or None


class MarkupEditor:
    def __init__(self, app, path: Path, password: str | None = None, page: int = 0):
        self.app, self.path, self.password = app, Path(path), password
        self.encrypted = pdf_edit.is_encrypted(self.path)
        self._load_sizes()
        self.pno = min(max(page, 0), self.n - 1)
        # ghi chú / con dấu đã lưu trong file (lớp sửa lại được): nạp để sửa, dời, xoá
        try:
            self.items: dict[int, list[dict]] = M.read(self.path, password)
        except Exception:
            self.items = {}
        self.saved = copy.deepcopy(self.items)
        self.undo_stack: list = []
        self.redo_stack: list = []
        self.last_push = None
        self.sel: dict | None = None
        self.clip: dict | None = None
        self.styles = {k: {**_BASE, **v} for k, v in DEFAULTS.items()}
        self.styles["stamp"]["st_date"] = pdf_edit.today()
        self.styles["stamp"]["st_data"] = None              # PDF của dấu Excel đang chọn
        self.image = None                                   # (png, rộng, cao, tên file) ảnh chữ ký đang chọn
        self.z, self.ox, self.oy = 1.0, 0.0, 0.0
        self.fitted = True
        self.events: queue.Queue = queue.Queue()
        self.render_job = self.layer_job = None
        self.render_key = None
        self.page_img = self.layer_img = self.drag_img = None
        self.drag = None
        self.poly: list = []                                # các điểm của vùng tô đang bấm dở
        self.loading = False
        self.busy = self.closed = self.confirmed = self.close_after_save = False
        self.build()
        self.set_tool("select")
        n_saved = sum(len(v) for v in self.items.values())
        if n_saved:
            self.hint.set(t("Đã nạp {n} ghi chú / con dấu đã lưu trong file – bấm chọn để sửa, dời, xoá; nháy đúp chữ "
                            "để sửa chữ.", n=n_saved))
            self.update_title()
        self.win.after(60, self.poll)
        self.win.after(30, self.fit)

    def _load_sizes(self):
        with pdf_edit.open_pdf(self.path, self.password) as d:
            self.sizes = [(p.rect.width, p.rect.height) for p in d]
        self.n = len(self.sizes)

    @property
    def wh(self):
        return self.sizes[self.pno]

    def page_items(self) -> list[dict]:
        return self.items.setdefault(self.pno, [])

    @staticmethod
    def _norm(items) -> dict:
        return {k: v for k, v in items.items() if v}

    def dirty(self) -> bool:
        """Có thay đổi chưa lưu so với file (ghi chú mới, sửa / xoá ghi chú đã lưu)."""
        return self._norm(self.items) != self._norm(self.saved)

    # ------------------------------------------------------------------ giao diện
    def build(self):
        app = self.app
        c = app.colors
        win = self.win = tk.Toplevel(app.root)
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        win.geometry(f"{min(1320, sw - 60)}x{min(860, sh - 90)}")
        win.minsize(860, 560)
        win.transient(app.root)
        top = ttk.Frame(win, padding=(10, 8, 10, 4))
        top.pack(fill="x")
        ttk.Button(top, text="◀", width=3, command=lambda: self.go_page(self.pno - 1)).pack(side="left")
        self.page_var = tk.StringVar()
        ttk.Label(top, textvariable=self.page_var, width=16, anchor="center").pack(side="left", padx=4)
        ttk.Button(top, text="▶", width=3, command=lambda: self.go_page(self.pno + 1)).pack(side="left")
        ttk.Separator(top, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Button(top, text="−", width=3, command=lambda: self.zoom_by(1 / 1.5)).pack(side="left")
        self.zoom_var = tk.StringVar()
        ttk.Label(top, textvariable=self.zoom_var, width=7, anchor="center").pack(side="left")
        ttk.Button(top, text="+", width=3, command=lambda: self.zoom_by(1.5)).pack(side="left")
        ttk.Button(top, text=t("Vừa trang"), command=self.fit).pack(side="left", padx=(4, 0))
        ttk.Separator(top, orient="vertical").pack(side="left", fill="y", padx=8)
        self.buttons = []
        for txt, cmd in (("↶ Hoàn tác", self.undo), ("↷ Làm lại", self.redo), ("Xoá", self.delete)):
            b = ttk.Button(top, text=t(txt), command=cmd)
            b.pack(side="left", padx=(0, 3))
            self.buttons.append(b)
        self.count_var = tk.StringVar()
        ttk.Label(top, textvariable=self.count_var, style="Muted.TLabel").pack(side="right")

        body = ttk.Frame(win, padding=(10, 4, 10, 4))
        body.pack(fill="both", expand=True)
        side = self._scroll_panel(body)
        self.cv = tk.Canvas(body, background=c["canvas"], highlightthickness=0, borderwidth=0, takefocus=1)
        self.cv.pack(side="left", fill="both", expand=True)
        self.build_side(side)
        self._wheel_bind(side)

        bottom = ttk.Frame(win, padding=(10, 4, 10, 10))
        bottom.pack(fill="x")
        self.hint = tk.StringVar()
        ttk.Label(bottom, textvariable=self.hint, style="Muted.TLabel", wraplength=760, justify="left").pack(
            side="left", fill="x", expand=True)
        ttk.Button(bottom, text=t("Đóng"), command=self.on_close).pack(side="right")
        self.btn_save_as = ttk.Button(bottom, text=t("Lưu thành…"), command=lambda: self.save(as_new=True))
        self.btn_save_as.pack(side="right", padx=(0, 6))
        self.btn_save = ttk.Button(bottom, text=t("Lưu"), command=self.save,
                                   style="Accent.TButton" if app_has_accent(app) else "TButton")
        self.btn_save.pack(side="right", padx=(0, 6))
        self.buttons += [self.btn_save, self.btn_save_as]

        cv = self.cv
        cv.bind("<Configure>", lambda e: self.fit() if self.fitted else self.schedule_render(80))
        cv.bind("<MouseWheel>", lambda e: self.zoom_by(1.25 if e.delta > 0 else 1 / 1.25, e.x, e.y))
        cv.bind("<ButtonPress-1>", self.on_press)
        cv.bind("<B1-Motion>", self.on_drag)
        cv.bind("<ButtonRelease-1>", self.on_release)
        cv.bind("<Double-Button-1>", self.on_double)
        cv.bind("<Motion>", self.on_hover)
        for b in ("2", "3"):
            cv.bind(f"<ButtonPress-{b}>", lambda e: self.start_pan(e))
            cv.bind(f"<B{b}-Motion>", self.on_drag)
            cv.bind(f"<ButtonRelease-{b}>", self.on_release)
        keys = {"<Delete>": self.delete, "<Control-z>": self.undo, "<Control-y>": self.redo,
                "<Control-Z>": self.redo, "<Control-s>": self.save, "<Control-c>": self.copy,
                "<Control-v>": self.paste, "<Escape>": self.escape, "<Return>": self.close_poly,
                "<Prior>": lambda: self.go_page(self.pno - 1), "<Next>": lambda: self.go_page(self.pno + 1)}
        for k, fn in keys.items():
            win.bind(k, lambda e, fn=fn: None if self._typing(e) else (fn(), "break")[1])
        win.bind("<BackSpace>", lambda e: None if self._typing(e) else (self.back(), "break")[1])
        for k, (dx, dy) in (("Left", (-1, 0)), ("Right", (1, 0)), ("Up", (0, -1)), ("Down", (0, 1))):
            win.bind(f"<{k}>", lambda e, d=(dx, dy): None if self._typing(e) else (self.nudge(*d, e), "break")[1])
            win.bind(f"<Shift-{k}>", lambda e, d=(dx, dy): None if self._typing(e) else
                     (self.nudge(d[0] * 10, d[1] * 10, e), "break")[1])
        win.bind("<Key>", self.on_key)
        win.protocol("WM_DELETE_WINDOW", self.on_close)
        app.dialog_chrome(win)
        self.update_title()
        cv.focus_set()

    def _scroll_panel(self, body) -> ttk.Frame:
        """Cột bên phải cuộn được (màn hình thấp: thuộc tính dài vẫn xem hết)."""
        holder = ttk.Frame(body)
        holder.pack(side="right", fill="y", padx=(8, 0))
        bg = ttk.Style(self.win).lookup("TFrame", "background") or self.app.colors["field"]
        pc = self.panel_cv = tk.Canvas(holder, width=SIDE_W, highlightthickness=0, borderwidth=0, background=bg)
        sb = self.panel_sb = ttk.Scrollbar(holder, orient="vertical", command=pc.yview)
        pc.configure(yscrollcommand=sb.set)
        pc.pack(side="left", fill="y")
        inner = ttk.Frame(pc, width=SIDE_W)
        pc.create_window(0, 0, window=inner, anchor="nw", width=SIDE_W)

        def fit_scroll(_e=None):
            pc.configure(scrollregion=(0, 0, SIDE_W, inner.winfo_reqheight()))
            if inner.winfo_reqheight() > pc.winfo_height() + 2:
                if not sb.winfo_ismapped():
                    sb.pack(side="right", fill="y")
            elif sb.winfo_ismapped():
                sb.pack_forget()
                pc.yview_moveto(0)
        inner.bind("<Configure>", fit_scroll)
        pc.bind("<Configure>", fit_scroll)
        return inner

    def _wheel_bind(self, w):
        """Lăn chuột trên cột bên phải: cuộn cột (trừ ô nhập, hộp chọn – lăn ở đó giữ hành vi riêng)."""
        if not isinstance(w, (ttk.Entry, ttk.Spinbox, ttk.Combobox, tk.Entry)):
            w.bind("<MouseWheel>", lambda e: self.panel_cv.yview_scroll(-1 if e.delta > 0 else 1, "units")
                   if self.panel_sb.winfo_ismapped() else None)
        for c_ in w.winfo_children():
            self._wheel_bind(c_)

    def build_side(self, side):
        tools = ttk.LabelFrame(side, text=t("Công cụ"), padding=(6, 4))
        tools.pack(fill="x")
        self.tool = tk.StringVar(value="select")
        ttk.Style(self.win).configure("Mk.Toolbutton", anchor="w", padding=(6, 2))
        for k, (code, label, key) in enumerate(TOOLS):
            rb = ttk.Radiobutton(tools, text=t(label), value=code, variable=self.tool, style="Mk.Toolbutton",
                                 command=lambda c=code: self.set_tool(c))
            rb.grid(row=k // 2, column=k % 2, sticky="ew", padx=1, pady=1)
        tools.columnconfigure(0, weight=1)
        tools.columnconfigure(1, weight=1)

        props = self.props = ttk.LabelFrame(side, text=t("Thuộc tính"), padding=(8, 4))
        props.pack(fill="x", pady=(8, 0))
        props.columnconfigure(1, weight=1)
        self.v = {
            "color": tk.StringVar(), "width": tk.StringVar(), "size": tk.StringVar(), "opacity": tk.StringVar(),
            "fill": tk.StringVar(), "fill_on": tk.BooleanVar(), "fill_op": tk.StringVar(), "bg": tk.BooleanVar(),
            "frame": tk.BooleanVar(), "kind": tk.StringVar(), "label": tk.StringVar(), "heads2": tk.BooleanVar(),
            "white": tk.BooleanVar(), "st_kind": tk.StringVar(), "st_text": tk.StringVar(),
            "st_date": tk.StringVar(), "st_bottom": tk.StringVar(),
        }
        self.rows: dict[str, list] = {}
        r = 0

        def row(key, *widgets):
            nonlocal r
            self.rows.setdefault(key, [])
            for col, w in widgets:
                w.grid(row=r, column=col, columnspan=2 if col == 0 and len(widgets) == 1 else 1, sticky="w",
                       pady=2, padx=(0, 6) if col == 0 else 0)
                self.rows[key].append(w)
            r += 1

        self.swatches = {}
        row("color", (0, self._palette(props, "color")))
        row("width", (0, ttk.Label(props, text=t("Nét (mm)"))),
            (1, ttk.Spinbox(props, textvariable=self.v["width"], from_=0.05, to=10, increment=0.05, width=7)))
        row("size", (0, ttk.Label(props, text=t("Cỡ (pt)"))),
            (1, ttk.Spinbox(props, textvariable=self.v["size"], from_=2, to=400, increment=1, width=7)))
        row("opacity", (0, ttk.Label(props, text=t("Độ đậm (%)"))),
            (1, ttk.Spinbox(props, textvariable=self.v["opacity"], from_=5, to=100, increment=5, width=7)))
        row("fill", (0, ttk.Checkbutton(props, text=t("Tô bên trong"), variable=self.v["fill_on"])))
        row("fillpal", (0, self._palette(props, "fill")))
        row("fillpal", (0, ttk.Label(props, text=t("Độ đậm tô (%)"))),
            (1, ttk.Spinbox(props, textvariable=self.v["fill_op"], from_=5, to=100, increment=5, width=7)))
        row("textopt", (0, ttk.Checkbutton(props, text=t("Nền trắng"), variable=self.v["bg"])),
            (1, ttk.Checkbutton(props, text=t("Khung"), variable=self.v["frame"])))
        row("symopt", (0, ttk.Combobox(props, textvariable=self.v["kind"], state="readonly", width=27,
                                       values=[t(lab) for _, lab in SYMBOL_LABELS])))
        row("symopt", (0, ttk.Label(props, text=t("Chữ / số bên trong"))),
            (1, ttk.Entry(props, textvariable=self.v["label"], width=8)))
        row("arrowopt", (0, ttk.Checkbutton(props, text=t("Mũi tên hai đầu"), variable=self.v["heads2"])))
        self.img_name = tk.StringVar(value=t("(chưa chọn ảnh)"))
        row("imgopt", (0, ttk.Button(props, text=t("Chọn ảnh…"), command=self.choose_image)))
        row("imgopt", (0, ttk.Label(props, textvariable=self.img_name, style="Muted.TLabel", wraplength=230)))
        row("imgopt", (0, ttk.Checkbutton(props, text=t("Bỏ nền trắng (ảnh quét)"), variable=self.v["white"])))
        self.st_shelf = StampShelf(props, self.stamp_values, self.apply_saved_stamp, lambda m: self.hint.set(m),
                                   width=20, stacked=True)
        row("stampopt", (0, ttk.Label(props, text=t("Dấu đã lưu"))))
        row("stampopt", (0, self.st_shelf.frame))
        kinds = ttk.Frame(props)
        for val, lab in STAMP_KINDS:
            if val != "watermark":
                ttk.Radiobutton(kinds, text=t(lab), value=val, variable=self.v["st_kind"]).pack(anchor="w")
        row("stampopt", (0, kinds))
        row("stampopt", (0, ttk.Label(props, text=t("Chữ"))),
            (1, ttk.Combobox(props, textvariable=self.v["st_text"], width=12, values=STAMP_TEXTS)))
        row("stampopt", (0, ttk.Label(props, text=t("Ngày"))), (1, ttk.Entry(props, textvariable=self.v["st_date"],
                                                                           width=14)))
        row("stampopt", (0, ttk.Label(props, text=t("Tên (dòng dưới)"))),
            (1, ttk.Entry(props, textvariable=self.v["st_bottom"], width=14)))
        for name, var in self.v.items():
            var.trace_add("write", lambda *_a, n=name: self.on_prop(n))

        acts = ttk.Frame(side)
        acts.pack(fill="x", pady=(8, 0))
        for txt, cmd in (("Chép", self.copy), ("Dán", self.paste)):
            b = ttk.Button(acts, text=t(txt), command=cmd)
            b.pack(side="left", padx=(0, 3))
        b = ttk.Button(side, text=t("Chép sang mọi trang"), command=self.copy_all_pages)
        b.pack(fill="x", pady=(4, 0))

    def _palette(self, parent, key):
        f = ttk.Frame(parent)
        self.swatches[key] = []
        for col in PALETTE:
            s = tk.Label(f, background=col, width=2, height=1, relief="flat", borderwidth=2, cursor="hand2")
            s.pack(side="left", padx=1)
            s.bind("<Button-1>", lambda e, k=key, c_=col: self.v[k].set(c_))
            self.swatches[key].append((col, s))
        more = ttk.Button(f, text="…", width=2, command=lambda k=key: self.pick_color(k))
        more.pack(side="left", padx=(3, 0))
        return f

    def pick_color(self, key):
        res = colorchooser.askcolor(color=self.v[key].get() or "#d00000", parent=self.win)
        if res and res[1]:
            self.v[key].set(res[1].lower())

    def _mark_swatches(self):
        for key, lst in self.swatches.items():
            cur = self.v[key].get().lower()
            for col, s in lst:
                on = col == cur
                s.configure(relief="solid" if on else "flat", highlightthickness=0,
                            borderwidth=2 if on else 1)

    @staticmethod
    def _typing(e) -> bool:
        w = e.widget
        return isinstance(w, (tk.Entry, ttk.Entry, tk.Text, ttk.Spinbox, ttk.Combobox, tk.Spinbox))

    def on_key(self, e):
        if self._typing(e) or e.state & 0x4 or not e.char:
            return
        ch = e.char.upper()
        if ch == "F":
            self.fit()
            return
        if ch in "+=":
            self.zoom_by(1.5)
            return
        if ch == "-":
            self.zoom_by(1 / 1.5)
            return
        for code, _, key in TOOLS:
            if key == ch:
                self.tool.set(code)
                self.set_tool(code)
                return

    def update_title(self):
        self.win.title(t("Ghi chú, ký hiệu, tô màu") + f" – {self.path.name}" + (" *" if self.dirty() else ""))
        self.page_var.set(t("Trang {i} / {n}", i=self.pno + 1, n=self.n))
        n_page = len(self.items.get(self.pno, []))
        n_all = sum(len(v) for v in self.items.values())
        self.count_var.set("" if not n_all and not self.dirty() else
                           t("Trang này: {a} ghi chú · cả file: {b} (chưa lưu)", a=n_page, b=n_all) if self.dirty()
                           else t("Trang này: {a} ghi chú · cả file: {b} (đã lưu, vẫn sửa được)", a=n_page, b=n_all))

    # ------------------------------------------------------------------ công cụ, thuộc tính
    def set_tool(self, code: str):
        self.cancel_poly()
        self.tool.set(code)
        if code != "select":
            self.select(None)
        self.load_props(code, None)
        self.hint.set(wrap_cjk(t(HINTS[code])))
        self.cv.configure(cursor="arrow" if code == "select" else "crosshair")
        if code == "image" and self.image is None:
            self.win.after(10, self.choose_image)

    def load_props(self, tool: str, item: dict | None):
        """Đưa thuộc tính (của ghi chú đang chọn, hoặc kiểu mặc định của công cụ) lên cột bên phải."""
        st = dict(self.styles.get(tool, _BASE))
        if item is not None:
            st.update(color=item.get("color", st["color"]), width=round(item.get("width", 1.0) / M.MM, 2),
                      size=round(item.get("size", st["size"]), 1), opacity=round(item.get("opacity", 1.0) * 100),
                      fill=item.get("fill") or st["fill"], fill_on=bool(item.get("fill")),
                      fill_op=round(item.get("fill_opacity", 0.35) * 100), bg=bool(item.get("bg")),
                      frame=bool(item.get("frame")), kind=item.get("kind", st["kind"]),
                      label=item.get("text", "") if item["type"] == "symbol" else st["label"],
                      heads2=item.get("heads", 0) == 2)
            if item["type"] == "stamp":
                st.update(st_kind=item.get("kind", "date"), st_text=item.get("text", ""),
                          st_date=item.get("date", ""), st_bottom=item.get("bottom", ""))
                if item.get("kind") == pdf_edit.EXCEL_KIND and item.get("data"):
                    self.styles["stamp"]["st_data"] = item["data"]
        self.loading = True
        try:
            for k, var in self.v.items():
                val = st.get(k)
                if k == "kind":
                    val = t(dict(SYMBOL_LABELS).get(val, "✓ Đúng"))
                if isinstance(var, tk.BooleanVar):
                    var.set(bool(val))
                else:
                    var.set("" if val is None else (f"{val:g}" if isinstance(val, float) else str(val)))
        finally:
            self.loading = False
        self._mark_swatches()
        self.ctx = tool_of(item) if item is not None else tool
        self._show_rows()

    def _show_rows(self):
        ctx = self.ctx
        vis = {k for k, s in SHOW.items() if ctx in s} | {"opacity"}
        if "fill" in vis and self.v["fill_on"].get():
            vis.add("fillpal")
        if ctx == "select":
            vis = set()
        for key, ws in self.rows.items():
            for w in ws:
                if key in vis:
                    w.grid()
                else:
                    w.grid_remove()
        self.props.configure(text=t("Thuộc tính") + (f" – {t(dict((c, l) for c, l, _ in TOOLS)[ctx])}"
                                                     if ctx != "select" else ""))

    def _num(self, name, default, lo, hi):
        try:
            v = float(self.v[name].get().replace(",", "."))
        except ValueError:
            return None
        return min(max(v, lo), hi) if math.isfinite(v) else default

    def on_prop(self, name: str):
        if self.loading:
            return
        if name == "st_kind":                               # sang dấu tên: chữ 承認… đổi thành tên đã lưu (印)
            k = self.v["st_kind"].get()
            if k == pdf_edit.EXCEL_KIND and not self.styles["stamp"].get("st_data"):
                self.loading = True                         # chưa có dấu Excel: chọn file trước
                try:
                    self.v["st_kind"].set(self.styles["stamp"].get("st_kind", "date"))
                finally:
                    self.loading = False
                self.st_shelf.from_excel()
                return
            if k in pdf_edit.NAME_KINDS and self.v["st_text"].get().strip() in STAMP_TEXTS + ("",):
                self.v["st_text"].set(saved_name_text())
            elif k not in pdf_edit.NAME_KINDS and self.v["st_text"].get().strip() == "印":
                self.v["st_text"].set("承認")
        if name in ("color", "fill"):
            self._mark_swatches()
        if name == "fill_on":
            self._show_rows()
        val = self._value(name)
        if val is None:
            return
        tool = tool_of(self.sel) if self.sel is not None else self.tool.get()
        if tool in self.styles:
            self.styles[tool][name] = val
        it = self.sel
        if it is None:
            return
        key = (id(it), name)
        if self.last_push != key:
            self.push()
            self.last_push = key
        self._set_item_prop(it, name, val)
        self.changed(keep_push=True)

    def _value(self, name):
        if name in ("width", "size", "opacity", "fill_op"):
            lo, hi = {"width": (0.05, 10), "size": (2, 400), "opacity": (5, 100), "fill_op": (5, 100)}[name]
            return self._num(name, lo, lo, hi)
        if name == "kind":
            lab = self.v["kind"].get()
            return next((c for c, l_ in SYMBOL_LABELS if t(l_) == lab), "check")
        return self.v[name].get()

    def _set_item_prop(self, it, name, val):
        tp = it["type"]
        if name == "color":
            it["color"] = val
        elif name == "width":
            it["width"] = val * M.MM
        elif name == "size" and tp in ("text", "symbol", "stamp"):
            it["size"] = val
        elif name == "opacity":
            it["opacity"] = val / 100
        elif name in ("fill_on", "fill") and tp in SHOW["fill"]:
            it["fill"] = self.v["fill"].get() if self.v["fill_on"].get() else None
        elif name == "fill_op":
            it["fill_opacity"] = val / 100
        elif name in ("bg", "frame") and tp == "text":
            it[name] = bool(val)
        elif name == "kind" and tp == "symbol":
            it["kind"] = val
        elif name == "label" and tp == "symbol":
            it["text"] = val
        elif name == "heads2" and tp == "line" and it.get("heads"):
            it["heads"] = 2 if val else 1
        elif name.startswith("st_") and tp == "stamp":
            it[{"st_kind": "kind", "st_text": "text", "st_date": "date", "st_bottom": "bottom"}[name]] = val
            if name == "st_kind":
                if val == pdf_edit.EXCEL_KIND:
                    it["data"] = self.styles["stamp"].get("st_data")
                else:
                    it.pop("data", None)

    # ------------------------------------------------------------------ dấu đã lưu
    def stamp_values(self) -> dict:
        v = self.v
        return dict(kind=v["st_kind"].get() or "date", text=v["st_text"].get().strip(),
                    date=v["st_date"].get().strip() if v["st_kind"].get() in ("date", "box") else "",
                    bottom=v["st_bottom"].get().strip() if v["st_kind"].get() == "date" else "",
                    size=self._value("size"), color=v["color"].get() or "#d00000",
                    opacity=self._value("opacity") / 100,
                    data=self.styles["stamp"].get("st_data") if v["st_kind"].get() == pdf_edit.EXCEL_KIND else None)

    def apply_saved_stamp(self, d: dict):
        """Đặt các ô theo dấu đã lưu: áp cho kiểu dấu mới đóng và cho con dấu đang chọn (một bước hoàn tác)."""
        vals = {"st_kind": d.get("kind", "date"), "st_text": d.get("text", ""), "st_date": d.get("date", ""),
                "st_bottom": d.get("bottom", ""), "size": f"{float(d.get('size', 12)):g}",
                "color": stamp_lib_hex(d.get("color", "#d00000")),
                "opacity": str(round(float(d.get("opacity", 1.0)) * 100))}
        it = self.sel if self.sel is not None and self.sel["type"] == "stamp" else None
        if d.get("kind") == pdf_edit.EXCEL_KIND:
            self.styles["stamp"]["st_data"] = d.get("data")
        self.loading = True
        try:
            for k, val in vals.items():
                self.v[k].set(val)
        finally:
            self.loading = False
        self._mark_swatches()
        for k in vals:
            self.styles["stamp"][k] = self._value(k)
        if it is not None:
            self.push()
            self.last_push = None
            for k in vals:
                self._set_item_prop(it, k, self._value(k))
            self.changed(keep_push=True)
        elif self.tool.get() == "stamp":
            self.load_props("stamp", None)

    def new_item(self, kind: str, pts) -> dict:
        s = self.styles.get(self.tool.get(), _BASE)
        it = dict(type=kind, pts=[tuple(p) for p in pts], color=s["color"], width=s["width"] * M.MM,
                  opacity=s["opacity"] / 100)
        if kind in ("text", "symbol", "stamp"):
            it["size"] = s["size"]
        if kind in ("rect", "ellipse", "cloud", "symbol"):
            it["fill"] = s["fill"] if s["fill_on"] else None
            it["fill_opacity"] = s["fill_op"] / 100
        if kind == "text":
            it.update(bg=s["bg"], frame=s["frame"])
        if kind == "symbol":
            it.update(kind=s["kind"], text=s["label"])
        if kind == "line":
            it["heads"] = (2 if s["heads2"] else 1) if self.tool.get() == "arrow" else 0
        if kind == "stamp":
            it.update(kind=s["st_kind"], text=s["st_text"], date=s["st_date"], bottom=s["st_bottom"])
            if s["st_kind"] == pdf_edit.EXCEL_KIND and s.get("st_data"):
                it["data"] = s["st_data"]
        return it

    # ------------------------------------------------------------------ ảnh chữ ký
    def choose_image(self):
        f = filedialog.askopenfilename(parent=self.win, title=t("Chọn ảnh chữ ký / con dấu"),
                                       filetypes=[(t("Ảnh"), "*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp"),
                                                  (t("Mọi file"), "*.*")])
        if not f:
            if self.image is None and self.tool.get() == "image" and self.sel is None:
                self.tool.set("select")
                self.set_tool("select")
            return
        try:
            png, w, h = M.prepare_image(Path(f).read_bytes(), self.v["white"].get())
        except Exception as exc:
            messagebox.showerror(self.app.app_title, t("Không đọc được ảnh {f}: {e}", f=Path(f).name, e=exc),
                                 parent=self.win)
            return
        self.image = (png, w, h, Path(f).name)
        self.img_name.set(Path(f).name + f"  ({w}×{h})")
        it = self.sel
        if it is not None and it["type"] == "image":           # đổi ảnh của ghi chú đang chọn, giữ bề rộng
            self.push()
            g = geo(it)
            it["data"] = png
            it["pts"] = [(g.x0, g.y0), (g.x1, g.y0 + g.width * h / w)]
            self.changed()

    # ------------------------------------------------------------------ toạ độ, xem trang
    def to_page(self, x, y):
        return (x - self.ox) / self.z, (y - self.oy) / self.z

    def to_canvas(self, px, py):
        return self.ox + px * self.z, self.oy + py * self.z

    def visible(self) -> pymupdf.Rect | None:
        w, h = self.cv.winfo_width(), self.cv.winfo_height()
        x0, y0 = self.to_page(0, 0)
        x1, y1 = self.to_page(w, h)
        r = pymupdf.Rect(max(0, x0), max(0, y0), min(self.wh[0], x1), min(self.wh[1], y1))
        return None if r.is_empty or r.width < 0.5 or r.height < 0.5 else r

    def fit(self):
        w, h = max(self.cv.winfo_width(), 50), max(self.cv.winfo_height(), 50)
        W, H = self.wh
        self.z = min(w / W, h / H) * 0.97
        self.ox, self.oy = (w - W * self.z) / 2, (h - H * self.z) / 2
        self.fitted = True
        self.schedule_render(0)

    def zoom_by(self, f, cx=None, cy=None):
        self.fitted = False
        if cx is None:
            cx, cy = self.cv.winfo_width() / 2, self.cv.winfo_height() / 2
        nz = min(max(self.z * f, MIN_Z), MAX_Z)
        f = nz / self.z
        self.ox = cx - (cx - self.ox) * f
        self.oy = cy - (cy - self.oy) * f
        self.z = nz
        self.cv.delete("layer", "sel")
        self.schedule_render(110)

    def go_page(self, i: int):
        if not 0 <= i < self.n or i == self.pno:
            return
        self.cancel_poly()
        self.select(None)
        self.pno = i
        self.cv.delete("page", "layer", "sel", "drag", "rubber")
        self.update_title()
        self.fit()

    def schedule_render(self, delay=120):
        if self.render_job:
            self.win.after_cancel(self.render_job)
        self.render_job = self.win.after(delay, self.render)
        self.zoom_var.set(f"{self.z / (96 / 72) * 100:.0f} %")

    def render(self):
        self.render_job = None
        clip = self.visible()
        if clip is None:
            self.cv.delete("page", "layer")
            return
        key = (self.path, self.pno, round(self.z, 6), tuple(round(v, 2) for v in clip))
        self.render_key = key
        threading.Thread(target=self._render, args=(key, self.path, self.pno, self.z, clip), daemon=True).start()

    def _render(self, key, path, pno, z, clip):
        try:
            with pdf_edit.open_pdf(path, self.password) as d:
                pdf_edit.strip_markups(d, pno)          # ghi chú đã lưu: vẽ riêng ở lớp sửa được, không vẽ hai lần
                pix = d.reload_page(d[pno]).get_pixmap(matrix=pymupdf.Matrix(z, z), clip=clip, alpha=False)
            self.events.put(("tile", key, pix.tobytes("png"), clip))
        except Exception as exc:
            bugreport.note(exc, "ghi chú: vẽ trang")
            self.events.put(("err", str(exc)))

    def poll(self):
        if self.closed:
            return
        try:
            while True:
                ev = self.events.get_nowait()
                if ev[0] == "tile" and ev[1] == self.render_key:
                    _, _, png, clip = ev
                    self.page_img = tk.PhotoImage(data=base64.b64encode(png))
                    self.cv.delete("page")
                    x, y = self.to_canvas(clip.x0, clip.y0)
                    self.cv.create_image(x, y, image=self.page_img, anchor="nw", tags="page")
                    self.cv.tag_lower("page")
                    if self.drag is None or self.drag["kind"] == "pan":
                        self.draw_layer()
                        self.draw_sel()
                elif ev[0] == "err":
                    self.hint.set(t("Lỗi: ") + ev[1])
                elif ev[0] == "saved":
                    self._saved(*ev[1:])
                elif ev[0] == "save_err":
                    self.set_busy(False)
                    self.hint.set(ev[1])
                    messagebox.showerror(self.app.app_title, ev[1], parent=self.win)
        except queue.Empty:
            pass
        self.win.after(50, self.poll)

    def draw_layer(self, hide=None):
        """Mọi ghi chú của trang (trừ cái đang kéo) thành một ảnh trong suốt phủ lên trang."""
        self.layer_job = None
        self.cv.delete("layer")
        self.layer_img = None
        items = [it for it in self.items.get(self.pno, []) if it is not hide]
        clip = self.visible()
        if not items or clip is None:
            return
        try:
            png = M.layer_png(items, self.wh, self.z, clip)
        except Exception as exc:
            self.hint.set(t("Lỗi: ") + str(exc))
            return
        self.layer_img = tk.PhotoImage(data=base64.b64encode(png))
        x, y = self.to_canvas(clip.x0, clip.y0)
        self.cv.create_image(x, y, image=self.layer_img, anchor="nw", tags="layer")
        self.cv.tag_raise("layer", "page")

    def draw_drag(self, it):
        """Riêng ghi chú đang kéo / đổi cỡ: vẽ lại ngay ở mỗi bước chuột."""
        self.cv.delete("drag")
        clip = self.visible()
        if clip is None:
            return
        try:
            png, r = M.render_png(it, self.z, self.wh, clip)
        except Exception:
            return
        if png is None:
            return
        self.drag_img = tk.PhotoImage(data=base64.b64encode(png))
        x, y = self.to_canvas(r.x0, r.y0)
        self.cv.create_image(x, y, image=self.drag_img, anchor="nw", tags="drag")

    def handles(self, it) -> list[tuple[str, float, float]]:
        if it["type"] == "line":
            return [("p0", *self.to_canvas(*it["pts"][0])), ("p1", *self.to_canvas(*it["pts"][-1]))]
        if it["type"] in ("text", "symbol", "stamp"):
            b = M.bbox(it, self.wh)
            return [("se", *self.to_canvas(b.x1, b.y1))]
        g = geo(it)
        return [("nw", *self.to_canvas(g.x0, g.y0)), ("ne", *self.to_canvas(g.x1, g.y0)),
                ("se", *self.to_canvas(g.x1, g.y1)), ("sw", *self.to_canvas(g.x0, g.y1))]

    def draw_sel(self):
        self.cv.delete("sel")
        it = self.sel
        if it is None:
            return
        acc = self.app.colors["accent"]
        b = M.bbox(it, self.wh)
        x0, y0 = self.to_canvas(b.x0, b.y0)
        x1, y1 = self.to_canvas(b.x1, b.y1)
        if it["type"] != "line":
            self.cv.create_rectangle(x0 - 3, y0 - 3, x1 + 3, y1 + 3, outline=acc, dash=(4, 3), tags="sel")
        for _, hx, hy in self.handles(it):
            self.cv.create_rectangle(hx - 4, hy - 4, hx + 4, hy + 4, outline=acc, fill="white", width=1.5,
                                     tags="sel")

    def changed(self, keep_push=False):
        if not keep_push:
            self.last_push = None
        self.draw_layer()
        self.draw_sel()
        self.update_title()

    # ------------------------------------------------------------------ chọn, hoàn tác
    def select(self, it):
        self.sel = it
        self.last_push = None
        if it is not None:
            self.load_props(tool_of(it), it)
        elif hasattr(self, "rows"):
            self.load_props(self.tool.get(), None)
        self.draw_sel()

    def item_at(self, p):
        tol = 5 / self.z
        for it in reversed(self.items.get(self.pno, [])):
            if M.hit(it, p, tol, self.wh):
                return it
        return None

    def handle_at(self, x, y):
        if self.sel is None:
            return None
        for name, hx, hy in self.handles(self.sel):
            if abs(x - hx) <= 6 and abs(y - hy) <= 6:
                return name
        return None

    def _snapshot(self):
        sel = None
        if self.sel is not None:
            lst = self.items.get(self.pno, [])
            sel = next((k for k, it in enumerate(lst) if it is self.sel), None)
        return copy.deepcopy(self.items), self.pno, sel

    def push(self):
        self.undo_stack.append(self._snapshot())
        del self.undo_stack[:-200]
        self.redo_stack.clear()

    def _restore(self, snap):
        items, pno, sel = snap
        self.items = items
        if pno != self.pno:
            self.pno = pno
            self.cv.delete("page")
            self.fit()
        lst = self.items.get(self.pno, [])
        self.select(lst[sel] if sel is not None and sel < len(lst) else None)
        self.changed()

    def undo(self):
        if self.undo_stack and not self.busy:
            self.redo_stack.append(self._snapshot())
            self._restore(self.undo_stack.pop())

    def redo(self):
        if self.redo_stack and not self.busy:
            self.undo_stack.append(self._snapshot())
            self._restore(self.redo_stack.pop())

    def delete(self):
        if self.poly:
            self.back()
            return
        if self.sel is None:
            return
        self.push()
        self.page_items().remove(self.sel)
        self.select(None)
        self.changed()

    def nudge(self, dx, dy, e=None):
        if self.sel is None:
            if e is not None and self.tool.get() == "select":       # không chọn gì: mũi tên cuộn trang
                self.ox -= dx * 40
                self.oy -= dy * 40
                self.fitted = False
                self.cv.move("all", -dx * 40, -dy * 40)
                self.schedule_render(120)
            return
        key = (id(self.sel), "nudge")
        if self.last_push != key:
            self.push()
        M.move(self.sel, dx / self.z, dy / self.z)
        self.changed()
        self.last_push = key

    def copy(self):
        if self.sel is not None:
            self.clip = copy.deepcopy(self.sel)

    def paste(self):
        if self.clip is None:
            return
        it = copy.deepcopy(self.clip)
        b = M.bbox(it, self.wh)
        if any(M.bbox(o, self.wh) == b for o in self.items.get(self.pno, [])):
            M.move(it, 10 / self.z, 10 / self.z)               # dán chồng đúng chỗ cũ: lệch ra cho thấy
        self.push()
        self.page_items().append(it)
        self.clip = copy.deepcopy(it)
        self.select(it)
        self.changed()

    def copy_all_pages(self):
        """Chép ghi chú đang chọn sang mọi trang khác – cùng chỗ tương đối (trang khác khổ cũng đúng góc)."""
        it = self.sel
        if it is None:
            messagebox.showinfo(self.app.app_title, t("Chọn một ghi chú trước (công cụ ↖ Chọn)."), parent=self.win)
            return
        if self.n < 2:
            return
        self.push()
        W, H = self.wh
        b = M.bbox(it, self.wh)
        cx, cy = (b.x0 + b.x1) / 2 / W, (b.y0 + b.y1) / 2 / H
        for i in range(self.n):
            if i == self.pno:
                continue
            w2, h2 = self.sizes[i]
            new = copy.deepcopy(it)
            nb = M.bbox(new, (w2, h2))
            M.move(new, cx * w2 - (nb.x0 + nb.x1) / 2, cy * h2 - (nb.y0 + nb.y1) / 2)
            self.items.setdefault(i, []).append(new)
        self.changed()
        self.hint.set(t("Đã chép sang {n} trang khác.", n=self.n - 1))

    # ------------------------------------------------------------------ chuột
    def start_pan(self, e):
        self.cv.focus_set()
        self.drag = dict(kind="pan", last=(e.x, e.y))

    def on_press(self, e):
        if self.busy:
            return
        self.cv.focus_set()
        p = self.to_page(e.x, e.y)
        tool = self.tool.get()
        shift = bool(e.state & 0x1)
        if tool == "select":
            h = self.handle_at(e.x, e.y)
            if h:
                self.begin_edit(self.sel, "resize", p, h)
                return
            it = self.item_at(p)
            if it is None:
                self.select(None)
                self.start_pan(e)
                return
            if it is not self.sel:
                self.select(it)
            self.begin_edit(it, "move", p)
            return
        if tool == "text":
            self.drag = None
            s = ask_text(self.win, t("Viết chữ lên trang"), dark=bool(self.app.dark_var.get()))
            if s:
                it = self.new_item("text", [p])
                it["text"] = s
                self.add(it)
            return
        if tool == "image":
            if self.image is None:
                self.choose_image()
                if self.image is None:
                    return
            png, w, h, _ = self.image
            s = self.styles["image"]
            ww = s.get("img_w", 25 * M.MM)
            hh = ww * h / w
            it = self.new_item("image", [(p[0] - ww / 2, p[1] - hh / 2), (p[0] + ww / 2, p[1] + hh / 2)])
            it["data"] = png
            self.add(it)
            return
        if tool == "stamp":
            self.add(self.new_item("stamp", [p]))
            return
        if tool == "fill":
            self.click_poly(p, e)
            return
        if tool == "pen":
            it = self.new_item("pen", [p])
            self.drag = dict(kind="pen", item=it, last=(e.x, e.y))
            return
        kind = {"arrow": "line"}.get(tool, tool)
        it = self.new_item(kind, [p] if kind == "symbol" else [p, p])
        self.drag = dict(kind="create", item=it, start=p, shift=shift, x=e.x, y=e.y)
        if kind == "symbol":
            self.draw_drag(it)

    def begin_edit(self, it, kind, p, handle=None):
        self.drag = dict(kind=kind, item=it, start=p, orig=copy.deepcopy(it), handle=handle, moved=False)
        self.draw_layer(hide=it)
        self.draw_drag(it)

    def on_drag(self, e):
        d = self.drag
        if d is None:
            return
        if d["kind"] == "pan":
            lx, ly = d["last"]
            dx, dy = e.x - lx, e.y - ly
            self.ox += dx
            self.oy += dy
            self.fitted = False
            for tag in ("page", "layer", "sel", "drag", "rubber"):
                self.cv.move(tag, dx, dy)
            d["last"] = (e.x, e.y)
            return
        p = self.to_page(e.x, e.y)
        shift = bool(e.state & 0x1)
        it = d["item"]
        if d["kind"] == "pen":
            lx, ly = d["last"]
            if math.hypot(e.x - lx, e.y - ly) < 2:
                return
            it["pts"].append(p)
            w = max(1, it["width"] * self.z)
            self.cv.create_line(lx, ly, e.x, e.y, fill=it["color"], width=w, capstyle="round", tags="rubber")
            d["last"] = (e.x, e.y)
            return
        if d["kind"] == "move":
            o, s = d["orig"], d["start"]
            dx, dy = p[0] - s[0], p[1] - s[1]
            if shift:                                         # Shift: chỉ dời ngang hoặc dọc
                dx, dy = (dx, 0) if abs(dx) >= abs(dy) else (0, dy)
            it["pts"] = [(x + dx, y + dy) for x, y in o["pts"]]
            d["moved"] = d["moved"] or math.hypot(dx, dy) * self.z > 1
            self.draw_drag(it)
            self.draw_sel()
            return
        if d["kind"] == "create":
            s = d["start"]
            if it["type"] == "symbol":
                r = math.hypot(p[0] - s[0], p[1] - s[1])
                if r * self.z > 4:
                    it["size"] = max(4.0, 2 * r)
            else:
                q = p
                if shift and it["type"] == "line":
                    q = _snap45(s, p)
                elif shift and it["type"] in ("rect", "ellipse", "cloud", "mark"):
                    k = max(abs(p[0] - s[0]), abs(p[1] - s[1]))
                    q = (s[0] + math.copysign(k, p[0] - s[0]), s[1] + math.copysign(k, p[1] - s[1]))
                it["pts"] = [s, q]
            self.draw_drag(it)
            return
        if d["kind"] == "resize":
            self.resize_to(it, d["orig"], d["handle"], p, shift)
            d["moved"] = True
            self.draw_drag(it)
            self.draw_sel()

    def resize_to(self, it, o, h, p, shift):
        tp = o["type"]
        if tp == "line":
            k = 0 if h == "p0" else 1
            other = o["pts"][1 - k]
            q = _snap45(other, p) if shift else p
            pts = list(o["pts"])
            pts[k if k == 0 else -1] = q
            it["pts"] = pts
            return
        if tp in ("text", "symbol", "stamp"):
            b = M.bbox(o, self.wh)
            f = max((p[1] - b.y0) / max(b.height, 1e-6), 0.1)
            it["size"] = max(2.0, float(o.get("size", 12)) * f)
            it["pts"] = list(o["pts"])
            nb = M.bbox(it, self.wh)
            M.move(it, b.x0 - nb.x0, b.y0 - nb.y0)
            return
        g = geo(o)
        fx = g.x1 if "w" in h else g.x0                 # góc đối diện đứng yên
        fy = g.y1 if "n" in h else g.y0
        nx, ny = p
        if tp == "image" or shift:                      # ảnh: giữ tỉ lệ
            f = max(abs(nx - fx) / max(g.width, 1e-6), abs(ny - fy) / max(g.height, 1e-6))
            nx = fx + math.copysign(g.width * f, nx - fx)
            ny = fy + math.copysign(g.height * f, ny - fy)
        new = pymupdf.Rect(min(fx, nx), min(fy, ny), max(fx, nx), max(fy, ny))
        sx = new.width / g.width if g.width > 1e-6 else 1.0
        sy = new.height / g.height if g.height > 1e-6 else 1.0
        it["pts"] = [(new.x0 + (x - g.x0) * sx, new.y0 + (y - g.y0) * sy) for x, y in o["pts"]]

    def on_release(self, e):
        d, self.drag = self.drag, None
        if d is None:
            return
        if d["kind"] == "pan":
            self.schedule_render(40)
            return
        self.cv.delete("drag", "rubber")
        it = d["item"]
        if d["kind"] == "pen":
            self.add(it)
            return
        if d["kind"] == "create":
            if it["type"] != "symbol":
                (x0, y0), (x1, y1) = it["pts"]
                if math.hypot(x1 - x0, y1 - y0) * self.z < 4:          # chỉ bấm, không kéo: bỏ
                    self.draw_layer()
                    return
            self.add(it)
            return
        if d["kind"] in ("move", "resize"):
            if d["moved"]:
                new_pts, new_size = it["pts"], it.get("size")
                it["pts"] = d["orig"]["pts"]
                if "size" in d["orig"]:
                    it["size"] = d["orig"]["size"]
                self.push()
                it["pts"] = new_pts
                if new_size is not None:
                    it["size"] = new_size
                if it["type"] == "image":
                    self.styles["image"]["img_w"] = geo(it).width
                if it["type"] in ("text", "symbol", "stamp"):
                    self.load_props(tool_of(it), it)
            self.changed()

    def add(self, it):
        self.push()
        self.page_items().append(it)
        self.select(it)
        self.changed()

    def on_double(self, e):
        tool = self.tool.get()
        if tool == "fill":
            self.close_poly()
            return
        if tool != "select":
            return
        it = self.item_at(self.to_page(e.x, e.y))
        if it is None:
            return
        self.drag = None
        if it["type"] == "text":
            s = ask_text(self.win, t("Sửa chữ"), it.get("text", ""), dark=bool(self.app.dark_var.get()))
            if s and s != it.get("text"):
                self.push()
                it["text"] = s
                self.changed()
        elif it["type"] == "symbol":
            s = ask_text(self.win, t("Chữ / số bên trong ký hiệu"), it.get("text", ""),
                         dark=bool(self.app.dark_var.get()))
            if s is not None and s != it.get("text"):
                self.push()
                it["text"] = s.replace("\n", " ")
                self.load_props("symbol", it)
                self.changed()

    def on_hover(self, e):
        if self.poly and self.tool.get() == "fill":
            self.draw_poly((e.x, e.y))
        elif self.tool.get() == "select" and self.drag is None:
            cur = "arrow"
            if self.handle_at(e.x, e.y):
                cur = "sizing"
            elif self.item_at(self.to_page(e.x, e.y)) is not None:
                cur = "fleur"
            if str(self.cv.cget("cursor")) != cur:
                self.cv.configure(cursor=cur)

    # ------------------------------------------------------------------ vùng tô (bấm từng góc)
    def click_poly(self, p, e):
        if self.poly:
            x0, y0 = self.to_canvas(*self.poly[0])
            if len(self.poly) >= 3 and math.hypot(e.x - x0, e.y - y0) <= 8:
                self.close_poly()
                return
            lx, ly = self.to_canvas(*self.poly[-1])
            if math.hypot(e.x - lx, e.y - ly) < 2:              # bấm thứ hai của nhấp đúp
                return
        self.poly.append(p)
        self.draw_poly((e.x, e.y))

    def draw_poly(self, cursor=None):
        self.cv.delete("rubber")
        if not self.poly:
            return
        s = self.styles["fill"]
        pts = [self.to_canvas(*q) for q in self.poly] + ([cursor] if cursor else [])
        if len(pts) >= 3:
            self.cv.create_polygon(*[v for q in pts for v in q], fill=s["color"], stipple="gray50", outline="",
                                   tags="rubber")
        if len(pts) >= 2:
            self.cv.create_line(*[v for q in pts for v in q], fill=self.app.colors["accent"], width=1.5,
                                tags="rubber")
        for x, y in pts[:len(self.poly)]:
            self.cv.create_rectangle(x - 3, y - 3, x + 3, y + 3, outline=self.app.colors["accent"], fill="white",
                                     tags="rubber")

    def close_poly(self):
        if self.tool.get() != "fill" or not self.poly:
            return
        pts = self.poly
        self.poly = []
        self.cv.delete("rubber")
        if len(pts) >= 3:
            self.add(self.new_item("fill", pts))

    def cancel_poly(self):
        self.poly = []
        if hasattr(self, "cv"):
            self.cv.delete("rubber")

    def back(self):
        if self.poly:
            self.poly.pop()
            self.draw_poly()
        elif self.sel is not None:
            self.delete()

    def escape(self):
        if self.poly:
            self.cancel_poly()
        elif self.drag is not None:
            self.drag = None
            self.cv.delete("drag", "rubber")
            self.changed()
        elif self.tool.get() != "select":
            self.set_tool("select")
        else:
            self.select(None)

    # ------------------------------------------------------------------ lưu
    def set_busy(self, busy: bool, msg: str = ""):
        self.busy = busy
        for b in self.buttons:
            b.configure(state="disabled" if busy else "normal")
        self.cv.configure(cursor="watch" if busy else "arrow" if self.tool.get() == "select" else "crosshair")
        if msg:
            self.hint.set(msg)

    def save(self, as_new: bool = False):
        if self.busy:
            return
        self.close_poly()
        items = {k: copy.deepcopy(v) for k, v in self.items.items() if v}
        if not items and not self._norm(self.saved):
            self.hint.set(t("Chưa có ghi chú nào để lưu."))
            if not as_new:
                return
        elif not as_new and not self.dirty():
            self.hint.set(t("Không có thay đổi nào để lưu."))
            return
        if as_new:
            out = filedialog.asksaveasfilename(parent=self.win, title=t("Lưu thành…"), defaultextension=".pdf",
                                               filetypes=[("PDF", "*.pdf")], initialdir=str(self.path.parent),
                                               initialfile=f"{self.path.stem}_ghichu.pdf")
            if not out:
                return
            out = Path(out)
        else:
            if not self.confirmed and not messagebox.askyesno(
                    self.app.app_title, t("Ghi đè lên file {f}? Muốn giữ bản cũ thì bấm No rồi dùng Lưu thành….",
                                          f=self.path.name), parent=self.win):
                return
            self.confirmed = True
            out = self.path
        self.set_busy(True, t("Đang lưu {f}…", f=out.name))
        src, pw = self.path, self.password

        def work():
            try:
                r = M.apply(src, out, items, password=pw)
                self.events.put(("saved", out, r))
            except PermissionError:
                self.events.put(("save_err", t("Không ghi được {f}: file đang mở ở chương trình khác – đóng file đó "
                                               "rồi thử lại.", f=out.name)))
            except Exception as exc:
                bugreport.note(exc, "ghi chú: lưu")
                self.events.put(("save_err", t("Lỗi khi lưu: ") + str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def _saved(self, out: Path, r: dict):
        replaced = pdf_edit._same(out, self.path)
        markups = getattr(self.app, "markups", {})
        if markups.get(self.path) is self:
            markups.pop(self.path, None)
            markups[out] = self
        self.path = out
        try:
            self._load_sizes()
        except Exception:
            self.password = None
            self._load_sizes()
        self.items = {k: v for k, v in self.items.items() if v and k < self.n}   # vẫn sửa tiếp được
        self.saved = copy.deepcopy(self.items)
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.sel = None
        self.set_busy(False)
        self.pno = min(self.pno, self.n - 1)
        self.load_props(self.tool.get(), None)
        self.cv.delete("layer", "sel", "drag")
        self.schedule_render(0)
        self.update_title()
        msg = t("Đã lưu {f}: {k} ghi chú trên {n} trang, {s}.", f=out.name, k=r["items"], n=r["pages"],
                s=pdf_merge.file_size(r["size"])) + " " + t("Mở lại Ghi chú lúc nào cũng sửa / xoá được.")
        self.hint.set(msg)
        self.app.after_pdf_saved(out, replaced, msg)
        if self.encrypted:
            self.app.write("   ⚠ " + t(UNRESTRICTED), "warn")
        if self.close_after_save:
            self.on_close(force=True)

    def on_close(self, force: bool = False):
        if not force:
            if self.busy:
                return
            if self.dirty():
                ans = messagebox.askyesnocancel(self.app.app_title, t("Lưu các ghi chú vào {f}?", f=self.path.name),
                                                parent=self.win)
                if ans is None:
                    return
                if ans:
                    self.close_after_save = True
                    self.confirmed = True
                    self.save()
                    return
        self.closed = True
        markups = getattr(self.app, "markups", {})
        if markups.get(self.path) is self:
            markups.pop(self.path, None)
        self.win.destroy()
