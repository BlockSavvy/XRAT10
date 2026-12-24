import hashlib
import hmac
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional

from fastapi import Header, HTTPException, Request, status

from app.core.config import get_settings


_rate_buckets: Dict[str, Deque[float]] = defaultdict(deque)


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host
    return "unknown"


def enforce_rate_limit(request: Request, limit: Optional[int] = None, window_seconds: int = 3600) -> None:
    settings = get_settings()
    cap = limit if limit is not None else settings.ANALYZE_RATE_LIMIT_PER_HOUR
    if cap <= 0:
        return
    key = client_ip(request)
    now = time.time()
    bucket = _rate_buckets[key]
    while bucket and now - bucket[0] > window_seconds:
        bucket.popleft()
    if len(bucket) >= cap:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Analyze rate limit reached. Try again later or use Demo Analysis.",
        )
    bucket.append(now)


def reset_rate_limits() -> None:
    _rate_buckets.clear()


def require_admin(
    request: Request,
    x_admin_token: Optional[str] = Header(default=None, alias="X-Admin-Token"),
) -> None:
    settings = get_settings()
    expected = settings.ADMIN_TOKEN
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Admin actions are disabled until ADMIN_TOKEN is set.",
        )
    provided = x_admin_token or request.session.get("admin_ok")
    if provided is True:
        return
    if not provided or not hmac.compare_digest(str(provided), expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Admin token required.")


def hash_token(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
