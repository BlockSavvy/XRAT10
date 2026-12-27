import re
from typing import Dict, List, Optional


STANCES = ("agree", "disagree", "neutral")
VERDICTS = ("RATIO'D", "BACKED", "SPLIT", "MIXED", "MOSTLY NEUTRAL")
REPLY_CHAR_LIMIT = 240
_URL_RE = re.compile(
    r"(https?://\S+|www\.\S+|\b[a-z0-9.-]+\.(?:ai|sh|com|org|net|io|co|app|dev|xyz)(?:/\S*)?)",
    re.IGNORECASE,
)


def _empty_split() -> Dict[str, float]:
    return {"agree": 0.0, "disagree": 0.0, "neutral": 0.0}


def _normalize(counts: Dict[str, float]) -> Dict[str, float]:
    total = sum(counts.values())
    if total <= 0:
        return _empty_split()
    raw = {key: (counts[key] / total) * 100 for key in STANCES}
    rounded = {key: round(raw[key], 1) for key in STANCES}
    drift = round(100.0 - sum(rounded.values()), 1)
    if drift:
        leader = max(STANCES, key=lambda key: rounded[key])
        rounded[leader] = round(rounded[leader] + drift, 1)
    return rounded


def compute_raw_ratio(classified: List[Dict]) -> Dict[str, float]:
    """Engagement-weighted stance split across every captured reply."""
    counts = {key: 0.0 for key in STANCES}
    for item in classified:
        stance = item.get("stance") if item.get("stance") in STANCES else "neutral"
        weight = 1.0 + max(int(item.get("likes") or 0), 0)
        counts[stance] += weight
    return _normalize(counts)


def compute_true_ratio(classified: List[Dict]) -> Dict[str, float]:
    """Unweighted stance split across likely-human replies only."""
    counts = {key: 0.0 for key in STANCES}
    humans = [item for item in classified if not item.get("is_bot")]
    pool = humans if humans else classified
    for item in pool:
        stance = item.get("stance") if item.get("stance") in STANCES else "neutral"
        counts[stance] += 1.0
    return _normalize(counts)


def ratio_shift(raw: Dict[str, float], true: Dict[str, float]) -> Dict[str, float]:
    return {key: round(true.get(key, 0) - raw.get(key, 0), 1) for key in STANCES}


def leading_stance(split: Dict[str, float]) -> str:
    if not split or sum(split.values()) == 0:
        return "neutral"
    return max(STANCES, key=lambda key: split.get(key, 0))


def classify_verdict(split: Dict[str, float], humans: int = 1) -> str:
    """Map the likely-human agree/disagree/neutral spread to a mobile-readable verdict."""
    agree = float((split or {}).get("agree") or 0)
    disagree = float((split or {}).get("disagree") or 0)
    neutral = float((split or {}).get("neutral") or 0)
    if humans <= 0 or (agree + disagree + neutral) <= 0:
        return "MIXED"
    if neutral >= 50 and neutral > agree and neutral > disagree:
        return "MOSTLY NEUTRAL"
    if agree >= 50 and agree > disagree and agree >= neutral:
        return "BACKED"
    if disagree >= 50 and disagree > agree and disagree >= neutral:
        return "RATIO'D"
    if abs(agree - disagree) <= 12 and min(agree, disagree) >= 25:
        return "SPLIT"
    return "MIXED"


def strip_reply_urls(text: str) -> str:
    cleaned = _URL_RE.sub("", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -·,;")
    return cleaned


def _one_line_summary(summary: str, budget: int) -> str:
    text = strip_reply_urls(summary or "")
    text = re.sub(r"\s+", " ", text).strip()
    if not text or budget <= 0:
        return ""
    sentence = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)[0].strip()
    if len(sentence) <= budget:
        return sentence
    clipped = sentence[: max(budget - 1, 0)].rstrip(" ,;:-")
    return (clipped + "…") if clipped else ""


def compose_verdict_reply(
    split: Dict[str, float],
    humans: int,
    summary: str = "",
    verdict: Optional[str] = None,
    limit: int = REPLY_CHAR_LIMIT,
) -> str:
    """Build the live X reply: numbers and verdict first, no URLs, under 280 chars."""
    humans = max(int(humans or 0), 0)
    verdict = verdict or classify_verdict(split, humans)
    if humans <= 0:
        prefix = f"True Ratio: no scoreable human replies yet — Verdict: {verdict}."
    else:
        agree = float((split or {}).get("agree") or 0)
        disagree = float((split or {}).get("disagree") or 0)
        neutral = float((split or {}).get("neutral") or 0)
        noun = "human reply" if humans == 1 else "human replies"
        prefix = (
            f"True Ratio: {agree:.0f}% Agree · {disagree:.0f}% Disagree · "
            f"{neutral:.0f}% Neutral ({humans} {noun}) — Verdict: {verdict}."
        )
    prefix = strip_reply_urls(prefix)
    remaining = max(limit - len(prefix) - 1, 0)
    line = _one_line_summary(summary, remaining)
    text = f"{prefix} {line}".strip() if line else prefix
    text = strip_reply_urls(text)
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
        text = strip_reply_urls(text)
    return text[:limit]
