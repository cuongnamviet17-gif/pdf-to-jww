"""Dấu đã lưu: các con dấu người dùng tự tạo (dấu tên クオン, 承認 / 日付印, khung chữ, chữ chìm…) để dùng lại –
chung cho PDF ▸ Công cụ PDF ▸ Đóng dấu, cửa sổ Ghi chú / đánh dấu và dòng lệnh (--stamp-pdf TÊN_DẤU_ĐÃ_LƯU).

Lưu ở %APPDATA%\\PDF2JWW\\stamps.json (cạnh settings.json), mỗi dấu một mục:
{"name", "kind", "text", "date", "bottom", "size", "color" (#rrggbb), "opacity" (0–1)} (+ "data": PDF của dấu Excel,
base64).
date "{today}" = ngày hôm nay lúc dùng (dấu ngày được lưu khi đang để ngày hôm nay).
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path

import pdf_edit

FILE = Path(os.environ.get("APPDATA") or Path.home()) / "PDF2JWW" / "stamps.json"
TODAY = "{today}"
KINDS = ("date", "box", "name", "name_h", "watermark", "excel")


def to_hex(color) -> str:
    r, g, b = pdf_edit.rgb_of(color)
    return "#%02x%02x%02x" % tuple(min(max(round(v * 255), 0), 255) for v in (r, g, b))


def load() -> list[dict]:
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [d for d in (data if isinstance(data, list) else [])
            if isinstance(d, dict) and str(d.get("name", "")).strip() and d.get("kind") in KINDS]


def names() -> list[str]:
    return [d["name"] for d in load()]


def get(name: str) -> dict | None:
    """Dấu đã lưu tên name (ngày "{today}" đổi thành ngày hôm nay), None nếu không có."""
    d = next((d for d in load() if d["name"] == name), None)
    if d is None:
        return None
    d = dict(d)
    if d.get("date") == TODAY:
        d["date"] = pdf_edit.today()
    if d.get("data"):
        try:
            d["data"] = base64.b64decode(d["data"])
        except ValueError:
            d.pop("data")
    return d


def _store(items: list[dict]) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_name(FILE.name + ".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, FILE)


def put(name: str, *, kind: str, text: str, date: str = "", bottom: str = "", size: float = 14.0,
        color="red", opacity: float = 1.0, data: bytes | None = None) -> bool:
    """Lưu dấu (ghi đè dấu cùng tên). Trả về True nếu là dấu mới."""
    name = name.strip()
    if not name:
        raise ValueError("name")
    if kind not in KINDS:
        raise ValueError(kind)
    d = dict(name=name, kind=kind, text=text, date=TODAY if date and date == pdf_edit.today() else date,
             bottom=bottom, size=float(size), color=to_hex(color), opacity=float(opacity))
    if data:
        d["data"] = base64.b64encode(bytes(data)).decode("ascii")
    items = load()
    i = next((k for k, x in enumerate(items) if x["name"] == name), None)
    if i is None:
        items.append(d)
    else:
        items[i] = d
    _store(items)
    return i is None


def delete(name: str) -> bool:
    items = load()
    keep = [d for d in items if d["name"] != name]
    if len(keep) == len(items):
        return False
    _store(keep)
    return True
