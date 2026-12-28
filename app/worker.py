"""Always-on @AskXRatio mention worker.

Usage:
    python -m app.worker
"""

from __future__ import annotations

import asyncio
import logging
import signal
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import BotState, MentionEvent, utcnow
from app.db.session import get_session_factory, init_db
from app.services.bot_credentials import bot_write_configured
from app.services.pipeline import AnalysisPipeline, get_or_create_usage
from app.services.x_api import XAPIClient, XAPIError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("askxratio.worker")

_stop = False


def _handle_stop(signum, _frame):
    global _stop
    logger.info("Received signal %s, shutting down worker.", signum)
    _stop = True


def get_state(db: Session, key: str, default: str = "") -> str:
    row = db.query(BotState).filter(BotState.key == key).one_or_none()
    return row.value if row else default


def set_state(db: Session, key: str, value: str) -> None:
    row = db.query(BotState).filter(BotState.key == key).one_or_none()
    if row is None:
        row = BotState(key=key, value=value, updated_at=utcnow())
        db.add(row)
    else:
        row.value = value
        row.updated_at = utcnow()
    db.commit()


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


# Only mentions that were accepted or are currently being processed should
# start a cooldown. Skipped/failed rows must not reset the timer.
_COOLDOWN_STATUSES = ("posted", "draft", "queued")


def in_cooldown(
    db: Session,
    *,
    author_id: str,
    conversation_id: str,
    exclude_id: Optional[int] = None,
) -> bool:
    settings = get_settings()
    now = utcnow()
    if author_id:
        query = db.query(MentionEvent).filter(
            MentionEvent.mention_author_id == author_id,
            MentionEvent.status.in_(_COOLDOWN_STATUSES),
        )
        if exclude_id is not None:
            query = query.filter(MentionEvent.id != exclude_id)
        recent_user = query.order_by(MentionEvent.created_at.desc()).first()
        created = _aware(recent_user.created_at) if recent_user else None
        if created and created > now - timedelta(seconds=settings.USER_COOLDOWN_SECONDS):
            return True
    if conversation_id:
        query = db.query(MentionEvent).filter(
            MentionEvent.conversation_id == conversation_id,
            MentionEvent.status.in_(_COOLDOWN_STATUSES),
        )
        if exclude_id is not None:
            query = query.filter(MentionEvent.id != exclude_id)
        recent_thread = query.order_by(MentionEvent.created_at.desc()).first()
        created = _aware(recent_thread.created_at) if recent_thread else None
        if created and created > now - timedelta(seconds=settings.THREAD_COOLDOWN_SECONDS):
            return True
    return False


async def process_mention(db: Session, client: XAPIClient, mention: dict) -> MentionEvent:
    settings = get_settings()
    existing = db.query(MentionEvent).filter(MentionEvent.mention_tweet_id == str(mention["id"])).one_or_none()
    if existing:
        return existing

    event = MentionEvent(
        mention_tweet_id=str(mention["id"]),
        mention_author_id=str(mention.get("author_id") or ""),
        mention_author=mention.get("author") or "",
        status="queued",
        dry_run=settings.BOT_DRY_RUN,
    )
    db.add(event)
    db.commit()
    db.refresh(event)

    try:
        root = client.resolve_root_post(mention)
        event.parent_tweet_id = str(root.get("id") or "")
        event.conversation_id = str(root.get("conversation_id") or root.get("id") or "")

        if in_cooldown(
            db,
            author_id=event.mention_author_id,
            conversation_id=event.conversation_id,
            exclude_id=event.id,
        ):
            event.status = "cooldown"
            event.processed_at = utcnow()
            db.commit()
            return event

        usage = get_or_create_usage(db)
        if usage.scans >= settings.DAILY_SCAN_CAP or usage.x_reads >= settings.DAILY_X_READ_CAP:
            event.status = "capped"
            event.error = "Daily scan or read cap reached."
            event.processed_at = utcnow()
            db.commit()
            return event

        pipeline = AnalysisPipeline(db, x_client=client)
        analysis = await pipeline.analyze_tweet(event.parent_tweet_id, use_cache=True, count_usage=True)
        event.analysis_id = analysis.id

        if settings.BOT_DRY_RUN or not bot_write_configured(settings, db=db):
            event.status = "draft"
            event.dry_run = True
            event.processed_at = utcnow()
            db.commit()
            logger.info("Dry-run saved mention %s as analysis %s", event.mention_tweet_id, analysis.id)
            return event

        media_id = None
        if analysis.card_png:
            media_id = client.upload_png(analysis.card_png)
        reply_id = client.post_reply(analysis.reply_draft, event.mention_tweet_id, media_id=media_id)
        event.reply_tweet_id = reply_id
        event.status = "posted"
        event.dry_run = False
        event.processed_at = utcnow()
        usage.replies_posted += 1
        db.commit()
        logger.info("Posted reply %s for mention %s", reply_id, event.mention_tweet_id)
        return event
    except Exception as exc:
        logger.exception("Failed to process mention %s", mention.get("id"))
        event.status = "error"
        event.error = str(exc)[:500]
        event.processed_at = utcnow()
        db.commit()
        return event


async def poll_once(db: Optional[Session] = None, client: Optional[XAPIClient] = None) -> int:
    settings = get_settings()
    own_session = db is None
    if own_session:
        db = get_session_factory()()
    client = client or XAPIClient(settings, db=db)
    processed = 0
    try:
        if not settings.BOT_USER_ID:
            logger.warning("BOT_USER_ID is not set; skipping poll.")
            return 0
        if not bot_write_configured(settings, db=db):
            logger.warning("X user-context credentials missing; mention polling needs them.")
            return 0
        since_id = get_state(db, "mentions_since_id") or None
        mentions, newest_id = client.get_mentions(settings.BOT_USER_ID, since_id=since_id)
        # Oldest first so since_id advances cleanly.
        for mention in reversed(mentions):
            await process_mention(db, client, mention)
            processed += 1
        if newest_id:
            set_state(db, "mentions_since_id", str(newest_id))
        elif mentions:
            newest = max(str(item["id"]) for item in mentions)
            set_state(db, "mentions_since_id", newest)
        return processed
    finally:
        if own_session:
            db.close()


async def run_forever() -> None:
    settings = get_settings()
    init_db()
    logger.info(
        "AskXRatio worker starting. dry_run=%s poll=%ss bot_user_id=%s",
        settings.BOT_DRY_RUN,
        settings.MENTION_POLL_SECONDS,
        settings.BOT_USER_ID,
    )
    while not _stop:
        try:
            count = await poll_once()
            logger.info("Poll complete. processed=%s dry_run=%s", count, settings.BOT_DRY_RUN)
        except XAPIError as exc:
            logger.error("X API error during poll: %s", exc)
        except Exception:
            logger.exception("Unexpected worker error")
        for _ in range(max(settings.MENTION_POLL_SECONDS, 5)):
            if _stop:
                break
            await asyncio.sleep(1)


def main() -> None:
    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)
    asyncio.run(run_forever())


if __name__ == "__main__":
    main()
