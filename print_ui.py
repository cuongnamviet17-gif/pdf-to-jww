"""Hộp thoại In JWW ra PDF hàng loạt (Ctrl+P): danh sách file JWW (đổi thứ tự, thêm, bỏ), xem trước file đang chọn
– cả bản vẽ với các vùng in được tự nhận (khung bản vẽ đánh số theo thứ tự trang) hoặc từng trang in đúng như PDF sẽ
ra, phóng / thu / kéo được – chọn vùng in, khổ giấy, vừa khít, đen trắng / màu, và cách xuất: mỗi file JWW một PDF,
mỗi bản vẽ một PDF hoặc gộp tất cả thành một PDF."""
from __future__ import annotations

import base64
import glob
import queue
import re
import threading
import tkinter as tk
from collections import OrderedDict
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import pymupdf

import jwf
import jww_print
from i18n import lang, t, wrap_cjk
import bugreport

AREAS = (("auto", "Tự động (khung bản vẽ / tờ giấy)"), ("frame", "Từng khung bản vẽ (図枠)"),
         ("paper", "Tờ giấy của file (như Jw_cad)"), ("all", "Cả bản vẽ trên 1 trang"))
PAPERS = (("file", "Theo file JWW"), ("A0", "A0"), ("A1", "A1"), ("A2", "A2"), ("A3", "A3"), ("A4", "A4"))
MODES = (("file", "Mỗi file JWW → 1 PDF"), ("sheet", "Mỗi bản vẽ → 1 PDF"), ("merge", "Gộp tất cả → 1 PDF"))
KINDS = {"frame": "khung bản vẽ", "paper": "tờ giấy", "all": "cả bản vẽ"}
COLORS = (("mono", "Đen trắng (như Jw_cad)"), ("color", "Màu (màu bút in của file, như Jw_cad in màu)"))
VIEWS = (("ov", "Toàn bản vẽ"), ("pg", "Trang in"))
JWF_NONE = "Theo từng file JWW (bút in lưu trong file)"
JWF_PICK = "Chọn file JWF khác…"
PV_W, PV_H = 500, 360
MAX_DOCS = 12                       # số bản xem trước giữ trong bộ nhớ


def _code(pairs, label: str) -> str:
    for code, text in pairs:
        if t(text) == label:
            return code
    return pairs[0][0]


def _label(pairs, code: str) -> str:
    return t(dict(pairs).get(code, pairs[0][1]))


def _pct(s: float) -> str:
    return f"{s * 100:.0f}%"


def _err(msg: str) -> str:
    """Lỗi đọc file JWW theo ngôn ngữ giao diện (các lỗi hay gặp của jww.read_jww)."""
    m = re.fullmatch(r"JWW phiên bản (\d+) quá cũ", msg)
    if m:
        return t("JWW phiên bản {v} quá cũ (Jw_cad cũ) – mở bằng Jw_cad rồi lưu lại", v=m.group(1))
    return t(msg) if msg in ("Không phải file JWW", "Không phải file JWF (không có thiết lập màu bút in PCOLLOR)") \
        else msg


def _render_loop(req: queue.Queue, post):
    """Luồng vẽ của ZoomView: chỉ giữ hàng đợi và hàm gửi kết quả (không giữ đối tượng Tk nào – đối tượng Tk phải được
    giải phóng ở luồng chính)."""
    docs: OrderedDict = OrderedDict()
    while True:
        items = [req.get()]
        while True:                                      # chỉ vẽ yêu cầu mới nhất
            try:
                items.append(req.get_nowait())
            except queue.Empty:
                break
        if any(it is None for it in items):
            break
        token, key, data, pno, z, clip = items[-1]
        try:
            doc = docs.get(key)
            if doc is None:
                doc = docs[key] = pymupdf.open(stream=data, filetype="pdf")
                while len(docs) > 4:
                    docs.popitem(last=False)[1].close()
            docs.move_to_end(key)
            pix = doc[pno].get_pixmap(matrix=pymupdf.Matrix(z, z), clip=pymupdf.Rect(*clip), alpha=False)
            post(("tile", token, pix.tobytes("png"), clip, z))
        except Exception as exc:
            post(("tile_err", token, str(exc)))
    for d in docs.values():
        d.close()


