from datetime import datetime, timezone

import requests

from src import fetcher


class FakeResponse:
    def __init__(self, status, body):
        self.status_code, self.body, self.text = status, body, str(body)

    def json(self):
        return self.body


class FakeSession:
    """Answers each POST from `routes[(path, username, tweet_link or query)]`, a list popped
    in order. Searches nobody routed find nothing."""
    def __init__(self, routes):
        self.routes = {k: list(v) for k, v in routes.items()}
        self.calls = []

    def post(self, url, json, timeout):
        path = url.removeprefix(fetcher.BASE_URL)
        self.calls.append((path, json))
        key = (path, json.get("username") or json.get("tweet_link") or json.get("query"))
        if key not in self.routes and path == "/search-tweets":
            return ok([])
        outcome = self.routes[key].pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def ok(tweets, cursor=None):
    return FakeResponse(200, {"tweets": tweets, "next_cursor": cursor})


def err(status, message="nope"):
    return FakeResponse(status, {"message": message})


def tw(handle, tweet_id, created, **extra):
    return {"id": tweet_id, "created_at": created, "full_text": "hi", "user": {"username": handle}, **extra}


SINCE, UNTIL = "2026-10-11T16:00:00Z", "2026-10-18T15:59:59Z"


def no_sleep(secs):
    pass


def retries(sleeps):
    return sleeps.count(fetcher.RETRY_DELAY_SECS)


def test_fetch_each_handle_timeline():
    session = FakeSession({("/user-tweets", "a"): [ok([tw("a", "1", "2026-10-14T00:00:00Z")])],
                           ("/user-tweets", "B"): [ok([])]})
    sleeps = []
    result = fetcher.fetch(["a", "B"], SINCE, UNTIL, session=session, sleep=sleeps.append)
    assert result.ok and [t["id"] for t in result.tweets] == ["1"]
    assert result.profiles == {"a": {"username": "a"}, "b": {}}
    assert [c[0] for c in session.calls] == ["/user-tweets", "/user-tweets", "/search-tweets"]
    assert sleeps == [fetcher.PAUSE_SECS] * 2     # paced, never back to back


def test_pages_back_until_past_the_window():
    pinned = tw("a", "9", "2025-01-01T00:00:00Z")
    session = FakeSession({("/user-tweets", "a"): [
        ok([pinned, tw("a", "3", "2026-10-17T00:00:00Z")], "c1"),
        ok([tw("a", "2", "2026-10-12T00:00:00Z"), tw("a", "1", "2026-10-05T00:00:00Z")], "c2"),
    ]})
    result = fetcher.fetch(["a"], SINCE, UNTIL, session=session, sleep=no_sleep)
    assert [t["id"] for t in result.tweets] == ["9", "3", "2", "1"]
    assert session.calls[1] == ("/user-tweets", {"username": "a", "next_cursor": "c1"})
    assert len(session.calls) == 2      # page 2 reached Oct 5, so no third request


def test_page_limit():
    pages = [ok([tw("a", str(i), "2026-10-17T00:00:00Z")], f"c{i}") for i in range(5)]
    session = FakeSession({("/user-tweets", "a"): pages})
    fetcher.fetch(["a"], SINCE, UNTIL, session=session, sleep=no_sleep)
    assert len(session.calls) == fetcher.MAX_PAGES      # it found posts, so no search


def test_one_bad_account_does_not_sink_the_rest():
    sleeps = []
    session = FakeSession({("/user-tweets", "a"): [ok([tw("a", "1", "2026-10-14T00:00:00Z")])],
                           ("/user-tweets", "gone"): [err(404, "User not found")]})
    result = fetcher.fetch(["a", "gone"], SINCE, UNTIL, session=session, sleep=sleeps.append)
    assert result.ok and result.profiles["gone"] == {"error": "HTTP 404: User not found"}
    assert retries(sleeps) == 0         # a missing account isn't retried


