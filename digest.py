"""Збирає нічні пости з Telegram-каналів, групує за подіями через Claude
і генерує docs/index.html + docs/digest.json.

Змінні середовища:
  TG_API_ID, TG_API_HASH, TG_SESSION  — з my.telegram.org і login.py
  ANTHROPIC_API_KEY                   — ключ Claude API
  WINDOW_HOURS (необов'язково, 10)    — скільки годин назад брати пости
  TOP_N (необов'язково, 7)            — скільки подій у блоці «Головне»
  CLAUDE_MODEL (необов'язково)        — модель для зведення

Запуск з прикладом без Telegram/Claude:  python digest.py --demo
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

SYSTEM_PROMPT = """Ти редактор ранкового новинного дайджесту українською.
Тобі дають список постів з Telegram-каналів за ніч. Багато постів — про одну й ту саму подію.
Завдання:
1. Об'єднай пости про одну подію в один пункт (прибери повтори).
2. Для кожної події: короткий заголовок: до 7 слів і не більше 55 символів (він має влізти у віджет у два рядки) і РІВНО ОДНЕ речення суті (до 25 слів).
   Лише факти з постів, нічого не вигадуй. Якщо джерела суперечать одне одному — так і напиши.
3. Для кожної події вкажи тему одним словом (Війна, Політика, Економіка, Світ, Суспільство, Інше).
4. Відкинь: рекламу, розіграші, прощання з підписниками, дрібні місцеві новини без значення
   для широкої аудиторії, пости без новинної цінності.
5. Для кожної події поверни номери ВСІХ постів-джерел (поле "ids") — за їх кількістю різних
   каналів потім рахується важливість, тож не пропускай жодного поста про цю подію.
Відповідай ТІЛЬКИ валідним JSON без markdown:
{"events":[{"title":"...","summary":"...","topic":"...","ids":[1,2]}]}"""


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
            except Exception as e:  # канал не знайдено / немає доступу
                print(f"[!] {ch}: {e}", file=sys.stderr)
                continue
            title = getattr(entity, "title", str(ch))
            username = getattr(entity, "username", None)
            async for m in client.iter_messages(entity, limit=300):
                if m.date < since:
                    break
                text = (m.message or "").strip()
                if len(text) < 20:  # самі картинки/стікери пропускаємо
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
    # беремо лише текстові блоки (є ще блоки "thinking")
    raw = "".join(b.text for b in resp.content if b.type == "text").strip()
    # вирізаємо JSON між першою { і останньою }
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
        if ev.get("title") and sources:
            events.append(ev)
    # важливість = кількість різних каналів; при рівності — порядок від моделі
    events.sort(key=lambda e: (-e["channels"], e["_idx"]))
    top_n = int(os.environ.get("TOP_N", "7"))
    data = {"top": events[:top_n], "more": events[top_n:]}
    return data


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
    if top:
        parts.append("<h2>Головне</h2>")
    for ev in top:
        parts.append("<div class='ev'>")
        parts.append(
            f"<div class='meta'>{html.escape(ev.get('topic', ''))} · каналів: {ev['channels']}</div>"
        )
        parts.append(f"<h3>{html.escape(ev['title'])}</h3>")
        parts.append(f"<p>{html.escape(ev.get('summary', ''))}</p>")
        parts.append(f"<div class='src'>{chips(ev['sources'])}</div></div>")
    if more:
        parts.append(f"<details><summary>Ще {len(more)}</summary>")
        for ev in more:
            parts.append(
                f"<div class='more'><b>{html.escape(ev['title'])}</b>"
                f"<div class='src'>{chips(ev['sources'])}</div></div>"
            )
        parts.append("</details>")
    parts.append("</body></html>")
    return "".join(parts)


def write_output(data):
    OUT.mkdir(exist_ok=True)
    generated = datetime.now(TZ).strftime("%d.%m.%Y, %H:%M")
    top, more = data.get("top", []), data.get("more", [])
    # digest.json — для віджета (компактний)
    widget = {
        "generated": generated,
        "count": len(top) + len(more),
        "top": [{"title": ev["title"], "topic": ev.get("topic", "")} for ev in top],
        "more": [{"title": ev["title"], "topic": ev.get("topic", "")} for ev in more][:12],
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