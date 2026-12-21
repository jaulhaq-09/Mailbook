"""Universal IMAP/SMTP Connector with domain auto-detection, UID batch syncing, and 2-way read/archive actions."""

from __future__ import annotations

import asyncio
import contextlib
import email
import imaplib
import smtplib
from email.message import EmailMessage as MimeEmailMessage
from typing import Any

from app.services.connectors.base import ParsedEmail, parse_rfc822_message

KNOWN_HOSTS: dict[str, tuple[str, int, str, int]] = {
    "gmail.com": ("imap.gmail.com", 993, "smtp.gmail.com", 587),
    "googlemail.com": ("imap.gmail.com", 993, "smtp.gmail.com", 587),
    "outlook.com": ("outlook.office365.com", 993, "smtp.office365.com", 587),
    "hotmail.com": ("outlook.office365.com", 993, "smtp.office365.com", 587),
    "live.com": ("outlook.office365.com", 993, "smtp.office365.com", 587),
    "yahoo.com": ("imap.mail.yahoo.com", 993, "smtp.mail.yahoo.com", 587),
    "zoho.com": ("imap.zoho.com", 993, "smtp.zoho.com", 587),
    "zohomail.in": ("imap.zoho.in", 993, "smtp.zoho.in", 587),
    "icloud.com": ("imap.mail.me.com", 993, "smtp.mail.me.com", 587),
    "fastmail.com": ("imap.fastmail.com", 993, "smtp.fastmail.com", 587),
}


def resolve_mail_hosts(email_address: str, imap_host: str | None = None, smtp_host: str | None = None) -> tuple[str, str]:
    domain = email_address.strip().lower().split("@")[-1]
    if domain in KNOWN_HOSTS:
        d_imap, _, d_smtp, _ = KNOWN_HOSTS[domain]
        return imap_host or d_imap, smtp_host or d_smtp
    resolved_imap = imap_host or f"imap.{domain}"
    resolved_smtp = smtp_host or resolved_imap.replace("imap.", "smtp.", 1)
    return resolved_imap, resolved_smtp


def normalize_imap_password(imap_host: str, password: str) -> str:
    """Strip copy-pasted spaces from 16-character Gmail App Passwords."""
    stripped = password.replace(" ", "")
    if "gmail" in imap_host.lower() and len(stripped) == 16 and " " in password:
        return stripped
    return password


def friendly_imap_error(imap_host: str, password: str, exc: Exception) -> str:
    """Convert raw imaplib byte errors into clear human-readable guidance."""
    raw = str(exc).replace("b'", "").replace("'", "")
    low = raw.lower()
    if any(tok in low for tok in ("authenticationfailed", "invalid credentials", "login failed", "authenticate")):
        if "gmail" in imap_host.lower():
            if len(password.replace(" ", "")) != 16:
                return (
                    "Gmail does not allow your regular Google password here. "
                    "Click 'Continue with Google' above, or enter a 16-character Google App Password."
                )
            return (
                "Incorrect Gmail address or App Password. Double-check your 16-character App Password, "
                "or click 'Continue with Google' above."
            )
        if any(d in imap_host.lower() for d in ("office365", "outlook", "yahoo")):
            return (
                f"Incorrect email or password for {imap_host}. If 2-Step Verification is enabled, "
                "create an App Password in your account security settings."
            )
        return "Incorrect email address or password. Please verify your credentials and try again."
    if any(tok in low for tok in ("getaddrinfo", "timed out", "connection refused", "unreachable", "errno")):
        return f"Could not connect to mail server ({imap_host}). Please check the domain or Custom Server settings."
    return f"Could not sign in via {imap_host}: {raw}"


def _fetch_folder_uids(conn: imaplib.IMAP4_SSL, folder: str, limit: int, offset: int, direction: str) -> tuple[list[ParsedEmail], int]:
    status, _ = conn.select(folder, readonly=True)
    if status != "OK":
        return [], 0
    status, data = conn.uid("search", None, "ALL")
    if status != "OK" or not data or not data[0]:
        return [], 0

    all_uids = data[0].split()
    total = len(all_uids)
    # Newest messages are at the end; slice backwards using offset & limit
    end = max(0, total - offset)
    start = max(0, end - limit)
    slice_uids = all_uids[start:end]
    slice_uids.reverse()

    results: list[ParsedEmail] = []
    for uid_bytes in slice_uids:
        uid_str = uid_bytes.decode("ascii", errors="ignore")
        res_status, msg_data = conn.uid("fetch", uid_str, "(RFC822 FLAGS)")
        if res_status != "OK" or not msg_data:
            continue
        raw_bytes: bytes | None = None
        is_read = direction == "sent"
        for part in msg_data:
            if isinstance(part, tuple):
                meta = part[0].decode("utf-8", errors="ignore")
                if "\\Seen" in meta:
                    is_read = True
                raw_bytes = part[1]
        if not raw_bytes:
            continue
        msg = email.message_from_bytes(raw_bytes)
        results.append(
            parse_rfc822_message(
                msg,
                fallback_id=f"imap-{folder}-{uid_str}",
                is_read=is_read,
                uid=uid_str,
                direction=direction,
            )
        )
    return results, total


