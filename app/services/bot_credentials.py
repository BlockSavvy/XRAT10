"""Persist and resolve @AskXRatio OAuth 1.0a user-context credentials.

Tokens live in Postgres so the Railway worker can pick them up after a one-time
browser authorization. Callers must never log or render the raw token values.
"""

from __future__ import annotations

import logging
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.models import BotCredential, utcnow
from app.db.session import get_session_factory

logger = logging.getLogger(__name__)


def _normalize_handle(value: str) -> str:
    return (value or "").lstrip("@").strip().lower()


def is_configured_bot_account(
    user_id: str,
    screen_name: str,
    settings: Optional[Settings] = None,
) -> bool:
    settings = settings or get_settings()
    configured_id = (settings.BOT_USER_ID or "").strip()
    configured_name = _normalize_handle(settings.BOT_USERNAME)
    incoming_id = (user_id or "").strip()
    incoming_name = _normalize_handle(screen_name)
    if configured_id and incoming_id and incoming_id == configured_id:
        return True
    if configured_name and incoming_name and incoming_name == configured_name:
        return True
    return False


def get_stored_bot_credential(db: Session) -> Optional[BotCredential]:
    row = (
        db.query(BotCredential)
        .filter(BotCredential.access_token != "", BotCredential.access_token_secret != "")
        .order_by(BotCredential.updated_at.desc())
        .first()
    )
    return row


def bot_oauth_status(db: Session) -> Tuple[bool, Optional[str]]:
    row = get_stored_bot_credential(db)
    if not row:
        return False, None
    username = (row.screen_name or "").lstrip("@").strip() or None
    return True, username


def upsert_bot_credential(
    db: Session,
    *,
    user_id: str,
    screen_name: str,
    access_token: str,
    access_token_secret: str,
) -> BotCredential:
    user_id = (user_id or "").strip()
    screen_name = (screen_name or "").lstrip("@").strip()
    access_token = (access_token or "").strip()
    access_token_secret = (access_token_secret or "").strip()
    if not user_id or not access_token or not access_token_secret:
        raise ValueError("Bot credential upsert requires user_id and access tokens.")

    row = db.query(BotCredential).filter(BotCredential.user_id == user_id).one_or_none()
    if row is None:
        row = BotCredential(user_id=user_id)
        db.add(row)
    row.screen_name = screen_name
    row.access_token = access_token
    row.access_token_secret = access_token_secret
    row.updated_at = utcnow()
    db.commit()
    db.refresh(row)
    logger.info("Saved bot OAuth credentials for @%s", screen_name or user_id)
    return row


def resolve_bot_oauth_tokens(
    settings: Optional[Settings] = None,
    db: Optional[Session] = None,
) -> Tuple[str, str]:
    """Return (access_token, access_token_secret), preferring Postgres over env."""
    settings = settings or get_settings()
    own_session = db is None
    session = db
    try:
        if session is None:
            session = get_session_factory()()
        row = get_stored_bot_credential(session)
        if row:
            return row.access_token, row.access_token_secret
    except Exception:
        logger.exception("Could not load bot OAuth credentials from the database.")
    finally:
        if own_session and session is not None:
            session.close()
    return settings.X_ACCESS_TOKEN, settings.X_ACCESS_TOKEN_SECRET


def bot_write_configured(
    settings: Optional[Settings] = None,
    db: Optional[Session] = None,
) -> bool:
    settings = settings or get_settings()
    if not (settings.X_API_KEY and settings.X_API_SECRET):
        return False
    token, secret = resolve_bot_oauth_tokens(settings, db=db)
    return bool(token and secret)
