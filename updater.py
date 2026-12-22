"""Cập nhật phiên bản mới từ GitHub Releases.

- Kiểm tra: đọc bản phát hành mới nhất (releases/latest) của repo trên GitHub, so với APP_VERSION.
- Bản EXE: tải file ZIP đính kèm bản phát hành (ZCAD-v<phiên bản>-win64.zip, trước v2.3: PDF-to-JWW-…), giải nén vào thư mục tạm, rồi
  một tiến trình PowerShell ẩn chờ chương trình đóng hẳn mới chép đè vào thư mục cài đặt (file của người dùng khác
  trong thư mục đó không bị xoá) và mở lại chương trình nếu được yêu cầu.
- Bản chạy từ mã nguồn (PDF to DXF.bat): thư mục là bản sao git thì `git pull --ff-only`; không thì tải mã nguồn của
  bản phát hành và chép đè như trên.
Không gửi thông tin gì của người dùng: chỉ một yêu cầu GET tới api.github.com / github.com.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

REPO = os.environ.get("PDF2JWW_REPO", "cuongnamviet17-gif/pdf-to-jww")
API = "https://api.github.com/repos/{repo}/releases/latest"
EXE_NAME = "ZCAD.exe"
LEGACY_EXE = "PDF to JWW.exe"                    # tên trước v2.3 – bản phát hành vẫn kèm (ẩn)
HERE = Path(__file__).resolve().parent
STAGE_ROOT = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "PDF2JWW" / "update"
TIMEOUT = 15
UA = "PDF2JWW-Updater"
CHECK_EVERY = 20 * 3600                          # tự kiểm tra: nhiều nhất một lần / 20 giờ


class UpdateError(RuntimeError):
    pass


@dataclass
class Release:
    version: str                                 # "2.1"
    tag: str                                     # "v2.1"
    notes: str
    page: str                                    # trang bản phát hành trên GitHub
    asset_url: str | None                        # ZIP bản EXE
    asset_size: int
    source_url: str | None                       # ZIP mã nguồn


def disabled() -> bool:
    """PDF2JWW_NO_UPDATE=1: không kiểm tra (chạy thử, máy không có mạng)."""
    return os.environ.get("PDF2JWW_NO_UPDATE", "") not in ("", "0")


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def install_dir() -> Path:
    return Path(sys.executable).resolve().parent if frozen() else HERE


def is_git() -> bool:
    return not frozen() and (HERE / ".git").exists() and shutil.which("git") is not None


def parse_version(s: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", s or "")
    return tuple(int(n) for n in nums[:4]) or (0,)


def newer(remote: str, local: str) -> bool:
    a, b = parse_version(remote), parse_version(local)
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def _get(url: str, accept: str = "application/vnd.github+json"):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    return urllib.request.urlopen(req, timeout=TIMEOUT)


def latest() -> Release | None:
    """Bản phát hành mới nhất; None nếu repo chưa có bản phát hành nào. Lỗi mạng -> UpdateError."""
    try:
        with _get(API.format(repo=REPO)) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:                      # chưa có bản phát hành (hoặc repo riêng tư)
            return None
        raise UpdateError(f"GitHub: HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise UpdateError(str(getattr(exc, "reason", exc))) from None
    tag = str(data.get("tag_name") or "")
    asset = next((a for a in data.get("assets") or [] if str(a.get("name", "")).lower().endswith("win64.zip")), None)
    return Release(version=".".join(map(str, parse_version(tag))), tag=tag, notes=str(data.get("body") or ""),
                   page=str(data.get("html_url") or f"https://github.com/{REPO}/releases"),
                   asset_url=asset.get("browser_download_url") if asset else None,
                   asset_size=int(asset.get("size") or 0) if asset else 0,
                   source_url=data.get("zipball_url"))


def can_install(rel: Release) -> bool:
    return is_git() or bool(rel.asset_url if frozen() else rel.source_url)


def _download(url: str, dest: Path, size: int = 0, progress=None, cancel=None):
    accept = "application/octet-stream"
    with _get(url, accept) as r, open(dest, "wb") as f:
        total = size or int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            if cancel is not None and cancel.is_set():
                raise UpdateError("cancelled")
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress and total:
                progress(min(done / total, 1.0))


def _find_root(folder: Path, marker: str) -> Path | None:
    for p in sorted(folder.rglob(marker), key=lambda q: len(q.parts)):
        return p.parent
    return None


def download(rel: Release, progress=None, cancel=None) -> Path:
    """Tải và giải nén bản mới; trả về thư mục chứa đúng cấu trúc thư mục cài đặt (EXE hoặc mã nguồn)."""
    url = rel.asset_url if frozen() else rel.source_url
    if not url:
        raise UpdateError("Bản phát hành không có file cài đặt cho máy này")
    STAGE_ROOT.mkdir(parents=True, exist_ok=True)
    stage = STAGE_ROOT / f"v{rel.version}"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    z = stage / "goi.zip"
    try:
        _download(url, z, rel.asset_size if frozen() else 0, progress, cancel)
        with zipfile.ZipFile(z) as zf:
            bad = zf.testzip()
            if bad:
                raise UpdateError(f"File tải về bị hỏng: {bad}")
            zf.extractall(stage / "x")           # zipfile bỏ đường dẫn tuyệt đối và ".." khi giải nén
    except (urllib.error.URLError, OSError, zipfile.BadZipFile) as exc:
        shutil.rmtree(stage, ignore_errors=True)
        raise UpdateError(str(getattr(exc, "reason", exc))) from None
    except UpdateError:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    finally:
        z.unlink(missing_ok=True)
    root = (_find_root(stage / "x", EXE_NAME) or _find_root(stage / "x", LEGACY_EXE)) if frozen() else \
        _find_root(stage / "x", "app.py")
    if root is None:
        shutil.rmtree(stage, ignore_errors=True)
        raise UpdateError("Không thấy chương trình trong file tải về")
    return root


def git_pull() -> str:
    """Bản mã nguồn là bản sao git: kéo bản mới (chỉ tua tới, không đè thay đổi riêng). Lỗi -> UpdateError."""
    p = subprocess.run(["git", "-C", str(HERE), "pull", "--ff-only"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    out = (p.stdout + p.stderr).strip()
    if p.returncode:
        raise UpdateError(out.splitlines()[-1] if out else "git pull")
    return out


_APPLY = r"""
$ErrorActionPreference = 'SilentlyContinue'
$src = $env:PDF2JWW_UP_SRC; $dst = $env:PDF2JWW_UP_DST; $stage = $env:PDF2JWW_UP_STAGE
$p = [int]$env:PDF2JWW_UP_PID
try { Wait-Process -Id $p -Timeout 180 } catch {}
Start-Sleep -Milliseconds 700
$ok = $false
for ($i = 0; $i -lt 15 -and -not $ok; $i++) {
  try {
    Get-ChildItem -LiteralPath $src -Force | ForEach-Object {
      Copy-Item -LiteralPath $_.FullName -Destination $dst -Recurse -Force -ErrorAction Stop }
    $ok = $true
  } catch { Start-Sleep -Seconds 1 }
}
$log = Join-Path (Split-Path $stage) 'update.log'
Set-Content -LiteralPath $log -Value ((Get-Date).ToString('s') + ' ' + $(if ($ok) {'OK'} else {'FAIL'}) + ' ' + $dst) -Encoding UTF8
if ($env:PDF2JWW_UP_RUN) {
  if ($env:PDF2JWW_UP_ARGS) { Start-Process -FilePath $env:PDF2JWW_UP_RUN -ArgumentList $env:PDF2JWW_UP_ARGS -WorkingDirectory $dst }
  else { Start-Process -FilePath $env:PDF2JWW_UP_RUN -WorkingDirectory $dst }
}
if ($ok) { Remove-Item -LiteralPath $stage -Recurse -Force }
"""


def apply(src: Path, restart: bool) -> None:
    """Chờ chương trình (tiến trình này) đóng hẳn rồi chép bản mới src đè lên thư mục cài đặt; restart: mở lại."""
    dst = install_dir()
    run, args = "", ""
    if restart:
        if frozen():                              # gói mới luôn có ZCAD.exe; gói cũ chỉ có tên cũ
            run = str(dst / (EXE_NAME if (src / EXE_NAME).exists() else LEGACY_EXE))
        else:
            exe = Path(sys.executable)
            w = exe.with_name("pythonw.exe")
            run, args = str(w if w.exists() else exe), '"' + str(dst / "app.py") + '"'
    env = dict(os.environ, PDF2JWW_UP_SRC=str(src), PDF2JWW_UP_DST=str(dst), PDF2JWW_UP_PID=str(os.getpid()),
               PDF2JWW_UP_STAGE=str(_stage_of(src)), PDF2JWW_UP_RUN=run, PDF2JWW_UP_ARGS=args)
    enc = base64.b64encode(_APPLY.encode("utf-16-le")).decode("ascii")
    # tiến trình riêng, không cửa sổ, sống tiếp sau khi chương trình đóng
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-EncodedCommand", enc],
                     env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=flags, close_fds=True)


def hide_legacy() -> None:
    """Bản EXE: ẩn file tên cũ "PDF to JWW.exe" nằm cạnh ZCAD.exe (giữ lại cho máy cũ cập nhật, lối tắt cũ)."""
    if not frozen() or sys.platform != "win32":
        return
    d = install_dir()
    old = d / LEGACY_EXE
    if not (old.exists() and (d / EXE_NAME).exists()):
        return
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        attrs = k32.GetFileAttributesW(str(old))
        if attrs != -1 and attrs != 0xFFFFFFFF and not attrs & 0x2:
            k32.SetFileAttributesW(str(old), attrs | 0x2)       # FILE_ATTRIBUTE_HIDDEN
    except Exception:
        pass


def _stage_of(p: Path) -> Path:
    """Thư mục v<phiên bản> trong STAGE_ROOT chứa p (để dọn sau khi cài)."""
    for q in [p, *p.parents]:
        if q.parent == STAGE_ROOT:
            return q
    return p
