"""Đóng gói ứng dụng thành bản EXE chạy trên máy Windows không cài Python.

    python build_exe.py

Kết quả:
    dist/ZCAD/ZCAD.exe                – thư mục chương trình (mở nhanh, ít bị phần mềm diệt virus báo nhầm)
    dist/ZCAD-v<phiên bản>-win64.zip  – nén thư mục trên để gửi sang máy khác

Máy nhận: giải nén ZIP vào đâu cũng được, nhấp đúp "ZCAD.exe".
Thư mục có thêm "PDF to JWW.exe" (bản sao, tự ẩn khi chạy): tên cũ đến v2.2 – máy đang dùng bản cũ tìm đúng tên này
để tự cập nhật, lối tắt cũ vẫn chạy.
"""
from __future__ import annotations

import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from app import APP_AUTHOR, APP_EMAIL, APP_SUBTITLE, APP_TITLE, APP_VERSION  # noqa: E402
from updater import EXE_NAME, LEGACY_EXE  # noqa: E402
from icon import ensure_icon  # noqa: E402

NAME = EXE_NAME.removesuffix(".exe")                 # ZCAD -> dist/ZCAD/ZCAD.exe
DIST = HERE / "dist"
# thư viện có trong máy nhưng chương trình không dùng – bỏ ra cho gói nhẹ
EXCLUDE = ("matplotlib", "scipy", "pandas", "IPython", "jupyter", "notebook", "pytest", "PyQt5", "PyQt6", "PySide2",
           "PySide6", "tkinter.test", "sphinx", "docutils")


def version_file(path: Path) -> Path:
    v = tuple(int(x) for x in (APP_VERSION.split(".") + ["0", "0", "0"])[:4])
    path.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={v}, prodvers={v}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0,
                    date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', {APP_AUTHOR!r}),
      StringStruct('FileDescription', {APP_TITLE + ' – ' + APP_SUBTITLE.replace('⇄', '<->')!r}),
      StringStruct('LegalCopyright', {'© ' + APP_AUTHOR + ' – ' + APP_EMAIL!r}),
      StringStruct('FileVersion', {APP_VERSION!r}),
      StringStruct('InternalName', {NAME!r}),
      StringStruct('OriginalFilename', {NAME + '.exe'!r}),
      StringStruct('ProductName', {NAME!r}),
      StringStruct('ProductVersion', {APP_VERSION!r})])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""", encoding="utf-8")
    return path


def build() -> Path:
    import PyInstaller.__main__

    ico = ensure_icon()
    work = Path(tempfile.mkdtemp(prefix="pdf2jww_build_"))
    sep = ";"                                            # Windows: nguồn;đích
    args = [
        str(HERE / "app.py"), "--noconfirm", "--clean", "--windowed", "--name", NAME,
        "--icon", str(ico), "--version-file", str(version_file(work / "version.txt")),
        "--distpath", str(DIST), "--workpath", str(work / "build"), "--specpath", str(work),
        "--collect-data", "sv_ttk", "--collect-all", "tkinterdnd2", "--collect-data", "ezdxf",
        "--collect-all", "winrt",                       # OCR của Windows (nhận lại chữ đã bị in thành nét)
        "--hidden-import", "ezdxf.addons.drawing.pymupdf",
    ]
    for f in ("app.ico", "app.png", "jww_template.jww", "README.md"):
        args += ["--add-data", f"{HERE / f}{sep}."]
    for m in EXCLUDE:
        args += ["--exclude-module", m]
    PyInstaller.__main__.run(args)
    shutil.rmtree(work, ignore_errors=True)
    out = DIST / NAME
    shutil.copy2(HERE / "README.md", out / "README.md")   # để người nhận đọc ngay cạnh file EXE
    shutil.copy2(out / f"{NAME}.exe", out / LEGACY_EXE)    # tên cũ: máy ≤ v2.2 tự cập nhật được, lối tắt cũ vẫn chạy
    tkdnd = out / "_internal" / "tkinterdnd2" / "tkdnd"   # chỉ giữ thư viện kéo thả cho Windows 64-bit
    for d in tkdnd.iterdir() if tkdnd.is_dir() else ():
        if d.is_dir() and not d.name.startswith("win-x64"):
            shutil.rmtree(d)
    return out


def make_zip(folder: Path) -> Path:
    z = DIST / f"{NAME}-v{APP_VERSION}-win64.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                zf.write(p, Path(NAME) / p.relative_to(folder))
    return z


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # cửa sổ lệnh tiếng Nhật (cp932)
    folder = build()
    size = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())
    z = make_zip(folder)
    print(f"EXE:  {folder / (NAME + '.exe')}  (thư mục {size / 2**20:.0f} MB)")
    print(f"ZIP:  {z}  ({z.stat().st_size / 2**20:.0f} MB)")
