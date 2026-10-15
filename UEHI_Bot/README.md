# UEHI — AI Companion for Telegram

UEHI is a persistent, personality-driven AI companion that runs on Telegram 24/7.
It is built as a backend service only.

- **Node.js + TypeScript** backend
- **grammY** for the Telegram Bot API (long polling)
- **OpenRouter** HTTP API for AI inference (model is configured via env, never hardcoded)
- **PostgreSQL** for persistent long-term memory (optional; in-memory fallback for development)
- **Render** for 24/7 deployment

> Development status: the architecture for all 10 phases is in place. The bot runs,
> but the AI engine and PostgreSQL are only activated once the matching environment
> variables are provided. Nothing is faked and nothing is claimed to work when its
> configuration is missing.

## Requirements

- Node.js 20 or newer
- npm

## Getting started

```bash
npm install
cp .env.example .env
```

Edit `.env` and set at minimum `TELEGRAM_BOT_TOKEN`. See `.env.example` for all
supported variables (an empty value is treated the same as "not set"):

| Variable                  | Required | Purpose                                            |
| ------------------------- | -------- | -------------------------------------------------- |
| `TELEGRAM_BOT_TOKEN`      | yes      | Bot token from @BotFather                         |
| `OPENROUTER_API_KEY`      | no       | Enables AI replies                                |
| `OPENROUTER_MODEL`        | no       | Exact OpenRouter model id (e.g. `anthropic/claude-haiku-4.5`) |
| `OPENROUTER_MAX_TOKENS`   | no       | Max output tokens for AI replies                  |
| `OPENROUTER_TIMEOUT_MS`   | no       | AI request timeout (default `60000`)              |
| `DATABASE_URL`            | no       | PostgreSQL connection string; enables persistent memory |
| `DATABASE_MAX_CONNECTIONS`| no       | PG pool size (default `10`)                       |
| `AUTO_MIGRATE`            | no       | Run migrations on startup (`true`/`false`)        |
| `NODE_ENV`                | no       | `development`, `production`, or `test`             |
| `PORT`                    | no       | Enables the health HTTP server (needed on Render) |
| `CONTEXT_MAX_MESSAGES`    | no       | Short-term context window (default `40`)          |

Secrets must live in `.env`, never in source code. `.env` and `.env.*` are
git-ignored (`.env.example` is the only committed template and holds no secrets).

### Local development

```bash
npm run dev          # watch mode (tsx)
npm test             # unit tests (vitest)
npm run typecheck    # tsc --noEmit
npm run build        # compile to dist/
npm start            # run the compiled build
```

### Local PostgreSQL

```bash
createdb uehi                              # or: psql -c 'CREATE DATABASE uehi;'
DATABASE_URL=postgres://localhost:5432/uehi npm run migrate
```

Then put the same `DATABASE_URL` in `.env`. Without `DATABASE_URL` the bot runs
on the in-memory backend (data is lost on restart) — fine for a quick try,
not for production.

### Production build

```bash
npm run build                 # tsc -> dist/
npm run migrate:prod          # migrations from dist/ (idempotent)
npm start                     # node dist/index.js
```

Migrations are idempotent: applied migrations are recorded in
`schema_migrations` and skipped on every later run.


## Scripts

| Script            | Description                                  |
| ----------------- | -------------------------------------------- |
| `npm run dev`     | Run in watch mode with `tsx`                 |
| `npm run typecheck` | Type-check without emitting                 |
| `npm run build`   | Compile TypeScript to `dist/`                |
| `npm start`       | Run the compiled app (`node dist/index.js`)  |
| `npm test`        | Run unit tests with Vitest                   |
| `npm run migrate` | Apply SQL migrations (dev, via tsx)          |
| `npm run migrate:prod` | Apply SQL migrations (compiled `dist`) |

## Project structure

```
src/
  index.ts                    # entry point: config, wiring, lifecycle, signals
  app/
    config/env.ts             # centralized, validated environment config
    errors/app-errors.ts      # typed errors + user-facing error mapping
    logging/logger.ts         # leveled logger with secret redaction
  ai/
    types.ts                  # ChatMessage/AIService contracts
    ai.service.ts             # AI service factory (model-agnostic)
    openrouter/
      client.ts               # OpenRouter HTTP client (timeout, retry, parse)
      service.ts              # concrete AIService over OpenRouter
  companion/
    companion.service.ts      # Telegram → Companion → AI orchestration
    personality/
      personality.ts          # configurable UEHI personality definition
      system-prompt.ts        # system prompt builder (kept distinct from Telegram/AI)
    context/
      conversation-context.ts # bounded short-term conversation memory
      context-manager.ts      # per-user context sessions
  memory/
    memory.service.ts         # long-term memory API (create/read/update/delete/list/clear)
    profile.service.ts        # user-scoped profile details (name, style, interests)
    repositories/
      memory-repository.ts    # repository contract (extensible to semantic/vector)
      in-memory-memory.repository.ts  # dev backend (data lost on restart)
      postgres-memory.repository.ts   # production relational backend
      profile-repository.ts   # profile contract (user_preferences table)
      in-memory-profile.repository.ts
      postgres-profile.repository.ts
  database/
    client/database.ts        # pg Pool wrapper
    migrations/               # SQL migrations as TS, plus a runner
  health/
    health.ts                 # component health registry
    server.ts                 # minimal HTTP endpoints (/, /healthz)
  telegram/
    bot/bot.ts                # grammY bot assembly + error handler
    handlers/                 # commands and natural-message flow
    middleware/rate-limit.ts  # per-user rate limiting
```

