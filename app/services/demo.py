from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List


def _ago(hours: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(hours=hours)


DEMO_TWEET_ID = "1900000000000000001"


def demo_thread() -> Dict[str, Any]:
    original = {
        "id": DEMO_TWEET_ID,
        "conversation_id": DEMO_TWEET_ID,
        "text": "Hot take: most people arguing about AI coding agents still have not shipped a real workflow with one. Are agents actually useful in production, or just demo theater?",
        "author_id": "1001",
        "author": "shipfast",
        "created_at": _ago(18),
        "likes": 842,
        "replies": 18,
        "retweets": 96,
    }
    replies: List[Dict[str, Any]] = [
        _reply("2001", "mira_dev", "We cut PR review time in half after wiring an agent into CI. Useful, not theater.", 41, 900, "Staff engineer. I ship infra.", "Berlin", True, "agree"),
        _reply("2002", "ops_lena", "Useful when the repo has tests. Without tests it just invents confident nonsense.", 28, 1200, "SRE. On-call survivor.", "Austin", True, "agree"),
        _reply("2003", "kaiwrites", "Depends on the task. Boilerplate yes. Architecture decisions no.", 12, 640, "Writes about developer tools.", "London", True, "neutral"),
        _reply("2004", "nina_ml", "I still review every diff. The agent is a junior teammate, not an autopilot.", 19, 2100, "ML engineer. Human in the loop.", "Toronto", True, "agree"),
        _reply("2005", "buildinpublic", "Demo theater until evals exist. Show me the failure rate, not the highlight reel.", 33, 780, "Founder. Measure twice.", "NYC", True, "disagree"),
        _reply("2006", "quietcoder", "Shipped a migration with one last week. It was faster and I still had to fix two edge cases.", 9, 430, "Backend. Postgres person.", "Lisbon", True, "agree"),
        _reply("2007", "hypecycle", "Agents are a fad. Real engineers write every line themselves.", 7, 510, "Skeptical of every new tool.", "Chicago", True, "disagree"),
        _reply("2008", "productmae", "Our support team uses one to draft replies. Production, boring, valuable.", 15, 990, "Product ops.", "Seattle", True, "agree"),
        _reply("2009", "threadlord", "This debate is exhausting. Both camps are talking past each other.", 4, 300, "", "", False, "neutral"),
        _reply("2010", "raftlabs", "If your definition of production is a weekend prototype, sure, theater.", 11, 1500, "Distributed systems.", "Remote", True, "disagree"),
        _bot_reply("3001", "growthbot991", "BUY FOLLOWERS now!!! agents crypto giveaway click link", 180, 4, "neutral"),
        _bot_reply("3002", "promo_king22", "Earn money fast with this AI agent course dm for promo", 140, 6, "neutral"),
        _bot_reply("3003", "followbackaa", "follow back always agents will replace everyone", 90, 3, "neutral"),
        _bot_reply("3004", "cashflip88", "cash app flip dm me agents 100x", 70, 2, "neutral"),
        _reply("2011", "samirbuilds", "Useful. The unlock is letting it run the boring loop while I keep the judgment.", 22, 860, "Indie hacker.", "Dubai", True, "agree"),
        _reply("2012", "evalfirst", "Show production traces. Until then I am neutral.", 6, 220, "Eval engineer.", "Amsterdam", True, "neutral"),
        _reply("2013", "latejoin", "Tried it on a real incident. Helpful for log summarization, weak on the actual fix.", 17, 540, "Incident commander.", "Denver", True, "agree"),
        _reply("2014", "plainspoken", "Yes they are useful. No they are not magic. Next question.", 25, 1700, "I build tools.", "Oslo", True, "agree"),
    ]
    return {"original": original, "replies": replies, "is_demo": True}


def _reply(rid, author, text, likes, followers, description, location, complete, stance="neutral") -> Dict[str, Any]:
    created = datetime.now(timezone.utc) - timedelta(days=800 if complete else 12)
    return {
        "id": rid,
        "author": author,
        "author_id": rid,
        "text": text,
        "created_at": _ago(10),
        "likes": likes,
        "demo_stance": stance,
        "user": {
            "id": rid,
            "name": author.replace("_", " ").title() if complete else author,
            "username": author,
            "created_at": created,
            "description": description,
            "location": location,
            "profile_image_url": "https://example.com/avatar.png" if complete else "",
            "profile_banner_url": "https://example.com/banner.png" if complete else "",
            "followers_count": followers,
            "friends_count": 280 if complete else 1800,
            "statuses_count": 2400 if complete else 40,
            "default_profile": not complete,
            "verified": False,
        },
    }


def _bot_reply(rid, author, text, likes, age_days, stance="neutral") -> Dict[str, Any]:
    created = datetime.now(timezone.utc) - timedelta(days=age_days)
    return {
        "id": rid,
        "author": author,
        "author_id": rid,
        "text": text,
        "created_at": _ago(6),
        "likes": likes,
        "demo_stance": stance,
        "user": {
            "id": rid,
            "name": "",
            "username": author,
            "created_at": created,
            "description": "buy followers | earn money fast | dm for promo",
            "location": "",
            "profile_image_url": "",
            "profile_banner_url": "",
            "followers_count": 3,
            "friends_count": 2400,
            "statuses_count": 18000,
            "default_profile": True,
            "verified": False,
        },
    }
