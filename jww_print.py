"""In file JWW ra PDF hàng loạt, tự khớp bản vẽ vào trang.

Tự nhận khung bản vẽ (図枠) trong file: mỗi khung là một trang PDF, khung vào giữa trang, đúng khổ giấy và đúng tỉ
lệ như in từ Jw_cad (khổ A1 in ra A1 là 100 %, in ra A3 là 50 %… – nét giữ độ dày như Jw_cad in thu nhỏ). File không
có khung thì in vùng tờ giấy của file (như Jw_cad), hình tràn khổ giấy thì thu cả bản vẽ vào một trang.
Ra mỗi file JWW một PDF, mỗi bản vẽ (khung) một PDF, hoặc gộp tất cả thành một PDF có mục lục (bookmark).
"""
from __future__ import annotations

import bisect
import threading
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pymupdf

import jww_view
from jwf import BUILTIN_KEY, PrintSetup, builtin, read_jwf
from jww_view import PT

AREAS = ("auto", "frame", "paper", "all")        # vùng in: tự chọn / khung bản vẽ / tờ giấy của file / cả bản vẽ
MODES = ("file", "sheet", "merge")               # mỗi file JWW một PDF / mỗi bản vẽ một PDF / gộp thành một PDF
KIND_TEXT = {"frame": "khung bản vẽ", "paper": "tờ giấy của file", "all": "cả bản vẽ"}
OUT_PAPERS = {"A0": (1189, 841), "A1": (841, 594), "A2": (594, 420), "A3": (420, 297), "A4": (297, 210)}
_STD = sorted({(w, h) for _, w, h in jww_view.PAPERS.values() if w <= 4756}, key=lambda s: s[0] * s[1])
TOL = 0.5                                        # mm giấy: hai nét coi là thẳng hàng / chạm nhau
FIT_MARGIN = 5.0                                 # mm lề trang khi phóng vừa khít
CLIP_PAD = 1.0                                   # mm nới vùng in quanh khung để nét khung không bị cắt nửa
MIN_COVER = 0.6                                  # khung phải chứa ít nhất chừng này phần hình mới tin là khung bản vẽ
BATCH_PAGES = 40                                 # in từng file / từng bản vẽ: vẽ nhiều file vào một tài liệu tạm (font
#                                                  chỉ nhúng một lần – nhúng font cho mỗi PDF tốn ~0,1 giây), rồi tách ra


# ---------------------------------------------------------------- nhận khung bản vẽ
def _long_segments(scene, min_len: float) -> tuple[list, list]:
    """Các đoạn nằm ngang / thẳng đứng dài ≥ min_len (nối các đoạn thẳng hàng liền nhau): (y, x0, x1), (x, y0, y1)."""
    hs, vs = defaultdict(list), defaultdict(list)
    for lines in scene.paths.values():
        for ln in lines:
            if len(ln) != 2:
                continue
            (x1, y1), (x2, y2) = ln
            if abs(y1 - y2) < 1e-3 and abs(x2 - x1) > 1:
                hs[round(y1 / TOL)].append((min(x1, x2), max(x1, x2), y1))
            elif abs(x1 - x2) < 1e-3 and abs(y2 - y1) > 1:
                vs[round(x1 / TOL)].append((min(y1, y2), max(y1, y2), x1))

    def merged(groups):
        out = []
        for lst in groups.values():
            lst.sort()
            a, b, c = lst[0]
            for a2, b2, c2 in lst[1:]:
                if a2 <= b + TOL:
                    b = max(b, b2)
                else:
                    if b - a >= min_len:
                        out.append((c, a, b))
                    a, b, c = a2, b2, c2
            if b - a >= min_len:
                out.append((c, a, b))
        return sorted(out)

    return merged(hs), merged(vs)


def _fits_paper(w: float, h: float, pw: float, ph: float) -> bool:
    return (w <= pw * 1.02 + 1 and h <= ph * 1.02 + 1) or (w <= ph * 1.02 + 1 and h <= pw * 1.02 + 1)


