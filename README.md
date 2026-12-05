# AI Model Orchestrator

A multi-LLM orchestration platform built around **Disagreement-Escalation Orchestration (DEO)**: ask several cheaper models first, and call a stronger model only when the cheaper ones disagree. Every answer keeps a stored record of which models ran, whether they agreed, what it cost and how long it took. An experiments module measures strategies against labelled datasets.

Providers: Google Gemini, OpenRouter, Groq, OpenAI, Anthropic, Mistral, DeepSeek, xAI, Together AI, Ollama. Attach images and files (PDF, Word, text, code) to a message. Strategies: Direct (baseline), **Auto router**, Unanimous, Majority, Progressive, Calibrated, **Audit-gated** (label-free), Always Ensemble. Optional **hardness gate**. Accounts with per-user, encrypted API keys: each person pastes the keys they have and sees only those providers' models.

**Choosing the model:** in the composer, *Manual* lets you pick the model; *Automatic* reads each message and picks one (see "Auto router" below).

## Status: what is and is not verified

Read this before relying on anything. "Verified" means exercised by a test or a browser run in this repository's development environment.

| Area | Status |
|---|---|
| Backend unit/API tests (194 run, 9 live-provider tests skipped; mocked providers, SQLite) | Passing |
| Frontend unit tests (24), type check, lint, production build | Passing |
| Accounts, sessions, CSRF header, login throttling, encrypted per-user keys, per-user isolation | Tested (backend) and browser-checked with two accounts against the stand-in servers. Not security-audited. |
| Audit-gated DEO, hardness gate, tier-health warnings, paired statistics | Unit- and API-tested on scripted models. **No real-model results exist.** |
| DEO strategies, agreement detection, cost math, metrics | Tested; experiment results matched hand-computed values |
| Browser run (Playwright) of chat, streaming, stop, regenerate, edit-and-resend, search, settings, experiments, export, dark theme, mobile width | Done **against local stand-in servers** that speak the Ollama and OpenRouter wire protocols (not included in the product) |
| OpenRouter and Ollama adapters | Tested against those stand-ins and mocked HTTP. **Not tested against the real services.** |
| Gemini and Groq adapters | Tested with **fake SDK clients only**. Never called live. |
| OpenAI, Anthropic, Mistral, DeepSeek, xAI, Together adapters | Request and response handling tested against **mocked HTTP only**. The base URLs and request formats were written from memory of each provider's public docs and **have never been called live**. Check each with its "Save key" button (the app verifies the key) and a test message before relying on it. |
| PostgreSQL and the Alembic migration | Migration generated and checked on **SQLite only**. Not run on PostgreSQL. |
| Docker images and `docker compose up` | Written, **not built or run** in development |
| Reproducibility | Tested for seeded shuffling and cache replay on the stand-in setup. Live providers are not deterministic, so only cached replays are exactly repeatable. |
| File attachments | Backend tested (type checks by content, PDF and Word extraction, limits, per-user isolation, delivery to models). Browser-checked with a text file and an image against the stand-in servers. **Not tested with a real vision model**; which models read images is a name-based guess (see below). |

Run the opt-in real-provider tests yourself once you have keys; see "Testing" below.

## Quick start (local, no Docker)

Requirements: Python 3.12+, Node 22+.

```bash
# backend
cd backend
python -m venv ../.venv && source ../.venv/bin/activate
pip install -e ".[dev]"
cp ../.env.example ../.env   # leave the *_API_KEY lines empty: you add keys inside the app after signing up
export $(grep -v '^#' ../.env | xargs)   # or set variables however you prefer
DATABASE_URL=sqlite+aiosqlite:///./aimo.db alembic upgrade head
DATABASE_URL=sqlite+aiosqlite:///./aimo.db uvicorn app.main:app --port 8000

# frontend (second terminal)
cd frontend
npm install
npm run dev        # http://localhost:3000
```

Then open http://localhost:3000, **create an account**, and go to **Settings and API keys**: paste the key for each provider you have (each row links to where you get one), refresh the model list, set a price (with a source and date) for any model you want costed, and choose cheap-tier and strong-tier models under Orchestration.

For Ollama, run `ollama serve` and pull a model. The default `OLLAMA_BASE_URL` is `http://localhost:11434` outside Docker.

## Docker Compose

```bash
cp .env.example .env     # keep the *_API_KEY lines empty; users add keys in the app
docker compose up --build
```

Starts PostgreSQL, the backend (runs `alembic upgrade head` first) and the frontend on http://localhost:3000. `NEXT_PUBLIC_API_URL` is compiled into the frontend and must be the address the **browser** uses to reach the backend (default `http://localhost:8000`); rebuild after changing it. Ollama on the host is reached via `host.docker.internal`. This path is unverified (see status table).

## Configuration

All configuration is environment variables; see `.env.example`.

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://…` or `sqlite+aiosqlite:///…` |
| `APP_ENCRYPTION_KEY` | Fernet key that encrypts users' saved API keys. If empty, one is generated in `DATA_DIR/secret.key`. **Back it up**: losing it makes saved keys unreadable. |
| `DATA_DIR`, `ALLOW_REGISTRATION`, `COOKIE_SECURE`, `SESSION_DAYS` | Where datasets and the key file live; whether sign-up is open; HTTPS-only cookie (set true behind TLS); session length |
| `SERVER_KEYS_ENABLED`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `GROQ_API_KEY` | Optional shared server keys, used only if `SERVER_KEYS_ENABLED=true`. Normally leave empty: users add their own. Keys are never sent to the browser, logged, or stored in traces. |
| `OLLAMA_BASE_URL`, `OLLAMA_ENABLED`, `OPENROUTER_BASE_URL` | Server-level endpoints (users cannot set URLs: that would let them probe your network). `OLLAMA_ENABLED=false` hides the shared Ollama. |
| `CORS_ORIGINS` | Comma-separated allowed browser origins |
| `PROVIDER_TIMEOUT_SECONDS`, `PROVIDER_MAX_RETRIES` | Per-call timeout and bounded retries |
| `RATE_LIMIT_PER_MINUTE` | Per-client limit (in-process, single instance only) |
| `AUTO_CREATE_TABLES` | Dev convenience; production uses Alembic |