class ZoomView:
    """Khung xem trước phóng / thu được: lăn chuột để phóng quanh con trỏ, kéo chuột (nút nào cũng được) để di chuyển,
    nhấp đúp để vừa khung (hoặc mở trang của khung bản vẽ được nhấp). Chỉ vẽ phần đang thấy, đúng độ phân giải của mức
    phóng, ở một luồng riêng; kết quả gửi về qua post(("tile", …)) – hộp thoại chuyển lại cho on_tile()."""
    MAX_Z = 40.0                    # pixel trên 1 pt (≈ 3000 %)

    def __init__(self, cv: tk.Canvas, colors: dict, post, on_zoom=None, on_double=None):
        self.cv, self.colors, self.post = cv, colors, post
        self.on_zoom, self.on_double = on_zoom, on_double
        self.key = self.data = self.place = None
        self.pno = 0
        self.pw = self.ph = 1.0           # cỡ trang (pt)
        self.rects: list = []             # vùng in vẽ chồng lên trang (pt)
        self.hi = None                    # vùng in đang chọn
        self.z, self.ox, self.oy = 1.0, 0.0, 0.0
        self.fitted = True
        self.token = 0
        self.job = None
        self.img = None
        self.drag = None
        self.req: queue.Queue = queue.Queue()
        threading.Thread(target=_render_loop, args=(self.req, post), daemon=True).start()
        cv.bind("<MouseWheel>", self.on_wheel)
        for b in ("1", "2", "3"):
            cv.bind(f"<ButtonPress-{b}>", self.on_press)
            cv.bind(f"<B{b}-Motion>", self.on_drag)
            cv.bind(f"<ButtonRelease-{b}>", self.on_release)
        cv.bind("<Double-Button-1>", self.on_dbl)
        cv.bind("<Motion>", self.on_motion)
        cv.bind("<Configure>", self.on_resize)
        for keys, f in ((("<plus>", "<equal>", "<KP_Add>"), 1.25), (("<minus>", "<KP_Subtract>"), 0.8)):
            for k in keys:
                cv.bind(k, lambda e, f=f: self.zoom_by(f))
        cv.bind("<Key-0>", lambda e: self.fit())

    # ------------------------------------------------------------------ nội dung
    def size(self) -> tuple[int, int]:
        w, h = self.cv.winfo_width(), self.cv.winfo_height()
        if w < 10 or h < 10:                         # chưa hiện lên màn hình: dùng cỡ đặt cho canvas
            w, h = int(self.cv.cget("width")), int(self.cv.cget("height"))
        return max(w, 50), max(h, 50)

    def show(self, key, data: bytes, pno: int, size, place, rects=(), hi=None):
        """Xem trang pno của PDF data. place: chỗ đang xem (file, kiểu xem, trang) – cùng chỗ, cùng cỡ trang (chỉ đổi
        màu / được vẽ lại) thì giữ mức phóng."""
        same_size = abs(size[0] - self.pw) < 0.5 and abs(size[1] - self.ph) < 0.5
        keep = self.data is not None and place == self.place and same_size
        unchanged = keep and key == self.key and pno == self.pno
        self.key, self.data, self.pno, self.place = key, data, pno, place
        self.pw, self.ph = size
        self.rects, self.hi = list(rects), hi
        self.cv.delete("msg", "busy")
        if unchanged:
            self.overlay()
        elif keep:
            self.token += 1
            self.overlay()
            self.schedule(0)
        else:
            self.fit()

    def clear(self, text: str = ""):
        self.key = self.data = self.place = None
        self.rects = []
        self.token += 1
        self.img = None
        self.cv.delete("all")
        if text:
            w, h = self.size()
            self.cv.create_text(w / 2, h / 2, text=text, fill=self.colors["muted"], width=w - 30, justify="center",
                                tags="msg")
        if self.on_zoom:
            self.on_zoom(None)

    def busy(self, text: str):
        """Đang vẽ lại (đổi màu, khổ…): giữ hình cũ, ghi chú ở góc."""
        self.cv.delete("busy")
        self.cv.create_text(10, 8, anchor="nw", text=text, fill=self.colors["accent"], tags="busy",
                            font=("Segoe UI", 9, "bold"))

    # ------------------------------------------------------------------ phóng, kéo
    def to_canvas(self, x: float, y: float) -> tuple[float, float]:
        return self.ox + x * self.z, self.oy + y * self.z

    def to_page(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.ox) / self.z, (y - self.oy) / self.z

    def fit_z(self) -> float:
        w, h = self.size()
        return max(min((w - 16) / self.pw, (h - 16) / self.ph), 1e-4)

    def fit(self):
        if self.data is None:
            return
        w, h = self.size()
        z = self.fit_z()
        if abs(z - self.z) > 1e-9:
            self.cv.delete("page")
        self.z = z
        self.ox, self.oy = (w - self.pw * self.z) / 2, (h - self.ph * self.z) / 2
        self.fitted = True
        self.token += 1
        self.overlay()
        self.schedule(0)

    def zoom_by(self, f: float, cx: float | None = None, cy: float | None = None):
        if self.data is None:
            return
        w, h = self.size()
        if cx is None:
            cx, cy = w / 2, h / 2
        nz = min(max(self.z * f, self.fit_z() * 0.5), self.MAX_Z)
        if abs(nz - self.z) < 1e-9:
            return
        f = nz / self.z
        self.ox = cx - (cx - self.ox) * f            # giữ điểm dưới con trỏ đứng yên
        self.oy = cy - (cy - self.oy) * f
        self.z = nz
        self.fitted = False
        self.token += 1
        for item in self.cv.find_withtag("page"):     # ảnh cũ: giữ chỗ dưới con trỏ tới khi có ảnh đúng mức phóng
            x, y = self.cv.coords(item)
            self.cv.coords(item, cx - (cx - x) * f, cy - (cy - y) * f)
        self.overlay()
        self.schedule(120)

    def zoom_to(self, r):
        """Phóng cho vùng r (pt) vừa khung."""
        if self.data is None:
            return
        w, h = self.size()
        x0, y0, x1, y1 = r
        z = min((w - 30) / max(x1 - x0, 1.0), (h - 30) / max(y1 - y0, 1.0))
        self.z = min(max(z, self.fit_z() * 0.5), self.MAX_Z)
        self.cv.delete("page")
        self.ox = w / 2 - (x0 + x1) / 2 * self.z
        self.oy = h / 2 - (y0 + y1) / 2 * self.z
        self.fitted = False
        self.token += 1
        self.overlay()
        self.schedule(0)

    def percent(self) -> float:
        """Mức phóng so với cỡ thật của giấy trên màn hình (96 dpi)."""
        return self.z / (96 / 72) * 100

    def on_resize(self, e):
        if self.data is None:
            return
        if self.fitted:
            self.fit()
        else:
            self.schedule(60)

    def on_wheel(self, e):
        self.zoom_by(1.25 if e.delta > 0 else 0.8, e.x, e.y)

    def on_press(self, e):
        self.cv.focus_set()
        self.drag = (e.x, e.y)

    def on_drag(self, e):
        if not self.drag or self.data is None:
            return
        dx, dy = e.x - self.drag[0], e.y - self.drag[1]
        self.drag = (e.x, e.y)
        self.ox += dx
        self.oy += dy
        self.fitted = False
        self.cv.move("view", dx, dy)

    def on_release(self, e):
        if self.drag:
            self.drag = None
            self.schedule(60)

    def hit(self, x: float, y: float) -> int | None:
        """Vùng in (nhỏ nhất) dưới điểm canvas (x, y)."""
        px, py = self.to_page(x, y)
        best = None
        for i, (x0, y0, x1, y1) in enumerate(self.rects):
            if x0 <= px <= x1 and y0 <= py <= y1:
                a = (x1 - x0) * (y1 - y0)
                if best is None or a < best[0]:
                    best = (a, i)
        return None if best is None else best[1]

    def on_motion(self, e):
        over = self.data is not None and self.rects and self.hit(e.x, e.y) is not None
        self.cv.configure(cursor="hand2" if over else "fleur")

    def on_dbl(self, e):
        i = self.hit(e.x, e.y) if self.data is not None and self.rects else None
        if i is not None and self.on_double:
            self.on_double(i)
        else:
            self.fit()

    # ------------------------------------------------------------------ vẽ
    def overlay(self):
        """Nền trang (giấy trắng, bóng) và các vùng in đánh số – vẽ ngay theo mức phóng mới."""
        cv, c = self.cv, self.colors
        cv.delete("pagebg", "frame")
        x0, y0 = self.to_canvas(0, 0)
        x1, y1 = self.to_canvas(self.pw, self.ph)
        border = c.get("border", "#999999")
        cv.create_rectangle(x0 + 3, y0 + 3, x1 + 3, y1 + 3, fill=border, outline="", tags=("view", "pagebg"))
        cv.create_rectangle(x0, y0, x1, y1, fill="#ffffff", outline=border, tags=("view", "pagebg"))
        cv.tag_lower("pagebg")
        acc = c["accent"]
        for n, (a, b, cc, d) in enumerate(self.rects, 1):
            hi = n - 1 == self.hi
            ax, ay = self.to_canvas(a, b)
            bx, by = self.to_canvas(cc, d)
            cv.create_rectangle(ax, ay, bx, by, outline=acc, width=3 if hi else 1.5, dash=() if hi else (6, 3),
                                tags=("view", "frame"))
            tw = 10 + 7 * len(str(n))
            cv.create_rectangle(ax, ay, ax + tw, ay + 17, fill=acc, outline=acc, tags=("view", "frame"))
            cv.create_text(ax + tw / 2, ay + 9, text=str(n), fill="#ffffff", font=("Segoe UI", 9, "bold"),
                           tags=("view", "frame"))
        cv.tag_raise("page", "pagebg")
        cv.tag_raise("frame")
        cv.tag_raise("busy")
        if self.on_zoom:
            self.on_zoom(self.percent())

    def schedule(self, delay: int = 120):
        if self.job:
            self.cv.after_cancel(self.job)
        self.job = self.cv.after(delay, self.render)

    def render(self):
        self.job = None
        if self.data is None:
            return
        w, h = self.size()
        x0, y0 = self.to_page(0, 0)
        x1, y1 = self.to_page(w, h)
        x0, y0, x1, y1 = max(0.0, x0), max(0.0, y0), min(self.pw, x1), min(self.ph, y1)
        if x1 <= x0 or y1 <= y0:
            self.cv.delete("page")
            return
        self.req.put((self.token, self.key, self.data, self.pno, self.z, (x0, y0, x1, y1)))

    def on_tile(self, token, png: bytes, clip, z: float):
        if token != self.token or self.data is None:
            return
        self.img = tk.PhotoImage(data=base64.b64encode(png))
        self.cv.delete("page")
        x, y = self.to_canvas(clip[0], clip[1])
        self.cv.create_image(round(x), round(y), image=self.img, anchor="nw", tags=("view", "page"))
        self.cv.tag_raise("page", "pagebg")
        self.cv.tag_raise("frame")
        self.cv.tag_raise("busy")

    def stop(self):
        self.req.put(None)


