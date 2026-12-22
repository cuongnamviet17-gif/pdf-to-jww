"""Khung xem trang PDF: phóng to/thu nhỏ (con lăn chuột), kéo để di chuyển, đo khoảng cách có bắt điểm.

Toạ độ "trang" ở đây là toạ độ trang đã xoay (pt, gốc trên trái, y hướng xuống) – đúng như hình hiển thị.
"""
from __future__ import annotations

import base64
import math
import queue
import threading
import tkinter as tk
from pathlib import Path

import numpy as np
import pymupdf
import tkinter.font as tkfont

from i18n import t

PT_TO_MM = 25.4 / 72.0
SNAP_PX = 9                 # bán kính bắt điểm (pixel màn hình)
MIN_ZOOM, MAX_ZOOM = 0.05, 60.0   # pixel trên 1 pt
SNAP_NAMES = {"center": "tâm", "end": "đầu mút", "cross": "giao điểm", "mid": "trung điểm"}
MODE_HINT = {
    "dist": "Đo khoảng cách: bấm điểm đầu rồi điểm cuối.",
    "area": "Đo diện tích: bấm lần lượt các góc, bấm lại điểm đầu / nhấp đúp / Enter để khép vùng. "
            "Backspace bỏ điểm vừa bấm.",
    "angle": "Đo góc: bấm một điểm trên cạnh thứ nhất, rồi đỉnh góc, rồi một điểm trên cạnh thứ hai.",
}


def _composite(under: pymupdf.Pixmap, over: pymupdf.Pixmap) -> pymupdf.Pixmap:
    """Chồng hình: trang gốc thành xám nhạt, kết quả phủ lên bằng màu đỏ."""
    h, w = min(under.h, over.h), min(under.w, over.w)
    a = np.frombuffer(under.samples, np.uint8).reshape(under.h, under.w, under.n)[:h, :w, :3]
    b = np.frombuffer(over.samples, np.uint8).reshape(over.h, over.w, over.n)[:h, :w, :3]
    d1 = 1.0 - a.mean(axis=2, keepdims=True) / 255.0      # độ đậm nét gốc
    d2 = 1.0 - b.mean(axis=2, keepdims=True) / 255.0      # độ đậm nét kết quả
    out = 255.0 - d1 * 150.0                               # gốc: xám
    out = out * (1.0 - d2) + np.array([225.0, 0.0, 0.0]) * d2
    out = np.ascontiguousarray(out.clip(0, 255).astype(np.uint8))
    return pymupdf.Pixmap(pymupdf.csRGB, w, h, out.tobytes(), False)


def _ink(pix: pymupdf.Pixmap) -> np.ndarray:
    """Độ đậm (0 trắng – 1 đen) của từng điểm ảnh."""
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)[:, :, :3]
    return 1.0 - a.mean(axis=2) / 255.0


def _grow(d: np.ndarray) -> np.ndarray:
    """Nở 1 điểm ảnh (lọc max 3×3): bỏ qua lệch răng cưa khi so hai hình."""
    g = d.copy()
    g[1:, :] = np.maximum(g[1:, :], d[:-1, :])
    g[:-1, :] = np.maximum(g[:-1, :], d[1:, :])
    h = g.copy()
    h[:, 1:] = np.maximum(h[:, 1:], g[:, :-1])
    h[:, :-1] = np.maximum(h[:, :-1], g[:, 1:])
    return h


def _diff_composite(new: np.ndarray, old: np.ndarray) -> pymupdf.Pixmap:
    """So sánh hai bản: giống nhau = xám, chỉ bản mới có = đỏ, chỉ bản cũ có = xanh."""
    h, w = new.shape
    only_new = np.clip(new - _grow(old), 0, 1)[..., None]
    only_old = np.clip(old - _grow(new), 0, 1)[..., None]
    same = np.minimum(new, _grow(old))[..., None]
    out = 255.0 - same * 165.0
    out = out * (1 - only_new) + np.array([225.0, 0.0, 0.0]) * only_new
    out = out * (1 - only_old) + np.array([0.0, 90.0, 255.0]) * only_old
    out = np.ascontiguousarray(out.clip(0, 255).astype(np.uint8))
    return pymupdf.Pixmap(pymupdf.csRGB, w, h, out.tobytes(), False)


def _render_shifted(page: pymupdf.Page, z: float, rect: pymupdf.Rect, shift, size) -> np.ndarray:
    """Độ đậm của vùng `rect` (toạ độ trang mới) lấy từ trang cũ dời đi `shift` (cũ + shift = mới)."""
    w, h = size
    out = np.zeros((h, w))
    src = pymupdf.Rect(rect.x0 - shift[0], rect.y0 - shift[1], rect.x1 - shift[0], rect.y1 - shift[1])
    vis = src & page.rect
    if vis.is_empty:
        return out
    d = _ink(page.get_pixmap(matrix=pymupdf.Matrix(z, z), clip=vis, alpha=False))
    ox, oy = round((vis.x0 - src.x0) * z), round((vis.y0 - src.y0) * z)
    hh, ww = min(d.shape[0], h - oy), min(d.shape[1], w - ox)
    if hh > 0 and ww > 0:
        out[oy:oy + hh, ox:ox + ww] = d[:hh, :ww]
    return out


