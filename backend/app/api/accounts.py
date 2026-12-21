"""Mail accounts endpoints: 1-step Google OAuth login, secondary IMAP/Gmail connect, archive upload, and sync."""

from __future__ import annotations

import logging
import secrets
import time
from typing import Annotated, Any

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from app.api.auth import register_oauth_handoff
from app.api.deps import CurrentUser, Svc
from app.db import User
from app.schemas import ImapConnectRequest
from app.services.connectors.gmail import build_oauth_url, exchange_code, is_gmail_configured
from app.services.connectors.imap import friendly_imap_error, normalize_imap_password, resolve_mail_hosts_smart

log = logging.getLogger("mailbook.api.accounts")
router = APIRouter(tags=["accounts"])

# Short-lived in-memory OAuth CSRF state -> (user_id_or_None_for_login, created_ts)
_OAUTH_STATES: dict[str, tuple[str | None, float]] = {}


def _prune_states() -> None:
    now = time.time()
    for k in [k for k, (_, ts) in _OAUTH_STATES.items() if now - ts > 900]:
        _OAUTH_STATES.pop(k, None)


@router.get("/accounts")
async def list_accounts(user: CurrentUser, svc: Svc) -> list[dict[str, Any]]:
    return await svc.inbox.list_accounts(user.id)


@router.post("/accounts/imap")
async def connect_imap(body: ImapConnectRequest, user: CurrentUser, svc: Svc) -> dict[str, Any]:
    data = body.model_dump()
    imap_host, _ = await resolve_mail_hosts_smart(body.email_address, body.imap_host, body.smtp_host)
    data["password"] = normalize_imap_password(imap_host, body.password)
    try:
        acc = await svc.inbox.connect_imap(user, data)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=friendly_imap_error(imap_host, data["password"], exc, body.email_address)) from exc
    return {"account": acc}


@router.post("/accounts/upload")
async def upload_archive(
    user: CurrentUser,
    svc: Svc,
    file: Annotated[UploadFile, File(description=".mbox, .eml, or .zip mail archive")],
) -> dict[str, Any]:
    max_bytes = svc.settings.max_upload_mb * 1024 * 1024
    raw = await file.read()
    if len(raw) > max_bytes:
        raise HTTPException(status_code=413, detail="Uploaded archive exceeds the maximum size limit.")
    try:
        return await svc.inbox.ingest_uploaded_archive(user, file.filename or "archive.mbox", raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/accounts/gmail/login-url")
async def gmail_login_url(svc: Svc) -> dict[str, str]:
    """Unauthenticated 1-step Google OAuth entry point from the landing / sign-in page."""
    if not is_gmail_configured(svc.settings):
        raise HTTPException(
            status_code=400,
            detail="Google OAuth keys are not set in .env yet. Use the 'Email & App Password' tab for instant Gmail login with an App Password, or configure MAILBOOK_GOOGLE_CLIENT_ID.",
        )
    _prune_states()
    state = secrets.token_urlsafe(24)
    _OAUTH_STATES[state] = (None, time.time())
    return {"url": build_oauth_url(svc.settings, state)}


@router.get("/accounts/gmail/auth-url")
async def gmail_auth_url(user: CurrentUser, svc: Svc) -> dict[str, str]:
    """Authenticated secondary Gmail mailbox link."""
    if not is_gmail_configured(svc.settings):
        raise HTTPException(
            status_code=400,
            detail="Google OAuth keys are not set in .env yet.",
        )
    _prune_states()
    state = secrets.token_urlsafe(24)
    _OAUTH_STATES[state] = (user.id, time.time())
    return {"url": build_oauth_url(svc.settings, state)}


@router.get("/accounts/gmail/callback")
async def gmail_callback(
    svc: Svc,
    code: str = Query(...),
    state: str = Query(...),
) -> RedirectResponse:
    entry = _OAUTH_STATES.pop(state, None)
    if not entry or time.time() - entry[1] > 900:
        raise HTTPException(status_code=400, detail="Invalid or expired Google OAuth state.")
    existing_user_id = entry[0]

    try:
        creds = await exchange_code(svc.settings, code)
        if existing_user_id:
            async with svc.db.sessionmaker() as session:
                user = (await session.execute(select(User).where(User.id == existing_user_id))).scalar_one_or_none()
            if not user:
                raise ValueError("User not found.")
            await svc.inbox.connect_gmail_tokens(user, creds, backfill=True)
            return RedirectResponse(url=f"{svc.settings.frontend_url}/#/?gmail_connected=1")

        # 1-step login: auto-create/load user + create session + initial sync
        user, token = await svc.auth.get_or_create_email_user(
            creds["email"], name=creds.get("name", ""), auth_provider="google"
        )
        await svc.inbox.connect_gmail_tokens(user, creds, backfill=True)
        handoff_code = register_oauth_handoff(token)
        return RedirectResponse(url=f"{svc.settings.frontend_url}/#/?oauth_code={handoff_code}")
    except Exception as exc:
        log.exception("Gmail OAuth exchange failed")
        return RedirectResponse(url=f"{svc.settings.frontend_url}/#/?gmail_error={str(exc)[:100]}")


@router.post("/accounts/{account_id}/sync")
async def sync_account(account_id: str, user: CurrentUser, svc: Svc) -> dict[str, Any]:
    try:
        added = await svc.inbox.sync_account(user, account_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Sync failed: {exc}") from exc
    return {"ok": True, "added": added}


@router.delete("/accounts/{account_id}")
async def delete_account(account_id: str, user: CurrentUser, svc: Svc) -> dict[str, bool]:
    deleted = await svc.inbox.delete_account(user.id, account_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Mail account not found.")
    return {"ok": True}
