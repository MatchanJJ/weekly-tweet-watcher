from src import fetcher


class FakeDataset:
    def __init__(self, rows):
        self.rows = rows

    def iterate_items(self):
        return iter(self.rows)


class FakeActor:
    def __init__(self, client):
        self.client = client

    def call(self, run_input, run_timeout, max_total_charge_usd):
        self.client.calls.append(run_input)
        self.client.actors.append(self.actor_id)
        self.client.charge_caps.append(max_total_charge_usd)
        outcome = self.client.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeClient:
    """Returns `outcomes` in order, one per actor call; every dataset holds `rows`."""
    def __init__(self, outcomes, rows=()):
        self.outcomes = list(outcomes)
        self.rows = list(rows)
        self.calls, self.actors, self.charge_caps = [], [], []

    def actor(self, actor_id):
        a = FakeActor(self)
        a.actor_id = actor_id
        return a

    def dataset(self, dataset_id):
        return FakeDataset(self.rows)


OK_RUN = {"status": "SUCCEEDED", "defaultDatasetId": "ds"}
SINCE, UNTIL = "2026-10-11T16:00:00Z", "2026-10-18T15:59:59Z"


def test_search_first_then_timeline_then_retry():
    sleeps = []
    client = FakeClient([RuntimeError(f"e{i}") for i in range(4)])
    result = fetcher.fetch(["a"], SINCE, UNTIL, client=client, sleep=sleeps.append)
    assert not result.ok and "e3" in result.error
    assert client.actors == [fetcher.SEARCH_ACTOR, fetcher.TIMELINE_ACTOR] * 2
    assert sleeps == [fetcher.RETRY_DELAY_SECS]


def test_falls_back_to_timeline(rows):
    client = FakeClient([{"status": "FAILED"}, OK_RUN], rows)
    result = fetcher.fetch(["a"], SINCE, UNTIL, client=client, sleep=lambda s: None)
    assert result.ok and client.actors == [fetcher.SEARCH_ACTOR, fetcher.TIMELINE_ACTOR]
    assert len(result.tweets) == 6
    assert set(result.profiles) == {"handle_mark", "handle_a", "handle_b"}


def test_search_input():
    client = FakeClient([OK_RUN], [{"type": "tweet", "author.userName": "a", "url": "https://x.com/a/status/1",
                                    "createdAt": "2026-10-14T00:00:00Z"}])
    fetcher.fetch(["Jadeadcs", "robneodev", "Fuzz1_"], SINCE, UNTIL, client=client)
    sent = client.calls[0]
    assert sent["searchTerms"][0] == "from:Jadeadcs since:2026-10-10 until:2026-10-19 -filter:retweets -filter:replies"
    assert sent["sort"] == "Latest" and sent["maxItems"] == 60
    assert client.charge_caps == [fetcher.MAX_CHARGE_USD]


def test_timeline_input():
    sent = fetcher.build_input(["a", "b", "c"], SINCE, UNTIL)
    assert sent["maxItems"] == 60 and sent["twitterHandles"] == ["a", "b", "c"]
    assert sent["includeRetweets"] is False


def test_apify_client_v3_run_model(rows):
    from types import SimpleNamespace
    run = SimpleNamespace(status="SUCCEEDED", default_dataset_id="ds")
    result = fetcher.fetch(["a"], SINCE, UNTIL, client=FakeClient([run], rows))
    assert result.ok and len(result.tweets) == 6


def test_fake_row_with_mismatched_id_is_dropped():
    # A real snowflake ID minted 2022-10-28, claiming to be from Oct 2026.
    row = {"type": "tweet", "author.userName": "a", "createdAt": "2026-10-14T00:00:00Z",
           "url": "https://x.com/a/status/1585841080431321088"}
    assert fetcher.normalise([row])[0] == []


def test_lookup_tries_both_actors():
    row = {"type": "tweet", "author.userName": "a", "createdAt": "2026-10-14T00:00:00Z",
           "url": "https://x.com/a/status/5"}
    client = FakeClient([OK_RUN, OK_RUN], [{"noResults": True}])
    assert fetcher.lookup_tweet("https://x.com/a/status/5", "5", client=client) is None
    assert client.actors == [fetcher.TIMELINE_ACTOR, fetcher.SEARCH_ACTOR]
    assert client.calls[1] == {"startUrls": ["https://x.com/a/status/5"], "maxItems": 1}
    client = FakeClient([RuntimeError("down"), OK_RUN], [row])
    assert fetcher.lookup_tweet("https://x.com/a/status/5", "5", client=client)["author"] == "a"


def test_real_actor_output_shape():
    """Rows as the actor actually returns them (tests/fixtures/run_real.json)."""
    import json
    from datetime import datetime, timezone
    from pathlib import Path
    rows = json.loads((Path(__file__).parent / "fixtures" / "run_real.json").read_text(encoding="utf-8"))
    tweets, profiles = fetcher.normalise(rows)
    assert len(tweets) == 3 and profiles == {}
    t = tweets[0]
    assert t["author"] == "robneodev" and t["id"] == "2111816834118984052"
    assert t["created_at"] == datetime(2026, 10, 18, 13, 49, 3, tzinfo=timezone.utc)
    assert t["text"].startswith("Guys") and not t["is_retweet"]


def test_nested_author_and_id_from_url():
    row = {"type": "tweet", "author": {"userName": "Fuzz1_"}, "createdAt": "2026-10-14T00:00:00Z",
           "url": "https://x.com/Fuzz1_/status/123"}
    t = fetcher.normalise([row])[0][0]
    assert (t["author"], t["id"]) == ("fuzz1_", "123")


def test_profile_rows_and_retweet_text():
    rows = [{"type": "profile", "userName": "handle_b", "error": "protected"},
            {"type": "tweet", "author.userName": "a", "createdAt": "Sun Oct 18 13:49:03 +0000 2026",
             "fullText": "RT @someone: hi", "url": "https://x.com/a/status/1"}]
    tweets, profiles = fetcher.normalise(rows)
    assert "handle_b" in profiles and tweets[0]["is_retweet"] is True
