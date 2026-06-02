import json
import queue
import re
import sys
import threading

# Windows consoles default to cp1252; event text (RA ☆, IG emoji) crashes print().
# Force UTF-8 so logging never raises UnicodeEncodeError.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from flask import Flask, render_template, request, jsonify, Response, stream_with_context
from db import init_db, get_conn, add_discovered_account

app = Flask(__name__)


def get_events_filtered(query="", min_score=0.0, source="", date_from="", date_to="", limit=200):
    with get_conn() as conn:
        sql = "SELECT * FROM events WHERE relevance_score >= ?"
        params = [min_score]
        if query:
            q = f"%{query}%"
            sql += " AND (title LIKE ? OR description LIKE ? OR tags LIKE ? OR venue_name LIKE ?)"
            params += [q, q, q, q]
        if source:
            sql += " AND source = ?"
            params.append(source)
        if date_from:
            sql += " AND start_dt >= ?"
            params.append(date_from)
        if date_to:
            sql += " AND start_dt <= ?"
            params.append(date_to + "T23:59:59")
        sql += " ORDER BY start_dt ASC, relevance_score DESC LIMIT ?"
        params.append(limit)
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        for r in rows:
            if isinstance(r.get("tags"), str):
                try:
                    r["tags"] = json.loads(r["tags"])
                except Exception:
                    r["tags"] = []
        return rows


@app.route("/")
def index():
    init_db()
    return render_template("index.html")


@app.route("/api/events")
def api_events():
    events = get_events_filtered(
        query=request.args.get("q", ""),
        min_score=float(request.args.get("min_score", 0.0)),
        source=request.args.get("source", ""),
        date_from=request.args.get("date_from", ""),
        date_to=request.args.get("date_to", ""),
    )
    return jsonify(events)


@app.route("/api/sources")
def api_sources():
    with get_conn() as conn:
        rows = conn.execute("SELECT DISTINCT source FROM events ORDER BY source").fetchall()
    return jsonify([r[0] for r in rows])


@app.route("/api/scrape", methods=["POST"])
def api_scrape():
    q = queue.Queue()

    def do_scrape():
        from scheduler import run_scrape
        run_scrape(log_fn=q.put)
        q.put(None)

    threading.Thread(target=do_scrape, daemon=True).start()

    def stream():
        while True:
            msg = q.get()
            if msg is None:
                yield f"data: {json.dumps({'done': True})}\n\n"
                break
            yield f"data: {json.dumps({'msg': msg})}\n\n"

    return Response(
        stream_with_context(stream()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/api/accounts")
def api_accounts():
    from scraper.instagram_scraper import VIENNA_ACCOUNTS
    curated_set = set(VIENNA_ACCOUNTS)
    with get_conn() as conn:
        discovered = {r[0]: r[1] for r in conn.execute(
            "SELECT handle, source FROM discovered_accounts"
        ).fetchall()}
        states = {r[0]: r[1] for r in conn.execute(
            "SELECT account, last_scraped_at FROM scrape_state"
        ).fetchall()}
    all_handles = list(VIENNA_ACCOUNTS) + [h for h in discovered if h not in curated_set]
    result = []
    for handle in all_handles:
        if handle in curated_set:
            acc_type = "curated"
        elif discovered.get(handle) == "user":
            acc_type = "user"
        else:
            acc_type = "auto"
        result.append({
            "handle": handle,
            "type": acc_type,
            "last_scraped_at": states.get(handle),
        })
    return jsonify(result)


@app.route("/api/accounts", methods=["POST"])
def api_add_account():
    data = request.get_json(silent=True) or {}
    handle = (data.get("handle") or "").strip().lstrip("@").lower()
    if not handle or not re.match(r'^[\w.]{1,30}$', handle):
        return jsonify({"error": "invalid handle"}), 400
    add_discovered_account(handle, source="user")
    return jsonify({"ok": True, "handle": handle})


if __name__ == "__main__":
    app.run(debug=True, port=5000)
