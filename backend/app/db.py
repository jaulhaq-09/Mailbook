"""SQLAlchemy 2.0 Async ORM models and database connection for MailBook."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: uuid.uuid4().hex)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="")
    password_hash: Mapped[str] = mapped_column(String(255), default="!external_auth")
    auth_provider: Mapped[str] = mapped_column(String(24), default="imap")  # google | imap | archive
    strict_local_privacy: Mapped[bool] = mapped_column(Boolean, default=False)
    digest_hour: Mapped[int] = mapped_column(Integer, default=8)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    sessions: Mapped[list[UserSession]] = relationship(back_populates="user", cascade="all, delete-orphan")
    accounts: Mapped[list[MailAccount]] = relationship(back_populates="user", cascade="all, delete-orphan")
    emails: Mapped[list[EmailMessage]] = relationship(back_populates="user", cascade="all, delete-orphan")
    tasks: Mapped[list[ActionTask]] = relationship(back_populates="user", cascade="all, delete-orphan")
    rules: Mapped[list[VipRule]] = relationship(back_populates="user", cascade="all, delete-orphan")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "email": self.email,
            "name": self.name,
            "auth_provider": self.auth_provider,
            "strict_local_privacy": self.strict_local_privacy,
            "digest_hour": self.digest_hour,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class UserSession(Base):
    __tablename__ = "sessions"

    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    user: Mapped[User] = relationship(back_populates="sessions")


class MailAccount(Base):
    __tablename__ = "mail_accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: uuid.uuid4().hex)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    provider: Mapped[str] = mapped_column(String(20), nullable=False)  # gmail | imap | upload
    email_address: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), default="")
    encrypted_creds: Mapped[str | None] = mapped_column(Text, nullable=True)
    sync_status: Mapped[str] = mapped_column(String(24), default="ready")  # ready | syncing | error
    sync_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sync_cursor: Mapped[str] = mapped_column(String(255), default="")
    total_estimated: Mapped[int] = mapped_column(Integer, default=0)
    synced_count: Mapped[int] = mapped_column(Integer, default=0)
    auto_sync_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship(back_populates="accounts")
    emails: Mapped[list[EmailMessage]] = relationship(back_populates="account", cascade="all, delete-orphan")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "provider": self.provider,
            "email_address": self.email_address,
            "display_name": self.display_name,
            "sync_status": self.sync_status,
            "sync_error": self.sync_error,
            "total_estimated": self.total_estimated,
            "synced_count": self.synced_count,
            "auto_sync_enabled": self.auto_sync_enabled,
            "last_synced_at": self.last_synced_at.isoformat() if self.last_synced_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class EmailMessage(Base):
    __tablename__ = "emails"
    __table_args__ = (UniqueConstraint("account_id", "external_id", name="uq_account_external_msg"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: uuid.uuid4().hex)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    account_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("mail_accounts.id", ondelete="CASCADE"), index=True, nullable=False
    )
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    uid: Mapped[str] = mapped_column(String(64), default="")
    thread_id: Mapped[str] = mapped_column(String(255), default="", index=True)
    direction: Mapped[str] = mapped_column(String(16), default="incoming", index=True)  # incoming | sent
    sender_name: Mapped[str] = mapped_column(String(255), default="")
    sender_email: Mapped[str] = mapped_column(String(255), default="", index=True)
    recipient_email: Mapped[str] = mapped_column(String(255), default="")
    subject: Mapped[str] = mapped_column(String(500), default="(No Subject)")
    snippet: Mapped[str] = mapped_column(String(600), default="")
    body_text: Mapped[str] = mapped_column(Text, default="")
    attachment_names_json: Mapped[str] = mapped_column(Text, default="[]")
    attachment_text: Mapped[str] = mapped_column(Text, default="")
    raw_headers_json: Mapped[str] = mapped_column(Text, default="{}")
    unsubscribe_url: Mapped[str] = mapped_column(String(1000), default="")
    trackers_blocked: Mapped[int] = mapped_column(Integer, default=0)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    is_starred: Mapped[bool] = mapped_column(Boolean, default=False)
    archived_batch_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship(back_populates="emails")
    account: Mapped[MailAccount] = relationship(back_populates="emails")
    analysis: Mapped[EmailAnalysis | None] = relationship(
        back_populates="email", uselist=False, cascade="all, delete-orphan"
    )
    tasks: Mapped[list[ActionTask]] = relationship(back_populates="email", cascade="all, delete-orphan")


class EmailAnalysis(Base):
    __tablename__ = "email_analysis"

    email_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("emails.id", ondelete="CASCADE"), primary_key=True
    )
    priority_score: Mapped[int] = mapped_column(Integer, default=5, index=True)  # 1..10
    bucket: Mapped[str] = mapped_column(
        String(32), default="people", index=True
    )  # urgent | people | documents | updates | noise
    tldr_bullets_json: Mapped[str] = mapped_column(Text, default="[]")
    deadlines_json: Mapped[str] = mapped_column(Text, default="[]")
    action_required: Mapped[str] = mapped_column(String(500), default="")
    proof_quote: Mapped[str] = mapped_column(String(500), default="")
    proof_source: Mapped[str] = mapped_column(String(200), default="")
    waiting_on_reply: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    suggested_reply: Mapped[str] = mapped_column(Text, default="")
    classified_by: Mapped[str] = mapped_column(String(20), default="rules")  # rules | nlp | gemini
    analyzed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    email: Mapped[EmailMessage] = relationship(back_populates="analysis")


class ActionTask(Base):
    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: uuid.uuid4().hex)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    email_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("emails.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(400), nullable=False)
    due_text: Mapped[str] = mapped_column(String(120), default="")
    proof_quote: Mapped[str] = mapped_column(String(400), default="")
    proof_source: Mapped[str] = mapped_column(String(160), default="")
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)  # pending | done
    source: Mapped[str] = mapped_column(String(20), default="auto")  # auto | manual
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship(back_populates="tasks")
    email: Mapped[EmailMessage | None] = relationship(back_populates="tasks")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "email_id": self.email_id,
            "title": self.title,
            "due_text": self.due_text,
            "proof_quote": self.proof_quote,
            "proof_source": self.proof_source,
            "due_at": self.due_at.isoformat() if self.due_at else None,
            "status": self.status,
            "source": self.source,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class VipRule(Base):
    __tablename__ = "vip_rules"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: uuid.uuid4().hex)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    match_pattern: Mapped[str] = mapped_column(String(255), nullable=False)
    rule_type: Mapped[str] = mapped_column(String(24), default="always_urgent")  # always_urgent | always_mute
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship(back_populates="rules")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "match_pattern": self.match_pattern,
            "rule_type": self.rule_type,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Database:
    def __init__(self, url: str) -> None:
        self.url = url
        connect_args: dict[str, Any] = {}
        if url.startswith("sqlite"):
            connect_args["check_same_thread"] = False
        self.engine: AsyncEngine = create_async_engine(url, connect_args=connect_args, echo=False)
        self.sessionmaker: async_sessionmaker[AsyncSession] = async_sessionmaker(self.engine, expire_on_commit=False)

    async def init_models(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            if self.url.startswith("sqlite"):
                await self._migrate_sqlite_columns(conn)

    async def _migrate_sqlite_columns(self, conn: Any) -> None:
        from sqlalchemy import text

        expected: dict[str, list[tuple[str, str]]] = {
            "users": [
                ("auth_provider", "VARCHAR(24) DEFAULT 'imap'"),
                ("strict_local_privacy", "BOOLEAN DEFAULT 0"),
            ],
            "mail_accounts": [
                ("sync_cursor", "VARCHAR(255) DEFAULT ''"),
                ("total_estimated", "INTEGER DEFAULT 0"),
                ("synced_count", "INTEGER DEFAULT 0"),
                ("auto_sync_enabled", "BOOLEAN DEFAULT 1"),
            ],
            "emails": [
                ("uid", "VARCHAR(64) DEFAULT ''"),
                ("direction", "VARCHAR(16) DEFAULT 'incoming'"),
                ("recipient_email", "VARCHAR(255) DEFAULT ''"),
                ("unsubscribe_url", "VARCHAR(1000) DEFAULT ''"),
                ("trackers_blocked", "INTEGER DEFAULT 0"),
                ("archived_batch_id", "VARCHAR(36)"),
            ],
            "email_analysis": [
                ("proof_quote", "VARCHAR(500) DEFAULT ''"),
                ("proof_source", "VARCHAR(200) DEFAULT ''"),
                ("waiting_on_reply", "BOOLEAN DEFAULT 0"),
            ],
            "tasks": [
                ("proof_quote", "VARCHAR(400) DEFAULT ''"),
                ("proof_source", "VARCHAR(160) DEFAULT ''"),
            ],
        }
        for table, cols in expected.items():
            res = await conn.execute(text(f"PRAGMA table_info({table})"))
            existing = {row[1] for row in res.fetchall()}
            if table == "users" and "role_mode" in existing:
                await conn.execute(text("ALTER TABLE users DROP COLUMN role_mode"))
            for col_name, col_def in cols:
                if col_name not in existing:
                    await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}"))

    async def close(self) -> None:
        await self.engine.dispose()