def find_frames(scene, pw: float, ph: float) -> list[tuple]:
    """Các khung bản vẽ (x0, y0, x1, y1 mm giấy): hình chữ nhật kẻ bằng 4 nét, cỡ từ 30 % tới vừa khổ giấy của file,
    không nằm trong khung khác. Thứ tự đọc: hàng trên xuống, trong hàng trái sang phải."""
    lo = 0.25 * min(pw, ph)
    H, V = _long_segments(scene, lo)
    if len(H) < 2 or len(V) < 2:
        return []
    vx = [v[0] for v in V]
    min_area = 0.3 * pw * ph
    hi = max(pw, ph) * 1.02 + 1
    found = set()
    for i, (ya, ax0, ax1) in enumerate(H):
        for yb, bx0, bx1 in H[i + 1:]:
            if yb - ya > hi:
                break
            if yb - ya < lo:
                continue
            ox0, ox1 = max(ax0, bx0), min(ax1, bx1)
            if ox1 - ox0 < lo:
                continue
            xs = []                                     # nét đứng nối từ nét ngang dưới tới nét ngang trên
            for j in range(bisect.bisect_left(vx, ox0 - TOL), bisect.bisect_right(vx, ox1 + TOL)):
                x, y0, y1 = V[j]
                if y0 <= ya + TOL and y1 >= yb - TOL and (not xs or x - xs[-1] > TOL):
                    xs.append(x)
            for p, x0 in enumerate(xs):
                for x1 in xs[p + 1:]:
                    w, h = x1 - x0, yb - ya
                    if w * h >= min_area and _fits_paper(w, h, pw, ph):
                        found.add((round(x0, 3), round(ya, 3), round(x1, 3), round(yb, 3)))
    if not found:
        return []
    seg = _two_point(scene)
    rects = []
    for r in found:                                  # khung bản vẽ thật: hầu như không nét nào cắt ngang mép khung
        cross, inside = _crossings(seg, r)
        if cross <= max(4, 0.01 * inside):
            rects.append((r, cross))
    # bỏ khung nằm trong khung khác. Khung kẻ bằng 2–3 nét song song sát nhau (cách 0,1–0,2 mm) cho ra mấy hình gần
    # trùng nhau, "chứa lẫn nhau" trong dung sai: chỉ hình lớn hơn mới loại hình nhỏ, kẻo chúng loại hết nhau
    def area(q):
        return (q[2] - q[0]) * (q[3] - q[1])

    outer = [(r, c) for r, c in rects if not any(o != r and o[0] <= r[0] + TOL and o[1] <= r[1] + TOL
                                                 and o[2] >= r[2] - TOL and o[3] >= r[3] - TOL
                                                 and (area(o), o) > (area(r), r) for o, _ in rects)]
    keep: list = []                                  # khung chồng lên nhau: giữ khung ít nét cắt mép, lớn hơn
    for r, _ in sorted(outer, key=lambda rc: (rc[1], -(rc[0][2] - rc[0][0]) * (rc[0][3] - rc[0][1]))):
        if all(_overlap(r, k) <= 0.05 for k in keep):
            keep.append(r)
    return _reading_order(keep)


def _two_point(scene) -> np.ndarray:
    """Mọi nét thẳng 2 điểm: mảng N × 4 (xa, ya, xb, yb)."""
    v = [(a[0], a[1], b[0], b[1]) for lines in scene.paths.values() for a, b in (ln for ln in lines if len(ln) == 2)]
    return np.array(v, float).reshape(-1, 4)


