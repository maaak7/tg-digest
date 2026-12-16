# Overnight Telegram Digest

Every morning it collects overnight posts from your Telegram channels, merges duplicates into
events with Claude, and publishes an HTML page plus a `digest.json` for an iPhone widget.

## How it works

- The script reads the channels from `channels.txt` for the last `WINDOW_HOURS` hours (default 10).
- Claude merges posts about the same event, writes a short title and one sentence of substance.
  Strikes on targets in Russia are merged into one item, and news about weapon deliveries goes last.
- Events are ranked by the number of distinct channels that covered them.
  The page shows all of them; in `digest.json` the first `TOP_N` (default 7) go into `top`, the rest into `more`.
- The page is grouped by topic in a fixed order (`TOPICS` in `digest.py`): Війна, Світ, Політика,
  Суспільство, Економіка, Футбол, Технології, Тернопіль, Інше.
- Ternopil: safety, roads, weather warnings and decisions of the authorities are always kept;
  power outage schedules and minor local news are dropped.
- Output: `docs/index.html` (the page) and `docs/digest.json` (for the widget: `top` and `more` lists).

## Setup

1. Locally, once:
   ```
   python3 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   export TG_API_ID=... TG_API_HASH=...
   python login.py
   ```
   Get `api_id` and `api_hash` at my.telegram.org → API development tools.
   Enter your phone number and the code from Telegram. The script prints `TG_SESSION`
   and the list of your channels.
2. Put the channels you want into `channels.txt` (one per line).
3. Preview without Telegram: `python digest.py --demo`, then `open docs/index.html`.
4. Create a public GitHub repository and push the project.
5. Settings → Secrets and variables → Actions, add 4 secrets:
   `TG_API_ID`, `TG_API_HASH`, `TG_SESSION`, `ANTHROPIC_API_KEY`
   (create the key at platform.claude.com and choose a longer expiry).
6. Settings → Actions → General → Workflow permissions: Read and write permissions.
7. Settings → Pages → Source: Deploy from a branch → `main` / `/docs`.
8. Actions → "Нічний дайджест" → Run workflow (first manual run).
   After that it runs on its own on the schedule from `.github/workflows/digest.yml`.

## Environment variables (in `digest.yml`, `env` block)

| Variable | Default | What it does |
|---|---|---|
| `WINDOW_HOURS` | 10 | how many hours back to take posts from |
| `TOP_N` | 7 | how many events go into `top` in `digest.json` |
| `CLAUDE_MODEL` | `claude-haiku-5-5` | model used for the summary |

## Schedule

The main trigger is an iPhone Shortcuts automation at 08:45 (GitHub cron proved unreliable). It sends
`POST https://api.github.com/repos/maaak7/tg-digest/actions/workflows/digest.yml/dispatches`
with the header `Authorization: Bearer <token>` and the JSON body `{"ref": "main", "inputs": {"auto": "true"}}`.
The token is fine-grained, limited to this repository with Actions: Read and write, and is stored only on the phone.
The cron below is the backup.

The cron in `digest.yml` is in UTC. It runs at 08:45 Kyiv time, with a backup at 08:53 because
GitHub may delay or drop scheduled runs. The backup does nothing if today's digest was already
generated after 08:00. Manual runs always regenerate.

In winter (UTC+2) use `45 6 * * *` and `53 6 * * *`, in summer (UTC+3) `45 5 * * *` and `53 5 * * *`.
`WINDOW_HOURS: "10"` covers roughly 22:45-08:45.

## Push notifications

Open the page in Safari, Share → Add to Home Screen, open it from the icon and tap "Увімкнути сповіщення".
Copy the subscription code at the bottom of the page into `.secrets/subscription.json`.
`python push.py` then sends a test push signed with `.secrets/vapid.pem`.

The workflow sends a push after each new digest, using two more secrets:
```
gh secret set VAPID_PRIVATE_KEY < .secrets/vapid.pem
gh secret set PUSH_SUBSCRIPTION < .secrets/subscription.json
```
If pushes stop (the step fails with 404 or 410), enable notifications on the page again and update `PUSH_SUBSCRIPTION`.

## Updating after code changes

```
git add . && git commit -m "update" && git pull --rebase && git push
```

`git pull --rebase` is needed because the bot commits to `docs/` every day.

## Important

- `TG_SESSION` gives full access to your account. Keep it only in GitHub secrets, nowhere else.
  The same goes for `api_hash` and the Claude API key: never paste them into chats or commit them.
- GitHub Pages on the free plan works only from public repositories, so the digest will be
  available to anyone with the link. If that doesn't work for you, deploy `docs/` to
  Cloudflare Pages (free, can be private).
- If you leave a channel, remove it from `channels.txt`: public channels will still be read,
  private ones are skipped by the script.