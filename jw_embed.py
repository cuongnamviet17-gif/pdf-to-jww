"""Xem file JWW / DXF bằng chính Jw_cad: chạy Jw_win.exe với file rồi gắn cửa sổ của nó vào khung xem.

Jw_cad không có lệnh vẽ ra ảnh hay chạy ngầm (chỉ có tuỳ chọn khởi động mở file, vị trí xem, layer), nên cách dùng
chính Jw_cad để xem là gắn cửa sổ Jw_cad thật vào khung (SetParent của Windows): thấy đúng như Jw_cad, dùng được mọi
lệnh của Jw_cad (trừ thanh menu – cửa sổ con không có menu; phím tắt và các nút vẫn dùng được).
Khi thôi xem, cửa sổ được trả về vị trí / cỡ cũ rồi mới đóng, để Jw_cad không ghi nhớ vị trí cửa sổ lạ; bản vẽ có
sửa mà chưa lưu thì Jw_cad tự hỏi lưu như bình thường.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as W
import re
import subprocess
import time
from pathlib import Path

DEFAULT_EXE = Path(r"C:\JWW\Jw_win.exe")
GWL_STYLE = -16
WS_CHILD, WS_POPUP, WS_CAPTION, WS_THICKFRAME = 0x40000000, 0x80000000, 0x00C00000, 0x00040000
SW_HIDE, SW_SHOWNORMAL, SW_SHOW = 0, 1, 5
WM_CLOSE = 0x0010
GW_OWNER = 4

try:
    user32 = ctypes.windll.user32
    user32.GetWindowLongW.restype = ctypes.c_long
    user32.SetWindowLongW.restype = ctypes.c_long
    _ENUM = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
except (AttributeError, OSError):          # không phải Windows
    user32 = None


def find_jw() -> Path | None:
    """Jw_win.exe: theo liên kết file .jww của Windows, không có thì C:\\JWW\\Jw_win.exe."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, ".jww") as k:
            progid = winreg.QueryValue(k, None)
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{progid}\shell\open\command") as k:
            cmd = winreg.QueryValue(k, None)
        m = re.match(r'\s*"([^"]+)"|\s*(\S+)', cmd)
        exe = Path(m.group(1) or m.group(2)) if m else None
        if exe and exe.is_file() and exe.name.lower().startswith("jw"):
            return exe
    except (OSError, ImportError, AttributeError):
        pass
    return DEFAULT_EXE if DEFAULT_EXE.is_file() else None


def _main_window(pid: int) -> int | None:
    """Cửa sổ chính của Jw_cad (khung MFC, tiêu đề "<file> - jw_win") của tiến trình pid, kể cả khi đang ẩn."""
    found = []

    def cb(h, _):
        p = W.DWORD()
        user32.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and not user32.GetWindow(h, GW_OWNER):
            n = user32.GetWindowTextLengthW(h)
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(h, buf, n + 1)
            if buf.value.lower().endswith("jw_win"):
                found.append(h)
        return True
    user32.EnumWindows(_ENUM(cb), 0)
    return found[0] if found else None


class JwEmbed:
    """Một cửa sổ Jw_cad gắn trong khung `host` (tk.Frame)."""

    def __init__(self, host, on_state=None):
        """on_state(trạng thái, file): "loading" | "shown" | "failed" | "closed"."""
        self.host = host
        self.on_state = on_state or (lambda state, path: None)
        self.proc: subprocess.Popen | None = None
        self.hwnd = None
        self.style = 0
        self.rect = None
        self.path: Path | None = None
        self.t0 = 0.0
        host.bind("<Configure>", self._fit, add="+")

    @staticmethod
    def available() -> bool:
        return user32 is not None and find_jw() is not None

    @property
    def active(self) -> bool:
        return self.proc is not None

    def open(self, path: Path):
        """Mở `path` bằng Jw_cad (không chờ – cửa sổ được gắn vào khung khi Jw_cad hiện ra)."""
        if self.path == path and self.hwnd and user32.IsWindow(self.hwnd):
            self._fit()
            return
        self.close()
        exe = find_jw()
        if exe is None:
            self.on_state("failed", path)
            return
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = SW_HIDE                  # khởi động ẩn: không nháy cửa sổ trước khi gắn vào khung
        self.proc = subprocess.Popen([str(exe), str(path)], cwd=str(exe.parent), startupinfo=si)
        self.path, self.t0 = path, time.time()
        self.on_state("loading", path)
        self.host.after(150, self._find)

    def _find(self):
        proc = self.proc
        if proc is None:
            return
        if proc.poll() is not None:
            self.proc = None
            self.on_state("failed", self.path)
            return
        hwnd = _main_window(proc.pid)
        if hwnd:
            self._embed(hwnd)
            self.on_state("shown", self.path)
        elif time.time() - self.t0 > 25:
            self.on_state("failed", self.path)
            self.close()
        else:
            self.host.after(150, self._find)

    def _embed(self, hwnd):
        self.hwnd = hwnd
        self.style = user32.GetWindowLongW(hwnd, GWL_STYLE)
        r = W.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        self.rect = (r.left, r.top, max(r.right - r.left, 400), max(r.bottom - r.top, 300))
        user32.SetParent(hwnd, self.host.winfo_id())
        user32.SetWindowLongW(hwnd, GWL_STYLE, (self.style | WS_CHILD) & ~(WS_POPUP | WS_CAPTION | WS_THICKFRAME))
        self._fit()
        user32.ShowWindow(hwnd, SW_SHOW)
        self.host.after(300, self._watch)

    def _fit(self, e=None):
        if self.hwnd and user32.IsWindow(self.hwnd):
            user32.MoveWindow(self.hwnd, 0, 0, max(self.host.winfo_width(), 50), max(self.host.winfo_height(), 50),
                              True)

    def _watch(self):
        """Jw_cad tự đặt lại vị trí / cỡ cửa sổ của nó (sau khi nạp file, khi phóng to…): kéo lại cho khớp khung."""
        hwnd = self.hwnd
        if not hwnd or not user32.IsWindow(hwnd):
            return
        r = W.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        x, y = self.host.winfo_rootx(), self.host.winfo_rooty()
        if (r.left, r.top, r.right - r.left, r.bottom - r.top) != (x, y, self.host.winfo_width(),
                                                                     self.host.winfo_height()):
            self._fit()
        self.host.after(400, self._watch)

    def close(self):
        """Thôi xem: trả cửa sổ Jw_cad về như cũ (ẩn) rồi đóng. Có sửa chưa lưu thì Jw_cad hỏi – cửa sổ hiện lại."""
        hwnd, proc, path = self.hwnd, self.proc, self.path
        self.hwnd = self.proc = self.path = None
        if hwnd and user32.IsWindow(hwnd):
            user32.ShowWindow(hwnd, SW_HIDE)
            user32.SetParent(hwnd, None)
            user32.SetWindowLongW(hwnd, GWL_STYLE, self.style)
            if self.rect:
                user32.MoveWindow(hwnd, *self.rect, False)
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)

            def check():             # chưa đóng sau 1,5 giây: Jw_cad đang hỏi lưu – cho người dùng thấy cửa sổ
                if proc.poll() is None and user32.IsWindow(hwnd):
                    user32.ShowWindow(hwnd, SW_SHOWNORMAL)
                    user32.SetForegroundWindow(hwnd)
            try:
                self.host.after(1500, check)
            except Exception:        # khung đã bị huỷ (thoát chương trình)
                pass
        elif proc is not None and proc.poll() is None:
            proc.terminate()         # chưa kịp hiện cửa sổ: chưa mở gì để mất
        if path is not None:
            self.on_state("closed", path)
