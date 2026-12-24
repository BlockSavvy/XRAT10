from typing import Dict, Iterable, List


STANCES = ("agree", "disagree", "neutral")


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
