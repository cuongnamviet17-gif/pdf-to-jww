"""Báo lỗi: ghi nhật ký lỗi trên máy và gửi báo cáo lỗi cho người phát triển.

- Nhật ký lỗi: %LOCALAPPDATA%\\PDF2JWW\\logs\\errors.log – lỗi khi chuyển đổi / in / lưu và lỗi ngoài dự kiến (kèm
  traceback), giữ khoảng 1 MB gần nhất.
- Gửi báo lỗi: POST JSON tới web app Google Apps Script của người phát triển (tools/bug_report_receiver.gs). Máy gửi
  không cần tài khoản, chương trình không chứa mật khẩu / token. Bên nhận lưu báo cáo vào Google Drive + bảng tính và
  gửi email cho người phát triển. Địa chỉ web app đọc từ file report_url.txt trong repo GitHub (đổi nơi nhận không
  cần phát hành bản mới); chỉ nhận địa chỉ https://script.google.com/….
- Chưa có nơi nhận / mất mạng: lưu báo cáo thành file ZIP để gửi tay (email, Zalo…).
- Mỗi báo cáo có mã ERR-XXXXX. Ghi chú bản phát hành có mã đó ("Sửa lỗi ERR-XXXXX") thì máy đã báo lỗi được nhắc
  cập nhật: lỗi của bạn đã được sửa.

Thông tin gửi đi: phiên bản, Windows, mô tả + nhật ký lỗi (tên người dùng / tên máy trong đường dẫn đã được ẩn); ảnh
chụp cửa sổ chương trình và file bản vẽ chỉ gửi khi người dùng tick chọn.
"""
from __future__ import annotations

import base64
import io
import json
import os
import platform
import re
import secrets
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
import uuid
import zipfile
from pathlib import Path

# web app nhận báo lỗi (…/exec): PDF2JWW_REPORT_URL (chạy thử) > REPORT_URL > report_url.txt trong repo GitHub
REPORT_URL = ""
CONFIG_URL = "https://raw.githubusercontent.com/{repo}/main/report_url.txt"
ALLOWED = "https://script.google.com/"
LOG_DIR = Path(os.environ.get("PDF2JWW_LOG_DIR") or
               Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "PDF2JWW" / "logs")
LOG_MAX = 1_000_000                       # errors.log: giữ khoảng 1 MB cuối
LOG_SEND = 60_000                         # gửi kèm: 60 KB nhật ký lỗi cuối
ATTACH_MAX = 15 * 1024 * 1024             # file đính kèm: tổng tối đa 15 MB (web app nhận tối đa ~50 MB)
TIMEOUT = 90
APP = "PDF2JWW"
ID_CHARS = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
ID_RE = re.compile(r"\bERR-[0-9A-Z]{5}\b")

_lock = threading.Lock()
_last: tuple[str, float] = ("", 0.0)
on_unexpected = None                      # gui đặt: hàm(tóm tắt) – gọi từ bất kỳ luồng nào khi có lỗi ngoài dự kiến
context: dict = {}                        # gui cập nhật: phiên bản, ngôn ngữ, file đang mở…


class ReportError(RuntimeError):
    pass


_remote: str | None = None


def _remote_url() -> str:
    """Địa chỉ nơi nhận ghi trong repo (report_url.txt) – đọc một lần mỗi phiên (lỗi mạng thì lần sau đọc lại)."""
    global _remote
    if _remote is None:
        try:
            from updater import REPO
            req = urllib.request.Request(CONFIG_URL.format(repo=REPO), headers={"User-Agent": f"{APP}-BugReport"})
            with urllib.request.urlopen(req, timeout=10) as r:
                text = r.read(2000).decode("utf-8", "replace")
            _remote = next((ln.strip() for ln in text.splitlines() if ln.strip().startswith(ALLOWED)), "")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:                       # chưa có file: chưa cài nơi nhận
                _remote = ""
            return _remote or ""
        except (urllib.error.URLError, OSError, ValueError):
            return ""
    return _remote


