from app.core.config import Settings
from app.services.x_api import XAPIClient, XAPIError


def _tweet(tweet_id: str, conversation_id: str = "100") -> dict:
    return {
        "id": tweet_id,
        "text": f"reply {tweet_id}",
        "author_id": "9",
        "conversation_id": conversation_id,
        "public_metrics": {"like_count": 1, "reply_count": 0, "retweet_count": 0},
    }


def _client() -> XAPIClient:
    settings = Settings(X_BEARER_TOKEN="token", MAX_REPLIES_PER_SCAN=300, MAX_REPLY_PAGES=3)
    return XAPIClient(settings=settings)


def test_pagination_follows_next_token_across_pages(monkeypatch):
    client = _client()
    calls = []

    def fake_get(path, params=None, user_context=False):
        calls.append(dict(params or {}))
        token = (params or {}).get("next_token")
        if not token:
            return {
                "data": [_tweet("100"), _tweet("101"), _tweet("102")],
                "includes": {"users": [{"id": "9", "username": "human"}]},
                "meta": {"next_token": "page-2"},
            }
        if token == "page-2":
            return {
                "data": [_tweet("103"), _tweet("104")],
                "includes": {"users": [{"id": "9", "username": "human"}]},
                "meta": {"next_token": "page-3"},
            }
        return {
            "data": [_tweet("105")],
            "includes": {"users": [{"id": "9", "username": "human"}]},
            "meta": {},
        }

    monkeypatch.setattr(client, "_get", fake_get)
    replies = client.get_conversation_replies("100", cap=300, max_pages=3)
    assert [item["id"] for item in replies] == ["101", "102", "103", "104", "105"]
    assert len(calls) == 3
    assert calls[1]["next_token"] == "page-2"
    assert calls[2]["next_token"] == "page-3"


def test_pagination_stops_at_max_reply_pages(monkeypatch):
    client = _client()
    calls = []

    def fake_get(path, params=None, user_context=False):
        calls.append(dict(params or {}))
        page = len(calls)
        return {
            "data": [_tweet(str(200 + page))],
            "includes": {"users": [{"id": "9", "username": "human"}]},
            "meta": {"next_token": f"page-{page + 1}"},
        }

    monkeypatch.setattr(client, "_get", fake_get)
    replies = client.get_conversation_replies("100", cap=300, max_pages=3)
    assert len(calls) == 3
    assert [item["id"] for item in replies] == ["201", "202", "203"]


def test_pagination_returns_partial_replies_on_later_page_error(monkeypatch):
    client = _client()

    def fake_get(path, params=None, user_context=False):
        if (params or {}).get("next_token"):
            raise XAPIError("X API rate limit exceeded. Try again later.", status_code=429)
        return {
            "data": [_tweet("101"), _tweet("102")],
            "includes": {"users": [{"id": "9", "username": "human"}]},
            "meta": {"next_token": "page-2"},
        }

    monkeypatch.setattr(client, "_get", fake_get)
    replies = client.get_conversation_replies("100", cap=300, max_pages=3)
    assert [item["id"] for item in replies] == ["101", "102"]


def test_pagination_raises_when_first_page_fails(monkeypatch):
    client = _client()

    def fake_get(path, params=None, user_context=False):
        raise XAPIError("X API rate limit exceeded. Try again later.", status_code=429)

    monkeypatch.setattr(client, "_get", fake_get)
    try:
        client.get_conversation_replies("100", cap=300, max_pages=3)
        raise AssertionError("first-page failure should still raise")
    except XAPIError as exc:
        assert exc.status_code == 429
