# Eventfinder — Session Handoff

Context for continuing work (esp. from a cloud / phone session that lacks prior chat memory).

## What this is
Personal event-discovery tool for Vienna. Scrapes sources → AI-parses + scores by the
owner's taste → stores in SQLite → Flask UI (list / map / accounts). See `PLAN.md` for the
full design. Stack: Python 3.13, Flask, SQLite, OpenAI `gpt-4o-mini` parser, Nominatim geocoding.

## Current state (2026-06-02)
- **RA.co scraper** (`scraper/ra_scraper.py`): working. ~166 events in local DB, 152 geocoded.
- **Instagram scraper** (`scraper/instagram_scraper.py`): BLOCKED. Uses `ig_cookies.json`
  (gitignored, local only). Session is expired/throttled (401 then 429). Re-auth needs a
  real browser login via `setup_ig_session.py` — cannot be done in a cloud sandbox.
- **AI parser** (`parser/ai_parser.py`): needs `OPENAI_API_KEY`.
- **UI** (`templates/index.html`): list + map (Leaflet) + accounts management. Complete.

## Fixed this session
1. **UTF-8 console** — Windows cp1252 console crashed `print()` on event text (☆, emoji,
   umlauts), silently dropping events. `app.py` + `scheduler.py` now reconfigure stdout/stderr
   to UTF-8 at startup.
2. **IG fail-fast** — all 35 accounts share one session, so a 401/403 (dead cookies) or a
   persistent 429 (throttled) now aborts the whole IG run with a clear message, instead of
   grinding ~35 × 60s. New exception hierarchy `IGBlocked` → `IGAuthError` / `IGRateLimited`.
   Also warns upfront if the `sessionid` cookie is missing.

## How to run
```bash
pip install -r requirements.txt
# secrets (local: .env; cloud: set as environment secrets):
#   OPENAI_API_KEY=...   (required for the AI parser)
#   IG_USERNAME / IG_PASSWORD  (only for the instagrapi path in scraper/instagram.py)
python scheduler.py      # one full scrape (RA + IG) → events.db
python app.py            # Flask UI at http://localhost:5000
```
RA scraping + geocoding need only internet (no auth) → work fine in a cloud sandbox.
IG scraping needs valid `ig_cookies.json` → effectively local-only.

## Suggested next steps
- Add more no-auth web sources to grow coverage beyond RA (e.g. falter.at via Playwright —
  see PLAN.md Phase 3; or Vienna city open-data events). This is the highest-value work while
  IG is blocked.
- De-duplicate events that appear in multiple sources (same title+date, different source).
- `start_dt` from IG is currently null (parser fills it); RA provides real datetimes.

## Not in git (local only, by design)
`.env`, `ig_cookies.json`, `ig_session.json`, `events.db`, `app_server.log`.
A cloud session starts with an empty DB — run `python scheduler.py` (with `OPENAI_API_KEY`
set) to populate from RA.