def endpoint() -> str:
    if "PDF2JWW_REPORT_URL" in os.environ:           # chạy thử: chỉ dùng địa chỉ này (để trống = chưa cài)
        return os.environ["PDF2JWW_REPORT_URL"].strip()
    return REPORT_URL.strip() or _remote_url()


def _usable(url: str) -> bool:
    return url.startswith(ALLOWED) or url.startswith("http://127.0.0.1:")


# --------------------------------------------------------------------------- ẩn thông tin cá nhân
def _private_words() -> list[tuple[str, str]]:
    pairs = []
    home = str(Path.home())
    if len(home) > 3:
        pairs.append((home, "%USERPROFILE%"))
    for var, mask in (("USERNAME", "<user>"), ("COMPUTERNAME", "<pc>")):
        v = os.environ.get(var, "")
        if len(v) >= 3:
            pairs.append((v, mask))
    return pairs


def scrub(text: str) -> str:
    """Ẩn thư mục người dùng, tên đăng nhập, tên máy trong chữ gửi đi."""
    for word, mask in _private_words():
        text = re.sub(re.escape(word), mask.replace("\\", "\\\\"), text, flags=re.IGNORECASE)
        alt = word.replace("\\", "/")
        if alt != word:
            text = re.sub(re.escape(alt), mask.replace("\\", "/"), text, flags=re.IGNORECASE)
    return text


# --------------------------------------------------------------------------- nhật ký lỗi
def _log_file() -> Path:
    return LOG_DIR / "errors.log"


def record(where: str, message: str, tb: str = "", unexpected: bool = False) -> None:
    """Ghi một lỗi vào errors.log (bỏ qua lỗi y hệt vừa ghi trong 5 giây)."""
    global _last
    key = f"{where}|{message}"
    now = time.time()
    with _lock:
        if key == _last[0] and now - _last[1] < 5:
            return
        _last = (key, now)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        kind = "LỖI NGOÀI DỰ KIẾN" if unexpected else "lỗi"
        entry = f"[{stamp}] v{context.get('version', '?')} {kind} – {where}: {message}\n"
        if tb:
            entry += tb.rstrip() + "\n"
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            f = _log_file()
            with open(f, "a", encoding="utf-8") as fh:
                fh.write(entry + "\n")
            if f.stat().st_size > LOG_MAX * 1.5:             # giữ phần cuối
                data = f.read_bytes()[-LOG_MAX:]
                cut = data.find(b"\n[")
                f.write_bytes(data[cut + 1:] if cut >= 0 else data)
        except OSError:
            pass


def note(exc: BaseException, where: str = "") -> None:
    """Ghi lỗi đã được xử lý (vd chuyển đổi một file hỏng) kèm traceback – gọi được từ luồng nền."""
    try:
        tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        record(where or "?", f"{type(exc).__name__}: {exc}", tb)
    except Exception:
        pass


def unexpected(exc_type, exc, tb, where: str = "") -> None:
    """Lỗi ngoài dự kiến (lỗi lập trình): ghi lại và báo cho giao diện."""
    try:
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        summary = f"{exc_type.__name__}: {exc}"
        record(where or "chương trình", summary, text, unexpected=True)
        if on_unexpected is not None:
            on_unexpected(summary)
    except Exception:
        pass


def install_hooks() -> None:
    """Bắt lỗi chưa được xử lý ở luồng chính và các luồng nền."""
    old = sys.excepthook

    def hook(t, v, tb):
        if not issubclass(t, KeyboardInterrupt):
            unexpected(t, v, tb)
        try:
            old(t, v, tb)
        except Exception:
            pass

    def thread_hook(args):
        if args.exc_type is not SystemExit:
            unexpected(args.exc_type, args.exc_value, args.exc_traceback,
                       f"luồng {getattr(args.thread, 'name', '')}")

    sys.excepthook = hook
    threading.excepthook = thread_hook


