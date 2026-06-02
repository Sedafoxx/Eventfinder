import os
import sys
from dotenv import load_dotenv
load_dotenv()

# Windows consoles default to cp1252; event text (RA ☆, IG emoji) crashes print().
# Force UTF-8 so logging never raises UnicodeEncodeError.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from db import init_db, upsert_event
from scraper.instagram_scraper import scrape_vienna_accounts
from scraper.ra_scraper import scrape_ra
from parser.ai_parser import parse_event
from parser.geocoder import geocode


def run_scrape(verbose: bool = True, skip_instagram: bool = False, log_fn=None):
    def log(msg):
        if verbose:
            print(msg)
        if log_fn:
            log_fn(msg)

    log("[scrape] starting")
    init_db()
    count = 0

    sources = [
        ("ra", scrape_ra(days_ahead=30, max_events=100)),
    ]
    if not skip_instagram:
        sources.append(("instagram", scrape_vienna_accounts()))

    for source_name, source in sources:
        log(f"[scrape] running {source_name}...")
        for raw in source:
            try:
                # Instagram scraper runs vision inline — skip re-parsing
                if raw.get("source") == "instagram" and raw.get("is_event"):
                    parsed = raw
                else:
                    parsed = parse_event(raw["raw_text"], existing=raw)

                if not parsed.get("is_event") or parsed.get("relevance_score", 0) < 0.25:
                    continue

                addr = parsed.get("venue_address") or raw.get("venue_address")
                vname = parsed.get("venue_name") or raw.get("venue_name")
                if not parsed.get("lat") and addr:
                    parsed["lat"], parsed["lng"] = geocode(addr, venue_name=vname)

                event = {**raw, **parsed}
                upsert_event(event)
                count += 1
                log(f"[{source_name}] saved: {event.get('title', '?')} ({event.get('relevance_score', 0):.2f})")
            except Exception as e:
                log(f"[{source_name}] error: {e}")
                continue

    log(f"[scrape] done — {count} events saved")
    return count


# APScheduler daily job
from apscheduler.schedulers.background import BackgroundScheduler


def start_scheduler():
    sched = BackgroundScheduler()
    sched.add_job(run_scrape, "cron", hour=7, minute=0)
    sched.start()
    return sched


if __name__ == "__main__":
    run_scrape()
