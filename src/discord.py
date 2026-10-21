"""Discord transport: webhook posts/edits and interaction replies."""
import json
import time

import requests

API = "https://discord.com/api/v10"
LIMIT = 2000
SUPPRESS_EMBEDS = 4


def payload(content, users=()):
    if len(content) > LIMIT:
        content = content[:LIMIT - 1] + "…"
    return {
        "content": content,
        "flags": SUPPRESS_EMBEDS,
        "allowed_mentions": {"parse": [], "users": list(users)},
    }


class MessageNotFound(Exception):
    """The message (or webhook) is gone, e.g. someone deleted the summary."""


def _send(method, url, body, session):
    for attempt in range(2):
        resp = session.request(method, url, json=body, timeout=30)
        if resp.status_code == 429 and attempt == 0:
            time.sleep(float(resp.json().get("retry_after", 1)))
            continue
        if resp.status_code == 404:
            raise MessageNotFound(f"Discord returned 404 for {method}")
        resp.raise_for_status()
        return resp


def post_message(webhook_url, content, users=(), dry_run=False, session=requests):
    """Post one message and return its ID (None in dry-run)."""
    body = payload(content, users)
    if dry_run:
        print(json.dumps(body, ensure_ascii=False, indent=2))
        return None
    resp = _send("POST", f"{webhook_url}?wait=true", body, session)
    return resp.json()["id"]


def edit_message(webhook_url, message_id, content, users=(), session=requests):
    _send("PATCH", f"{webhook_url}/messages/{message_id}", payload(content, users), session)


def edit_interaction_reply(app_id, token, content, session=requests):
    """Set the private reply to a deferred slash command. Never log `token`."""
    body = {"content": content[:LIMIT], "allowed_mentions": {"parse": []}}
    _send("PATCH", f"{API}/webhooks/{app_id}/{token}/messages/@original", body, session)