The pipeline for a natural message is:

```
Telegram Handler → CompanionService → Profile + Long-term Memory + Recent Context
                 → Personality/System Prompt → AIService → OpenRouter
```

### Architecture notes

- **Personality is separate from Telegram and AI.** `personality.ts` defines who
  UEHI is; `system-prompt.ts` renders it into nine ordered sections (identity,
  core personality, conversational style, emotional behavior, honesty and hard
  boundaries, memory behavior, current user context, recent conversation,
  response instructions). Changing the personality never touches handlers or the
  AI client.
- **Short-term vs long-term memory are separate boundaries.** Short-term context
  lives in `companion/context` (bounded, per user, lost on restart). Long-term
  memory lives in `memory/` and is repository-backed; the abstraction allows
  swapping the relational implementation for semantic/vector memory later.
- **All memory operations are user-scoped.** A user can only see, edit, or delete
  their own memories; this is enforced both by service validation and, in the
  production path, by SQL that pins `user_id` to the caller's telegram id. Profile
  details are isolated the same way.
- **Profile and memory are different stores.** Memories are free-form facts kept
  with `/remember`; profile details are small key/value preferences kept with
  `/profile` and shown in the "current user context" section of the prompt.
  Sensitive keys (age, phone, religion, medical, …) are refused by the profile
  service.
- **The AI model is not selected or hardcoded.** OpenRouter accepts exactly what
  `OPENROUTER_MODEL` contains. The app stays model-agnostic by design.
- When the AI engine is not configured, normal messages receive a clearly labeled
  temporary development response — never a fake claim of being the real UEHI.

## Database

Migrations are plain SQL, kept as TypeScript modules so they compile into `dist/`
and run on the production image without extra copy steps.

```bash
npm run migrate            # dev (tsx)
npm run migrate:prod       # compiled
```

The initial schema creates `users`, `memories`, `user_preferences`, and
`conversations`, plus a `schema_migrations` tracking table. `memories`,
`user_preferences`, and `conversations` are linked to `users` with cascading
deletes and are indexed by `user_id` for user isolation and lookups.

If `AUTO_MIGRATE=true`, migrations also run automatically at startup.

## Commands

- `/start` — introduction
- `/help` — command reference
- `/about` — what UEHI is
- `/reset` — clear the short-term conversation (memories and profile are kept)
- `/clear` — clear the current conversation and delete the bot's previous
  replies from the chat (memories and profile are kept); `/clear all` also
  deletes your own messages in the private chat
- `/remember <text>` — save a long-term memory (plain "remember that …" messages
  are saved too)
- `/memories` — list your memories with IDs
- `/forget <id or text>` — delete one memory, by ID or by words from its content
- `/clearmemory` — delete all of your memories
- `/profile` — view your profile details
- `/profile <key> <value>` — set one (e.g. `/profile name Aylin`)
- `/profile unset <key>` — remove one
- `/health` — service status (bot, AI, memory backend)

Natural conversation is the primary interaction; commands are only conveniences.

## Health check

The app runs a tiny HTTP server on `PORT`:

| Path        | Method      | Returns                                  |
| ----------- | ----------- | ---------------------------------------- |
| `/healthz`  | `GET`, `HEAD` | JSON status (also served on `/`)       |

```json
{
  "status": "ok",
  "nodeEnv": "production",
  "uptimeSeconds": 189,
  "components": {
    "database": { "ok": true, "detail": "postgres (reachable)" },
    "ai":       { "ok": true, "detail": "configured with OPENROUTER_MODEL" },
    "memory":   { "ok": true, "detail": "postgres" },
    "profile":  { "ok": true, "detail": "postgres" },
    "telegram": { "ok": true, "detail": "polling as @your_bot" }
  }
}
```

- `status` is `ok` only when every component is `ok`, otherwise `degraded`.
- **No secrets are exposed**: no tokens, no API keys, no connection strings.
- **No AI request is ever made** for a health check — AI is reported as
  configured/not configured only.
- The database component is re-checked every 30 seconds in the background and
  after startup; the endpoint itself answers immediately.
- Unknown paths return `404`; other methods on `/healthz` return `405`.

## Deployment on Render

Architecture decision: **long polling** (not webhooks) for the first deployment —
the simplest reliable option with no public connection needed. The app also runs
a tiny HTTP server on `PORT` so Render's health check has something to ping.

Deployment flow: **GitHub → Render → New Web Service → Environment Variables →
Build Command → Start Command → Health Check**.

### 1. GitHub

1. Push this repository to a GitHub repo (`.env` is git-ignored and never pushed).
2. In Render: **New → Web Service** → connect that repository.

