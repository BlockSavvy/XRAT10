from typing import Dict, Optional, Tuple
from urllib.parse import parse_qs

import httpx

from app.core.config import get_settings, public_callback_url
from app.services.oauth1 import OAuth1Auth

REQUEST_TOKEN_URL = "https://api.x.com/oauth/request_token"
AUTHENTICATE_URL = "https://api.x.com/oauth/authenticate"
ACCESS_TOKEN_URL = "https://api.x.com/oauth/access_token"


class OAuthError(Exception):
    pass


def fetch_request_token(request=None, callback_url: Optional[str] = None) -> Tuple[str, str, str]:
    settings = get_settings()
    if not settings.oauth_login_configured:
        raise OAuthError("X OAuth is not configured.")
    callback_uri = callback_url or public_callback_url(request, settings)
    auth = OAuth1Auth(
        settings.X_API_KEY,
        settings.X_API_SECRET,
        callback_uri=callback_uri,
    )
    response = httpx.post(REQUEST_TOKEN_URL, auth=auth, timeout=15.0)
    if response.status_code >= 400:
        raise OAuthError("Could not start X login.")
    parsed = parse_qs(response.text)
    token = (parsed.get("oauth_token") or [""])[0]
    secret = (parsed.get("oauth_token_secret") or [""])[0]
    if not token or not secret:
        raise OAuthError("X login did not return a request token.")
    return token, secret, f"{AUTHENTICATE_URL}?oauth_token={token}"


def fetch_access_token(oauth_token: str, oauth_token_secret: str, oauth_verifier: str) -> Dict[str, str]:
    settings = get_settings()
    auth = OAuth1Auth(
        settings.X_API_KEY,
        settings.X_API_SECRET,
        oauth_token,
        oauth_token_secret,
        verifier=oauth_verifier,
    )
    response = httpx.post(ACCESS_TOKEN_URL, auth=auth, timeout=15.0)
    if response.status_code >= 400:
        raise OAuthError("X login verification failed.")
    parsed = parse_qs(response.text)
    access_token = (parsed.get("oauth_token") or [""])[0]
    access_secret = (parsed.get("oauth_token_secret") or [""])[0]
    user_id = (parsed.get("user_id") or [""])[0]
    screen_name = (parsed.get("screen_name") or [""])[0]
    if not access_token or not access_secret:
        raise OAuthError("X login did not return access tokens.")
    return {
        "access_token": access_token,
        "access_token_secret": access_secret,
        "user_id": user_id,
        "screen_name": screen_name,
    }
