import os
import json
from dotenv import load_dotenv
from scraper.instagram import login, get_client

load_dotenv()

EVENT_KEYWORDS = [
    # English
    "event", "party", "concert", "gig", "festival", "show", "performance",
    "tonight", "this week", "tomorrow", "doors open", "tickets", "free entry",
    "live", "dj set", "dj ", "club night", "opening", "vernissage", "exhibition",
    # German
    "veranstaltung", "ausstellung", "eröffnung", "eintritt", "tickets",
    "heute abend", "diese woche", "morgen", "einlass", "programm",
    "konzert", "auftritt", "tanzfläche", "nachtclub",
]


def looks_like_event(caption: str) -> bool:
    if not caption:
        return False
    cap_lower = caption.lower()
    return any(kw in cap_lower for kw in EVENT_KEYWORDS)


def scrape_following_posts(posts_per_account: int = 15, max_accounts: int = 0):
    """
    Yields raw post dicts from followed accounts that look like events.
    max_accounts=0 means all followed accounts.
    """
    cl = get_client()
    my_id = str(cl.user_id)
    print(f"[ig] fetching following list for user_id={my_id}")

    following = cl.user_following(my_id, amount=max_accounts)
    print(f"[ig] {len(following)} accounts followed")

    for user_id, user in following.items():
        username = getattr(user, "username", str(user_id))
        try:
            medias = cl.user_medias(str(user_id), amount=posts_per_account)
            for m in medias:
                caption = m.caption or ""
                if not looks_like_event(caption):
                    continue

                loc = m.location
                yield {
                    "source": "instagram",
                    "source_id": f"ig_{m.pk}",
                    "raw_text": caption,
                    "description": caption,
                    "image_url": str(m.thumbnail_url or ""),
                    "url": f"https://www.instagram.com/p/{m.code}/",
                    "title": None,
                    "start_dt": None,
                    "venue_name": loc.name if loc else None,
                    "venue_address": None,
                    "ig_taken_at": m.taken_at.isoformat() if m.taken_at else None,
                    "ig_lat": float(loc.lat) if loc and loc.lat else None,
                    "ig_lng": float(loc.lng) if loc and loc.lng else None,
                }
        except Exception as e:
            print(f"[ig] skip @{username}: {e}")
            continue


if __name__ == "__main__":
    username = os.environ.get("IG_USERNAME")
    password = os.environ.get("IG_PASSWORD")

    if not username or not password:
        print("Set IG_USERNAME and IG_PASSWORD in .env")
        exit(1)

    print(f"[ig] logging in as {username}...")
    result = login(username, password)

    if not result["success"]:
        if result.get("challenge"):
            print(result["msg"])
            input("Press Enter after approving in the Instagram app...")
            from scraper.instagram import login_retry
            result = login_retry()
        if not result["success"]:
            print(f"Login failed: {result.get('error')}")
            exit(1)

    print("[ig] logged in. scraping followed accounts (first 5 accounts, 5 posts each for test)...")
    count = 0
    for post in scrape_following_posts(posts_per_account=5, max_accounts=5):
        print(f"\n--- @{post['url'].split('/p/')[0].split('/')[-1]} ---")
        print(f"  url:     {post['url']}")
        print(f"  taken:   {post['ig_taken_at']}")
        print(f"  venue:   {post['venue_name']}")
        print(f"  lat/lng: {post['ig_lat']}, {post['ig_lng']}")
        print(f"  caption: {post['raw_text'][:120]}...")
        count += 1

    print(f"\n[ig] found {count} event-like posts")
