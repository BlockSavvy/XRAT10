from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import Boolean, DateTime, Float, Integer, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Analysis(Base):
    __tablename__ = "analyses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    tweet_id: Mapped[str] = mapped_column(String(32), index=True)
    conversation_id: Mapped[str] = mapped_column(String(32), index=True, default="")
    original_text: Mapped[str] = mapped_column(Text, default="")
    original_author: Mapped[str] = mapped_column(String(64), default="")
    original_author_id: Mapped[str] = mapped_column(String(32), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    cache_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    total_replies: Mapped[int] = mapped_column(Integer, default=0)
    human_replies: Mapped[int] = mapped_column(Integer, default=0)
    bots_filtered: Mapped[int] = mapped_column(Integer, default=0)
    bot_percentage: Mapped[float] = mapped_column(Float, default=0.0)

    raw_agree: Mapped[float] = mapped_column(Float, default=0.0)
    raw_disagree: Mapped[float] = mapped_column(Float, default=0.0)
    raw_neutral: Mapped[float] = mapped_column(Float, default=0.0)
    true_agree: Mapped[float] = mapped_column(Float, default=0.0)
    true_disagree: Mapped[float] = mapped_column(Float, default=0.0)
    true_neutral: Mapped[float] = mapped_column(Float, default=0.0)

    engagement_likes: Mapped[int] = mapped_column(Integer, default=0)
    engagement_replies: Mapped[int] = mapped_column(Integer, default=0)
    engagement_retweets: Mapped[int] = mapped_column(Integer, default=0)

    stance_source: Mapped[str] = mapped_column(String(32), default="vader")
    summary: Mapped[str] = mapped_column(Text, default="")
    reply_draft: Mapped[str] = mapped_column(Text, default="")
    top_quote: Mapped[str] = mapped_column(Text, default="")
    top_quote_author: Mapped[str] = mapped_column(String(64), default="")
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    card_png: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    from_cache: Mapped[bool] = mapped_column(Boolean, default=False)

    # Compatibility aliases used by older templates / stats
    @property
    def date(self) -> datetime:
        return self.created_at

    @property
    def sentiment_positive(self) -> float:
        return self.true_agree

    @property
    def sentiment_negative(self) -> float:
        return self.true_disagree

    @property
    def sentiment_neutral(self) -> float:
        return self.true_neutral

    @property
    def with_pct(self) -> float:
        return self.true_agree

    @property
    def against_pct(self) -> float:
        return self.true_disagree

    @property
    def neutral_pct(self) -> float:
        return self.true_neutral

    @property
    def bot_pct(self) -> float:
        return self.bot_percentage

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "tweet_id": self.tweet_id,
            "conversation_id": self.conversation_id,
            "original_text": self.original_text,
            "original_author": self.original_author,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "total_replies": self.total_replies,
            "human_replies": self.human_replies,
            "bots_filtered": self.bots_filtered,
            "bot_percentage": self.bot_percentage,
            "raw": {
                "agree": self.raw_agree,
                "disagree": self.raw_disagree,
                "neutral": self.raw_neutral,
            },
            "true": {
                "agree": self.true_agree,
                "disagree": self.true_disagree,
                "neutral": self.true_neutral,
            },
            "stance_source": self.stance_source,
            "summary": self.summary,
            "reply_draft": self.reply_draft,
            "top_quote": self.top_quote,
            "top_quote_author": self.top_quote_author,
            "is_demo": self.is_demo,
            "card_url": f"/api/v1/analyses/{self.id}/card.png",
        }


class MentionEvent(Base):
    __tablename__ = "mention_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    mention_tweet_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    mention_author_id: Mapped[str] = mapped_column(String(32), default="")
    mention_author: Mapped[str] = mapped_column(String(64), default="")
    parent_tweet_id: Mapped[str] = mapped_column(String(32), index=True, default="")
    conversation_id: Mapped[str] = mapped_column(String(32), default="")
    analysis_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    dry_run: Mapped[bool] = mapped_column(Boolean, default=True)
    reply_tweet_id: Mapped[str] = mapped_column(String(32), default="")
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class BotState(Base):
    __tablename__ = "bot_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DailyUsage(Base):
    __tablename__ = "daily_usage"
    __table_args__ = (UniqueConstraint("day", name="uq_daily_usage_day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    day: Mapped[str] = mapped_column(String(10), index=True)
    scans: Mapped[int] = mapped_column(Integer, default=0)
    x_reads: Mapped[int] = mapped_column(Integer, default=0)
    replies_posted: Mapped[int] = mapped_column(Integer, default=0)
    cache_hits: Mapped[int] = mapped_column(Integer, default=0)


class BotCredential(Base):
    """OAuth 1.0a user-context tokens for the configured @AskXRatio bot account."""

    __tablename__ = "bot_credentials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    screen_name: Mapped[str] = mapped_column(String(64), default="")
    access_token: Mapped[str] = mapped_column(Text, default="")
    access_token_secret: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
