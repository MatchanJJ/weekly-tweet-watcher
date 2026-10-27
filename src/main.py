"""Monday scan: window → fetch → evaluate → save state → post provisional summary."""
import os
import sys
from datetime import datetime

from . import blog, discord, fetcher, manual, state
from .evaluate import COMPLIED, FLAGGED, evaluate
from .window import MNL, scan_bounds, judged_week


def env_flag(name):
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes")


def scan_entry(result):
    return {"status": result.status, "reason": result.reason,
            "tweets": [{"id": t["id"], "url": t["url"] or manual.canonical_url(result.handle, t["id"])}
                       for t in result.tweets]}


def check_blogs(members, entries, start, end, get=None):
    """Members with a `blog` who have no qualifying tweet pass if they published a
    post that week. If the blog can't be read, the tweet result stands."""
    for m in members:
        h = state.handle_of(m)
        if not m.get("blog") or entries[h]["status"] == COMPLIED:
            continue
        try:
            found = blog.posts_in(m["blog"], start, end, get)
        except Exception as exc:
            print(f"  blog check for {m['name']} failed: {type(exc).__name__}: {exc}")
            continue
        if found:
            print(f"  {m['name']}: no tweet, but blogged: {', '.join(p['title'] for p in found)}")
            entries[h] = {"status": COMPLIED, "reason": "blog post",
                          "tweets": [{"id": p["id"], "url": p["url"]} for p in found]}


def main(now=None, fetch=None, blog_get=None):
    now = now or datetime.now(MNL)
    fetch = fetch or fetcher.fetch
    dry_run = env_flag("DRY_RUN")
    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not os.environ.get("SORSA_API_KEY"):
        print("SORSA_API_KEY is not set", file=sys.stderr)
        return 1
    if not webhook and not dry_run:
        print("DISCORD_WEBHOOK_URL is not set (use DRY_RUN=true to print instead)", file=sys.stderr)
        return 1

    members = state.load_members()
    try:
        start, end = judged_week(now=now, week_start=os.environ.get("WEEK_START") or None)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    key = state.week_key(start)
    existing = state.load_scan(key) or {}
    if existing.get("phase") == state.FINAL:
        print(f"Week {key} is already final; nothing to do.")
        return 0

    since, until = scan_bounds(start, end)
    print(f"Judging {start:%Y-%m-%d %H:%M} – {end:%Y-%m-%d %H:%M} Manila ({since} → {until})")

    scanned = [m for m in members if m.get("verify_mode") != "proof"]
    entries = {state.handle_of(m): {"status": FLAGGED, "reason": "proof mode", "tweets": []}
               for m in members if m not in scanned}
    if scanned:
        result = fetch([m["x_handle"].lstrip("@") for m in scanned], since, until)
        for r in evaluate(scanned, result, start, end):
            entries[r.handle] = scan_entry(r)
    check_blogs(members, entries, start, end, blog_get)

    scan = {"week_start": key, "phase": state.PROVISIONAL,
            "summary_message_id": existing.get("summary_message_id"),
            "scanned_at": now.isoformat(),
            "members": {state.handle_of(m): entries[state.handle_of(m)] for m in members}}

    new_proofs, rejected = manual.manual_proofs(
        members, manual.split_links(os.environ.get("EXTRA_LINKS")), start, end, now)
    for url, reason in rejected:
        print(f"  rejected manual link {url}: {reason}")

    proofs = state.load_proofs(key) + new_proofs
    views = [state.member_view(m, scan, proofs, state.load_vouches(key)) for m in members]
    for v in views:
        print(f"  {v['member']['name']}: {v['status']} ({v['count']} posts) {v['note']}")
    text = state.render_summary(key, views, now)

    if dry_run:
        discord.post_message(webhook, text, state.summary_pings(views), dry_run=True)
        return 0

    written = [state.write_proof(key, p) for p in new_proofs]
    pings = state.summary_pings(views)
    try:
        if scan["summary_message_id"]:
            try:
                discord.edit_message(webhook, scan["summary_message_id"], text, pings)
            except discord.MessageNotFound:
                print("The old summary was deleted; posting a new one.")
                scan["summary_message_id"] = None
        if not scan["summary_message_id"]:
            scan["summary_message_id"] = discord.post_message(webhook, text, pings)
    except Exception as exc:
        print(f"Posting to Discord failed: {exc}", file=sys.stderr)
        return 1
    written.append(state.save_scan(key, scan))
    state.commit_and_push(written, f"scan: week of {key}")
    # A proof may have landed while we were scanning; the rebase pulled it in.
    state.refresh_summary(key, members, now, webhook)
    return 0


if __name__ == "__main__":
    sys.exit(main())
