import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Dict, List, Tuple


_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_MENTION_RE = re.compile(r"@\w+")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")
_WHITESPACE_RE = re.compile(r"\s+")
_TRAILING_DIGITS_RE = re.compile(r"\d{5,}$")
_DEFAULT_AVATAR_MARKERS = (
    "default_profile_images",
    "default_profile_normal",
    "default_profile.png",
    "default_profile.",
)
_TRIVIAL_REPLIES = {
    "yes",
    "no",
    "ok",
    "okay",
    "true",
    "false",
    "this",
    "lol",
    "lmao",
    "based",
    "agreed",
    "agree",
    "same",
    "facts",
    "real",
    "yep",
    "nope",
    "sure",
}
_GENERIC_LOW_EFFORT = {
    "so true",
    "exactly this",
    "this right here",
    "wake up",
    "wake up people",
    "follow me",
    "check my profile",
    "check my bio",
    "dm me",
    "link in bio",
    "nice",
    "wow",
    "omg",
}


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


def _username_from(user_data: Dict, reply: Dict | None = None) -> str:
    user_data = user_data or {}
    reply = reply or {}
    for key in ("username", "screen_name"):
        value = user_data.get(key)
        if value:
            return str(value).lstrip("@").strip()
    author = reply.get("author")
    if author:
        return str(author).lstrip("@").strip()
    return ""


def _normalize_reply_text(text: str) -> str:
    haystack = (text or "").lower()
    haystack = _URL_RE.sub(" ", haystack)
    haystack = _MENTION_RE.sub(" ", haystack)
    haystack = _NON_ALNUM_RE.sub(" ", haystack)
    return _WHITESPACE_RE.sub(" ", haystack).strip()


def _texts_essentially_same(left: str, right: str) -> bool:
    if not left or not right:
        return False
    if left == right:
        return True
    if min(len(left), len(right)) < 18:
        return False
    return SequenceMatcher(None, left, right).ratio() >= 0.92


def _is_trivial_reply(normalized: str) -> bool:
    if not normalized:
        return True
    words = normalized.split()
    if len(words) <= 1:
        return True
    return normalized in _TRIVIAL_REPLIES


