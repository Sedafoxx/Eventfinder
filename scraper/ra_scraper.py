import json
import urllib.request
from datetime import datetime, timezone, timedelta
import hashlib

GRAPHQL_URL = "https://ra.co/graphql"
VIENNA_AREA_ID = 450

HEADERS = {
    "Content-Type": "application/json",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
    "Referer": "https://ra.co/events/at/vienna",
    "Origin": "https://ra.co",
    "ra-content-language": "en",
}

QUERY = """
query($from: DateTime!, $to: DateTime!, $page: Int!) {
  eventListings(
    filters: {
      areas: { eq: %d }
      listingDate: { gte: $from, lte: $to }
    }
    pageSize: 50
    page: $page
  ) {
    data {
      id listingDate
      event {
        id title date startTime
        content
        venue { name address }
        artists { name }
        images { filename }
        pick { blurb }
      }
    }
    totalResults
  }
}
""" % VIENNA_AREA_ID


def _gql(variables: dict) -> dict:
    payload = json.dumps({"query": QUERY, "variables": variables}).encode()
    req = urllib.request.Request(GRAPHQL_URL, data=payload, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read())


def scrape_ra(days_ahead: int = 30, max_events: int = 100):
    """Yields raw event dicts from RA.co Vienna via GraphQL."""
    now = datetime.now(timezone.utc)
    date_from = now.isoformat()
    date_to = (now + timedelta(days=days_ahead)).isoformat()

    page = 1
    count = 0

    while count < max_events:
        try:
            result = _gql({"from": date_from, "to": date_to, "page": page})
        except Exception as e:
            print(f"[ra] request error: {e}")
            break

        el = (result.get("data") or {}).get("eventListings") or {}
        items = el.get("data") or []
        total = el.get("totalResults") or 0

        if not items:
            break

        for item in items:
            if count >= max_events:
                break
            ev = item.get("event") or {}
            if not ev.get("title"):
                continue

            venue = ev.get("venue") or {}
            artists = [a["name"] for a in (ev.get("artists") or [])]
            blurb = (ev.get("pick") or {}).get("blurb") or ""
            content = (ev.get("content") or "")[:400]
            images = ev.get("images") or []
            img_url = f"https://ra.co{images[0]['filename']}" if images else None

            title = ev["title"]
            artist_str = ", ".join(artists[:6])
            raw = " | ".join(filter(None, [title, artist_str, blurb, content, venue.get("name", "")]))

            uid = hashlib.md5((str(ev.get("id", title)) + (ev.get("date") or "")).encode()).hexdigest()[:12]

            yield {
                "source": "ra",
                "source_id": f"ra_{uid}",
                "raw_text": raw[:1500],
                "title": title,
                "start_dt": ev.get("startTime") or ev.get("date") or item.get("listingDate"),
                "venue_name": venue.get("name"),
                "venue_address": venue.get("address"),
                "url": f"https://ra.co/events/{ev.get('id')}",
                "image_url": img_url,
                "lat": None,
                "lng": None,
            }
            count += 1

        if count >= total or len(items) < 50:
            break
        page += 1
