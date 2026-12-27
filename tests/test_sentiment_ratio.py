from app.services.ratio import classify_verdict, compute_raw_ratio, compute_true_ratio, ratio_shift
from app.services.sentiment import SentimentAnalyzer


def test_zero_reply_thread_does_not_crash():
    stats = SentimentAnalyzer().analyze_thread([])
    assert stats["total_replies"] == 0
    assert stats["percentages"]["with"] == 0
    assert stats["percentages"]["against"] == 0
    assert stats["percentages"]["neutral"] == 0


def test_raw_ratio_is_engagement_weighted():
    classified = [
        {"stance": "agree", "likes": 99, "is_bot": False},
        {"stance": "disagree", "likes": 0, "is_bot": False},
    ]
    raw = compute_raw_ratio(classified)
    true = compute_true_ratio(classified)
    assert raw["agree"] > true["agree"]
    assert true["agree"] == 50.0
    assert true["disagree"] == 50.0


def test_true_ratio_ignores_bots_and_likes():
    classified = [
        {"stance": "agree", "likes": 0, "is_bot": False},
        {"stance": "agree", "likes": 0, "is_bot": False},
        {"stance": "disagree", "likes": 500, "is_bot": True},
    ]
    true = compute_true_ratio(classified)
    raw = compute_raw_ratio(classified)
    assert true["agree"] == 100.0
    assert raw["disagree"] > raw["agree"]
    shift = ratio_shift(raw, true)
    assert shift["agree"] > 0


def test_zero_classified_returns_zeros():
    assert compute_raw_ratio([]) == {"agree": 0.0, "disagree": 0.0, "neutral": 0.0}
    assert compute_true_ratio([]) == {"agree": 0.0, "disagree": 0.0, "neutral": 0.0}


def test_classify_verdict_ratioed_when_disagree_leads():
    assert classify_verdict({"agree": 5, "disagree": 80, "neutral": 15}, 20) == "RATIO'D"
