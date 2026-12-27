from app.services.ratio import classify_verdict, compose_verdict_reply, strip_reply_urls


def test_classify_verdict_covers_mobile_labels():
    assert classify_verdict({"agree": 12, "disagree": 71, "neutral": 17}, 20) == "RATIO'D"
    assert classify_verdict({"agree": 64, "disagree": 21, "neutral": 15}, 14) == "BACKED"
    assert classify_verdict({"agree": 38, "disagree": 40, "neutral": 22}, 18) == "SPLIT"
    assert classify_verdict({"agree": 10, "disagree": 20, "neutral": 70}, 16) == "MOSTLY NEUTRAL"
    assert classify_verdict({"agree": 0, "disagree": 50, "neutral": 50}, 12) == "RATIO'D"
    assert classify_verdict({"agree": 22, "disagree": 28, "neutral": 50}, 10) == "MOSTLY NEUTRAL"
    assert classify_verdict({"agree": 0, "disagree": 0, "neutral": 0}, 0) == "MIXED"


def test_verdict_first_reply_has_numbers_and_no_url():
    text = compose_verdict_reply(
        {"agree": 0, "disagree": 50, "neutral": 50},
        12,
        "Human replies reject the claim that the bill is only about overwhelming DOJ. See https://xrat10.aiya.sh/card",
    )
    assert text.startswith("True Ratio: 0% Agree · 50% Disagree · 50% Neutral (12 human replies) — Verdict: RATIO'D.")
    assert "http" not in text
    assert "xrat10" not in text
    assert "www." not in text
    assert len(text) <= 240
    assert len(text) < 280


def test_reply_strips_bare_domains_and_stays_under_limit():
    long_summary = (
        "Consensus is the thread wants the files released without redacting victim names "
        "and the original post is getting ratioed hard by people who waited decades. "
        "More detail lives at xrat10.aiya.sh and www.example.com/path."
    )
    text = compose_verdict_reply(
        {"agree": 8, "disagree": 77, "neutral": 15},
        143,
        long_summary,
    )
    assert text.startswith("True Ratio:")
    assert "Verdict: RATIO'D" in text
    assert "http" not in text
    assert "xrat10.aiya.sh" not in text
    assert "www.example.com" not in text
    assert len(text) <= 240


def test_strip_reply_urls_removes_clickable_links():
    cleaned = strip_reply_urls("See https://x.com/foo and xrat10.aiya.sh for the card")
    assert "http" not in cleaned
    assert "xrat10.aiya.sh" not in cleaned
