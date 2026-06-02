import os
import json
from openai import OpenAI

_client = None


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    return _client


SYSTEM_PROMPT = """You extract event information from text and score relevance for a specific user.

User profile: 25-year-old heterosexual male living in Vienna. Likes: club nights, techno, DJ sets, student parties, art exhibitions, vernissages, pop-ups, live music, cultural events, underground scenes, social mixers, dating events, singles nights, speed dating, activities where he can meet new people (especially women). Dislikes: ancient history, classical museum tours, sports events, corporate events, trade fairs.

Respond ONLY with valid JSON, no other text:
{
  "title": "event name or null",
  "start_dt": "ISO datetime string or null",
  "venue_name": "venue name or null",
  "venue_address": "full street address in Vienna or null",
  "tags": ["array", "of", "short", "tags"],
  "relevance_score": 0.0,
  "is_event": true
}

relevance_score guidelines:
- 0.9-1.0: techno/club/DJ night, student party, vernissage, underground event, dating event, singles mixer, speed dating, social meetup for young people
- 0.7-0.8: live music, art exhibition, cultural pop-up, social activity, city explorer meetup
- 0.4-0.6: general culture, music festival, art fair
- 0.1-0.3: sports, corporate, classical museum tour, ancient history
- 0.0: not an event at all

is_event: false if the text is clearly not promoting an event (e.g. personal post, product ad, meme)."""


def parse_event(raw_text: str, existing: dict = None) -> dict:
    """Parse raw event text into structured dict using gpt-4o-mini."""
    existing = existing or {}

    try:
        response = _get_client().chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": raw_text[:2000]},
            ],
            max_tokens=600,
            temperature=0,
            response_format={"type": "json_object"},
        )
        parsed = json.loads(response.choices[0].message.content)
    except Exception as e:
        print(f"[ai] parse error: {e}")
        parsed = {"is_event": False, "relevance_score": 0.0}

    return {
        "title": existing.get("title") or parsed.get("title"),
        "start_dt": existing.get("start_dt") or parsed.get("start_dt"),
        "venue_name": existing.get("venue_name") or parsed.get("venue_name"),
        "venue_address": existing.get("venue_address") or parsed.get("venue_address"),
        "tags": json.dumps(parsed.get("tags", [])),
        "relevance_score": float(parsed.get("relevance_score", 0.0)),
        "is_event": bool(parsed.get("is_event", False)),
        "lat": existing.get("lat"),
        "lng": existing.get("lng"),
    }
