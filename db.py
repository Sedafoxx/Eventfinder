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
