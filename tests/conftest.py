import os
from pathlib import Path

import pytest

TEST_DB = Path("/tmp/askxratio-test.db")

os.environ["SECRET_KEY"] = "test-secret-key"
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB}"
os.environ["DEBUG"] = "true"
os.environ["BOT_DRY_RUN"] = "true"
os.environ["XAI_API_KEY"] = ""
os.environ["X_BEARER_TOKEN"] = ""
os.environ["ADMIN_TOKEN"] = "test-admin"
os.environ["CACHE_TTL_SECONDS"] = "3600"
os.environ["ANALYZE_RATE_LIMIT_PER_HOUR"] = "1000"


@pytest.fixture(autouse=True)
def _fresh_db():
    from app.core.config import reset_settings_cache
    from app.core.security import reset_rate_limits
    from app.db.session import init_db, reset_engine

    reset_settings_cache()
    reset_engine()
    reset_rate_limits()
    if TEST_DB.exists():
        TEST_DB.unlink()
    init_db()
    yield
    reset_engine()
    if TEST_DB.exists():
        TEST_DB.unlink()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def db_session():
    from app.db.session import get_session_factory

    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
