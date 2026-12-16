# CLAUDE.md

Guidance for Claude Code when working in this repository. Setup steps and env vars are in `README.md`.

## What this is

A morning digest of overnight Telegram posts. There is no server: a GitHub Actions cron generates
static files, GitHub Pages serves them, and an iPhone widget polls the JSON.

```
digest.yml (iPhone automation, cron as backup) -> digest.py: Telethon -> Claude -> docs/{index.html,digest.json}
  -> bot commits docs/ to main -> GitHub Pages deploy -> push.py -> iPhone (Home Screen web app)
                                                      -> iOS Claude widget
```

- `digest.py`: the whole pipeline (fetch, summarize, render, write).
- `channels.txt`: one channel per line, `@username` or numeric id; `#` starts a comment.
- `login.py`: interactive one-time login that prints `TG_SESSION`. The user runs it, not Claude.
- `push.py`: sends a web push about the digest; the last step of `digest.yml`, so every manual run also pushes to the
  phone. Keys are GitHub secrets, with local copies in `.secrets/` (gitignored).
- `docs/`: `index.html` and `digest.json` are generated, never edit by hand. `sw.js`, `manifest.json` and
  `icon.png` are static files for the Home Screen app and web push.

## Commands

```
source .venv/bin/activate
python digest.py --demo                     # no Telegram/Claude, but OVERWRITES docs/ with sample data
git restore docs                            # undo the demo output; never commit it
gh workflow run digest.yml                  # real run: calls Claude, commits and publishes
gh run list --workflow digest.yml --limit 5
gh run view <id> --log
```

There are no tests or linter.

## Things to know

- **`digest.json` is the widget's contract**: `generated` ("DD.MM.YYYY, HH:MM", Kyiv time), `count`,
  `top[]` and `more[]` of `{title, short, topic}` (`short`: two-line description, may be empty). The widget parses the date out of `generated`.
  Its code is not in this repo: it is a Claude artifact named "Нічний дайджест", so changing
  the JSON shape means updating the widget too.
- **Cron is UTC and does not follow DST**: 08:45 Kyiv is 06:45 UTC in winter, 05:45 in summer.
- **GitHub cron is best effort**: runs can start late or be dropped, especially at the top of the hour.
  Hence two crons (08:45 and a backup at 08:53). Scheduled runs skip if `docs/digest.json` was already
  generated today after 08:00 Kyiv; manual runs always regenerate.
- **The main trigger is an iPhone Shortcuts automation** at 08:45 that calls `workflow_dispatch` with `auto: true`.
  Such runs skip like scheduled ones. No cron run had ever fired as of 2026-12-16.
- **The time window is relative to the actual run time** (`now - WINDOW_HOURS`), so a late run shifts it.
- Pushing code does not regenerate the digest; it only redeploys Pages with the existing `docs/`.
- The bot pushes to `main`, so run `git pull --rebase` before pushing.
- Importance is the number of distinct channels per event, computed in code from the post `ids`
  Claude returns. `low: true` events always sort last.
- Topics are the fixed `TOPICS` list in `digest.py`, repeated in `SYSTEM_PROMPT`: change both. The page shows
  topics in `TOPICS` order; the widget groups by topic itself; `digest.json` keeps `top`/`more` in importance order.
- `TOP_N` and `WINDOW_HOURS` in `digest.yml` override the defaults in `digest.py`.

## Conventions

- Code, comments and docs are in English. Digest content, page UI and log messages are in Ukrainian.
- `VAPID_PUBLIC_KEY` in `digest.py` must match `.secrets/vapid.pem`; changing it invalidates the phone's subscription.
- The repo and the Pages site are public. Never commit or print `.secrets/`, `TG_SESSION` (full access to the
  Telegram account), `TG_API_HASH` or `ANTHROPIC_API_KEY`; they live only in GitHub secrets.