def test_transient_error_is_retried_once():
    sleeps = []
    session = FakeSession({("/user-tweets", "a"): [err(500), ok([tw("a", "1", "2026-10-14T00:00:00Z")])],
                           ("/user-tweets", "b"): [ok([])]})
    result = fetcher.fetch(["a", "b"], SINCE, UNTIL, session=session, sleep=sleeps.append)
    assert result.ok and len(result.tweets) == 1 and "error" not in result.profiles["a"]
    assert retries(sleeps) == 1


def test_used_up_key_is_not_retried():
    sleeps = []
    session = FakeSession({("/user-tweets", "a"): [ok([])],
                           ("/user-tweets", "b"): [err(403, "request limit exceeded")]})
    result = fetcher.fetch(["a", "b"], SINCE, UNTIL, session=session, sleep=sleeps.append)
    assert result.profiles["b"] == {"error": "HTTP 403: request limit exceeded"}
    assert retries(sleeps) == 0
    assert [c[0] for c in session.calls] == ["/user-tweets", "/search-tweets", "/user-tweets"]


def test_every_account_failing_is_a_failed_scan():
    session = FakeSession({("/user-tweets", "a"): [err(500, "Internal error")] * 2,
                           ("/user-tweets", "b"): [requests.ConnectionError("down")] * 2})
    result = fetcher.fetch(["a", "b"], SINCE, UNTIL, session=session, sleep=lambda s: None)
    assert not result.ok
    assert "@a: HTTP 500: Internal error" in result.error and "ConnectionError" in result.error


def test_normalise_sorsa_tweet():
    row = tw("Fuzz1_", "123", "2026-10-14T00:00:00Z", is_quote_status=True, is_reply=False,
             full_text="look at this")
    t = fetcher.normalise_tweet(row)
    assert t == {"id": "123", "url": "https://x.com/Fuzz1_/status/123",
                 "created_at": datetime(2026, 10, 14, tzinfo=timezone.utc), "author": "fuzz1_",
                 "is_retweet": False, "is_quote": True, "is_reply": False, "text": "look at this"}
    assert fetcher.normalise_tweet(tw("a", "1", "2026-10-14T00:00:00Z", retweeted_status={"id": "2"}))["is_retweet"]
    assert fetcher.normalise_tweet({"id": "1", "user": {"username": "a"}}) is None


def test_fake_row_with_mismatched_id_is_dropped():
    # A real snowflake ID minted 2022-10-28, claiming to be from Oct 2026.
    assert fetcher.normalise([tw("a", "1585841080431321088", "2026-10-14T00:00:00Z")])[0] == []


def embed_get(*responses):
    """A fake requests.get for the embed endpoint, answering in order."""
    queue, calls = list(responses), []

    def get(url, params, timeout):
        calls.append(params)
        outcome = queue.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome
    get.calls = calls
    return get


# What cdn.syndication.twimg.com/tweet-result returned for Mark's Oct 24 tweet (trimmed).
EMBED_MARK = {"__typename": "Tweet", "id_str": "2113686924015878633", "created_at": "2026-10-23T17:40:07.000Z",
              "text": "Hi guyss! been side tracked", "user": {"screen_name": "Jadeadcs"}}
MARK_URL = "https://x.com/Jadeadcs/status/2113686924015878633"


def test_lookup_uses_free_embed_first():
    get = embed_get(FakeResponse(200, EMBED_MARK))
    session = FakeSession({})
    t = fetcher.lookup_tweet(MARK_URL, "2113686924015878633", session=session, get=get)
    assert (t["author"], t["id"]) == ("jadeadcs", "2113686924015878633")
    assert t["created_at"] == datetime(2026, 10, 23, 17, 40, 7, tzinfo=timezone.utc)
    assert not (t["is_reply"] or t["is_quote"] or t["is_retweet"])
    assert get.calls[0]["id"] == "2113686924015878633" and get.calls[0]["token"]
    assert session.calls == []                      # no Sorsa request spent