def error_log(limit: int = LOG_SEND) -> str:
    try:
        data = _log_file().read_bytes()
    except OSError:
        return ""
    if len(data) > limit:
        data = data[-limit:]
        cut = data.find(b"\n[")
        data = data[cut + 1:] if cut >= 0 else data
    return data.decode("utf-8", "replace")


def error_count(text: str | None = None) -> int:
    return len(re.findall(r"^\[\d{4}-\d\d-\d\d ", text if text is not None else error_log(), flags=re.M))


def last_error(text: str | None = None) -> str:
    lines = re.findall(r"^\[[^\]]+\] \S+ [^\n–]*– (.+)$", text if text is not None else error_log(), flags=re.M)
    return lines[-1] if lines else ""


# --------------------------------------------------------------------------- trạng thái: máy, báo cáo đã gửi
def _state_file() -> Path:
    return LOG_DIR / "reports.json"


def load_state() -> dict:
    try:
        data = json.loads(_state_file().read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {}


def save_state(data: dict) -> None:
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        _state_file().write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def machine_id() -> str:
    """Mã ngẫu nhiên của máy (không lấy từ tên máy / phần cứng) – để biết các báo cáo cùng một máy."""
    st = load_state()
    if not st.get("machine"):
        st["machine"] = uuid.uuid4().hex[:10]
        save_state(st)
    return st["machine"]


def new_id() -> str:
    return "ERR-" + "".join(secrets.choice(ID_CHARS) for _ in range(5))


def remember_sent(rid: str, version: str, sent: bool) -> None:
    st = load_state()
    st.setdefault("sent", []).append({"id": rid, "version": version, "time": time.strftime("%Y-%m-%d %H:%M"),
                                      "sent": sent})
    del st["sent"][:-50]
    save_state(st)


def fixed_in(notes: str) -> list[str]:
    """Mã các báo cáo của máy này có trong ghi chú bản phát hành (= đã được sửa trong bản đó)."""
    mine = {r.get("id") for r in load_state().get("sent", [])}
    return [i for i in dict.fromkeys(ID_RE.findall(notes or "")) if i in mine]


def mark_notified(version: str) -> bool:
    """True nếu chưa nhắc về bản này (lần đầu) – chỉ nhắc một lần mỗi bản."""
    st = load_state()
    done = st.setdefault("notified", [])
    if version in done:
        return False
    done.append(version)
    del done[:-20]
    save_state(st)
    return True


# --------------------------------------------------------------------------- ảnh chụp cửa sổ
def capture_window(hwnd: int) -> bytes | None:
    """PNG của đúng cửa sổ chương trình (PrintWindow – không chụp cửa sổ khác đè lên)."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        import pymupdf
        u32, g32 = ctypes.windll.user32, ctypes.windll.gdi32
        u32.GetDC.restype = ctypes.c_void_p
        g32.CreateCompatibleDC.restype = ctypes.c_void_p
        g32.CreateCompatibleBitmap.restype = ctypes.c_void_p
        g32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
        g32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
        g32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        g32.DeleteObject.argtypes = [ctypes.c_void_p]
        g32.DeleteDC.argtypes = [ctypes.c_void_p]
        g32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
                                  ctypes.c_void_p, ctypes.c_uint]
        u32.PrintWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_uint]
        u32.ReleaseDC.argtypes = [wintypes.HWND, ctypes.c_void_p]
        r = wintypes.RECT()
        u32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
        w, h = r.right - r.left, r.bottom - r.top
        if w <= 0 or h <= 0 or w * h > 40_000_000:
            return None
        hdc = u32.GetDC(None)
        mdc = g32.CreateCompatibleDC(hdc)
        bmp = g32.CreateCompatibleBitmap(hdc, w, h)
        try:
            g32.SelectObject(mdc, bmp)
            u32.PrintWindow(wintypes.HWND(hwnd), mdc, 2)          # PW_RENDERFULLCONTENT

            class BIH(ctypes.Structure):
                _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                            ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16),
                            ("biCompression", ctypes.c_uint32), ("a", ctypes.c_uint32), ("b", ctypes.c_int32),
                            ("c", ctypes.c_int32), ("d", ctypes.c_uint32), ("e", ctypes.c_uint32)]
            bi = BIH(ctypes.sizeof(BIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
            buf = ctypes.create_string_buffer(w * h * 4)
            g32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
        finally:
            g32.DeleteObject(bmp)
            g32.DeleteDC(mdc)
            u32.ReleaseDC(None, hdc)
        raw = buf.raw
        rgb = bytearray(w * h * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = raw[2::4], raw[1::4], raw[0::4]     # BGRA -> RGB
        pix = pymupdf.Pixmap(pymupdf.csRGB, w, h, bytes(rgb), False)
        return pix.tobytes("png")
    except Exception:
        return None


# --------------------------------------------------------------------------- báo cáo
def _libs() -> str:
    out = []
    for name, attr in (("pymupdf", "VersionBind"), ("ezdxf", "__version__")):
        try:
            mod = __import__(name)
            out.append(f"{name} {getattr(mod, attr)}")
        except Exception:
            pass
    return ", ".join(out)


def os_name() -> str:
    s = platform.platform()
    if sys.platform == "win32":
        try:
            if sys.getwindowsversion().build >= 22000:       # Windows 11 vẫn báo phiên bản 10
                s = s.replace("Windows-10-", "Windows-11-")
        except Exception:
            pass
    return s


def build(description: str, contact: str = "", *, include_log: bool = True, screenshot: bytes | None = None,
          files: list[Path] = (), app_log: str = "", rid: str | None = None) -> dict:
    """Báo cáo: các trường chữ + ZIP (report.txt, errors.log, nhật ký chương trình, ảnh chụp, file đính kèm)."""
    rid = rid or new_id()
    log = scrub(error_log()) if include_log else ""
    info = {
        "app": APP,
        "id": rid,
        "version": str(context.get("version", "?")),
        "exe": bool(getattr(sys, "frozen", False)),
        "os": os_name(),
        "python": sys.version.split()[0],
        "libs": _libs(),
        "lang": str(context.get("lang", "")),
        "machine": machine_id(),
        "time": time.strftime("%Y-%m-%d %H:%M:%S %z"),
        "name": contact.strip()[:200],
        "description": description.strip()[:20000],
        "error": scrub(last_error(log) if log else "")[:500],
        "errors": error_count(log) if log else 0,
        "files": [],
    }
    lines = [f"Báo lỗi {rid} – PDF → JWW / DXF v{info['version']}" + (" (EXE)" if info["exe"] else " (mã nguồn)"),
             f"Thời gian: {info['time']}",
             f"Máy: {info['os']} · Python {info['python']} · {info['libs']} · ngôn ngữ {info['lang']} · "
             f"mã máy {info['machine']}"]
    if info["name"]:
        lines.append(f"Người báo: {info['name']}")
    lines += ["", "Mô tả:", info["description"] or "(không có)", ""]
    extra = {k: v for k, v in context.items() if k not in ("version", "lang") and v not in (None, "", [], {})}
    if extra:
        lines.append("Tình trạng chương trình:")
        lines += [f"  {k}: {scrub(str(v))}" for k, v in extra.items()]
        lines.append("")
    if log:
        lines.append(f"Lỗi gần nhất ({info['errors']} lỗi trong nhật ký): {info['error']}")

    buf = io.BytesIO()
    total = 0
    skipped = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        if log:
            z.writestr("errors.log", log)
        if app_log.strip():
            z.writestr("nhat_ky.txt", scrub(app_log)[-LOG_SEND:])
        if screenshot:
            z.writestr("cua_so.png", screenshot)
        for f in files:
            f = Path(f)
            try:
                size = f.stat().st_size
            except OSError:
                continue
            if total + size > ATTACH_MAX:
                skipped.append(f.name)
                continue
            total += size
            z.write(f, "file/" + f.name)
            info["files"].append({"name": f.name, "size": size})
        if info["files"]:
            lines.append("File đính kèm: " + ", ".join(f"{x['name']} ({x['size'] / 1e6:.1f} MB)"
                                                       for x in info["files"]))
        if skipped:
            lines.append("Không kèm (quá lớn): " + ", ".join(skipped))
        info["text"] = "\n".join(lines)
        z.writestr("report.txt", info["text"] + ("\n\n" + log if log else ""))
        z.writestr("report.json", json.dumps({k: v for k, v in info.items() if k != "text"}, ensure_ascii=False,
                                             indent=1))
    info["zip"] = buf.getvalue()
    info["skipped"] = skipped
    return info


def payload(report: dict) -> bytes:
    body = {k: v for k, v in report.items() if k not in ("zip", "skipped")}
    body["log"] = scrub(error_log(20_000)) if report.get("errors") else ""
    body["zip_b64"] = base64.b64encode(report["zip"]).decode("ascii")
    return json.dumps(body, ensure_ascii=False).encode("utf-8")


def send(report: dict) -> str:
    """Gửi tới web app nhận báo lỗi; trả về mã báo cáo. Lỗi mạng / bên nhận: ReportError."""
    from i18n import t
    url = endpoint()
    if not _usable(url):
        raise ReportError(t("chưa cài nơi nhận báo lỗi"))
    req = urllib.request.Request(url, data=payload(report), method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8",
                                          "User-Agent": f"{APP}-BugReport"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:       # web app trả lời qua một lần chuyển hướng
            text = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raise ReportError(f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise ReportError(str(getattr(exc, "reason", exc))) from exc
    try:
        ans = json.loads(text)
    except ValueError:
        raise ReportError(t("nơi nhận trả lời không đúng ({s})", s=text[:80].strip())) from None
    if not ans.get("ok"):
        raise ReportError(str(ans.get("error") or t("nơi nhận từ chối")))
    remember_sent(report["id"], report["version"], True)
    return str(ans.get("id") or report["id"])


def save_zip(report: dict, folder: Path | None = None) -> Path:
    """Lưu báo cáo thành ZIP (mặc định ra Desktop) để gửi tay."""
    folder = Path(folder) if folder else Path.home() / "Desktop"
    if not folder.is_dir():
        folder = Path.home()
    out = folder / f"PDF2JWW-bao-loi-{report['id']}.zip"
    out.write_bytes(report["zip"])
    remember_sent(report["id"], report["version"], False)
    return out


def startup_crash(exc: BaseException) -> None:
    """Chương trình không mở được: hộp thoại Tk tối giản hỏi gửi báo lỗi (không gửi được thì lưu ZIP ra Desktop)."""
    try:
        import tkinter as tk
        from tkinter import messagebox
        from i18n import t
        root = tk.Tk()
        root.withdraw()
    except Exception:
        return
    title = "PDF → JWW / DXF"
    try:
        if messagebox.askyesno(title, t("Chương trình không khởi động được:\n{e}\n\nGửi báo lỗi cho người phát triển "
                                        "để được sửa?", e=f"{type(exc).__name__}: {exc}"[:400])):
            rep = build(t("(Lỗi khi khởi động chương trình)"))
            try:
                rid = send(rep)
                messagebox.showinfo(title, t("Đã gửi báo lỗi {id}. Cảm ơn bạn!\nKhi lỗi được sửa, chương trình sẽ "
                                             "báo và tự cập nhật bản mới.", id=rid))
            except ReportError:
                path = save_zip(rep)
                messagebox.showinfo(title, t("Đã lưu báo cáo lỗi ra Desktop:\n{f}\n\nGửi file này cho người phụ "
                                             "trách (email, Zalo…).", f=path.name))
    finally:
        root.destroy()
