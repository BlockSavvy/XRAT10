import json
import logging
import re
from typing import Any, Dict, List, Optional

import httpx

from app.core.config import get_settings
from app.services.ratio import classify_verdict, compose_verdict_reply, compute_true_ratio, leading_stance
from app.services.sentiment import SentimentAnalyzer

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You classify X replies against the ORIGINAL post's actual question or claim.
Return JSON only with this shape:
{
  "stances": [{"id": "reply id", "stance": "agree"|"disagree"|"neutral", "quote_worthy": true|false}],
  "themes": ["short theme", "..."],
  "top_quote": {"author": "handle", "text": "quote"},
  "summary": "one concise sentence on the dominant human pushback or consensus, no engagement bait, no follow/like asks, no URLs",
  "reply_draft": "optional one-line consensus note; the bot will prepend True Ratio numbers and a verdict. No URLs, no hashtags, no engagement bait"
}
Rules:
- Agree means the reply supports the original claim or answers the question affirmatively.
- Disagree means the reply rejects the claim or answers negatively.
- Neutral means mixed, off-topic, or unclear.
- Prefer human, specific replies for quotes.
- Never invent replies that were not provided.
"""


class StanceAnalyzer:
    def __init__(self, sentiment: Optional[SentimentAnalyzer] = None):
        self.sentiment = sentiment or SentimentAnalyzer()
        self.settings = get_settings()

    async def analyze(self, original_text: str, replies: List[Dict[str, Any]]) -> Dict[str, Any]:
        fallback = self._vader_fallback(original_text, replies)
        if not self.settings.xai_configured:
            return fallback
        try:
            grok = await self._call_xai(original_text, replies)
            return self._merge(fallback, grok, replies)
        except Exception as exc:
            logger.warning("xAI stance analysis failed, using VADER fallback: %s", exc)
            fallback["fallback_reason"] = "xai_error"
            return fallback

    def _vader_fallback(self, original_text: str, replies: List[Dict[str, Any]]) -> Dict[str, Any]:
        classified = []
        for reply in replies:
            scores = self.sentiment.analyze_text(reply.get("text", ""))
            classified.append(
                {
                    "id": reply.get("id"),
                    "author": reply.get("author"),
                    "text": reply.get("text", ""),
                    "stance": self.sentiment.stance_from_compound(scores["compound"]),
                    "compound": scores["compound"],
                    "likes": reply.get("likes", 0),
                    "is_bot": reply.get("is_bot", False),
                    "quote_worthy": abs(scores["compound"]) > 0.45 and not reply.get("is_bot"),
                }
            )
        humans = [item for item in classified if not item.get("is_bot")]
        quote_pool = [item for item in humans if item.get("quote_worthy")] or humans or classified
        top = max(quote_pool, key=lambda item: abs(item.get("compound") or 0), default=None)
        true_split = compute_true_ratio(classified)
        leader = leading_stance(true_split)
        summary = self._fallback_summary(original_text, true_split, leader, len(replies), len(humans))
        return {
            "source": "vader",
            "classified": classified,
            "themes": [],
            "top_quote": {
                "author": (top or {}).get("author") or "",
                "text": (top or {}).get("text") or "",
            },
            "summary": summary,
            "reply_draft": compose_verdict_reply(
                true_split,
                len(humans),
                summary,
                classify_verdict(true_split, len(humans)),
            ),
        }

    async def _call_xai(self, original_text: str, replies: List[Dict[str, Any]]) -> Dict[str, Any]:
        compact = [
            {
                "id": reply.get("id"),
                "author": reply.get("author"),
                "text": (reply.get("text") or "")[:400],
                "likes": reply.get("likes", 0),
                "likely_bot": bool(reply.get("is_bot")),
            }
            for reply in replies[: self.settings.MAX_REPLIES_PER_SCAN]
        ]
        payload = {
            "model": self.settings.XAI_MODEL,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps(
                        {"original_post": original_text, "replies": compact},
                        ensure_ascii=False,
                    ),
                },
            ],
        }
        headers = {
            "Authorization": f"Bearer {self.settings.XAI_API_KEY}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=self.settings.XAI_TIMEOUT_SECONDS) as client:
            response = await client.post(
                f"{self.settings.XAI_BASE_URL.rstrip('/')}/chat/completions",
                headers=headers,
                json=payload,
            )
        if response.status_code >= 400:
            raise RuntimeError(f"xAI HTTP {response.status_code}")
        data = response.json()
        content = data["choices"][0]["message"]["content"]
        return self._parse_json(content)

    def _parse_json(self, content: str) -> Dict[str, Any]:
        text = (content or "").strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?", "", text).strip()
            text = re.sub(r"```$", "", text).strip()
        return json.loads(text)

    def _merge(self, fallback: Dict[str, Any], grok: Dict[str, Any], replies: List[Dict[str, Any]]) -> Dict[str, Any]:
        by_id = {str(item.get("id")): item for item in grok.get("stances") or [] if item.get("id") is not None}
        classified = []
        fallback_by_id = {str(item.get("id")): item for item in fallback["classified"]}
        for reply in replies:
            rid = str(reply.get("id"))
            grok_item = by_id.get(rid) or {}
            stance = grok_item.get("stance")
            if stance not in {"agree", "disagree", "neutral"}:
                stance = fallback_by_id.get(rid, {}).get("stance", "neutral")
            classified.append(
                {
                    "id": reply.get("id"),
                    "author": reply.get("author"),
                    "text": reply.get("text", ""),
                    "stance": stance,
                    "compound": fallback_by_id.get(rid, {}).get("compound", 0),
                    "likes": reply.get("likes", 0),
                    "is_bot": reply.get("is_bot", False),
                    "quote_worthy": bool(grok_item.get("quote_worthy")),
                }
            )
        top = grok.get("top_quote") or fallback.get("top_quote") or {}
        summary = self._sanitize(grok.get("summary") or fallback["summary"])
        humans = [item for item in classified if not item.get("is_bot")]
        true_split = compute_true_ratio(classified)
        note = self._sanitize(grok.get("reply_draft") or summary or fallback["reply_draft"])
        draft = compose_verdict_reply(
            true_split,
            len(humans) if humans else len(classified),
            note,
            classify_verdict(true_split, len(humans) if humans else len(classified)),
        )
        return {
            "source": "xai",
            "classified": classified,
            "themes": grok.get("themes") or [],
            "top_quote": {
                "author": top.get("author") or "",
                "text": top.get("text") or "",
            },
            "summary": summary,
            "reply_draft": draft,
        }

    def _sanitize(self, text: str) -> str:
        cleaned = re.sub(r"https?://\S+", "", text or "")
        cleaned = re.sub(r"www\.\S+", "", cleaned)
        cleaned = re.sub(r"#\w+", "", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        bait = ["follow for", "like and", "retweet", "drop a comment"]
        lowered = cleaned.lower()
        if any(phrase in lowered for phrase in bait):
            cleaned = re.sub(r"(?i)follow for[^.]*\.?", "", cleaned).strip()
        return cleaned

    def _fallback_summary(self, original_text: str, split: Dict[str, float], leader: str, total: int, humans: int) -> str:
        if total == 0:
            return "No public replies were available to score on this post yet."
        snippet = (original_text or "this post").strip()
        if len(snippet) > 90:
            snippet = snippet[:87] + "..."
        return (
            f"True Ratio on “{snippet}”: {split['agree']:.0f}% agree, "
            f"{split['disagree']:.0f}% disagree, {split['neutral']:.0f}% neutral "
            f"across {humans} likely-human replies. Leading stance: {leader}."
        )

    def _fallback_reply(self, split: Dict[str, float], leader: str, humans: int) -> str:
        summary = ""
        if humans:
            summary = f"Likely-human replies lean {leader}."
        return compose_verdict_reply(split, humans, summary, classify_verdict(split, humans))