## How cost and honesty work

- Cost is calculated only when a price **with a source and date** is configured and the provider reported token counts. Otherwise it is shown as **Unavailable**; no price is ever invented and none ships by default.
- Cost kinds are kept apart: `estimated` (tokens × configured price, not billing data), `local_no_charge` (Ollama: no provider charge; hardware and electricity are not counted) and `unavailable`. There is no "billed" figure because providers' invoices are not read.
- A fallback (no strong model, budget limit, strong model failed) is never silent: it is a recorded warning and a trace event shown in Execution Details.
- Agreement detection compares answer strings (exact, normalized, or token-F1 at a threshold). It does not claim semantic equivalence.
- Chats have no ground truth, so no accuracy is ever shown for them. Accuracy appears only in experiments on labelled data.

## Auto router (automatic model selection)

Pick **Automatic: pick per message** under the message box. The router sorts the message into a category (code, math, translation, summarization, writing, analysis, short question, general) and a difficulty (low, medium, high) using **fixed keyword and length rules**. It is not a trained model, has not been benchmarked, and can misjudge. It then picks one model:

1. your rule for that category (Settings > Orchestration > Automatic model selection), if you set one;
2. otherwise the strong model for hard messages (or medium and hard, if you choose), else your first cheap model.

It never assumes which model is good at what; that is your choice. The analyzer sees only your latest message, not the history. The decision and the signals behind it appear in Execution details. If the chosen model fails, the other tier is tried and the fallback is recorded. It does not stream tokens (only Manual/Direct does). Its accuracy against your own data can be measured in Experiments like any other strategy.

## Phone app and hosting
The website is an installable web app (PWA) with a phone-sized layout; see `docs/MOBILE.md` for installing it and for deploying the backend (Render) and frontend (Vercel or similar). Tested locally only; never deployed to a real host.

## Known limitations

- Conversation history is flattened into a single prompt for every provider.
- Only the Direct strategy streams tokens. Orchestrated strategies stream trace events, then the final answer.
- `preferred_providers` orders the model pickers only; it does not affect routing.
- The rate limiter is per-process. Use a gateway for multi-instance deployments.
- Accounts are email and password only: no email verification, password reset, two-factor sign-in or encryption-key rotation. Login throttling and the rate limiter are per process.
- Self-consistency sampling (one model, several samples) is **not implemented**.
- Attachments: images (PNG, JPEG, GIF, WebP, up to 5 MB) go only to models that read images; a message with an image is **refused, not silently changed**, if a chosen model is known not to. Which models read images is a name-based guess, so "unknown" models are tried and may fail at the provider. PDFs (up to 200 pages), Word (.docx) and text or code files (up to 10 MB) are turned into text (first 60,000 characters each, 120,000 per message) and placed in the prompt. Scanned PDFs (no text layer) are rejected: there is no OCR. Files belong to the message they are sent with; later messages do not see them. A document can contain instructions aimed at the model (prompt injection), so treat answers about untrusted files with care. Limits: 5 files per message, 200 MB per user.

## Testing

```bash
cd backend && pytest                 # 194 tests, no network, no keys
cd backend && ruff check .
cd frontend && npm test && npm run typecheck && npm run lint
```

Live-provider tests are in `backend/tests/test_integration.py`. They are opt-in because they make real calls and may cost money:

```bash
cd backend
AIMO_RUN_INTEGRATION=1 AIMO_IT_GEMINI_MODEL=<id> AIMO_IT_GROQ_MODEL=<id> AIMO_IT_OPENROUTER_MODEL=<id> \
  pytest -m integration -v -rs
```

Each provider is tested only if configured (Ollama: reachable; it uses its first installed model unless `AIMO_IT_OLLAMA_MODEL` is set). Model ids are never guessed. **These tests have not been run against any real provider yet**, so the adapters stay unverified until you run them. (The one key-leak check ran here without network access, so it only shows the key is not echoed on a connection failure.)

## More

- [Architecture](docs/ARCHITECTURE.md)
- [API reference](docs/API.md)
- [Experiments and reproduction](docs/EXPERIMENTS.md)
- [Deployment](docs/DEPLOYMENT.md)

## Audit-gated DEO, hardness gate, tier health

- **Audit-gated DEO** needs no labels. Every escalation shows whether the strong model's answer differed from the cheap-tier vote; additionally a random share (`audit_rate`) of *accepted* answers is also sent to the strong model (this costs extra calls, and the user still gets the cheap answer). A pattern (for example `AA` for "both agree") is accepted only after enough observations with a low difference rate; patterns seen fewer than 5 times always escalate. It starts cautious and escalates a lot until it has learned. "Differs from the strong model" is not "wrong".
- **Hardness gate** escalates messages the fixed-rule classifier rates "high" even when the cheap models agree. The classifier is not a trained model.
- **Tier warnings** (Settings) flag same-developer cheap models, fewer than three, duplicates, and a strong model that is also a cheap model. They are name-based heuristics.
- **Paired comparison** (Experiments, tick two runs): exact McNemar test, paired bootstrap interval and the share of items A got wrong where B got right (the strong model's avoidable-error count when B is the strong model run directly). Offline: `python research/compare_exports.py a.json b.json`.
