"""Shared application services container."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from app.config import Settings
from app.db import Database
from app.services.auth import AuthService
from app.services.inbox import InboxService
from app.services.security import CredentialVault
from app.services.sync_worker import BackgroundSyncManager
from app.services.triage import TriageService


@dataclass
class Services:
    settings: Settings
    db: Database
    vault: CredentialVault
    auth: AuthService
    triage: TriageService
    sync_worker: BackgroundSyncManager
    inbox: InboxService

    @classmethod
    def create(cls, settings: Settings) -> Services:
        db = Database(settings.resolved_database_url)
        vault = CredentialVault(settings.data_dir, settings.encryption_key)
        auth = AuthService(db)
        triage = TriageService(settings)
        sync_worker = BackgroundSyncManager()
        inbox = InboxService(db, settings, vault, triage, sync_worker)
        return cls(
            settings=settings,
            db=db,
            vault=vault,
            auth=auth,
            triage=triage,
            sync_worker=sync_worker,
            inbox=inbox,
        )


def get_services(request: Request) -> Services:
    return request.app.state.services