def _crossings(seg: np.ndarray, r) -> tuple[int, int]:
    """(số nét cắt ngang mép hình chữ nhật r – một đầu trong, một đầu ngoài, hoặc nét ngang / đứng xuyên qua,
    số nét nằm trong r)."""
    x0, y0, x1, y1 = r
    t = TOL
    ax, ay, bx, by = seg[:, 0], seg[:, 1], seg[:, 2], seg[:, 3]

    def inner(x, y):
        return (x > x0 + t) & (x < x1 - t) & (y > y0 + t) & (y < y1 - t)

    def outer(x, y):
        return (x < x0 - t) | (x > x1 + t) | (y < y0 - t) | (y > y1 + t)

    ia, ib = inner(ax, ay), inner(bx, by)
    ends = (ia & outer(bx, by)) | (ib & outer(ax, ay))
    through_h = (np.abs(ay - by) < 1e-3) & (ay > y0 + t) & (ay < y1 - t) & (np.minimum(ax, bx) < x0 - t) \
        & (np.maximum(ax, bx) > x1 + t)
    through_v = (np.abs(ax - bx) < 1e-3) & (ax > x0 + t) & (ax < x1 - t) & (np.minimum(ay, by) < y0 - t) \
        & (np.maximum(ay, by) > y1 + t)
    return int((ends | through_h | through_v).sum()), int((ia & ib).sum())


