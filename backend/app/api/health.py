"""Health check and system capability endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app import __version__
from app.api.deps import Svc
from app.services.connectors.gmail import is_gmail_configured

router = APIRouter(tags=["health"])


@router.get("/health")
async def health(svc: Svc) -> dict[str, Any]:
    return {
        "status": "ok",
        "version": __version__,
        "ai_enabled": svc.triage.ai_enabled,
        "gmail_oauth_configured": is_gmail_configured(svc.settings),
    }
