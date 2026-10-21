from src import discord


class FakeResp:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body or {}

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeSession:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def request(self, method, url, json, timeout):
        self.calls.append((method, url, json))
        return self.responses.pop(0)


def test_post_waits_and_returns_id():
    s = FakeSession(FakeResp(body={"id": "42"}))
    assert discord.post_message("https://hook", "hi", ["333"], session=s) == "42"
    method, url, body = s.calls[0]
    assert method == "POST" and url == "https://hook?wait=true"
    assert body["flags"] == 4
    assert body["allowed_mentions"] == {"parse": [], "users": ["333"]}


def test_edit_targets_message():
    s = FakeSession(FakeResp())
    discord.edit_message("https://hook", "42", "new", session=s)
    assert s.calls[0][:2] == ("PATCH", "https://hook/messages/42")


def test_rate_limit_retried_once(monkeypatch):
    monkeypatch.setattr(discord.time, "sleep", lambda s: None)
    s = FakeSession(FakeResp(429, {"retry_after": 0.1}), FakeResp(body={"id": "1"}))
    assert discord.post_message("https://hook", "hi", session=s) == "1"
    assert len(s.calls) == 2


def test_interaction_reply_url():
    s = FakeSession(FakeResp())
    discord.edit_interaction_reply("app", "tok", "ok", session=s)
    assert s.calls[0][1] == "https://discord.com/api/v10/webhooks/app/tok/messages/@original"


def test_overlong_content_truncated():
    assert len(discord.payload("x" * 2500)["content"]) == 2000


def test_dry_run_does_not_post(capsys):
    class Boom:
        def request(self, *a, **k):
            raise AssertionError("should not post")
    assert discord.post_message("https://hook", "hello", dry_run=True, session=Boom()) is None
    assert '"content": "hello"' in capsys.readouterr().out


def test_404_raises_message_not_found():
    import pytest
    s = FakeSession(FakeResp(404))
    with pytest.raises(discord.MessageNotFound):
        discord.edit_message("https://hook", "42", "x", session=s)