def _phase_shift(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    """Độ dời (x, y) điểm ảnh để b trùng a: a(p) ≈ b(p − dời) – tương quan pha."""
    h, w = max(a.shape[0], b.shape[0]), max(a.shape[1], b.shape[1])
    A = np.zeros((h, w))
    B = np.zeros((h, w))
    A[:a.shape[0], :a.shape[1]] = a
    B[:b.shape[0], :b.shape[1]] = b
    F = np.fft.rfft2(A) * np.conj(np.fft.rfft2(B))
    r = np.fft.irfft2(F / (np.abs(F) + 1e-9), s=(h, w))
    py, px = np.unravel_index(int(r.argmax()), r.shape)
    return float(px - w if px > w // 2 else px), float(py - h if py > h // 2 else py)


def align_pages(new_path, new_pno: int, old_path, old_pno: int) -> tuple[float, float]:
    """Độ dời (pt) để trang cũ trùng trang mới (điểm cũ + dời = điểm mới).

    Bước thô ở 1 điểm ảnh/pt trên cả trang, bước tinh ở 4 điểm ảnh/pt trên vùng nhiều nét nhất.
    """
    with pymupdf.open(new_path) as dn, pymupdf.open(old_path) as do:
        pn, po = dn[new_pno], do[old_pno]
        a = _ink(pn.get_pixmap(alpha=False))
        b = _ink(po.get_pixmap(alpha=False))
        sx, sy = _phase_shift(a, b)
        # vùng 200×200 pt nhiều nét nhất của trang mới
        k = 50
        hb, wb = a.shape[0] // k, a.shape[1] // k
        blocks = a[:hb * k, :wb * k].reshape(hb, k, wb, k).sum(axis=(1, 3))
        best = 0.0, 0, 0
        for by in range(max(hb - 3, 1)):
            for bx in range(max(wb - 3, 1)):
                v = blocks[by:by + 4, bx:bx + 4].sum()
                if v > best[0]:
                    best = v, bx, by
        _, bx, by = best
        rect = pymupdf.Rect(bx * k, by * k, bx * k + 4 * k, by * k + 4 * k) & pn.rect
        z = 4.0
        fa = _ink(pn.get_pixmap(matrix=pymupdf.Matrix(z, z), clip=rect, alpha=False))
        fb = _render_shifted(po, z, rect, (sx, sy), (fa.shape[1], fa.shape[0]))
        rx, ry = _phase_shift(fa, fb)
        if abs(rx) <= 2 * z and abs(ry) <= 2 * z:        # tinh chỉnh hợp lý (≤ 2 pt)
            sx, sy = sx + rx / z, sy + ry / z
    return sx, sy


class _Nearest:
    """Điểm gần nhất trong một tập điểm. Vài chục nghìn điểm: tìm thẳng bằng numpy vẫn dưới 1 ms
    (không cần scipy – bản EXE nhẹ hơn ~100 MB)."""

    def __init__(self, pts: np.ndarray):
        self.pts = np.asarray(pts, dtype=float)

    def query(self, p) -> tuple[float, int]:
        d = np.hypot(self.pts[:, 0] - p[0], self.pts[:, 1] - p[1])
        i = int(d.argmin())
        return float(d[i]), i


def _near_segments(segs: np.ndarray, p, r: float, limit: int = 60) -> np.ndarray:
    """Các đoạn thẳng đi qua trong bán kính r quanh điểm p (nhiều nhất `limit` đoạn gần nhất)."""
    if not len(segs):
        return segs
    a, ab = segs[:, :2], segs[:, 2:] - segs[:, :2]
    l2 = (ab ** 2).sum(axis=1)
    t = np.clip(((p[0] - a[:, 0]) * ab[:, 0] + (p[1] - a[:, 1]) * ab[:, 1]) / np.where(l2 > 0, l2, 1), 0, 1)
    d = np.hypot(a[:, 0] + t * ab[:, 0] - p[0], a[:, 1] + t * ab[:, 1] - p[1])
    idx = np.nonzero(d <= r)[0]
    if len(idx) > limit:
        idx = idx[np.argsort(d[idx])[:limit]]
    return segs[idx]


def _intersections(segs: np.ndarray, reach: float = 0.0) -> list[tuple[float, float]]:
    """Giao điểm của từng cặp đoạn thẳng (bỏ cặp song song).

    reach: giao điểm được nằm ngoài đầu đoạn tối đa chừng này – để hai nét chấm gạch (trục) cắt nhau
    đúng vào khe giữa hai gạch vẫn có giao điểm.
    """
    n = len(segs)
    if n < 2:
        return []
    a, dv = segs[:, :2], segs[:, 2:] - segs[:, :2]
    i, j = np.triu_indices(n, 1)
    den = dv[i, 0] * dv[j, 1] - dv[i, 1] * dv[j, 0]
    li, lj = np.hypot(dv[i, 0], dv[i, 1]), np.hypot(dv[j, 0], dv[j, 1])
    ok = np.abs(den) > 1e-3 * li * lj
    den = np.where(ok, den, 1)
    w = a[j] - a[i]
    t = (w[:, 0] * dv[j, 1] - w[:, 1] * dv[j, 0]) / den
    u = (w[:, 0] * dv[i, 1] - w[:, 1] * dv[i, 0]) / den
    ei = reach / np.where(li > 0, li, 1) + 1e-6
    ej = reach / np.where(lj > 0, lj, 1) + 1e-6
    ok &= (t >= -ei) & (t <= 1 + ei) & (u >= -ej) & (u <= 1 + ej)
    q = a[i[ok]] + t[ok, None] * dv[i[ok]]
    return [(float(x), float(y)) for x, y in q]


def _length(pts) -> float:
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


def _area(pts) -> float:
    """Diện tích đa giác (công thức dây giày), đơn vị pt²."""
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))) / 2


def _angle(a, o, b) -> float:
    """Góc AOB (độ, 0–180)."""
    v1 = (a[0] - o[0], a[1] - o[1])
    v2 = (b[0] - o[0], b[1] - o[1])
    return abs(math.degrees(math.atan2(v1[0] * v2[1] - v1[1] * v2[0], v1[0] * v2[0] + v1[1] * v2[1])))


