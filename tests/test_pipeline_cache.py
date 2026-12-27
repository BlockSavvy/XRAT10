import pytest

from app.db.models import Analysis
from app.services.pipeline import AnalysisPipeline, find_cached_analysis


@pytest.mark.asyncio
async def test_demo_pipeline_stores_card_and_handles_replies(db_session):
    analysis = await AnalysisPipeline(db_session).analyze_demo()
    assert analysis.is_demo is True
    assert analysis.total_replies > 0
    assert analysis.card_png
    assert analysis.stance_source == "demo-labeled"
    assert analysis.true_agree + analysis.true_disagree + analysis.true_neutral == pytest.approx(100, abs=0.2)
    assert analysis.reply_draft.startswith("True Ratio:")
    assert "Verdict:" in analysis.reply_draft
    assert "http" not in analysis.reply_draft
    assert "xrat10" not in analysis.reply_draft
    assert len(analysis.reply_draft) <= 240


@pytest.mark.asyncio
async def test_zero_reply_live_shape_does_not_crash(db_session):
    pipeline = AnalysisPipeline(db_session)
    original = {
        "id": "42",
        "conversation_id": "42",
        "text": "Any replies yet?",
        "author": "quiet",
        "author_id": "1",
        "likes": 0,
        "replies": 0,
        "retweets": 0,
    }
    analysis = await pipeline._run_and_store(original, [], is_demo=False, x_reads=1)
    assert analysis.total_replies == 0
    assert analysis.true_agree == 0
    assert analysis.card_png


@pytest.mark.asyncio
async def test_cache_deduplicates_repeat_scans(db_session, monkeypatch):
    pipeline = AnalysisPipeline(db_session)
    original = {
        "id": "777",
        "conversation_id": "777",
        "text": "Cache me",
        "author": "cache",
        "author_id": "9",
        "likes": 1,
        "replies": 1,
        "retweets": 0,
    }
    first = await pipeline._run_and_store(
        original,
        [{"id": "778", "author": "a", "text": "agree completely", "likes": 1, "user": {}, "created_at": None}],
        is_demo=False,
        x_reads=2,
    )

    calls = {"n": 0}

    def fake_get_tweet(tweet_id):
        calls["n"] += 1
        return original

    monkeypatch.setattr(pipeline.x_client, "get_tweet", fake_get_tweet)
    pipeline.settings.X_BEARER_TOKEN = "token"
    cached = await pipeline.analyze_tweet("777", use_cache=True)
    assert cached.id == first.id
    assert calls["n"] == 0
    assert find_cached_analysis(db_session, "777").id == first.id
    assert db_session.query(Analysis).filter(Analysis.tweet_id == "777").count() == 1
