from datetime import timedelta

import pytest

from app.core.config import get_settings
from app.db.models import Analysis, BotState, MentionEvent, utcnow
from app.services.demo import demo_thread
from app.worker import get_state, in_cooldown, poll_once, process_mention


class FakeClient:
    def __init__(self):
        self.read_count = 0
        self.posted = []
        thread = demo_thread()
        self.original = thread["original"]
        self.replies = thread["replies"]
        self.mentions = [
            {
                "id": "9001",
                "author_id": "55",
                "author": "caller",
                "text": "@AskXRatio what is the true ratio?",
                "conversation_id": self.original["id"],
                "referenced_tweets": [{"type": "replied_to", "id": self.original["id"]}],
            }
        ]

    def get_mentions(self, user_id, since_id=None, max_results=20):
        return self.mentions, "9001"

    def resolve_root_post(self, mention):
        return self.original

    def get_tweet(self, tweet_id):
        self.read_count += 1
        return self.original

    def get_conversation_replies(self, conversation_id, cap=None):
        self.read_count += len(self.replies)
        return self.replies

    def upload_png(self, png_bytes):
        raise AssertionError("dry-run must not upload media")

    def post_reply(self, text, in_reply_to_tweet_id, media_id=None):
        raise AssertionError("dry-run must not post")


@pytest.mark.asyncio
async def test_worker_dry_run_saves_draft_without_posting(db_session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "BOT_DRY_RUN", True)
    monkeypatch.setattr(settings, "X_BEARER_TOKEN", "token")
    monkeypatch.setattr(settings, "X_API_KEY", "k")
    monkeypatch.setattr(settings, "X_API_SECRET", "s")
    monkeypatch.setattr(settings, "X_ACCESS_TOKEN", "t")
    monkeypatch.setattr(settings, "X_ACCESS_TOKEN_SECRET", "ts")

    client = FakeClient()
    event = await process_mention(db_session, client, client.mentions[0])
    assert event.status == "draft"
    assert event.dry_run is True
    assert event.analysis_id
    analysis = db_session.query(Analysis).filter(Analysis.id == event.analysis_id).one()
    assert analysis.card_png
    assert db_session.query(MentionEvent).count() == 1


@pytest.mark.asyncio
async def test_poll_once_persists_since_id(db_session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "X_API_KEY", "k")
    monkeypatch.setattr(settings, "X_API_SECRET", "s")
    monkeypatch.setattr(settings, "X_ACCESS_TOKEN", "t")
    monkeypatch.setattr(settings, "X_ACCESS_TOKEN_SECRET", "ts")
    monkeypatch.setattr(settings, "X_BEARER_TOKEN", "token")
    monkeypatch.setattr(settings, "BOT_USER_ID", "1154798569012060160")

    client = FakeClient()
    processed = await poll_once(db=db_session, client=client)
    assert processed == 1
    assert get_state(db_session, "mentions_since_id") == "9001"
    assert db_session.query(BotState).filter(BotState.key == "mentions_since_id").one()


def _mention_event(*, tweet_id, author_id, conversation_id, status, age_seconds):
    return MentionEvent(
        mention_tweet_id=tweet_id,
        mention_author_id=author_id,
        mention_author="caller",
        conversation_id=conversation_id,
        status=status,
        created_at=utcnow() - timedelta(seconds=age_seconds),
    )


def test_in_cooldown_ignores_previous_cooldown_skips(db_session):
    db_session.add_all(
        [
            _mention_event(
                tweet_id="100",
                author_id="55",
                conversation_id="thread-1",
                status="draft",
                age_seconds=2000,
            ),
            _mention_event(
                tweet_id="101",
                author_id="55",
                conversation_id="thread-1",
                status="cooldown",
                age_seconds=15,
            ),
            _mention_event(
                tweet_id="102",
                author_id="55",
                conversation_id="thread-1",
                status="error",
                age_seconds=10,
            ),
            _mention_event(
                tweet_id="103",
                author_id="77",
                conversation_id="thread-1",
                status="capped",
                age_seconds=8,
            ),
        ]
    )
    db_session.commit()
    assert in_cooldown(db_session, author_id="55", conversation_id="thread-1") is False


def test_in_cooldown_still_counts_recent_accepted_mentions(db_session):
    db_session.add(
        _mention_event(
            tweet_id="200",
            author_id="55",
            conversation_id="thread-2",
            status="posted",
            age_seconds=30,
        )
    )
    db_session.commit()
    assert in_cooldown(db_session, author_id="55", conversation_id="thread-2") is True
