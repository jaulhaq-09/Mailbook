"""One-step email authentication, OAuth code exchange, privacy settings, data wipe, and VIP rules."""

from __future__ import annotations

import secrets
import time
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile

from app.api.deps import CurrentUser, Svc
from app.schemas import (
    EmailLoginRequest,
    OAuthExchangeRequest,
    PasswordLoginRequest,
    ProfilePatchRequest,
    RegisterRequest,
    VipRuleCreateRequest,
)
from app.services.connectors.imap import (
    friendly_imap_error,
    normalize_imap_password,
    resolve_mail_hosts_smart,
    test_imap_connection,
)

router = APIRouter(tags=["auth"])

# Short-lived one-time OAuth session handoff codes: code -> (token, created_ts)
_ONE_TIME_OAUTH_TOKENS: dict[str, tuple[str, float]] = {}


def register_oauth_handoff(token: str) -> str:
    now = time.time()
    for k in [k for k, (_, ts) in _ONE_TIME_OAUTH_TOKENS.items() if now - ts > 120]:
        _ONE_TIME_OAUTH_TOKENS.pop(k, None)
    code = secrets.token_urlsafe(24)
    _ONE_TIME_OAUTH_TOKENS[code] = (token, now)
    return code


@router.post("/auth/register")
async def register(body: RegisterRequest, svc: Svc) -> dict[str, Any]:
    """Create a MailBook user account stored in the database, ready to connect email inboxes."""
    try:
        user, token = await svc.auth.register_user(body.email, body.password, body.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"user": user.to_dict(), "token": token}


@router.post("/auth/login")
async def login(body: PasswordLoginRequest, svc: Svc) -> dict[str, Any]:
    """Sign into an existing MailBook account stored in the database."""
    try:
        user, token = await svc.auth.login_user(body.email, body.password)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    return {"user": user.to_dict(), "token": token}


@router.post("/auth/email-login")
async def email_login(body: EmailLoginRequest, svc: Svc) -> dict[str, Any]:
    """One-step verified login using real email + password/App Password (IMAP/SMTP) and immediate initial sync."""
    clean_email = body.email_address.strip().lower()
    if "@" not in clean_email:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")

    imap_host, smtp_host = await resolve_mail_hosts_smart(clean_email, body.imap_host, body.smtp_host)
    clean_password = normalize_imap_password(imap_host, body.password)
    creds = {
        "email_address": clean_email,
        "password": clean_password,
        "imap_host": imap_host,
        "imap_port": body.imap_port,
        "smtp_host": smtp_host,
        "smtp_port": body.smtp_port,
        "display_name": body.display_name or clean_email.split("@")[0],
    }

    try:
        await test_imap_connection(creds)
    except Exception as exc:
        raise HTTPException(
            status_code=401,
            detail=friendly_imap_error(imap_host, clean_password, exc, clean_email),
        ) from exc

    user, token = await svc.auth.get_or_create_email_user(
        clean_email, name=body.display_name or clean_email.split("@")[0], auth_provider="imap"
    )
    account = await svc.inbox.connect_imap(user, creds, backfill=True)
    return {"user": user.to_dict(), "token": token, "account": account}


@router.post("/auth/archive-login")
async def archive_login(
    svc: Svc,
    file: Annotated[UploadFile, File(description=".mbox, .eml, or .zip mail archive")],
    email_address: Annotated[str, Form()] = "",
) -> dict[str, Any]:
    """One-step offline session created directly from a dropped .mbox / .eml / .zip export."""
    raw = await file.read()
    max_bytes = svc.settings.max_upload_mb * 1024 * 1024
    if len(raw) > max_bytes:
        raise HTTPException(status_code=413, detail="Uploaded archive exceeds the maximum size limit.")

    identity = email_address.strip().lower()
    if not identity or "@" not in identity:
        identity = f"archive-{secrets.token_hex(4)}@local.mailbook"

    user, token = await svc.auth.get_or_create_email_user(
        identity, name=(file.filename or "Mail Archive").rsplit(".", 1)[0], auth_provider="archive"
    )
    try:
        res = await svc.inbox.ingest_uploaded_archive(user, file.filename or "archive.mbox", raw)
    except ValueError as exc:
        await svc.auth.delete_user_and_data(user.id)
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {"user": user.to_dict(), "token": token, "account": res["account"], "imported": res["imported"]}


@router.post("/auth/oauth-exchange")
async def oauth_exchange(body: OAuthExchangeRequest, svc: Svc) -> dict[str, Any]:
    entry = _ONE_TIME_OAUTH_TOKENS.pop(body.code, None)
    if not entry or time.time() - entry[1] > 120:
        raise HTTPException(status_code=400, detail="OAuth session handoff code is invalid or expired.")
    token = entry[0]
    user = await svc.auth.get_user_by_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="Session expired.")
    return {"user": user.to_dict(), "token": token}


@router.get("/auth/me")
async def me(user: CurrentUser) -> dict[str, Any]:
    return {"user": user.to_dict()}


@router.patch("/auth/profile")
async def update_profile(body: ProfilePatchRequest, user: CurrentUser, svc: Svc) -> dict[str, Any]:
    old_privacy = user.strict_local_privacy
    updated = await svc.auth.update_profile(
        user.id,
        name=body.name,
        strict_local_privacy=body.strict_local_privacy,
        digest_hour=body.digest_hour,
    )
    if body.strict_local_privacy is False and old_privacy is True:
        await svc.inbox.reanalyze_all(updated)
    return {"user": updated.to_dict()}


@router.post("/auth/logout")
async def logout(
    svc: Svc,
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, bool]:
    if authorization:
        parts = authorization.split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            await svc.auth.logout(parts[1])
    return {"ok": True}


@router.delete("/auth/me")
async def wipe_account_data(user: CurrentUser, svc: Svc) -> dict[str, bool]:
    """Disconnects all mailboxes and permanently deletes all synced emails, tasks, and encrypted credentials."""
    await svc.auth.delete_user_and_data(user.id)
    return {"ok": True}


@router.get("/rules")
async def list_rules(user: CurrentUser, svc: Svc) -> list[dict[str, Any]]:
    return await svc.auth.list_rules(user.id)


@router.post("/rules")
async def add_rule(body: VipRuleCreateRequest, user: CurrentUser, svc: Svc) -> dict[str, Any]:
    try:
        rule = await svc.auth.add_rule(user.id, body.match_pattern, body.rule_type)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    await svc.inbox.reanalyze_all(user)
    return rule


@router.delete("/rules/{rule_id}")
async def delete_rule(rule_id: str, user: CurrentUser, svc: Svc) -> dict[str, bool]:
    deleted = await svc.auth.delete_rule(user.id, rule_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Rule not found.")
    await svc.inbox.reanalyze_all(user)
    return {"ok": True}
