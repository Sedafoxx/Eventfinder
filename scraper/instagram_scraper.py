import re
import json
import time
import random
import hashlib
from pathlib import Path
import requests
from db import get_account_state, set_account_state, add_discovered_account, get_discovered_accounts

COOKIES_FILE = Path(__file__).parent.parent / "ig_cookies.json"

VIENNA_ACCOUNTS = [
    # Clubs / electronic
    "grelle_forelle",
    "pratersauna",
    "arenawien",
    "celeste_wien",
    "zuckerwatt",
    "clubmeatmarket",
    # Promoters / collectives
    "paradiesgartenfestival",
    "pauna_vie",
    "derrradio",
    "hyperaktivist",
    "visionekstase",
    "yn_collective",
    # Culture / arts
    "kunsthallewien",
    "brunnenpassage",
    "volkstheaterwien",
    "mumok_vienna",
    # TU Wien Fachschaften + HTU
    "fet_tuwien",
    "chemistry_tuw",
    "fsgeod",
    "fachschaft_architektur",
    "f.s.c.h",
    "fs.bauum",
    "fsinf_at",
    "fsmb_vt",
    "fstm_tuwien",
    "fstph",
    "fswinf",
    "htuwien",
    # Social / dating / city guide
    "date.my.mate.vie",
    "befriendvienna",
    "goodnight.at_wien",
    "1000thingsinvienna",
    # Other student orgs
    "oehwu",
]

CURATOR_ACCOUNTS = {"1000thingsinvienna", "goodnight.at_wien"}

_MENTION_RE = re.compile(r"@([\w.]+)")

_EVENT_KEYWORDS = [
    "event", "party", "concert", "gig", "vernissage", "opening", "festival",
    "tonight", "this week", "tomorrow", "doors open", "tickets", "lineup",
    "stage", "floor", "supports", "dj set", "live",
    "eintritt", "einlass", "veranstaltung", "veranstaltet", "ausstellung",
    "spritzerstand", "punschstand", "glühweinstand", "weinstand", "bierstand",
    "abend", "club",
    "montag", "dienstag", "mittwoch", "donnerstag", "freitag", "samstag", "sonntag",
    "singles", "speed dating", "mixer", "wingman", "date night", "kennenlernen",
    "neue leute", "freunde", "befriend",
]

_TIME_PATTERN = re.compile(
    r"\b\d{1,2}:\d{2}\b|\b\d{1,2}\s*uhr\b|\bab\s+\d{1,2}\b|\b\d{1,2}h\b",
    re.IGNORECASE,
)

_session = None


class IGBlocked(Exception):
    """Instagram refused the request in a way that won't differ per-account —
    abort the whole run rather than grind through every account."""


class IGAuthError(IGBlocked):
    """Session rejected (401/403) — cookies expired/invalid."""


class IGRateLimited(IGBlocked):
    """Throttled (429) — back off and retry the run later."""


def _get_session() -> requests.Session:
    global _session
    if _session:
        return _session

    _session = requests.Session()
    _session.headers.update({
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "X-IG-App-ID": "936619743392459",
        "X-Requested-With": "XMLHttpRequest",
        "Referer": "https://www.instagram.com/",
        "Accept": "*/*",
        "Accept-Language": "de-AT,de;q=0.9,en;q=0.8",
    })

    if not COOKIES_FILE.exists():
        print("[ig] WARNING: ig_cookies.json not found — run setup_ig_session.py first")
        return _session

    cookies_list = json.loads(COOKIES_FILE.read_text())
    for c in cookies_list:
        _session.cookies.set(c["name"], c["value"], domain=c.get("domain", ".instagram.com"))

    csrf = _session.cookies.get("csrftoken", "")
    if csrf:
        _session.headers["X-CSRFToken"] = csrf

    if not _session.cookies.get("sessionid"):
        print("[ig] WARNING: no sessionid cookie — session likely expired. "
              "Run setup_ig_session.py to log in again.")

    print(f"[ig] loaded {len(cookies_list)} cookies from {COOKIES_FILE.name}")
    return _session


