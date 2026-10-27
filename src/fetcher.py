"""Tweet sources: Sorsa for the weekly scan, X's free embed endpoint for single lookups.

This is the only module that knows about the providers.
Sorsa docs: https://api.sorsa.io/v3/static/sorsa_api_v3_documentation_en.txt
"""
import math
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import requests

BASE_URL = "https://api.sorsa.io/v3"
EMBED_URL = "https://cdn.syndication.twimg.com/tweet-result"   # what X's embedded tweets load; no key
MAX_PAGES = 3          # 20 tweets a page, one request each
RETRY_DELAY_SECS = 60
PAUSE_SECS = 3         # between Sorsa requests, to stay well clear of its rate limit
X_EPOCH_MS = 1288834974657
ID_CLOCK_SKEW = timedelta(minutes=10)


@dataclass
class FetchResult:
    ok: bool
    tweets: list = field(default_factory=list)
    profiles: dict = field(default_factory=dict)  # lower-case handle -> user object, or {"error": ...}
    error: str | None = None


class SorsaError(RuntimeError):
    def __init__(self, status, message):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status


TWITTER_TIME = "%a %b %d %H:%M:%S %z %Y"     # "Sun Oct 18 13:49:03 +0000 2026"


def parse_time(value):
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip()
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            dt = datetime.strptime(text, TWITTER_TIME)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def id_matches_time(tweet_id, created):
    """Real tweet IDs encode their creation time. Short test/legacy IDs are not checked."""
    if not str(tweet_id).isdigit() or int(tweet_id) < 10**17:
        return True
    id_time = datetime.fromtimestamp(((int(tweet_id) >> 22) + X_EPOCH_MS) / 1000, tz=timezone.utc)
    return abs(id_time - created) <= ID_CLOCK_SKEW


def normalise_tweet(row):
    """Map one Sorsa tweet object to our tweet dict, or None if it can't be read."""
    author = str((row.get("user") or {}).get("username") or "").lstrip("@")
    tweet_id = str(row.get("id") or "")
    try:
        created = parse_time(row["created_at"])
    except (KeyError, TypeError, ValueError):
        return None
    if not author or not tweet_id or not id_matches_time(tweet_id, created):
        return None
    text = row.get("full_text") or ""
    return {
        "id": tweet_id,
        "url": f"https://x.com/{author}/status/{tweet_id}",
        "created_at": created,
        "author": author.lower(),
        "is_retweet": bool(row.get("retweeted_status")) or text.startswith("RT @"),
        "is_quote": bool(row.get("is_quote_status")),
        "is_reply": bool(row.get("is_reply")),
        "text": text,
    }


def normalise(rows):
    """Sorsa tweet objects -> (tweets, author user objects by lower-case handle)."""
    tweets, profiles = [], {}
    for row in rows:
        tweet = normalise_tweet(row)
        if tweet:
            tweets.append(tweet)
            profiles.setdefault(tweet["author"], row.get("user") or {})
    return tweets, profiles


def _session():
    session = requests.Session()
    session.headers["ApiKey"] = os.environ["SORSA_API_KEY"]
    return session


class _Paced:
    """Wraps a session so consecutive requests are PAUSE_SECS apart."""
    def __init__(self, session, sleep):
        self.session, self.sleep, self.used = session, sleep, False

    def post(self, *args, **kwargs):
        if self.used:
            self.sleep(PAUSE_SECS)
        self.used = True
        return self.session.post(*args, **kwargs)


def _post(session, path, body):
    resp = session.post(f"{BASE_URL}{path}", json=body, timeout=60)
    if resp.status_code != 200:
        try:
            message = resp.json().get("message")
        except ValueError:
            message = None
        raise SorsaError(resp.status_code, message or resp.text[:200])
    return resp.json()


def user_timeline(session, handle, since):
    """The user's tweets, newest first, paging back until we pass `since`."""
    rows, cursor = [], None
    for _ in range(MAX_PAGES):
        body = {"username": handle}
        if cursor:
            body["next_cursor"] = cursor
        data = _post(session, "/user-tweets", body)
        page = data.get("tweets") or []
        rows += page
        cursor = data.get("next_cursor")
        # The last row is the oldest; a pinned tweet only ever comes first.
        oldest = normalise_tweet(page[-1]) if page else None
        if not cursor or not page or (oldest and oldest["created_at"] < since):
            break
    return rows


def search_query(handle, since, until):
    """X search for one week. Search dates are UTC days, so widen by a day on each
    side; evaluate.py applies the exact window."""
    d0 = (since - timedelta(days=1)).strftime("%Y-%m-%d")
    d1 = (until + timedelta(days=1)).strftime("%Y-%m-%d")
    return f"from:{handle} since:{d0} until:{d1} -filter:retweets -filter:replies"


