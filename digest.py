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
# the order here is the order of topics on the page
TOPICS = ["Війна", "Світ", "Політика", "Суспільство", "Економіка", "Футбол", "Технології", "Тернопіль", "Інше"]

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
    # thinking counts towards max_tokens too; the SDK requires streaming for limits this high
    with client.messages.stream(
        model=os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5"),
        max_tokens=64000,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": numbered}],
    ) as stream:
        resp = stream.get_final_message()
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
    """Group events by topic. Topics go in the order of TOPICS; order inside is kept."""
    groups = {}
    for ev in events:
        groups.setdefault(ev.get("topic") or "Інше", []).append(ev)
    return [(topic, groups[topic]) for topic in TOPICS if topic in groups]


TOPIC_COLORS = {
    "Війна": "#e5484d", "Політика": "#8e6bd8", "Економіка": "#2f9e62", "Світ": "#2f7fd6", "Суспільство": "#d9822b",
    "Технології": "#1598a8", "Футбол": "#6a9a1f", "Тернопіль": "#d6589a", "Інше": "#868e96",
}


def plural(n, one, few, many):
    if n % 10 == 1 and n % 100 != 11:
        return one
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return few
    return many


# public half of the key that push.py signs with
VAPID_PUBLIC_KEY = "BLl_osYb87zGDw3b39MvO4bRDPuhIbisHljcyeQwYdAJ7wgtDdF1Eu2eRdwIn3kkIvjXcap1FJVhMkvNu1S0wKI"

# Visible only when the page is opened from its Home Screen icon: iOS allows web push only there.
PUSH_JS = """
const KEY = "%s";
const $ = (id) => document.getElementById(id);
const say = (t) => { $("msg").textContent = t; };
const loaded = Date.now();
const refresh = () => location.replace("./?t=" + Date.now());
async function init() {
  if (!(navigator.standalone || matchMedia("(display-mode: standalone)").matches)) return;
  // iOS keeps the page in memory, so it could show yesterday's digest
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && Date.now() - loaded > 30 * 60000) refresh();
  });
  if (!("serviceWorker" in navigator) || !("PushManager" in window)) return;
  navigator.serviceWorker.addEventListener("message", refresh);
  await navigator.serviceWorker.register("sw.js");
  const reg = await navigator.serviceWorker.ready;
  let sub = await reg.pushManager.getSubscription();
  const show = () => { $("on").hidden = !!sub; $("copy").hidden = !sub; };
  show();
  $("on").onclick = async () => {
    try {
      if (await Notification.requestPermission() !== "granted") return say("Сповіщення не дозволено.");
      const raw = atob(KEY.replace(/-/g, "+").replace(/_/g, "/"));
      sub = await reg.pushManager.subscribe({ userVisibleOnly: true,
        applicationServerKey: Uint8Array.from(raw, (c) => c.charCodeAt(0)) });
      say("Сповіщення увімкнено. Код підписки внизу сторінки.");
      show();
    } catch (e) { say("Помилка: " + e.message); }
  };
  $("copy").onclick = async () => {
    try { await navigator.clipboard.writeText(JSON.stringify(sub)); $("copy").textContent = "Скопійовано"; }
    catch (e) { $("copy").textContent = "Не скопіювалося: " + e.message; }
  };
}
init().catch((e) => say("Помилка: " + e.message));
""" % VAPID_PUBLIC_KEY


def source_links(sources):
    return "<div class='src'>" + "".join(
        f"<a href='{html.escape(x['link'])}' rel='noopener'>{html.escape(x['channel'])}</a>"
        for x in sources
    ) + "</div>"


def topic_heading(topic):
    color = TOPIC_COLORS.get(topic, TOPIC_COLORS["Інше"])
    return f"<h2><i style='background:{color}'></i>{html.escape(topic)}</h2>"


