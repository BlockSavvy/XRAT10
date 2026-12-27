# AskXRatio — True Opinion Ratio

`@AskXRatio` is an on-call X bot and web app. Tag it under a post, or paste any X post URL at [xrat10.aiya.sh](https://xrat10.aiya.sh). It pulls the conversation with X API v2 `conversation_id:` search, filters likely automated / low-quality replies, scores **Agree / Disagree / Neutral** against the original claim, and renders a 1200×675 True Ratio PNG card.

Live auto-reply stays off until `BOT_DRY_RUN=false`.

## What it computes

- **Raw Ratio** — every captured reply, weighted by likes. Shown on the card as **UNFILTERED**.
- **True Ratio** — likely-human replies only, unweighted.
- **Verdict** — `RATIO'D`, `BACKED`, `SPLIT`, `MIXED`, or `MOSTLY NEUTRAL` from the human spread. Live replies lead with the True Ratio numbers and this verdict, with no URL in the tweet text.
- **% likely bots filtered** — heuristic, not a verdict.
- Stance via xAI (`grok-3-mini` by default) with a VADER fallback.

## Local setup

```bash
python3.12 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000 and click **Demo Analysis**. Live X scans need `X_BEARER_TOKEN`.

Always-on mention worker:

```bash
python -m app.worker
```

The worker defaults to dry-run: it analyzes summoned mentions, stores the PNG card, and queues a draft instead of posting.

## Environment variables

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Session signing key |
| `ADMIN_TOKEN` | Unlocks draft approval |
| `DATABASE_URL` | `sqlite:///./analyses.db` locally, Postgres in production |
| `X_BEARER_TOKEN` | X API v2 reads |
| `X_API_KEY` / `X_API_SECRET` | OAuth 1.0a app credentials |
| `X_ACCESS_TOKEN` / `X_ACCESS_TOKEN_SECRET` | Optional fallback `@AskXRatio` user context. Prefer connecting the bot at `/auth/twitter` so tokens are stored in Postgres. |
| `CALLBACK_URL` | Optional explicit OAuth callback. Production: `https://xrat10.aiya.sh/callback` |
| `BOT_USER_ID` | `1154798569012060160` |
| `XAI_API_KEY` | xAI chat completions |
| `XAI_MODEL` | Default `grok-3-mini` |
| `MAX_REPLIES_PER_SCAN` | Default `300` |
| `MAX_REPLY_PAGES` | `search/recent` pages per scan. Default `3` (~300 replies). Stops early on missing `next_token` or a later-page error. |
| `CACHE_TTL_SECONDS` | Per-post cache TTL |
| `BOT_DRY_RUN` | Default `true` |
| `DAILY_SCAN_CAP` | Worker daily scan cap |
| `CORS_ORIGINS` | Comma-separated allowed origins |

See `.env.example` for the full list. Never commit real secrets.

## Tests

```bash
pytest -q
```

## Deploy

### Railway (web + worker + Postgres)

1. Create a Railway project from this repo.
2. Add a Postgres plugin and set `DATABASE_URL` from it.
3. Deploy the web service with the included `Dockerfile` / `railway.json`.
4. Add a second service from the same repo with start command `python -m app.worker`.
5. Set the env vars above on both services. Keep `BOT_DRY_RUN=true` until you are ready to post.
6. In the X Developer Console, set the app callback URL to `https://xrat10.aiya.sh/callback`.
7. Open `https://xrat10.aiya.sh/auth/twitter` and authorize as `@AskXRatio`. The web app stores the bot OAuth 1.0a tokens in Postgres; the worker picks them up on the next poll with no restart.

### Vercel (web)

1. Import the repo into the existing `xrat10` project.
2. Set Python 3.12 (`.python-version`).
3. Set `DATABASE_URL` to hosted Postgres. SQLite on Vercel is ephemeral (`/tmp`).
4. Set `BASE_URL=https://xrat10.aiya.sh` and the X / xAI keys.
5. The mention worker cannot run on Vercel serverless. Run `python -m app.worker` on Railway or another always-on host.

## API

- `POST /analyze` — form field `post` (URL or ID)
- `POST /demo` — sample thread, labeled as demo
- `GET /analysis/{id}` — results page
- `GET /api/v1/analyses/{id}/card.png` — True Ratio card
- `GET /api/v1/stats` — aggregate metrics
- `GET /health` — runtime status

## License

MIT. See `LICENSE`.
