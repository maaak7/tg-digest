"""Collects overnight posts from Telegram channels, groups them into events with Claude,
and generates docs/index.html + docs/digest.json.

Environment variables:
  TG_API_ID, TG_API_HASH, TG_SESSION  - from my.telegram.org and login.py
  ANTHROPIC_API_KEY                   - Claude API key
  WINDOW_HOURS (optional, 10)         - how many hours back to take posts from
  TOP_N (optional, 7)                 - how many events go into the "Головне" block
  CLAUDE_MODEL (optional)             - model used for the summary

Run with sample data, without Telegram/Claude:  python digest.py --demo
"""
import asyncio
import html
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
OUT = ROOT / "docs"
TZ = ZoneInfo("Europe/Kyiv")
MAX_POSTS = 400
MAX_CHARS = 700
MAX_SHORT = 78  # two lines in the widget
TOPICS = ["Війна", "Політика", "Економіка", "Світ", "Суспільство", "Технології", "Футбол", "Тернопіль", "Інше"]

SYSTEM_PROMPT = """You are the editor of a morning news digest, written in Ukrainian.
You get a numbered list of overnight posts from Telegram channels. Many posts are about the same event.
Your tasks:
1. Merge posts about the same event into one item (remove duplicates).
2. For each event write a short title: at most 7 words and at most 55 characters (it must fit
   the widget in two lines), and EXACTLY ONE sentence of substance (up to 25 words).
   Also write "short" for the widget: at most 75 characters, the key detail that the title does
   NOT already say (a number, place, reason or consequence). Never repeat or rephrase the title.
   Use only facts from the posts, invent nothing. If sources contradict each other, say so.
3. For each event give exactly one topic from this list: Війна, Політика, Економіка, Світ,
   Суспільство, Технології, Футбол, Тернопіль, Інше. Технології is for tech, AI, gadgets and IT companies.
   Футбол is for everything about football (matches, transfers, clubs); other sports go to Інше.
   Тернопіль is for local news of Ternopil and Ternopil region (see rule 8); national news
   stays in its own topic even if a Ternopil channel posted it.
   Use Інше only when nothing else fits.
4. Drop: ads, giveaways, channel farewells, minor local news without wider significance,
   posts with no news value, and posts whose substance is only in an image (tables, memes).
   Titles, summaries and shorts describe the event, never the post itself.
5. MERGE INTO ONE event all reports about Ukrainian strikes on targets in Russia and in the
   occupied territories (plants, refineries, depots, logistics, Iskander launchers, launchers,
   airfields, etc.): one item like "ЗСУ уразили цілі в РФ", listing the specific targets in the
   one-sentence summary. Likewise merge similar groups of events (e.g. all overnight drone/missile
   attacks on Ukraine into one).
6. Weapon deliveries, military aid, handovers of equipment to Ukraine and aid packages are less
   important to this reader: set "low": true for such events (false for all others).
7. For each event return the numbers of ALL source posts (field "ids"): importance is later
   computed from the number of distinct channels, so do not skip any post about the event.
8. The reader lives in Ternopil. ALWAYS keep local news of Ternopil and Ternopil region about:
   safety (attacks, explosions, accidents, crime, emergencies), roads and traffic (closures, repairs,
   ice), weather warnings, and important decisions of the local authorities (including fares and
   tariffs). These are never "minor local news". An attack on Ternopil region is its own event with
   the topic Тернопіль, not a part of the merged item from rule 5.
   ALWAYS drop power outage schedules (the reader has a separate app), ordinary daily forecasts,
   and other minor Ternopil news: contests, anniversaries, ceremonies, charity events, sports.
Write titles and summaries in Ukrainian.
Answer ONLY with valid JSON, no markdown:
{"events":[{"title":"...","summary":"...","short":"...","topic":"...","low":false,"ids":[1,2]}]}"""


def load_channels():
    path = ROOT / "channels.txt"
    lines = [l.strip() for l in path.read_text(encoding="utf-8").splitlines()]
    return [l for l in lines if l and not l.startswith("#")]