def _overlap(a, b) -> float:
    """Phần chồng lên nhau / diện tích hình nhỏ hơn."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h / min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))


def _reading_order(rects: list) -> list:
    """Hàng trên xuống (y lớn trước – toạ độ giấy y lên trên), trong hàng trái sang phải."""
    rows: list[list] = []
    for r in sorted(rects, key=lambda r: -(r[1] + r[3])):
        cy = (r[1] + r[3]) / 2
        for row in rows:
            ref = row[0]
            if abs(cy - (ref[1] + ref[3]) / 2) < (ref[3] - ref[1]) / 2:
                row.append(r)
                break
        else:
            rows.append([r])
    return [r for row in rows for r in sorted(row, key=lambda r: r[0])]


def _anchor_points(scene) -> np.ndarray:
    """Một điểm cho mỗi hình (đầu nét, tâm tròn, gốc chữ…) – để đếm hình nằm trong / ngoài khung."""
    pts = [line[0] for lines in scene.paths.values() for line in lines]
    pts += [c for cs in scene.circles.values() for c, _ in cs]
    pts += [txt[1] for txt in scene.texts]
    pts += [fs[1][0] for fs in scene.fills]
    pts += [d for ds in scene.dots.values() for d in ds]
    pts += [corners[0] for _, corners in scene.images]
    return np.array(pts, float).reshape(-1, 2)


def _inside_any(pts: np.ndarray, rects: list, pad: float = 0.0) -> np.ndarray:
    m = np.zeros(len(pts), bool)
    for x0, y0, x1, y1 in rects:
        m |= (pts[:, 0] >= x0 - pad) & (pts[:, 0] <= x1 + pad) & (pts[:, 1] >= y0 - pad) & (pts[:, 1] <= y1 + pad)
    return m


def _extents(pts: np.ndarray) -> tuple:
    if len(pts) > 500:                               # bỏ vài điểm lạc quá xa
        lo, hi = np.percentile(pts, 0.2, axis=0), np.percentile(pts, 99.8, axis=0)
    else:
        lo, hi = pts.min(axis=0), pts.max(axis=0)
    w, h = max(hi[0] - lo[0], 1.0), max(hi[1] - lo[1], 1.0)
    m = 0.02 * max(w, h)
    return lo[0] - m, lo[1] - m, hi[0] + m, hi[1] + m


def plan(scene, info: dict, area: str = "auto") -> dict:
    """Các vùng in của một file: {"kind": frame|paper|all, "sheets": [(x0, y0, x1, y1)…], "outside": số hình nằm
    ngoài mọi vùng in (không in)}."""
    pw, ph = info["paper_mm"]
    pts = _anchor_points(scene)
    paper = (-pw / 2, -ph / 2, pw / 2, ph / 2)
    if not len(pts):
        return {"kind": "paper", "sheets": [paper], "outside": 0}
    if area in ("auto", "frame"):
        frames = find_frames(scene, pw, ph)
        if area == "auto" and len(frames) == 1:     # một khung trong tờ giấy: in cả tờ giấy như Jw_cad (khung tên,
            f = frames[0]                            # ghi chú sát mép khung không bị cắt)
            m = 0.02 * max(pw, ph)
            if f[0] >= paper[0] - m and f[1] >= paper[1] - m and f[2] <= paper[2] + m and f[3] <= paper[3] + m:
                region = (min(f[0], paper[0]), min(f[1], paper[1]), max(f[2], paper[2]), max(f[3], paper[3]))
                return {"kind": "paper", "sheets": [region], "outside": int((~_inside_any(pts, [region])).sum())}
        if frames:
            inside = _inside_any(pts, frames, CLIP_PAD)
            if area == "frame" or inside.mean() >= MIN_COVER:
                return {"kind": "frame", "sheets": frames, "outside": int((~inside).sum())}
        if area == "frame":                          # không có khung: như tự chọn
            area = "auto"
    if area in ("auto", "paper"):
        inside = _inside_any(pts, [paper], 0.01 * max(pw, ph))
        if area == "paper" or inside.mean() >= 0.995:
            return {"kind": "paper", "sheets": [paper], "outside": int((~_inside_any(pts, [paper])).sum())}
    return {"kind": "all", "sheets": [_extents(pts)], "outside": 0}


# ---------------------------------------------------------------- khổ giấy, tỉ lệ
def _oriented(w: float, h: float, landscape: bool) -> tuple[float, float]:
    return (max(w, h), min(w, h)) if landscape else (min(w, h), max(w, h))


def source_paper(w: float, h: float, pw: float, ph: float) -> tuple[float, float]:
    """Khổ giấy (theo chiều vùng in) mà vùng w×h mm được vẽ cho: khổ của file nếu vừa, không thì khổ A lớn hơn nhỏ
    nhất chứa được (hình tràn khổ giấy)."""
    land = w >= h
    for W, H in [(pw, ph)] + [s for s in _STD if s[0] * s[1] > pw * ph * 1.001]:
        W, H = _oriented(W, H, land)
        if w <= W * 1.02 + 1 and h <= H * 1.02 + 1:
            return W, H
    return w, h


def layout(region, info: dict, paper: str = "file", fit: bool = False) -> tuple[float, float, float]:
    """(rộng, cao trang mm, hệ số thu phóng) để in vùng region. Khổ chuẩn: tỉ lệ khổ giấy (A1 → A3 = 50 %);
    fit: phóng vừa khít trang (chừa lề FIT_MARGIN)."""
    x0, y0, x1, y1 = region
    w, h = x1 - x0, y1 - y0
    pw, ph = info["paper_mm"]
    land = w >= h
    sw, sh = source_paper(w, h, pw, ph)
    tw, th = _oriented(*(OUT_PAPERS.get(paper) or (pw, ph)), land)
    if fit:
        s = min((tw - 2 * FIT_MARGIN) / w, (th - 2 * FIT_MARGIN) / h)
    else:
        s = min(tw / sw, th / sh)
        if w * s > tw + 0.5 or h * s > th + 0.5:     # vùng in lớn hơn cả khổ chuẩn: thu cho vừa
            s = min(tw / w, th / h)
    return tw, th, s


# ---------------------------------------------------------------- vẽ trang
_scratch: dict = {}
_scratch_lock = threading.Lock()


def _title_of(page: pymupdf.Page) -> str:
    try:
        import refine
        return " ".join(x for x in refine.drawing_title(page) if x).strip()
    except Exception:
        return ""


def _sheet_title(page: pymupdf.Page, s: float, scene, region) -> str:
    """Số / tên bản vẽ đọc từ khung tên. Khung tên đọc ở cỡ thật (1:1) cho kết quả không đổi theo khổ in: in thu
    nhỏ thì vẽ riêng phần chữ của vùng lên một trang nháp dùng chung (font chỉ nhúng một lần)."""
    if abs(s - 1) < 1e-6:
        return _title_of(page)
    x0, y0, x1, y1 = region
    texts = SimpleNamespace(fills=[], images=[], paths={}, circles={}, dots={}, texts=scene.texts)
    with _scratch_lock:
        doc = _scratch.get("doc")
        if doc is None or doc.page_count >= 100:
            if doc is not None:
                doc.close()
            doc = _scratch["doc"] = pymupdf.open()
        tmp = doc.new_page(width=(x1 - x0) * PT, height=(y1 - y0) * PT)
        jww_view.draw(tmp, texts, region, (0, 0), PT, cull=True)
        return _title_of(tmp)


def setup_of(jwf) -> PrintSetup | None:
    """Thiết lập in từ file môi trường Jw_cad: đường dẫn JWF, "builtin" (CHECK(白赤4）.JWF tích hợp sẵn), PrintSetup
    có sẵn, hoặc None (theo từng file JWW)."""
    if jwf is None or jwf == "" or isinstance(jwf, PrintSetup):
        return jwf or None
    if str(jwf).lower() == BUILTIN_KEY:
        return builtin()
    return read_jwf(jwf)


def render_file(path: Path, doc: pymupdf.Document, *, area: str = "auto", paper: str = "file", fit: bool = False,
                mono: bool = True, jwf=None) -> dict:
    """Vẽ các bản vẽ của một file JWW thành các trang cuối doc. jwf: thiết lập in của Jw_cad (file JWF / PrintSetup)
    thay bảng bút in lưu trong file. Trả về {"kind", "sheets": [(trang, tên bản vẽ, khổ, phần trăm)…], "outside",
    "info"}."""
    scene, info = jww_view.build(path, printing=True, setup=setup_of(jwf))
    p = plan(scene, info, area)
    out = []
    for region in p["sheets"]:
        pad = CLIP_PAD if p["kind"] == "frame" else 0.0
        x0, y0, x1, y1 = region[0] - pad, region[1] - pad, region[2] + pad, region[3] + pad
        tw, th, s = layout(region, info, paper, fit)
        k = PT * s
        page = doc.new_page(width=tw * PT, height=th * PT)
        at = ((tw * PT - (x1 - x0) * k) / 2, (th * PT - (y1 - y0) * k) / 2)
        jww_view.draw(page, scene, (x0, y0, x1, y1), at, k, mono=mono, cull=True)
        jww_view.clip_to(page, pymupdf.Rect(at[0], at[1], at[0] + (x1 - x0) * k, at[1] + (y1 - y0) * k))
        out.append((page.number, _sheet_title(page, s, scene, (x0, y0, x1, y1)), paper_name(tw, th), s))
    return {"kind": p["kind"], "sheets": out, "outside": p["outside"], "info": info}


def paper_name(w: float, h: float) -> str:
    for name, (W, H) in OUT_PAPERS.items():
        if abs(max(w, h) - W) < 1 and abs(min(w, h) - H) < 1:
            return name
    for name, W, H in jww_view.PAPERS.values():
        if abs(max(w, h) - W) < 1 and abs(min(w, h) - H) < 1:
            return name
    return f"{w:.0f}×{h:.0f}"


def _save(doc: pymupdf.Document, out: Path, title: str, toc: list):
    """Ghi doc ra out (qua file tạm – file đang mở ở chương trình khác thì file cũ còn nguyên) rồi đóng doc."""
    if toc:
        doc.set_toc(toc)
    doc.set_metadata({"title": title, "creator": "PDF to JWW"})
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".tmp~.pdf")
    try:
        doc.save(tmp, garbage=3, deflate=True)
    finally:
        doc.close()
    tmp.replace(out)


def _finish(doc: pymupdf.Document, out: Path, title: str, toc: list):
    if jww_view._font_file():
        doc.subset_fonts()
    _save(doc, out, title, toc)


def _bookmark(stem: str, i: int, n: int, title: str) -> str:
    return title or (stem if n == 1 else f"{stem} ({i + 1}/{n})")


def safe_name(s: str) -> str:
    try:
        import refine
        return refine.safe_name(s)
    except Exception:
        return "".join("_" if c in '\\/:*?"<>|' else c for c in s).strip()


def outputs(files: list[Path], out: Path, mode: str) -> list[Path]:
    """Các file PDF sẽ ghi (mode file / merge) – để hỏi ghi đè trước khi in. Mode sheet: tên tuỳ số bản vẽ, không
    biết trước."""
    if mode == "merge":
        return [out]
    if mode == "file":
        return [out / f"{Path(f).stem}.pdf" for f in files]
    return []


def print_jww(files, out, mode: str = "file", *, area: str = "auto", paper: str = "file", fit: bool = False,
              mono: bool = True, bookmarks: bool = True, jwf=None, progress=None,
              cancel: threading.Event | None = None) -> dict:
    """In các file JWW ra PDF. mode "file": mỗi file một PDF <tên>.pdf trong thư mục out; "sheet": mỗi bản vẽ một
    PDF <tên>_<số>_<tên bản vẽ>.pdf trong out; "merge": gộp tất cả thành file out. jwf: file môi trường Jw_cad
    (*.JWF) – màu, độ dày nét in, điểm thực theo JWF thay bảng bút in lưu trong từng file. Trả về {outs, files, pages,
    report: [(file, số bản vẽ, kiểu vùng in, số hình ngoài khung, [(tên, khổ, %)…])…], skipped, size, jwf}."""
    files = [Path(f) for f in files]
    out = Path(out)
    if mode not in MODES:
        raise ValueError(mode)
    setup = setup_of(jwf)
    opts = dict(area=area, paper=paper, fit=fit, mono=mono, jwf=setup)
    outs, report, skipped, pages = [], [], [], 0
    merged = pymupdf.open() if mode == "merge" else None
    toc: list = []
    work, pending = None, []                         # mode file / sheet: tài liệu tạm, các file đã vẽ vào đó chờ tách

    def split():
        """Tách các file đã vẽ trong tài liệu tạm ra từng PDF (bộ chữ con chung của cả mẻ)."""
        nonlocal work
        if work is None:
            return
        try:
            if pending and jww_view._font_file():
                work.subset_fonts()
            for f, sheets in pending:
                try:
                    if mode == "file":
                        a = sheets[0][0]
                        one = pymupdf.open()
                        one.insert_pdf(work, from_page=a, to_page=sheets[-1][0])
                        dest = out / f"{f.stem}.pdf"
                        _save(one, dest, f.stem, [[1, _bookmark(f.stem, i, len(sheets), t), pno - a + 1]
                                                  for i, (pno, t, _, _) in enumerate(sheets)]
                              if bookmarks and len(sheets) > 1 else [])
                        outs.append(dest)
                        continue
                    for i, (pno, t, _, _) in enumerate(sheets):
                        name = f.stem if len(sheets) == 1 else \
                            f"{f.stem}_{i + 1:02d}" + (f"_{safe_name(t)}" if t else "")
                        one = pymupdf.open()
                        one.insert_pdf(work, from_page=pno, to_page=pno)
                        dest = out / f"{name[:150]}.pdf"
                        _save(one, dest, t or name, [])
                        outs.append(dest)
                except Exception as exc:
                    skipped.append((f.name, str(exc) or type(exc).__name__))
        finally:
            work.close()
            work = None
            pending.clear()

    for n, f in enumerate(files):
        if cancel is not None and cancel.is_set():
            break
        if progress:
            progress(n / max(len(files), 1), f.name)
        if merged is not None:
            doc = merged
        else:
            if work is not None and work.page_count >= BATCH_PAGES:
                split()
            if work is None:
                work = pymupdf.open()
            doc = work
        first = doc.page_count
        try:
            r = render_file(f, doc, **opts)
        except Exception as exc:
            for pno in range(doc.page_count - 1, first - 1, -1):     # bỏ các trang dở của file lỗi
                doc.delete_page(pno)
            skipped.append((f.name, str(exc) or type(exc).__name__))
            continue
        sheets = r["sheets"]
        pages += len(sheets)
        report.append((f.name, len(sheets), r["kind"], r["outside"], [(t, pn, s) for _, t, pn, s in sheets]))
        if mode == "merge":
            if bookmarks and sheets:
                toc.append([1, f.stem, first + 1])
                if len(sheets) > 1:
                    toc += [[2, _bookmark(f.stem, i, len(sheets), t), pno + 1]
                            for i, (pno, t, _, _) in enumerate(sheets)]
        elif sheets:
            pending.append((f, sheets))
    if progress and work is not None:
        progress(min(len(report) + len(skipped), len(files)) / max(len(files), 1), "")
    split()
    if merged is not None:
        if merged.page_count:
            _finish(merged, out, out.stem, toc)
            outs.append(out)
        else:
            merged.close()
    if progress:
        progress(1.0, "")
    return {"outs": outs, "files": len(report), "pages": pages, "report": report, "skipped": skipped,
            "size": sum(p.stat().st_size for p in outs if p.exists()),
            "cancelled": bool(cancel is not None and cancel.is_set()), "jwf": setup.path if setup else None,
            "jwf_builtin": bool(setup and setup.builtin)}


# ---------------------------------------------------------------- xem trước (hộp thoại in)
def _pdf_bytes(doc: pymupdf.Document) -> bytes:
    if jww_view._font_file():
        doc.subset_fonts()
    try:
        return doc.tobytes(garbage=3, deflate=True)
    finally:
        doc.close()


def preview_overview(path, area: str = "auto", mono: bool = True, jwf=None) -> dict:
    """Trang xem trước cả bản vẽ – cỡ thật của tờ giấy (1 mm giấy = 1 mm trang), chữ, nét, màu như khi in – và các
    vùng in trên trang đó: {"pdf", "size": (rộng, cao) pt, "rects": [(x0, y0, x1, y1) pt…], "kind", "info",
    "outside", "sheets"}."""
    scene, info = jww_view.build(path, printing=True, setup=setup_of(jwf))
    p = plan(scene, info, area)
    pts = _anchor_points(scene)
    boxes = list(p["sheets"]) + ([_extents(pts)] if len(pts) else [])
    if not boxes:
        pw, ph = info["paper_mm"]
        boxes = [(-pw / 2, -ph / 2, pw / 2, ph / 2)]
    x0 = min(b[0] for b in boxes)
    y0 = min(b[1] for b in boxes)
    x1 = max(b[2] for b in boxes)
    y1 = max(b[3] for b in boxes)
    m = 0.01 * max(x1 - x0, y1 - y0, 1.0)
    x0, y0, x1, y1 = x0 - m, y0 - m, x1 + m, y1 + m
    doc = pymupdf.open()
    page = doc.new_page(width=(x1 - x0) * PT, height=(y1 - y0) * PT)
    size = (page.rect.width, page.rect.height)
    jww_view.draw(page, scene, (x0, y0, x1, y1), (0, 0), PT, mono=mono)
    rects = [((a - x0) * PT, (y1 - d) * PT, (c - x0) * PT, (y1 - b) * PT) for a, b, c, d in p["sheets"]]
    return {"pdf": _pdf_bytes(doc), "size": size, "rects": rects, "kind": p["kind"], "info": info,
            "outside": p["outside"], "sheets": p["sheets"]}


def preview_pages(path, area: str = "auto", paper: str = "file", fit: bool = False, mono: bool = True,
                  jwf=None) -> dict:
    """Các trang PDF đúng như sẽ in (khổ, tỉ lệ, màu): {"pdf", "sizes": [(rộng, cao) pt…], "sheets": [(trang, tên,
    khổ, phần trăm)…], "kind", "outside", "info"}."""
    doc = pymupdf.open()
    try:
        r = render_file(Path(path), doc, area=area, paper=paper, fit=fit, mono=mono, jwf=jwf)
    except Exception:
        doc.close()
        raise
    r["sizes"] = [(pg.rect.width, pg.rect.height) for pg in doc]
    r["pdf"] = _pdf_bytes(doc)
    return r


def summary(info: dict, sheets: list, paper: str = "file", fit: bool = False) -> list[tuple[str, float]]:
    """Khổ trang PDF và hệ số thu phóng của từng vùng in: [(khổ, hệ số)…]."""
    out = []
    for r in sheets:
        tw, th, s = layout(r, info, paper, fit)
        out.append((paper_name(tw, th), s))
    return out