class PrintDialog:
    def __init__(self, app, files: list[Path]):
        self.app = app
        self.files = list(files)
        self.events: queue.Queue = queue.Queue()
        self.plans: dict = {}               # (file, vùng in) -> {"kind", "sheets", "info", "outside"} | {"err"}
        self.docs: OrderedDict = OrderedDict()   # bản xem trước: ("ov", file, vùng, đen trắng) -> preview_overview,
        #                                            ("pg", file, vùng, khổ, vừa khít, đen trắng) -> preview_pages
        self.want: tuple | None = None      # bản xem trước đang cần
        self.sheet = 0                      # bản vẽ đang xem (thứ tự trang trong file)
        self.cur_path: Path | None = None
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.closed = False
        self.running = False
        self.cancel = threading.Event()
        prev = getattr(app, "print_prefs", None)
        prev = prev if isinstance(prev, dict) else {}

        win = self.win = tk.Toplevel(app.root)
        win.title(t("In JWW ra PDF (hàng loạt)"))
        win.transient(app.root)
        win.minsize(1000, 660)
        frm = ttk.Frame(win, padding=14)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(0, weight=1)
        frm.columnconfigure(2, weight=2)
        frm.rowconfigure(1, weight=1)
        ttk.Label(frm, text=wrap_cjk(t("Tự khớp bản vẽ vào trang: chương trình tự nhận khung bản vẽ (図枠) trong từng "
                                       "file – mỗi khung một trang PDF, khung vào giữa trang, đúng khổ giấy và tỉ lệ "
                                       "như in từ Jw_cad. Thứ tự từ trên xuống là thứ tự trang – kéo thả dòng hoặc "
                                       "bấm ▲ ▼ để đổi.")),
                  style="Muted.TLabel", wraplength=900, justify="left").grid(row=0, column=0, columnspan=3,
                                                                              sticky="w", pady=(0, 8))
        box = ttk.Frame(frm)
        box.grid(row=1, column=0, sticky="nsew")
        tv = self.tv = ttk.Treeview(box, columns=("no", "name", "sheets", "paper", "dir"), show="headings",
                                    selectmode="extended", height=12)
        for col, txt, w, stretch in (("no", "#", 34, False), ("name", "Tên file", 200, True),
                                     ("sheets", "Bản vẽ", 64, False), ("paper", "Khổ → PDF", 120, False),
                                     ("dir", "Thư mục", 110, True)):
            tv.heading(col, text=t(txt), anchor="w")
            tv.column(col, width=w, stretch=stretch, anchor="w")
        vsb = ttk.Scrollbar(box, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=vsb.set)
        tv.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        side = ttk.Frame(frm)
        side.grid(row=1, column=1, sticky="n", padx=(8, 8))
        for txt, cmd in (("▲ Lên", lambda: self.move(-1)), ("▼ Xuống", lambda: self.move(1)),
                         ("Sắp theo tên", self.by_name), (None, None), ("＋ File…", self.add_files),
                         ("＋ Thư mục…", self.add_folder), ("Bỏ ra", self.remove)):
            if txt is None:
                ttk.Separator(side, orient="horizontal").pack(fill="x", pady=6)
            else:
                ttk.Button(side, text=t(txt), command=cmd, width=13).pack(fill="x", pady=(0, 4))
        pv = ttk.Frame(frm)
        pv.grid(row=1, column=2, sticky="nsew")
        c = app.colors
        self.view = tk.StringVar(value=prev.get("view", "ov") if prev.get("view") in dict(VIEWS) else "ov")
        bar = ttk.Frame(pv)
        bar.pack(fill="x", pady=(0, 4))
        self.view_btns = {}
        for code, txt in VIEWS:                     # hai nút như thẻ: nút đang chọn tô màu nhấn
            b = self.view_btns[code] = ttk.Button(bar, text=t(txt), command=lambda c=code: self.set_view(c))
            b.pack(side="left", padx=(0, 2))
        self.btn_prev = ttk.Button(bar, text="◀", width=3, command=lambda: self.go(-1))
        self.btn_prev.pack(side="left", padx=(12, 0))
        self.nav = tk.StringVar()
        ttk.Label(bar, textvariable=self.nav, width=7, anchor="center").pack(side="left")
        self.btn_next = ttk.Button(bar, text="▶", width=3, command=lambda: self.go(1))
        self.btn_next.pack(side="left")
        ttk.Button(bar, text=t("Vừa khung"), command=lambda: self.zv.fit()).pack(side="right")
        ttk.Button(bar, text="+", width=3, command=lambda: self.zv.zoom_by(1.25)).pack(side="right", padx=(0, 6))
        self.zoom_txt = tk.StringVar()
        ttk.Label(bar, textvariable=self.zoom_txt, width=7, anchor="center").pack(side="right")
        ttk.Button(bar, text="−", width=3, command=lambda: self.zv.zoom_by(0.8)).pack(side="right")
        self.cv = tk.Canvas(pv, width=PV_W, height=PV_H, background=c["canvas"], highlightthickness=1,
                            highlightbackground=c["border"], cursor="fleur", takefocus=1)
        self.cv.pack(fill="both", expand=True)
        self.zv = ZoomView(self.cv, c, self.events.put, on_zoom=self.on_zoom, on_double=self.open_sheet)
        ttk.Label(pv, text=t("Lăn chuột: phóng / thu · kéo: di chuyển · nhấp đúp: vừa khung, nhấp đúp vào khung "
                             "đánh số: xem trang in đó"), style="Muted.TLabel").pack(anchor="w", pady=(3, 0))
        self.pv_info = tk.StringVar()
        self.pv_lbl = ttk.Label(pv, textvariable=self.pv_info, style="Muted.TLabel", wraplength=PV_W, justify="left")
        self.pv_lbl.pack(anchor="w", pady=(2, 0))
        pv.bind("<Configure>", lambda e: self.pv_lbl.configure(wraplength=max(e.width - 4, 200)))

        opts = ttk.Frame(frm)
        opts.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        opts.columnconfigure(1, weight=1)
        opts.columnconfigure(3, weight=1)
        self.area = tk.StringVar(value=_label(AREAS, prev.get("area", "auto")))
        self.paper = tk.StringVar(value=_label(PAPERS, prev.get("paper", "file")))
        self.fit = tk.BooleanVar(value=bool(prev.get("fit", False)))
        self.color = tk.StringVar(value="mono" if prev.get("mono", True) else "color")
        # bút in theo file môi trường Jw_cad (JWF). Nhớ lần trước ("pens": "file" = theo từng file JWW, "builtin" =
        # CHECK(白赤4）.JWF tích hợp sẵn, hoặc đường dẫn JWF); lần đầu: JWF đặt cạnh file JWW, không có thì tích hợp sẵn
        self.jwf_list = jwf.find_jwf(self.folders())
        self.jwf_auto = False
        pref = prev.get("pens")
        self.jwf_explicit = pref is not None        # người dùng đã chọn (kể cả "theo từng file"): không tự chọn nữa
        self.jwf_path: Path | str | None = None     # Path | jwf.BUILTIN_KEY | None (theo từng file JWW)
        if pref == jwf.BUILTIN_KEY:
            self.jwf_path = jwf.BUILTIN_KEY
        elif pref and pref != "file":
            self.jwf_path = Path(pref) if Path(pref).is_file() else jwf.BUILTIN_KEY
        elif pref is None:
            self.jwf_path = self.near_jwf()
            self.jwf_auto = self.jwf_path is not None
            if self.jwf_path is None:
                self.jwf_path = jwf.BUILTIN_KEY
        if isinstance(self.jwf_path, Path) and self.jwf_path not in self.jwf_list:
            self.jwf_list.insert(0, self.jwf_path)
        self.jwf_var = tk.StringVar()
        self.mode = tk.StringVar(value=prev.get("mode", "file") if prev.get("mode") in dict(MODES) else "file")
        self.bm = tk.BooleanVar(value=bool(prev.get("bookmarks", True)))
        first = self.files[0] if self.files else None
        base = app.out_var.get().strip() if hasattr(app, "out_var") else ""
        self.out_dir = tk.StringVar(value=base or (str(first.parent / "PDF") if first else ""))
        self.auto_name = f"{first.stem}_gop{len(self.files)}.pdf" if first else ""
        self.out_name = tk.StringVar(value=self.auto_name)      # tên tự đặt theo file đầu – người dùng sửa thì giữ
        ttk.Label(opts, text=t("Vùng in")).grid(row=0, column=0, sticky="w", padx=(0, 8), pady=3)
        cb = ttk.Combobox(opts, textvariable=self.area, state="readonly", width=34, values=[t(x) for _, x in AREAS])
        cb.grid(row=0, column=1, sticky="w", pady=3)
        cb.bind("<<ComboboxSelected>>", lambda e: self.on_area())
        self.area_now = self.area_code()
        ttk.Label(opts, text=t("Khổ giấy PDF")).grid(row=0, column=2, sticky="w", padx=(16, 8), pady=3)
        cb = ttk.Combobox(opts, textvariable=self.paper, state="readonly", width=22, values=[t(x) for _, x in PAPERS])
        cb.grid(row=0, column=3, sticky="w", pady=3)
        cb.bind("<<ComboboxSelected>>", lambda e: self.on_option())
        ttk.Checkbutton(opts, text=t("Phóng vừa khít trang (bỏ tỉ lệ khổ chuẩn 100 %, 71 %, 50 %…)"),
                        variable=self.fit, command=self.on_option).grid(row=1, column=0, columnspan=2, sticky="w",
                                                                         pady=2)
        ttk.Label(opts, text=t("Bút in (JWF)")).grid(row=2, column=0, sticky="w", padx=(0, 8), pady=3)
        jf = ttk.Frame(opts)
        jf.grid(row=2, column=1, columnspan=3, sticky="ew", pady=3)
        self.jwf_cb = ttk.Combobox(jf, textvariable=self.jwf_var, state="readonly", width=58)
        self.jwf_cb.pack(side="left")
        self.jwf_cb.bind("<<ComboboxSelected>>", lambda e: self.on_jwf())
        self.jwf_info = tk.StringVar()
        ttk.Label(jf, textvariable=self.jwf_info, style="Muted.TLabel").pack(side="left", padx=(10, 0))
        self.fill_jwf()
        ttk.Label(opts, text=t("Màu in")).grid(row=3, column=0, sticky="w", padx=(0, 8), pady=3)
        cf = ttk.Frame(opts)
        cf.grid(row=3, column=1, columnspan=3, sticky="w", pady=3)
        for code, txt in COLORS:
            ttk.Radiobutton(cf, text=t(txt), value=code, variable=self.color, command=self.on_option).pack(
                side="left", padx=(0, 14))
        ttk.Label(opts, text=t("Xuất ra")).grid(row=4, column=0, sticky="w", padx=(0, 8), pady=3)
        mf = ttk.Frame(opts)
        mf.grid(row=4, column=1, columnspan=3, sticky="w", pady=3)
        for code, txt in MODES:
            ttk.Radiobutton(mf, text=t(txt), value=code, variable=self.mode, command=self.on_mode).pack(
                side="left", padx=(0, 14))
        ttk.Label(opts, text=t("Lưu vào thư mục")).grid(row=5, column=0, sticky="w", padx=(0, 8), pady=3)
        of = ttk.Frame(opts)
        of.grid(row=5, column=1, columnspan=3, sticky="ew", pady=3)
        of.columnconfigure(0, weight=1)
        ttk.Entry(of, textvariable=self.out_dir).grid(row=0, column=0, sticky="ew")
        ttk.Button(of, text="…", width=3, command=self.pick_dir).grid(row=0, column=1, padx=(4, 0))
        self.name_lbl = ttk.Label(opts, text=t("Tên file gộp"))
        self.name_row = ttk.Frame(opts)
        self.name_row.columnconfigure(0, weight=1)
        ttk.Entry(self.name_row, textvariable=self.out_name).grid(row=0, column=0, sticky="ew")
        self.bm_chk = ttk.Checkbutton(opts, text=t("Mục lục (bookmark): tên file, số bản vẽ"), variable=self.bm)
        self.bm_chk.grid(row=7, column=0, columnspan=4, sticky="w", pady=2)

        bottom = ttk.Frame(frm)
        bottom.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(12, 0))
        bottom.columnconfigure(1, weight=1)
        self.info = tk.StringVar()
        ttk.Label(bottom, textvariable=self.info, style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        self.pbar = ttk.Progressbar(bottom, mode="determinate", maximum=1.0)
        self.btn_close = ttk.Button(bottom, text=t("Đóng"), command=self.close)
        self.btn_close.grid(row=0, column=3, sticky="e")
        self.btn_run = ttk.Button(bottom, text=t("🖨 In PDF"), command=self.run,
                                  style="Accent.TButton" if getattr(app, "accent_style", False) else "TButton")
        self.btn_run.grid(row=0, column=2, sticky="e", padx=(0, 6))

        self.drag = None
        tv.bind("<<TreeviewSelect>>", lambda e: self.on_select())
        tv.bind("<ButtonPress-1>", self.on_press, add="+")
        tv.bind("<B1-Motion>", self.on_drag, add="+")
        tv.bind("<Delete>", lambda e: self.remove())
        for key, d in (("Up", -1), ("Down", 1)):
            tv.bind(f"<Control-{key}>", lambda e, d=d: self.move(d))
            tv.bind(f"<Alt-{key}>", lambda e, d=d: self.move(d))
        win.bind("<Escape>", lambda e: self.close())
        win.bind("<Destroy>", self.on_destroy, add="+")
        win.protocol("WM_DELETE_WINDOW", self.close)
        app.dialog_chrome(win)
        self.on_mode()
        self.on_view()
        self.refresh([0] if self.files else ())
        threading.Thread(target=self.worker, daemon=True).start()
        self.poll()
        tv.focus_set()
        if not self.files:                              # chưa có file JWW nào: chọn file luôn
            win.after(50, self.add_files)

    # ------------------------------------------------------------------ danh sách
    def area_code(self) -> str:
        return _code(AREAS, self.area.get())

    def paper_code(self) -> str:
        return _code(PAPERS, self.paper.get())

    def is_mono(self) -> bool:
        return self.color.get() != "color"

    # ------------------------------------------------------------------ bút in theo JWF
    def folders(self) -> list[Path]:
        out = []
        for f in self.files:
            if f.parent not in out:
                out.append(f.parent)
            if len(out) >= 10:
                break
        return out

    def near_jwf(self) -> Path | None:
        """JWF đặt cạnh file JWW (cùng thư mục hoặc thư mục con JWF)."""
        dirs = self.folders()
        return next((q for q in self.jwf_list if q.parent in dirs or q.parent.parent in dirs), None)

    def update_jwf_list(self):
        """Thêm file / thư mục JWW: tìm thêm JWF cạnh chúng."""
        new = [q for q in jwf.find_jwf(self.folders()) if q not in self.jwf_list]
        if not new:
            return
        self.jwf_list += new
        near = None if self.jwf_explicit or isinstance(self.jwf_path, Path) else self.near_jwf()
        if near is not None:
            self.jwf_path, self.jwf_auto = near, True
            self.draw_preview()
        self.fill_jwf()

    @staticmethod
    def jwf_label(q) -> str:
        if q == jwf.BUILTIN_KEY:
            return t("{f}  –  tích hợp sẵn trong phần mềm", f=jwf.BUILTIN_NAME)
        return f"{q.name}  –  {q.parent}"

    def jwf_key(self) -> str:
        return str(self.jwf_path) if self.jwf_path else ""

    def jwf_choices(self) -> list:
        return [jwf.BUILTIN_KEY] + self.jwf_list

    def fill_jwf(self):
        self.jwf_cb.configure(values=[t(JWF_NONE)] + [self.jwf_label(q) for q in self.jwf_choices()] +
                              [t(JWF_PICK)])
        self.jwf_var.set(self.jwf_label(self.jwf_path) if self.jwf_path else t(JWF_NONE))
        info = ""
        if self.jwf_path:
            try:
                setup = jww_print.setup_of(self.jwf_path)
                w = setup.describe()
                info = t("nét in {w} · màu bút in theo JWF", w=w if lang() == "vi" else w.replace(",", "."))
                if self.jwf_auto:
                    info += " · " + t("tự chọn: JWF đặt cạnh file JWW")
            except (OSError, ValueError) as exc:
                info = t("Lỗi: ") + _err(str(exc))
        self.jwf_info.set(info)

    def on_jwf(self):
        label = self.jwf_var.get()
        self.jwf_auto = False
        self.jwf_explicit = True
        if label == t(JWF_PICK):
            f = filedialog.askopenfilename(parent=self.win, title=t("Chọn file môi trường Jw_cad (JWF)"),
                                           filetypes=[("Jw_cad JWF", "*.jwf"), ("*.*", "*.*")],
                                           initialdir=str(self.jwf_path.parent)
                                           if isinstance(self.jwf_path, Path) else None)
            if f:
                q = Path(f)
                try:
                    jww_print.setup_of(q)
                except (OSError, ValueError) as exc:
                    messagebox.showerror(t("In JWW ra PDF (hàng loạt)"),
                                         t("Không đọc được file JWF: ") + _err(str(exc)), parent=self.win)
                else:
                    if q not in self.jwf_list:
                        self.jwf_list.insert(0, q)
                    self.jwf_path = q
        else:
            self.jwf_path = next((q for q in self.jwf_choices() if self.jwf_label(q) == label), None)
        self.fill_jwf()
        self.draw_preview()

    def row_values(self, i: int, p: Path):
        plan = self.plans.get((p, self.area_code()))
        if plan is None:
            sheets, paper = "…", ""
        elif "err" in plan:
            sheets, paper = t("lỗi"), _err(plan["err"])
        else:
            sheets = str(len(plan["sheets"]))
            sizes = jww_print.summary(plan["info"], plan["sheets"], self.paper_code(), self.fit.get())
            outs = sorted({f"{pn} {_pct(s)}" for pn, s in sizes})
            paper = f"{plan['info']['paper']} → " + (outs[0] if len(outs) == 1 else ", ".join(outs))
        return i + 1, p.name, sheets, paper, p.parent.name

    def refresh(self, select=()):
        tv = self.tv
        tv.delete(*tv.get_children())
        for i, p in enumerate(self.files):
            tv.insert("", "end", iid=str(i), values=self.row_values(i, p))
        keep = [str(i) for i in select if 0 <= i < len(self.files)]
        if keep:
            tv.selection_set(keep)
            tv.see(keep[0])
        if self.files and self.out_name.get().strip() in ("", self.auto_name):
            self.auto_name = f"{self.files[0].stem}_gop{len(self.files)}.pdf"
            self.out_name.set(self.auto_name)
        self.update_info()
        self.wake.set()

    def update_rows(self):
        for i, p in enumerate(self.files):
            if self.tv.exists(str(i)):
                self.tv.item(str(i), values=self.row_values(i, p))
        self.update_info()

    def update_info(self):
        area = self.area_code()
        plans = [self.plans.get((p, area)) for p in self.files]
        n = sum(len(pl["sheets"]) for pl in plans if pl and "sheets" in pl)
        wait = sum(1 for pl in plans if pl is None)
        bad = sum(1 for pl in plans if pl and "err" in pl)
        text = t("{f} file · {n} bản vẽ", f=len(self.files), n=n)
        if wait:
            text += " · " + t("đang đọc {k} file…", k=wait)
        if bad:
            text += " · " + t("{k} file lỗi (bỏ qua)", k=bad)
        if not self.running:
            self.info.set(text)

    def move(self, delta: int):
        idx = sorted(int(i) for i in self.tv.selection())
        if not idx or (idx[0] + delta < 0 if delta < 0 else idx[-1] + delta >= len(self.files)):
            return "break"
        for i in (idx if delta < 0 else idx[::-1]):
            self.files[i + delta], self.files[i] = self.files[i], self.files[i + delta]
        self.refresh([i + delta for i in idx])
        return "break"

    def by_name(self):
        self.files.sort(key=lambda p: (p.name.lower(), str(p).lower()))
        self.refresh()

    def _add(self, paths):
        first = len(self.files)
        for p in paths:
            p = Path(p)
            if p.suffix.lower() == ".jww" and p not in self.files:
                self.files.append(p)
        if first == 0 and self.files:
            f = self.files[0]
            if not self.out_dir.get().strip():
                self.out_dir.set(str(f.parent / "PDF"))
        self.refresh(range(first, len(self.files)) if len(self.files) > first else ())
        self.update_jwf_list()

    def add_files(self):
        self._add(filedialog.askopenfilenames(parent=self.win, title=t("Thêm file JWW"),
                                              filetypes=[("JWW", "*.jww")]))

    def add_folder(self):
        d = filedialog.askdirectory(parent=self.win, title=t("Chọn thư mục có file JWW"))
        if d:
            self._add(sorted(Path(d).glob("*.jww"), key=lambda p: p.name.lower()))

    def remove(self):
        for i in sorted((int(x) for x in self.tv.selection()), reverse=True):
            self.files.pop(i)
        self.refresh()
        self.on_select()
        return "break"

    def on_press(self, e):
        self.drag = self.tv.identify_row(e.y)

    def on_drag(self, e):
        src, dst = self.drag, self.tv.identify_row(e.y)
        if src and dst and src != dst:
            i, j = int(src), int(dst)
            self.files.insert(j, self.files.pop(i))
            self.refresh([j])
            self.drag = str(j)

    # ------------------------------------------------------------------ tuỳ chọn
    def on_area(self):
        self.area_now = self.area_code()
        self.sheet = 0
        self.update_rows()
        self.wake.set()
        self.on_select()

    def on_option(self):
        self.update_rows()
        self.draw_preview()

    def on_view(self):
        accent = getattr(self.app, "accent_style", False)
        for code, b in self.view_btns.items():
            on = code == self.view.get()
            if accent:
                b.configure(style="Accent.TButton" if on else "TButton")
            else:
                b.state(["pressed"] if on else ["!pressed"])
        self.draw_preview()

    def set_view(self, code: str):
        self.view.set(code)
        self.on_view()

    def on_zoom(self, pct):
        self.zoom_txt.set("" if pct is None else f"{pct:.0f} %")

    def go(self, d: int):
        n = self.sheet_count()
        if n:
            self.sheet = min(max(self.sheet + d, 0), n - 1)
            self.draw_preview()
            if self.view.get() == "ov" and not self.zv.fitted and self.sheet < len(self.zv.rects):
                self.zv.zoom_to(self.zv.rects[self.sheet])

    def open_sheet(self, i: int):
        """Nhấp đúp vào khung đánh số: xem trang in của khung đó."""
        self.sheet = i
        self.set_view("pg")

    def sheet_count(self) -> int:
        p = self.current()
        plan = self.plans.get((p, self.area_code())) if p else None
        return len(plan["sheets"]) if plan and "sheets" in plan else 0

    def on_mode(self):
        merge = self.mode.get() == "merge"
        if merge:
            self.name_lbl.grid(row=6, column=0, sticky="w", padx=(0, 8), pady=3)
            self.name_row.grid(row=6, column=1, columnspan=3, sticky="ew", pady=3)
        else:
            self.name_lbl.grid_remove()
            self.name_row.grid_remove()
        self.bm_chk.configure(state="disabled" if self.mode.get() == "sheet" else "normal")

    def pick_dir(self):
        d = filedialog.askdirectory(parent=self.win, title=t("Chọn thư mục lưu PDF"),
                                    initialdir=self.out_dir.get().strip() or None)
        if d:
            self.out_dir.set(d)

    # ------------------------------------------------------------------ xem trước
    def current(self) -> Path | None:
        sel = self.tv.selection()
        if sel:
            return self.files[int(sel[0])]
        return self.files[0] if self.files else None

    def on_select(self):
        self.draw_preview()

    def need(self) -> tuple | None:
        """Bản xem trước cần cho file đang chọn với các lựa chọn hiện tại (đọc biến Tk – chỉ gọi ở luồng chính)."""
        p = self.current()
        if p is None:
            return None
        if self.view.get() == "pg":
            return "pg", p, self.area_code(), self.paper_code(), self.fit.get(), self.is_mono(), self.jwf_key()
        return "ov", p, self.area_code(), self.is_mono(), self.jwf_key()

    def draw_preview(self):
        p = self.current()
        if p != self.cur_path:
            self.cur_path, self.sheet = p, 0
        want = self.need()
        with self.lock:
            self.want = want
            r = self.docs.get(want) if want else None
            if r is not None:
                self.docs.move_to_end(want)
        if r is None:
            self.wake.set()
        if p is None:
            self.update_nav()
            self.zv.clear()
            self.pv_info.set("")
            return
        plan = self.plans.get((p, self.area_code()))
        if r is None:
            self.update_nav()
            if plan and "err" in plan:
                self.zv.clear(f"{p.name}\n{_err(plan['err'])}")
                self.pv_info.set("")
            elif self.zv.place and self.zv.place[0] == p:
                self.zv.busy(t("Đang vẽ lại…"))
            else:
                self.zv.clear(t("Đang đọc {f}…", f=p.name))
                self.pv_info.set("")
            return
        n = len(r["sheets"])
        self.sheet = min(self.sheet, max(n - 1, 0))
        self.update_nav()
        info = r["info"]
        if want[0] == "ov":
            self.zv.show(want, r["pdf"], 0, r["size"], (p, "ov"), rects=r["rects"], hi=self.sheet if n > 1 else None)
            sizes = jww_print.summary(info, r["sheets"], self.paper_code(), self.fit.get())
            outs = sorted({f"{pn} {_pct(s)}" for pn, s in sizes})
            parts = [t("khổ {p}", p=info["paper"]), t("tỉ lệ 1/{s}", s=f"{info['scale']:g}"),
                     t("{n} trang ({k})", n=n, k=t(KINDS[r["kind"]])), "PDF " + ", ".join(outs)]
        else:
            if not n:
                self.zv.clear(t("Không có gì để in."))
                self.pv_info.set("")
                return
            pno, title, pn, s = r["sheets"][self.sheet]
            self.zv.show(want, r["pdf"], pno, r["sizes"][pno], (p, "pg", self.sheet))
            parts = [t("Trang {i}/{n}", i=self.sheet + 1, n=n)] + ([title] if title else []) + \
                [f"PDF {pn} {_pct(s)}", t("khổ {p}", p=info["paper"]), t("tỉ lệ 1/{s}", s=f"{info['scale']:g}")]
        text = "  ·  ".join(parts)
        if r["outside"]:
            text += "\n" + t("⚠ {n} hình nằm ngoài vùng in – không in (chọn vùng in “Cả bản vẽ trên 1 trang” để in "
                             "hết).", n=r["outside"])
        self.pv_info.set(text)

    def update_nav(self):
        n = self.sheet_count()
        self.nav.set(f"{self.sheet + 1}/{n}" if n else "–")
        for b, ok in ((self.btn_prev, n > 1 and self.sheet > 0), (self.btn_next, n > 1 and self.sheet < n - 1)):
            b.configure(state="normal" if ok else "disabled")

    # ------------------------------------------------------------------ luồng nền: đọc file, vẽ xem trước
    def worker(self):
        while not self.closed:
            self.wake.wait(0.5)
            self.wake.clear()
            while not self.closed:
                with self.lock:
                    want = self.want
                    area = self.area_now
                    todo = [p for p in list(self.files) if (p, area) not in self.plans]
                    ready = want is None or want in self.docs
                if not ready and "err" not in self.plans.get(want[1:3], {}):
                    kind, p, a = want[:3]
                    try:
                        if kind == "ov":
                            r = jww_print.preview_overview(p, a, mono=want[3], jwf=want[4] or None)
                        else:
                            r = jww_print.preview_pages(p, a, paper=want[3], fit=want[4], mono=want[5],
                                                        jwf=want[6] or None)
                        with self.lock:
                            self.docs[want] = r          # ghi ngay ở luồng này: vòng sau không vẽ lại
                            while len(self.docs) > MAX_DOCS:
                                self.docs.popitem(last=False)
                        if kind == "ov":
                            self.plans.setdefault((p, a), {"kind": r["kind"], "sheets": r["sheets"],
                                                           "info": r["info"], "outside": r["outside"]})
                    except Exception as exc:
                        bugreport.note(exc, "in JWW: lập trang")
                        self.plans[(p, a)] = {"err": str(exc) or type(exc).__name__}
                    self.events.put(("view", want))
                    continue
                if not todo:
                    break
                p = todo[0]
                try:
                    import jww_view
                    scene, info = jww_view.build(p, printing=True)
                    pl = jww_print.plan(scene, info, area)
                    pl["info"] = info
                except Exception as exc:
                    bugreport.note(exc, "in JWW: lập trang")
                    pl = {"err": str(exc) or type(exc).__name__}
                self.plans[(p, area)] = pl
                self.events.put(("plan", (p, area)))

    def poll(self):
        if self.closed:
            return
        changed = view = False
        try:
            while True:
                ev = self.events.get_nowait()
                kind = ev[0]
                if kind == "view":
                    changed = view = True
                elif kind == "plan":
                    changed = True
                    view = view or ev[1] == (self.current(), self.area_code())
                elif kind == "tile":
                    self.zv.on_tile(*ev[1:])
                elif kind == "tile_err":
                    self.pv_info.set(t("Lỗi: ") + ev[2])
                elif kind == "progress":
                    self.pbar["value"] = ev[1]
                    self.info.set(ev[2])
                elif kind == "done":
                    self.finish(ev[1])
                    return
        except queue.Empty:
            pass
        except tk.TclError:
            return
        if changed:
            self.update_rows()
        if view:
            self.draw_preview()
        self.win.after(80, self.poll)

    # ------------------------------------------------------------------ in
    def save_prefs(self):
        """Nhớ lựa chọn cho lần sau (cửa sổ chính ghi vào settings.json khi thoát)."""
        self.app.print_prefs = dict(area=self.area_code(), paper=self.paper_code(), fit=self.fit.get(),
                                    mono=self.is_mono(), mode=self.mode.get(), bookmarks=self.bm.get(),
                                    view=self.view.get(), pens=self.jwf_key() or "file")

    def run(self):
        if self.running:                                # nút đang là "Dừng"
            self.cancel.set()
            self.btn_run.configure(state="disabled")
            return
        if not self.files:
            messagebox.showinfo(t("In JWW ra PDF (hàng loạt)"), t("Thêm file JWW vào danh sách trước."),
                                parent=self.win)
            return
        mode = self.mode.get()
        d = self.out_dir.get().strip()
        if not d:
            messagebox.showinfo(t("In JWW ra PDF (hàng loạt)"), t("Chọn thư mục lưu PDF."), parent=self.win)
            return
        out_dir = Path(d)
        if mode == "merge":
            name = self.out_name.get().strip() or f"{self.files[0].stem}_gop{len(self.files)}.pdf"
            if not name.lower().endswith(".pdf"):
                name += ".pdf"
            out = out_dir / name
            if any(out.resolve() == p.resolve() for p in self.app.files):
                messagebox.showerror(t("In JWW ra PDF (hàng loạt)"),
                                     t("File này đang có trong danh sách – hãy chọn tên khác hoặc bỏ nó ra khỏi "
                                       "danh sách trước."), parent=self.win)
                return
            exist = [out] if out.exists() else []
        else:
            out = out_dir
            exist = [p for p in jww_print.outputs(self.files, out_dir, "file") if p.exists()]
            if mode == "sheet":
                for f in self.files:
                    exist += [Path(x) for x in glob.glob(str(out_dir / (glob.escape(f.stem) + "_[0-9][0-9]*.pdf")))]
        if exist:
            names = "\n".join(p.name for p in exist[:6]) + ("\n…" if len(exist) > 6 else "")
            if not messagebox.askokcancel(t("In JWW ra PDF (hàng loạt)"),
                                          t("{n} file PDF đã có trong thư mục – ghi đè?", n=len(exist)) + "\n\n" + names,
                                          parent=self.win, icon="warning"):
                return
        self.save_prefs()
        self.running = True
        self.cancel.clear()
        self.btn_run.configure(text=t("■ Dừng"))
        self.btn_close.configure(state="disabled")
        self.pbar.grid(row=0, column=1, sticky="ew", padx=(12, 12))
        self.pbar["value"] = 0
        opts = dict(area=self.area_code(), paper=self.paper_code(), fit=self.fit.get(), mono=self.is_mono(),
                    bookmarks=self.bm.get(), jwf=self.jwf_key() or None)
        files = list(self.files)

        def work():
            try:
                r = jww_print.print_jww(files, out, mode, cancel=self.cancel,
                                        progress=lambda f, m: self.events.put(
                                            ("progress", f, t("Đang in {f}…", f=m) if m else "")), **opts)
                r["mode"] = mode
            except Exception as exc:
                bugreport.note(exc, "in JWW ra PDF")
                r = {"error": (t("file đang mở ở chương trình khác – đóng file đó rồi thử lại.")
                               if isinstance(exc, PermissionError) else str(exc))}
            if self.closed:                             # cửa sổ đã đóng (đổi ngôn ngữ…): báo thẳng cho cửa sổ chính
                self.app.events.put(("jww_printed", r))
            else:
                self.events.put(("done", r))

        threading.Thread(target=work, daemon=True).start()

    def finish(self, r: dict):
        self.running = False
        self.app.on_jww_printed(r)
        self.close()

    def on_destroy(self, e):
        """Cửa sổ bị huỷ không qua close() (đổi ngôn ngữ dựng lại giao diện): luồng nền dừng, việc in đang chạy báo
        kết quả thẳng cho cửa sổ chính."""
        if e.widget is self.win:
            self.closed = True
            self.wake.set()
            self.zv.stop()
            self.keep_alive()

    def keep_alive(self):
        """Đối tượng Tk (biến, ảnh) phải được giải phóng ở luồng chính: bộ dọn rác của Python có thể chạy ở luồng nền
        bất kỳ, nên khi luồng nền của hộp thoại đã thoát thì bỏ chúng ngay ở luồng chính."""
        try:
            self.app.root.after(3000, self._release_tk)
        except tk.TclError:
            pass

    def _release_tk(self):
        self.zv.img = None
        for k, v in list(vars(self).items()):
            if isinstance(v, tk.Variable):
                setattr(self, k, None)

    def close(self):
        if self.running:
            if not messagebox.askokcancel(t("In JWW ra PDF (hàng loạt)"), t("Đang in – dừng lại?"), parent=self.win):
                return
            self.cancel.set()
            return
        self.save_prefs()
        self.closed = True
        self.wake.set()
        self.zv.stop()
        self.keep_alive()
        try:
            self.win.destroy()
        except tk.TclError:
            pass