def render_html(data, generated):
    css = """
:root{color-scheme:light dark;--bg:#f2f2f6;--fg:#17181c;--mut:#686c76;--card:#fff;--line:#e6e7ec}
@media(prefers-color-scheme:dark){:root{--bg:#0d0e11;--fg:#ececef;--mut:#989ca7;--card:#191b20;--line:#2a2d34}}
*{box-sizing:border-box}
body{margin:0 auto;max-width:640px;background:var(--bg);color:var(--fg);
font:16px/1.45 -apple-system,system-ui,sans-serif;-webkit-text-size-adjust:100%;overflow-wrap:anywhere;
padding:calc(20px + env(safe-area-inset-top)) 16px calc(32px + env(safe-area-inset-bottom))}
h1{font-size:30px;line-height:1.15;letter-spacing:-.02em;margin:0}
.date{color:var(--mut);font-size:15px;margin-top:4px}
h2{display:flex;align-items:center;gap:8px;font-size:15px;font-weight:600;margin:26px 4px 8px}
h2 i{width:8px;height:8px;border-radius:50%}
.list{background:var(--card);border-radius:18px;padding:0 16px}
.ev{padding:14px 0}.ev+.ev{border-top:1px solid var(--line)}
h3{font-size:17px;line-height:1.3;font-weight:600;margin:0}
.ev p{color:var(--mut);font-size:15px;margin:5px 0 0}
summary{cursor:pointer;list-style:none;-webkit-tap-highlight-color:transparent}
summary::-webkit-details-marker{display:none}
summary::after{content:"";display:inline-block;width:6px;height:6px;margin:0 0 3px 8px;
border:solid var(--mut);border-width:0 1.5px 1.5px 0;transform:rotate(45deg)}
details[open]>summary::after{transform:rotate(-135deg);margin-bottom:0}
.n>summary{display:inline-block;color:var(--mut);font-size:13px;padding:8px 12px 2px 0}
.src{display:flex;flex-wrap:wrap;gap:8px;padding-top:8px}
.src a{font-size:14px;color:var(--fg);background:var(--bg);border-radius:10px;padding:7px 11px;text-decoration:none}
#msg{color:var(--mut);font-size:14px;margin-top:12px}#msg:empty{display:none}
button{font:inherit;font-size:15px;border:0;border-radius:12px;padding:11px 16px;cursor:pointer}
#on{font-weight:600;background:#2563eb;color:#fff;margin-top:14px}
#copy{display:block;margin:16px auto 0;background:none;color:var(--mut);font-size:13px}
button[hidden]{display:none!important}
.end,.empty{color:var(--mut);font-size:15px;text-align:center;margin:32px 0 0}
"""
    parts = [
        "<!doctype html><html lang='uk'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1,viewport-fit=cover'>",
        "<title>Нічний дайджест</title>",
        "<link rel='manifest' href='manifest.json'><link rel='apple-touch-icon' href='icon.png'>",
        "<meta name='apple-mobile-web-app-title' content='Дайджест'>",
        f"<style>{css}</style></head><body>",
        "<h1>Нічний дайджест</h1>",
        f"<div class='date'>{html.escape(generated)}</div>",
        "<div id='msg' role='status'></div><button id='on' hidden>Увімкнути сповіщення</button>",
    ]
    # the page shows everything in one list; the top/more split is only for the widget
    all_events = data.get("top", []) + data.get("more", [])
    for topic, events in by_topic(all_events):
        parts.append(f"{topic_heading(topic)}<div class='list'>")
        for ev in events:
            n = ev["channels"]
            parts.append(f"<div class='ev'><h3>{html.escape(ev['title'])}</h3>")
            if ev.get("summary"):
                parts.append(f"<p>{html.escape(ev['summary'])}</p>")
            parts.append(
                f"<details class='n'><summary>{n} {plural(n, 'канал', 'канали', 'каналів')}</summary>"
                f"{source_links(ev['sources'])}</details></div>"
            )
        parts.append("</div>")
    if all_events:
        parts.append("<p class='end'>Це все. Гарного дня ☕</p>")
    else:
        parts.append("<p class='empty'>За ніч нічого важливого.</p>")
    parts.append("<button id='copy' hidden>Скопіювати код підписки</button>")
    parts.append(f"<script>{PUSH_JS}</script></body></html>")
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