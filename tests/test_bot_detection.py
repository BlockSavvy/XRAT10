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


def _typical_human():
    return {
        "name": "Alex Rivera",
        "username": "alexrivera",
        "created_at": datetime.now(timezone.utc) - timedelta(days=240),
        "description": "Teacher. Local news, transit, and coffee.",
        "location": "",
        "profile_image_url": "https://pbs.twimg.com/profile_images/42/alex.jpg",
        "profile_banner_url": "",
        "followers_count": 180,
        "friends_count": 210,
        "statuses_count": 860,
        "default_profile": False,
        "default_profile_image": False,
    }


def _v2_sockpuppet():
    return {
        "name": "John Doe",
        "username": "User92837461",
        "created_at": datetime.now(timezone.utc) - timedelta(days=18),
        "description": "Just here for the conversation.",
        "location": "",
        "profile_image_url": "https://abs.twimg.com/sticky/default_profile_images/default_profile_normal.png",
        "profile_banner_url": "",
        "followers_count": 4,
        "friends_count": 300,
        "following_count": 300,
        "statuses_count": 2400,
        "default_profile": False,
        "default_profile_image": False,
    }


def test_complete_human_profile_is_not_flagged():
    detector = BotDetector()
    is_bot, factors = detector.analyze_account(_human())
    assert is_bot is False
    assert factors["profile_completion_risk"] == 0.0
    assert factors["spam_pattern_risk"] == 0.0
    assert factors["overall_risk"] < 0.30


def test_typical_human_account_stays_well_below_threshold():
    detector = BotDetector()
    is_bot, factors = detector.analyze_account(_typical_human())
    reply = {
        "author": "alexrivera",
        "text": "I read the proposal and the local impact looks mixed.",
        "user": _typical_human(),
    }
    reply_flagged, reply_factors = detector.score_reply(reply, [reply])
    assert is_bot is False
    assert reply_flagged is False
    assert factors["overall_risk"] < 0.30
    assert reply_factors["overall_risk"] < 0.30
    assert factors["handle_pattern_risk"] == 0.0
    assert factors["default_avatar_risk"] == 0.0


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


def test_v2_default_avatar_url_is_detected_without_legacy_booleans():
    detector = BotDetector()
    user = _typical_human()
    user["profile_image_url"] = (
        "https://abs.twimg.com/sticky/default_profile_images/default_profile_normal.png"
    )
    user["default_profile"] = False
    user["default_profile_image"] = False
    _, factors = detector.analyze_account(user)
    assert factors["default_avatar_risk"] == 1.0
    assert factors["default_profile_risk"] == 1.0


def test_legacy_default_profile_boolean_still_counts():
    detector = BotDetector()
    user = _typical_human()
    user["default_profile"] = True
    _, factors = detector.analyze_account(user)
    assert factors["default_avatar_risk"] == 1.0


def test_v2_sockpuppet_reply_farm_is_flagged_without_scam_bio():
    detector = BotDetector()
    user = _v2_sockpuppet()
    is_bot, factors = detector.analyze_account(user)
    reply = {
        "author": "User92837461",
        "text": "This is exactly what they do not want you to see.",
        "user": user,
    }
    reply_flagged, reply_factors = detector.score_reply(reply, [reply])
    assert is_bot is True
    assert reply_flagged is True
    assert factors["overall_risk"] > detector.threshold
    assert factors["spam_pattern_risk"] == 0.0
    assert factors["default_avatar_risk"] == 1.0
    assert factors["handle_pattern_risk"] == 1.0
    assert factors["low_follower_risk"] >= 0.85
    assert reply_factors["overall_risk"] > detector.threshold


def test_sockpuppet_handle_falls_back_to_reply_author():
    detector = BotDetector()
    user = _v2_sockpuppet()
    user.pop("username")
    reply = {
        "author": "FirstLast38492018",
        "text": "Wake up and share this everywhere.",
        "user": user,
    }
    flagged, factors = detector.score_reply(reply, [reply])
    assert factors["handle_pattern_risk"] == 1.0
    assert flagged is True


def test_cross_author_duplicate_talking_points_boost_low_rep_accounts():
    detector = BotDetector()
    low_rep = {
        "name": "Sam Lee",
        "username": "samlee",
        "created_at": datetime.now(timezone.utc) - timedelta(days=40),
        "description": "",
        "location": "",
        "profile_image_url": "https://abs.twimg.com/sticky/default_profile_images/default_profile_normal.png",
        "profile_banner_url": "",
        "followers_count": 22,
        "friends_count": 40,
        "statuses_count": 180,
        "default_profile": False,
    }
    talking_point = "The media is hiding the real numbers on this bill."
    reply = {"author": "samlee", "text": talking_point, "user": low_rep}
    siblings = [
        reply,
        {
            "author": "otherfarm",
            "text": "@reporter The media is hiding the real numbers on this bill!! https://t.co/abc",
            "user": {"username": "otherfarm"},
        },
        {
            "author": "alexrivera",
            "text": "I read the bill and the published numbers look sourced.",
            "user": _typical_human(),
        },
    ]
    base_flagged, base_factors = detector.analyze_account(low_rep)
    flagged, factors = detector.score_reply(reply, siblings)
    assert base_flagged is False
    assert factors["coordination_boost"] >= 0.2
    assert factors["overall_risk"] > base_factors["overall_risk"]
    assert flagged is True


def test_trivial_cross_author_yes_replies_are_not_treated_as_coordination():
    detector = BotDetector()
    reply = {"author": "alexrivera", "text": "yes", "user": _typical_human()}
    siblings = [
        reply,
        {"author": "mira_dev", "text": "yes", "user": _human()},
    ]
    flagged, factors = detector.score_reply(reply, siblings)
    assert factors["coordination_boost"] == 0.0
    assert flagged is False
    assert factors["overall_risk"] < 0.30


def test_spam_bio_is_an_additive_boost_not_required_base_weight():
    detector = BotDetector()
    clean = _typical_human()
    spammy = dict(clean)
    spammy["description"] = "buy followers and dm for promo"
    _, clean_factors = detector.analyze_account(clean)
    flagged, spam_factors = detector.analyze_account(spammy)
    assert clean_factors["spam_pattern_risk"] == 0.0
    assert spam_factors["spam_pattern_risk"] > 0.0
    assert spam_factors["spam_boost"] > 0.0
    assert spam_factors["overall_risk"] > clean_factors["overall_risk"]
    assert flagged is False
