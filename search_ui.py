"""Hộp thoại Tìm chữ (Ctrl+F): tìm trong file đang xem hoặc mọi file PDF / JWW / DXF của danh sách, liệt kê từng chỗ
(file, trang, tên bản vẽ, dòng chữ). Bấm một dòng: nhảy tới trang đó, phóng tới chỗ đó; mọi chỗ trên trang được tô
sáng. F3 / Shift+F3: chỗ sau / chỗ trước. Lưu danh sách ra CSV (mở bằng Excel) – vd đếm số chỗ ghi "M20"."""
from __future__ import annotations

import csv
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

import pymupdf

import pdf_search
from i18n import t, wrap_cjk

MAX_ROWS = 3000                 # danh sách chỉ hiện chừng này dòng (đếm và lưu CSV thì đủ cả)


class SearchDialog:
    def __init__(self, app):
        self.app = app
        self.events: queue.Queue = queue.Queue()
        self.token = 0
        self.all: list[tuple] = []          # (file, trang, Rect | None, dòng chữ, tên bản vẽ, thứ tự trong file)
        self.query = ""
        self.done = True
        self.picked = False                 # người dùng đã chọn một dòng trong lần tìm này
        win = self.win = tk.Toplevel(app.root)
        win.title(t("Tìm chữ"))
        win.transient(app.root)
        win.minsize(640, 360)
        win.geometry("820x480")
        frm = ttk.Frame(win, padding=12)
        frm.pack(fill="both", expand=True)
        top = ttk.Frame(frm)
        top.pack(fill="x")
        self.var = tk.StringVar(value=getattr(app, "last_find", ""))
        self.entry = ttk.Entry(top, textvariable=self.var, width=36)
        self.entry.pack(side="left", fill="x", expand=True)
        ttk.Button(top, text=t("Tìm"), command=self.search,
                   style="Accent.TButton" if getattr(app, "accent_style", False) else "TButton").pack(
            side="left", padx=(6, 0))
        self.scopes = (t("File đang xem"), t("Mọi file trong danh sách"))
        many = sum(1 for p in app.files if p.suffix.lower() in pdf_search.SUPPORTED) > 1
        self.scope = tk.StringVar(value=self.scopes[1] if many else self.scopes[0])
        ttk.Combobox(top, textvariable=self.scope, state="readonly", width=24, values=self.scopes).pack(
            side="left", padx=(8, 0))
        ttk.Label(frm, text=wrap_cjk(t("Không phân biệt chữ toàn cỡ / nửa cỡ, hoa / thường, dấu cách: Ｈ－３００ = "
                                       "H-300, 部 位 = 部位; 350x350 tìm ra cả 350×350. Trang chữ đã thành nét / ảnh "
                                       "scan không có lớp chữ nên không tìm được.")),
                  style="Muted.TLabel", wraplength=780, justify="left").pack(anchor="w", pady=(6, 6))
        box = ttk.Frame(frm)
        box.pack(fill="both", expand=True)
        tv = self.tv = ttk.Treeview(box, columns=("file", "page", "title", "text"), show="headings",
                                    selectmode="browse")
        for col, txt, w, stretch in (("file", "File", 190, False), ("page", "Trang", 52, False),
                                     ("title", "Bản vẽ", 180, False), ("text", "Chữ", 360, True)):
            tv.heading(col, text=t(txt), anchor="w")
            tv.column(col, width=w, stretch=stretch, anchor="w")
        vsb = ttk.Scrollbar(box, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=vsb.set)
        tv.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        bottom = ttk.Frame(frm)
        bottom.pack(fill="x", pady=(8, 0))
        self.info = tk.StringVar(value=t("Nhập chữ cần tìm rồi bấm Enter."))
        ttk.Label(bottom, textvariable=self.info, style="Muted.TLabel", wraplength=430, justify="left").pack(
            side="left", fill="x", expand=True)
        ttk.Button(bottom, text=t("Đóng"), command=self.close).pack(side="right")
        ttk.Button(bottom, text=t("Lưu kết quả (CSV)…"), command=self.export).pack(side="right", padx=(0, 6))
        ttk.Button(bottom, text=t("Sau ▶"), command=lambda: self.step(1)).pack(side="right", padx=(0, 6))
        ttk.Button(bottom, text=t("◀ Trước"), command=lambda: self.step(-1)).pack(side="right", padx=(0, 4))
        self.entry.bind("<Return>", lambda e: self.search())
        self.entry.bind("<KP_Enter>", lambda e: self.search())
        tv.bind("<<TreeviewSelect>>", lambda e: self.on_select())
        win.bind("<Escape>", lambda e: self.close())
        win.bind("<F3>", lambda e: self.step(1))
        win.bind("<Shift-F3>", lambda e: self.step(-1))
        win.protocol("WM_DELETE_WINDOW", self.close)
        app.dialog_chrome(win)
        self.focus()
        self.poll()

    def focus(self):
        self.win.deiconify()
        self.win.lift()
        self.entry.focus_set()
        self.entry.select_range(0, "end")

    # ------------------------------------------------------------------ tìm
    def files(self) -> list[Path]:
        app = self.app
        files = [app.current] if self.scope.get() == self.scopes[0] else list(app.files)
        return [p for p in files if p is not None and p.suffix.lower() in pdf_search.SUPPORTED]

    def search(self):
        text = self.var.get().strip()
        q = pdf_search.normalize(text)
        self.token += 1
        self.tv.delete(*self.tv.get_children())
        self.all.clear()
        self.picked = False
        self.query = text
        self.app.last_find = text
        self.app.find_query = q or None
        self.app.find_focus = None
        self.app.update_find_marks()
        if not q:
            self.info.set(t("Nhập chữ cần tìm rồi bấm Enter."))
            return
        files = self.files()
        if not files:
            self.info.set(t("Chưa có file PDF / JWW / DXF nào để tìm."))
            return
        self.stats = dict(pages=set(), files=set(), notext=0, errors=[], total=len(files), at=0)
        self.done = False
        self.info.set(t("Đang tìm “{q}”…", q=text))
        threading.Thread(target=self.worker, args=(self.token, q, files), daemon=True).start()

    def worker(self, token: int, q: str, files: list[Path]):
        import refine
        put = self.events.put
        stop = lambda: token != self.token          # noqa: E731
        for k, p in enumerate(files):
            if stop():
                return
            put(("file", token, k, p))
            try:
                if p.suffix.lower() == ".pdf":
                    titles = self.app.page_titles.get(p) or []
                    tdoc = None
                    try:
                        for pno, hits in pdf_search.search_pdf(p, q, stop=stop):
                            if hits is None:
                                put(("notext", token, p, pno))
                                continue
                            if not hits:
                                continue
                            title = titles[pno] if pno < len(titles) else ""
                            if not title:
                                try:
                                    tdoc = tdoc or pymupdf.open(p)
                                    title = "  ".join(x for x in refine.drawing_title(tdoc[pno]) if x)
                                except Exception:
                                    title = ""
                            put(("hits", token, p, pno, title, [(tuple(r), s) for r, s in hits]))
                    finally:
                        if tdoc is not None:
                            tdoc.close()
                else:
                    lines = pdf_search.search_cad(p, q)
                    if lines:
                        put(("hits", token, p, 0, "", [(None, s) for s in lines]))
            except Exception as exc:
                put(("err", token, p, str(exc)))
        put(("done", token))

    def poll(self):
        try:
            if not self.win.winfo_exists():
                return
        except tk.TclError:
            return
        changed = False
        try:
            while True:
                ev = self.events.get_nowait()
                if ev[1] != self.token:
                    continue
                kind, changed = ev[0], True
                if kind == "file":
                    self.stats["at"] = ev[2] + 1
                elif kind == "hits":
                    _, _, p, pno, title, hits = ev
                    titles = self.app.page_titles.get(p)
                    if title and titles is not None and pno < len(titles) and not titles[pno]:
                        titles[pno] = title                 # dùng lại cho ảnh thu nhỏ / tên file
                    seen: dict[str, int] = {}
                    for rect, text in hits:
                        n = seen[text] = seen.get(text, -1) + 1        # JWW: lần thứ mấy dòng chữ này xuất hiện
                        self.all.append((p, pno, rect, text, title, n))
                        self.stats["pages"].add((p, pno))
                        self.stats["files"].add(p)
                        if len(self.all) <= MAX_ROWS:
                            iid = str(len(self.all) - 1)
                            page = pno + 1 if p.suffix.lower() == ".pdf" else "–"
                            self.tv.insert("", "end", iid=iid, values=(p.name, page, title, text))
                    if not self.picked and not self.tv.selection() and self.tv.get_children():
                        first = self.tv.get_children()[0]
                        self.tv.selection_set(first)            # chỗ đầu tiên: xem ngay
                        self.tv.see(first)
                elif kind == "notext":
                    self.stats["notext"] += 1
                elif kind == "err":
                    self.stats["errors"].append(f"{ev[2].name}: {ev[3]}")
                elif kind == "done":
                    self.done = True
        except queue.Empty:
            pass
        if changed:
            self.update_info()
        self.win.after(60, self.poll)

    def update_info(self):
        s = self.stats
        n = len(self.all)
        if self.done and n == 0:
            msg = t("Không tìm thấy “{q}”.", q=self.query)
        else:
            msg = t("{n} chỗ · {p} trang · {f} file", n=n, p=len(s["pages"]), f=len(s["files"]))
            if n > MAX_ROWS:
                msg += "  " + t("(danh sách hiện {m} chỗ đầu; CSV có đủ)", m=MAX_ROWS)
        if not self.done:
            msg = t("Đang tìm ({i}/{k} file)…", i=s["at"], k=s["total"]) + "  " + msg
        if s["notext"]:
            msg += "\n" + t("{n} trang không có lớp chữ (chữ đã thành nét / ảnh scan) – không tìm được.", n=s["notext"])
        if s["errors"]:
            msg += "\n" + t("Lỗi: ") + "; ".join(s["errors"][:3])
        self.info.set(msg)

    # ------------------------------------------------------------------ chọn, chuyển chỗ
    def on_select(self):
        sel = self.tv.selection()
        if not sel:
            return
        self.picked = True
        p, pno, rect, text, title, n = self.all[int(sel[0])]
        self.app.show_find_hit(p, pno, rect, text, n)

    def step(self, d: int):
        items = self.tv.get_children()
        if not items:
            return
        sel = self.tv.selection()
        i = (items.index(sel[0]) + d) % len(items) if sel else (0 if d > 0 else len(items) - 1)
        self.tv.selection_set(items[i])
        self.tv.see(items[i])

    def export(self):
        if not self.all:
            return
        first = self.all[0][0]
        name = pdf_search_safe(self.query) or "tim"
        out = filedialog.asksaveasfilename(parent=self.win, title=t("Lưu kết quả (CSV)…"), defaultextension=".csv",
                                           filetypes=[("CSV (Excel)", "*.csv")], initialdir=str(first.parent),
                                           initialfile=f"tim_{name}.csv")
        if not out:
            return
        with open(out, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow([t("Tìm"), self.query])
            w.writerow([t(h) for h in ("File", "Trang", "Bản vẽ", "Chữ", "Thư mục")])
            for p, pno, rect, text, title, n in self.all:
                w.writerow([p.name, pno + 1 if p.suffix.lower() == ".pdf" else "", title, text, str(p.parent)])
        self.app.write("✔ " + t("Đã lưu {n} chỗ tìm thấy → {f}", n=len(self.all), f=Path(out).name), "ok", Path(out))
        self.info.set(t("Đã lưu {n} chỗ tìm thấy → {f}", n=len(self.all), f=Path(out).name))

    def close(self):
        self.token += 1                          # dừng luồng tìm
        app = self.app
        app.find_query = None
        app.find_focus = None
        app.search_dlg = None
        app.update_find_marks()
        try:
            self.win.destroy()
        except tk.TclError:
            pass


def pdf_search_safe(text: str) -> str:
    import pdf_edit
    return pdf_edit.safe_name(text, 30)
