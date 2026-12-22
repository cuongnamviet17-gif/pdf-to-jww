"""Đọc file môi trường Jw_cad (*.JWF) – phần thiết lập in, để in JWW ra PDF "đã cá nhân hoá" như Jw_cad mà không phải
mở từng file bằng Jw_cad rồi lưu lại.

Lấy từ JWF:
- PCOLLOR_1 … PCOLLOR_8 = đỏ xanh-lá xanh-dương  độ-dày-nét  bán-kính-điểm-thực(mm)  – màu bút in, độ dày nét in,
  điểm thực in ra có đường kính = bán kính × 2 + độ dày nét;
- S_COMM_2 ② (線描画の最大幅): 1…100 → độ dày tính bằng chấm máy in; -1…-100 → độ dày tính bằng 1/N mm;
- P_dpi (nếu có): số chấm / inch của máy in (mặc định 600).

Tích hợp sẵn (BUILTIN_KEY = "builtin"): bút in của CHECK(白赤4）.JWF – môi trường Jw_cad của người dùng – để in "đã cá
nhân hoá" mà không cần file JWF: mọi bút 2 chấm (≈ 0,08 mm), điểm thực bán kính 0,2–0,5 mm.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_DPI = 600
JW_DIRS = (Path(r"C:\JWW"), Path(r"C:\Program Files (x86)\Jw_cad"), Path(r"C:\Program Files\Jw_cad"))
BUILTIN_KEY = "builtin"
BUILTIN_NAME = "CHECK(白赤4）.JWF"
BUILTIN_PENS = {          # PCOLLOR_1–8 của CHECK(白赤4）.JWF: r g b, độ dày (chấm), bán kính điểm thực (mm)
    1: (0, 255, 255, 2.0, 0.2), 2: (0, 0, 0, 2.0, 0.3), 3: (0, 255, 0, 2.0, 0.4), 4: (255, 255, 0, 2.0, 0.5),
    5: (255, 0, 255, 2.0, 0.5), 6: (0, 0, 255, 2.0, 0.5), 7: (0, 128, 128, 2.0, 0.5), 8: (255, 0, 0, 2.0, 0.5),
}


@dataclass
class PrintSetup:
    path: Path
    pens: dict = field(default_factory=dict)     # bút 1–8 -> (r, g, b 0–255, độ dày, bán kính điểm thực mm)
    max_width: int = 100                         # S_COMM_2 ②
    dpi: int = DEFAULT_DPI
    builtin: bool = False                        # bút in tích hợp sẵn trong phần mềm (không đọc từ file)

    def unit_mm(self) -> float:
        """mm cho một đơn vị độ dày nét."""
        return width_unit_mm(self.max_width, self.dpi) or 25.4 / self.dpi

    def width_mm(self, pen: int) -> float | None:
        p = self.pens.get(pen)
        return None if p is None else p[3] * self.unit_mm()

    def describe(self) -> str:
        """vd "nét in 0,08 mm (bút 1–8)" hoặc "nét in (mm): 1:0,04 2:0,08 …"."""
        ws = {i: self.width_mm(i) for i in sorted(self.pens)}
        if len({round(w, 4) for w in ws.values()}) == 1:
            return f"{_mm(next(iter(ws.values())))} mm"
        return " ".join(f"{i}:{_mm(w)}" for i, w in ws.items())


def _mm(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def width_unit_mm(max_width: int, dpi: int = DEFAULT_DPI) -> float | None:
    """mm cho một đơn vị độ dày nét theo 線描画の最大幅 (S_COMM_2 ② / header JWW); None nếu giá trị lạ."""
    if 1 <= max_width <= 100:
        return 25.4 / dpi
    if -100 <= max_width <= -1:
        return 1.0 / -max_width
    return None


def _nums(s: str) -> list[float]:
    out = []
    for tok in s.split():
        try:
            out.append(float(tok))
        except ValueError:
            break
    return out


def builtin() -> PrintSetup:
    """Bút in tích hợp sẵn: CHECK(白赤4）.JWF (S_COMM_2 ② = 100 → độ dày tính bằng chấm máy in 600 dpi)."""
    return PrintSetup(path=Path(BUILTIN_NAME), pens=dict(BUILTIN_PENS), max_width=100, dpi=DEFAULT_DPI, builtin=True)


def read_jwf(path) -> PrintSetup:
    path = Path(path)
    text = path.read_bytes().decode("cp932", "replace")
    setup = PrintSetup(path=path)
    for line in text.splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        m = re.fullmatch(r"PCOLLOR_([1-8])", key)
        if m:
            v = _nums(val)
            if len(v) >= 4:
                r, g, b = (int(min(max(x, 0), 255)) for x in v[:3])
                setup.pens[int(m.group(1))] = (r, g, b, max(v[3], 0.0), v[4] if len(v) > 4 else 0.5)
        elif key == "S_COMM_2":
            v = _nums(val)
            if len(v) >= 2:
                setup.max_width = int(v[1])
        elif key.lower() == "p_dpi":
            v = _nums(val)
            if v and v[0] in (300, 600):
                setup.dpi = int(v[0])
    if not setup.pens:
        raise ValueError("Không phải file JWF (không có thiết lập màu bút in PCOLLOR)")
    return setup


def find_jwf(folders) -> list[Path]:
    """File JWF trong các thư mục (và thư mục con "JWF" của chúng), rồi JWF của Jw_cad (C:\\JWW…)."""
    seen, out = set(), []

    def add(d: Path):
        try:
            items = sorted(p for p in d.iterdir() if p.suffix.lower() == ".jwf" and p.is_file())
        except OSError:
            return
        for p in items:
            k = str(p).lower()
            if k not in seen:
                seen.add(k)
                out.append(p)

    for d in folders:
        d = Path(d)
        add(d)
        for sub in ("JWF", "jwf"):
            if (d / sub).is_dir():
                add(d / sub)
                break
    for d in JW_DIRS:
        if d.is_dir():
            add(d)
    return out
