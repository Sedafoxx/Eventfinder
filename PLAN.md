# Eventfinder Vienna — Implementation Plan

Personal event discovery tool for Vienna. Scrapes Instagram (followed accounts) + web sources, AI-classifies by taste, shows list then map.

---

## Phase 0: Documentation Discovery (COMPLETE)

### Confirmed APIs & Patterns

**instagrapi (v2.1.2 — installed)**
- Login + session: copy `InstagramCommentFinder/instagram.py` verbatim
- Get following: `client.user_following(user_id, amount=0)` → `Dict[str, UserShort]`
- Get posts: `client.user_medias(user_id, amount=20)` → `List[Media]`
- Post fields: `Media.caption`, `Media.taken_at` (datetime), `Media.location.lat/lng`, `Media.location.name`
- Rate limit: set `client.delay_range = [1, 3]`; built-in retry on 429
- Session: `client.dump_settings("session.json")` / `client.load_settings("session.json")`

**Nominatim Geocoding**
- Endpoint: `GET https://nominatim.openstreetmap.org/search?q=<addr>&format=jsonv2&countrycodes=at&limit=1`
- Auth: none, but `User-Agent: Eventfinder/1.0 (buryakdimitri@gmail.com)` REQUIRED
- Rate limit: 1 req/sec hard limit — must cache every result
- Returns: `lat`, `lon` as strings in response JSON

**Web Sources — confirmed viable:**
- `falter.at/veranstaltungen` — JS-rendered (Alpine.js + Livewire) → needs Playwright
- wien.info, RA.co, Eventbrite: 404 / Cloudflare blocked / no public search API
- Fallback: add more sources iteratively in Phase 3

**Claude API**
- Use `anthropic` SDK, model `claude-haiku-4-5-20251001` for classification (cheap, fast)
- Prompt: extract structured event data from unstructured caption text
- Use prompt caching (`cache_control`) for system prompt

**Flask patterns**: copy SSE + login structure from `InstagramCommentFinder/app.py`

### Anti-Patterns (DO NOT)
- Do not use `requests` + BeautifulSoup alone for falter.at — returns empty shell
- Do not scrape hashtags — rate-limit risk; stick to followed accounts only
- Do not geocode same address twice — always check geocache table first
- Do not use `client.get_timeline_feed()` — returns personal feed noise, not account posts

---

## Phase 1: Scaffold + Database

**Goal:** Repo structure, dependencies, SQLite schema ready.

### Tasks

1. Clone repo if not already: `git clone https://github.com/Sedafoxx/Eventfinder.git`

2. Create directory structure:
```
Eventfinder/
├── scraper/
│   ├── __init__.py
│   ├── instagram.py       # instagrapi client (copy + adapt from InstagramCommentFinder)
│   ├── instagram_scraper.py
│   └── falter_scraper.py
├── parser/
│   ├── __init__.py
│   ├── ai_parser.py       # Claude API event extraction
│   └── geocoder.py        # Nominatim + cache
├── templates/
│   └── index.html
├── static/
│   └── app.js
├── db.py
├── app.py
├── scheduler.py
├── .env.example
├── requirements.txt
└── PLAN.md
```

3. Write `requirements.txt`:
```
flask==3.1.0
instagrapi==2.1.2
anthropic
playwright
requests
beautifulsoup4
apscheduler
python-dotenv
```

4. Write `.env.example`:
```
IG_USERNAME=your_instagram_username
IG_PASSWORD=your_instagram_password
ANTHROPIC_API_KEY=your_key_here
```

5. Write `db.py` — SQLite schema + helpers:

```python
import sqlite3, json
from contextlib import contextmanager

DB_PATH = "events.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    source_id TEXT UNIQUE,
    title TEXT,
    description TEXT,
    start_dt TEXT,
    venue_name TEXT,
    venue_address TEXT,
    lat REAL,
    lng REAL,
    tags TEXT DEFAULT '[]',
    relevance_score REAL DEFAULT 0.5,
    image_url TEXT,
    url TEXT,
    raw_text TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS geocache (
    address TEXT PRIMARY KEY,
    lat REAL,
    lng REAL
);
"""

@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()

def init_db():
    with get_conn() as conn:
        conn.executescript(SCHEMA)

def upsert_event(event: dict):
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO events (source, source_id, title, description, start_dt,
                venue_name, venue_address, lat, lng, tags, relevance_score, image_url, url, raw_text)
            VALUES (:source, :source_id, :title, :description, :start_dt,
                :venue_name, :venue_address, :lat, :lng, :tags, :relevance_score, :image_url, :url, :raw_text)
            ON CONFLICT(source_id) DO UPDATE SET
                relevance_score = excluded.relevance_score,
                lat = excluded.lat,
                lng = excluded.lng
        """, event)

def get_events(query: str = "", min_score: float = 0.3, limit: int = 100) -> list:
    with get_conn() as conn:
        sql = """SELECT * FROM events WHERE relevance_score >= ?"""
        params = [min_score]
        if query:
            sql += " AND (title LIKE ? OR description LIKE ? OR tags LIKE ?)"
            q = f"%{query}%"
            params += [q, q, q]
        sql += " ORDER BY start_dt ASC LIMIT ?"
        params.append(limit)
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
```

### Verification
- `python -c "import db; db.init_db(); print('ok')"` — no error
- `ls events.db` — file created
- `.tables` in sqlite3 shell shows `events` and `geocache`

---

## Phase 2: Instagram Scraper

**Goal:** Login → get followed accounts → scrape recent posts → yield raw post dicts.

### Tasks

1. Write `scraper/instagram.py` — copy session management from `InstagramCommentFinder/instagram.py`, change `SESSION_FILE = "ig_session.json"`, keep all exception handling identical.

2. Write `scraper/instagram_scraper.py`:

```python
from scraper.instagram import get_client
import json

EVENT_KEYWORDS = [
    "event", "party", "concert", "gig", "vernissage", "opening", "festival",
    "tonight", "this week", "tomorrow", "doors open", "eintritt", "tickets",
    "veranstaltung", "ausstellung", "club", "dj set", "live", "vienna", "wien"
]

def looks_like_event(caption: str) -> bool:
    if not caption:
        return False
    cap_lower = caption.lower()
    return any(kw in cap_lower for kw in EVENT_KEYWORDS)

def scrape_following_posts(posts_per_account: int = 10, max_accounts: int = 150):
    """
    Yields raw post dicts from all followed accounts.
    Filters to posts that look like events before yielding.
    """
    cl = get_client()
    my_id = cl.user_id
    following = cl.user_following(my_id, amount=0)  # Dict[str, UserShort]

    for user_id, user in following.items():
        try:
            medias = cl.user_medias(user_id, amount=posts_per_account)
            for m in medias:
                caption = m.caption or ""
                if not looks_like_event(caption):
                    continue
                loc = m.location
                yield {
                    "source": "instagram",
                    "source_id": f"ig_{m.pk}",
                    "raw_text": caption,
                    "image_url": str(m.thumbnail_url or ""),
                    "url": f"https://www.instagram.com/p/{m.code}/",
                    "ig_taken_at": m.taken_at.isoformat() if m.taken_at else None,
                    "ig_location_name": loc.name if loc else None,
                    "ig_lat": loc.lat if loc else None,
                    "ig_lng": loc.lng if loc else None,
                }
        except Exception as e:
            print(f"[ig] skip {user_id}: {e}")
            continue
```

### Verification
- Run `python -c "from scraper.instagram_scraper import scrape_following_posts; posts = list(scrape_following_posts(posts_per_account=3, max_accounts=5)); print(len(posts), 'posts')"` after logging in
- Should print count > 0

### Anti-Pattern Guards
- Do NOT call `cl.hashtag_medias_recent()` — hashtag scraping = rate-limit risk
- Do NOT call `cl.get_timeline_feed()` for event discovery

---

## Phase 3: Web Scraper — falter.at

**Goal:** Scrape falter.at/veranstaltungen using Playwright (required — JS-rendered).

### Setup
```bash
pip install playwright
playwright install chromium
```

### Tasks

Write `scraper/falter_scraper.py`:

```python
from playwright.sync_api import sync_playwright
import re

URL = "https://www.falter.at/veranstaltungen"

def scrape_falter(max_events: int = 50):
    """
    Yields raw event dicts from falter.at.
    Uses Playwright because site is Alpine.js + Livewire (JS-rendered).
    """
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_extra_http_headers({"User-Agent": "Mozilla/5.0 (compatible; Eventfinder/1.0)"})
        page.goto(URL, wait_until="networkidle", timeout=30000)

        # Wait for event cards to render
        page.wait_for_selector("[class*='event'], [class*='veranstaltung'], article", timeout=10000)

        # Inspect actual DOM — selectors confirmed at runtime
        events = page.evaluate("""() => {
            const cards = document.querySelectorAll('article, [class*="event-item"], [class*="EventCard"]');
            return Array.from(cards).map(c => ({
                title: c.querySelector('h2,h3,[class*="title"]')?.innerText?.trim(),
                date: c.querySelector('[class*="date"],[class*="zeit"],[datetime]')?.innerText?.trim(),
                venue: c.querySelector('[class*="venue"],[class*="location"],[class*="ort"]')?.innerText?.trim(),
                description: c.querySelector('p,[class*="desc"],[class*="text"]')?.innerText?.trim(),
                url: c.querySelector('a')?.href,
            }));
        }""")

        browser.close()

    for i, e in enumerate(events[:max_events]):
        if not e.get("title"):
            continue
        yield {
            "source": "falter",
            "source_id": f"falter_{hash(e.get('title','') + e.get('date',''))}",
            "raw_text": f"{e.get('title','')} {e.get('description','')}",
            "title": e.get("title"),
            "start_dt": e.get("date"),
            "venue_name": e.get("venue"),
            "url": e.get("url"),
            "image_url": None,
            "ig_lat": None,
            "ig_lng": None,
            "ig_location_name": None,
            "ig_taken_at": None,
        }
```

**Note:** Run once headful (`headless=False`) first to inspect actual CSS selectors. Update `page.evaluate` selectors to match live DOM. Log how many cards are found; adjust selectors if 0.

### Verification
- `python -c "from scraper.falter_scraper import scrape_falter; r = list(scrape_falter(5)); print(r[0])"` — prints event dict with title

---

## Phase 4: AI Parser + Geocoder

**Goal:** Claude API extracts structured event data from raw text. Nominatim turns addresses to lat/lng (cached).

### Tasks

1. Write `parser/ai_parser.py`:

```python
import anthropic, json, os

client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

SYSTEM_PROMPT = """You extract event information from text and score relevance.

User profile: artsy 25-year-old in Vienna. Likes: club nights, techno, DJ sets, student parties, art exhibitions, vernissages, pop-ups, live music, culture events. Dislikes: ancient history, classical museum tours, sports events, corporate events.

Respond ONLY with valid JSON, no other text:
{
  "title": "event name or null",
  "start_dt": "ISO datetime or null",
  "venue_name": "venue name or null",
  "venue_address": "full street address in Vienna or null",
  "tags": ["array", "of", "tags"],
  "relevance_score": 0.0-1.0,
  "is_event": true/false
}

relevance_score: 0.9+ for techno/club/DJ/student party/vernissage. 0.5-0.8 for live music/culture. Below 0.3 for sports/corporate/history."""

def parse_event(raw_text: str, existing: dict = None) -> dict:
    """Parse raw event text into structured dict using Claude Haiku."""
    existing = existing or {}

    # Use prompt caching for system prompt
    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=512,
        system=[{
            "type": "text",
            "text": SYSTEM_PROMPT,
            "cache_control": {"type": "ephemeral"}
        }],
        messages=[{"role": "user", "content": raw_text[:2000]}]
    )

    try:
        parsed = json.loads(response.content[0].text)
    except Exception:
        parsed = {"is_event": False, "relevance_score": 0.0}

    # Merge: AI fills gaps, existing values (ig_lat, ig_location_name) take priority
    result = {
        "title": existing.get("title") or parsed.get("title"),
        "start_dt": existing.get("start_dt") or existing.get("ig_taken_at") or parsed.get("start_dt"),
        "venue_name": existing.get("ig_location_name") or existing.get("venue_name") or parsed.get("venue_name"),
        "venue_address": parsed.get("venue_address"),
        "tags": json.dumps(parsed.get("tags", [])),
        "relevance_score": parsed.get("relevance_score", 0.0),
        "is_event": parsed.get("is_event", False),
        "lat": existing.get("ig_lat"),
        "lng": existing.get("ig_lng"),
    }
    return result
```