def search_tweets(session, handle, since, until):
    data = _post(session, "/search-tweets", {"query": search_query(handle, since, until), "order": "latest"})
    return data.get("tweets") or []


def _has_post_in(tweets, since, until):
    return any(since <= t["created_at"] <= until and not (t["is_retweet"] or t["is_reply"]) for t in tweets)


def embed_token(tweet_id):
    """The token X's embed widget sends with each lookup: (id / 1e15 · π) in base 36,
    without zeros or the point."""
    x = int(tweet_id) / 1e15 * math.pi
    whole, frac = int(x), x - int(x)
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = ""
    while whole:
        whole, d = divmod(whole, 36)
        out = digits[d] + out
    for _ in range(10):
        frac *= 36
        out += digits[int(frac)]
        frac -= int(frac)
    return out.replace("0", "")


def embed_lookup(tweet_id, get=requests.get):
    """One public tweet from X's embed endpoint, or None if X won't show it."""
    resp = get(EMBED_URL, params={"id": tweet_id, "token": embed_token(tweet_id)}, timeout=30)
    if resp.status_code != 200:
        return None
    data = resp.json()
    if data.get("__typename") != "Tweet":      # e.g. TweetTombstone for deleted or private tweets
        return None
    return normalise_tweet({
        "id": data.get("id_str"), "created_at": data.get("created_at"), "full_text": data.get("text"),
        "user": {"username": (data.get("user") or {}).get("screen_name")},
        "is_reply": bool(data.get("in_reply_to_status_id_str")),
        "is_quote_status": bool(data.get("quoted_tweet")),
    })


def lookup_tweet(url, tweet_id=None, session=None, get=requests.get):
    """Look up one tweet: X's free embed endpoint first, then Sorsa if a key is set.
    Returns a normalised tweet, or None if neither can see it."""
    match = re.search(r"/status(?:es)?/(\d+)", url)
    tweet_id = str(tweet_id or (match and match.group(1)) or "")
    tweet = None
    try:
        tweet = embed_lookup(tweet_id, get) if tweet_id else None
    except (requests.RequestException, ValueError) as exc:
        print(f"embed lookup failed: {type(exc).__name__}: {exc}")
    if tweet is None and (session or os.environ.get("SORSA_API_KEY")):
        try:
            tweet = normalise_tweet(_post(session or _session(), "/tweet-info", {"tweet_link": url}))
        except (SorsaError, requests.RequestException) as exc:
            print(f"Sorsa lookup failed: {type(exc).__name__}: {exc}")
    if tweet and tweet_id and tweet["id"] != tweet_id:
        return None
    return tweet


def fetch(handles, since, until, session=None, sleep=time.sleep):
    """Each handle's timeline. One bad account doesn't sink the others; only when no
    account could be fetched is the whole scan a failure ("unverified", never "missed")."""
    session = _Paced(session or _session(), sleep)
    since, until = parse_time(since), parse_time(until)
    tweets, profiles, errors = [], {}, {}
    pending = list(handles)
    for attempt in range(2):
        if attempt:
            sleep(RETRY_DELAY_SECS)
        failed = []
        for handle in pending:
            try:
                rows = user_timeline(session, handle, since)
            except SorsaError as exc:
                errors[handle] = str(exc)
                # Missing/suspended account (404) or a bad or used-up key (401/403):
                # retrying in a minute won't help.
                if exc.status not in (401, 403, 404):
                    failed.append(handle)
            except requests.RequestException as exc:
                errors[handle] = f"{type(exc).__name__}: {exc}"
                failed.append(handle)
            else:
                errors.pop(handle, None)
                got, _ = normalise(rows)
                if not _has_post_in(got, since, until):
                    # The timeline skips some accounts' recent posts (Mark's Oct 24
                    # tweet, Oct 2026); X search finds them.
                    try:
                        found, _ = normalise(search_tweets(session, handle, since, until))
                    except (SorsaError, requests.RequestException) as exc:
                        print(f"search for @{handle} failed: {exc}")
                    else:
                        seen = {t["id"] for t in got}
                        got += [t for t in found if t["id"] not in seen]
                tweets += got
                user = (rows[0].get("user") if rows else None) or {}
                profiles[handle.lower()] = user
        for handle in failed:
            print(f"fetch attempt {attempt + 1} failed for @{handle}: {errors[handle]}")
        pending = failed
        if not pending:
            break
    for handle, error in errors.items():
        profiles[handle.lower()] = {"error": error}
    if len(errors) == len(handles):
        return FetchResult(ok=False, error="; ".join(f"@{h}: {e}" for h, e in errors.items()))
    print(f"fetched {len(tweets)} tweets via Sorsa")
    return FetchResult(ok=True, tweets=tweets, profiles=profiles)
