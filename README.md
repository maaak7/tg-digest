# Нічний дайджест з Telegram

Щоранку збирає пости з твоїх каналів, об'єднує повтори в події через Claude
і публікує HTML-сторінку + `digest.json` для віджета.

## Запуск

1. Локально, один раз:
   ```
   pip install -r requirements.txt
   export TG_API_ID=... TG_API_HASH=...
   python login.py
   ```
   Введи номер і код з Telegram. Скрипт надрукує `TG_SESSION` і список твоїх каналів.
2. Впиши потрібні канали в `channels.txt`.
3. Перевір вигляд без Telegram: `python digest.py --demo`, відкрий `docs/index.html`.
4. Створи репозиторій на GitHub і запуш проєкт.
5. Settings → Secrets and variables → Actions, додай 4 секрети:
   `TG_API_ID`, `TG_API_HASH`, `TG_SESSION`, `ANTHROPIC_API_KEY`.
6. Settings → Pages → Source: Deploy from a branch → `main` / `/docs`.
7. Actions → «Нічний дайджест» → Run workflow (перший ручний запуск).
   Далі працює сам о 06:30 (Київ, зимовий час).

## Важливо

- `TG_SESSION` дає повний доступ до акаунта. Тільки в секрети, нікуди більше.
- Pages на безкоштовному GitHub працює лише з публічних репозиторіїв, тобто
  дайджест буде загальнодоступний за посиланням. Якщо це не підходить,
  розгорни `docs/` на Cloudflare Pages (безкоштовно, може бути приватним).
- Влітку (UTC+3) зміни cron на `30 3 * * *`, щоб лишилось 06:30.