2. Write `parser/geocoder.py`:

```python
import requests, sqlite3, time
from db import get_conn

UA = "Eventfinder/1.0 (buryakdimitri@gmail.com)"

def geocode(address: str) -> tuple[float, float] | tuple[None, None]:
    """Returns (lat, lng) or (None, None). Caches in geocache table."""
    if not address:
        return None, None

    with get_conn() as conn:
        row = conn.execute("SELECT lat, lng FROM geocache WHERE address = ?", (address,)).fetchone()
        if row:
            return row["lat"], row["lng"]

    time.sleep(1.1)  # Nominatim: 1 req/sec hard limit
    r = requests.get(
        "https://nominatim.openstreetmap.org/search",
        params={"q": address, "format": "jsonv2", "countrycodes": "at", "limit": 1},
        headers={"User-Agent": UA},
        timeout=10
    )
    if not r.ok or not r.json():
        return None, None

    data = r.json()[0]
    lat, lng = float(data["lat"]), float(data["lon"])

    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO geocache (address, lat, lng) VALUES (?, ?, ?)",
            (address, lat, lng)
        )
    return lat, lng
```

### Verification
- `python -c "from parser.ai_parser import parse_event; r = parse_event('Techno night at Grelle Forelle, Vienna, Saturday 23:00, tickets 15 EUR'); print(r)"` — should return `relevance_score > 0.8`
- `python -c "from parser.geocoder import geocode; print(geocode('Praterstraße 26, Wien'))"` — returns (48.xx, 16.xx)

---

## Phase 5: Scrape Runner + Scheduler

**Goal:** Single command runs all scrapers → AI parse → geocode → save to DB. Daily auto-run.

### Tasks

1. Write `scheduler.py`:

```python
import os
from dotenv import load_dotenv
load_dotenv()

from db import init_db, upsert_event
from scraper.instagram_scraper import scrape_following_posts
from scraper.falter_scraper import scrape_falter
from parser.ai_parser import parse_event
from parser.geocoder import geocode

def run_scrape():
    print("[scrape] starting")
    init_db()
    count = 0

    sources = [
        scrape_following_posts(posts_per_account=15, max_accounts=150),
        scrape_falter(max_events=100),
    ]

    for source in sources:
        for raw in source:
            parsed = parse_event(raw["raw_text"], existing=raw)
            if not parsed["is_event"] or parsed["relevance_score"] < 0.25:
                continue

            # Geocode if no lat/lng from Instagram
            if not parsed["lat"] and parsed["venue_address"]:
                parsed["lat"], parsed["lng"] = geocode(parsed["venue_address"])

            event = {**raw, **parsed}
            upsert_event(event)
            count += 1
            print(f"[scrape] saved: {event.get('title','?')} ({event.get('relevance_score',0):.2f})")

    print(f"[scrape] done — {count} events saved")

if __name__ == "__main__":
    run_scrape()


# APScheduler daily job (call from app.py on startup)
from apscheduler.schedulers.background import BackgroundScheduler

def start_scheduler():
    sched = BackgroundScheduler()
    sched.add_job(run_scrape, "cron", hour=7, minute=0)  # 7am daily
    sched.start()
    return sched
```

### Verification
- `python scheduler.py` — runs full pipeline, prints events, no crash
- `sqlite3 events.db "SELECT title, relevance_score FROM events LIMIT 10"` — shows rows

---

## Phase 6: Flask App + Phase A UI (Event List)

**Goal:** Web UI — searchable event list, manual scrape trigger, relevance filter.

### Tasks

1. Write `app.py` (extend InstagramCommentFinder pattern):

