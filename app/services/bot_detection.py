import re
from datetime import datetime, timezone
from typing import Dict, List, Tuple


def _parse_created_at(value) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    if isinstance(value, str) and value:
        text = value.replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(text)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed
        except ValueError:
            pass
    return datetime.now(timezone.utc)


class BotDetector:
    def __init__(self, threshold: float = 0.6):
        self.threshold = threshold
        # Tight spam phrases. Broad niche terms like "crypto" or "work from home"
        # are intentionally excluded so legitimate accounts are not flagged.
        self.suspicious_patterns = [
            r"buy\s+followers",
            r"earn\s+money\s+fast",
            r"make\s+\$\d+\s+(a\s+)?day",
            r"binary\s+options",
            r"dm\s+for\s+(promo|collab|paid)",
            r"follow\s+back\s+always",
            r"cash\s*app\s+flip",
            r"whatsapp\s+\+?\d{8,}",
            r"click\s+(the\s+)?link\s+in\s+(my\s+)?bio\s+to\s+earn",
        ]

    def analyze_account(self, user_data: Dict) -> Tuple[bool, Dict[str, float]]:
        user_data = user_data or {}
        created_at = _parse_created_at(user_data.get("created_at"))
        now = datetime.now(timezone.utc)
        account_age_days = max((now - created_at).days, 0)

        metrics = user_data.get("public_metrics") or {}
        statuses_count = int(user_data.get("statuses_count") or metrics.get("tweet_count") or 0)
        followers_count = int(user_data.get("followers_count") or metrics.get("followers_count") or 0)
        friends_count = int(
            user_data.get("friends_count")
            or user_data.get("following_count")
            or metrics.get("following_count")
            or 0
        )

        risk_factors: Dict[str, float] = {}
        risk_factors["account_age_risk"] = self._calculate_age_risk(account_age_days)
        tweet_frequency = statuses_count / max(account_age_days, 1)
        risk_factors["tweet_frequency_risk"] = self._calculate_frequency_risk(tweet_frequency)
        risk_factors["profile_completion_risk"] = 1 - self._check_profile_completion(user_data)
        follower_ratio = followers_count / max(friends_count, 1)
        risk_factors["follower_ratio_risk"] = self._calculate_ratio_risk(follower_ratio)
        default_profile = bool(user_data.get("default_profile") or user_data.get("default_profile_image"))
        risk_factors["default_profile_risk"] = 1.0 if default_profile else 0.0
        risk_factors["spam_pattern_risk"] = self._check_spam_patterns(user_data.get("description") or "")

        weights = {
            "account_age_risk": 0.2,
            "tweet_frequency_risk": 0.2,
            "profile_completion_risk": 0.15,
            "follower_ratio_risk": 0.15,
            "default_profile_risk": 0.1,
            "spam_pattern_risk": 0.2,
        }
        overall_risk = sum(risk_factors[factor] * weights[factor] for factor in weights)
        risk_factors["overall_risk"] = round(overall_risk, 4)
        return overall_risk > self.threshold, risk_factors

    def score_reply(self, reply: Dict, sibling_replies: List[Dict] | None = None) -> Tuple[bool, Dict[str, float]]:
        is_bot, factors = self.analyze_account(reply.get("user") or {})
        pattern = self.analyze_tweet_pattern(sibling_replies or [reply])
        text = (reply.get("text") or "").lower()
        url_heavy = text.count("http") >= 2
        mention_heavy = text.count("@") >= 4
        duplicate = pattern.get("duplicate_content_ratio", 0) > 0.4
        pattern_boost = 0.0
        if url_heavy:
            pattern_boost += 0.08
        if mention_heavy:
            pattern_boost += 0.08
        if duplicate and (reply.get("author") or "") and sum(
            1 for item in (sibling_replies or []) if item.get("author") == reply.get("author")
        ) > 2:
            pattern_boost += 0.1
        overall = min(1.0, factors["overall_risk"] + pattern_boost)
        factors["pattern_boost"] = round(pattern_boost, 4)
        factors["overall_risk"] = round(overall, 4)
        factors["tweet_pattern"] = pattern
        return overall > self.threshold, factors

    def _calculate_age_risk(self, age_days: int) -> float:
        if age_days < 7:
            return 1.0
        if age_days < 30:
            return 0.8
        if age_days < 90:
            return 0.5
        if age_days < 180:
            return 0.3
        return 0.1

    def _calculate_frequency_risk(self, tweets_per_day: float) -> float:
        if tweets_per_day > 100:
            return 1.0
        if tweets_per_day > 50:
            return 0.8
        if tweets_per_day > 20:
            return 0.5
        if tweets_per_day > 10:
            return 0.3
        return 0.1

    def _check_profile_completion(self, user_data: Dict) -> float:
        fields = [
            user_data.get("name"),
            user_data.get("description"),
            user_data.get("location"),
            user_data.get("profile_image_url"),
            user_data.get("profile_banner_url") or user_data.get("url"),
        ]
        completed = sum(1 for field in fields if field)
        return completed / len(fields)

    def _calculate_ratio_risk(self, follower_ratio: float) -> float:
        if follower_ratio < 0.01:
            return 1.0
        if follower_ratio < 0.1:
            return 0.8
        if follower_ratio < 0.5:
            return 0.5
        if follower_ratio < 1.0:
            return 0.3
        return 0.1

    def _check_spam_patterns(self, text: str) -> float:
        haystack = (text or "").lower()
        matches = sum(1 for pattern in self.suspicious_patterns if re.search(pattern, haystack))
        if matches == 0:
            return 0.0
        return min(0.4 + 0.3 * matches, 1.0)

    def analyze_tweet_pattern(self, tweets: List[Dict]) -> Dict[str, float]:
        pattern_metrics = {
            "duplicate_content_ratio": 0.0,
            "api_source_ratio": 0.0,
            "mention_ratio": 0.0,
            "url_ratio": 0.0,
            "timing_regularity": 0.0,
        }
        if not tweets:
            return pattern_metrics

        unique_texts = {tweet.get("text", "") for tweet in tweets}
        pattern_metrics["duplicate_content_ratio"] = 1 - (len(unique_texts) / len(tweets))

        api_sources = sum(1 for tweet in tweets if "api" in str(tweet.get("source", "")).lower())
        pattern_metrics["api_source_ratio"] = api_sources / len(tweets)

        total_mentions = sum(str(tweet.get("text", "")).count("@") for tweet in tweets)
        total_urls = sum(len(re.findall(r"https?://", str(tweet.get("text", "")))) for tweet in tweets)
        pattern_metrics["mention_ratio"] = total_mentions / len(tweets)
        pattern_metrics["url_ratio"] = total_urls / len(tweets)

        timestamps = []
        for tweet in tweets:
            created = tweet.get("created_at")
            if created:
                timestamps.append(_parse_created_at(created))
        if len(timestamps) > 1:
            timestamps.sort()
            intervals = [
                (timestamps[i] - timestamps[i - 1]).total_seconds() for i in range(1, len(timestamps))
            ]
            avg_interval = sum(intervals) / len(intervals)
            variance = sum((item - avg_interval) ** 2 for item in intervals) / len(intervals)
            pattern_metrics["timing_regularity"] = 1 / (1 + variance / 3600)

        return pattern_metrics
