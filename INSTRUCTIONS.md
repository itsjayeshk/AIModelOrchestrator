# How to make AI Model Orchestrator work (step by step)

Read this top to bottom. No prior knowledge needed. Pick **Option A** (easiest, no Docker) or **Option B** (Docker).

## What you need installed first
- **Python 3.12 or newer**: check with `python --version` (or `python3 --version`)
- **Node.js 22 or newer**: check with `node --version`
- **At least one AI provider** (you need only ONE to start). You add the key **inside the app** after signing up, not in a file:
  - **Google Gemini** (free tier): aistudio.google.com/apikey
  - **Groq** (free tier): console.groq.com/keys
  - **OpenRouter** (some free models, paid ones need credits): openrouter.ai/keys
  - **Ollama** (free, runs on your computer, no key): install from ollama.com, run `ollama pull llama3.2` (or any model), then `ollama serve`.

Keep keys private. Paste them only into the app's key boxes, never into a chat, a screenshot or a public repository.

---

## Option A: run without Docker

### 1. Unzip and open a terminal in the project folder
You should see the folders `backend`, `frontend`, `docs` and the file `.env.example`.

### 2. Create your settings file
Copy `.env.example` to a new file called `.env` (same folder as `.env.example`) and open it in a text editor. The defaults already work for a local run (SQLite database file, Ollama on `localhost`). **Leave the `*_API_KEY` lines empty**: each person adds their own keys in the app. **Do not** point `DATABASE_URL` at `postgres`; that name only exists inside Docker (it causes "getaddrinfo failed").

### 3. Start the backend (terminal 1)
Mac/Linux:
```
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
cp ../.env .env
alembic upgrade head
uvicorn app.main:app --port 8000
```
Windows (PowerShell). If a virtual environment is already active (your prompt starts with `(.venv)`), skip the `python -m venv` line; running it again gives an "Unable to copy venvlauncher.exe" message that you can ignore:
```
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .
copy ..\.env .env
alembic upgrade head
uvicorn app.main:app --port 8000
```
If you upgraded from an earlier version, delete the old `aimo.db` file first (and, with Docker, run `docker compose down -v` once so the database starts fresh; also delete any older files in `backend/migrations/versions/` if you unzipped over an old folder, leaving only the one in this zip) (the schema changed and there is no data migration). The first start creates `data/secret.key`, which encrypts saved API keys: **back it up** (or set `APP_ENCRYPTION_KEY`).

Check it: open http://localhost:8000/health in a browser. You should see a small "ok" response. Leave this terminal running.

### 4. Start the frontend (terminal 2)
```
cd frontend
npm install
npm run dev
```
Open **http://localhost:3000**.

### 5. First-time setup in the app
1. Open http://localhost:3000. You land on the sign-in page: click **Create an account** (email and a password of at least 10 characters). Your chats, settings and keys belong to this account.
2. Click **Settings and API keys**. For each provider you have, click **Get a key** to open the provider's site, create a key, paste it in the box and click **Save key**. The app checks it with the provider, saves it **encrypted to your account** and shows only its last four characters afterwards. You will not need to enter it again, even after signing out or on another device. Providers: Gemini, OpenRouter, Groq, OpenAI, Anthropic, Mistral, DeepSeek, xAI and Together AI (each has a **Get a key** link) plus local Ollama. Only models from providers you added keys for are shown to you. Click **Refresh model lists** if a list looks empty (Ollama needs this once).
3. Under **Orchestration**, choose at least **two cheap-tier models** and **one strong-tier model** (needed for the DEO strategies). They can be from the same provider.
4. Optional: set a **price** for a model, with a source and date, if you want cost shown. Without a price, cost shows "Unavailable". That is intentional; prices are never invented.
5. Go back to chat, pick a model and a strategy under the message box, and send a message.

**Newer options (all in Settings > Orchestration):** *Audit-gated DEO* learns, with no labels, which agreement patterns are safe to accept (it escalates a lot at first, then less); the *hardness gate* sends hard-looking questions to the strong model even when the cheap ones agree; *tier warnings* tell you when your cheap models are from the same developer or too few. In **Experiments**, tick two finished runs on the same dataset to get a paired statistical comparison.

**Images and files:** click the paperclip in the message box (or drag files in, or paste an image). Images go to models that can see them; PDF, Word and text files are read as text and sent along with your question. Files only apply to the message you send them with. Scanned PDFs are not supported. Do not attach files you do not want a model provider to receive: they are sent to whichever provider you chose.

**Manual or automatic model choice:** under the message box, the first dropdown has *Manual: I choose the model* (then pick a model next to it) and *Automatic: pick per message* (the app reads each message and picks a model for you). For Automatic, set at least one cheap or strong model in Settings. Optionally, in Settings > Orchestration > *Automatic model selection*, assign a model to a category (for example Code). The automatic picker uses simple fixed rules, not AI, so it can guess wrong; Execution details shows why it chose.

