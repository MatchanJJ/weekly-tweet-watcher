"""Tweet link parsing, plus admin-supplied proofs (EXTRA_LINKS) with no API call."""
import re
from datetime import datetime, timezone

X_EPOCH_MS = 1288834974657
LINK_RE = re.compile(
    r"(?:https?://)?(?:www\.|mobile\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status(?:es)?/(\d+)")


def split_links(raw):
    return [s for s in re.split(r"[\s,]+", raw or "") if s]


def tweet_time(tweet_id):
    return datetime.fromtimestamp(((int(tweet_id) >> 22) + X_EPOCH_MS) / 1000, tz=timezone.utc)


def parse_link(url):
    """Return (handle, tweet_id, posted_utc) or None if the URL isn't a tweet link."""
    m = LINK_RE.search(url or "")
    if not m:
        return None
    handle, tweet_id = m.group(1).lower(), m.group(2)
    return handle, tweet_id, tweet_time(tweet_id)


def canonical_url(handle, tweet_id):
    return f"https://x.com/{handle}/status/{tweet_id}"


def manual_proofs(members, links, start, end, now):
    """Turn EXTRA_LINKS into proof records. Returns (proofs, rejected[(url, reason)])."""
    handles = {m["x_handle"].lstrip("@").lower() for m in members}
    proofs, rejected = [], []
    for url in links:
        parsed = parse_link(url)
        if not parsed:
            rejected.append((url, "not a tweet link"))
            continue
        handle, tweet_id, posted = parsed
        if handle not in handles:
            rejected.append((url, f"@{handle} is not a member"))
        elif not (start <= posted < end):
            rejected.append((url, "posted outside the judged week"))
        else:
            proofs.append({"tweet_id": tweet_id, "url": canonical_url(handle, tweet_id),
                           "handle": handle, "verified_by": "manual",
                           "created_at": posted.isoformat(), "at": now.isoformat()})
    return proofs, rejected
