"""Google Gmail OAuth 2.0 + Async REST API Connector (batched cursor sync, PDF attachments, tracker stripping, 2-way actions)."""

from __future__ import annotations

import base64
import logging
from datetime import datetime, timezone
from email.message import EmailMessage as MimeEmailMessage
from email.utils import getaddresses
from typing import Any
from urllib.parse import urlencode

import httpx

from app.config import Settings
from app.services.attachments import extract_attachment_text
from app.services.connectors.base import (
    ParsedEmail,
    extract_unsubscribe_url,
    html_to_text,
    inspect_and_strip_trackers,
    parse_email_date,
)

log = logging.getLogger("mailbook.gmail")

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"
SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
]


def is_gmail_configured(settings: Settings) -> bool:
    return bool(settings.google_client_id and settings.google_client_secret)


def build_oauth_url(settings: Settings, state: str) -> str:
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


async def exchange_code(settings: Settings, code: str) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        res = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        res.raise_for_status()
        tokens = res.json()

        profile_res = await client.get(
            "https://www.googleapis.com/oauth2/v2/userinfo",
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        )
        profile = profile_res.json() if profile_res.is_success else {}

    return {
        "access_token": tokens["access_token"],
        "refresh_token": tokens.get("refresh_token", ""),
        "email": profile.get("email", "gmail-user@gmail.com"),
        "name": profile.get("name", ""),
    }


async def refresh_access_token(settings: Settings, creds: dict[str, Any]) -> dict[str, Any]:
    refresh_token = creds.get("refresh_token")
    if not refresh_token:
        return creds
    async with httpx.AsyncClient(timeout=15.0) as client:
        res = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        if res.is_success:
            data = res.json()
            creds = {**creds, "access_token": data["access_token"]}
    return creds


def _b64_decode(data: str) -> bytes:
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _walk_gmail_parts(
    payload: dict[str, Any],
    plain: list[str],
    html_parts: list[str],
    att_refs: list[tuple[str, str]],
) -> None:
    mime = (payload.get("mimeType") or "").lower()
    fname = payload.get("filename") or ""
    body = payload.get("body") or {}

    if fname and body.get("attachmentId"):
        att_refs.append((fname, body["attachmentId"]))
    elif body.get("data"):
        text = _b64_decode(body["data"]).decode("utf-8", errors="replace")
        if mime == "text/plain":
            plain.append(text)
        elif mime == "text/html":
            html_parts.append(text)

    for sub in payload.get("parts") or []:
        _walk_gmail_parts(sub, plain, html_parts, att_refs)


