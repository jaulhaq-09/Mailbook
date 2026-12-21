"""Offline archive parser for .mbox (Google Takeout / Thunderbird), .eml files, and .zip exports (with zip-bomb guards)."""

from __future__ import annotations

import mailbox
import tempfile
import zipfile
from pathlib import Path

from app.services.connectors.base import (
    ParsedEmail,
    parse_eml_bytes,
    parse_rfc822_message,
)

MAX_ZIP_ENTRY_BYTES = 50 * 1024 * 1024
MAX_ZIP_TOTAL_BYTES = 200 * 1024 * 1024


def parse_uploaded_archive(filename: str, content: bytes, limit: int = 120) -> list[ParsedEmail]:
    lower = filename.lower()
    if lower.endswith(".eml"):
        return [parse_eml_bytes(content, fallback_id=f"eml-{filename}")]

    if lower.endswith(".mbox"):
        with tempfile.NamedTemporaryFile(suffix=".mbox", delete=False) as tmp:
            tmp.write(content)
            tmp_path = Path(tmp.name)
        try:
            mbox = mailbox.mbox(str(tmp_path))
            items: list[ParsedEmail] = []
            total = len(mbox)
            start = max(0, total - limit)
            for idx in range(total - 1, start - 1, -1):
                msg = mbox[idx]
                items.append(parse_rfc822_message(msg, fallback_id=f"mbox-{idx}"))
            mbox.close()
            return items
        finally:
            tmp_path.unlink(missing_ok=True)

    if lower.endswith(".zip"):
        items: list[ParsedEmail] = []
        total_extracted = 0
        with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
            tmp.write(content)
            tmp_path = Path(tmp.name)
        try:
            with zipfile.ZipFile(tmp_path, "r") as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    if info.file_size > MAX_ZIP_ENTRY_BYTES:
                        continue
                    if total_extracted + info.file_size > MAX_ZIP_TOTAL_BYTES:
                        break
                    name = info.filename
                    if name.lower().endswith(".eml") and len(items) < limit:
                        total_extracted += info.file_size
                        items.append(parse_eml_bytes(zf.read(info), fallback_id=f"zip-{name}"))
                    elif name.lower().endswith(".mbox") and len(items) < limit:
                        total_extracted += info.file_size
                        items.extend(parse_uploaded_archive(Path(name).name, zf.read(info), limit=limit - len(items)))
            return items
        finally:
            tmp_path.unlink(missing_ok=True)

    raise ValueError("Unsupported file format. Upload a .mbox, .eml, or .zip mail export.")
