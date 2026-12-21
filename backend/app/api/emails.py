"""Brief, Smart Buckets, Waiting-On Tracker, Inbox Zero Cleaner (with Undo), Ask Inbox Q&A, and PDF Export."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response

from app.api.deps import CurrentUser, Svc
from app.schemas import (
    AskInboxRequest,
    BulkArchiveRequest,
    DraftReplyRequest,
    EmailPatchRequest,
    SenderArchiveRequest,
    SendReplyRequest,
    TaskCreateRequest,
    TaskPatchRequest,
    UndoArchiveRequest,
)
from app.services.digest_pdf import build_digest_pdf

router = APIRouter(tags=["inbox"])


@router.get("/brief")
async def get_brief(
    user: CurrentUser,
    svc: Svc,
    account_id: str | None = Query(default=None),
) -> dict[str, Any]:
    return await svc.inbox.get_brief(user.id, account_id=account_id)


@router.get("/emails")
async def list_emails(
    user: CurrentUser,
    svc: Svc,
    bucket: str | None = Query(default=None),
    q: str | None = Query(default=None),
    unread_only: bool = Query(default=False),
    include_archived: bool = Query(default=False),
    account_id: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    return await svc.inbox.list_emails(
        user.id,
        bucket=bucket,
        q=q,
        unread_only=unread_only,
        include_archived=include_archived,
        account_id=account_id,
    )


@router.get("/waiting-on")
async def list_waiting_on(user: CurrentUser, svc: Svc) -> list[dict[str, Any]]:
    """Returns sent emails awaiting a reply from the recipient."""
    return await svc.inbox.list_waiting_on(user.id)


@router.get("/cleaner/senders")
async def list_noisy_senders(user: CurrentUser, svc: Svc) -> list[dict[str, Any]]:
    """Groups automated/bulk senders ranked by volume for FOMO-free Inbox Zero cleanup."""
    return await svc.inbox.list_noisy_senders(user.id)


@router.post("/cleaner/sender-archive")
async def archive_sender(body: SenderArchiveRequest, user: CurrentUser, svc: Svc) -> dict[str, Any]:
    return await svc.inbox.archive_sender(user.id, body.sender_email)


@router.post("/cleaner/undo-archive")
async def undo_archive(body: UndoArchiveRequest, user: CurrentUser, svc: Svc) -> dict[str, int]:
    restored = await svc.inbox.undo_archive_batch(user.id, body.batch_id)
    return {"restored": restored}


@router.get("/emails/{email_id}")
async def get_email(email_id: str, user: CurrentUser, svc: Svc) -> dict[str, Any]:
    item = await svc.inbox.get_email_detail(user.id, email_id)
    if not item:
        raise HTTPException(status_code=404, detail="Email not found.")
    return item


@router.patch("/emails/{email_id}")
async def patch_email(email_id: str, body: EmailPatchRequest, user: CurrentUser, svc: Svc) -> dict[str, Any]:
    item = await svc.inbox.patch_email(user.id, email_id, body.model_dump(exclude_none=True))
    if not item:
        raise HTTPException(status_code=404, detail="Email not found.")
    return item


@router.post("/emails/bulk-archive")
async def bulk_archive(body: BulkArchiveRequest, user: CurrentUser, svc: Svc) -> dict[str, Any]:
    return await svc.inbox.bulk_archive(user.id, body.bucket, body.older_than_days)


@router.post("/emails/{email_id}/draft-reply")
async def draft_reply(email_id: str, body: DraftReplyRequest, user: CurrentUser, svc: Svc) -> dict[str, str]:
    item = await svc.inbox.get_email_detail(user.id, email_id)
    if not item:
        raise HTTPException(status_code=404, detail="Email not found.")
    target_person = (
        item["recipient_email"]
        if item["direction"] == "sent" and item["recipient_email"]
        else (item["sender_name"] or item["sender_email"])
    )
    draft = await svc.triage.draft_reply(
        user_name=user.name or user.email,
        sender_name=target_person,
        subject=item["subject"],
        body_text=item["body_text"],
        tone=body.tone,
        extra_instructions=body.extra_instructions,
        allow_ai=not user.strict_local_privacy,
    )
    return {"draft": draft}


@router.post("/emails/{email_id}/send-reply")
async def send_reply(email_id: str, body: SendReplyRequest, user: CurrentUser, svc: Svc) -> dict[str, Any]:
    try:
        return await svc.inbox.send_reply(user.id, email_id, body.body)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to send reply: {exc}") from exc


@router.get("/tasks")
async def list_tasks(user: CurrentUser, svc: Svc) -> list[dict[str, Any]]:
    return await svc.inbox.list_tasks(user.id)


@router.post("/tasks")
async def create_task(body: TaskCreateRequest, user: CurrentUser, svc: Svc) -> dict[str, Any]:
    return await svc.inbox.create_task(user.id, body.title, body.due_text, body.email_id)


@router.patch("/tasks/{task_id}")
async def patch_task(task_id: str, body: TaskPatchRequest, user: CurrentUser, svc: Svc) -> dict[str, Any]:
    task = await svc.inbox.patch_task(user.id, task_id, body.status)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found.")
    return task


@router.delete("/tasks/{task_id}")
async def delete_task(task_id: str, user: CurrentUser, svc: Svc) -> dict[str, bool]:
    deleted = await svc.inbox.delete_task(user.id, task_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Task not found.")
    return {"ok": True}


@router.post("/ask")
async def ask_inbox(body: AskInboxRequest, user: CurrentUser, svc: Svc) -> dict[str, Any]:
    return await svc.inbox.ask_inbox(user.id, body.question, allow_ai=not user.strict_local_privacy)


@router.post("/reanalyze")
async def reanalyze_inbox(user: CurrentUser, svc: Svc) -> dict[str, int]:
    updated = await svc.inbox.reanalyze_all(user)
    return {"updated": updated}


@router.get("/digest/pdf")
async def download_digest_pdf(user: CurrentUser, svc: Svc) -> Response:
    brief = await svc.inbox.get_brief(user.id)
    emails = await svc.inbox.list_emails(user.id, limit=50)
    pdf_bytes = build_digest_pdf(user.name or user.email, brief, emails)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="MailBook-Action-Brief.pdf"'},
    )
