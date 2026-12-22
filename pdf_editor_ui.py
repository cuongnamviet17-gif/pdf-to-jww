"""Cửa sổ sửa PDF: sắp xếp trang (lưới ảnh thu nhỏ – kéo thả, xoay, xoá, nhân đôi, chèn trang trắng / file, trích)
và hộp thoại công cụ (đánh số trang, đóng dấu, giảm dung lượng, tách file, mật khẩu, xuất ảnh, bảng → Excel).
Xử lý file: pdf_edit.py, pdf_tables.py."""
from __future__ import annotations

import base64
import collections
import re
import io
import math
import queue
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import pymupdf
from PIL import Image

import pdf_edit
import pdf_merge
import stamp_lib
from i18n import t, wrap_cjk
import bugreport

SIZES = (("Nhỏ", 110), ("Vừa", 150), ("Lớn", 210))
BASE = 220                                  # ảnh thu nhỏ gốc: cạnh dài 220 px, thu nhỏ tiếp khi hiện
FONT = "Segoe UI"
PDF_IMAGE_TYPES = [("PDF, ảnh", " ".join(f"*{x}" for x in sorted(pdf_merge.MERGE_EXT))), ("PDF", "*.pdf"),
                   ("Ảnh", " ".join(f"*{x}" for x in sorted(pdf_merge.IMAGE_EXT)))]


def _filetypes():
    return [(t(name), pat) for name, pat in PDF_IMAGE_TYPES]


def _photo(img: Image.Image) -> tk.PhotoImage:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return tk.PhotoImage(data=base64.b64encode(buf.getvalue()))


def _vis_size(item) -> tuple[float, float]:
    """Khổ trang nhìn thấy sau khi xoay thêm."""
    w, h = item[3]
    return (h, w) if item[2] % 180 else (w, h)


