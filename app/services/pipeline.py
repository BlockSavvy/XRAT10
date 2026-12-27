import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Analysis, DailyUsage, utcnow
from app.services.bot_detection import BotDetector
from app.services.card import render_true_ratio_card
from app.services.demo import DEMO_TWEET_ID, demo_thread
from app.services.ratio import (
    classify_verdict,
    compose_verdict_reply,
    compute_raw_ratio,
    compute_true_ratio,
    ratio_shift,
)
from app.services.sentiment import SentimentAnalyzer
from app.services.stance import StanceAnalyzer
from app.services.x_api import XAPIClient, XAPIError

logger = logging.getLogger(__name__)


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def get_or_create_usage(db: Session) -> DailyUsage:
    day = today_utc()
    usage = db.query(DailyUsage).filter(DailyUsage.day == day).one_or_none()
    if usage is None:
        usage = DailyUsage(day=day)
        db.add(usage)
        db.flush()
    return usage


def find_cached_analysis(db: Session, tweet_id: str) -> Optional[Analysis]:
    settings = get_settings()
    row = (
        db.query(Analysis)
        .filter(Analysis.tweet_id == str(tweet_id), Analysis.is_demo.is_(False))
        .order_by(Analysis.created_at.desc())
        .first()
    )
    if not row:
        return None
    expires = _aware(row.cache_expires_at)
    if expires and expires > utcnow():
        return row
    created = _aware(row.created_at)
    if created and created > utcnow() - timedelta(seconds=settings.CACHE_TTL_SECONDS):
        return row
    return None


