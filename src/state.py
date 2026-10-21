"""Weekly state on disk: load, merge proofs and vouches, render, commit.

Layout, per week (key = the Monday, YYYY-MM-DD):
  state/<key>.json                       scan result + message IDs (weekly-check, finalize)
  state/<key>/proofs/<tweet_id>.json     one file per submitted proof (verify-proof)
  state/<key>/vouches/<target>__<voucher>.json

Proofs and vouches each get their own file so concurrent submissions never
edit the same file. Every message is re-rendered from all files on disk.
"""
import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

from . import discord
from .evaluate import COMPLIED, FLAGGED, MISSED, UNVERIFIED, VOUCH_PENDING
from .window import APPEAL, MNL, WEEK, format_range

ROOT = Path(__file__).resolve().parent.parent
STATE_DIR = ROOT / "state"
MEMBERS_FILE = ROOT / "members.json"

VOUCHES_NEEDED = 2
MAX_LINKS = 4          # per member, keeps the summary inside one Discord message
VERIFIED = ("lookup", "manual")

PROVISIONAL = "provisional"
FINAL = "final"


def load_members():
    return json.loads(MEMBERS_FILE.read_text(encoding="utf-8"))


def handle_of(member):
    return member["x_handle"].lstrip("@").lower()


def week_key(start):
    return start.strftime("%Y-%m-%d")


def week_from_key(key):
    return datetime.fromisoformat(key).replace(tzinfo=MNL)


# --- files -------------------------------------------------------------------

def scan_path(key):
    return STATE_DIR / f"{key}.json"


def _dir(key, kind):
    return STATE_DIR / key / kind


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def load_scan(key):
    path = scan_path(key)
    return _read(path) if path.exists() else None


def save_scan(key, scan):
    return _write(scan_path(key), scan)


def _load_all(key, kind):
    folder = _dir(key, kind)
    return [_read(p) for p in sorted(folder.glob("*.json"))] if folder.exists() else []


def load_proofs(key):
    return _load_all(key, "proofs")


def load_vouches(key):
    return _load_all(key, "vouches")


def write_proof(key, proof):
    return _write(_dir(key, "proofs") / f"{proof['tweet_id']}.json", proof)


def write_vouch(key, vouch):
    return _write(_dir(key, "vouches") / f"{vouch['target']}__{vouch['voucher']}.json", vouch)


# --- status --------------------------------------------------------------------

def member_view(member, scan, proofs, vouches, final=False):
    """Effective status for one member, merged from the scan, proofs and vouches."""
    h = handle_of(member)
    entry = (scan or {}).get("members", {}).get(h, {})
    tweets = list(entry.get("tweets", []))
    mine = [p for p in proofs if p["handle"] == h]
    verified = [p for p in mine if p["verified_by"] in VERIFIED]
    pending = [p for p in mine if p["verified_by"] == VOUCH_PENDING]
    vouchers = sorted({v["voucher"] for v in vouches if v["target"] == h and v["voucher"] != h})
    vouched = bool(pending) and len(vouchers) >= VOUCHES_NEEDED

    seen = {t["id"] for t in tweets}
    links = [t["url"] for t in tweets]
    for p in verified + (pending if vouched else []):
        if p["tweet_id"] not in seen:
            seen.add(p["tweet_id"])
            links.append(p["url"])

    note = ""
    if tweets or verified:
        status = COMPLIED
        if not tweets:
            note = "proof accepted"
    elif vouched:
        status, note = COMPLIED, "vouched"
    elif pending:
        status = VOUCH_PENDING
        links = [p["url"] for p in pending]
        note = f"needs {VOUCHES_NEEDED} vouches ({len(vouchers)}/{VOUCHES_NEEDED})"
    else:
        status = entry.get("status", FLAGGED)
        if status == COMPLIED:      # scan said complied but recorded no tweets
            status = FLAGGED
    if final and status != COMPLIED:
        status = MISSED
    return {"member": member, "handle": h, "status": status, "links": links,
            "count": len(seen) if status == COMPLIED else 0, "note": note,
            "proof_mode": member.get("verify_mode") == "proof", "vouchers": vouchers}


def views_for(key, members, final=False, scan=None):
    scan = scan if scan is not None else load_scan(key)
    proofs, vouches = load_proofs(key), load_vouches(key)
    return [member_view(m, scan, proofs, vouches, final) for m in members]


# --- rendering -----------------------------------------------------------------

def _plural(n):
    return f"{n} post{'s' if n != 1 else ''}"


def _who(view, ping):
    m = view["member"]
    return f"<@{m['discord_id']}>" if ping and m.get("discord_id") else m["name"]


