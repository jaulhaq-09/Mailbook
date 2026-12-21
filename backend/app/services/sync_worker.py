"""Async batched background sync worker for tracking large inboxes (1,000s of emails) without timeouts."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.db import User
    from app.services.inbox import InboxService

log = logging.getLogger("mailbook.sync_worker")


class BackgroundSyncManager:
    """Manages non-blocking batched background sync jobs per MailAccount."""

    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def trigger_backfill(self, inbox: InboxService, user: User, account_id: str, max_batches: int = 8) -> None:
        """Start syncing older email batches asynchronously in the background."""
        existing = self._tasks.get(account_id)
        if existing and not existing.done():
            return

        async def _runner() -> None:
            try:
                await inbox.sync_historical_batches(user, account_id, max_batches=max_batches, batch_size=50)
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                log.warning("Background backfill stopped for %s: %s", account_id, exc)

        self._tasks[account_id] = asyncio.create_task(_runner())

    async def shutdown(self) -> None:
        for task in self._tasks.values():
            task.cancel()
        for task in self._tasks.values():
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks.clear()
