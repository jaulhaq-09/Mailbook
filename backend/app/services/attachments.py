"""Attachment text extraction (PDF circulars, schedules, text files) using PyMuPDF."""

from __future__ import annotations

import logging

import pymupdf

log = logging.getLogger("mailbook.attachments")
MAX_ATTACHMENT_TEXT = 12000


def extract_attachment_text(filename: str, content: bytes) -> str:
    """Extract readable text from PDF or plain-text email attachments."""
    lower = filename.lower()
    if lower.endswith(".pdf"):
        return _extract_pdf_text(content)
    if lower.endswith((".txt", ".csv", ".md", ".ics")):
        try:
            return content.decode("utf-8", errors="replace")[:MAX_ATTACHMENT_TEXT].strip()
        except Exception:
            return ""
    return ""


def _extract_pdf_text(content: bytes) -> str:
    if not content:
        return ""
    try:
        doc = pymupdf.open(stream=content, filetype="pdf")
        chunks: list[str] = []
        total_len = 0
        for page in doc:
            text = page.get_text("text").strip()
            if text:
                chunks.append(text)
                total_len += len(text)
            if total_len >= MAX_ATTACHMENT_TEXT:
                break
        doc.close()
        return "\n\n".join(chunks)[:MAX_ATTACHMENT_TEXT].strip()
    except Exception as exc:
        log.warning("Failed to parse PDF attachment: %s", exc)
        return ""
