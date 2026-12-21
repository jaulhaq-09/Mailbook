"""User identity, one-step email login session management, profile privacy settings, and VIP rules."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, select

from app.db import Database, User, UserSession, VipRule
from app.services.security import hash_password, verify_password

SESSION_DAYS = 30


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AuthService:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def register_user(self, email: str, password: str, name: str) -> tuple[User, str]:
        """Register a new MailBook account stored in DB with scrypt password hashing."""
        clean_email = email.strip().lower()
        if not clean_email or "@" not in clean_email:
            raise ValueError("Please enter a valid email address.")
        if len(password) < 6:
            raise ValueError("Password must be at least 6 characters.")

        async with self.db.sessionmaker() as session:
            existing = (await session.execute(select(User).where(User.email == clean_email))).scalar_one_or_none()
            if existing is not None:
                raise ValueError("An account with this email already exists. Please log in instead.")

            user = User(
                email=clean_email,
                name=name.strip() or clean_email.split("@")[0],
                password_hash=hash_password(password),
                auth_provider="password",
            )
            session.add(user)
            await session.flush()

            token = secrets.token_urlsafe(32)
            session.add(
                UserSession(
                    token=token,
                    user_id=user.id,
                    expires_at=utcnow() + timedelta(days=SESSION_DAYS),
                )
            )
            await session.commit()
            await session.refresh(user)
            return user, token

    async def login_user(self, email: str, password: str) -> tuple[User, str]:
        """Authenticate an existing MailBook account with email & password."""
        clean_email = email.strip().lower()
        if not clean_email or "@" not in clean_email:
            raise ValueError("Please enter a valid email address.")

        async with self.db.sessionmaker() as session:
            user = (await session.execute(select(User).where(User.email == clean_email))).scalar_one_or_none()
            if user is None:
                raise ValueError("No MailBook account found for this email. Switch to Sign up to create one.")
            if user.password_hash == "!external_auth":
                raise ValueError(
                    "This account uses Google Sign-In or direct IMAP. Click 'Continue with Google' below to sign in."
                )
            if not verify_password(password, user.password_hash):
                raise ValueError("Incorrect password. Please try again.")

            token = secrets.token_urlsafe(32)
            session.add(
                UserSession(
                    token=token,
                    user_id=user.id,
                    expires_at=utcnow() + timedelta(days=SESSION_DAYS),
                )
            )
            await session.commit()
            await session.refresh(user)
            return user, token

    async def get_or_create_email_user(
        self, email: str, name: str = "", auth_provider: str = "imap"
    ) -> tuple[User, str]:
        """Find or create a User verified via Gmail OAuth, IMAP login, or Archive upload, and issue a session token."""
        clean_email = email.strip().lower()
        if not clean_email or "@" not in clean_email:
            raise ValueError("Please provide a valid email address.")

        async with self.db.sessionmaker() as session:
            user = (await session.execute(select(User).where(User.email == clean_email))).scalar_one_or_none()
            if user is None:
                user = User(
                    email=clean_email,
                    name=name.strip() or clean_email.split("@")[0],
                    password_hash="!external_auth",
                    auth_provider=auth_provider,
                )
                session.add(user)
                await session.flush()
            else:
                if name.strip() and not user.name:
                    user.name = name.strip()
                user.auth_provider = auth_provider

            token = secrets.token_urlsafe(32)
            session.add(
                UserSession(
                    token=token,
                    user_id=user.id,
                    expires_at=utcnow() + timedelta(days=SESSION_DAYS),
                )
            )
            await session.commit()
            await session.refresh(user)
            return user, token

    async def get_user_by_token(self, token: str) -> User | None:
        if not token:
            return None
        async with self.db.sessionmaker() as session:
            stmt = (
                select(User)
                .join(UserSession, UserSession.user_id == User.id)
                .where(UserSession.token == token, UserSession.expires_at > utcnow())
            )
            return (await session.execute(stmt)).scalar_one_or_none()

    async def logout(self, token: str) -> None:
        if not token:
            return
        async with self.db.sessionmaker() as session:
            await session.execute(delete(UserSession).where(UserSession.token == token))
            await session.commit()

    async def delete_user_and_data(self, user_id: str) -> None:
        async with self.db.sessionmaker() as session:
            user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
            if user:
                await session.delete(user)
                await session.commit()

    async def update_profile(
        self,
        user_id: str,
        name: str | None = None,
        strict_local_privacy: bool | None = None,
        digest_hour: int | None = None,
    ) -> User:
        async with self.db.sessionmaker() as session:
            user = (await session.execute(select(User).where(User.id == user_id))).scalar_one()
            if name is not None:
                user.name = name.strip() or user.name
            if strict_local_privacy is not None:
                user.strict_local_privacy = strict_local_privacy
            if digest_hour is not None:
                user.digest_hour = digest_hour
            await session.commit()
            await session.refresh(user)
            return user

    async def list_rules(self, user_id: str) -> list[dict[str, Any]]:
        async with self.db.sessionmaker() as session:
            rows = (
                await session.execute(
                    select(VipRule).where(VipRule.user_id == user_id).order_by(VipRule.created_at.desc())
                )
            ).scalars().all()
            return [r.to_dict() for r in rows]

    async def add_rule(self, user_id: str, match_pattern: str, rule_type: str) -> dict[str, Any]:
        clean = match_pattern.strip().lower()
        if len(clean) < 2:
            raise ValueError("Match pattern is too short.")
        async with self.db.sessionmaker() as session:
            rule = VipRule(user_id=user_id, match_pattern=clean, rule_type=rule_type)
            session.add(rule)
            await session.commit()
            await session.refresh(rule)
            return rule.to_dict()

    async def delete_rule(self, user_id: str, rule_id: str) -> bool:
        async with self.db.sessionmaker() as session:
            rule = (
                await session.execute(select(VipRule).where(VipRule.id == rule_id, VipRule.user_id == user_id))
            ).scalar_one_or_none()
            if not rule:
                return False
            await session.delete(rule)
            await session.commit()
            return True
