from types import SimpleNamespace

import pytest

from app.core.config import Settings, public_callback_url, reset_settings_cache
from app.db.models import BotCredential
from app.services.bot_credentials import resolve_bot_oauth_tokens, upsert_bot_credential
from app.services.x_api import XAPIClient
from app.worker import poll_once

BOT_USER_ID = "1154798569012060160"
BOT_TOKEN = "db-bot-access-token"
BOT_SECRET = "db-bot-access-secret"
ENV_TOKEN = "env-access-token"
ENV_SECRET = "env-access-secret"


def _oauth_tokens(**overrides):
    payload = {
        "access_token": BOT_TOKEN,
        "access_token_secret": BOT_SECRET,
        "user_id": BOT_USER_ID,
        "screen_name": "AskXRatio",
    }
    payload.update(overrides)
    return payload


def _begin_oauth(client, monkeypatch):
    monkeypatch.setattr(
        "app.main.fetch_request_token",
        lambda request=None: (
            "req-token",
            "req-secret",
            "https://api.x.com/oauth/authenticate?oauth_token=req-token",
        ),
    )
    started = client.get("/auth/twitter", follow_redirects=False)
    assert started.status_code == 303


def test_callback_saves_bot_credentials_for_bot_user_id(client, db_session, monkeypatch):
    _begin_oauth(client, monkeypatch)
    monkeypatch.setattr("app.main.fetch_access_token", lambda *args, **kwargs: _oauth_tokens())

    response = client.get("/callback?oauth_token=req-token&oauth_verifier=ok")
    assert response.status_code == 200
    assert "@AskXRatio bot credentials saved!" in response.text
    assert "The worker will pick them up automatically on its next poll." in response.text
    assert BOT_TOKEN not in response.text
    assert BOT_SECRET not in response.text

    db_session.expire_all()
    row = db_session.query(BotCredential).one()
    assert row.user_id == BOT_USER_ID
    assert row.screen_name == "AskXRatio"
    assert row.access_token == BOT_TOKEN
    assert row.access_token_secret == BOT_SECRET


def test_callback_saves_bot_credentials_for_bot_screen_name(client, db_session, monkeypatch):
    _begin_oauth(client, monkeypatch)
    monkeypatch.setattr(
        "app.main.fetch_access_token",
        lambda *args, **kwargs: _oauth_tokens(user_id="999", screen_name="@AskXRatio"),
    )

    response = client.get("/callback?oauth_token=req-token&oauth_verifier=ok")
    assert response.status_code == 200
    db_session.expire_all()
    row = db_session.query(BotCredential).one()
    assert row.user_id == "999"
    assert row.screen_name == "AskXRatio"


def test_callback_ignores_non_bot_login(client, db_session, monkeypatch):
    upsert_bot_credential(
        db_session,
        user_id=BOT_USER_ID,
        screen_name="AskXRatio",
        access_token=BOT_TOKEN,
        access_token_secret=BOT_SECRET,
    )
    _begin_oauth(client, monkeypatch)
    monkeypatch.setattr(
        "app.main.fetch_access_token",
        lambda *args, **kwargs: _oauth_tokens(
            access_token="visitor-token",
            access_token_secret="visitor-secret",
            user_id="42",
            screen_name="SomeVisitor",
        ),
    )

    response = client.get("/callback?oauth_token=req-token&oauth_verifier=ok")
    assert response.status_code == 200
    assert "bot credentials saved" not in response.text
    assert "visitor-token" not in response.text
    assert "visitor-secret" not in response.text

    db_session.expire_all()
    row = db_session.query(BotCredential).one()
    assert row.user_id == BOT_USER_ID
    assert row.access_token == BOT_TOKEN
    assert row.access_token_secret == BOT_SECRET


def test_client_prefers_db_bot_credential_over_env(db_session, monkeypatch):
    settings = Settings()
    monkeypatch.setattr(settings, "X_API_KEY", "app-key")
    monkeypatch.setattr(settings, "X_API_SECRET", "app-secret")
    monkeypatch.setattr(settings, "X_ACCESS_TOKEN", ENV_TOKEN)
    monkeypatch.setattr(settings, "X_ACCESS_TOKEN_SECRET", ENV_SECRET)
    upsert_bot_credential(
        db_session,
        user_id=BOT_USER_ID,
        screen_name="AskXRatio",
        access_token=BOT_TOKEN,
        access_token_secret=BOT_SECRET,
    )

    client = XAPIClient(settings, db=db_session)
    assert client.user_access_tokens() == (BOT_TOKEN, BOT_SECRET)
    assert resolve_bot_oauth_tokens(settings, db=db_session) == (BOT_TOKEN, BOT_SECRET)


def test_client_falls_back_to_env_tokens(db_session, monkeypatch):
    settings = Settings()
    monkeypatch.setattr(settings, "X_ACCESS_TOKEN", ENV_TOKEN)
    monkeypatch.setattr(settings, "X_ACCESS_TOKEN_SECRET", ENV_SECRET)
    client = XAPIClient(settings, db=db_session)
    assert client.user_access_tokens() == (ENV_TOKEN, ENV_SECRET)


