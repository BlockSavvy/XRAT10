import pytest

from app.services.stance import StanceAnalyzer


REPLIES = [
    {"id": "1", "author": "mira", "text": "Agents are useful in production if you keep tests.", "likes": 4, "is_bot": False},
    {"id": "2", "author": "kai", "text": "This is demo theater.", "likes": 1, "is_bot": False},
]


@pytest.mark.asyncio
async def test_vader_fallback_when_xai_unset():
    result = await StanceAnalyzer().analyze("Are agents useful in production?", REPLIES)
    assert result["source"] == "vader"
    assert len(result["classified"]) == 2
    assert result["reply_draft"]
    assert result["reply_draft"].startswith("True Ratio:")
    assert "Verdict:" in result["reply_draft"]
    assert "http" not in result["reply_draft"]
    assert len(result["reply_draft"]) <= 240


@pytest.mark.asyncio
async def test_xai_error_falls_back_to_vader(monkeypatch):
    analyzer = StanceAnalyzer()
    analyzer.settings.XAI_API_KEY = "test-key"

    async def boom(*_args, **_kwargs):
        raise RuntimeError("xai down")

    monkeypatch.setattr(analyzer, "_call_xai", boom)
    result = await analyzer.analyze("Are agents useful in production?", REPLIES)
    assert result["source"] == "vader"
    assert result["fallback_reason"] == "xai_error"


@pytest.mark.asyncio
async def test_xai_success_uses_model_stances(monkeypatch):
    analyzer = StanceAnalyzer()
    analyzer.settings.XAI_API_KEY = "test-key"

    async def fake_call(original_text, replies):
        assert "Are agents useful" in original_text
        return {
            "stances": [
                {"id": "1", "stance": "agree", "quote_worthy": True},
                {"id": "2", "stance": "disagree", "quote_worthy": False},
            ],
            "themes": ["evals"],
            "top_quote": {"author": "mira", "text": REPLIES[0]["text"]},
            "summary": "Humans split, with a practical yes from people shipping.",
            "reply_draft": "True Ratio leans agree among people who have actually shipped.",
        }

    monkeypatch.setattr(analyzer, "_call_xai", fake_call)
    result = await analyzer.analyze("Are agents useful in production?", REPLIES)
    assert result["source"] == "xai"
    assert result["classified"][0]["stance"] == "agree"
    assert result["classified"][1]["stance"] == "disagree"
    assert result["reply_draft"].startswith("True Ratio:")
    assert "Verdict:" in result["reply_draft"]
    assert "http" not in result["reply_draft"]
    assert len(result["reply_draft"]) <= 240
