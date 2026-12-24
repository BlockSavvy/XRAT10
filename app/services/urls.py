import re
from typing import Optional
from urllib.parse import urlparse

TWEET_ID_RE = re.compile(r"(?:status|statuses)/(\d{5,25})", re.IGNORECASE)
BARE_ID_RE = re.compile(r"^\d{5,25}$")


def extract_tweet_id(value: str) -> Optional[str]:
    """Accept a bare tweet ID or any common X/Twitter post URL."""
    if not value:
        return None
    text = value.strip()
    if BARE_ID_RE.match(text):
        return text
    match = TWEET_ID_RE.search(text)
    if match:
        return match.group(1)
    parsed = urlparse(text)
    if parsed.path:
        tail = parsed.path.rstrip("/").split("/")[-1]
        if BARE_ID_RE.match(tail):
            return tail
    return None