class AnalysisPipeline:
    def __init__(self, db: Session, x_client: Optional[XAPIClient] = None):
        self.db = db
        self.settings = get_settings()
        self.x_client = x_client or XAPIClient(self.settings)
        self.bots = BotDetector(threshold=self.settings.BOT_RISK_THRESHOLD)
        self.sentiment = SentimentAnalyzer()
        self.stance = StanceAnalyzer(self.sentiment)

    async def analyze_tweet(
        self,
        tweet_id: str,
        *,
        use_cache: bool = True,
        demo: bool = False,
        count_usage: bool = True,
    ) -> Analysis:
        if demo:
            thread = demo_thread()
            return await self._run_and_store(thread["original"], thread["replies"], is_demo=True, x_reads=0)

        if use_cache:
            cached = find_cached_analysis(self.db, tweet_id)
            if cached:
                usage = get_or_create_usage(self.db)
                usage.cache_hits += 1
                self.db.commit()
                cached.from_cache = True
                return cached

        if not self.settings.x_read_configured:
            raise XAPIError(
                "X API is not configured. Use Demo Analysis, or set X_BEARER_TOKEN.",
                status_code=503,
            )

        original = self.x_client.get_tweet(tweet_id)
        conversation_id = original.get("conversation_id") or original.get("id")
        replies = self.x_client.get_conversation_replies(conversation_id, cap=self.settings.MAX_REPLIES_PER_SCAN)
        return await self._run_and_store(
            original,
            replies,
            is_demo=False,
            x_reads=self.x_client.read_count,
            count_usage=count_usage,
        )

    async def analyze_demo(self) -> Analysis:
        thread = demo_thread()
        return await self._run_and_store(thread["original"], thread["replies"], is_demo=True, x_reads=0)

    async def _run_and_store(
        self,
        original: Dict[str, Any],
        replies: list,
        *,
        is_demo: bool,
        x_reads: int,
        count_usage: bool = True,
    ) -> Analysis:
        scored_replies = []
        bot_count = 0
        for reply in replies:
            is_bot, factors = self.bots.score_reply(reply, replies)
            item = dict(reply)
            item["is_bot"] = is_bot
            item["bot_factors"] = factors
            scored_replies.append(item)
            if is_bot:
                bot_count += 1

        stance = await self.stance.analyze(original.get("text") or "", scored_replies)
        classified = stance["classified"]
        # Keep bot flags from the detector even if stance rebuilt the list.
        bot_ids = {str(item.get("id")) for item in scored_replies if item.get("is_bot")}
        demo_stances = {
            str(item.get("id")): item.get("demo_stance")
            for item in scored_replies
            if item.get("demo_stance") in {"agree", "disagree", "neutral"}
        }
        for item in classified:
            item["is_bot"] = str(item.get("id")) in bot_ids
            if is_demo and str(item.get("id")) in demo_stances:
                item["stance"] = demo_stances[str(item.get("id"))]
        if is_demo:
            stance["source"] = "demo-labeled"
            humans = [item for item in classified if not item.get("is_bot")]
            quote = next((item for item in humans if item.get("stance") == "agree"), humans[0] if humans else None)
            if quote:
                stance["top_quote"] = {"author": quote.get("author") or "", "text": quote.get("text") or ""}
            true_preview = compute_true_ratio(classified)
            stance["summary"] = (
                f"Demo True Ratio: {true_preview['agree']:.0f}% agree, {true_preview['disagree']:.0f}% disagree, "
                f"{true_preview['neutral']:.0f}% neutral among likely-human replies. Sample thread, labeled as demo."
            )

        raw = compute_raw_ratio(classified)
        true = compute_true_ratio(classified)
        shift = ratio_shift(raw, true)
        total = len(classified)
        human_count = total - bot_count
        bot_pct = (bot_count / total * 100) if total else 0.0
        verdict = classify_verdict(true, human_count)
        reply_draft = compose_verdict_reply(
            true,
            human_count,
            stance.get("summary") or stance.get("reply_draft") or "",
            verdict,
        )
        stance["reply_draft"] = reply_draft

        vader = self.sentiment.analyze_thread(scored_replies)
        top_quote = stance.get("top_quote") or {}
        payload = {
            "original_text": original.get("text") or "",
            "original_author": original.get("author") or "",
            "true": true,
            "raw": raw,
            "shift": shift,
            "bot_percentage": bot_pct,
            "total_replies": total,
            "human_replies": human_count,
            "top_quote": top_quote.get("text") or "",
            "top_quote_author": top_quote.get("author") or "",
            "is_demo": is_demo,
            "verdict": verdict,
            "classified": classified,
            "themes": stance.get("themes") or [],
            "vader": vader,
            "stance_source": stance.get("source"),
        }
        card_png = render_true_ratio_card(payload)

        analysis = Analysis(
            tweet_id=str(original.get("id") or DEMO_TWEET_ID),
            conversation_id=str(original.get("conversation_id") or original.get("id") or ""),
            original_text=original.get("text") or "",
            original_author=original.get("author") or "",
            original_author_id=str(original.get("author_id") or ""),
            created_at=utcnow(),
            cache_expires_at=utcnow() + timedelta(seconds=self.settings.CACHE_TTL_SECONDS),
            total_replies=total,
            human_replies=human_count,
            bots_filtered=bot_count,
            bot_percentage=round(bot_pct, 2),
            raw_agree=raw["agree"],
            raw_disagree=raw["disagree"],
            raw_neutral=raw["neutral"],
            true_agree=true["agree"],
            true_disagree=true["disagree"],
            true_neutral=true["neutral"],
            engagement_likes=int(original.get("likes") or 0),
            engagement_replies=int(original.get("replies") or total),
            engagement_retweets=int(original.get("retweets") or 0),
            stance_source=stance.get("source") or "vader",
            summary=stance.get("summary") or "",
            reply_draft=reply_draft,
            top_quote=top_quote.get("text") or "",
            top_quote_author=top_quote.get("author") or "",
            payload_json=json.dumps(payload, default=str),
            card_png=card_png,
            is_demo=is_demo,
        )
        self.db.add(analysis)
        if count_usage and not is_demo:
            usage = get_or_create_usage(self.db)
            usage.scans += 1
            usage.x_reads += x_reads
        self.db.commit()
        self.db.refresh(analysis)
        return analysis


def analysis_view_model(analysis: Analysis) -> Dict[str, Any]:
    payload = {}
    try:
        payload = json.loads(analysis.payload_json or "{}")
    except json.JSONDecodeError:
        payload = {}
    return {
        "analysis": analysis,
        "payload": payload,
        "true": {
            "agree": analysis.true_agree,
            "disagree": analysis.true_disagree,
            "neutral": analysis.true_neutral,
        },
        "raw": {
            "agree": analysis.raw_agree,
            "disagree": analysis.raw_disagree,
            "neutral": analysis.raw_neutral,
        },
        "shift": ratio_shift(
            {"agree": analysis.raw_agree, "disagree": analysis.raw_disagree, "neutral": analysis.raw_neutral},
            {"agree": analysis.true_agree, "disagree": analysis.true_disagree, "neutral": analysis.true_neutral},
        ),
        "classified": payload.get("classified") or [],
        "themes": payload.get("themes") or [],
        "vader": payload.get("vader") or {},
    }