async def fetch_posts(hours):
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    posts = []
    client = TelegramClient(
        StringSession(os.environ["TG_SESSION"]),
        int(os.environ["TG_API_ID"]),
        os.environ["TG_API_HASH"],
    )
    async with client:
        for ch in load_channels():
            target = ch.lstrip("@")
            if target.lstrip("-").isdigit():
                target = int(target)
            try:
                entity = await client.get_entity(target)
            except Exception as e:  # channel not found / no access
                print(f"[!] {ch}: {e}", file=sys.stderr)
                continue
            title = getattr(entity, "title", str(ch))
            username = getattr(entity, "username", None)
            async for m in client.iter_messages(entity, limit=300):
                if m.date < since:
                    break
                text = (m.message or "").strip()
                if len(text) < 20:  # skip image-only posts and stickers
                    continue
                link = (
                    f"https://t.me/{username}/{m.id}"
                    if username
                    else f"https://t.me/c/{entity.id}/{m.id}"
                )
                posts.append(
                    {
                        "channel": title,
                        "text": text[:MAX_CHARS],
                        "link": link,
                        "time": m.date.astimezone(TZ).strftime("%H:%M"),
                    }
                )
    posts.sort(key=lambda p: p["time"])
    return posts[:MAX_POSTS]


def summarize(posts):
    import anthropic

    client = anthropic.Anthropic()
    numbered = "\n\n".join(
        f"[{i}] ({p['channel']}, {p['time']}) {p['text']}" for i, p in enumerate(posts)
    )
    resp = client.messages.create(
        model=os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5"),
        max_tokens=16000,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": numbered}],
    )
    # take only text blocks (there are also "thinking" blocks)
    raw = "".join(b.text for b in resp.content if b.type == "text").strip()
    # cut out the JSON between the first { and the last }
    start, end = raw.find("{"), raw.rfind("}")
    try:
        if start == -1 or end == -1:
            raise ValueError("у відповіді немає JSON")
        data = json.loads(raw[start : end + 1])
    except ValueError:
        print(f"[!] stop_reason={resp.stop_reason}", file=sys.stderr)
        print(f"[!] Початок відповіді Claude:\n{raw[:1500]}", file=sys.stderr)
        raise

    events = []
    for idx, ev in enumerate(data.get("events", [])):
        seen, sources = set(), []
        for i in ev.get("ids", []):
            if isinstance(i, int) and 0 <= i < len(posts):
                p = posts[i]
                if p["link"] not in seen:
                    seen.add(p["link"])
                    sources.append({"channel": p["channel"], "link": p["link"]})
        ev["sources"] = sources
        ev["channels"] = len({x["channel"] for x in sources})
        ev.pop("ids", None)
        ev["_idx"] = idx
        if ev.get("topic") not in TOPICS:
            ev["topic"] = "Інше"
        if ev.get("title") and sources:
            events.append(ev)
    # importance = number of distinct channels; ties keep the model's order; low-priority events go last
    events.sort(key=lambda e: (bool(e.get("low")), -e["channels"], e["_idx"]))
    top_n = int(os.environ.get("TOP_N", "7"))
    data = {"top": events[:top_n], "more": events[top_n:]}
    return data


def by_topic(events):
    """Group events by topic. Topics go in order of their most important event; order inside is kept."""
    groups = {}
    for ev in events:
        groups.setdefault(ev.get("topic") or "Інше", []).append(ev)
    return list(groups.items())


def chips(sources):
    return "".join(
        f"<a href='{html.escape(x['link'])}' rel='noopener'>{html.escape(x['channel'])}</a>"
        for x in sources
    )


