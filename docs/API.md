# API reference

All routes are under `/api`. Interactive OpenAPI docs: `GET /docs` on the backend. Errors are JSON `{ "detail": ... }`; internal errors return a generic message and are logged server-side with secrets redacted. `GET /health` is the unprefixed health check.

## Accounts and keys
Every route except `/auth/*` and `/health` needs a signed-in session (cookie `aimo_session`, httpOnly). Unsafe methods need the header `X-Requested-With: aimo`. Everything below is scoped to the signed-in user.
- `GET /auth/config`, `POST /auth/register`, `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`
- `POST /auth/password` `{current_password, new_password}`, `POST /auth/delete-account` `{password}`
- `GET /keys`: per provider: label, `key_url` (where to get a key), `source` (`user`|`server`|`shared`|`none`), masked `hint`, `status`. Keys are write-only.
- `PUT /keys/{provider}` `{api_key}`: checked with the provider before saving (422 if rejected, 502 if it cannot be verified), stored encrypted, models discovered. `POST /keys/{provider}/check`, `DELETE /keys/{provider}`

## Attachments
- `POST /attachments` (multipart field `file`): type is decided from the file's bytes, not its name. Returns `{id, filename, mime, kind: image|document, size, chars, truncated}`; 422 with a reason if refused (binary, SVG, empty, too large, scanned PDF, quota).
- `GET /attachments/{id}/content`: images only, owner only (404 otherwise), `nosniff` and a sandboxing CSP. `DELETE /attachments/{id}`: unsent files only (409 once sent).
- Limits: image 5 MB, document 10 MB, 5 per message, 200 MB per user; document text cut at 60,000 characters (120,000 per message).

## Chat
- `POST /chat/stream`: body `{message, conversation_id?, strategy?, direct_model?, attachment_ids?}`. Images to a model known not to read them give 422 naming the models. `GET /conversations/{id}` includes each message's `attachments`. `GET /models` includes `images`: `yes`, `no` or `unknown`. Server-Sent Events: `meta`, `trace`, `delta` (Direct only), `final`, `error`. Disconnecting cancels the run.

## Conversations
- `GET /conversations?q=`, `GET /conversations/{id}`, `PATCH /conversations/{id}`, `DELETE /conversations/{id}`
- `DELETE /conversations/{id}/messages/from/{message_id}`: delete a message and all later ones (used by edit-and-resend and regenerate)
- `GET /traces/{trace_id}`

## Providers, models, settings
- `GET /providers`: configured/reachable status per provider. `GET /providers/{name}/models`
- `GET /strategies`, `GET /routing/categories`, `GET /models`, `POST /models/refresh`
- `PUT /models/{provider}/{model_id}/price`: requires a source and verified-on date
- `GET|PUT /settings`: cheap/strong tiers, default strategy, thresholds, budgets, `routing_rules` (category to model) and `router_strong_from` (`medium`|`high`) for the Auto router
- `GET /tier-health`: heuristic warnings about the saved tiers. `GET /audit`: label-free audit counts per agreement pattern (Audit-gated DEO)
- `GET /metrics`: aggregates from stored execution records only

## Experiments
- `POST /datasets` `{name, format: jsonl|csv|json, content}`, `GET /datasets`, `GET /datasets/{sha}`
- `POST /experiments`, `GET /experiments`, `GET /experiments/{id}`, `GET /experiments/{id}/results`
- `GET /experiments/{id}/export?format=csv|json`, `POST /experiments/{id}/cancel`, `DELETE /experiments/{id}`
- `GET /compare-experiments?a=&b=&seed=`: paired comparison of two runs on the same dataset (exact McNemar, paired bootstrap CI, regret, cost)
- `POST /calibrations` (202), `GET /calibrations/{sha}`
