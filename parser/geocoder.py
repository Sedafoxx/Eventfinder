import requests
import time
from db import get_conn

UA = "Eventfinder/1.0 (buryakdimitri@gmail.com)"


def _nominatim(query: str) -> tuple:
    time.sleep(1.1)
    try:
        r = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": query, "format": "jsonv2", "countrycodes": "at", "limit": 1},
            headers={"User-Agent": UA},
            timeout=10,
        )
        if not r.ok or not r.json():
            return None, None
        data = r.json()[0]
        return float(data["lat"]), float(data["lon"])
    except Exception:
        return None, None


def geocode(address: str, venue_name: str = None) -> tuple:
    """Returns (lat, lng) or (None, None). Falls back to venue_name + Wien if address fails. Cached."""
    if not address:
        return None, None

    with get_conn() as conn:
        row = conn.execute("SELECT lat, lng FROM geocache WHERE address = ?", (address,)).fetchone()
        if row:
            return row["lat"], row["lng"]

    lat, lng = _nominatim(address)

    if not lat and venue_name:
        lat, lng = _nominatim(f"{venue_name}, Wien")

    if not lat:
        return None, None

    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO geocache (address, lat, lng) VALUES (?, ?, ?)",
            (address, lat, lng),
        )
    return lat, lng
