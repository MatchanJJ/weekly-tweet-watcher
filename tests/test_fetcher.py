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
