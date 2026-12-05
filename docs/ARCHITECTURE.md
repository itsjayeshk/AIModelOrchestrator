# Architecture

```
Browser (Next.js)  ──HTTP/SSE──▶  FastAPI  ──▶  Orchestrator ──▶ Provider adapters ─▶ Gemini / OpenRouter / Groq / Ollama
                                     │               │
                                     └──── SQLAlchemy ──▶ PostgreSQL (SQLite for dev/tests)
```

Provider keys are entered by each user, stored encrypted per account, and used only by the backend. The browser never receives a key back and talks to the backend only.

## Backend (`backend/app`)

- `providers/`: one adapter per provider behind a common interface (`generate`, `stream`, `list_models`, `health_check`). The base class applies the timeout, bounded exponential-backoff retries and latency measurement, and maps failures to a `CallStatus`. Token usage is `None` when a provider does not report it.
- `registry/`, `costing/`: the model registry (tier, pricing). A price requires a source and a verified-on date. `estimate_cost` returns a cost only when price and token usage are both present.
- `orchestration/`: `engine.py` runs a strategy through an `ExecutionContext` that records trace events and model calls and enforces budgets (`max_model_calls`, `max_cost_usd`). `strategies/` holds Direct, Unanimous, Majority, Progressive, Calibrated, Audit-gated and Always Ensemble; new ones register through `register()`. `agreement/` canonicalizes answers (text, number, option, yes/no, label) and clusters them greedily.
- `services/`: accounts (`auth.py`: scrypt passwords, server-side sessions), per-user keys (`keys.py`, `core/crypto.py`: Fernet), tier-health heuristics, persistence of outcomes and traces; user settings and registry storage.
- `experiments/`: dataset ingestion (content-addressed), metrics (Wilson intervals, AUROC, macro precision/recall/F1, routing precision/recall), a response cache for replay, calibration tables, the runner and the job service.
- `api/`: REST and SSE routes. `core/`: config, structured logging with secret redaction, rate limiting, UTC timestamp helper.

## Strategy summary

| Strategy | Behaviour |
|---|---|
| Direct | One model, no fallback (baseline) |
| Unanimous | Ask all cheap models; accept only if all agree, else escalate |
| Majority | Accept if the top agreeing share ≥ τ with no tie, else escalate |
| Progressive | Ask two; if they disagree ask a third; accept a 2-of-3 majority, else escalate |
| Calibrated | Per-agreement-pattern table from labelled data: accept when (strong accuracy − vote accuracy) ≤ λ × strong cost |
| Audit-gated | Label-free. Learns per-pattern how often the strong model's answer differs from the cheap vote (every escalation, plus a random share of accepted answers). Accepts a pattern after ≥ N observations with ≤ 2% difference; patterns seen < 5 times always escalate |
| Always ensemble | Ask everyone, return the plurality (baseline) |
| Auto router | Classify the latest message with fixed rules (`orchestration/router.py`), then call one model: the user's rule for the category, else strong for hard messages / first cheap model otherwise. Visible fallback to the other tier on failure. |

Ties go to the first cluster in model order. Escalation falls back visibly when there is no strong model, a budget would be exceeded, or the strong model fails.

## Data model

Conversations → messages → execution trace (events and model calls). Experiments → per-item results. Calibration patterns. Response cache. Seed data is non-sensitive metadata only (provider and strategy rows).

## Frontend (`frontend/src`)

Next.js App Router. `lib/api.ts` is the typed client and SSE reader; `lib/trace.ts` turns stored trace events into timeline lines (nothing inferred). Design tokens are CSS variables in `app/globals.css`; light by default, dark via `data-theme`.

## Providers and attachments
- `providers/openai_compat.py`: one adapter configured by `SPECS` for OpenAI, Mistral, DeepSeek, xAI and Together (fixed base URLs, never user-supplied, so a pasted value cannot redirect a key). `providers/anthropic.py` speaks Anthropic's Messages API. Keys are per user only.
- `services/attachments.py`: uploads are classified from their bytes, stored under the user's data directory, and text is extracted at upload time (pypdf for PDFs, zip and XML for .docx). Documents become a delimited block prepended to that message's prompt; images travel as `GenerateRequest.images` and each adapter encodes them in its own wire format.
- `providers/capabilities.py::image_support` is a name-based heuristic returning yes / no / unknown. Only "no" blocks a request, and it fails visibly (HTTP 422 before any call, or a failed member call in a run), never by silently dropping the image.
- Attachments are a product feature, not part of the paper's method: the DEO experiments are text-only and the cache key includes image hashes only when images are present.