# ====================================================================== sắp xếp trang
class PageOrganizer:
    """items: [(file | None, trang, xoay thêm, (rộng, cao) nhìn thấy)] – file None là trang trắng. Các trang tham
    chiếu file trên đĩa cho tới khi Lưu, nên Hoàn tác / Làm lại chỉ là đổi danh sách."""

    def __init__(self, app, path: Path, password: str | None = None):
        self.app, self.path, self.password = app, Path(path), password
        self.encrypted = pdf_edit.is_encrypted(self.path)  # giới hạn quyền mất khi ghi lại (không biết mật khẩu chủ)
        self.items = self._load_items(self.path)
        self.saved = list(self.items)
        self.undo_stack: list = []
        self.redo_stack: list = []
        self.sel: set[int] = set()
        self.anchor: int | None = None
        self.base: dict[tuple, Image.Image | None] = {}   # (file, trang) -> ảnh thu nhỏ chưa xoay thêm
        self.photos: dict[tuple, tk.PhotoImage] = {}
        self.jobs: collections.deque = collections.deque()
        self.queued: set = set()
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.results: queue.Queue = queue.Queue()
        self.gen = 0                                       # tăng khi file trên đĩa đổi: luồng vẽ mở lại file
        self.closed = self.busy = self.confirmed = self.close_after_save = False
        self.drag = None
        self.cells: dict[int, tuple] = {}                  # chỉ số -> (id ảnh trên canvas, tâm x, tâm y)
        self.cols = 1
        self.build()
        self.queue_renders()
        threading.Thread(target=self._worker, daemon=True).start()
        self.win.after(60, self._poll)

    # ------------------------------------------------------------------ dữ liệu
    def _load_items(self, path: Path) -> list:
        with pdf_edit.open_pdf(path, self.password) as d:
            return [(path, i, 0, (p.rect.width, p.rect.height)) for i, p in enumerate(d)]

    @staticmethod
    def _key(item):
        return (item[0], item[1]) if item[0] is not None else None

    def dirty(self) -> bool:
        return self.items != self.saved

    def push(self):
        self.undo_stack.append((list(self.items), set(self.sel)))
        del self.undo_stack[:-200]
        self.redo_stack.clear()

    def apply(self, items, sel):
        self.items = items
        self.sel = {i for i in sel if 0 <= i < len(items)}
        self.anchor = min(self.sel) if self.sel else None
        self.queue_renders()
        self.redraw()

    # ------------------------------------------------------------------ giao diện
    def build(self):
        app = self.app
        c = app.colors
        dark = bool(app.dark_var.get())
        self.sel_bg = "#1f3a52" if dark else "#cfe3f6"
        win = self.win = tk.Toplevel(app.root)
        win.geometry("1180x760")
        win.minsize(720, 460)
        win.transient(app.root)
        bar = ttk.Frame(win, padding=(10, 8, 10, 4))
        bar.pack(fill="x")
        self.buttons = []
        for spec in (("⟲ Xoay trái", lambda: self.rotate(-90)), ("⟳ Xoay phải", lambda: self.rotate(90)),
                     ("↻ 180°", lambda: self.rotate(180)), None,
                     ("Xoá", self.delete), ("Nhân đôi", self.duplicate), ("＋ Trang trắng", self.add_blank),
                     ("＋ Chèn file…", self.insert_file), None, ("Trích ra file…", self.extract), None,
                     ("↶ Hoàn tác", self.undo), ("↷ Làm lại", self.redo)):
            if spec is None:
                ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=6)
                continue
            txt, cmd = spec
            b = ttk.Button(bar, text=t(txt), command=cmd)
            b.pack(side="left", padx=(0, 3))
            self.buttons.append(b)
        self.size_var = tk.StringVar(value=t("Vừa"))
        size = ttk.Combobox(bar, textvariable=self.size_var, state="readonly", width=8,
                            values=[t(n) for n, _ in SIZES])
        size.pack(side="right")
        size.bind("<<ComboboxSelected>>", lambda e: self.redraw())
        ttk.Label(bar, text=t("Cỡ ảnh")).pack(side="right", padx=(0, 4))

        mid = ttk.Frame(win, padding=(10, 4, 10, 4))
        mid.pack(fill="both", expand=True)
        self.cv = tk.Canvas(mid, background=c["canvas"], highlightthickness=0, borderwidth=0, takefocus=1)
        sb = ttk.Scrollbar(mid, orient="vertical", command=self._yview)
        self.cv.configure(yscrollcommand=sb.set)
        self.cv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        bottom = ttk.Frame(win, padding=(10, 4, 10, 10))
        bottom.pack(fill="x")
        self.info = tk.StringVar()
        ttk.Label(bottom, textvariable=self.info).pack(side="left")
        ttk.Label(bottom, text="   " + t("Kéo thả để đổi thứ tự · Ctrl / Shift + bấm: chọn nhiều · chuột phải: menu"),
                  style="Muted.TLabel").pack(side="left")
        ttk.Button(bottom, text=t("Đóng"), command=self.on_close).pack(side="right")
        ttk.Button(bottom, text=t("Lưu thành…"), command=lambda: self.save(as_new=True)).pack(side="right",
                                                                                         padx=(0, 6))
        self.btn_save = ttk.Button(bottom, text=t("Lưu"), command=self.save,
                                   style="Accent.TButton" if app_has_accent(app) else "TButton")
        self.btn_save.pack(side="right", padx=(0, 6))

        cv = self.cv
        cv.bind("<Configure>", lambda e: self.redraw() if self._cols(e.width) != self.cols else None)
        cv.bind("<ButtonPress-1>", self.on_press)
        cv.bind("<B1-Motion>", self.on_motion)
        cv.bind("<ButtonRelease-1>", self.on_release)
        cv.bind("<Button-3>", self.on_menu)
        cv.bind("<MouseWheel>", lambda e: (self.cv.yview_scroll(-e.delta // 120 * 2, "units"), self.prioritize()))
        keys = {"<Delete>": self.delete, "<Control-a>": self.select_all, "<Control-z>": self.undo,
                "<Control-y>": self.redo, "<Control-Z>": self.redo, "<Control-s>": self.save,
                "<Control-d>": self.duplicate, "<Control-r>": lambda: self.rotate(90),
                "<Control-l>": lambda: self.rotate(-90), "<Left>": lambda: self.step(-1),
                "<Right>": lambda: self.step(1), "<Control-Left>": lambda: self.nudge(-1),
                "<Control-Right>": lambda: self.nudge(1), "<Home>": lambda: self.step(-10 ** 6),
                "<End>": lambda: self.step(10 ** 6)}
        for k, fn in keys.items():
            win.bind(k, lambda e, fn=fn: (fn(), "break")[1])
        win.protocol("WM_DELETE_WINDOW", self.on_close)
        self.update_title()
        app.dialog_chrome(win)
        cv.focus_set()

    def _yview(self, *a):
        self.cv.yview(*a)
        self.prioritize()

    @property
    def T(self) -> int:
        v = self.size_var.get()
        return next((s for n, s in SIZES if t(n) == v), 150)

    def _cell(self) -> tuple[int, int]:
        return self.T + 26, self.T + 44

    def _cols(self, width: int) -> int:
        return max(1, (width - 16) // self._cell()[0])

    def update_title(self):
        n, k = len(self.items), len(self.sel)
        mark = "● " if self.dirty() else ""
        self.win.title(f"{mark}{t('Sửa trang PDF')} – {self.path.name}")
        self.info.set(t("{n} trang · đã chọn {k}", n=n, k=k) + ("  ·  " + t("chưa lưu") if self.dirty() else ""))

    def redraw(self):
        cv = self.cv
        cv.delete("all")
        self.cells.clear()
        c = self.app.colors
        T = self.T
        cw, ch = self._cell()
        width = max(cv.winfo_width(), cw + 20)
        self.cols = cols = self._cols(width)
        for i, it in enumerate(self.items):
            x, y = 12 + (i % cols) * cw, 10 + (i // cols) * ch
            if i in self.sel:
                cv.create_rectangle(x - 4, y - 4, x + cw - 8, y + ch - 8, fill=self.sel_bg, outline=c["accent"],
                                    width=2)
            cx, cy = x + (cw - 12) / 2, y + T / 2 + 2
            w, h = _vis_size(it)
            z = T / max(w, h)
            w, h = w * z, h * z
            cv.create_rectangle(cx - w / 2 - 1, cy - h / 2 - 1, cx + w / 2 + 1, cy + h / 2 + 1, outline=c["border"],
                                fill="white")
            ph = self.photo(it)
            img_id = cv.create_image(cx, cy, image=ph) if ph else None
            self.cells[i] = (img_id, cx, cy)
            label = str(i + 1)
            if it[2] % 360:
                label += f"  ↻{it[2] % 360}°"
            if it[0] is None:
                label += "  · " + t("trang trắng")
            elif not pdf_edit._same(it[0], self.path):
                name = it[0].name
                label += "  · " + (name if len(name) <= 16 else name[:15] + "…")
            cv.create_text(cx, y + T + 18, text=label, fill=c["text"], font=(FONT, 9))
        rows = math.ceil(len(self.items) / cols) if self.items else 0
        cv.configure(scrollregion=(0, 0, width, 20 + rows * ch))
        self.update_title()
        self.prioritize()

    def photo(self, it) -> tk.PhotoImage | None:
        T = self.T
        rot = it[2] % 360
        key = (self._key(it) or ("blank", it[3]), rot, T)
        if key in self.photos:
            return self.photos[key]
        if it[0] is None:
            w, h = _vis_size(it)
            z = T / max(w, h)
            img = Image.new("RGB", (max(1, round(w * z)), max(1, round(h * z))), "white")
        else:
            base = self.base.get(self._key(it))
            if base is None:
                return None
            img = base.rotate(-rot, expand=True) if rot else base.copy()
            img.thumbnail((T, T))
        ph = self.photos[key] = _photo(img)
        return ph

    # ------------------------------------------------------------------ ảnh thu nhỏ (luồng nền)
    def queue_renders(self, front: list | None = None):
        with self.lock:
            for it in (front or self.items):
                k = self._key(it)
                if k is None or k in self.base:
                    continue
                job = (self.gen, *k)
                if front is not None:
                    self.jobs.appendleft(job)
                elif job not in self.queued:
                    self.jobs.append(job)
                self.queued.add(job)
        self.wake.set()

    def prioritize(self):
        """Ô đang thấy trên màn hình được vẽ trước."""
        if not self.items:
            return
        top, bot = self.cv.yview()
        total = len(self.items)
        rows = math.ceil(total / self.cols)
        a = max(0, int(top * rows) - 1) * self.cols
        b = min(total, (int(bot * rows) + 2) * self.cols)
        want = [it for it in self.items[a:b] if self._key(it) and self._key(it) not in self.base]
        if want:
            self.queue_renders(list(reversed(want)))

    def _worker(self):
        docs, gen = {}, -1
        while not self.closed:
            with self.lock:
                job = self.jobs.popleft() if self.jobs else None
            if job is None:
                for d in docs.values():                   # rảnh: đóng file (không giữ file khi Lưu)
                    d.close()
                docs.clear()
                self.wake.wait(0.5)
                self.wake.clear()
                continue
            g, src, pno = job
            if g != self.gen:
                continue
            if gen != g:
                for d in docs.values():
                    d.close()
                docs, gen = {}, g
            img = None
            try:
                d = docs.get(src)
                if d is None:
                    if src.suffix.lower() == ".pdf":           # đọc vào bộ nhớ: không khoá file trên đĩa
                        d = pymupdf.open("pdf", src.read_bytes())
                        if d.needs_pass:
                            d.authenticate(self.password or "")
                    else:
                        d = pdf_merge.page_source(src)
                    docs[src] = d
                page = d[pno]
                z = BASE / max(page.rect.width, page.rect.height)
                pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False)
                img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            except Exception:
                img = Image.new("RGB", (60, 85), (235, 235, 235))
            self.results.put(("thumb", g, (src, pno), img))
        for d in docs.values():
            d.close()

    def _poll(self):
        if self.closed:
            return
        got = []
        try:
            while True:
                ev = self.results.get_nowait()
                if ev[0] == "thumb":
                    if ev[1] == self.gen:
                        self.base[ev[2]] = ev[3]
                        got.append(ev[2])
                elif ev[0] == "saved":
                    self._saved(*ev[1:])
                elif ev[0] == "extracted":
                    self.set_busy(False, t("Đã ghi {f}: {n} trang.", f=ev[1].name, n=ev[2]))
                    self.app.show_output(ev[1])
                elif ev[0] == "error":
                    self.set_busy(False, "")
                    self.close_after_save = False
                    messagebox.showerror(self.app.app_title, ev[1], parent=self.win)
        except queue.Empty:
            pass
        if got:
            keys = set(got)
            for i, it in enumerate(self.items):
                if self._key(it) in keys and i in self.cells:
                    img_id, cx, cy = self.cells[i]
                    ph = self.photo(it)
                    if ph is None:
                        continue
                    if img_id:
                        self.cv.itemconfigure(img_id, image=ph)
                    else:
                        self.cells[i] = (self.cv.create_image(cx, cy, image=ph), cx, cy)
        self.win.after(60, self._poll)

    # ------------------------------------------------------------------ chọn, kéo thả
    def index_at(self, ex, ey):
        x, y = self.cv.canvasx(ex), self.cv.canvasy(ey)
        cw, ch = self._cell()
        col, row = int((x - 12) // cw), int((y - 10) // ch)
        if x < 8 or col >= self.cols or row < 0:
            return None
        i = row * self.cols + col
        return i if i < len(self.items) else None

    def gap_at(self, ex, ey) -> int:
        x, y = self.cv.canvasx(ex), self.cv.canvasy(ey)
        cw, ch = self._cell()
        col = min(max(round((x - 12) / cw), 0), self.cols)
        row = max(int((y - 10) // ch), 0)
        return min(row * self.cols + col, len(self.items))

    def on_press(self, e):
        self.cv.focus_set()
        i = self.index_at(e.x, e.y)
        ctrl, shift = e.state & 0x4, e.state & 0x1
        self.drag = {"x": e.x, "y": e.y, "i": i, "moved": False, "plain": False}
        if i is None:
            if not ctrl:
                self.sel.clear()
        elif ctrl:
            self.sel ^= {i}
            self.anchor = i
        elif shift and self.anchor is not None:
            a, b = sorted((self.anchor, i))
            self.sel = set(range(a, b + 1))
        elif i in self.sel:
            self.drag["plain"] = True                    # bấm vào trang đang chọn: có thể kéo cả nhóm
        else:
            self.sel = {i}
            self.anchor = i
        self.redraw()

    def on_motion(self, e):
        d = self.drag
        if not d or d["i"] is None or d["i"] not in self.sel or self.busy:
            return
        if not d["moved"] and abs(e.x - d["x"]) + abs(e.y - d["y"]) < 8:
            return
        d["moved"] = True
        h = self.cv.winfo_height()
        if e.y < 20:
            self.cv.yview_scroll(-1, "units")
        elif e.y > h - 20:
            self.cv.yview_scroll(1, "units")
        g = self.gap_at(e.x, e.y)
        cw, ch = self._cell()
        row, col = divmod(g, self.cols)
        if col == 0 and g == len(self.items) and g:
            row, col = (g - 1) // self.cols, (g - 1) % self.cols + 1
        gx, gy = 12 + col * cw - 7, 10 + row * ch
        self.cv.delete("gap")
        self.cv.create_line(gx, gy - 4, gx, gy + ch - 12, fill=self.app.colors["accent"], width=4, tags="gap")
        self.cv.configure(cursor="fleur")

    def on_release(self, e):
        d, self.drag = self.drag, None
        self.cv.delete("gap")
        self.cv.configure(cursor="")
        if not d:
            return
        if d["moved"]:
            self.move_to(self.gap_at(e.x, e.y))
        elif d["plain"]:
            self.sel = {d["i"]}
            self.anchor = d["i"]
            self.redraw()

    def on_menu(self, e):
        i = self.index_at(e.x, e.y)
        if i is not None and i not in self.sel:
            self.sel, self.anchor = {i}, i
            self.redraw()
        m = tk.Menu(self.win, tearoff=False)
        for txt, cmd, acc in (("Xoay phải 90°", lambda: self.rotate(90), "Ctrl+R"),
                              ("Xoay trái 90°", lambda: self.rotate(-90), "Ctrl+L"),
                              ("Xoay 180°", lambda: self.rotate(180), ""), None,
                              ("Nhân đôi", self.duplicate, "Ctrl+D"), ("Xoá", self.delete, "Delete"), None,
                              ("Chèn trang trắng sau", self.add_blank, ""), ("Chèn file sau…", self.insert_file, ""),
                              None, ("Đảo thứ tự các trang chọn", self.reverse, ""),
                              ("Trích ra file…", self.extract, ""), None, ("Chọn tất cả", self.select_all, "Ctrl+A")):
            if txt is None:
                m.add_separator()
            else:
                m.add_command(label=t(txt), command=cmd, accelerator=acc)
        m.tk_popup(e.x_root, e.y_root)

    def select_all(self):
        self.sel = set(range(len(self.items)))
        self.redraw()

    def step(self, d: int):
        if not self.items:
            return
        cur = (max(self.sel) if d > 0 else min(self.sel)) if self.sel else (-1 if d > 0 else len(self.items))
        i = min(max(cur + d, 0), len(self.items) - 1)
        self.sel, self.anchor = {i}, i
        self.redraw()
        self.see(i)

    def see(self, i: int):
        rows = math.ceil(len(self.items) / self.cols)
        if rows:
            top, bot = self.cv.yview()
            r = i // self.cols
            if not top * rows <= r < bot * rows - 1:
                self.cv.yview_moveto(max(r - 1, 0) / rows)
                self.prioritize()

    # ------------------------------------------------------------------ thao tác
    def _guard(self, need_sel=True) -> bool:
        if self.busy:
            return False
        if need_sel and not self.sel:
            self.info.set(t("Chọn trang trước (bấm vào ảnh trang)."))
            return False
        return True

    def rotate(self, delta: int):
        if not self._guard():
            return
        self.push()
        items = [(s, p, (r + delta) % 360, z) if i in self.sel else (s, p, r, z)
                 for i, (s, p, r, z) in enumerate(self.items)]
        self.apply(items, self.sel)

    def delete(self):
        if not self._guard():
            return
        if len(self.sel) >= len(self.items):
            messagebox.showinfo(self.app.app_title, t("File phải còn ít nhất một trang."), parent=self.win)
            return
        self.push()
        first = min(self.sel)
        self.apply([it for i, it in enumerate(self.items) if i not in self.sel],
                   {min(first, len(self.items) - len(self.sel) - 1)})

    def duplicate(self):
        if not self._guard():
            return
        self.push()
        idx = sorted(self.sel)
        copies = [self.items[i] for i in idx]
        pos = idx[-1] + 1
        self.apply(self.items[:pos] + copies + self.items[pos:], range(pos, pos + len(copies)))

    def reverse(self):
        if not self._guard() or len(self.sel) < 2:
            return
        self.push()
        idx = sorted(self.sel)
        items = list(self.items)
        for i, j in zip(idx, reversed(idx)):
            items[i] = self.items[j]
        self.apply(items, self.sel)

    def _insert_pos(self) -> int:
        return max(self.sel) + 1 if self.sel else len(self.items)

    def add_blank(self):
        if not self._guard(need_sel=False):
            return
        ref = self.items[max(self.sel)] if self.sel else (self.items[-1] if self.items else None)
        size = _vis_size(ref) if ref else (595.0, 842.0)
        pos = self._insert_pos()
        self.push()
        self.apply(self.items[:pos] + [(None, 0, 0, size)] + self.items[pos:], {pos})

    def insert_file(self):
        if not self._guard(need_sel=False):
            return
        names = filedialog.askopenfilenames(parent=self.win, title=t("Chèn file PDF / ảnh"), filetypes=_filetypes())
        new = []
        for name in names:
            p = Path(name)
            try:
                with (pdf_edit.open_pdf(p, self.password) if pdf_edit._same(p, self.path)
                      else pdf_merge.page_source(p)) as d:
                    if d.needs_pass:
                        messagebox.showwarning(self.app.app_title, t("{f}: file có mật khẩu – mở bằng mật khẩu rồi lưu "
                                                                 "lại không mật khẩu", f=p.name), parent=self.win)
                        continue
                    src = self.path if pdf_edit._same(p, self.path) else p
                    new += [(src, i, 0, (pg.rect.width, pg.rect.height)) for i, pg in enumerate(d)]
            except Exception:
                messagebox.showerror(self.app.app_title, t("{f}: không mở được – file hỏng hoặc không phải PDF / ảnh",
                                                       f=p.name), parent=self.win)
        if new:
            pos = self._insert_pos()
            self.push()
            self.apply(self.items[:pos] + new + self.items[pos:], range(pos, pos + len(new)))
            self.see(pos)

    def move_to(self, pos: int):
        idx = sorted(self.sel)
        moving = [self.items[i] for i in idx]
        rest = [it for i, it in enumerate(self.items) if i not in self.sel]
        pos2 = pos - sum(1 for i in idx if i < pos)
        new = rest[:pos2] + moving + rest[pos2:]
        if new == self.items:
            self.redraw()
            return
        self.push()
        self.apply(new, range(pos2, pos2 + len(moving)))

    def nudge(self, d: int):
        """Ctrl+← / →: dời các trang chọn sang trái / phải một ô."""
        if not self._guard():
            return
        idx = sorted(self.sel)
        if (d < 0 and idx[0] == 0) or (d > 0 and idx[-1] == len(self.items) - 1):
            return
        self.move_to(idx[0] - 1 if d < 0 else idx[-1] + 2)
        self.see(min(self.sel))

    def undo(self):
        if self.busy or not self.undo_stack:
            return
        self.redo_stack.append((list(self.items), set(self.sel)))
        self.apply(*self.undo_stack.pop())

    def redo(self):
        if self.busy or not self.redo_stack:
            return
        self.undo_stack.append((list(self.items), set(self.sel)))
        self.apply(*self.redo_stack.pop())

    # ------------------------------------------------------------------ lưu
    def set_busy(self, busy: bool, msg: str):
        self.busy = busy
        for b in self.buttons + [self.btn_save]:
            b.configure(state="disabled" if busy else "normal")
        self.cv.configure(cursor="watch" if busy else "")
        if msg:
            self.info.set(msg)
        elif not busy:
            self.update_title()

    def save(self, as_new: bool = False):
        if self.busy:
            return
        if as_new:
            out = filedialog.asksaveasfilename(parent=self.win, title=t("Lưu thành…"), defaultextension=".pdf",
                                               filetypes=[("PDF", "*.pdf")], initialdir=str(self.path.parent),
                                               initialfile=f"{self.path.stem}_sua.pdf")
            if not out:
                return
            out = Path(out)
        else:
            if not self.dirty():
                self.info.set(t("Không có thay đổi để lưu."))
                return
            if not self.confirmed and not messagebox.askyesno(
                    self.app.app_title, t("Ghi đè lên file {f}? Muốn giữ bản cũ thì bấm No rồi dùng Lưu thành….",
                                      f=self.path.name), parent=self.win):
                return
            self.confirmed = True
            out = self.path
        items = list(self.items)
        self.set_busy(True, t("Đang lưu {f}…", f=out.name))

        def work():
            try:
                r = pdf_edit.organize(self.path, items, out, password=self.password)
                self.results.put(("saved", out, items, r))
            except PermissionError:
                self.results.put(("error", t("Không ghi được {f}: file đang mở ở chương trình khác – đóng file đó "
                                             "rồi thử lại.", f=out.name)))
            except Exception as exc:
                bugreport.note(exc, "sửa trang PDF: lưu")
                self.results.put(("error", t("Lỗi khi lưu: ") + str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def _saved(self, out: Path, items: list, r: dict):
        # ảnh thu nhỏ của file mới: trang i = items[i] (đã xoay) – khỏi vẽ lại
        new_base = {}
        for i, it in enumerate(items):
            if it[0] is None:
                w, h = it[3]
                z = BASE / max(w, h)
                new_base[(out, i)] = Image.new("RGB", (max(1, round(w * z)), max(1, round(h * z))), "white")
                continue
            b = self.base.get(self._key(it))
            if b is not None:
                new_base[(out, i)] = b.rotate(-(it[2] % 360), expand=True) if it[2] % 360 else b
        replaced = pdf_edit._same(out, self.path)
        self.gen += 1
        with self.lock:
            self.jobs.clear()
            self.queued.clear()
        self.base, self.photos = new_base, {}
        if not replaced:                                   # Lưu thành: cửa sổ chuyển sang sửa file mới
            self.app.organizers.pop(self.path, None)
            self.app.organizers[out] = self
        self.path = out
        try:
            self.items = self._load_items(out)
        except Exception as exc:
            messagebox.showerror(self.app.app_title, str(exc), parent=self.win)
            self.on_close(force=True)
            return
        self.saved = list(self.items)
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.sel = {i for i in self.sel if i < len(self.items)}
        self.set_busy(False, "")
        self.queue_renders()
        self.redraw()
        self.info.set(t("Đã lưu {f}: {n} trang.", f=out.name, n=r["pages"]))
        self.app.after_pdf_saved(out, replaced, t("Đã lưu {f}: {n} trang, {s}.", f=out.name, n=r["pages"],
                                                   s=pdf_merge.file_size(r["size"])))
        if self.encrypted:
            self.app.write("   ⚠ " + t(UNRESTRICTED), "warn")
        if self.close_after_save:
            self.on_close(force=True)

    def extract(self):
        if not self._guard():
            return
        items = [self.items[i] for i in sorted(self.sel)]
        out = filedialog.asksaveasfilename(parent=self.win, title=t("Trích ra file…"), defaultextension=".pdf",
                                           filetypes=[("PDF", "*.pdf")], initialdir=str(self.path.parent),
                                           initialfile=f"{self.path.stem}_trich.pdf")
        if not out:
            return
        out = Path(out)
        if pdf_edit._same(out, self.path):
            messagebox.showerror(self.app.app_title, t("Không ghi đè lên file gốc – hãy chọn tên khác."), parent=self.win)
            return
        self.set_busy(True, t("Đang ghi {f}…", f=out.name))

        def work():
            try:
                r = pdf_edit.organize(self.path, items, out, password=self.password)
                self.results.put(("extracted", out, r["pages"]))
            except Exception as exc:
                bugreport.note(exc, "sửa trang PDF: tách trang")
                self.results.put(("error", t("Lỗi khi lưu: ") + str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def on_close(self, force: bool = False):
        if not force:
            if self.busy:
                return
            if self.dirty():
                ans = messagebox.askyesnocancel(self.app.app_title, t("Lưu thay đổi vào {f}?", f=self.path.name),
                                                parent=self.win)
                if ans is None:
                    return
                if ans:
                    self.close_after_save = True
                    self.confirmed = True
                    self.save()
                    return
        self.closed = True
        self.wake.set()
        self.app.organizers.pop(self.path, None)
        self.win.destroy()


def app_has_accent(app) -> bool:
    return bool(getattr(app, "accent_style", False))


# ====================================================================== công cụ PDF
TOOL_TABS = ("number", "stamp", "compress", "split", "password", "image", "table")
POS_LABELS = (("br", "Dưới phải"), ("bc", "Dưới giữa"), ("bl", "Dưới trái"), ("tr", "Trên phải"), ("tc", "Trên giữa"),
              ("tl", "Trên trái"), ("c", "Giữa trang"))
COLOR_LABELS = (("red", "Đỏ"), ("blue", "Xanh"), ("black", "Đen"), ("gray", "Xám"))
UNRESTRICTED = ("File gốc có giới hạn quyền (cấm in / chép / sửa); bản ghi ra không còn giới hạn đó – cần thì đặt lại "
                "ở PDF ▸ Đặt / gỡ mật khẩu.")
STAMP_TEXTS = ("承認", "確認", "検印", "参考図", "施工図", "承認済", "Đã duyệt", "Bản nháp", "APPROVED", "DRAFT")
POS_CUSTOM = "Tự đặt (kéo trên hình)"
STAMP_KINDS = (("date", "Dấu ngày (日付印)"), ("name", "Dấu tên (認印)"), ("name_h", "Dấu tên – chữ ngang"),
               ("box", "Khung chữ"), ("excel", "Dấu từ Excel"), ("watermark", "Chữ chìm chéo trang"))
_DEFAULT_SHEET = re.compile(r"^(sheet|シート|trang tính|feuil|blatt)\s*\d*$", re.I)
NAME_KINDS = pdf_edit.NAME_KINDS
PV_W, PV_H = 360, 270                       # khung xem trước con dấu (px)


def _code(labels, value: str, default: str) -> str:
    return next((c for c, lab in labels if t(lab) == value), default)


def excel_width_mm(data) -> float:
    return pdf_edit._pdf_stamp_box(data, 0)[0] / pdf_edit.MM if data else 40.0


def saved_name_text() -> str:
    """Tên trong dấu tên đã lưu gần nhất (để đổi sang kiểu dấu tên là có sẵn tên), không có thì 印."""
    return next((d.get("text") or "印" for d in reversed(stamp_lib.load()) if d["kind"] in NAME_KINDS), "印")


class StampShelf:
    """Hàng "Dấu đã lưu": ô chọn dấu đã lưu (hoặc gõ tên mới) + nút Lưu, Xoá – dùng chung cho Công cụ PDF ▸ Đóng dấu
    và cửa sổ Ghi chú. get() -> thông số dấu đang chỉnh (kind, text, date, bottom, size, color, opacity);
    apply(dấu đã lưu) đặt lại các ô; note(chữ) báo kết quả."""

    def __init__(self, parent, get, apply, note, width: int = 22, stacked: bool = False):
        self.get, self.apply, self.note = get, apply, note
        f = self.frame = ttk.Frame(parent)
        self.var = tk.StringVar()
        self.cb = ttk.Combobox(f, textvariable=self.var, width=width, postcommand=self.refresh)
        self.cb.grid(row=0, column=0, columnspan=3 if stacked else 1, sticky="w")
        self.cb.bind("<<ComboboxSelected>>", lambda e: self.load())
        self.cb.bind("<Return>", lambda e: self.save())
        r, c = (1, 0) if stacked else (0, 1)
        self.btn_save = ttk.Button(f, text=t("Lưu dấu"), command=self.save)
        self.btn_save.grid(row=r, column=c, sticky="w", padx=(0 if stacked else 6, 0), pady=(4 if stacked else 0, 0))
        self.btn_del = ttk.Button(f, text=t("Xoá"), command=self.delete)
        self.btn_del.grid(row=r, column=c + 1, sticky="w", padx=(6, 0), pady=(4 if stacked else 0, 0))
        self.btn_xl = ttk.Button(f, text=t("Từ Excel…"), command=self.from_excel)
        self.btn_xl.grid(row=r, column=c + 2, sticky="w", padx=(6, 0), pady=(4 if stacked else 0, 0))
        self.xl_q: queue.Queue = queue.Queue()
        self.refresh()

    def refresh(self):
        self.cb.configure(values=stamp_lib.names())

    # ---- con dấu vẽ trong Excel: mỗi trang tính một dấu (excel_stamp – nhờ Excel xuất PDF vector)
    def from_excel(self) -> bool:
        top = self.frame.winfo_toplevel()
        f = filedialog.askopenfilename(parent=top, title=t("Chọn file Excel có con dấu (mỗi trang tính một dấu)"),
                                       filetypes=[("Excel", "*.xlsx *.xlsm *.xls *.xlsb"), ("*.*", "*.*")])
        if not f:
            return False
        for b in (self.btn_save, self.btn_del, self.btn_xl):
            b.configure(state="disabled")
        self.note(t("Đang nhờ Excel xuất con dấu từ {f}…", f=Path(f).name))

        def work():
            import excel_stamp
            try:
                self.xl_q.put(("ok", Path(f), excel_stamp.sheets_to_stamps(f)))
            except Exception as exc:
                bugreport.note(exc, "dấu từ Excel")
                self.xl_q.put(("err", Path(f), str(exc)))

        threading.Thread(target=work, daemon=True).start()
        self.frame.after(150, self._xl_poll)
        return True

    def _xl_poll(self):
        try:
            if not self.frame.winfo_exists():
                return
            res = self.xl_q.get_nowait()
        except queue.Empty:
            self.frame.after(150, self._xl_poll)
            return
        except tk.TclError:
            return
        for b in (self.btn_save, self.btn_del, self.btn_xl):
            b.configure(state="normal")
        kind, path, val = res
        top = self.frame.winfo_toplevel()
        if kind == "err" or not val:
            msg = (t("Không tạo được con dấu từ {f}: ", f=path.name) + t(val) if kind == "err" else
                   t("Không tìm thấy hình vẽ nào trong các trang tính của {f}.", f=path.name))
            self.note(msg)
            messagebox.showerror(t("Dấu đã lưu"), msg + "\n\n" + t(
                "Cần Microsoft Excel trên máy. Vẽ con dấu trong Excel (ô kẻ khung, chữ, hình tròn, chữ dọc…), mỗi "
                "trang tính một dấu, lưu file rồi chọn lại."), parent=top)
            return
        import excel_stamp
        names = []
        for sheet, data in val:
            if _DEFAULT_SHEET.match(sheet.strip()):
                name = path.stem if len(val) == 1 else f"{path.stem} – {sheet}"
            else:
                name = sheet
            w_mm = excel_stamp.pdf_size_mm(data)[0]
            try:
                stamp_lib.put(name, kind=pdf_edit.EXCEL_KIND, text=sheet, size=round(w_mm, 1), color="#000000",
                              opacity=1.0, data=data)
            except (OSError, ValueError) as exc:
                messagebox.showerror(t("Dấu đã lưu"), t("Không lưu được dấu: ") + str(exc), parent=top)
                return
            names.append(name)
        self.refresh()
        self.var.set(names[0])
        d = stamp_lib.get(names[0])
        if d is not None:
            self.apply(d)
        self.note(t("Đã tạo {n} con dấu từ Excel ({f}): {s} – đã lưu vào ô Dấu đã lưu.", n=len(names),
                    f=path.name, s=", ".join(names)))

    def load(self):
        d = stamp_lib.get(self.var.get())
        if d is not None:
            self.apply(d)
            self.note(t("Đã lấy dấu đã lưu “{n}”.", n=d["name"]))

    def save(self):
        cur = self.get()
        name = self.var.get().strip() or " ".join(x for x in (cur["text"], cur.get("bottom", "")) if x) or t("Dấu")
        try:
            new = stamp_lib.put(name, **cur)
        except (OSError, ValueError) as exc:
            messagebox.showerror(t("Dấu đã lưu"), t("Không lưu được dấu: ") + str(exc),
                                 parent=self.frame.winfo_toplevel())
            return
        self.var.set(name)
        self.refresh()
        self.note(t("Đã lưu dấu “{n}” – lần sau chọn lại trong ô Dấu đã lưu.", n=name) if new else
                  t("Đã cập nhật dấu đã lưu “{n}”.", n=name))

    def delete(self):
        name = self.var.get().strip()
        if name not in stamp_lib.names():
            self.note(t("Chọn một dấu đã lưu để xoá."))
            return
        if not messagebox.askokcancel(t("Dấu đã lưu"), t("Xoá dấu đã lưu “{n}”?", n=name),
                                      parent=self.frame.winfo_toplevel()):
            return
        try:
            stamp_lib.delete(name)
        except OSError as exc:
            messagebox.showerror(t("Dấu đã lưu"), str(exc), parent=self.frame.winfo_toplevel())
            return
        self.var.set("")
        self.refresh()
        self.note(t("Đã xoá dấu đã lưu “{n}”.", n=name))


class PdfTools:
    """Hộp thoại 7 tab: đánh số trang, đóng dấu, giảm dung lượng, tách file, mật khẩu, xuất ảnh, bảng → Excel – cho
    file PDF đang xem."""

    def __init__(self, app, path: Path, tab: str = "number", password: str | None = None):
        self.app, self.path, self.password = app, Path(path), password
        with pdf_edit.open_pdf(self.path, password) as d:
            self.n = d.page_count
            self.has_toc = bool(d.get_toc())
        self.encrypted = pdf_edit.is_encrypted(self.path)
        ticks = app.pages.get(self.path, [])
        self.ticked = [i for i, v in enumerate(ticks) if v.get()]
        self.partial = 0 < len(self.ticked) < self.n
        win = self.win = tk.Toplevel(app.root)
        win.title(t("Công cụ PDF") + f" – {self.path.name}")
        win.transient(app.root)
        win.resizable(False, False)
        frm = ttk.Frame(win, padding=16)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text=f"{self.path.name}  ·  " + t("{n} trang", n=self.n) + "  ·  " +
                  pdf_merge.file_size(self.path.stat().st_size), style="Muted.TLabel").pack(anchor="w", pady=(0, 8))
        self.nb = ttk.Notebook(frm)
        self.nb.pack(fill="both", expand=True)
        self.tabs = {}
        for key, name, build in (("number", "Đánh số trang", self.tab_number), ("stamp", "Đóng dấu", self.tab_stamp),
                                 ("compress", "Giảm dung lượng", self.tab_compress), ("split", "Tách file", self.tab_split),
                                 ("password", "Mật khẩu", self.tab_password), ("image", "Xuất ảnh", self.tab_image),
                                 ("table", "Bảng → Excel", self.tab_table)):
            f = ttk.Frame(self.nb, padding=(14, 12))
            f.columnconfigure(1, weight=1)
            self.nb.add(f, text=t(name))
            self.tabs[key] = f
            build(f)
        self.nb.select(self.tabs.get(tab, self.tabs["number"]))
        bottom = ttk.Frame(frm)
        bottom.pack(fill="x", pady=(12, 0))
        ttk.Button(bottom, text=t("Đóng"), command=win.destroy).pack(side="right")
        ttk.Button(bottom, text=t("Thực hiện…"), command=self.run,
                   style="Accent.TButton" if app_has_accent(app) else "TButton").pack(side="right", padx=(0, 6))
        win.bind("<Escape>", lambda e: win.destroy())
        app.dialog_chrome(win)
        win.grab_set()

    # ------------------------------------------------------------------ các tab
    @staticmethod
    def _row(f, r, label, widget, hint=None):
        ttk.Label(f, text=t(label)).grid(row=r, column=0, sticky="w", pady=3, padx=(0, 10))
        widget.grid(row=r, column=1, sticky="w", pady=3)
        if hint:
            ttk.Label(f, text=t(hint), style="Muted.TLabel").grid(row=r, column=2, sticky="w", padx=(8, 0))

    def _hint(self, f, r, text):
        ttk.Label(f, text=wrap_cjk(t(text)), style="Muted.TLabel", wraplength=470, justify="left").grid(
            row=r, column=0, columnspan=3, sticky="w", pady=(10, 0))

    def tab_number(self, f):
        self.num_fmt = tk.StringVar(value="{n} / {N}")
        self._row(f, 0, "Mẫu", ttk.Combobox(f, textvariable=self.num_fmt, width=18,
                                            values=["{n}", "{n} / {N}", "- {n} -", "P.{n}", "{n}/{N}", "No.{n}",
                                                    "{n}頁", "Trang {n}/{N}"]),
                  "{n} = số trang, {N} = số cuối")
        self.num_pos = tk.StringVar(value=t("Dưới giữa"))
        self._row(f, 1, "Vị trí", ttk.Combobox(f, textvariable=self.num_pos, state="readonly", width=18,
                                               values=[t(lab) for c, lab in POS_LABELS if c != "c"]))
        self.num_size = tk.StringVar(value="10")
        self._row(f, 2, "Cỡ chữ (pt)", ttk.Spinbox(f, textvariable=self.num_size, from_=5, to=72, width=8))
        self.num_start = tk.StringVar(value="1")
        self._row(f, 3, "Số bắt đầu", ttk.Spinbox(f, textvariable=self.num_start, from_=0, to=99999, width=8))
        self.num_first = tk.StringVar(value="1")
        self._row(f, 4, "Đánh từ trang", ttk.Spinbox(f, textvariable=self.num_first, from_=1, to=self.n, width=8),
                  "vd 2: bìa không đánh số")
        self.num_color = tk.StringVar(value=t("Đen"))
        self._row(f, 5, "Màu", ttk.Combobox(f, textvariable=self.num_color, state="readonly", width=18,
                                            values=[t(lab) for _, lab in COLOR_LABELS]))
        self.num_margin = tk.StringVar(value="8")
        self._row(f, 6, "Cách mép (mm)", ttk.Spinbox(f, textvariable=self.num_margin, from_=0, to=100, width=8))
        self.num_ticked = tk.BooleanVar(value=False)
        if self.partial:
            ttk.Checkbutton(f, text=t("Chỉ các trang đang tick ({k} trang)", k=len(self.ticked)),
                            variable=self.num_ticked).grid(row=7, column=0, columnspan=3, sticky="w", pady=(6, 0))
        self._hint(f, 8, "Số trang được vẽ thêm lên trang (đúng chiều trang đang hiện, kể cả trang xoay), "
                         "nội dung gốc giữ nguyên.")

    def tab_stamp(self, f):
        self.st_kind = tk.StringVar(value="date")
        self.st_prev_kind = "date"
        self.st_text = tk.StringVar(value="承認")
        self.st_date = tk.StringVar(value=pdf_edit.today())
        self.st_bottom = tk.StringVar(value="")
        self.st_size = tk.StringVar(value="14")
        self.st_color = tk.StringVar(value=t("Đỏ"))
        self.st_opacity = tk.StringVar(value="100")
        self.st_data: bytes | None = None          # PDF của dấu Excel đang chọn
        self.st_shelf = StampShelf(f, self.stamp_values, self.apply_saved_stamp, self.stamp_note)
        self._row(f, 0, "Dấu đã lưu", self.st_shelf.frame)
        kinds = ttk.Frame(f)
        kinds.grid(row=1, column=0, columnspan=3, sticky="w", pady=(2, 6))
        for k, (val, lab) in enumerate(STAMP_KINDS):
            ttk.Radiobutton(kinds, text=t(lab), value=val, variable=self.st_kind,
                            command=self.on_stamp_kind).grid(row=k // 3, column=k % 3, sticky="w", padx=(0, 14))
        self.st_text_box = ttk.Combobox(f, textvariable=self.st_text, width=22, values=STAMP_TEXTS)
        self._row(f, 2, "Chữ", self.st_text_box)
        self.st_date_entry = ttk.Entry(f, textvariable=self.st_date, width=24)
        self._row(f, 3, "Ngày / dòng 2", self.st_date_entry, "trống = không có")
        self.st_bottom_entry = ttk.Entry(f, textvariable=self.st_bottom, width=24)
        self._row(f, 4, "Dòng dưới (tên)", self.st_bottom_entry, "dấu ngày")
        self.st_pos = tk.StringVar(value=t("Trên phải"))
        self.st_pos_box = ttk.Combobox(f, textvariable=self.st_pos, state="readonly", width=27,
                                       values=[t(lab) for _, lab in POS_LABELS] + [t(POS_CUSTOM)])
        self._row(f, 5, "Vị trí", self.st_pos_box)
        self.st_size_hint = tk.StringVar()
        self._row(f, 6, "Cỡ chữ (pt)", ttk.Spinbox(f, textvariable=self.st_size, from_=0, to=300, width=8))
        ttk.Label(f, textvariable=self.st_size_hint, style="Muted.TLabel").grid(row=6, column=2, sticky="w",
                                                                                padx=(8, 0))
        self._row(f, 7, "Màu", ttk.Combobox(f, textvariable=self.st_color, state="readonly", width=22,
                                            values=[t(lab) for _, lab in COLOR_LABELS]))
        self._row(f, 8, "Độ đậm (%)", ttk.Spinbox(f, textvariable=self.st_opacity, from_=5, to=100, width=8))
        self.st_pages = tk.StringVar(value=t("Mọi trang"))
        pages = ["Mọi trang", "Trang đầu", "Trang đang xem"] + (["Các trang đang tick"] if self.partial else [])
        self._row(f, 9, "Trang", ttk.Combobox(f, textvariable=self.st_pages, state="readonly", width=22,
                                              values=[t(p) for p in pages]))
        self._hint(f, 10, "Dấu được vẽ thêm lên trang; chữ Nhật dùng font Yu Gothic / Meiryo (dấu tên: UD デジタル"
                          "教科書体), tiếng Việt dùng Arial. Dấu tên: gõ tên (vd クオン) – chữ Nhật viết dọc trong vòng "
                          "tròn, tên dài hoặc có dấu cách chia hai cột. Bấm Lưu dấu để dùng lại lần sau.")
        self.on_stamp_kind()
        self._stamp_preview(f)

    # ------------------------------------------------------------------ dấu đã lưu
    def stamp_values(self) -> dict:
        kind, text, date, bottom, size, color, op = self._stamp_args()
        return dict(kind=kind, text=text, date=date, bottom=bottom, size=size, color=color, opacity=op,
                    data=self.st_data if kind == pdf_edit.EXCEL_KIND else None)

    def apply_saved_stamp(self, d: dict):
        self.st_data = d.get("data") if d.get("kind") == pdf_edit.EXCEL_KIND else self.st_data
        self.st_kind.set(d.get("kind", "date"))
        self.on_stamp_kind()
        self.st_text.set(d.get("text", ""))
        self.st_date.set(d.get("date", "") or (pdf_edit.today() if d.get("kind") in ("date", "box") else ""))
        self.st_bottom.set(d.get("bottom", ""))
        self.st_size.set(f"{float(d.get('size', 14)):g}")
        rgb = pdf_edit.rgb_of(d.get("color", "red"))
        near = min(COLOR_LABELS, key=lambda cl: sum((a - b) ** 2 for a, b in zip(pdf_edit.COLORS[cl[0]], rgb)))
        self.st_color.set(t(near[1]))
        self.st_opacity.set(str(round(float(d.get("opacity", 1.0)) * 100)))

    def stamp_note(self, msg: str):
        self.pv_info.set(msg)
        self.pv_note_until = time.monotonic() + 4      # xem trước vẽ lại ngay sau đó: giữ thông báo một lúc

    # ------------------------------------------------------------------ xem trước con dấu (kéo để đặt chỗ)
    def _stamp_preview(self, f):
        box = ttk.Frame(f)
        box.grid(row=0, column=3, rowspan=10, sticky="n", padx=(18, 0))
        c = self.app.colors
        cv = self.pv_cv = tk.Canvas(box, width=PV_W, height=PV_H, background=c["canvas"], highlightthickness=1,
                                    highlightbackground=c["border"], cursor="fleur")
        cv.pack()
        self.pv_info = tk.StringVar(value=t("Kéo con dấu trên hình để đặt chỗ khác."))
        ttk.Label(box, textvariable=self.pv_info, style="Muted.TLabel", wraplength=PV_W, justify="left").pack(
            anchor="w", pady=(4, 0))
        self.st_at = None                          # (phân số rộng, phân số cao) của tâm dấu khi tự kéo
        self.pv_pages: dict[int, tuple] = {}       # trang -> (ảnh, rộng pt, cao pt, mức phóng)
        self.pv_loading: set[int] = set()
        self.pv_q: queue.Queue = queue.Queue()
        self.pv_geom = self.pv_stamp = self.pv_job = None
        cv.bind("<ButtonPress-1>", self.pv_drag)
        cv.bind("<B1-Motion>", self.pv_drag)
        for var in (self.st_kind, self.st_text, self.st_date, self.st_bottom, self.st_size, self.st_color,
                    self.st_opacity, self.st_pages):
            var.trace_add("write", lambda *_a: self.schedule_preview())
        self.st_pos.trace_add("write", lambda *_a: self.on_stamp_pos())
        self.schedule_preview(0)
        self.win.after(50, self._pv_poll)

    def on_stamp_pos(self):
        if self.st_pos.get() != t(POS_CUSTOM):
            self.st_at = None
        self.schedule_preview()

    def _pv_pno(self) -> int:
        sel = self.st_pages.get()
        if sel == t("Trang đầu"):
            return 0
        if sel == t("Các trang đang tick") and self.ticked:
            return self.ticked[0]
        return min(self.app.current_page, self.n - 1) if self.path == self.app.current else 0

    def schedule_preview(self, delay: int = 120):
        if self.pv_job:
            self.win.after_cancel(self.pv_job)
        self.pv_job = self.win.after(delay, self.draw_preview)

    def _pv_render(self, pno: int):
        try:
            with pdf_edit.open_pdf(self.path, self.password) as d:
                page = d[pno]
                W, H = page.rect.width, page.rect.height
                z = min((PV_W - 12) / W, (PV_H - 12) / H)
                png = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False).tobytes("png")
            self.pv_q.put((pno, png, W, H, z))
        except Exception as exc:
            bugreport.note(exc, "sửa trang PDF: xem trước")
            self.pv_q.put((pno, None, str(exc), 0, 0))

    def _pv_poll(self):
        try:
            if not self.win.winfo_exists():
                return
        except tk.TclError:
            return
        try:
            while True:
                pno, png, W, H, z = self.pv_q.get_nowait()
                self.pv_loading.discard(pno)
                if png is None:
                    self.pv_info.set(t("Lỗi: ") + W)
                    continue
                self.pv_pages[pno] = (tk.PhotoImage(data=base64.b64encode(png)), W, H, z)
                self.draw_preview()
        except queue.Empty:
            pass
        self.win.after(60, self._pv_poll)

    def _stamp_args(self):
        kind = self.st_kind.get()
        return (kind, self.st_text.get().strip(),
                self.st_date.get().strip() if kind in ("date", "box") else "",
                self.st_bottom.get().strip() if kind == "date" else "", self._num(self.st_size, 14, 0, 400),
                _code(COLOR_LABELS, self.st_color.get(), "red"), self._num(self.st_opacity, 100, 5, 100) / 100)

    def _stamp_center(self, W, H, kind, text, date, size) -> tuple[float, float]:
        if self.st_at is not None:
            return self.st_at[0] * W, self.st_at[1] * H
        if kind == "watermark":
            return W / 2, H / 2
        sw, sh = pdf_edit.stamp_box(kind, text, date, size, (W, H), self.st_data)
        x, y = pdf_edit._anchor(_code(POS_LABELS, self.st_pos.get(), "tr"), W, H, sw, sh, 10 * pdf_edit.MM)
        return x + sw / 2, y + sh / 2

    def draw_preview(self):
        self.pv_job = None
        pno = self._pv_pno()
        cv = self.pv_cv
        if pno not in self.pv_pages:
            if pno not in self.pv_loading:
                self.pv_loading.add(pno)
                threading.Thread(target=self._pv_render, args=(pno,), daemon=True).start()
            cv.delete("all")
            cv.create_text(PV_W / 2, PV_H / 2, text=t("Đang tải trang…"), fill=self.app.colors["muted"])
            return
        img, W, H, z = self.pv_pages[pno]
        ox, oy = (PV_W - W * z) / 2, (PV_H - H * z) / 2
        self.pv_geom = (ox, oy, z, W, H)
        cv.delete("all")
        cv.create_image(ox, oy, image=img, anchor="nw")
        cv.create_rectangle(ox, oy, ox + W * z, oy + H * z, outline=self.app.colors["border"])
        kind, text, date, bottom, size, color, op = self._stamp_args()
        self.pv_stamp = None
        try:
            # vẽ ở độ phân giải gấp 2 rồi thu nhỏ (subsample): nét mảnh vẫn rõ
            png, w, h = pdf_edit.stamp_png(kind, text or " ", date, bottom, size, color, op, (W, H), z * 2,
                                           data=self.st_data if kind == pdf_edit.EXCEL_KIND else None)
        except Exception:
            self.pv_info.set(t("Trang {p}: chưa vẽ được dấu với các thông số này.", p=pno + 1))
            return
        self.pv_stamp = [tk.PhotoImage(data=base64.b64encode(png)).subsample(2, 2), w, h]
        if time.monotonic() > getattr(self, "pv_note_until", 0):
            self.pv_info.set(t("Trang {p} · kéo con dấu trên hình để đặt chỗ khác.", p=pno + 1))
        self._place_stamp(*self._stamp_center(W, H, kind, text or " ", date, size))

    def _place_stamp(self, cx, cy):
        ox, oy, z, W, H = self.pv_geom
        img, w, h = self.pv_stamp
        cv = self.pv_cv
        cv.delete("stamp")
        x, y = ox + (cx - w / 2) * z, oy + (cy - h / 2) * z
        cv.create_image(x, y, image=img, anchor="nw", tags="stamp")
        cv.create_rectangle(x - 1, y - 1, x + w * z + 1, y + h * z + 1, outline=self.app.colors["accent"],
                            dash=(3, 2), tags="stamp")

    def pv_drag(self, e):
        if self.pv_geom is None or self.pv_stamp is None:
            return
        ox, oy, z, W, H = self.pv_geom
        fx = min(max((e.x - ox) / z / W, 0.0), 1.0)
        fy = min(max((e.y - oy) / z / H, 0.0), 1.0)
        self.st_at = (fx, fy)
        if self.st_pos.get() != t(POS_CUSTOM):
            self.st_pos.set(t(POS_CUSTOM))
            if self.pv_job:                           # khỏi vẽ lại cả hình: chỉ dời con dấu
                self.win.after_cancel(self.pv_job)
                self.pv_job = None
        self._place_stamp(fx * W, fy * H)

    def on_stamp_kind(self):
        k = self.st_kind.get()
        if k == pdf_edit.EXCEL_KIND and not self.st_data:
            self.st_kind.set(self.st_prev_kind)        # chưa có dấu Excel: chọn file trước
            self.st_shelf.from_excel()
            return
        prev, self.st_prev_kind = self.st_prev_kind, k
        name = k in NAME_KINDS
        self.st_text_box.configure(state="disabled" if k == pdf_edit.EXCEL_KIND else "normal")
        self.st_bottom_entry.configure(state="normal" if k == "date" else "disabled")
        self.st_date_entry.configure(state="normal" if k in ("date", "box") else "disabled")
        self.st_pos_box.configure(state="disabled" if k == "watermark" else "readonly")
        self.st_size_hint.set(t("dấu tên: cỡ = đường kính (mm), 認印 thường 10,5–12") if name else
                              t("chữ chìm: 0 = tự vừa trang") if k == "watermark" else
                              t("dấu Excel: cỡ = bề rộng (mm), màu giữ như trong Excel") if k == pdf_edit.EXCEL_KIND
                              else "")
        if k == pdf_edit.EXCEL_KIND:
            if prev in NAME_KINDS and self.st_size.get() == "12" or self.st_size.get() in ("0", "14"):
                self.st_size.set(f"{round(excel_width_mm(self.st_data), 1):g}")
            return
        if prev == pdf_edit.EXCEL_KIND:                 # rời dấu Excel: chữ là tên trang tính – đặt lại
            self.st_size.set("12" if name else "14")
            self.st_text.set(saved_name_text() if name else "参考図" if k == "watermark" else "承認")
        if name:
            if prev not in NAME_KINDS:
                if self.st_text.get().strip() in STAMP_TEXTS or not self.st_text.get().strip():
                    self.st_text.set(saved_name_text())
                if self.st_size.get() in ("14", "0"):
                    self.st_size.set("12")
            if self.st_opacity.get() == "25":
                self.st_opacity.set("100")
            if self.st_color.get() == t("Xám"):
                self.st_color.set(t("Đỏ"))
            return
        if prev in NAME_KINDS:
            self.st_text.set("承認" if k != "watermark" else "参考図")
            if self.st_size.get() == "12":
                self.st_size.set("14")
        if k == "watermark":
            self.st_size.set("0")
            self.st_opacity.set("25")
            self.st_color.set(t("Xám"))
            if self.st_text.get() in ("承認", "確認", "検印"):
                self.st_text.set("参考図")
        else:
            if self.st_size.get() == "0":
                self.st_size.set("14")
            if self.st_opacity.get() == "25":
                self.st_opacity.set("100")
            if self.st_color.get() == t("Xám"):
                self.st_color.set(t("Đỏ"))

    def tab_compress(self, f):
        self.cmp_level = tk.StringVar(value="medium")
        for r, (val, lab) in enumerate((("light", "Nhẹ – ảnh trên 250 dpi giảm còn 200 dpi (in đẹp)"),
                                        ("medium", "Vừa – ảnh còn 150 dpi (khuyên dùng: in A3 vẫn rõ)"),
                                        ("strong", "Mạnh – ảnh còn 100 dpi (gửi mail, xem trên màn hình)"))):
            ttk.Radiobutton(f, text=t(lab), value=val, variable=self.cmp_level).grid(row=r, column=0, columnspan=3,
                                                                                     sticky="w", pady=2)
        self._hint(f, 3, "Chỉ ảnh trong PDF (bản scan, ảnh chụp) được giảm độ phân giải và nén lại; nét vector, chữ, "
                         "khổ giấy giữ nguyên. Trang nào ghi lại bị khác bản gốc thì tự giữ đúng trang gốc. File không "
                         "nhỏ đi được thì giữ nguyên.")

    def tab_split(self, f):
        self.sp_mode = tk.StringVar(value="each")
        self.sp_n = tk.StringVar(value="2")
        self.sp_ranges = tk.StringVar(value=f"1-{max(1, self.n // 2)}, {self.n // 2 + 1}-" if self.n > 1 else "1")
        ttk.Radiobutton(f, text=t("Mỗi trang một file"), value="each", variable=self.sp_mode).grid(
            row=0, column=0, sticky="w", pady=2)
        self.sp_titles = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text=t("thêm tên bản vẽ (khung tên) vào tên file"), variable=self.sp_titles).grid(
            row=0, column=1, columnspan=2, sticky="w")
        ttk.Radiobutton(f, text=t("Mỗi N trang"), value="every", variable=self.sp_mode).grid(row=1, column=0,
                                                                                         sticky="w", pady=2)
        ttk.Spinbox(f, textvariable=self.sp_n, from_=1, to=max(self.n, 1), width=8).grid(row=1, column=1, sticky="w")
        ttk.Radiobutton(f, text=t("Theo khoảng trang"), value="ranges", variable=self.sp_mode).grid(row=2, column=0,
                                                                                                 sticky="w", pady=2)
        ttk.Entry(f, textvariable=self.sp_ranges, width=28).grid(row=2, column=1, sticky="w")
        ttk.Label(f, text=t("vd 1-3, 4-10, 11-"), style="Muted.TLabel").grid(row=2, column=2, sticky="w", padx=(8, 0))
        rb = ttk.Radiobutton(f, text=t("Theo mục lục (bookmark) cấp 1"), value="toc", variable=self.sp_mode)
        rb.grid(row=3, column=0, columnspan=2, sticky="w", pady=2)
        if not self.has_toc:
            rb.configure(state="disabled")
        self._hint(f, 4, "Các file được ghi vào một thư mục (mặc định: thư mục <tên file>_tach cạnh file gốc). Mỗi file "
                         "giữ nguyên trang, liên kết và phần mục lục của nó.")

    def tab_password(self, f):
        self.pw_mode = tk.StringVar(value="remove" if self.encrypted else "set")
        ttk.Radiobutton(f, text=t("Đặt mật khẩu"), value="set", variable=self.pw_mode,
                        command=self.on_pw_mode).grid(row=0, column=0, sticky="w")
        rb = ttk.Radiobutton(f, text=t("Gỡ mật khẩu / giới hạn quyền"), value="remove", variable=self.pw_mode,
                             command=self.on_pw_mode)
        rb.grid(row=0, column=1, columnspan=2, sticky="w")
        if not self.encrypted:
            rb.configure(state="disabled")
        self.pw_user, self.pw_user2, self.pw_owner = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.pw_entries = []
        for r, (lab, var) in enumerate((("Mật khẩu mở file", self.pw_user), ("Nhập lại", self.pw_user2),
                                        ("Mật khẩu chủ (đổi quyền)", self.pw_owner)), 1):
            e = ttk.Entry(f, textvariable=var, show="•", width=26)
            self._row(f, r, lab, e, "không bắt buộc" if r == 3 else None)
            self.pw_entries.append(e)
        self.pw_print, self.pw_copy, self.pw_edit = tk.BooleanVar(value=True), tk.BooleanVar(value=True), \
            tk.BooleanVar(value=False)
        perms = ttk.Frame(f)
        perms.grid(row=4, column=0, columnspan=3, sticky="w", pady=(6, 0))
        for lab, var in (("Cho in", self.pw_print), ("Cho chép chữ / ảnh", self.pw_copy),
                         ("Cho sửa, ghi chú", self.pw_edit)):
            cb = ttk.Checkbutton(perms, text=t(lab), variable=var)
            cb.pack(side="left", padx=(0, 12))
            self.pw_entries.append(cb)
        self._hint(f, 5, "Mã hoá AES-256. Mật khẩu mở file trống: ai cũng mở được nhưng bị giới hạn quyền (cần mật "
                         "khẩu chủ). Mật khẩu không lưu ở đâu cả – hãy ghi nhớ.")
        self.on_pw_mode()

    def _pages_row(self, f, r):
        """Ô chọn trang: mọi trang / trang đang xem / các trang đang tick / khoảng trang (vd 1-3, 7)."""
        var = tk.StringVar(value=t("Mọi trang"))
        rng = tk.StringVar(value=f"1-{self.n}")
        fr = ttk.Frame(f)
        vals = ["Mọi trang", "Trang đang xem"] + (["Các trang đang tick"] if self.partial else []) + ["Khoảng trang"]
        cb = ttk.Combobox(fr, textvariable=var, state="readonly", width=20, values=[t(v) for v in vals])
        cb.pack(side="left")
        e = ttk.Entry(fr, textvariable=rng, width=14)
        e.pack(side="left", padx=(6, 0))

        def update(*_):
            e.configure(state="normal" if var.get() == t("Khoảng trang") else "disabled")
        cb.bind("<<ComboboxSelected>>", update)
        update()
        self._row(f, r, "Trang", fr)
        return var, rng

    def _pages(self, var, rng) -> list[int] | None:
        v = var.get()
        if v == t("Mọi trang"):
            return None
        if v == t("Trang đang xem"):
            return [min(self.app.current_page, self.n - 1)]
        if v == t("Các trang đang tick"):
            return list(self.ticked)
        return list(dict.fromkeys(i for g in pdf_edit.parse_ranges(rng.get(), self.n) for i in g))

    def tab_image(self, f):
        self.img_fmt = tk.StringVar(value="png")
        fmts = ttk.Frame(f)
        fmts.grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        for val, lab in (("png", "PNG – nét rõ, không mất chất lượng"), ("jpg", "JPG – nhẹ, hợp bản scan / ảnh chụp"),
                         ("tif", "TIFF – cho máy in, lưu trữ")):
            ttk.Radiobutton(fmts, text=t(lab), value=val, variable=self.img_fmt).pack(anchor="w", pady=1)
        self.img_dpi = tk.StringVar(value="200")
        self._row(f, 1, "Độ phân giải (dpi)", ttk.Combobox(f, textvariable=self.img_dpi, width=8,
                                                            values=["96", "150", "200", "300", "400", "600"]),
                  "200: xem, gửi mail · 300–400: in")
        self.img_gray = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text=t("Ảnh xám (đen trắng)"), variable=self.img_gray).grid(row=2, column=0, columnspan=3,
                                                                                    sticky="w", pady=3)
        self.img_pages, self.img_range = self._pages_row(f, 3)
        self.img_titles = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text=t("thêm tên bản vẽ (khung tên) vào tên file"), variable=self.img_titles).grid(
            row=4, column=0, columnspan=3, sticky="w", pady=3)
        self._hint(f, 5, "Mỗi trang một file ảnh, ghi vào thư mục <tên file>_anh cạnh file gốc (hoặc thư mục bạn chọn). "
                         "Ảnh có ghi dpi nên in ra đúng khổ giấy. Trang quá lớn (A0 ở 600 dpi) được hạ dpi cho vừa "
                         "bộ nhớ.")

    def tab_table(self, f):
        self.tb_pages, self.tb_range = self._pages_row(f, 0)
        self.tb_open = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text=t("Mở file Excel khi xong"), variable=self.tb_open).grid(row=1, column=0,
                                                                                       columnspan=3, sticky="w", pady=3)
        self._hint(f, 2, "Nhận các bảng kẻ ô (部材リスト, 基礎リスト, bảng trong thuyết minh, 施工計画書…) và ghi ra "
                         "một file Excel: mỗi trang có bảng là một sheet, ô gộp giữ nguyên, số ghi thành số. Bảng không "
                         "có đường kẻ ô và trang chữ đã thành nét / ảnh scan thì không nhận được. Bản vẽ thường (mặt "
                         "bằng, mặt đứng) có thể bị nhận nhầm thành bảng – chọn đúng các trang có bảng.")

    def on_pw_mode(self):
        st = "normal" if self.pw_mode.get() == "set" else "disabled"
        for e in self.pw_entries:
            e.configure(state=st)

    # ------------------------------------------------------------------ chạy
    def _ask_out(self, suffix: str, title: str) -> Path | None:
        out = filedialog.asksaveasfilename(parent=self.win, title=t(title), defaultextension=".pdf",
                                           filetypes=[("PDF", "*.pdf")], initialdir=str(self.path.parent),
                                           initialfile=f"{self.path.stem}_{suffix}.pdf")
        return Path(out) if out else None

    @staticmethod
    def _num(var, default, lo=None, hi=None, cast=float):
        try:
            v = cast(str(var.get()).replace(",", "."))
        except ValueError:
            v = default
        if lo is not None:
            v = max(lo, v)
        if hi is not None:
            v = min(hi, v)
        return v

    def run(self):
        tab = next(k for k, f in self.tabs.items() if str(f) == self.nb.select())
        try:
            job = getattr(self, f"job_{tab}")()
        except ValueError as exc:
            messagebox.showerror(self.app.app_title, str(exc), parent=self.win)
            return
        if job:
            label, fn = job
            if self.encrypted and tab not in ("password", "image", "table"):   # ghi lại PDF làm mất giới hạn quyền
                job_fn = fn

                def fn(progress):
                    res = job_fn(progress)
                    res.setdefault("warnings", []).append(t(UNRESTRICTED))
                    res["quiet_warnings"] = True
                    return res
            self.win.destroy()
            self.app.run_pdf_task(label, fn)

    def job_number(self):
        fmt = self.num_fmt.get().strip() or "{n}"
        if "{n}" not in fmt:
            raise ValueError(t("Mẫu số trang phải có {n}."))
        out = self._ask_out("sotrang", "Đánh số trang")
        if not out:
            return None
        kw = dict(fmt=fmt, pos=_code(POS_LABELS, self.num_pos.get(), "bc"),
                  size=self._num(self.num_size, 10, 4, 200), start=self._num(self.num_start, 1, 0, cast=int),
                  first=self._num(self.num_first, 1, 1, self.n, int), color=_code(COLOR_LABELS, self.num_color.get(),
                                                                                   "black"),
                  margin_mm=self._num(self.num_margin, 8, 0, 200),
                  pages=self.ticked if self.partial and self.num_ticked.get() else None, password=self.password)
        src = self.path

        def fn(progress):
            progress(0.1, t("Đang đánh số trang {f}…", f=src.name))
            r = pdf_edit.number_pages(src, out, **kw)
            return {"msg": t("Đã đánh số {n} trang → {f}", n=r["pages"], f=out.name), "files": [out]}
        return t("Đánh số trang"), fn

    def job_stamp(self):
        text = self.st_text.get().strip()
        kind = self.st_kind.get()
        if kind == pdf_edit.EXCEL_KIND and not self.st_data:
            raise ValueError(t("Chưa chọn con dấu Excel."))
        if not text and kind not in ("date", pdf_edit.EXCEL_KIND):
            raise ValueError(t("Chưa nhập chữ cho dấu."))
        sel = self.st_pages.get()
        pages = None if sel == t("Mọi trang") else [0] if sel == t("Trang đầu") else \
            [self.app.current_page] if sel == t("Trang đang xem") else self.ticked
        out = self._ask_out("dau", "Đóng dấu")
        if not out:
            return None
        kw = dict(kind=kind, text=text, date=self.st_date.get().strip() if kind in ("date", "box") else "",
                  bottom=self.st_bottom.get().strip() if kind == "date" else "",
                  pos=_code(POS_LABELS, self.st_pos.get(), "tr"), size=self._num(self.st_size, 14, 0, 400),
                  at=self.st_at if self.st_pos.get() == t(POS_CUSTOM) else None,
                  color=_code(COLOR_LABELS, self.st_color.get(), "red"),
                  opacity=self._num(self.st_opacity, 100, 5, 100) / 100, pages=pages, password=self.password,
                  data=self.st_data if kind == pdf_edit.EXCEL_KIND else None)
        src = self.path

        def fn(progress):
            progress(0.1, t("Đang đóng dấu {f}…", f=src.name))
            r = pdf_edit.stamp(src, out, **kw)
            return {"msg": t("Đã đóng dấu {n} trang → {f}", n=r["pages"], f=out.name), "files": [out]}
        return t("Đóng dấu"), fn

    def job_compress(self):
        out = self._ask_out("nen", "Giảm dung lượng")
        if not out:
            return None
        level, src, pw = self.cmp_level.get(), self.path, self.password

        def fn(progress):
            progress(0.1, t("Đang giảm dung lượng {f}… (file lớn mất vài chục giây)", f=src.name))
            r = pdf_edit.compress(src, out, level, password=pw)
            if r["kept"]:
                msg = t("{f}: không giảm thêm được ({s}) – ảnh trong file đã nhỏ hoặc file chủ yếu là nét vector.",
                        f=src.name, s=pdf_merge.file_size(r["before"]))
            else:
                msg = t("Đã giảm dung lượng {f}: {a} → {b} (còn {p}%)", f=out.name,
                        a=pdf_merge.file_size(r["before"]), b=pdf_merge.file_size(r["after"]),
                        p=round(100 * r["after"] / r["before"]))
            warn = [t("Trang {p}: ghi lại ảnh làm khác nội dung – giữ nguyên trang gốc.", p=p) for p in r["restored"]]
            return {"msg": msg, "files": [out], "warnings": warn, "quiet_warnings": True}
        return t("Giảm dung lượng"), fn

    def job_split(self):
        mode = self.sp_mode.get()
        if mode == "ranges":
            pdf_edit.parse_ranges(self.sp_ranges.get(), self.n)       # báo lỗi cú pháp ngay
        default = self.path.parent / f"{self.path.stem}_tach"
        d = filedialog.askdirectory(parent=self.win, title=t("Chọn thư mục lưu các file tách"),
                                    initialdir=str(self.path.parent))
        if not d:
            return None
        out_dir = Path(d)
        if pdf_edit._same(out_dir, self.path.parent):
            out_dir = default                               # không rải hàng chục file cạnh file gốc
        titles = self.app.page_titles.get(self.path) if mode == "each" and self.sp_titles.get() else None
        kw = dict(n=self._num(self.sp_n, 2, 1, cast=int), ranges=self.sp_ranges.get(), titles=titles,
                  password=self.password)
        src = self.path

        def fn(progress):
            files = pdf_edit.split(src, out_dir, mode, progress=progress, **kw)
            return {"msg": t("Đã tách {f} thành {n} file trong {d}", f=src.name, n=len(files), d=out_dir),
                    "files": files, "folder": out_dir}
        return t("Tách file"), fn

    def job_password(self):
        src, pw = self.path, self.password
        if self.pw_mode.get() == "remove":
            out = self._ask_out("bomatkhau", "Gỡ mật khẩu")
            if not out:
                return None

            def fn(progress):
                progress(0.2, t("Đang gỡ mật khẩu {f}…", f=src.name))
                pdf_edit.unprotect(src, out, password=pw)
                return {"msg": t("Đã gỡ mật khẩu → {f}", f=out.name), "files": [out]}
            return t("Gỡ mật khẩu"), fn
        user, owner = self.pw_user.get(), self.pw_owner.get()
        if user != self.pw_user2.get():
            raise ValueError(t("Hai lần nhập mật khẩu mở file không giống nhau."))
        restrict = not (self.pw_print.get() and self.pw_copy.get() and self.pw_edit.get())
        if not user and not owner:
            raise ValueError(t("Chưa nhập mật khẩu."))
        if not user and not restrict:
            raise ValueError(t("Không có mật khẩu mở file và không giới hạn quyền nào – file sẽ không được bảo vệ."))
        out = self._ask_out("matkhau", "Đặt mật khẩu")
        if not out:
            return None
        kw = dict(user_pw=user, owner_pw=owner, allow_print=self.pw_print.get(), allow_copy=self.pw_copy.get(),
                  allow_edit=self.pw_edit.get(), password=pw)

        def fn(progress):
            progress(0.2, t("Đang đặt mật khẩu {f}…", f=src.name))
            pdf_edit.protect(src, out, **kw)        # file có mật khẩu không đưa vào danh sách (xem / chuyển cần bản mở)
            return {"msg": t("Đã đặt mật khẩu → {f}", f=out.name), "files": [], "locked": out}
        return t("Đặt mật khẩu"), fn

    def job_image(self):
        pages = self._pages(self.img_pages, self.img_range)
        d = filedialog.askdirectory(parent=self.win, title=t("Chọn thư mục lưu ảnh"), initialdir=str(self.path.parent))
        if not d:
            return None
        out_dir = Path(d)
        if pdf_edit._same(out_dir, self.path.parent):
            out_dir = self.path.parent / f"{self.path.stem}_anh"      # không rải hàng chục ảnh cạnh file gốc
        fmt, gray = self.img_fmt.get(), self.img_gray.get()
        dpi = self._num(self.img_dpi, 200, 36, 1200, int)
        titles = self.app.page_titles.get(self.path) if self.img_titles.get() else None
        src, pw = self.path, self.password

        def fn(progress):
            r = pdf_edit.to_images(src, out_dir, fmt=fmt, dpi=dpi, pages=pages, gray=gray, titles=titles, password=pw,
                                   progress=progress)
            warn = [t("Trang {p} quá lớn: xuất ở {d} dpi.", p=p, d=real) for p, real in r["reduced"]]
            return {"msg": t("Đã xuất {n} ảnh {fmt} ({dpi} dpi) vào {d}", n=len(r["files"]), fmt=fmt.upper(), dpi=dpi,
                             d=out_dir), "files": [], "folder": out_dir, "warnings": warn, "quiet_warnings": True}
        return t("Xuất ảnh"), fn

    def job_table(self):
        import pdf_tables
        pages = self._pages(self.tb_pages, self.tb_range)
        out = filedialog.asksaveasfilename(parent=self.win, title=t("Bảng → Excel"), defaultextension=".xlsx",
                                           filetypes=[("Excel", "*.xlsx")], initialdir=str(self.path.parent),
                                           initialfile=f"{self.path.stem}_bang.xlsx")
        if not out:
            return None
        out = Path(out)
        open_after = self.tb_open.get()
        titles = self.app.page_titles.get(self.path)
        src, pw = self.path, self.password

        def fn(progress):
            r = pdf_tables.tables_to_xlsx(src, out, pages=pages, titles=titles, password=pw, progress=progress)
            if not r["tables"]:
                raise ValueError(t("Không tìm thấy bảng kẻ ô nào trong {n} trang đã chọn của {f}.", n=r["pages"],
                                   f=src.name))
            return {"msg": t("Đã ghi {k} bảng ({s} trang có bảng) → {f}", k=r["tables"], s=r["sheets"], f=out.name),
                    "files": [], "output": out, "open": out if open_after else None}
        return t("Bảng → Excel"), fn
