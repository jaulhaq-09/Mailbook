"""Shared parsed email representation, MIME decoding, unsubscribe extraction, and spy-pixel detection."""

from __future__ import annotations

import email
import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.header import decode_header
from email.message import Message
from email.utils import getaddresses, parsedate_to_datetime

from app.services.attachments import extract_attachment_text

TAG_RE = re.compile(r"<[^>]+>")
SCRIPT_STYLE_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
UNSUB_URL_RE = re.compile(r"<(https?://[^>]+)>", re.IGNORECASE)
UNSUB_MAILTO_RE = re.compile(r"<(mailto:[^>]+)>", re.IGNORECASE)

# Spy-pixel / read-receipt beacon detection patterns in HTML emails
IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
PIXEL_DIM_RE = re.compile(r"""(?:width|height)\s*=\s*["']?\s*(?:0|1)\s*(?:px)?["']?""", re.IGNORECASE)
TRACKER_SRC_RE = re.compile(
    r"(?:/wf/open|/track/open|/t/open|mailtrack|mixmax|hubspot|salesforce|yesware|streak\.com|mandrillapp\.com/track|list-manage\.com/track/open)",
    re.IGNORECASE,
)


@dataclass
class ParsedEmail:
    external_id: str
    thread_id: str
    sender_name: str
    sender_email: str
    subject: str
    snippet: str
    body_text: str
    uid: str = ""
    direction: str = "incoming"  # incoming | sent
    recipient_email: str = ""
    attachment_names: list[str] = field(default_factory=list)
    attachment_text: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    unsubscribe_url: str = ""
    trackers_blocked: int = 0
    received_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    is_read: bool = False


def decode_mime_str(value: str | None) -> str:
    if not value:
        return ""
    parts: list[str] = []
    for chunk, encoding in decode_header(value):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(encoding or "utf-8", errors="replace"))
        else:
            parts.append(chunk)
    return "".join(parts).strip()


def extract_unsubscribe_url(header_val: str) -> str:
    if not header_val:
        return ""
    m_http = UNSUB_URL_RE.search(header_val)
    if m_http:
        return m_http.group(1).strip()[:980]
    m_mail = UNSUB_MAILTO_RE.search(header_val)
    if m_mail:
        return m_mail.group(1).strip()[:980]
    return ""


def inspect_and_strip_trackers(raw_html: str) -> int:
    """Count hidden 1x1 tracking pixels / read-receipt beacons inside HTML email bodies."""
    if not raw_html:
        return 0
    count = 0
    for match in IMG_TAG_RE.finditer(raw_html):
        tag = match.group(0)
        if PIXEL_DIM_RE.search(tag) or TRACKER_SRC_RE.search(tag):
            count += 1
    return count


def html_to_text(raw_html: str) -> str:
    cleaned = SCRIPT_STYLE_RE.sub(" ", raw_html)
    cleaned = re.sub(r"<(br|p|div|li|tr)[^>]*>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = TAG_RE.sub(" ", cleaned)
    cleaned = html.unescape(cleaned)
    lines = [" ".join(line.split()) for line in cleaned.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def parse_email_date(raw_date: str | None) -> datetime:
    if not raw_date:
        return datetime.now(timezone.utc)
    try:
        dt = parsedate_to_datetime(raw_date)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return datetime.now(timezone.utc)


def parse_rfc822_message(
    msg: Message,
    fallback_id: str,
    is_read: bool = False,
    uid: str = "",
    direction: str = "incoming",
) -> ParsedEmail:
    subject = decode_mime_str(msg.get("Subject")) or "(No Subject)"
    from_raw = decode_mime_str(msg.get("From"))
    to_raw = decode_mime_str(msg.get("To"))
    addrs = getaddresses([from_raw])
    to_addrs = getaddresses([to_raw])
    sender_name = addrs[0][0].strip() if addrs and addrs[0][0] else ""
    sender_email = addrs[0][1].strip().lower() if addrs and addrs[0][1] else from_raw
    recipient_email = to_addrs[0][1].strip().lower() if to_addrs and to_addrs[0][1] else to_raw

    msg_id = (msg.get("Message-ID") or fallback_id).strip("<> ")[:240]
    thread_id = (msg.get("Thread-Index") or msg.get("In-Reply-To") or msg.get("References") or msg_id).strip("<> ").split()[0][:240]
    received_at = parse_email_date(msg.get("Date"))

    unsub_hdr = decode_mime_str(msg.get("List-Unsubscribe"))
    headers = {
        "list-unsubscribe": unsub_hdr,
        "precedence": decode_mime_str(msg.get("Precedence")),
    }
    unsubscribe_url = extract_unsubscribe_url(unsub_hdr)

    plain_parts: list[str] = []
    html_parts: list[str] = []
    att_names: list[str] = []
    att_texts: list[str] = []

    if msg.is_multipart():
        for part in msg.walk():
            cdisp = (part.get("Content-Disposition") or "").lower()
            ctype = (part.get_content_type() or "").lower()
            fname = decode_mime_str(part.get_filename())
            payload = part.get_payload(decode=True)
            if fname or "attachment" in cdisp:
                name = fname or "attachment"
                att_names.append(name)
                if payload:
                    extracted = extract_attachment_text(name, payload)
                    if extracted:
                        att_texts.append(f"[{name}]\n{extracted}")
                continue
            if not payload:
                continue
            charset = part.get_content_charset() or "utf-8"
            decoded = payload.decode(charset, errors="replace")
            if ctype == "text/plain":
                plain_parts.append(decoded)
            elif ctype == "text/html":
                html_parts.append(decoded)
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            decoded = payload.decode(charset, errors="replace")
            if msg.get_content_type() == "text/html":
                html_parts.append(decoded)
            else:
                plain_parts.append(decoded)

    raw_html_joined = "\n".join(html_parts)
    trackers_blocked = inspect_and_strip_trackers(raw_html_joined)

    body_text = "\n".join(plain_parts).strip()
    if not body_text and raw_html_joined:
        body_text = html_to_text(raw_html_joined)
    snippet = " ".join(body_text.split())[:300]

    return ParsedEmail(
        external_id=msg_id,
        thread_id=thread_id,
        sender_name=sender_name,
        sender_email=sender_email,
        recipient_email=recipient_email,
        subject=subject,
        snippet=snippet,
        body_text=body_text[:25000],
        uid=uid,
        direction=direction,
        attachment_names=att_names,
        attachment_text="\n\n".join(att_texts)[:12000],
        headers=headers,
        unsubscribe_url=unsubscribe_url,
        trackers_blocked=trackers_blocked,
        received_at=received_at,
        is_read=is_read,
    )


def parse_eml_bytes(raw_bytes: bytes, fallback_id: str) -> ParsedEmail:
    msg = email.message_from_bytes(raw_bytes)
    return parse_rfc822_message(msg, fallback_id=fallback_id)
