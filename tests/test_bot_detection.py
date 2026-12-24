from datetime import datetime, timedelta, timezone

from app.services.bot_detection import BotDetector
from app.services.demo import demo_thread


def _human():
    return {
        "name": "Mira Dev",
        "username": "mira_dev",
        "created_at": datetime.now(timezone.utc) - timedelta(days=900),
        "description": "Staff engineer shipping infra. Crypto curious, not a shill.",
        "location": "Berlin",
        "profile_image_url": "https://example.com/a.png",
        "profile_banner_url": "https://example.com/b.png",
        "followers_count": 1800,
        "friends_count": 400,
        "statuses_count": 3200,
        "default_profile": False,
    }


def _bot():
    return {
        "name": "",
        "username": "growthbot991",
        "created_at": datetime.now(timezone.utc) - timedelta(days=3),
        "description": "buy followers earn money fast dm for promo",
        "location": "",
        "profile_image_url": "",
        "profile_banner_url": "",
        "followers_count": 2,
        "friends_count": 3000,
        "statuses_count": 20000,
        "default_profile": True,
    }


def test_complete_human_profile_is_not_flagged():
    detector = BotDetector()
    is_bot, factors = detector.analyze_account(_human())
    assert is_bot is False
    assert factors["profile_completion_risk"] == 0.0
    assert factors["spam_pattern_risk"] == 0.0


def test_crypto_bio_is_not_automatically_spam():
    detector = BotDetector()
    user = _human()
    user["description"] = "Bitcoin researcher. Crypto markets and open source."
    is_bot, factors = detector.analyze_account(user)
    assert factors["spam_pattern_risk"] == 0.0
    assert is_bot is False


def test_spam_bot_is_flagged():
    detector = BotDetector()
    is_bot, factors = detector.analyze_account(_bot())
    assert is_bot is True
    assert factors["overall_risk"] > 0.6


def test_missing_profile_fields_no_longer_force_high_completion_risk_on_humans():
    detector = BotDetector()
    _, factors = detector.analyze_account(_human())
    assert factors["profile_completion_risk"] < 0.8


def test_demo_thread_filters_some_bots_without_nuking_humans():
    detector = BotDetector()
    replies = demo_thread()["replies"]
    flags = [detector.score_reply(reply, replies)[0] for reply in replies]
    assert any(flags)
    assert flags.count(True) < len(flags) / 2


def test_analyze_tweet_pattern_duplicate_content():
    detector = BotDetector()
    tweets = [{"text": "same"}, {"text": "same"}, {"text": "other"}]
    metrics = detector.analyze_tweet_pattern(tweets)
    assert metrics["duplicate_content_ratio"] > 0