class BotDetector:
    def __init__(self, threshold: float = 0.5):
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
        username = _username_from(user_data)
        tweet_frequency = statuses_count / max(account_age_days, 1)

        risk_factors: Dict[str, float] = {}
        risk_factors["account_age_risk"] = self._calculate_age_risk(account_age_days)
        risk_factors["tweet_frequency_risk"] = self._calculate_frequency_risk(tweet_frequency)
        risk_factors["profile_completion_risk"] = 1 - self._check_profile_completion(user_data)
        follower_ratio = followers_count / max(friends_count, 1)
        risk_factors["follower_ratio_risk"] = self._calculate_ratio_risk(
            follower_ratio, followers_count, friends_count
        )
        risk_factors["low_follower_risk"] = self._calculate_low_follower_risk(
            followers_count, friends_count, tweet_frequency, account_age_days
        )
        default_avatar = self._has_default_avatar(user_data)
        risk_factors["default_avatar_risk"] = 1.0 if default_avatar else 0.0
        # Backwards-compatible alias used by older callers / cards.
        risk_factors["default_profile_risk"] = risk_factors["default_avatar_risk"]
        risk_factors["handle_pattern_risk"] = self._handle_pattern_risk(username)
        risk_factors["spam_pattern_risk"] = self._check_spam_patterns(user_data.get("description") or "")

        weights = {
            "account_age_risk": 0.16,
            "tweet_frequency_risk": 0.14,
            "follower_ratio_risk": 0.16,
            "low_follower_risk": 0.16,
            "profile_completion_risk": 0.12,
            "default_avatar_risk": 0.12,
            "handle_pattern_risk": 0.14,
        }
        overall_risk = sum(risk_factors[factor] * weights[factor] for factor in weights)
        spam_boost = self._spam_boost(risk_factors["spam_pattern_risk"])
        overall_risk = min(1.0, overall_risk + spam_boost)
        risk_factors["spam_boost"] = round(spam_boost, 4)
        risk_factors["overall_risk"] = round(overall_risk, 4)
        return overall_risk > self.threshold, risk_factors

    def score_reply(self, reply: Dict, sibling_replies: List[Dict] | None = None) -> Tuple[bool, Dict[str, float]]:
        reply = reply or {}
        user = dict(reply.get("user") or {})
        if not user.get("username") and not user.get("screen_name") and reply.get("author"):
            user["username"] = reply.get("author")
        is_bot, factors = self.analyze_account(user)
        siblings = sibling_replies or [reply]
        pattern = self.analyze_tweet_pattern(siblings)
        text = (reply.get("text") or "").lower()
        url_heavy = text.count("http") >= 2
        mention_heavy = text.count("@") >= 4
        duplicate = pattern.get("duplicate_content_ratio", 0) > 0.4
        pattern_boost = 0.0
        if url_heavy:
            pattern_boost += 0.08
        if mention_heavy:
            pattern_boost += 0.08
        author = reply.get("author") or user.get("username") or ""
        if duplicate and author and sum(1 for item in siblings if item.get("author") == author) > 2:
            pattern_boost += 0.1
        coordination_boost = self._coordination_boost(reply, siblings)
        pattern_boost += coordination_boost
        if self._is_low_effort_spam(reply, factors):
            pattern_boost += 0.1
        overall = min(1.0, factors["overall_risk"] + pattern_boost)
        factors["coordination_boost"] = round(coordination_boost, 4)
        factors["pattern_boost"] = round(pattern_boost, 4)
        factors["overall_risk"] = round(overall, 4)
        factors["tweet_pattern"] = pattern
        return overall > self.threshold, factors

    def _calculate_age_risk(self, age_days: int) -> float:
        if age_days < 7:
            return 1.0
        if age_days < 30:
            return 0.85
        if age_days < 90:
            return 0.55
        if age_days < 180:
            return 0.3
        return 0.05

    def _calculate_frequency_risk(self, tweets_per_day: float) -> float:
        if tweets_per_day > 100:
            return 1.0
        if tweets_per_day > 50:
            return 0.8
        if tweets_per_day > 20:
            return 0.5
        if tweets_per_day > 10:
            return 0.3
        return 0.05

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

    def _calculate_ratio_risk(self, follower_ratio: float, followers_count: int = 0, friends_count: int = 0) -> float:
        if followers_count < 10 and friends_count >= 100:
            return 1.0
        if followers_count < 15 and friends_count >= 250:
            return 0.95
        if follower_ratio < 0.01:
            return 1.0
        if follower_ratio < 0.1:
            return 0.8
        if follower_ratio < 0.5:
            return 0.5
        if follower_ratio < 1.0:
            return 0.3
        return 0.05

    def _calculate_low_follower_risk(
        self,
        followers_count: int,
        friends_count: int,
        tweets_per_day: float,
        age_days: int,
    ) -> float:
        if followers_count >= 50:
            risk = 0.0
        elif followers_count < 15:
            risk = 0.85
        else:
            risk = 0.4

        if followers_count < 50 and tweets_per_day > 20:
            risk = max(risk, 0.9)
        if followers_count < 15 and tweets_per_day > 10:
            risk = max(risk, 0.95)
        if followers_count < 10 and friends_count >= 100:
            risk = max(risk, 1.0)
        if followers_count < 15 and friends_count >= 200:
            risk = max(risk, 0.95)
        if age_days < 30 and followers_count < 50:
            risk = max(risk, 0.9)
        elif age_days < 90 and followers_count < 15:
            risk = max(risk, 0.85)
        return risk

    def _has_default_avatar(self, user_data: Dict) -> bool:
        if user_data.get("default_profile") or user_data.get("default_profile_image"):
            return True
        url = str(user_data.get("profile_image_url") or "").strip().lower()
        if not url:
            return True
        return any(marker in url for marker in _DEFAULT_AVATAR_MARKERS)

    def _handle_pattern_risk(self, username: str) -> float:
        handle = (username or "").lstrip("@").strip()
        if not handle:
            return 0.0
        if _TRAILING_DIGITS_RE.search(handle):
            return 1.0
        digits = sum(1 for char in handle if char.isdigit())
        if digits >= 5 and (digits / max(len(handle), 1)) >= 0.4:
            return 0.9
        return 0.0

    def _check_spam_patterns(self, text: str) -> float:
        haystack = (text or "").lower()
        matches = sum(1 for pattern in self.suspicious_patterns if re.search(pattern, haystack))
        if matches == 0:
            return 0.0
        return min(0.4 + 0.3 * matches, 1.0)

    def _spam_boost(self, spam_pattern_risk: float) -> float:
        if spam_pattern_risk <= 0:
            return 0.0
        return min(0.35, 0.18 + 0.17 * spam_pattern_risk)

    def _reply_author(self, reply: Dict) -> str:
        user = reply.get("user") or {}
        return (
            str(reply.get("author") or "").strip()
            or str(user.get("username") or user.get("screen_name") or "").strip()
        )

    def _coordination_boost(self, reply: Dict, sibling_replies: List[Dict]) -> float:
        normalized = _normalize_reply_text(reply.get("text") or "")
        if not normalized:
            return 0.0
        authors = set()
        current_author = self._reply_author(reply)
        if current_author:
            authors.add(current_author.lower())
        for item in sibling_replies or []:
            other = _normalize_reply_text(item.get("text") or "")
            if not _texts_essentially_same(normalized, other):
                continue
            author = self._reply_author(item)
            if author:
                authors.add(author.lower())
        distinct = len(authors)
        if _is_trivial_reply(normalized):
            return 0.12 if distinct >= 5 else 0.0
        if distinct >= 3:
            return 0.24
        if distinct >= 2:
            return 0.2
        return 0.0

    def _is_low_effort_spam(self, reply: Dict, factors: Dict[str, float]) -> bool:
        normalized = _normalize_reply_text(reply.get("text") or "")
        raw = (reply.get("text") or "").strip()
        generic = (
            not normalized
            or _is_trivial_reply(normalized)
            or normalized in _GENERIC_LOW_EFFORT
            or (len(normalized.split()) <= 3 and len(raw) <= 24)
        )
        if not generic:
            return False
        low_rep = (
            factors.get("low_follower_risk", 0) >= 0.4
            or factors.get("default_avatar_risk", 0) >= 1.0
            or factors.get("handle_pattern_risk", 0) >= 0.9
            or factors.get("account_age_risk", 0) >= 0.55
        )
        return low_rep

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