def _fetch_batch_sync(creds: dict[str, Any], limit: int, offset: int = 0, include_sent: bool = True) -> tuple[list[ParsedEmail], int]:
    host = creds["imap_host"]
    port = int(creds.get("imap_port", 993))
    user = creds["email_address"]
    password = creds["password"]

    conn = imaplib.IMAP4_SSL(host, port)
    try:
        conn.login(user, password)
        inbox_msgs, total_inbox = _fetch_folder_uids(conn, "INBOX", limit=limit, offset=offset, direction="incoming")
        if include_sent and offset == 0:
            for sent_name in ("[Gmail]/Sent Mail", "Sent", "Sent Items", "INBOX.Sent"):
                sent_msgs, _ = _fetch_folder_uids(conn, f'"{sent_name}"' if " " in sent_name else sent_name, limit=15, offset=0, direction="sent")
                if sent_msgs:
                    inbox_msgs.extend(sent_msgs)
                    break
        return inbox_msgs, total_inbox
    finally:
        with contextlib.suppress(Exception):
            conn.logout()


async def test_imap_connection(creds: dict[str, Any]) -> None:
    def _verify() -> None:
        conn = imaplib.IMAP4_SSL(creds["imap_host"], int(creds.get("imap_port", 993)))
        try:
            conn.login(creds["email_address"], creds["password"])
        finally:
            with contextlib.suppress(Exception):
                conn.logout()

    await asyncio.to_thread(_verify)


async def fetch_imap_messages(
    creds: dict[str, Any], limit: int = 30, offset: int = 0, include_sent: bool = True
) -> tuple[list[ParsedEmail], int]:
    return await asyncio.to_thread(_fetch_batch_sync, creds, limit, offset, include_sent)


async def imap_mark_read(creds: dict[str, Any], uids: list[str], mark_read: bool = True) -> None:
    valid = [u for u in uids if u]
    if not valid:
        return

    def _run() -> None:
        conn = imaplib.IMAP4_SSL(creds["imap_host"], int(creds.get("imap_port", 993)))
        try:
            conn.login(creds["email_address"], creds["password"])
            conn.select("INBOX")
            op = "+FLAGS" if mark_read else "-FLAGS"
            conn.uid("store", ",".join(valid), op, r"(\Seen)")
        finally:
            with contextlib.suppress(Exception):
                conn.logout()

    await asyncio.to_thread(_run)


async def imap_archive(creds: dict[str, Any], uids: list[str]) -> None:
    valid = [u for u in uids if u]
    if not valid:
        return

    def _run() -> None:
        conn = imaplib.IMAP4_SSL(creds["imap_host"], int(creds.get("imap_port", 993)))
        try:
            conn.login(creds["email_address"], creds["password"])
            conn.select("INBOX")
            uid_set = ",".join(valid)
            conn.uid("store", uid_set, "+FLAGS", r"(\Seen)")
            # On Gmail IMAP removing from INBOX simply deletes from INBOX (stays in All Mail);
            # on standard IMAP copy to Archive first if folder exists
            if "gmail" not in creds["imap_host"].lower():
                for folder in ("Archive", "INBOX.Archive"):
                    st, _ = conn.uid("copy", uid_set, folder)
                    if st == "OK":
                        conn.uid("store", uid_set, "+FLAGS", r"(\Deleted)")
                        conn.expunge()
                        break
            else:
                conn.uid("store", uid_set, "+FLAGS", r"(\Deleted)")
                conn.expunge()
        finally:
            with contextlib.suppress(Exception):
                conn.logout()

    await asyncio.to_thread(_run)


async def send_imap_reply(creds: dict[str, Any], to_email: str, subject: str, body_text: str) -> None:
    def _send() -> None:
        smtp_host = creds.get("smtp_host") or creds["imap_host"].replace("imap.", "smtp.", 1)
        smtp_port = int(creds.get("smtp_port", 587))
        msg = MimeEmailMessage()
        msg["From"] = creds["email_address"]
        msg["To"] = to_email
        msg["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
        msg.set_content(body_text)

        with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
            server.starttls()
            server.login(creds["email_address"], creds["password"])
            server.send_message(msg)

    await asyncio.to_thread(_send)
