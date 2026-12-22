"""Tạo con dấu từ file Excel: vẽ con dấu / ô 検印欄 (承認・照査・設計…), dấu tên, logo… trong Excel – ô kẻ khung, chữ,
màu, hình (vòng tròn, chữ dọc WordArt) – lưu lại, rồi chương trình nhờ chính Excel xuất từng trang tính ra PDF (nét
vector, font thật) và cắt sát phần có hình vẽ: mỗi trang tính là một con dấu.

Excel chạy ẩn trong một tiến trình riêng (không đụng tới cửa sổ Excel đang mở), mở bản sao của file, chỉ đọc, tắt
macro. Cần Microsoft Excel trên máy.
"""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import pymupdf

EXCEL_EXT = (".xlsx", ".xlsm", ".xls", ".xlsb")
_ZOOM = 6.0                                      # độ mịn khi đo phần có mực (432 dpi)

_PS = r"""
$ErrorActionPreference = 'Stop'
$src = $env:PDF2JWW_XL_SRC; $dir = $env:PDF2JWW_XL_OUT
$lines = New-Object System.Collections.Generic.List[string]
$xl = New-Object -ComObject Excel.Application
try {
  $xl.Visible = $false; $xl.DisplayAlerts = $false; $xl.ScreenUpdating = $false
  try { $xl.AutomationSecurity = 3 } catch {}
  $wb = $xl.Workbooks.Open($src, 0, $true)
  $i = 0
  foreach ($ws in $wb.Worksheets) {
    $i++
    if ($ws.Visible -ne -1) { continue }
    $out = Join-Path $dir ("s{0:D3}.pdf" -f $i)
    try { $ws.ExportAsFixedFormat(0, $out, 0, $true, $false); $lines.Add("OK`t$i`t" + $ws.Name) }
    catch { $lines.Add("SKIP`t$i`t" + $ws.Name) }
  }
  $wb.Close($false)
} finally {
  $xl.Quit()
  [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($xl)
  [IO.File]::WriteAllLines((Join-Path $dir 'sheets.txt'), $lines, (New-Object System.Text.UTF8Encoding($false)))
}
"""


class ExcelError(RuntimeError):
    pass


def _content_rect(page: pymupdf.Page) -> pymupdf.Rect | None:
    """Hộp bao phần có mực (nét, chữ, ảnh) – đo trên ảnh render: ô bao của đường cong (hình tròn Excel) tính cả
    điểm điều khiển nên rộng hơn nét thật; bỏ nền trắng nếu có."""
    r = pymupdf.Rect()
    for kind, box in page.get_bboxlog():
        b = pymupdf.Rect(box)
        if b.is_empty or (kind == "fill-path" and b.width > page.rect.width * 0.95
                          and b.height > page.rect.height * 0.95):
            continue
        r |= b
    r = (r + (-2, -2, 2, 2)) & page.rect
    if r.is_empty or r.width < 2 or r.height < 2:
        return None
    z = min(_ZOOM, 4000 / max(r.width, r.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), clip=r, colorspace=pymupdf.csGRAY, alpha=False)
    a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, :pix.width] < 245
    rows, cols = np.flatnonzero(a.any(axis=1)), np.flatnonzero(a.any(axis=0))
    if not len(rows) or not len(cols):
        return None
    x0, y0 = pix.x / z, pix.y / z                 # góc ảnh render (theo pt)
    ink = pymupdf.Rect(x0 + cols[0] / z, y0 + rows[0] / z, x0 + (cols[-1] + 1) / z, y0 + (rows[-1] + 1) / z)
    ink &= page.rect
    return None if ink.width < 1 or ink.height < 1 else ink


def crop_pdf(data: bytes, pad: float = 1.0) -> bytes | None:
    """Trang đầu của PDF, cắt sát phần có hình vẽ, thành PDF một trang (vector)."""
    with pymupdf.open("pdf", data) as src:
        if not src.page_count:
            return None
        r = _content_rect(src[0])
        if r is None:
            return None
        r = (r + (-pad, -pad, pad, pad)) & src[0].rect
        out = pymupdf.open()
        try:
            page = out.new_page(width=r.width, height=r.height)
            page.show_pdf_page(page.rect, src, 0, clip=r)
            return out.tobytes(garbage=3, deflate=True)
        finally:
            out.close()


def sheets_to_stamps(path, timeout: float = 120.0) -> list[tuple[str, bytes]]:
    """Mỗi trang tính có nội dung của file Excel -> (tên trang tính, PDF một trang cắt sát). Lỗi -> ExcelError."""
    path = Path(path)
    if path.suffix.lower() not in EXCEL_EXT:
        raise ExcelError("Không phải file Excel")
    work = Path(tempfile.mkdtemp(prefix="pdf2jww_xl_"))
    try:
        src = work / ("nguon" + path.suffix.lower())
        shutil.copy2(path, src)                   # bản sao: không khoá / không sửa file gốc
        env = dict(os.environ, PDF2JWW_XL_SRC=str(src), PDF2JWW_XL_OUT=str(work))
        try:
            enc = base64.b64encode(_PS.encode("utf-16-le")).decode("ascii")
            p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
                               capture_output=True, text=True, env=env, timeout=timeout, stdin=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            raise ExcelError("Excel không trả lời (quá thời gian)") from None
        except OSError as exc:
            raise ExcelError(str(exc)) from None
        listing = work / "sheets.txt"
        if not listing.exists():
            err = (p.stderr or p.stdout or "").strip().splitlines()
            msg = next((ln for ln in err if "Exception" in ln or "80040154" in ln or "COM" in ln), err[0] if err else "")
            raise ExcelError("Không chạy được Microsoft Excel" + (f": {msg}" if msg else ""))
        out = []
        for line in listing.read_text(encoding="utf-8").splitlines():
            parts = line.split("\t", 2)
            if len(parts) != 3 or parts[0] != "OK":
                continue
            f = work / f"s{int(parts[1]):03d}.pdf"
            if f.exists():
                data = crop_pdf(f.read_bytes())
                if data:
                    out.append((parts[2], data))
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


def pdf_size_mm(data: bytes) -> tuple[float, float]:
    with pymupdf.open("pdf", data) as d:
        r = d[0].rect
    return r.width * 25.4 / 72, r.height * 25.4 / 72
