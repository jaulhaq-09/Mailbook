"""Inbox orchestration service: batched syncing, grounded triage, two-way actions, Waiting-On tracker & Cleaner."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import selectinload

from app.config import Settings
from app.db import ActionTask, Database, EmailAnalysis, EmailMessage, MailAccount, User, VipRule
from app.services.connectors.archive import parse_uploaded_archive
from app.services.connectors.base import ParsedEmail
from app.services.connectors.gmail import fetch_gmail_messages, gmail_modify_labels, gmail_send_reply
from app.services.connectors.imap import (
    fetch_imap_messages,
    imap_archive,
    imap_mark_read,
    resolve_mail_hosts_smart,
    send_imap_reply,
    test_imap_connection,
)
from app.services.security import CredentialVault
from app.services.sync_worker import BackgroundSyncManager
from app.services.triage import QUESTION_OR_REQUEST, TriageService, parse_deadline_datetime

log = logging.getLogger("mailbook.inbox")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _serialize_email(msg: EmailMessage, account_email: str = "") -> dict[str, Any]:
    a = msg.analysis
    return {
        "id": msg.id,
        "account_id": msg.account_id,
        "account_email": account_email,
        "direction": msg.direction,
        "sender_name": msg.sender_name,
        "sender_email": msg.sender_email,
        "recipient_email": msg.recipient_email,
        "subject": msg.subject,
        "snippet": msg.snippet,
        "body_text": msg.body_text,
        "attachment_names": json.loads(msg.attachment_names_json or "[]"),
        "attachment_text": msg.attachment_text,
        "unsubscribe_url": msg.unsubscribe_url,
        "trackers_blocked": msg.trackers_blocked,
        "received_at": msg.received_at.isoformat() if msg.received_at else None,
        "is_read": msg.is_read,
        "is_archived": msg.is_archived,
        "is_starred": msg.is_starred,
        "analysis": {
            "priority_score": a.priority_score if a else 5,
            "bucket": a.bucket if a else "people",
            "tldr_bullets": json.loads(a.tldr_bullets_json or "[]") if a else [],
            "deadlines": json.loads(a.deadlines_json or "[]") if a else [],
            "action_required": a.action_required if a else "",
            "proof_quote": a.proof_quote if a else "",
            "proof_source": a.proof_source if a else "",
            "waiting_on_reply": a.waiting_on_reply if a else False,
            "suggested_reply": a.suggested_reply if a else "",
            "classified_by": a.classified_by if a else "rules",
        },
    }


class InboxService:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        vault: CredentialVault,
        triage: TriageService,
        sync_worker: BackgroundSyncManager,
    ) -> None:
        self.db = db
        self.settings = settings
        self.vault = vault
        self.triage = triage
        self.sync_worker = sync_worker

    async def list_accounts(self, user_id: str) -> list[dict[str, Any]]:
        async with self.db.sessionmaker() as session:
            rows = (
                await session.execute(
                    select(MailAccount).where(MailAccount.user_id == user_id).order_by(MailAccount.created_at.desc())
                )
            ).scalars().all()
            return [a.to_dict() for a in rows]

    async def connect_imap(self, user: User, payload: dict[str, Any], backfill: bool = True) -> dict[str, Any]:
        imap_host, smtp_host = await resolve_mail_hosts_smart(
            payload["email_address"], payload.get("imap_host"), payload.get("smtp_host")
        )
        full_creds = {
            **payload,
            "email_address": payload["email_address"].strip().lower(),
            "imap_host": imap_host,
            "smtp_host": smtp_host,
        }
        await test_imap_connection(full_creds)
        encrypted = self.vault.encrypt_dict(full_creds)

        async with self.db.sessionmaker() as session:
            existing = (
                await session.execute(
                    select(MailAccount).where(
                        MailAccount.user_id == user.id,
                        MailAccount.provider == "imap",
                        MailAccount.email_address == full_creds["email_address"],
                    )
                )
            ).scalar_one_or_none()
            if existing:
                existing.encrypted_creds = encrypted
                existing.sync_status = "ready"
                existing.sync_error = None
                acc = existing
            else:
                acc = MailAccount(
                    user_id=user.id,
                    provider="imap",
                    email_address=full_creds["email_address"],
                    display_name=payload.get("display_name") or full_creds["email_address"],
                    encrypted_creds=encrypted,
                    sync_status="ready",
                )
                session.add(acc)
            await session.commit()
            await session.refresh(acc)

        await self.sync_account(user, acc.id, initial_limit=30)
        if backfill:
            self.sync_worker.trigger_backfill(self, user, acc.id, max_batches=6)
        async with self.db.sessionmaker() as session:
            refreshed = (await session.execute(select(MailAccount).where(MailAccount.id == acc.id))).scalar_one()
            return refreshed.to_dict()

    async def connect_gmail_tokens(self, user: User, creds: dict[str, Any], backfill: bool = True) -> dict[str, Any]:
        email_addr = creds.get("email", "gmail-user@gmail.com").lower()
        encrypted = self.vault.encrypt_dict(creds)
        async with self.db.sessionmaker() as session:
            existing = (
                await session.execute(
                    select(MailAccount).where(
                        MailAccount.user_id == user.id,
                        MailAccount.provider == "gmail",
                        MailAccount.email_address == email_addr,
                    )
                )
            ).scalar_one_or_none()
            if existing:
                existing.encrypted_creds = encrypted
                existing.sync_status = "ready"
                existing.sync_error = None
                acc = existing
            else:
                acc = MailAccount(
                    user_id=user.id,
                    provider="gmail",
                    email_address=email_addr,
                    display_name=creds.get("name") or email_addr,
                    encrypted_creds=encrypted,
                    sync_status="ready",
                )
                session.add(acc)
            await session.commit()
            await session.refresh(acc)
        await self.sync_account(user, acc.id, initial_limit=30)
        if backfill:
            self.sync_worker.trigger_backfill(self, user, acc.id, max_batches=6)
        async with self.db.sessionmaker() as session:
            refreshed = (await session.execute(select(MailAccount).where(MailAccount.id == acc.id))).scalar_one()
            return refreshed.to_dict()

    async def ingest_uploaded_archive(self, user: User, filename: str, content: bytes) -> dict[str, Any]:
        parsed = parse_uploaded_archive(filename, content, limit=self.settings.sync_fetch_limit)
        async with self.db.sessionmaker() as session:
            acc = MailAccount(
                user_id=user.id,
                provider="upload",
                email_address=filename,
                display_name=f"Archive: {filename}",
                sync_status="ready",
                total_estimated=len(parsed),
                last_synced_at=utcnow(),
            )
            session.add(acc)
            await session.commit()
            await session.refresh(acc)
        count = await self._ingest_parsed_emails(user, acc.id, parsed)
        async with self.db.sessionmaker() as session:
            acc_row = (await session.execute(select(MailAccount).where(MailAccount.id == acc.id))).scalar_one()
            acc_row.synced_count = await self._count_account_emails(session, acc.id)
            await session.commit()
            await session.refresh(acc_row)
            return {"account": acc_row.to_dict(), "imported": count}

    async def _count_account_emails(self, session: Any, account_id: str) -> int:
        return int(
            (
                await session.execute(select(func.count(EmailMessage.id)).where(EmailMessage.account_id == account_id))
            ).scalar_one()
        )

    async def sync_account(self, user: User, account_id: str, initial_limit: int = 30) -> int:
        async with self.db.sessionmaker() as session:
            acc = (
                await session.execute(
                    select(MailAccount).where(MailAccount.id == account_id, MailAccount.user_id == user.id)
                )
            ).scalar_one_or_none()
            if not acc:
                raise ValueError("Mail account not found.")
            acc.sync_status = "syncing"
            acc.sync_error = None
            await session.commit()
            provider = acc.provider
            creds = self.vault.decrypt_dict(acc.encrypted_creds)

        next_cursor = ""
        total_est = 0
        try:
            if provider == "gmail":
                parsed, updated_creds, next_token, total_est = await fetch_gmail_messages(
                    self.settings, creds, max_results=initial_limit
                )
                next_cursor = next_token or ""
                async with self.db.sessionmaker() as session:
                    acc = (await session.execute(select(MailAccount).where(MailAccount.id == account_id))).scalar_one()
                    acc.encrypted_creds = self.vault.encrypt_dict(updated_creds)
                    await session.commit()
            elif provider == "imap":
                parsed, total_est = await fetch_imap_messages(creds, limit=initial_limit, offset=0, include_sent=True)
                next_cursor = str(initial_limit) if total_est > initial_limit else ""
            else:
                parsed = []

            added = await self._ingest_parsed_emails(user, account_id, parsed)
            async with self.db.sessionmaker() as session:
                acc = (await session.execute(select(MailAccount).where(MailAccount.id == account_id))).scalar_one()
                acc.sync_status = "ready"
                acc.sync_error = None
                acc.sync_cursor = next_cursor
                if total_est:
                    acc.total_estimated = total_est
                acc.synced_count = await self._count_account_emails(session, account_id)
                acc.last_synced_at = utcnow()
                await session.commit()
            if next_cursor:
                self.sync_worker.trigger_backfill(self, user, account_id, max_batches=4)
            return added
        except Exception as exc:
            log.exception("Sync failed for account %s", account_id)
            async with self.db.sessionmaker() as session:
                acc = (await session.execute(select(MailAccount).where(MailAccount.id == account_id))).scalar_one()
                acc.sync_status = "error"
                acc.sync_error = str(exc)[:400]
                await session.commit()
            raise

    async def sync_historical_batches(
        self, user: User, account_id: str, max_batches: int = 6, batch_size: int = 50
    ) -> None:
        """Backfills older inbox batches asynchronously so thousands of emails load cleanly."""
        for _ in range(max_batches):
            async with self.db.sessionmaker() as session:
                acc = (await session.execute(select(MailAccount).where(MailAccount.id == account_id))).scalar_one_or_none()
                if not acc or not acc.sync_cursor:
                    return
                provider = acc.provider
                cursor = acc.sync_cursor
                creds = self.vault.decrypt_dict(acc.encrypted_creds)
                acc.sync_status = "syncing"
                await session.commit()

            next_cursor = ""
            if provider == "gmail":
                parsed, updated_creds, next_token, total_est = await fetch_gmail_messages(
                    self.settings, creds, max_results=batch_size, page_token=cursor
                )
                next_cursor = next_token or ""
                async with self.db.sessionmaker() as session:
                    acc = (await session.execute(select(MailAccount).where(MailAccount.id == account_id))).scalar_one()
                    acc.encrypted_creds = self.vault.encrypt_dict(updated_creds)
                    await session.commit()
            elif provider == "imap":
                offset = int(cursor) if cursor.isdigit() else batch_size
                parsed, total_est = await fetch_imap_messages(creds, limit=batch_size, offset=offset, include_sent=False)
                new_offset = offset + batch_size
                next_cursor = str(new_offset) if total_est > new_offset and parsed else ""
            else:
                return

            await self._ingest_parsed_emails(user, account_id, parsed)
            async with self.db.sessionmaker() as session:
                acc = (await session.execute(select(MailAccount).where(MailAccount.id == account_id))).scalar_one_or_none()
                if not acc:
                    return
                acc.sync_cursor = next_cursor
                if total_est:
                    acc.total_estimated = total_est
                acc.synced_count = await self._count_account_emails(session, account_id)
                acc.sync_status = "ready"
                acc.last_synced_at = utcnow()
                await session.commit()

            if not next_cursor:
                return

    async def delete_account(self, user_id: str, account_id: str) -> bool:
        async with self.db.sessionmaker() as session:
            acc = (
                await session.execute(
                    select(MailAccount).where(MailAccount.id == account_id, MailAccount.user_id == user_id)
                )
            ).scalar_one_or_none()
            if not acc:
                return False
            await session.delete(acc)
            await session.commit()
            return True

    async def _ingest_parsed_emails(self, user: User, account_id: str, parsed_list: list[ParsedEmail]) -> int:
        if not parsed_list:
            return 0
        async with self.db.sessionmaker() as session:
            rules_rows = (await session.execute(select(VipRule).where(VipRule.user_id == user.id))).scalars().all()
            vip_rules = [{"match_pattern": r.match_pattern, "rule_type": r.rule_type} for r in rules_rows]
            existing_ids = set(
                (await session.execute(select(EmailMessage.external_id).where(EmailMessage.account_id == account_id)))
                .scalars()
                .all()
            )
            allow_ai = not user.strict_local_privacy

        added = 0
        for p in parsed_list:
            if p.external_id in existing_ids:
                continue

            # If incoming message arrives in an existing thread, mark older sent items as answered
            if p.direction == "incoming" and p.thread_id:
                async with self.db.sessionmaker() as session:
                    sent_ids = (
                        await session.execute(
                            select(EmailMessage.id).where(
                                EmailMessage.user_id == user.id,
                                EmailMessage.thread_id == p.thread_id,
                                EmailMessage.direction == "sent",
                            )
                        )
                    ).scalars().all()
                    if sent_ids:
                        await session.execute(
                            update(EmailAnalysis).where(EmailAnalysis.email_id.in_(sent_ids)).values(waiting_on_reply=False)
                        )
                        await session.commit()

            is_waiting = False
            if p.direction == "sent":
                is_waiting = bool(QUESTION_OR_REQUEST.search(p.body_text[:1500]))
                triage_res = None
            else:
                triage_res = await self.triage.analyze_email(
                    sender_name=p.sender_name,
                    sender_email=p.sender_email,
                    subject=p.subject,
                    body_text=p.body_text,
                    attachment_text=p.attachment_text,
                    attachment_names=p.attachment_names,
                    headers=p.headers,
                    vip_rules=vip_rules,
                    reference_dt=p.received_at,
                    allow_ai=allow_ai,
                )

            async with self.db.sessionmaker() as session:
                msg = EmailMessage(
                    user_id=user.id,
                    account_id=account_id,
                    external_id=p.external_id,
                    uid=p.uid,
                    thread_id=p.thread_id,
                    direction=p.direction,
                    sender_name=p.sender_name,
                    sender_email=p.sender_email,
                    recipient_email=p.recipient_email,
                    subject=p.subject[:495],
                    snippet=p.snippet[:595],
                    body_text=p.body_text,
                    attachment_names_json=json.dumps(p.attachment_names, ensure_ascii=False),
                    attachment_text=p.attachment_text,
                    raw_headers_json=json.dumps(p.headers, ensure_ascii=False),
                    unsubscribe_url=p.unsubscribe_url,
                    trackers_blocked=p.trackers_blocked,
                    received_at=p.received_at,
                    is_read=p.is_read,
                )
                session.add(msg)
                await session.flush()

                if p.direction == "sent":
                    session.add(
                        EmailAnalysis(
                            email_id=msg.id,
                            priority_score=6 if is_waiting else 3,
                            bucket="people",
                            tldr_bullets_json=json.dumps([p.snippet[:180] or p.subject]),
                            deadlines_json="[]",
                            action_required="Awaiting reply" if is_waiting else "",
                            proof_quote=p.snippet[:260] if is_waiting else "",
                            proof_source="Sent Email" if is_waiting else "",
                            waiting_on_reply=is_waiting,
                            suggested_reply="",
                            classified_by="rules",
                        )
                    )
                elif triage_res is not None:
                    session.add(
                        EmailAnalysis(
                            email_id=msg.id,
                            priority_score=triage_res.priority_score,
                            bucket=triage_res.bucket,
                            tldr_bullets_json=json.dumps(triage_res.tldr_bullets, ensure_ascii=False),
                            deadlines_json=json.dumps(triage_res.deadlines, ensure_ascii=False),
                            action_required=triage_res.action_required,
                            proof_quote=triage_res.proof_quote,
                            proof_source=triage_res.proof_source,
                            waiting_on_reply=False,
                            suggested_reply=triage_res.suggested_reply,
                            classified_by=triage_res.classified_by,
                        )
                    )
                    if triage_res.priority_score >= 7 and (triage_res.deadlines or triage_res.action_required):
                        due_txt = triage_res.deadlines[0]["when"] if triage_res.deadlines else ""
                        due_dt_iso = triage_res.deadlines[0].get("due_at") if triage_res.deadlines else None
                        due_dt = datetime.fromisoformat(due_dt_iso) if due_dt_iso else parse_deadline_datetime(due_txt, p.received_at)
                        if triage_res.action_required.startswith("Reply to "):
                            title = f"{triage_res.action_required} — {p.subject[:80]}"
                        else:
                            title = triage_res.action_required or p.subject[:110]
                        session.add(
                            ActionTask(
                                user_id=user.id,
                                email_id=msg.id,
                                title=title[:390],
                                due_text=due_txt[:115],
                                due_at=due_dt,
                                proof_quote=triage_res.proof_quote[:390],
                                proof_source=triage_res.proof_source[:150],
                                source="auto",
                            )
                        )
                await session.commit()
                added += 1
        return added

    async def reanalyze_all(self, user: User) -> int:
        async with self.db.sessionmaker() as session:
            rules_rows = (await session.execute(select(VipRule).where(VipRule.user_id == user.id))).scalars().all()
            vip_rules = [{"match_pattern": r.match_pattern, "rule_type": r.rule_type} for r in rules_rows]
            msgs = (
                await session.execute(
                    select(EmailMessage)
                    .options(selectinload(EmailMessage.analysis))
                    .where(
                        EmailMessage.user_id == user.id,
                        EmailMessage.is_archived.is_(False),
                        EmailMessage.direction == "incoming",
                    )
                    .limit(500)
                )
            ).scalars().all()
            await session.execute(
                delete(ActionTask).where(
                    ActionTask.user_id == user.id, ActionTask.source == "auto", ActionTask.status == "pending"
                )
            )
            await session.commit()

        updated = 0
        for m in msgs:
            headers = json.loads(m.raw_headers_json or "{}")
            att_names = json.loads(m.attachment_names_json or "[]")
            triage_res = await self.triage.analyze_email(
                sender_name=m.sender_name,
                sender_email=m.sender_email,
                subject=m.subject,
                body_text=m.body_text,
                attachment_text=m.attachment_text,
                attachment_names=att_names,
                headers=headers,
                vip_rules=vip_rules,
                reference_dt=m.received_at,
                allow_ai=not user.strict_local_privacy,
            )
            async with self.db.sessionmaker() as session:
                ana = (
                    await session.execute(select(EmailAnalysis).where(EmailAnalysis.email_id == m.id))
                ).scalar_one_or_none()
                if ana:
                    ana.priority_score = triage_res.priority_score
                    ana.bucket = triage_res.bucket
                    ana.tldr_bullets_json = json.dumps(triage_res.tldr_bullets, ensure_ascii=False)
                    ana.deadlines_json = json.dumps(triage_res.deadlines, ensure_ascii=False)
                    ana.action_required = triage_res.action_required
                    ana.proof_quote = triage_res.proof_quote
                    ana.proof_source = triage_res.proof_source
                    ana.suggested_reply = triage_res.suggested_reply
                    ana.classified_by = triage_res.classified_by
                if triage_res.priority_score >= 7 and (triage_res.deadlines or triage_res.action_required):
                    due_txt = triage_res.deadlines[0]["when"] if triage_res.deadlines else ""
                    due_dt_iso = triage_res.deadlines[0].get("due_at") if triage_res.deadlines else None
                    due_dt = datetime.fromisoformat(due_dt_iso) if due_dt_iso else parse_deadline_datetime(due_txt, m.received_at)
                    if triage_res.action_required.startswith("Reply to "):
                        title = f"{triage_res.action_required} — {m.subject[:80]}"
                    else:
                        title = triage_res.action_required or m.subject[:110]
                    session.add(
                        ActionTask(
                            user_id=user.id,
                            email_id=m.id,
                            title=title[:390],
                            due_text=due_txt[:115],
                            due_at=due_dt,
                            proof_quote=triage_res.proof_quote[:390],
                            proof_source=triage_res.proof_source[:150],
                            source="auto",
                        )
                    )
                await session.commit()
                updated += 1
        return updated

    async def get_brief(self, user_id: str, account_id: str | None = None) -> dict[str, Any]:
        async with self.db.sessionmaker() as session:
            acc_rows = (
                await session.execute(select(MailAccount.id, MailAccount.email_address).where(MailAccount.user_id == user_id))
            ).all()
            acc_map = {aid: addr for aid, addr in acc_rows}

            active_conds = [
                EmailMessage.user_id == user_id,
                EmailMessage.is_archived.is_(False),
                EmailMessage.direction == "incoming",
            ]
            tracker_conds = [EmailMessage.user_id == user_id]
            wait_conds = [EmailMessage.user_id == user_id, EmailAnalysis.waiting_on_reply.is_(True)]
            if account_id:
                active_conds.append(EmailMessage.account_id == account_id)
                tracker_conds.append(EmailMessage.account_id == account_id)
                wait_conds.append(EmailMessage.account_id == account_id)

            total_active = (
                await session.execute(select(func.count(EmailMessage.id)).where(*active_conds))
            ).scalar_one()

            trackers_total = int(
                (
                    await session.execute(
                        select(func.coalesce(func.sum(EmailMessage.trackers_blocked), 0)).where(*tracker_conds)
                    )
                ).scalar_one()
            )

            waiting_count = int(
                (
                    await session.execute(
                        select(func.count(EmailAnalysis.email_id))
                        .join(EmailMessage, EmailMessage.id == EmailAnalysis.email_id)
                        .where(*wait_conds)
                    )
                ).scalar_one()
            )

            bucket_rows = (
                await session.execute(
                    select(EmailAnalysis.bucket, func.count(EmailAnalysis.email_id))
                    .join(EmailMessage, EmailMessage.id == EmailAnalysis.email_id)
                    .where(*active_conds)
                    .group_by(EmailAnalysis.bucket)
                )
            ).all()
            counts = {b: c for b, c in bucket_rows}

            urgent_rows = (
                await session.execute(
                    select(EmailMessage)
                    .join(EmailAnalysis, EmailAnalysis.email_id == EmailMessage.id)
                    .options(selectinload(EmailMessage.analysis))
                    .where(*active_conds, EmailAnalysis.priority_score >= 7)
                    .order_by(EmailAnalysis.priority_score.desc(), EmailMessage.received_at.desc())
                    .limit(10)
                )
            ).scalars().all()

            pending_tasks = (
                await session.execute(
                    select(ActionTask)
                    .where(ActionTask.user_id == user_id, ActionTask.status == "pending")
                    .order_by(ActionTask.due_at.is_(None), ActionTask.due_at.asc(), ActionTask.created_at.desc())
                    .limit(15)
                )
            ).scalars().all()

        return {
            "total_active": total_active,
            "trackers_blocked_total": trackers_total,
            "waiting_on_count": waiting_count,
            "ai_enabled": self.triage.ai_enabled,
            "bucket_counts": {
                "urgent": counts.get("urgent", 0),
                "people": counts.get("people", 0),
                "documents": counts.get("documents", 0),
                "updates": counts.get("updates", 0),
                "noise": counts.get("noise", 0),
            },
            "must_do": [_serialize_email(m, acc_map.get(m.account_id, "")) for m in urgent_rows],
            "tasks": [t.to_dict() for t in pending_tasks],
        }

    async def list_emails(
        self,
        user_id: str,
        *,
        bucket: str | None = None,
        q: str | None = None,
        unread_only: bool = False,
        include_archived: bool = False,
        account_id: str | None = None,
        direction: str = "incoming",
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        async with self.db.sessionmaker() as session:
            acc_rows = (
                await session.execute(select(MailAccount.id, MailAccount.email_address).where(MailAccount.user_id == user_id))
            ).all()
            acc_map = {aid: addr for aid, addr in acc_rows}

            stmt = (
                select(EmailMessage)
                .join(EmailAnalysis, EmailAnalysis.email_id == EmailMessage.id)
                .options(selectinload(EmailMessage.analysis))
                .where(EmailMessage.user_id == user_id, EmailMessage.direction == direction)
            )
            if account_id:
                stmt = stmt.where(EmailMessage.account_id == account_id)
            if not include_archived:
                stmt = stmt.where(EmailMessage.is_archived.is_(False))
            if unread_only:
                stmt = stmt.where(EmailMessage.is_read.is_(False))
            if bucket and bucket != "all":
                stmt = stmt.where(EmailAnalysis.bucket == bucket)
            if q and q.strip():
                like = f"%{q.strip()}%"
                stmt = stmt.where(
                    or_(
                        EmailMessage.subject.ilike(like),
                        EmailMessage.sender_name.ilike(like),
                        EmailMessage.sender_email.ilike(like),
                        EmailMessage.body_text.ilike(like),
                        EmailMessage.attachment_text.ilike(like),
                    )
                )
            stmt = stmt.order_by(EmailAnalysis.priority_score.desc(), EmailMessage.received_at.desc()).limit(limit)
            rows = (await session.execute(stmt)).scalars().all()
            return [_serialize_email(m, acc_map.get(m.account_id, "")) for m in rows]

    async def list_waiting_on(self, user_id: str) -> list[dict[str, Any]]:
        async with self.db.sessionmaker() as session:
            rows = (
                await session.execute(
                    select(EmailMessage)
                    .join(EmailAnalysis, EmailAnalysis.email_id == EmailMessage.id)
                    .options(selectinload(EmailMessage.analysis))
                    .where(EmailMessage.user_id == user_id, EmailAnalysis.waiting_on_reply.is_(True))
                    .order_by(EmailMessage.received_at.desc())
                    .limit(40)
                )
            ).scalars().all()
            return [_serialize_email(m) for m in rows]

    async def get_email_detail(self, user_id: str, email_id: str) -> dict[str, Any] | None:
        async with self.db.sessionmaker() as session:
            m = (
                await session.execute(
                    select(EmailMessage)
                    .options(selectinload(EmailMessage.analysis))
                    .where(EmailMessage.id == email_id, EmailMessage.user_id == user_id)
                )
            ).scalar_one_or_none()
            return _serialize_email(m) if m else None

    async def patch_email(self, user_id: str, email_id: str, changes: dict[str, Any]) -> dict[str, Any] | None:
        account_id = ""
        ext_id = ""
        uid = ""
        async with self.db.sessionmaker() as session:
            m = (
                await session.execute(
                    select(EmailMessage)
                    .options(selectinload(EmailMessage.analysis))
                    .where(EmailMessage.id == email_id, EmailMessage.user_id == user_id)
                )
            ).scalar_one_or_none()
            if not m:
                return None
            account_id = m.account_id
            ext_id = m.external_id
            uid = m.uid
            if changes.get("is_read") is not None:
                m.is_read = changes["is_read"]
            if changes.get("is_archived") is not None:
                m.is_archived = changes["is_archived"]
            if changes.get("is_starred") is not None:
                m.is_starred = changes["is_starred"]
            if changes.get("bucket") is not None and m.analysis:
                m.analysis.bucket = changes["bucket"]
            if changes.get("waiting_on_reply") is not None and m.analysis:
                m.analysis.waiting_on_reply = changes["waiting_on_reply"]
            await session.commit()
            await session.refresh(m)
            serialized = _serialize_email(m)

        # Propagate read/archive state to actual Gmail or IMAP server
        if changes.get("is_read") is not None or changes.get("is_archived") is not None:
            await self._sync_mailbox_flags(
                account_id,
                [(ext_id, uid)],
                mark_read=changes.get("is_read"),
                archive=changes.get("is_archived", False),
            )
        return serialized

    async def _sync_mailbox_flags(
        self,
        account_id: str,
        items: list[tuple[str, str]],
        *,
        mark_read: bool | None = None,
        archive: bool = False,
    ) -> None:
        if not items:
            return
        async with self.db.sessionmaker() as session:
            acc = (await session.execute(select(MailAccount).where(MailAccount.id == account_id))).scalar_one_or_none()
            if not acc:
                return
            provider = acc.provider
            creds = self.vault.decrypt_dict(acc.encrypted_creds)

        try:
            if provider == "gmail":
                ext_ids = [ext for ext, _ in items if ext]
                if archive:
                    await gmail_modify_labels(self.settings, creds, ext_ids, remove_labels=["INBOX", "UNREAD"])
                elif mark_read is True:
                    await gmail_modify_labels(self.settings, creds, ext_ids, remove_labels=["UNREAD"])
                elif mark_read is False:
                    await gmail_modify_labels(self.settings, creds, ext_ids, add_labels=["UNREAD"])
            elif provider == "imap":
                uids = [u for _, u in items if u]
                if archive:
                    await imap_archive(creds, uids)
                elif mark_read is not None:
                    await imap_mark_read(creds, uids, mark_read=mark_read)
        except Exception as exc:
            log.warning("2-way mailbox flag sync failed (%s): %s", provider, exc)

    async def bulk_archive(self, user_id: str, bucket: str, older_than_days: int = 0) -> dict[str, Any]:
        cutoff = utcnow() - timedelta(days=older_than_days) if older_than_days > 0 else None
        batch_id = uuid.uuid4().hex
        async with self.db.sessionmaker() as session:
            subq = (
                select(EmailMessage.id, EmailMessage.external_id, EmailMessage.uid, EmailMessage.account_id)
                .join(EmailAnalysis, EmailAnalysis.email_id == EmailMessage.id)
                .where(
                    EmailMessage.user_id == user_id,
                    EmailMessage.is_archived.is_(False),
                    EmailMessage.direction == "incoming",
                    EmailAnalysis.bucket == bucket,
                )
            )
            if cutoff:
                subq = subq.where(EmailMessage.received_at <= cutoff)
            targets = (await session.execute(subq)).all()
            if not targets:
                return {"archived": 0, "batch_id": ""}
            target_ids = [t[0] for t in targets]
            await session.execute(
                update(EmailMessage)
                .where(EmailMessage.id.in_(target_ids))
                .values(is_archived=True, is_read=True, archived_batch_id=batch_id)
            )
            await session.commit()

        by_acc: dict[str, list[tuple[str, str]]] = {}
        for _, ext_id, uid, acc_id in targets:
            by_acc.setdefault(acc_id, []).append((ext_id, uid))
        for acc_id, pairs in by_acc.items():
            await self._sync_mailbox_flags(acc_id, pairs, archive=True)

        return {"archived": len(target_ids), "batch_id": batch_id}

    async def list_noisy_senders(self, user_id: str) -> list[dict[str, Any]]:
        """Groups true promotional & newsletter senders safely without flagging academic/human lists."""
        async with self.db.sessionmaker() as session:
            rows = (
                await session.execute(
                    select(EmailMessage)
                    .join(EmailAnalysis, EmailAnalysis.email_id == EmailMessage.id)
                    .options(selectinload(EmailMessage.analysis))
                    .where(
                        EmailMessage.user_id == user_id,
                        EmailMessage.is_archived.is_(False),
                        EmailMessage.direction == "incoming",
                    )
                    .order_by(EmailMessage.received_at.desc())
                    .limit(500)
                )
            ).scalars().all()

        protected_tokens = ("classroom.google.com", "dean", "coe@", "principal", "hod", "controller")
        grouped: dict[str, dict[str, Any]] = {}
        sender_important: dict[str, int] = {}

        for m in rows:
            key = m.sender_email.lower() or "unknown"
            bucket = m.analysis.bucket if m.analysis else "people"
            sender_meta = f"{key} {(m.sender_name or '').lower()}"
            if bucket != "noise":
                if bucket in ("urgent", "people", "documents") or any(t in sender_meta for t in protected_tokens):
                    sender_important[key] = sender_important.get(key, 0) + 1
                continue

            entry = grouped.get(key)
            if entry is None:
                entry = {
                    "sender_email": key,
                    "sender_name": m.sender_name or key,
                    "count": 0,
                    "unread_count": 0,
                    "unsubscribe_url": m.unsubscribe_url,
                    "trackers_blocked": 0,
                    "latest_subject": m.subject,
                    "sample_subjects": [],
                }
                grouped[key] = entry
            entry["count"] += 1
            if not m.is_read:
                entry["unread_count"] += 1
            entry["trackers_blocked"] += m.trackers_blocked
            if not entry["unsubscribe_url"] and m.unsubscribe_url:
                entry["unsubscribe_url"] = m.unsubscribe_url
            if len(entry["sample_subjects"]) < 3:
                entry["sample_subjects"].append(m.subject)

        # Exclude senders whose recent messages are mostly important/human/institutional
        safe_entries = [
            entry
            for key, entry in grouped.items()
            if entry["count"] > sender_important.get(key, 0)
            and not any(t in f"{key} {entry['sender_name'].lower()}" for t in protected_tokens)
        ]
        return sorted(safe_entries, key=lambda x: x["count"], reverse=True)[:40]

    async def archive_sender(self, user_id: str, sender_email: str) -> dict[str, Any]:
        batch_id = uuid.uuid4().hex
        target_sender = sender_email.strip().lower()
        async with self.db.sessionmaker() as session:
            rows = (
                await session.execute(
                    select(EmailMessage.id, EmailMessage.external_id, EmailMessage.uid, EmailMessage.account_id).where(
                        EmailMessage.user_id == user_id,
                        EmailMessage.is_archived.is_(False),
                        func.lower(EmailMessage.sender_email) == target_sender,
                    )
                )
            ).all()
            if not rows:
                return {"archived": 0, "batch_id": ""}
            ids = [r[0] for r in rows]
            await session.execute(
                update(EmailMessage)
                .where(EmailMessage.id.in_(ids))
                .values(is_archived=True, is_read=True, archived_batch_id=batch_id)
            )
            await session.commit()

        by_acc: dict[str, list[tuple[str, str]]] = {}
        for _, ext_id, uid, acc_id in rows:
            by_acc.setdefault(acc_id, []).append((ext_id, uid))
        for acc_id, pairs in by_acc.items():
            await self._sync_mailbox_flags(acc_id, pairs, archive=True)

        return {"archived": len(ids), "batch_id": batch_id}

    async def undo_archive_batch(self, user_id: str, batch_id: str) -> int:
        async with self.db.sessionmaker() as session:
            rows = (
                await session.execute(
                    select(EmailMessage.id, EmailMessage.external_id, EmailMessage.account_id).where(
                        EmailMessage.user_id == user_id,
                        EmailMessage.archived_batch_id == batch_id,
                    )
                )
            ).all()
            if not rows:
                return 0
            ids = [r[0] for r in rows]
            await session.execute(
                update(EmailMessage).where(EmailMessage.id.in_(ids)).values(is_archived=False, archived_batch_id=None)
            )
            await session.commit()

        # Restore INBOX label on Gmail if applicable
        by_acc: dict[str, list[str]] = {}
        for _, ext_id, acc_id in rows:
            by_acc.setdefault(acc_id, []).append(ext_id)
        for acc_id, ext_ids in by_acc.items():
            async with self.db.sessionmaker() as session:
                acc = (await session.execute(select(MailAccount).where(MailAccount.id == acc_id))).scalar_one_or_none()
                if acc and acc.provider == "gmail":
                    try:
                        creds = self.vault.decrypt_dict(acc.encrypted_creds)
                        await gmail_modify_labels(self.settings, creds, ext_ids, add_labels=["INBOX"])
                    except Exception:
                        pass
        return len(ids)

    async def send_reply(self, user_id: str, email_id: str, body_text: str) -> dict[str, Any]:
        async with self.db.sessionmaker() as session:
            m = (
                await session.execute(
                    select(EmailMessage).where(EmailMessage.id == email_id, EmailMessage.user_id == user_id)
                )
            ).scalar_one_or_none()
            if not m:
                raise ValueError("Email not found.")
            acc = (await session.execute(select(MailAccount).where(MailAccount.id == m.account_id))).scalar_one()
            creds = self.vault.decrypt_dict(acc.encrypted_creds)
            provider = acc.provider
            to_addr = m.recipient_email if m.direction == "sent" and m.recipient_email else m.sender_email

        if provider == "gmail":
            await gmail_send_reply(self.settings, creds, to_addr, m.subject, body_text, m.thread_id)
            mode = "gmail_sent"
        elif provider == "imap":
            await send_imap_reply(creds, to_addr, m.subject, body_text)
            mode = "smtp_sent"
        else:
            mode = "archive_recorded"

        async with self.db.sessionmaker() as session:
            row = (await session.execute(select(EmailMessage).where(EmailMessage.id == email_id))).scalar_one()
            row.is_read = True
            ana = (
                await session.execute(select(EmailAnalysis).where(EmailAnalysis.email_id == email_id))
            ).scalar_one_or_none()
            if ana:
                ana.waiting_on_reply = False
            await session.commit()
        return {"ok": True, "mode": mode}

    async def list_tasks(self, user_id: str) -> list[dict[str, Any]]:
        async with self.db.sessionmaker() as session:
            rows = (
                await session.execute(
                    select(ActionTask)
                    .where(ActionTask.user_id == user_id)
                    .order_by(
                        ActionTask.status.desc(),
                        ActionTask.due_at.is_(None),
                        ActionTask.due_at.asc(),
                        ActionTask.created_at.desc(),
                    )
                )
            ).scalars().all()
            return [t.to_dict() for t in rows]

    async def create_task(self, user_id: str, title: str, due_text: str = "", email_id: str | None = None) -> dict[str, Any]:
        due_dt = parse_deadline_datetime(due_text) if due_text.strip() else None
        async with self.db.sessionmaker() as session:
            task = ActionTask(
                user_id=user_id,
                email_id=email_id,
                title=title.strip()[:390],
                due_text=due_text.strip()[:115],
                due_at=due_dt,
                source="manual",
            )
            session.add(task)
            await session.commit()
            await session.refresh(task)
            return task.to_dict()

    async def patch_task(self, user_id: str, task_id: str, status: str) -> dict[str, Any] | None:
        async with self.db.sessionmaker() as session:
            task = (
                await session.execute(
                    select(ActionTask).where(ActionTask.id == task_id, ActionTask.user_id == user_id)
                )
            ).scalar_one_or_none()
            if not task:
                return None
            task.status = status
            await session.commit()
            await session.refresh(task)
            return task.to_dict()

    async def delete_task(self, user_id: str, task_id: str) -> bool:
        async with self.db.sessionmaker() as session:
            res = await session.execute(
                delete(ActionTask).where(ActionTask.id == task_id, ActionTask.user_id == user_id)
            )
            await session.commit()
            return (res.rowcount or 0) > 0

    async def ask_inbox(self, user_id: str, question: str, allow_ai: bool = True) -> dict[str, Any]:
        words = [w.strip("?.,!\"'").lower() for w in question.split() if len(w.strip("?.,!\"'")) >= 3]
        async with self.db.sessionmaker() as session:
            stmt = (
                select(EmailMessage)
                .join(EmailAnalysis, EmailAnalysis.email_id == EmailMessage.id)
                .options(selectinload(EmailMessage.analysis))
                .where(EmailMessage.user_id == user_id)
            )
            if words:
                conds = []
                for w in words[:5]:
                    pat = f"%{w}%"
                    conds.append(EmailMessage.subject.ilike(pat))
                    conds.append(EmailMessage.body_text.ilike(pat))
                    conds.append(EmailMessage.attachment_text.ilike(pat))
                    conds.append(EmailMessage.sender_name.ilike(pat))
                stmt = stmt.where(or_(*conds))
            stmt = stmt.order_by(EmailAnalysis.priority_score.desc(), EmailMessage.received_at.desc()).limit(10)
            rows = (await session.execute(stmt)).scalars().all()
            if not rows:
                rows = (
                    await session.execute(
                        select(EmailMessage)
                        .join(EmailAnalysis, EmailAnalysis.email_id == EmailMessage.id)
                        .options(selectinload(EmailMessage.analysis))
                        .where(EmailMessage.user_id == user_id)
                        .order_by(EmailAnalysis.priority_score.desc(), EmailMessage.received_at.desc())
                        .limit(8)
                    )
                ).scalars().all()

        contexts = [_serialize_email(m) for m in rows]
        return await self.triage.answer_inbox_question(question, contexts, allow_ai=allow_ai)