@pytest.mark.asyncio
async def test_worker_poll_uses_db_credentials_without_env_tokens(db_session, monkeypatch):
    from app.core.config import get_settings
    from tests.test_worker import FakeClient

    settings = get_settings()
    monkeypatch.setattr(settings, "X_API_KEY", "k")
    monkeypatch.setattr(settings, "X_API_SECRET", "s")
    monkeypatch.setattr(settings, "X_ACCESS_TOKEN", "")
    monkeypatch.setattr(settings, "X_ACCESS_TOKEN_SECRET", "")
    monkeypatch.setattr(settings, "X_BEARER_TOKEN", "token")
    monkeypatch.setattr(settings, "BOT_USER_ID", BOT_USER_ID)
    upsert_bot_credential(
        db_session,
        user_id=BOT_USER_ID,
        screen_name="AskXRatio",
        access_token=BOT_TOKEN,
        access_token_secret=BOT_SECRET,
    )

    processed = await poll_once(db=db_session, client=FakeClient())
    assert processed == 1


def test_health_reports_bot_oauth_connected(client, db_session):
    disconnected = client.get("/health")
    assert disconnected.status_code == 200
    body = disconnected.json()
    assert body["bot_oauth_connected"] is False
    assert "bot_oauth_username" not in body
    assert BOT_TOKEN not in disconnected.text

    upsert_bot_credential(
        db_session,
        user_id=BOT_USER_ID,
        screen_name="AskXRatio",
        access_token=BOT_TOKEN,
        access_token_secret=BOT_SECRET,
    )
    connected = client.get("/health")
    payload = connected.json()
    assert payload["bot_oauth_connected"] is True
    assert payload["bot_oauth_username"] == "AskXRatio"
    assert BOT_TOKEN not in connected.text
    assert BOT_SECRET not in connected.text


def test_settings_page_shows_connect_link(client, db_session):
    page = client.get("/settings")
    assert page.status_code == 200
    assert "Connect @AskXRatio" in page.text
    assert 'href="/auth/twitter"' in page.text
    assert "Not connected" in page.text

    upsert_bot_credential(
        db_session,
        user_id=BOT_USER_ID,
        screen_name="AskXRatio",
        access_token=BOT_TOKEN,
        access_token_secret=BOT_SECRET,
    )
    connected = client.get("/settings")
    assert "Connected" in connected.text
    assert BOT_TOKEN not in connected.text
    assert BOT_SECRET not in connected.text


def test_config_strips_trailing_newlines_from_secrets(monkeypatch):
    monkeypatch.setenv("XAI_API_KEY", "xai-secret\n")
    monkeypatch.setenv("X_BEARER_TOKEN", "bearer-secret\n")
    monkeypatch.setenv("X_API_KEY", "api-key\n")
    monkeypatch.setenv("X_API_SECRET", "api-secret\n")
    monkeypatch.setenv("X_ACCESS_TOKEN", "access-token\n")
    monkeypatch.setenv("X_ACCESS_TOKEN_SECRET", "access-secret\n")
    reset_settings_cache()
    cfg = Settings()
    assert cfg.XAI_API_KEY == "xai-secret"
    assert cfg.X_BEARER_TOKEN == "bearer-secret"
    assert cfg.X_API_KEY == "api-key"
    assert cfg.X_API_SECRET == "api-secret"
    assert cfg.X_ACCESS_TOKEN == "access-token"
    assert cfg.X_ACCESS_TOKEN_SECRET == "access-secret"


def test_explicit_callback_url_wins(monkeypatch):
    monkeypatch.setenv("CALLBACK_URL", "https://xrat10.aiya.sh/callback\n")
    reset_settings_cache()
    cfg = Settings()
    request = SimpleNamespace(
        headers={"x-forwarded-proto": "http", "host": "internal.railway"},
        url=SimpleNamespace(scheme="http", netloc="internal.railway"),
    )
    assert cfg.x_callback_url == "https://xrat10.aiya.sh/callback"
    assert public_callback_url(request, cfg) == "https://xrat10.aiya.sh/callback"


def test_callback_url_uses_forwarded_https_on_railway(monkeypatch):
    monkeypatch.delenv("CALLBACK_URL", raising=False)
    monkeypatch.delenv("X_CALLBACK_URL", raising=False)
    reset_settings_cache()
    cfg = Settings()
    request = SimpleNamespace(
        headers={
            "x-forwarded-proto": "https",
            "x-forwarded-host": "xrat10.aiya.sh",
            "host": "askxratio.railway.internal",
        },
        url=SimpleNamespace(scheme="http", netloc="askxratio.railway.internal"),
    )
    assert public_callback_url(request, cfg) == "https://xrat10.aiya.sh/callback"


def test_callback_url_never_http_for_public_host(monkeypatch):
    monkeypatch.delenv("CALLBACK_URL", raising=False)
    monkeypatch.delenv("X_CALLBACK_URL", raising=False)
    reset_settings_cache()
    cfg = Settings()
    request = SimpleNamespace(
        headers={"host": "xrat10.aiya.sh"},
        url=SimpleNamespace(scheme="http", netloc="xrat10.aiya.sh"),
    )
    assert public_callback_url(request, cfg) == "https://xrat10.aiya.sh/callback"
