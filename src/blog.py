"""Blog posts as a fallback for members who sometimes blog instead of tweeting.

Built for chicocaine.dev: a single-page app whose post list is compiled into its
main script as `{id:`entry_02`,title:`…`,date:`24-10-2026`,…}` (day-month-year).
There's no feed, so we read that list. If the site's layout changes and no posts
can be found, this raises rather than reporting "no posts".
"""
import re
from datetime import datetime
from urllib.parse import urljoin

import requests

from .window import MNL

SCRIPT = re.compile(r"""<script[^>]*type=["']module["'][^>]*src=["']([^"']+)["']""")
Q = r"""[`'"]"""
POST = re.compile(r"\{id:" + Q + r"([\w-]+)" + Q + r"[^{}]*?date:" + Q + r"(\d{1,2})-(\d{1,2})-(\d{4})" + Q)
TITLE = re.compile(r"title:" + Q + r"([^`'\"]*)" + Q)


class BlogError(RuntimeError):
    pass


def _get(get, url):
    resp = get(url, timeout=30)
    if resp.status_code != 200:
        raise BlogError(f"HTTP {resp.status_code} from {url}")
    return resp.text


def posts(site, get=None):
    """Every post on the site: [{"id", "url", "title", "date"}], date in Manila."""
    get = get or requests.get
    match = SCRIPT.search(_get(get, site))
    if not match:
        raise BlogError(f"no app script on {site}")
    script = _get(get, urljoin(site, match.group(1)))
    found = []
    for m in POST.finditer(script):
        slug, day, month, year = m.group(1), *map(int, m.group(2, 3, 4))
        title = TITLE.search(m.group(0))
        found.append({"id": f"blog:{slug}", "url": urljoin(site, f"/blog/{slug}"),
                      "title": title.group(1) if title else slug,
                      "date": datetime(year, month, day, tzinfo=MNL)})
    if not found:
        raise BlogError(f"no blog posts found on {site}; has the site changed?")
    return found


def posts_in(site, start, end, get=None):
    """Posts dated within [start, end). A post only has a day, so it counts if
    that Manila day falls inside the week."""
    return sorted((p for p in posts(site, get) if start <= p["date"] < end), key=lambda p: p["date"])