def _link_lines(links):
    lines = [f"   {u}" for u in links[:MAX_LINKS]]
    if len(links) > MAX_LINKS:
        lines.append(f"   …and {len(links) - MAX_LINKS} more")
    return lines


def summary_line(view, ping=False):
    m, tag = view["member"], f"(@{view['member']['x_handle'].lstrip('@')})"
    status = view["status"]
    if status == COMPLIED:
        note = f" ({view['note']})" if view["note"] else ""
        return "\n".join([f"✅ {m['name']} {tag} · {_plural(view['count'])}{note}"]
                         + _link_lines(view["links"]))
    if status == VOUCH_PENDING:
        return "\n".join([f"⏳ {m['name']} {tag} · {view['note']}, run /vouch"]
                         + _link_lines(view["links"]))
    if status == UNVERIFIED:
        return f"⚠️ {_who(view, ping)} {tag} · couldn't verify, /submit your link"
    if view["proof_mode"]:
        return f"📝 {_who(view, ping)} {tag} · awaiting proof, /submit your link"
    return f"🚩 {_who(view, ping)} {tag} · no posts found, /submit your link"


def needs_ping(view):
    return view["status"] in (FLAGGED, UNVERIFIED)


def summary_pings(views):
    return [v["member"]["discord_id"] for v in views if needs_ping(v) and v["member"].get("discord_id")]


def render_summary(key, views, now, closed=False):
    start = week_from_key(key)
    complied = sum(v["status"] == COMPLIED for v in views)
    lines = [f"📊 Weekly X check · {format_range(start, start + WEEK)} (Manila)", ""]
    lines += [summary_line(v, ping=not closed and needs_ping(v)) for v in views]
    lines += ["", f"{complied}/{len(views)} complied so far." if not closed
              else f"{complied}/{len(views)} complied."]
    if closed:
        lines.append("Closed · see final verdict")
    else:
        deadline = start + WEEK + APPEAL
        lines.append(f"Provisional · appeals close {deadline:%a %H:%M} · "
                     f"updated {now.astimezone(MNL):%a %H:%M}")
    return "\n".join(lines)


def render_verdict(key, views):
    start = week_from_key(key)
    lines = [f"🧾 Final verdict · {format_range(start, start + WEEK)}", ""]
    for v in views:
        m = v["member"]
        if v["status"] == COMPLIED:
            note = f" ({v['note']})" if v["note"] else ""
            lines.append(f"✅ {m['name']} · {_plural(v['count'])}{note}")
        else:
            lines.append(f"❌ {_who(v, ping=True)} · missed → penalty")
    complied = sum(v["status"] == COMPLIED for v in views)
    lines += ["", f"{complied}/{len(views)} complied."]
    return "\n".join(lines)


def verdict_pings(views):
    return [v["member"]["discord_id"] for v in views
            if v["status"] == MISSED and v["member"].get("discord_id")]


def refresh_summary(key, members, now, webhook_url=None):
    """Re-render the week's summary from disk and edit it in place. False if nothing to edit."""
    scan = load_scan(key)
    if not scan or not scan.get("summary_message_id"):
        return False
    webhook_url = webhook_url or os.environ["DISCORD_WEBHOOK_URL"]
    closed = scan.get("phase") == FINAL
    views = views_for(key, members, scan=scan)
    try:
        discord.edit_message(webhook_url, scan["summary_message_id"],
                             render_summary(key, views, now, closed=closed),
                             [] if closed else summary_pings(views))
    except discord.MessageNotFound:
        # Summary was deleted; the proof is still saved and the verdict will include it.
        print("summary message not found (deleted?); skipping edit")
        return False
    return True


# --- git -----------------------------------------------------------------------

BOT = ["-c", "user.name=github-actions[bot]",
       "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com"]


def _git(*args, check=True):
    return subprocess.run(["git", *args], cwd=ROOT, check=check, capture_output=True, text=True)


def commit_and_push(paths, message, attempts=3):
    """Commit `paths` and push, rebasing on conflicts. Only runs inside GitHub Actions."""
    if not os.environ.get("GITHUB_ACTIONS"):
        print(f"(not in GitHub Actions, skipping commit: {message})")
        return False
    _git("add", "--", *[str(p) for p in paths])
    if _git("diff", "--cached", "--quiet", check=False).returncode == 0:
        return False
    _git(*BOT, "commit", "-m", message)
    for attempt in range(attempts):
        if _git("push", check=False).returncode == 0:
            return True
        _git(*BOT, "pull", "--rebase", "--quiet")
    raise RuntimeError(f"git push failed after {attempts} attempts")
