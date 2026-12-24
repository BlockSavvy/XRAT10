import re
from typing import Dict, List

from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer


class SentimentAnalyzer:
    def __init__(self):
        self.analyzer = SentimentIntensityAnalyzer()

    def analyze_text(self, text: str) -> Dict[str, float]:
        return self.analyzer.polarity_scores(text or "")

    def get_sentiment_category(self, compound_score: float) -> str:
        if compound_score >= 0.5:
            return "strongly_positive"
        if 0.1 <= compound_score < 0.5:
            return "positive"
        if -0.1 < compound_score < 0.1:
            return "neutral"
        if -0.5 <= compound_score < -0.1:
            return "negative"
        return "strongly_negative"

    def stance_from_compound(self, compound_score: float) -> str:
        if compound_score >= 0.15:
            return "agree"
        if compound_score <= -0.15:
            return "disagree"
        return "neutral"

    def analyze_thread(self, replies: List[Dict]) -> Dict:
        sentiment_stats = {
            "total_replies": len(replies),
            "sentiment_counts": {
                "strongly_positive": 0,
                "positive": 0,
                "neutral": 0,
                "negative": 0,
                "strongly_negative": 0,
            },
            "notable_quotes": [],
            "sentiment_progression": [],
            "keywords": {},
            "percentages": {"with": 0.0, "against": 0.0, "neutral": 0.0},
            "stances": [],
        }

        if not replies:
            return sentiment_stats

        for reply in replies:
            scores = self.analyze_text(reply.get("text", ""))
            category = self.get_sentiment_category(scores["compound"])
            stance = self.stance_from_compound(scores["compound"])
            sentiment_stats["sentiment_counts"][category] += 1
            sentiment_stats["stances"].append(
                {
                    "id": reply.get("id"),
                    "author": reply.get("author"),
                    "text": reply.get("text", ""),
                    "stance": stance,
                    "compound": scores["compound"],
                    "likes": reply.get("likes", 0),
                }
            )
            created_at = reply.get("created_at")
            sentiment_stats["sentiment_progression"].append(
                {
                    "timestamp": created_at.isoformat() if hasattr(created_at, "isoformat") else created_at,
                    "compound_score": scores["compound"],
                }
            )
            if abs(scores["compound"]) > 0.5:
                sentiment_stats["notable_quotes"].append(
                    {
                        "text": reply.get("text", ""),
                        "author": reply.get("author", ""),
                        "score": scores["compound"],
                    }
                )
            for keyword in self._extract_keywords(reply.get("text", "")):
                sentiment_stats["keywords"][keyword] = sentiment_stats["keywords"].get(keyword, 0) + 1

        total = sentiment_stats["total_replies"]
        counts = sentiment_stats["sentiment_counts"]
        sentiment_stats["percentages"] = {
            "with": ((counts["strongly_positive"] + counts["positive"]) / total * 100),
            "against": ((counts["strongly_negative"] + counts["negative"]) / total * 100),
            "neutral": (counts["neutral"] / total * 100),
        }
        sentiment_stats["keywords"] = dict(
            sorted(sentiment_stats["keywords"].items(), key=lambda item: item[1], reverse=True)[:10]
        )
        return sentiment_stats

    def _extract_keywords(self, text: str) -> List[str]:
        cleaned = re.sub(r"@\w+|#\w+|https?://\S+", " ", (text or "").lower())
        cleaned = re.sub(r"[^a-z0-9\s]", " ", cleaned)
        stop = {
            "the", "be", "to", "of", "and", "a", "in", "that", "have", "i", "it",
            "for", "not", "on", "with", "he", "as", "you", "do", "at", "this",
            "from", "they", "we", "are", "was", "but", "just", "your", "about",
        }
        return [word for word in cleaned.split() if word not in stop and len(word) > 3]

    def get_response_tone(self, sentiment_stats: Dict) -> str:
        percentages = sentiment_stats.get("percentages") or {}
        with_pct = percentages.get("with", 0)
        against_pct = percentages.get("against", 0)
        if with_pct > 70:
            return "celebratory"
        if against_pct > 70:
            return "empathetic_firm"
        if with_pct > against_pct:
            return "positive_balanced"
        if against_pct > with_pct:
            return "diplomatic_balanced"
        return "neutral_analytical"