class PdfView:
    def __init__(self, root: tk.Tk, canvas: tk.Canvas, info: tk.StringVar, zoom_label: tk.StringVar,
                 user_scale, calibrate_on, fixed_scale=lambda path, pno: None, on_cursor=None,
                 ocr_on=lambda: True):
        """user_scale(): tỉ lệ chung người dùng nhập (0 = tự nhận); calibrate_on(): có hiệu chỉnh độ dài không;
        fixed_scale(path, pno): tỉ lệ đặt riêng cho trang (N, hiệu chỉnh | None) hoặc None;
        on_cursor(chuỗi): báo toạ độ con trỏ (giấy và thật) mỗi khi di chuột."""
        self.root, self.cv, self.info, self.zoom_label = root, canvas, info, zoom_label
        self.user_scale, self.calibrate_on, self.fixed_scale = user_scale, calibrate_on, fixed_scale
        self.on_cursor = on_cursor
        self.ocr_on = ocr_on
        self.scale_notes: dict[Path, str] = {}    # trang có tỉ lệ biết sẵn (vẽ lại từ JWW): nguồn của tỉ lệ
        self.events: queue.Queue = queue.Queue()
        self.active = False
        self.path: Path | None = None
        self.pno = 0
        self.pw = self.ph = 1.0          # kích thước trang (pt)
        self.z = 1.0                      # pixel trên 1 pt
        self.ox = self.oy = 0.0           # vị trí góc trang trên canvas
        self.img = None
        self.render_job = None
        self.token = 0
        self.snap_tree = self.center_tree = None
        self.snap_pts = self.center_pts = None
        self.segs = np.zeros((0, 4))      # các đoạn thẳng (x0, y0, x1, y1) để bắt giao điểm, trung điểm
        self.auto_scale = None            # (tỉ lệ, hiệu chỉnh, mô tả)
        self.view = None                  # (file, trang, bản kết quả, chồng hình) đang xem
        self.data = None
        self.overlay = False
        self.compare = None
        self.caption = ""
        self.measure_mode = False
        self.mode = "dist"                # "dist" khoảng cách | "area" diện tích, chu vi | "angle" góc
        self.measures: list[tuple] = []   # [(kiểu, [điểm…])] theo toạ độ trang
        self.trans = None                 # ((file, trang), [bản dịch…], ghi chú) – phủ lên chữ Nhật (nút 文A Dịch)
        self.marks = None                 # ((file, trang), [Rect…], Rect đang chọn | None) – chỗ tìm thấy (Ctrl+F)
        self.on_show = None               # gọi sau mỗi lần xem trang / đổi chế độ xem
        self._fonts: dict[tuple, tkfont.Font] = {}
        self.trans_family = "Segoe UI"
        self.pending: list = []           # các điểm đã bấm của phép đo đang làm
        self.drag = None
        cv = self.cv
        cv.bind("<MouseWheel>", self.on_wheel)
        cv.bind("<ButtonPress-1>", self.on_press)
        cv.bind("<B1-Motion>", self.on_drag)
        cv.bind("<ButtonRelease-1>", self.on_release)
        for b in ("2", "3"):              # chuột giữa/phải luôn kéo được, kể cả khi đang đo
            cv.bind(f"<ButtonPress-{b}>", lambda e: self.start_pan(e))
            cv.bind(f"<B{b}-Motion>", self.on_drag)
            cv.bind(f"<ButtonRelease-{b}>", self.on_release)
        cv.bind("<Motion>", self.on_motion)
        cv.bind("<Double-Button-1>", self.finish_area)
        cv.bind("<Configure>", self.on_resize, add="+")
        self.fitted = True                # đang "vừa trang" (chưa tự phóng/kéo): đổi cỡ khung thì canh lại
        root.bind("<Escape>", lambda e: self.cancel_measure())
        root.bind("<Return>", self.finish_area)
        root.bind("<BackSpace>", lambda e: self.undo_point() if e.widget is self.cv or e.widget is root else None)
        self.poll()

    # ------------------------------------------------------------------ nạp trang
    def show(self, path: Path, pno: int, data: bytes | None = None, overlay: bool = False, caption: str = "",
             compare: tuple | None = None):
        """Xem trang `pno` của PDF `path`.

        data: một trang PDF thay thế cùng khung trang (bản vẽ lại kết quả chuyển đổi);
        overlay: vẽ `data` (đỏ) chồng lên trang gốc (xám) để thấy chỗ khác nhau;
        compare: (file cũ, trang, (dời x, dời y)) – so trang này với bản cũ: đỏ = mới thêm, xanh = đã bỏ.
        Đổi qua lại giữa các chế độ của cùng một trang thì giữ nguyên mức phóng và các số đo.
        """
        self.active = True
        self.caption = caption
        self.compare = compare
        view = (path, pno, id(data) if data is not None else None, overlay, compare)
        if view == self.view and self.img is not None:
            self.redraw()
            if self.on_show:
                self.on_show()
            return
        same_page = self.view is not None and self.view[:2] == (path, pno)
        self.view = view
        self.path, self.pno, self.data, self.overlay = path, pno, data, overlay
        self.token += 1
        self.pending = []
        self.snap_tree = self.center_tree = None
        if not same_page:
            self.measures.clear()
            self.auto_scale = None
            with pymupdf.open(path) as d:
                r = d[pno].rect
            self.pw, self.ph = r.width, r.height
            self.fit()
        else:
            self.redraw()
        # các lựa chọn của giao diện (biến Tk) đọc ở luồng chính rồi mới chuyển sang luồng nền
        threading.Thread(target=self._load_meta, args=(path, pno, data, self.auto_scale is None, self.token,
                                                        self.fixed_scale(path, pno), self.ocr_on()),
                         daemon=True).start()
        if self.on_show:
            self.on_show()

    def _open(self):
        """Tài liệu và số trang đang hiển thị (trang gốc hoặc bản vẽ lại kết quả)."""
        if self.data is not None:
            return pymupdf.open(stream=self.data, filetype="pdf"), 0
        return pymupdf.open(self.path), self.pno

    def deactivate(self):
        self.active = False
        self.cv.delete("page", "meas", "rubber", "snap", "find")
        self.img = None

    def _page_scale(self, page, drawings, pno, fixed, use_ocr: bool, path) -> tuple[float, float, str]:
        from converter import page_scale
        if use_ocr and path not in self.scale_notes:     # trang vẽ lại từ JWW: chữ là chữ thật, tỉ lệ đã biết
            import ocr
            ocr.attach(page, drawings, path)
        info: dict = {}
        scale, calib = page_scale(page, drawings, 0, True, pno, [], fixed, info)
        if fixed:
            how = self.scale_notes.get(path) or ("đặt theo số đo" if fixed[1] else "đặt tay")
        else:
            how = "tự nhận" if info.get("how") == "auto" else "chưa rõ (1:1)"
        return scale, calib, how

    def refresh_scale(self):
        """Tính lại tỉ lệ sau khi người dùng đặt tỉ lệ riêng cho trang."""
        if self.path is None:
            return
        self.auto_scale = None
        path, pno, token, fixed = self.path, self.pno, self.token, self.fixed_scale(self.path, self.pno)
        use_ocr = self.ocr_on()

        def work():
            try:
                with pymupdf.open(path) as d:
                    page = d[pno]
                    self.events.put(("scale", token, self._page_scale(page, page.get_drawings(), pno, fixed,
                                                                      use_ocr, path)))
            except Exception as exc:
                self.events.put(("meta_err", token, str(exc)))
        threading.Thread(target=work, daemon=True).start()

    def last_measure_mm(self) -> float | None:
        """Độ dài trên giấy (mm) của số đo khoảng cách gần nhất."""
        for mode, pts in reversed(self.measures):
            if mode == "dist":
                return math.dist(pts[0], pts[-1]) * PT_TO_MM
        return None

    def _load_meta(self, path, pno, data, need_scale, token, fixed, use_ocr):
        """Điểm bắt (đầu mút đường, tâm đường tròn) của hình đang xem và tỉ lệ của trang gốc."""
        try:
            sc = None
            if need_scale:
                with pymupdf.open(path) as d:
                    sc = self._page_scale(d[pno], d[pno].get_drawings(), pno, fixed, use_ocr, path)
            with (pymupdf.open(stream=data, filetype="pdf") if data is not None else pymupdf.open(path)) as d:
                page = d[0 if data is not None else pno]
                drawings = page.get_drawings()
                m = page.rotation_matrix
                pts, centers, segs = [], [], []
                for dr in drawings:
                    if dr.get("type") == "f":        # vùng tô (thường là nét chữ vẽ thành hình): không bắt điểm
                        continue
                    for it in dr["items"]:
                        if it[0] == "l":
                            a, b = it[1] * m, it[2] * m
                            pts.extend((a, b))
                            segs.append((a.x, a.y, b.x, b.y))
                        elif it[0] == "re":
                            r = it[1]
                            q = [p * m for p in (r.tl, r.tr, r.br, r.bl)]
                            pts.extend(q)
                            segs.extend((a.x, a.y, b.x, b.y) for a, b in zip(q, q[1:] + q[:1]))
                    r = dr["rect"]
                    round_shape = any(it[0] == "c" for it in dr["items"]) or len(dr["items"]) > 20
                    if round_shape and r.width < 60 and abs(r.width - r.height) < 0.1 * r.width + 0.5:
                        centers.append((r.tl + r.br) / 2 * m)      # tâm đường tròn (vẽ bằng cung hoặc nhiều đoạn)
                arr = np.array([(p.x, p.y) for p in pts]) if pts else np.zeros((0, 2))
                carr = np.array([(p.x, p.y) for p in centers]) if centers else np.zeros((0, 2))
                sarr = np.array(segs, dtype=float) if segs else np.zeros((0, 4))
            self.events.put(("meta", token, (arr, carr, sarr), sc))
        except Exception as exc:
            self.events.put(("meta_err", token, str(exc)))

    # ------------------------------------------------------------------ khung nhìn
    def fit(self):
        w, h = max(self.cv.winfo_width(), 50), max(self.cv.winfo_height(), 50)
        self.z = min(w / self.pw, h / self.ph) * 0.97
        self.ox = (w - self.pw * self.z) / 2
        self.oy = (h - self.ph * self.z) / 2
        self.fitted = True
        self.redraw_overlay()
        self.schedule_render(0)

    def on_resize(self, e):
        if self.active and self.fitted:
            self.fit()

    def zoom_by(self, f: float, cx: float | None = None, cy: float | None = None):
        if not self.active:
            return
        self.fitted = False
        if cx is None:
            cx, cy = self.cv.winfo_width() / 2, self.cv.winfo_height() / 2
        nz = min(max(self.z * f, MIN_ZOOM), MAX_ZOOM)
        f = nz / self.z
        self.ox = cx - (cx - self.ox) * f          # giữ điểm dưới con trỏ đứng yên
        self.oy = cy - (cy - self.oy) * f
        self.z = nz
        self.redraw_overlay()
        self.schedule_render(120)

    def to_page(self, x, y):
        return ((x - self.ox) / self.z, (y - self.oy) / self.z)

    def to_canvas(self, px, py):
        return (self.ox + px * self.z, self.oy + py * self.z)

    def schedule_render(self, delay=150):
        if self.render_job:
            self.root.after_cancel(self.render_job)
        self.render_job = self.root.after(delay, self.render)
        self.zoom_label.set(f"{self.z / (96 / 72) * 100:.0f} %")

    def render(self):
        """Chỉ vẽ phần trang đang thấy, ở độ phân giải đúng mức phóng hiện tại."""
        self.render_job = None
        if not self.active or self.path is None:
            return
        w, h = self.cv.winfo_width(), self.cv.winfo_height()
        x0, y0 = self.to_page(0, 0)
        x1, y1 = self.to_page(w, h)
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(self.pw, x1), min(self.ph, y1)
        if x1 <= x0 or y1 <= y0:
            self.cv.delete("page")
            return
        key = (self.view, round(self.z, 6), round(x0, 3), round(y0, 3))
        self.render_key = key
        threading.Thread(target=self._render, args=(key, self.z, (x0, y0, x1, y1)), daemon=True).start()

    def _render(self, key, z, clip):
        try:
            mat, rect = pymupdf.Matrix(z, z), pymupdf.Rect(*clip)
            d, i = self._open()
            with d:
                pix = d[i].get_pixmap(matrix=mat, clip=rect, alpha=False)
            if self.overlay and self.data is not None:
                with pymupdf.open(self.path) as d:
                    under = d[self.pno].get_pixmap(matrix=mat, clip=rect, alpha=False)
                pix = _composite(under, pix)
            elif self.compare:
                old_path, old_pno, shift = self.compare
                with pymupdf.open(old_path) as d:
                    old = _render_shifted(d[old_pno], z, rect, shift, (pix.w, pix.h))
                pix = _diff_composite(_ink(pix), old)
            self.events.put(("tile", key, pix.tobytes("png"), clip))
        except Exception as exc:
            self.events.put(("tile_err", key, str(exc)))

    def redraw(self):
        self.schedule_render(0)
        self.redraw_overlay()

    # ------------------------------------------------------------------ chuột
    def on_wheel(self, e):
        self.zoom_by(1.25 if e.delta > 0 else 1 / 1.25, e.x, e.y)

    def start_pan(self, e):
        self.drag = (e.x, e.y, e.x, e.y)

    def on_press(self, e):
        if not self.active:
            return
        if self.measure_mode:
            self.click_measure(e)
        else:
            self.start_pan(e)

    def on_drag(self, e):
        if not self.drag:
            return
        sx, sy, lx, ly = self.drag
        dx, dy = e.x - lx, e.y - ly
        self.fitted = False
        self.ox += dx
        self.oy += dy
        self.cv.move("page", dx, dy)
        self.cv.move("meas", dx, dy)
        self.cv.move("trans", dx, dy)
        self.cv.move("find", dx, dy)
        self.drag = (sx, sy, e.x, e.y)

    def on_release(self, e):
        if self.drag:
            self.drag = None
            self.schedule_render(60)

    def on_motion(self, e):
        if not self.active:
            return
        self.cv.delete("snap")
        p, kind = self.snap(e.x, e.y)
        if self.on_cursor:
            px, py = p
            if 0 <= px <= self.pw and 0 <= py <= self.ph:
                s, calib, _ = self.scale_info()
                x, y = px * PT_TO_MM, (self.ph - py) * PT_TO_MM          # gốc ở góc trái dưới như CAD
                self.on_cursor(t("Giấy X {x}  Y {y} mm   ·   Thật X {rx}  Y {ry} mm", x=f"{x:.1f}", y=f"{y:.1f}",
                                 rx=f"{x * s * calib:,.0f}", ry=f"{y * s * calib:,.0f}"))
            else:
                self.on_cursor("")
        if self.measure_mode and kind:
            x, y = self.to_canvas(*p)
            opt = dict(outline="#00a0ff", width=2, tags="snap")
            if kind == "center":
                self.cv.create_oval(x - 6, y - 6, x + 6, y + 6, **opt)
            elif kind == "cross":
                self.cv.create_line(x - 6, y - 6, x + 6, y + 6, fill="#00a0ff", width=2, tags="snap")
                self.cv.create_line(x - 6, y + 6, x + 6, y - 6, fill="#00a0ff", width=2, tags="snap")
            elif kind == "mid":
                self.cv.create_polygon(x, y - 7, x - 6, y + 5, x + 6, y + 5, fill="", **opt)
            else:
                self.cv.create_rectangle(x - 5, y - 5, x + 5, y + 5, **opt)
            self.cv.create_text(x + 10, y + 10, text=t(SNAP_NAMES[kind]), anchor="nw", fill="#0070c0",
                                font=("Segoe UI", 8), tags="snap")
        if self.pending:
            self.cv.delete("rubber")
            pts = self.pending + [p]
            xy = [c for q in pts for c in self.to_canvas(*q)]
            self.cv.create_line(*xy, fill="#ff6600", width=2, dash=(6, 3), tags="rubber")
            if self.mode == "area" and len(pts) >= 3:
                self.cv.create_line(*xy[-2:], *xy[:2], fill="#ff6600", width=1, dash=(2, 4), tags="rubber")
            self.info.set(self.describe(self.mode, pts, live=True))
        elif self.measure_mode:
            self.info.set(t(MODE_HINT[self.mode]) + t(" Tự bắt tâm tròn, đầu mút, giao điểm, trung điểm trong {px}px. "
                                                    "Chuột phải/giữa để kéo. Esc huỷ.", px=SNAP_PX))

    def snap(self, x, y):
        """Bắt điểm trong bán kính SNAP_PX: tâm đường tròn > đầu mút hoặc giao điểm (cái gần hơn) > trung điểm.

        Trả về (điểm, kiểu): kiểu là "center" | "end" | "cross" | "mid", hoặc None khi không bắt được.
        """
        p = self.to_page(x, y)
        r = SNAP_PX / self.z
        if self.center_tree is not None:
            d, i = self.center_tree.query(p)
            if d <= r:
                return (float(self.center_pts[i][0]), float(self.center_pts[i][1])), "center"
        best = None
        if self.snap_tree is not None:
            d, i = self.snap_tree.query(p)
            if d <= r:
                best = (d - 1.5 / self.z, (float(self.snap_pts[i][0]), float(self.snap_pts[i][1])), "end")
        near = _near_segments(self.segs, p, r)
        for q in _intersections(near, r):
            d = math.dist(p, q)
            if d <= r and (best is None or d < best[0]):        # đầu mút được ưu tiên 1,5 px
                best = (d, q, "cross")
        if best:
            return best[1], best[2]
        if len(near):
            mids = (near[:, :2] + near[:, 2:]) / 2
            d = np.hypot(mids[:, 0] - p[0], mids[:, 1] - p[1])
            i = int(d.argmin())
            if d[i] <= r:
                return (float(mids[i][0]), float(mids[i][1])), "mid"
        return p, None

    # ------------------------------------------------------------------ đo
    def set_measure(self, on: bool, mode: str | None = None):
        self.measure_mode = on
        if mode:
            self.mode = mode
        self.cv.configure(cursor="crosshair" if on else "fleur")
        self.cancel_measure()
        if on:
            self.info.set(t(MODE_HINT[self.mode]))

    def cancel_measure(self):
        self.pending = []
        self.cv.delete("rubber")

    def undo_point(self):
        if self.pending:
            self.pending.pop()
            self.cv.delete("rubber")

    def finish_area(self, e=None):
        """Kết thúc đo diện tích (nhấp đúp hoặc Enter)."""
        if self.mode != "area":
            return
        pts = [q for i, q in enumerate(self.pending)
               if i == 0 or math.dist(q, self.pending[i - 1]) * self.z > 1]     # bỏ điểm lặp do nhấp đúp
        if len(pts) >= 3:
            self.pending = pts
            self.finish()

    def clear_measures(self):
        self.measures.clear()
        self.cancel_measure()
        self.redraw_overlay()
        self.info.set("")

    def click_measure(self, e):
        p, _ = self.snap(e.x, e.y)
        if self.mode == "area" and len(self.pending) >= 3 and math.dist(p, self.pending[0]) * self.z <= SNAP_PX:
            self.finish()                     # bấm lại điểm đầu: khép vùng
            return
        self.pending.append(p)
        if len(self.pending) == {"dist": 2, "angle": 3}.get(self.mode):
            self.finish()

    def finish(self):
        self.measures.append((self.mode, list(self.pending)))
        self.info.set(self.describe(self.mode, self.pending))
        self.pending = []
        self.cv.delete("rubber")
        self.redraw_overlay()

    def scale_info(self) -> tuple[float, float, str]:
        """Tỉ lệ dùng để đo: tỉ lệ đặt riêng cho trang > tỉ lệ chung nhập tay > tự nhận."""
        if not self.auto_scale:
            return 1.0, 1.0, "đang tính…"
        s, calib, how = self.auto_scale
        if how in ("đặt theo số đo", "theo file JWW"):
            return s, calib, how
        u = self.user_scale()
        if u and u > 0 and how != "đặt tay":
            s, how = u, "nhập tay"
        return s, (calib if self.calibrate_on() else 1.0), how

    def describe(self, mode: str, pts: list, live=False) -> str:
        s, calib, how = self.scale_info()
        f = s * calib                                   # mm thật trên 1 mm giấy
        mark = "…" if live else "✔"
        cal = f" ×{calib:.4f}" if calib != 1.0 else ""
        scale = f"1/{s:g}{cal}, {t(how)}"
        if mode == "angle":
            if len(pts) < 3:
                return t("{mark} Góc: bấm đỉnh góc rồi điểm trên cạnh thứ hai.", mark=mark)
            a = _angle(*pts[:3])
            return t("{mark} Góc: {a}°   (bù {b}°)", mark=mark, a=f"{a:.2f}", b=f"{180 - a:.2f}")
        if mode == "area":
            closed = len(pts) >= 3
            per = _length(pts + pts[:1] if closed else pts) * PT_TO_MM * f
            area = _area(pts) * (PT_TO_MM * f) ** 2 / 1e6 if closed else 0.0
            return (t("{mark} Diện tích: {a} m²   |   Chu vi: {p} mm   |   {n} điểm   |   {scale}", mark=mark,
                      a=f"{area:,.3f}", p=f"{per:,.0f}", n=len(pts), scale=scale)
                    + (t("   (nhấp đúp / Enter để kết thúc)") if live else ""))
        a, b = pts[0], pts[-1]
        dx, dy = (b[0] - a[0]) * PT_TO_MM, (b[1] - a[1]) * PT_TO_MM
        paper = math.hypot(dx, dy)
        ang = math.degrees(math.atan2(-dy, dx))
        return t("{mark} Giấy: {paper} mm   |   Thật ({scale}): {real} mm   |   ΔX {dx}  ΔY {dy}  góc {ang}°",
                 mark=mark, paper=f"{paper:.2f}", scale=scale, real=f"{paper * f:,.0f}", dx=f"{abs(dx) * f:,.0f}",
                 dy=f"{abs(dy) * f:,.0f}", ang=f"{ang:.1f}")

    def label(self, mode: str, pts: list) -> str:
        s, calib, _ = self.scale_info()
        f = PT_TO_MM * s * calib
        if mode == "angle":
            return f"{_angle(*pts[:3]):.1f}°"
        if mode == "area":
            return f"{_area(pts) * f * f / 1e6:,.2f} m²"
        return f"{math.dist(pts[0], pts[-1]) * f:,.0f}"

    # ------------------------------------------------------------------ bản dịch phủ lên chữ
    def set_translations(self, key, items, note: str = "", family: str = "Segoe UI"):
        """Hiện bản dịch của trang `key` = (file, trang): mỗi mục {x0, y0, x1, y1 (toạ độ trang đã xoay), angle,
        src, dst}; None = tắt. family: font có chữ của ngôn ngữ đích (Myanmar Text, Leelawadee UI…)."""
        self.trans = (key, items, note) if key is not None else None
        self.trans_family = family
        self.draw_translations()
        self.idle_info()

    def _font(self, px: float) -> tkfont.Font:
        k = (self.trans_family, max(int(round(px)), 1))
        if k not in self._fonts:
            self._fonts[k] = tkfont.Font(family=k[0], size=-k[1])
        return self._fonts[k]

    def draw_translations(self):
        """Ô vàng phủ lên mỗi dòng chữ Nhật, ghi bản dịch vừa trong ô (như Google Ống kính); trang tài liệu: ô màu nền
        giấy che cả đoạn văn, bản dịch ngắt dòng trong khung đoạn. Rê chuột xem chữ gốc."""
        cv = self.cv
        cv.delete("trans")
        if not self.trans or self.trans[0] != (self.path, self.pno) or not self.active:
            return
        for k, it in enumerate(self.trans[1]):
            x0, y0 = self.to_canvas(it["x0"], it["y0"])
            x1, y1 = self.to_canvas(it["x1"], it["y1"])
            tag = f"tr{k}"
            if it.get("fs"):                 # đoạn văn: cỡ chữ (pt) đã tính cho vừa khung
                px = it["fs"] * (x1 - x0) / max(it["x1"] - it["x0"], 1e-6)
                if px < 5:
                    continue
                bg = "#%02x%02x%02x" % tuple(round(c * 255) for c in it["bg"])
                cv.create_rectangle(x0, y0, x1, y1, fill=bg, outline="", tags=("trans", tag))
                cv.create_text(x0, y0, text=it["dst"], anchor="nw", width=x1 - x0, font=self._font(px),
                               fill="#111111", tags=("trans", tag))
                cv.tag_bind(tag, "<Enter>", lambda e, it=it: self.info.set(f"{it['src'][:80]}   →   "
                                                                            f"{it['dst'][:120]}"))
                cv.tag_bind(tag, "<Leave>", lambda e: self.idle_info())
                continue
            horizontal = abs(math.sin(math.radians(it["angle"]))) < 0.5
            along, across = (x1 - x0, y1 - y0) if horizontal else (y1 - y0, x1 - x0)
            px = across * 0.78
            if px < 6:                       # thu nhỏ quá: chữ không đọc được, để nguyên bản vẽ
                continue
            f = self._font(px)
            w = f.measure(it["dst"])
            if w > along * 1.02:             # bản dịch dài hơn chữ gốc: thu nhỏ chữ, tối đa còn 55 %
                px = max(px * along / w, px * 0.55)
                f = self._font(px)
                w = f.measure(it["dst"])
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            half = max(w, along) / 2 + 2
            box = (cx - half, y0, cx + half, y1) if horizontal else (x0, cy - half, x1, cy + half)
            cv.create_rectangle(*box, fill="#fff4b8", outline="#d9a400", tags=("trans", tag))
            cv.create_text(cx, cy, text=it["dst"], angle=it["angle"], font=f, fill="#0b3d91", tags=("trans", tag))
            cv.tag_bind(tag, "<Enter>", lambda e, it=it: self.info.set(f"{it['src']}   →   {it['dst']}"))
            cv.tag_bind(tag, "<Leave>", lambda e: self.idle_info())
        cv.tag_raise("meas")

    # ------------------------------------------------------------------ chỗ tìm thấy (Tìm chữ, Ctrl+F)
    def set_marks(self, key, rects, current=None):
        """Tô sáng các chỗ tìm thấy trên trang `key` = (file, trang); rects theo toạ độ trang đang hiện (đã xoay);
        current: chỗ đang chọn (viền đỏ đậm). key None = tắt."""
        self.marks = (key, list(rects), current) if key is not None else None
        self.draw_marks()

    def draw_marks(self):
        cv = self.cv
        cv.delete("find")
        if not self.marks or self.marks[0] != (self.path, self.pno) or not self.active:
            return
        _, rects, cur = self.marks
        for r in rects:
            x0, y0 = self.to_canvas(r[0], r[1])
            x1, y1 = self.to_canvas(r[2], r[3])
            pad = 3
            on = cur is not None and tuple(r) == tuple(cur)
            cv.create_rectangle(x0 - pad, y0 - pad, x1 + pad, y1 + pad, fill="#ffd400", stipple="gray25",
                                outline="#e00000" if on else "#ff8c00", width=3 if on else 2, tags="find")
        cv.tag_raise("trans")
        cv.tag_raise("meas")

    def focus_rect(self, r):
        """Phóng và dời cho chỗ r (toạ độ trang) nằm giữa khung xem, chữ đủ lớn để đọc (cao ≥ ~22 px)."""
        if not self.active:
            return
        w, h = max(self.cv.winfo_width(), 50), max(self.cv.winfo_height(), 50)
        rw, rh = max(r[2] - r[0], 1.0), max(r[3] - r[1], 1.0)
        z = self.z
        if min(rw, rh) * z < 22:
            z = 22 / min(rw, rh)
        z = min(z, 0.8 * w / rw, 0.8 * h / rh, MAX_ZOOM)
        z = max(z, MIN_ZOOM)
        self.z = z
        cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
        self.ox, self.oy = w / 2 - cx * z, h / 2 - cy * z
        self.fitted = False
        self.redraw_overlay()
        self.schedule_render(0)

    def redraw_overlay(self):
        self.draw_marks()
        self.draw_translations()
        self.cv.delete("meas")
        for mode, pts in self.measures:
            xy = [self.to_canvas(*q) for q in pts]
            flat = [c for q in xy for c in q]
            if mode == "area":
                self.cv.create_polygon(*flat, fill="#ff3300", stipple="gray12", outline="#ff3300", width=2,
                                       tags="meas")
                mx, my = sum(q[0] for q in xy) / len(xy), sum(q[1] for q in xy) / len(xy)
            elif mode == "angle":
                self.cv.create_line(*flat, fill="#ff3300", width=2, tags="meas")
                mx, my = xy[1][0], xy[1][1] + 14
            else:
                self.cv.create_line(*flat, fill="#ff3300", width=2, arrow="both", tags="meas")
                mx, my = (xy[0][0] + xy[1][0]) / 2, (xy[0][1] + xy[1][1]) / 2 - 10
            t = self.cv.create_text(mx, my, text=self.label(mode, pts), fill="#ff3300",
                                    font=("Segoe UI", 10, "bold"), tags="meas")
            bb = self.cv.bbox(t)
            r = self.cv.create_rectangle(bb[0] - 3, bb[1] - 1, bb[2] + 3, bb[3] + 1, fill="white",
                                         outline="#ff3300", tags="meas")
            self.cv.tag_lower(r, t)

    def export_measures(self, path: str):
        """Ghi các số đo ra file CSV (mở được bằng Excel)."""
        import csv
        s, calib, how = self.scale_info()
        f = PT_TO_MM * s * calib
        names = {"dist": t("Khoảng cách"), "area": t("Diện tích"), "angle": t("Góc")}
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow([t(h) for h in ("File", "Trang", "Tỉ lệ", "Loại", "Giá trị", "Đơn vị", "Chu vi (mm)",
                                        "Toạ độ điểm (mm giấy)")])
            for mode, pts in self.measures:
                if mode == "angle":
                    val, unit, per = f"{_angle(*pts[:3]):.2f}", "°", ""
                elif mode == "area":
                    val, unit, per = f"{_area(pts) * f * f / 1e6:.4f}", "m²", f"{_length(pts + pts[:1]) * f:.1f}"
                else:
                    val, unit, per = f"{math.dist(pts[0], pts[-1]) * f:.1f}", "mm", ""
                coords = " ; ".join(f"{x * PT_TO_MM:.2f},{y * PT_TO_MM:.2f}" for x, y in pts)
                w.writerow([self.path.name if self.path else "", self.pno + 1, f"1/{s:g} ×{calib:.4f} ({t(how)})",
                            names[mode], val, unit, per, coords])

    def idle_info(self):
        """Dòng thông tin khi không đo: chế độ xem + tỉ lệ của trang."""
        if self.measure_mode or self.pending or self.measures:
            return
        s, calib, how = self.scale_info()
        scale = t("tỉ lệ: đang tính…") if how == "đang tính…" else \
            t("tỉ lệ 1/{s}", s=f"{s:g}") + (f" ×{calib:.4f}" if calib != 1.0 else "") + f" ({t(how)})"
        note = self.trans[2] if self.trans and self.trans[0] == (self.path, self.pno) else ""
        self.info.set(note or t("{caption} – {scale}. Lăn chuột để phóng, kéo để di chuyển, bấm 📏 để đo.",
                                caption=self.caption or t("Trang PDF"), scale=scale))

    def close(self):
        """Ngừng vòng xử lý sự kiện (khi dựng lại giao diện, khung xem cũ bị bỏ)."""
        self.closed = True
        self.active = False

    # ------------------------------------------------------------------ sự kiện từ luồng nền
    def poll(self):
        if getattr(self, "closed", False):
            return
        try:
            while True:
                ev = self.events.get_nowait()
                if ev[0] == "tile" and self.active and ev[1] == getattr(self, "render_key", None):
                    _, key, png, (x0, y0, x1, y1) = ev
                    self.img = tk.PhotoImage(data=base64.b64encode(png))
                    self.cv.delete("page")
                    x, y = self.to_canvas(x0, y0)
                    self.cv.create_image(x, y, image=self.img, anchor="nw", tags="page")
                    self.cv.tag_raise("find")
                    self.cv.tag_raise("trans")
                    self.cv.tag_raise("meas")
                    self.idle_info()
                elif ev[0] == "meta" and ev[1] == self.token:
                    _, _, (arr, carr, sarr), sc = ev
                    self.snap_pts, self.center_pts, self.segs = arr, carr, sarr
                    self.snap_tree = _Nearest(arr) if len(arr) else None
                    self.center_tree = _Nearest(carr) if len(carr) else None
                    if sc is not None:
                        self.auto_scale = sc
                    self.redraw_overlay()
                    self.idle_info()
                elif ev[0] == "scale" and ev[1] == self.token:
                    self.auto_scale = ev[2]
                    self.redraw_overlay()
                    s, calib, how = self.scale_info()
                    cal = f" ×{calib:.4f}" if calib != 1.0 else ""
                    self.info.set(t("Tỉ lệ trang: 1/{s}{cal} ({how}).", s=f"{s:g}", cal=cal, how=t(how)))
                elif ev[0] in ("tile_err", "meta_err"):
                    self.info.set(t("Lỗi: ") + ev[2])
        except queue.Empty:
            pass
        self.root.after(60, self.poll)