Quick test of the idea: choose **Unanimous DEO**, ask a factual question, then open **Execution details** under the answer to see which models ran, whether they agreed, and whether a stronger model was called.

---

## Option B: Docker Compose
1. Install Docker Desktop.
2. Copy `.env.example` to `.env` (keep the `*_API_KEY` lines empty; you add keys in the app). Optionally set `APP_ENCRYPTION_KEY` (see the comment in that file) and back it up.
3. Run: `docker compose up --build`
4. Open http://localhost:3000.

Ollama on your computer is reached from Docker automatically via `host.docker.internal`. Docker setup was written but **not tested** by the author; if it fails, use Option A and tell whoever helps you the error text.

---

## Running experiments
1. Open **Experiments**.
2. Upload a dataset (JSONL or CSV). Each row needs a question (`question`, `query`, `prompt`, `input` or `text`) and, for accuracy, an answer (`answer`, `gold`, `label` or `target`). Example JSONL line:
   `{"question": "Capital of France?", "answer": "Paris"}`
3. Choose strategies, models, a seed, and a limit or budget. **Experiments make real model calls and can cost money** on paid providers. Start with a small limit.
4. Open a run to see accuracy, cost per query, escalation rate, latency. Export CSV or JSON.
Details: `docs/EXPERIMENTS.md`.

---

## Running the tests (optional)
Backend (no network or keys needed):
```
cd backend
pip install -e ".[dev]"
pytest
```
Frontend:
```
cd frontend
npm test
```
Real-provider tests (optional, may cost money): see the "Testing" section in `README.md`.

---

## Troubleshooting
| Problem | Fix |
|---|---|
| `getaddrinfo failed` when starting the backend | `DATABASE_URL` in `backend/.env` points at `postgres` (Docker only). Set it to `sqlite+aiosqlite:///./aimo.db`, or copy a fresh `.env.example`. |
| OpenRouter error "requires more credits, or fewer max_tokens" (HTTP 402) | Your OpenRouter balance is too low for that model. Add credits at openrouter.ai/settings/credits, pick a cheaper model, and/or lower Settings > Orchestration > *Maximum answer length*. |
| Page says it cannot reach the backend | Backend not running, or wrong address. Start it (step 3). If it runs on another address, set `NEXT_PUBLIC_API_URL` in `frontend/.env.local` and restart `npm run dev`. |
| Browser console shows a CORS error | Make sure `CORS_ORIGINS` in `.env` includes `http://localhost:3000`, then restart the backend. |
| Provider shows no key / "No API key added yet" | Add your key in Settings and API keys. No restart needed. |
| Redirected to the sign-in page again and again | Cookies blocked, or the frontend and backend are on different sites. Use `http://localhost:3000` with the backend on `localhost:8000`, and keep `CORS_ORIGINS` exact. |
| "The stored key can no longer be decrypted" | `data/secret.key` or `APP_ENCRYPTION_KEY` changed or was lost. Add the key again in Settings. |
| Too many failed sign-in attempts | Wait 15 minutes, or restart the backend. |
| Ollama "not reachable" | Run `ollama serve`. Check `OLLAMA_BASE_URL`. |
| "needs at least two cheap-tier models" | Choose them under Settings > Orchestration. |
| "Escalation needs a strong-tier model" | Choose a strong model in Settings > Orchestration. |
| Cost shows "Unavailable" | No price set for that model, or the provider did not report token counts. Expected behaviour. |
| `pip install` fails on Python version | Install Python 3.12+. |
| `alembic` not found | Activate the virtual environment first (step 3). |
| Rate limit message | Raise `RATE_LIMIT_PER_MINUTE` in `.env`. |
| Cannot create an account | `ALLOW_REGISTRATION=false` closes sign-up. Set it back to true. |

## Keep your keys safe
Never paste a `.env` file or the output of `docker compose config` into a chat, issue or screenshot: it prints your real keys. If a key has been shown anywhere, revoke it in the provider's console and create a new one.

## Honest status
The code has been tested with 194 backend tests, 24 frontend tests, and browser runs (including two accounts side by side) against **fake stand-in provider servers**. It has **not** been run against real Gemini, Groq, OpenRouter or Ollama, nor on PostgreSQL or in Docker. The newer providers (OpenAI, Anthropic, Mistral, DeepSeek, xAI, Together) and image input are likewise tested only against mocks. If something breaks with a real provider, that is the most likely place; the error shown in the app and the backend terminal will say why. Self-consistency sampling is not implemented. Attachments have not been tried with a real vision model. Accounts are email and password only (no email verification or password reset) and have not been independently security-reviewed: put the app behind HTTPS (`COOKIE_SECURE=true`) before exposing it to the internet.

More: `README.md`, `docs/ARCHITECTURE.md`, `docs/API.md`, `docs/DEPLOYMENT.md`.