def render_html(data, generated):
    css = """
:root{color-scheme:light dark;--bg:#fff;--fg:#1c1c1e;--mut:#6b7280;--card:#f3f4f6;--acc:#2563eb}
@media(prefers-color-scheme:dark){:root{--bg:#0f1115;--fg:#e8e8ea;--mut:#9aa0aa;--card:#1a1d24;--acc:#60a5fa}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:16px/1.5 -apple-system,system-ui,sans-serif;padding:16px;max-width:720px;margin:auto}
h1{font-size:22px;margin:8px 0 2px}.date{color:var(--mut);font-size:14px;margin-bottom:20px}
h2{font-size:13px;text-transform:uppercase;letter-spacing:.06em;color:var(--acc);margin:28px 0 10px}
.ev{background:var(--card);border-radius:14px;padding:12px 14px;margin-bottom:10px}
.meta{font-size:12px;color:var(--mut);margin-bottom:4px}
.ev h3{font-size:16px;margin:0 0 4px}.ev p{margin:0 0 8px}
.src a{display:inline-block;font-size:12px;color:var(--mut);border:1px solid var(--mut);
border-radius:99px;padding:1px 8px;margin:0 6px 4px 0;text-decoration:none}
details{margin-top:24px}summary{cursor:pointer;color:var(--acc);font-weight:600;padding:8px 0}
.more{padding:8px 0;border-bottom:1px solid var(--card)}.more b{font-weight:600}
.empty{color:var(--mut);margin-top:40px;text-align:center}
"""
    parts = [
        "<!doctype html><html lang='uk'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        "<title>Нічний дайджест</title>",
        f"<style>{css}</style></head><body>",
        "<h1>Нічний дайджест</h1>",
        f"<div class='date'>{html.escape(generated)}</div>",
    ]
    top, more = data.get("top", []), data.get("more", [])
    if not top and not more:
        parts.append("<p class='empty'>За ніч нічого важливого.</p>")
    for topic, events in by_topic(top):
        parts.append(f"<h2>{html.escape(topic)}</h2>")
        for ev in events:
            parts.append("<div class='ev'>")
            parts.append(f"<div class='meta'>каналів: {ev['channels']}</div>")
            parts.append(f"<h3>{html.escape(ev['title'])}</h3>")
            parts.append(f"<p>{html.escape(ev.get('summary', ''))}</p>")
            parts.append(f"<div class='src'>{chips(ev['sources'])}</div></div>")
    if more:
        parts.append(f"<details><summary>Ще {len(more)}</summary>")
        for topic, events in by_topic(more):
            parts.append(f"<h2>{html.escape(topic)}</h2>")
            for ev in events:
                parts.append(
                    f"<div class='more'><b>{html.escape(ev['title'])}</b>"
                    f"<div class='src'>{chips(ev['sources'])}</div></div>"
                )
        parts.append("</details>")
    parts.append("</body></html>")
    return "".join(parts)


def widget_item(ev):
    short = str(ev.get("short") or "").strip()
    if len(short) > MAX_SHORT:  # the model overran: cut at a word
        short = short[: MAX_SHORT - 1].rsplit(" ", 1)[0].rstrip(" ,.:;-–—") + "…"
    return {"title": ev["title"], "short": short, "topic": ev.get("topic", "")}


def write_output(data):
    OUT.mkdir(exist_ok=True)
    generated = datetime.now(TZ).strftime("%d.%m.%Y, %H:%M")
    top, more = data.get("top", []), data.get("more", [])
    # digest.json - compact version for the widget
    widget = {
        "generated": generated,
        "count": len(top) + len(more),
        "top": [widget_item(ev) for ev in top],
        "more": [widget_item(ev) for ev in more[:12]],
    }
    (OUT / "digest.json").write_text(json.dumps(widget, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "index.html").write_text(render_html(data, generated), encoding="utf-8")
    print(f"Готово: головних {len(top)}, ще {len(more)}")


def demo_data():
    src = lambda n: [{"channel": f"Канал {c}", "link": f"https://t.me/example/{i}"} for i, c in enumerate("АБВГД"[:n])]
    return {
        "top": [
            {"title": "Приклад головної події", "topic": "Економіка",
             "summary": "Одне речення суті, яку згадали кілька каналів.",
             "short": "Коротка деталь для віджета",
             "sources": src(4), "channels": 4},
        ],
        "more": [
            {"title": "Менш важлива подія", "topic": "Світ", "summary": "", "sources": src(1), "channels": 1},
            {"title": "Ще одна дрібніша новина", "topic": "Інше", "summary": "", "sources": src(2), "channels": 2},
        ],
    }


def main():
    if "--demo" in sys.argv:
        write_output(demo_data())
        return
    hours = int(os.environ.get("WINDOW_HOURS", "10"))
    posts = asyncio.run(fetch_posts(hours))
    print(f"Постів зібрано: {len(posts)}")
    if not posts:
        write_output({"top": [], "more": []})
        return
    write_output(summarize(posts))


if __name__ == "__main__":
    main()