def test_embed_reply_and_quote_flags():
    reply = dict(EMBED_MARK, in_reply_to_status_id_str="1", quoted_tweet={"id_str": "2"})
    t = fetcher.lookup_tweet(MARK_URL, get=embed_get(FakeResponse(200, reply)))
    assert t["is_reply"] and t["is_quote"]


def test_lookup_falls_back_to_sorsa():
    url = "https://x.com/a/status/5"
    session = FakeSession({("/tweet-info", url): [FakeResponse(200, tw("a", "5", "2026-10-14T00:00:00Z")),
                                                  FakeResponse(200, tw("a", "6", "2026-10-14T00:00:00Z")),
                                                  err(404, "Tweet not found")]})
    tombstone = FakeResponse(200, {"__typename": "TweetTombstone"})
    get = embed_get(FakeResponse(404, ""), requests.ConnectionError("down"), tombstone)
    assert fetcher.lookup_tweet(url, "5", session=session, get=get)["author"] == "a"
    assert fetcher.lookup_tweet(url, "5", session=session, get=get) is None    # a different tweet came back
    assert fetcher.lookup_tweet(url, "5", session=session, get=get) is None
    assert session.calls[0] == ("/tweet-info", {"tweet_link": url})


def test_lookup_without_sorsa_key(monkeypatch):
    monkeypatch.delenv("SORSA_API_KEY", raising=False)
    assert fetcher.lookup_tweet(MARK_URL, get=embed_get(FakeResponse(404, ""))) is None


def test_embed_token_matches_widget():
    # Same formula as X's embed widget: (id / 1e15 * π).toString(36) without zeros or ".".
    assert fetcher.embed_token("2113686924015878633") == fetcher.embed_token(2113686924015878633)
    assert fetcher.embed_token("2113686924015878633").isalnum()


def test_real_sorsa_date_format():
    """Sorsa's docs say ISO 8601, but /tweet-info really returns Twitter-style dates."""
    row = tw("Jadeadcs", "2113686924015878633", "Fri Oct 23 17:40:07 +0000 2026")
    assert fetcher.normalise_tweet(row)["created_at"] == datetime(2026, 10, 23, 17, 40, 7, tzinfo=timezone.utc)


def test_search_finds_what_the_timeline_missed():
    """Oct 19–25: the timeline had nothing recent for Jadeadcs, but X search found the Oct 24 post."""
    since, until = "2026-10-18T16:00:00Z", "2026-10-25T15:59:59Z"
    query = "from:Jadeadcs since:2026-10-17 until:2026-10-26 -filter:retweets -filter:replies"
    old = tw("Jadeadcs", "2111722913737187707", "Sun Oct 18 07:35:51 +0000 2026")
    new = tw("Jadeadcs", "2113686924015878633", "Fri Oct 23 17:40:07 +0000 2026")
    session = FakeSession({("/user-tweets", "Jadeadcs"): [ok([old])],
                           ("/search-tweets", query): [ok([new, old])]})
    result = fetcher.fetch(["Jadeadcs"], since, until, session=session, sleep=no_sleep)
    assert [t["id"] for t in result.tweets] == ["2111722913737187707", "2113686924015878633"]
    assert session.calls[1] == ("/search-tweets", {"query": query, "order": "latest"})


def test_failed_search_keeps_the_timeline_result():
    session = FakeSession({("/user-tweets", "a"): [ok([tw("a", "1", "2026-10-01T00:00:00Z")])],
                           ("/search-tweets", fetcher.search_query("a", fetcher.parse_time(SINCE),
                                                                   fetcher.parse_time(UNTIL))): [err(500)]})
    result = fetcher.fetch(["a"], SINCE, UNTIL, session=session, sleep=no_sleep)
    assert result.ok and [t["id"] for t in result.tweets] == ["1"] and "error" not in result.profiles["a"]
