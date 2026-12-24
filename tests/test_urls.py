from app.services.urls import extract_tweet_id


def test_extracts_bare_id():
    assert extract_tweet_id("1900000000000000001") == "1900000000000000001"


def test_extracts_x_url():
    assert extract_tweet_id("https://x.com/AskXRatio/status/1234567890123") == "1234567890123"


def test_extracts_twitter_url_with_query():
    assert extract_tweet_id("https://twitter.com/foo/status/9999911111?s=20") == "9999911111"


def test_rejects_garbage():
    assert extract_tweet_id("not a tweet") is None