def _get_posts(username: str, max_posts: int = 12) -> list:
    s = _get_session()
    url = f"https://www.instagram.com/api/v1/users/web_profile_info/?username={username}"
    try:
        r = s.get(url, timeout=15)
        if r.status_code == 429:
            print(f"[ig] @{username}: rate limited — waiting 60s")
            time.sleep(60)
            r = s.get(url, timeout=15)
            # Still throttled after a backoff: IG is rate-limiting this IP/session.
            # Every remaining account will 429 too — abort instead of 35×60s.
            if r.status_code == 429:
                raise IGRateLimited(f"HTTP 429 (still throttled after 60s)")
        # 401/403 = session rejected. All accounts share one session, so this is
        # never per-account — fail fast instead of retrying 35 dead requests.
        if r.status_code in (401, 403):
            raise IGAuthError(f"HTTP {r.status_code}")
        if r.status_code != 200:
            print(f"[ig] @{username}: HTTP {r.status_code}")
            return []
        user = r.json().get("data", {}).get("user", {})
        if not user:
            return []
        return user.get("edge_owner_to_timeline_media", {}).get("edges", [])[:max_posts]
    except IGBlocked:
        raise
    except Exception as e:
        print(f"[ig] @{username}: {e}")
        return []


def _looks_like_event(caption: str) -> bool:
    if not caption:
        return False
    cap_lower = caption.lower()
    if any(kw in cap_lower for kw in _EVENT_KEYWORDS):
        return True
    return bool(_TIME_PATTERN.search(caption))


def _mine_mentions(handle: str, edges: list):
    known = set(h.lower() for h in VIENNA_ACCOUNTS) | set(get_discovered_accounts())
    found = []
    for edge in edges:
        node = edge.get("node", {})
        caps = node.get("edge_media_to_caption", {}).get("edges", [])
        caption = caps[0]["node"]["text"] if caps else ""
        for m in _MENTION_RE.findall(caption):
            m = m.lower()
            if m not in known and len(m) > 3:
                found.append(m)
                known.add(m)
    for h in set(found):
        add_discovered_account(h, source=handle)
        print(f"[ig] discovered @{h} via @{handle}")
    return found


def scrape_vienna_accounts(max_posts_per_account: int = 12, min_hours_between_scrape: float = 6.0):
    """Yields raw event dicts from curated Vienna accounts + auto-discovered accounts."""
    extra = [a for a in get_discovered_accounts() if a not in VIENNA_ACCOUNTS]
    all_accounts = list(VIENNA_ACCOUNTS) + extra

    for handle in all_accounts:
        last_post_id, hours_ago = get_account_state(handle)
        is_new_account = last_post_id is None

        if hours_ago is not None and hours_ago < min_hours_between_scrape:
            print(f"[ig] @{handle}: skipped (scraped {hours_ago:.1f}h ago)")
            continue

        try:
            edges = _get_posts(handle, max_posts_per_account)
        except IGAuthError as e:
            print(f"[ig] session rejected ({e}) — cookies expired. "
                  "Run setup_ig_session.py to log in again, then re-scrape.")
            return
        except IGRateLimited as e:
            print(f"[ig] {e} — Instagram is throttling. Aborting IG scrape; try again later.")
            return
        if not edges:
            continue

        if handle in CURATOR_ACCOUNTS:
            _mine_mentions(handle, edges)

        newest_id = None
        new_count = 0

        for edge in edges:
            node = edge.get("node", {})
            post_id = node.get("id", "")

            if last_post_id and post_id and post_id <= last_post_id:
                break

            if newest_id is None:
                newest_id = post_id

            caps = node.get("edge_media_to_caption", {}).get("edges", [])
            caption = caps[0]["node"]["text"] if caps else ""

            if not _looks_like_event(caption):
                continue

            shortcode = node.get("shortcode", "")
            uid = hashlib.md5(shortcode.encode()).hexdigest()[:12]
            img = node.get("display_url") or node.get("thumbnail_src") or ""

            new_count += 1
            yield {
                "source": "instagram",
                "source_id": f"ig_{uid}",
                "raw_text": caption[:1000],
                "title": None,
                "start_dt": None,
                "venue_name": None,
                "venue_address": None,
                "url": f"https://www.instagram.com/p/{shortcode}/",
                "image_url": img,
                "lat": None,
                "lng": None,
            }

        if newest_id:
            set_account_state(handle, newest_id)
        print(f"[ig] @{handle}: {'new account' if is_new_account else f'{new_count} new posts'}")

        time.sleep(random.uniform(2.0, 4.0))
