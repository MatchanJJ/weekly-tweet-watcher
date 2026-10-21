from src import fetcher


class FakeDataset:
    def __init__(self, rows):
        self.rows = rows

    def iterate_items(self):
        return iter(self.rows)


class FakeActor:
    def __init__(self, client):
        self.client = client

    def call(self, run_input, run_timeout):
        self.client.calls.append(run_input)
        outcome = self.client.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeClient:
    def __init__(self, outcomes, rows=()):
        self.outcomes = list(outcomes)
        self.rows = list(rows)
        self.calls = []

    def actor(self, actor_id):
        assert actor_id == fetcher.ACTOR_ID
        return FakeActor(self)

    def dataset(self, dataset_id):
        return FakeDataset(self.rows)


OK_RUN = {"status": "SUCCEEDED", "defaultDatasetId": "ds"}


def test_fails_twice_returns_not_ok():
    sleeps = []
    client = FakeClient([RuntimeError("x"), RuntimeError("y")])
    result = fetcher.fetch(["a"], "s", "u", client=client, sleep=sleeps.append)
    assert not result.ok and "y" in result.error
    assert len(client.calls) == 2 and sleeps == [fetcher.RETRY_DELAY_SECS]


def test_failed_run_status_is_retried(rows):
    client = FakeClient([{"status": "FAILED"}, OK_RUN], rows)
    result = fetcher.fetch(["a"], "s", "u", client=client, sleep=lambda s: None)
    assert result.ok and len(client.calls) == 2
    assert len(result.tweets) == 6
    assert set(result.profiles) == {"handle_mark", "handle_a", "handle_b"}


def test_input_has_spend_cap():
    client = FakeClient([OK_RUN])
    fetcher.fetch(["a", "b", "c"], "2026-10-11T16:00:00Z", "2026-10-18T15:59:59Z", client=client)
    sent = client.calls[0]
    assert sent["maxItems"] == 60 and sent["twitterHandles"] == ["a", "b", "c"]
    assert sent["includeRetweets"] is False


def test_apify_client_v3_run_model(rows):
    from types import SimpleNamespace
    run = SimpleNamespace(status="SUCCEEDED", default_dataset_id="ds")
    result = fetcher.fetch(["a"], "s", "u", client=FakeClient([run], rows))
    assert result.ok and len(result.tweets) == 6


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