async def fetch_gmail_messages(
    settings: Settings,
    creds: dict[str, Any],
    max_results: int = 30,
    page_token: str | None = None,
    query: str = "in:inbox OR in:sent",
) -> tuple[list[ParsedEmail], dict[str, Any], str | None, int]:
    """Fetch a batch of messages + PDF attachments via Gmail REST API."""
    async with httpx.AsyncClient(timeout=20.0) as client:
        headers = {"Authorization": f"Bearer {creds['access_token']}"}
        params: dict[str, Any] = {"maxResults": max_results, "q": query}
        if page_token:
            params["pageToken"] = page_token
        list_res = await client.get(f"{GMAIL_API}/messages", headers=headers, params=params)
        if list_res.status_code == 401 and creds.get("refresh_token"):
            creds = await refresh_access_token(settings, creds)
            headers = {"Authorization": f"Bearer {creds['access_token']}"}
            list_res = await client.get(f"{GMAIL_API}/messages", headers=headers, params=params)
        list_res.raise_for_status()
        list_json = list_res.json()
        msg_refs = list_json.get("messages") or []
        next_token = list_json.get("nextPageToken")
        total_est = int(list_json.get("resultSizeEstimate") or len(msg_refs))

        my_email = (creds.get("email") or "").lower()
        parsed: list[ParsedEmail] = []
        for ref in msg_refs:
            msg_id = ref["id"]
            detail_res = await client.get(f"{GMAIL_API}/messages/{msg_id}", headers=headers, params={"format": "full"})
            if not detail_res.is_success:
                continue
            item = detail_res.json()
            payload = item.get("payload") or {}
            raw_headers = {h["name"].lower(): h["value"] for h in (payload.get("headers") or [])}

            subject = raw_headers.get("subject", "(No Subject)")
            from_raw = raw_headers.get("from", "")
            to_raw = raw_headers.get("to", "")
            addrs = getaddresses([from_raw])
            to_addrs = getaddresses([to_raw])
            sender_name = addrs[0][0].strip() if addrs and addrs[0][0] else ""
            sender_email = addrs[0][1].strip().lower() if addrs and addrs[0][1] else from_raw
            recipient_email = to_addrs[0][1].strip().lower() if to_addrs and to_addrs[0][1] else to_raw

            received_at = (
                datetime.fromtimestamp(int(item["internalDate"]) / 1000, tz=timezone.utc)
                if item.get("internalDate")
                else parse_email_date(raw_headers.get("date"))
            )
            labels = set(item.get("labelIds") or [])
            is_read = "UNREAD" not in labels
            direction = "sent" if ("SENT" in labels and "INBOX" not in labels) or (my_email and sender_email == my_email) else "incoming"

            plain: list[str] = []
            html_parts: list[str] = []
            att_refs: list[tuple[str, str]] = []
            _walk_gmail_parts(payload, plain, html_parts, att_refs)

            raw_html_joined = "\n".join(html_parts)
            trackers_blocked = inspect_and_strip_trackers(raw_html_joined)

            body_text = "\n".join(plain).strip()
            if not body_text and raw_html_joined:
                body_text = html_to_text(raw_html_joined)

            att_names: list[str] = []
            att_texts: list[str] = []
            for fname, att_id in att_refs[:4]:
                att_names.append(fname)
                if fname.lower().endswith((".pdf", ".txt", ".csv", ".ics")):
                    ares = await client.get(f"{GMAIL_API}/messages/{msg_id}/attachments/{att_id}", headers=headers)
                    if ares.is_success and ares.json().get("data"):
                        raw_bytes = _b64_decode(ares.json()["data"])
                        extracted = extract_attachment_text(fname, raw_bytes)
                        if extracted:
                            att_texts.append(f"[{fname}]\n{extracted}")

            unsub_hdr = raw_headers.get("list-unsubscribe", "")
            parsed.append(
                ParsedEmail(
                    external_id=msg_id,
                    thread_id=item.get("threadId", msg_id),
                    sender_name=sender_name,
                    sender_email=sender_email,
                    recipient_email=recipient_email,
                    subject=subject,
                    snippet=item.get("snippet", "")[:300],
                    body_text=body_text[:25000],
                    direction=direction,
                    attachment_names=att_names,
                    attachment_text="\n\n".join(att_texts)[:12000],
                    headers={
                        "list-unsubscribe": unsub_hdr,
                        "precedence": raw_headers.get("precedence", ""),
                    },
                    unsubscribe_url=extract_unsubscribe_url(unsub_hdr),
                    trackers_blocked=trackers_blocked,
                    received_at=received_at,
                    is_read=is_read,
                )
            )
    return parsed, creds, next_token, total_est


async def gmail_modify_labels(
    settings: Settings,
    creds: dict[str, Any],
    message_ids: list[str],
    remove_labels: list[str] | None = None,
    add_labels: list[str] | None = None,
) -> None:
    if not message_ids or not creds.get("access_token"):
        return
    creds = await refresh_access_token(settings, creds)
    body: dict[str, Any] = {"ids": message_ids[:500]}
    if remove_labels:
        body["removeLabelIds"] = remove_labels
    if add_labels:
        body["addLabelIds"] = add_labels
    async with httpx.AsyncClient(timeout=15.0) as client:
        await client.post(
            f"{GMAIL_API}/messages/batchModify",
            headers={"Authorization": f"Bearer {creds['access_token']}"},
            json=body,
        )


async def gmail_send_reply(
    settings: Settings,
    creds: dict[str, Any],
    to_email: str,
    subject: str,
    body_text: str,
    thread_id: str,
) -> dict[str, Any]:
    creds = await refresh_access_token(settings, creds)
    mime = MimeEmailMessage()
    mime["To"] = to_email
    mime["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    mime.set_content(body_text)
    raw = base64.urlsafe_b64encode(mime.as_bytes()).decode("ascii")
    async with httpx.AsyncClient(timeout=15.0) as client:
        res = await client.post(
            f"{GMAIL_API}/messages/send",
            headers={"Authorization": f"Bearer {creds['access_token']}"},
            json={"raw": raw, "threadId": thread_id},
        )
        res.raise_for_status()
        return res.json()
