import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import httpx
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.services.bot_credentials import bot_write_configured, resolve_bot_oauth_tokens
from app.services.oauth1 import OAuth1Auth

logger = logging.getLogger(__name__)

API_BASE = "https://api.x.com/2"
TWEET_FIELDS = "id,text,author_id,created_at,conversation_id,public_metrics,referenced_tweets,in_reply_to_user_id,lang"
USER_FIELDS = "id,name,username,created_at,description,location,profile_image_url,profile_banner_url,public_metrics,verified,protected,url"
EXPANSIONS = "author_id,referenced_tweets.id,referenced_tweets.id.author_id"


class XAPIError(Exception):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


class XAPIClient:
    def __init__(
        self,
        settings: Optional[Settings] = None,
        timeout: float = 20.0,
        db: Optional[Session] = None,
    ):
        self.settings = settings or get_settings()
        self.timeout = timeout
        self.read_count = 0
        self.db = db

    def _bearer_headers(self) -> Dict[str, str]:
        if not self.settings.X_BEARER_TOKEN:
            raise XAPIError("X_BEARER_TOKEN is not configured.", status_code=503)
        return {"Authorization": f"Bearer {self.settings.X_BEARER_TOKEN}"}

    def user_access_tokens(self) -> Tuple[str, str]:
        return resolve_bot_oauth_tokens(self.settings, db=self.db)

    def _oauth(self) -> OAuth1Auth:
        token, secret = self.user_access_tokens()
        if not (self.settings.X_API_KEY and self.settings.X_API_SECRET and token and secret):
            raise XAPIError("X user-context credentials are not configured.", status_code=503)
        return OAuth1Auth(
            self.settings.X_API_KEY,
            self.settings.X_API_SECRET,
            token,
            secret,
        )

    def _get(self, path: str, params: Optional[Dict[str, Any]] = None, user_context: bool = False) -> Dict[str, Any]:
        url = f"{API_BASE}{path}"
        try:
            if user_context:
                response = httpx.get(url, params=params, auth=self._oauth(), timeout=self.timeout)
            else:
                response = httpx.get(url, params=params, headers=self._bearer_headers(), timeout=self.timeout)
        except httpx.HTTPError as exc:
            raise XAPIError(f"X API request failed: {exc}") from exc
        return self._parse(response)

    def _parse(self, response: httpx.Response) -> Dict[str, Any]:
        if response.status_code == 404:
            raise XAPIError("Post not found or not accessible.", status_code=404)
        if response.status_code in {401, 403}:
            raise XAPIError("X API rejected the request. Check credentials and app permissions.", status_code=response.status_code)
        if response.status_code == 429:
            raise XAPIError("X API rate limit exceeded. Try again later.", status_code=429)
        if response.status_code >= 400:
            raise XAPIError(f"X API error ({response.status_code}).", status_code=502)
        try:
            return response.json()
        except ValueError as exc:
            raise XAPIError("X API returned a non-JSON response.") from exc

    def get_tweet(self, tweet_id: str) -> Dict[str, Any]:
        payload = self._get(
            f"/tweets/{tweet_id}",
            params={
                "tweet.fields": TWEET_FIELDS,
                "expansions": EXPANSIONS,
                "user.fields": USER_FIELDS,
            },
        )
        self.read_count += 1
        data = payload.get("data")
        if not data:
            raise XAPIError("Post not found or not accessible.", status_code=404)
        users = {user["id"]: user for user in payload.get("includes", {}).get("users", [])}
        tweets = {tweet["id"]: tweet for tweet in payload.get("includes", {}).get("tweets", [])}
        return self._normalize_tweet(data, users, tweets)

    def get_conversation_replies(
        self,
        conversation_id: str,
        cap: Optional[int] = None,
        max_pages: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        cap = cap or self.settings.MAX_REPLIES_PER_SCAN
        page_cap = max(1, int(max_pages or self.settings.MAX_REPLY_PAGES or 3))
        replies: List[Dict[str, Any]] = []
        next_token = None
        pages = 0
        query = f"conversation_id:{conversation_id} -is:retweet"
        while len(replies) < cap and pages < page_cap:
            page_size = min(100, max(10, cap - len(replies)))
            params = {
                "query": query,
                "max_results": page_size,
                "tweet.fields": TWEET_FIELDS,
                "expansions": "author_id",
                "user.fields": USER_FIELDS,
            }
            if next_token:
                params["next_token"] = next_token
            try:
                payload = self._get("/tweets/search/recent", params=params)
            except XAPIError as exc:
                if replies:
                    logger.warning(
                        "Stopping reply pagination after %s replies on conversation %s: %s",
                        len(replies),
                        conversation_id,
                        exc,
                    )
                    break
                raise
            pages += 1
            users = {user["id"]: user for user in payload.get("includes", {}).get("users", [])}
            batch = payload.get("data") or []
            self.read_count += len(batch)
            for tweet in batch:
                if str(tweet.get("id")) == str(conversation_id):
                    continue
                replies.append(self._normalize_tweet(tweet, users, {}))
                if len(replies) >= cap:
                    break
            next_token = (payload.get("meta") or {}).get("next_token")
            if not next_token or not batch:
                break
        return replies[:cap]

    def get_mentions(self, user_id: str, since_id: Optional[str] = None, max_results: int = 20) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        params: Dict[str, Any] = {
            "max_results": min(max(max_results, 5), 100),
            "tweet.fields": TWEET_FIELDS,
            "expansions": EXPANSIONS,
            "user.fields": USER_FIELDS,
        }
        if since_id:
            params["since_id"] = since_id
        payload = self._get(f"/users/{user_id}/mentions", params=params, user_context=True)
        users = {user["id"]: user for user in payload.get("includes", {}).get("users", [])}
        tweets = {tweet["id"]: tweet for tweet in payload.get("includes", {}).get("tweets", [])}
        mentions = [self._normalize_tweet(item, users, tweets) for item in (payload.get("data") or [])]
        self.read_count += len(mentions)
        newest = (payload.get("meta") or {}).get("newest_id")
        return mentions, newest

    def get_me(self) -> Dict[str, Any]:
        payload = self._get("/users/me", params={"user.fields": USER_FIELDS}, user_context=True)
        return payload.get("data") or {}

    def upload_png(self, png_bytes: bytes) -> str:
        init = httpx.post(
            f"{API_BASE}/media/upload/initialize",
            auth=self._oauth(),
            json={
                "media_type": "image/png",
                "total_bytes": len(png_bytes),
                "media_category": "tweet_image",
            },
            timeout=self.timeout,
        )
        init_payload = self._parse(init)
        media_id = str((init_payload.get("data") or {}).get("id") or "")
        if not media_id:
            raise XAPIError("X media initialize did not return a media id.")

        append = httpx.post(
            f"{API_BASE}/media/upload/{media_id}/append",
            auth=self._oauth(),
            data={"segment_index": "0"},
            files={"media": ("card.png", png_bytes, "image/png")},
            timeout=self.timeout,
        )
        if append.status_code >= 400:
            self._parse(append)

        finalize = httpx.post(
            f"{API_BASE}/media/upload/{media_id}/finalize",
            auth=self._oauth(),
            timeout=self.timeout,
        )
        self._parse(finalize)
        return media_id

    def post_reply(self, text: str, in_reply_to_tweet_id: str, media_id: Optional[str] = None) -> str:
        body: Dict[str, Any] = {
            "text": text[:280],
            "reply": {"in_reply_to_tweet_id": in_reply_to_tweet_id},
        }
        if media_id:
            body["media"] = {"media_ids": [media_id]}
        response = httpx.post(
            f"{API_BASE}/tweets",
            auth=self._oauth(),
            json=body,
            timeout=self.timeout,
        )
        payload = self._parse(response)
        tweet_id = str((payload.get("data") or {}).get("id") or "")
        if not tweet_id:
            raise XAPIError("X did not return a reply id.")
        return tweet_id

    def resolve_root_post(self, mention: Dict[str, Any]) -> Dict[str, Any]:
        conversation_id = mention.get("conversation_id") or mention.get("id")
        referenced = mention.get("referenced_tweets") or []
        parent_id = None
        for ref in referenced:
            if ref.get("type") == "replied_to":
                parent_id = ref.get("id")
                break
        target_id = conversation_id or parent_id or mention.get("id")
        if mention.get("conversation_id") and mention.get("id") != mention.get("conversation_id"):
            return self.get_tweet(str(mention["conversation_id"]))
        if parent_id:
            parent = self.get_tweet(str(parent_id))
            root_id = parent.get("conversation_id") or parent.get("id")
            if root_id and str(root_id) != str(parent.get("id")):
                return self.get_tweet(str(root_id))
            return parent
        return self.get_tweet(str(target_id))

    def _normalize_tweet(self, tweet: Dict[str, Any], users: Dict[str, Any], included_tweets: Dict[str, Any]) -> Dict[str, Any]:
        author = users.get(str(tweet.get("author_id")), {})
        metrics = tweet.get("public_metrics") or {}
        user_metrics = author.get("public_metrics") or {}
        created_at = tweet.get("created_at")
        parsed_created = None
        if created_at:
            try:
                parsed_created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
            except ValueError:
                parsed_created = created_at
        referenced = tweet.get("referenced_tweets") or []
        parent = None
        for ref in referenced:
            if ref.get("type") == "replied_to":
                parent = included_tweets.get(str(ref.get("id")))
                break
        return {
            "id": str(tweet.get("id")),
            "text": tweet.get("text") or "",
            "author_id": str(tweet.get("author_id") or ""),
            "author": author.get("username") or "",
            "created_at": parsed_created,
            "conversation_id": str(tweet.get("conversation_id") or tweet.get("id")),
            "referenced_tweets": referenced,
            "parent": parent,
            "likes": int(metrics.get("like_count") or 0),
            "replies": int(metrics.get("reply_count") or 0),
            "retweets": int(metrics.get("retweet_count") or 0),
            "user": {
                "id": str(author.get("id") or tweet.get("author_id") or ""),
                "name": author.get("name") or "",
                "username": author.get("username") or "",
                "created_at": author.get("created_at"),
                "description": author.get("description") or "",
                "location": author.get("location") or "",
                "profile_image_url": author.get("profile_image_url") or "",
                "profile_banner_url": author.get("profile_banner_url") or "",
                "url": author.get("url") or "",
                "followers_count": int(user_metrics.get("followers_count") or 0),
                "friends_count": int(user_metrics.get("following_count") or 0),
                "following_count": int(user_metrics.get("following_count") or 0),
                "statuses_count": int(user_metrics.get("tweet_count") or 0),
                "default_profile": False,
                "default_profile_image": "default_profile" in str(author.get("profile_image_url") or ""),
                "verified": bool(author.get("verified")),
                "public_metrics": user_metrics,
            },
        }


def oauth1_login_handler(settings: Optional[Settings] = None, request=None) -> OAuth1Auth:
    settings = settings or get_settings()
    from app.core.config import public_callback_url

    return OAuth1Auth(
        settings.X_API_KEY,
        settings.X_API_SECRET,
        callback_uri=public_callback_url(request, settings),
    )


def x_write_ready(settings: Optional[Settings] = None, db: Optional[Session] = None) -> bool:
    return bot_write_configured(settings, db=db)
