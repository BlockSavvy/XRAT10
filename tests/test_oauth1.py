import base64
import hashlib
import hmac
from urllib.parse import parse_qsl, quote, unquote, urlparse

import httpx

from app.services.oauth1 import OAuth1Auth

CONSUMER_KEY = "consumer-key"
CONSUMER_SECRET = "consumer-secret"
TOKEN = "access-token"
TOKEN_SECRET = "access-token-secret"


def _auth() -> OAuth1Auth:
    return OAuth1Auth(CONSUMER_KEY, CONSUMER_SECRET, TOKEN, TOKEN_SECRET)


def _sign(request: httpx.Request) -> httpx.Request:
    flow = _auth().sync_auth_flow(request)
    signed = next(flow)
    flow.close()
    return signed


def _pct(value: str) -> str:
    return quote(str(value), safe="-._~")


def _oauth_params(header: str) -> dict:
    assert header.startswith("OAuth "), header
    params = {}
    for part in header[len("OAuth ") :].split(","):
        key, raw = part.strip().split("=", 1)
        params[key] = unquote(raw.strip().strip('"'))
    return params


def _expected_signature(method: str, url: str, oauth_params: dict, extra_params=None) -> str:
    parsed = urlparse(url)
    base_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    collected = list(parse_qsl(parsed.query, keep_blank_values=True))
    if extra_params:
        collected.extend(extra_params)
    for key, value in oauth_params.items():
        if key != "oauth_signature":
            collected.append((key, value))
    encoded = sorted((_pct(key), _pct(value)) for key, value in collected)
    param_string = "&".join(f"{key}={value}" for key, value in encoded)
    base = "&".join([method.upper(), _pct(base_url), _pct(param_string)])
    signing_key = f"{_pct(CONSUMER_SECRET)}&{_pct(TOKEN_SECRET)}"
    digest = hmac.new(signing_key.encode("utf-8"), base.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("ascii")


def _assert_valid_oauth_header(request: httpx.Request, extra_params=None) -> dict:
    header = request.headers["Authorization"]
    params = _oauth_params(header)
    assert params["oauth_consumer_key"] == CONSUMER_KEY
    assert params["oauth_token"] == TOKEN
    assert params["oauth_signature_method"] == "HMAC-SHA1"
    assert params["oauth_version"] == "1.0"
    assert params["oauth_nonce"]
    assert params["oauth_timestamp"]
    expected = _expected_signature(request.method, str(request.url), params, extra_params=extra_params)
    assert params["oauth_signature"] == expected
    return params


def test_oauth1_signs_get_request_with_query_params():
    request = httpx.Request(
        "GET",
        "https://api.x.com/2/users/1154798569012060160/mentions",
        params={"max_results": 20, "tweet.fields": "id,text,author_id"},
    )
    signed = _sign(request)
    _assert_valid_oauth_header(signed)
    assert "max_results=20" in str(signed.url)


def test_oauth1_signs_post_json_request():
    request = httpx.Request(
        "POST",
        "https://api.x.com/2/tweets",
        json={"text": "True ratio card", "reply": {"in_reply_to_tweet_id": "1"}},
    )
    signed = _sign(request)
    _assert_valid_oauth_header(signed)
    assert signed.headers["Content-Type"].startswith("application/json")
    assert b"True ratio card" in signed.content


def test_oauth1_signs_post_multipart_request():
    request = httpx.Request(
        "POST",
        "https://api.x.com/2/media/upload/123/append",
        data={"segment_index": "0"},
        files={"media": ("card.png", b"\x89PNG fake-bytes", "image/png")},
    )
    signed = _sign(request)
    _assert_valid_oauth_header(signed)
    assert signed.headers["Content-Type"].startswith("multipart/form-data")
    assert b"fake-bytes" in signed.content


def test_oauth1_signs_post_form_body():
    request = httpx.Request(
        "POST",
        "https://api.x.com/oauth/request_token",
        data={"oauth_callback": "https://example.com/callback"},
    )
    signed = _sign(request)
    _assert_valid_oauth_header(
        signed,
        extra_params=[("oauth_callback", "https://example.com/callback")],
    )