### 2. Service configuration

| Setting           | Value                                        |
| ----------------- | -------------------------------------------- |
| Environment       | Node                                         |
| Build Command     | `npm install && npm run build`               |
| Start Command     | `npm run migrate:prod && node dist/index.js` |
| Health Check Path | `/healthz`                                   |

The Start Command applies migrations first (idempotent, non-destructive) so the
schema is up to date before the app serves traffic, then boots the compiled app.
Do not use `npm run dev` on Render.

### 3. Environment variables

Set these under **Environment → Environment Variables**:

| Key                     | Value / notes                                              |
| ----------------------- | ---------------------------------------------------------- |
| `TELEGRAM_BOT_TOKEN`    | required, exact token from @BotFather                      |
| `OPENROUTER_API_KEY`    | required for real AI replies                               |
| `OPENROUTER_MODEL`      | e.g. `anthropic/claude-haiku-4.5` (never hardcoded in code) |
| `DATABASE_URL`          | from a Render Postgres or Neon instance                    |
| `NODE_ENV`              | `production`                                               |
| `PORT`                  | Render injects it; the health server follows it            |
| `OPENROUTER_MAX_TOKENS` | optional (default `512`)                                   |
| `AUTO_MIGRATE`          | leave empty — the Start Command already migrates           |

Secrets belong here (or in a Render secret file), never in the repository.

### 4. Telegram configuration

- Create the bot with **@BotFather** and copy the token into `TELEGRAM_BOT_TOKEN`.
- No webhook URL is needed because the app uses long polling.
- Run only **one** deployment of this bot at a time: a second instance polling
  with the same token produces Telegram `409 Conflict`, which the app logs with a
  clear explanation (see Troubleshooting).

### 5. OpenRouter configuration

- Create an account at openrouter.ai and an API key.
- Set `OPENROUTER_API_KEY` and choose a model for `OPENROUTER_MODEL`
  (for example `anthropic/claude-haiku-4.5`). The app does not pick a model for you.

### 6. Database configuration

- Create a Postgres instance (Render Postgres or Neon).
- Put its connection string in `DATABASE_URL`.
- The Start Command runs migrations before boot, so no manual SQL step is needed.
- Migrations are recorded in `schema_migrations` and never re-run; existing data
  is never dropped.

### 7. Verify after the first deploy

- `GET https://<your-service>.onrender.com/healthz` → `"status": "ok"` with
  `database`, `ai`, `memory`, `profile` and `telegram` all `ok`.
- Message the bot on Telegram and confirm a real AI reply (not the labeled
  development response).
- Send `/memories` and `/profile` twice, once before and once after a Render
  restart, to confirm persistence.

### 8. Troubleshooting

- **Bot does not reply**: check the logs. A clear log line explains whether the
  AI engine is configured. Validate `TELEGRAM_BOT_TOKEN` exactly as given by @BotFather.
- **`409 Conflict` / "Another instance of this bot is already polling"**: a second
  instance (local `npm run dev`, an old service, or another deployment) is using
  the same token. Stop it; this instance retries automatically once it is gone.
- **`401 Unauthorized`**: the token is invalid or revoked — copy it again from @BotFather.
- **`/healthz` returns `degraded`**: the body names the failing component;
  `database (unreachable)` means `DATABASE_URL` is wrong or unreachable.
- **Migrations fail**: the Start Command reports the exact error before the app
  boots. Confirm `DATABASE_URL` is reachable from Render and that network/IP
  allowlists are disabled or include Render.
- **`PORT is not set` log line**: set `PORT` in the Render environment.
- **Temporary development responses**: `OPENROUTER_API_KEY` and `OPENROUTER_MODEL`
  are missing. The bot intentionally keeps working but does not pretend to be the
  real UEHI.
- **Memory resets on restart**: `DATABASE_URL` is not set, so the in-memory backend
  is active. Add a database.
- **Telegram polling log line "stopped unexpectedly"**: the app restarts polling
  by itself; repeated occurrences mean Telegram is unreachable from the instance.

> The bot is not claimed to be deployed unless a deploy was actually performed.
> This README documents exactly how to deploy it.

## Security & reliability

- Environment variables are validated at startup with clear errors; bot tokens are
  sanity-checked before boot.
- Secrets (bot token, OpenRouter key, DB connection string) are redacted from logs
  by the logger — including URL credentials and token-shaped strings — and never
  appear in replies or in `/healthz`.
- Per-user rate limiting on Telegram updates (one understandable warning per
  window instead of a reply per message).
- OpenRouter calls have a timeout, bounded retries with backoff on transient
  failures (429/5xx/timeouts), and validated response parsing.
- Graceful shutdown on `SIGINT`/`SIGTERM`: Telegram polling stops, the health
  server closes, the database pool is closed, then the process exits.
  `uncaughtException`/`unhandledRejection` handlers log and exit cleanly.
- Telegram long polling is supervised: unexpected stops are logged and restarted
  while the process is alive; startup failures are reported with actionable text.
- Health endpoint reports application, database, AI configuration, Telegram,
  memory backend and profile backend — with no AI calls and no secrets.