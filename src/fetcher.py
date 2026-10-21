"""Apify call, retry, and row normalisation.

This is the only module that knows about the scraping provider.
"""
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

ACTOR_ID = "nick.cheng/x-twitter-profile-tweets-scraper"
MAX_TWEETS_PER_PROFILE = 20
RETRY_DELAY_SECS = 60


@dataclass
class FetchResult:
    ok: bool
    tweets: list = field(default_factory=list)
    profiles: dict = field(default_factory=dict)  # lower-case handle -> profile row
    error: str | None = None


def build_input(handles, since, until):
    return {
        "twitterHandles": list(handles),
        "since": since,
        "until": until,
        "maxTweetsPerProfile": MAX_TWEETS_PER_PROFILE,
        "maxItems": MAX_TWEETS_PER_PROFILE * len(handles),
        "includeRetweets": False,
        "includeReplies": False,
        "includeAuthorProfile": False,
    }


def parse_time(value):
    if isinstance(value, datetime):
        dt = value
    else:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def profile_handle(row):
    for key in ("userName", "twitterHandle", "handle", "authorUserName", "input"):
        if row.get(key):
            return str(row[key]).lstrip("@").lower()
    return None


def normalise(rows):
    tweets, profiles = [], {}
    for row in rows:
        if row.get("itemType") == "tweet" or (row.get("itemType") is None and row.get("createdAt")):
            try:
                created = parse_time(row["createdAt"])
            except (KeyError, ValueError):
                continue
            tweets.append({
                "id": str(row.get("id", "")),
                "url": row.get("url") or "",
                "created_at": created,
                "author": str(row.get("authorUserName", "")).lstrip("@").lower(),
                "is_retweet": bool(row.get("isRetweet")),
                "is_quote": bool(row.get("isQuote")),
                "is_reply": bool(row.get("isReply")),
                "text": row.get("text", ""),
            })
        else:
            handle = profile_handle(row)
            if handle:
                profiles[handle] = row
    return tweets, profiles


def _run_field(run, attr, key):
    """apify-client 3.x returns a Run model; older versions (and test fakes) return a dict."""
    return run.get(key) if isinstance(run, dict) else getattr(run, attr, None)


def _call(client, run_input, timeout_secs):
    """Run the actor and return its dataset rows. Raises if the run didn't succeed."""
    run = client.actor(ACTOR_ID).call(run_input=run_input, run_timeout=timedelta(seconds=timeout_secs))
    status = _run_field(run, "status", "status") if run else "no run returned"
    if status != "SUCCEEDED":
        raise RuntimeError(f"actor run did not succeed: {status}")
    dataset_id = _run_field(run, "default_dataset_id", "defaultDatasetId")
    return list(client.dataset(dataset_id).iterate_items())


def _run_actor(client, run_input):
    return _call(client, run_input, 300)


def _client():
    from apify_client import ApifyClient
    return ApifyClient(os.environ["APIFY_TOKEN"])


def lookup_tweet(url, tweet_id=None, client=None):
    """Look up one tweet by URL ($0.005). Returns a normalised tweet, or None if not visible."""
    client = client or _client()
    try:
        rows = _call(client, {"tweetUrls": [url], "includeAuthorProfile": False}, 120)
    except Exception as exc:
        print(f"tweet lookup failed: {type(exc).__name__}")
        return None
    usable = [r for r in rows if r.get("chargedForThis") is not False]
    tweets, _ = normalise(usable)
    if tweet_id:
        tweets = [t for t in tweets if t["id"] == str(tweet_id)]
    return tweets[0] if tweets else None


def fetch(handles, since, until, client=None, sleep=time.sleep):
    client = client or _client()
    run_input = build_input(handles, since, until)
    error = None
    for attempt in range(2):
        if attempt:
            sleep(RETRY_DELAY_SECS)
        try:
            rows = _run_actor(client, run_input)
        except Exception as exc:  # any provider failure means "unverified", never "missed"
            error = f"{type(exc).__name__}: {exc}"
            print(f"fetch attempt {attempt + 1} failed: {error}")
            continue
        tweets, profiles = normalise(rows)
        return FetchResult(ok=True, tweets=tweets, profiles=profiles)
    return FetchResult(ok=False, error=error)
