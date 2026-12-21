"""Pydantic request and response schemas for MailBook API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Bucket = Literal["urgent", "people", "documents", "updates", "noise"]
RuleType = Literal["always_urgent", "always_mute"]


class RegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=6, max_length=255)


class PasswordLoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=255)


class EmailLoginRequest(BaseModel):
    email_address: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=255)
    imap_host: str | None = Field(default=None, max_length=255)
    imap_port: int = Field(default=993, ge=1, le=65535)
    smtp_host: str | None = Field(default=None, max_length=255)
    smtp_port: int = Field(default=587, ge=1, le=65535)
    display_name: str = Field(default="", max_length=255)


class OAuthExchangeRequest(BaseModel):
    code: str = Field(min_length=8, max_length=128)


class ProfilePatchRequest(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    strict_local_privacy: bool | None = None
    digest_hour: int | None = Field(default=None, ge=0, le=23)


class ImapConnectRequest(BaseModel):
    email_address: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=255)
    imap_host: str | None = Field(default=None, max_length=255)
    imap_port: int = Field(default=993, ge=1, le=65535)
    smtp_host: str | None = Field(default=None, max_length=255)
    smtp_port: int = Field(default=587, ge=1, le=65535)
    display_name: str = Field(default="", max_length=255)


class EmailPatchRequest(BaseModel):
    is_read: bool | None = None
    is_archived: bool | None = None
    is_starred: bool | None = None
    bucket: Bucket | None = None
    waiting_on_reply: bool | None = None


class BulkArchiveRequest(BaseModel):
    bucket: Bucket = "noise"
    older_than_days: int = Field(default=0, ge=0, le=3650)


class SenderArchiveRequest(BaseModel):
    sender_email: str = Field(min_length=3, max_length=255)


class UndoArchiveRequest(BaseModel):
    batch_id: str = Field(min_length=8, max_length=64)


class DraftReplyRequest(BaseModel):
    tone: Literal["formal", "friendly", "brief", "decline", "followup"] = "formal"
    extra_instructions: str = Field(default="", max_length=500)


class SendReplyRequest(BaseModel):
    body: str = Field(min_length=1, max_length=20000)


class TaskCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=400)
    due_text: str = Field(default="", max_length=120)
    email_id: str | None = None


class TaskPatchRequest(BaseModel):
    status: Literal["pending", "done"]


class VipRuleCreateRequest(BaseModel):
    match_pattern: str = Field(min_length=2, max_length=255)
    rule_type: RuleType = "always_urgent"


class AskInboxRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)
