"""OAuth 1.0a HMAC-SHA1 signing for httpx requests.

`requests_oauthlib.OAuth1` expects a `requests.PreparedRequest` with a `.body`
attribute. `httpx.Request` exposes `.content` instead, so passing that signer
into `httpx` raises `AttributeError` on every signed call. This module signs
`httpx.Request` objects directly via `oauthlib`.
"""

from __future__ import annotations

from typing import Generator, Mapping, Optional, Union

import httpx
from oauthlib.oauth1 import Client

FORM_URLENCODED = "application/x-www-form-urlencoded"


class OAuth1Auth(httpx.Auth):
    """httpx auth handler that adds an OAuth 1.0a Authorization header."""

    requires_request_body = True

    def __init__(
        self,
        client_key: str,
        client_secret: str,
        resource_owner_key: Optional[str] = None,
        resource_owner_secret: Optional[str] = None,
        callback_uri: Optional[str] = None,
        verifier: Optional[str] = None,
    ):
        self._client = Client(
            client_key,
            client_secret=client_secret,
            resource_owner_key=resource_owner_key,
            resource_owner_secret=resource_owner_secret,
            callback_uri=callback_uri,
            signature_method="HMAC-SHA1",
            signature_type="AUTH_HEADER",
            verifier=verifier,
        )

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        self._sign(request)
        yield request

    def _sign(self, request: httpx.Request) -> None:
        headers = {key: value for key, value in request.headers.items()}
        body = _signature_body(request)
        signed_url, signed_headers, signed_body = self._client.sign(
            str(request.url),
            http_method=request.method,
            body=body,
            headers=headers,
        )
        if signed_url != str(request.url):
            request.url = httpx.URL(signed_url)
        _apply_headers(request, signed_headers)
        if body is not None and signed_body is not None:
            _replace_content(request, signed_body)


def _signature_body(request: httpx.Request) -> Optional[Union[str, bytes]]:
    """Return the body oauthlib should include in the signature base string.

    OAuth 1.0a only folds single-part form bodies into the signature. JSON and
    multipart payloads (X API replies and media upload) are signed from the
    method, URL, query, and OAuth parameters alone.
    """
    content_type = request.headers.get("Content-Type", "")
    if FORM_URLENCODED not in content_type.lower():
        return None
    content = request.content or b""
    if isinstance(content, bytes):
        return content.decode("utf-8")
    return content


def _apply_headers(request: httpx.Request, headers: Mapping[str, str]) -> None:
    for key, value in headers.items():
        request.headers[key] = value


def _replace_content(request: httpx.Request, body: Union[str, bytes]) -> None:
    content = body.encode("utf-8") if isinstance(body, str) else body
    if content == (request.content or b""):
        return
    request.stream = httpx.ByteStream(content)
    request._content = content
    request.headers["Content-Length"] = str(len(content))