```python
import os, json
from flask import Flask, render_template, request, jsonify, Response, stream_with_context
from dotenv import load_dotenv
load_dotenv()

from db import init_db, get_events
from scraper.instagram import login, login_retry
from scheduler import run_scrape, start_scheduler

app = Flask(__name__)
app.secret_key = os.urandom(24)

init_db()
_scheduler = start_scheduler()

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/events")
def events():
    q = request.args.get("q", "")
    min_score = float(request.args.get("min_score", 0.3))
    return jsonify(get_events(query=q, min_score=min_score))

@app.route("/api/login", methods=["POST"])
def do_login():
    data = request.json
    result = login(data["username"], data["password"])
    return jsonify(result)

@app.route("/api/login/retry", methods=["POST"])
def do_login_retry():
    return jsonify(login_retry())

@app.route("/api/scrape", methods=["POST"])
def trigger_scrape():
    def generate():
        import sys
        # Capture print output as SSE events
        for line in _run_scrape_stream():
            yield f"data: {json.dumps({'msg': line})}\n\n"
        yield f"data: {json.dumps({'done': True})}\n\n"
    return Response(stream_with_context(generate()),
                    mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

def _run_scrape_stream():
    from db import init_db, upsert_event
    from scraper.instagram_scraper import scrape_following_posts
    from scraper.falter_scraper import scrape_falter
    from parser.ai_parser import parse_event
    from parser.geocoder import geocode
    init_db()
    for raw in [*scrape_following_posts(posts_per_account=15), *scrape_falter(100)]:
        parsed = parse_event(raw["raw_text"], existing=raw)
        if not parsed["is_event"] or parsed["relevance_score"] < 0.25:
            continue
        if not parsed["lat"] and parsed["venue_address"]:
            parsed["lat"], parsed["lng"] = geocode(parsed["venue_address"])
        upsert_event({**raw, **parsed})
        yield f"Saved: {parsed.get('title','?')} ({parsed.get('relevance_score',0):.2f})"

if __name__ == "__main__":
    app.run(debug=True, port=5050, threaded=True)
```

2. Write `templates/index.html` — Phase A list view:
   - Search bar (debounced fetch to `/api/events?q=`)
   - Relevance slider (min_score filter)
   - Event cards: title, date, venue, tags (colored chips), relevance score bar
   - "Scrape now" button → SSE progress log
   - Login form (hidden by default, shown if scrape returns 401)
   - Clean dark theme (similar aesthetic to InstagramCommentFinder)

### Verification
- `python app.py` starts on port 5050
- Navigate to `http://localhost:5050` — events list loads
- Search filters results in real time
- "Scrape now" streams progress

---

## Phase 7: Map View (Phase B)

**Goal:** Toggle between list and map. Pins on Vienna map, clustered by area.

### Tasks

1. Add Leaflet.js to `templates/index.html` (CDN, no npm needed):

```html
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="https://unpkg.com/leaflet.markercluster@1.5.3/dist/leaflet.markercluster.js"></script>
```

2. Add toggle button: `[List] [Map]` — switches display between `#event-list` and `#map-container`

3. Map init (in `static/app.js`):

```javascript
let map = null;
let markers = null;

function initMap() {
    if (map) return;
    map = L.map('map-container').setView([48.2082, 16.3738], 13); // Vienna center
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        attribution: '© OpenStreetMap contributors'
    }).addTo(map);
    markers = L.markerClusterGroup();
    map.addLayer(markers);
}

function renderMapPins(events) {
    initMap();
    markers.clearLayers();
    events.forEach(e => {
        if (!e.lat || !e.lng) return;
        const popup = `<b>${e.title || 'Event'}</b><br>${e.start_dt || ''}<br>${e.venue_name || ''}`;
        L.marker([e.lat, e.lng])
          .bindPopup(popup)
          .addTo(markers);
    });
}
```

4. `#map-container` div: `width: 100%; height: calc(100vh - 120px)`

### Verification
- Click Map toggle — Leaflet map renders centered on Vienna
- Events with lat/lng show as clustered pins
- Click pin → popup with title + date + venue
- Events without geocoded location are silently skipped (not shown on map, still in list)

---

## Final Verification Checklist

- [ ] `python -m pytest` (if tests added) or manual smoke test each phase
- [ ] `python scheduler.py` runs end-to-end without crash
- [ ] `python app.py` serves list + map at localhost:5050
- [ ] Instagram scrape yields ≥1 event
- [ ] falter.at scrape yields ≥1 event (check selector with `headless=False` if 0)
- [ ] AI parser returns `is_event=True` with `relevance_score > 0.7` for obvious techno event text
- [ ] Geocoder returns valid Vienna coords; second call returns cached (no HTTP request)
- [ ] Map shows pins; list shows cards; search filters both
- [ ] No `ANTHROPIC_API_KEY` or `IG_PASSWORD` hardcoded in any file
