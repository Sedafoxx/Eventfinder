import sqlite3
import json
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

CREATE TABLE IF NOT EXISTS scrape_state (
    account TEXT PRIMARY KEY,
    last_post_id TEXT,
    last_scraped_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS discovered_accounts (
    handle TEXT PRIMARY KEY,
    source TEXT,
    discovered_at TEXT DEFAULT CURRENT_TIMESTAMP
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
        conn.execute(
            """
            INSERT INTO events (
                source, source_id, title, description, start_dt,
                venue_name, venue_address, lat, lng, tags,
                relevance_score, image_url, url, raw_text
            ) VALUES (
                :source, :source_id, :title, :description, :start_dt,
                :venue_name, :venue_address, :lat, :lng, :tags,
                :relevance_score, :image_url, :url, :raw_text
            )
            ON CONFLICT(source_id) DO UPDATE SET
                title = excluded.title,
                start_dt = excluded.start_dt,
                venue_name = excluded.venue_name,
                venue_address = excluded.venue_address,
                image_url = excluded.image_url,
                url = excluded.url,
                relevance_score = excluded.relevance_score,
                lat = excluded.lat,
                lng = excluded.lng,
                tags = excluded.tags
            """,
            {
                "source": event.get("source"),
                "source_id": event.get("source_id"),
                "title": event.get("title"),
                "description": event.get("description"),
                "start_dt": event.get("start_dt"),
                "venue_name": event.get("venue_name"),
                "venue_address": event.get("venue_address"),
                "lat": event.get("lat"),
                "lng": event.get("lng"),
                "tags": event.get("tags", "[]"),
                "relevance_score": event.get("relevance_score", 0.5),
                "image_url": event.get("image_url"),
                "url": event.get("url"),
                "raw_text": event.get("raw_text"),
            },
        )


def get_account_state(account: str) -> tuple[str | None, float | None]:
    """Returns (last_post_id, hours_since_last_scrape). Both None if never scraped."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT last_post_id, (julianday('now') - julianday(last_scraped_at)) * 24 FROM scrape_state WHERE account = ?",
            (account,),
        ).fetchone()
        return (row[0], row[1]) if row else (None, None)


def set_account_state(account: str, last_post_id: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO scrape_state (account, last_post_id, last_scraped_at) VALUES (?, ?, CURRENT_TIMESTAMP)"
            " ON CONFLICT(account) DO UPDATE SET last_post_id = excluded.last_post_id, last_scraped_at = CURRENT_TIMESTAMP",
            (account, last_post_id),
        )


def add_discovered_account(handle: str, source: str = "mention"):
    with get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO discovered_accounts (handle, source) VALUES (?, ?)",
            (handle, source),
        )


def get_discovered_accounts() -> list:
    with get_conn() as conn:
        rows = conn.execute("SELECT handle FROM discovered_accounts").fetchall()
        return [r[0] for r in rows]


def get_events(query: str = "", min_score: float = 0.3, limit: int = 100) -> list:
    with get_conn() as conn:
        sql = "SELECT * FROM events WHERE relevance_score >= ?"
        params: list = [min_score]
        if query:
            sql += " AND (title LIKE ? OR description LIKE ? OR tags LIKE ? OR venue_name LIKE ?)"
            q = f"%{query}%"
            params += [q, q, q, q]
        sql += " ORDER BY start_dt ASC, relevance_score DESC LIMIT ?"
        params.append(limit)
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
