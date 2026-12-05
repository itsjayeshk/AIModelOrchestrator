# Deployment

1. Provide secrets as environment variables or your platform's secret store; never commit `.env`.
2. Use PostgreSQL: `DATABASE_URL=postgresql+asyncpg://…`, `AUTO_CREATE_TABLES=false`, and run `alembic upgrade head` on release. (The migration has only been run on SQLite so far; test it on a staging database first.)
3. Set `CORS_ORIGINS` to the exact frontend origin(s). Sign-in uses a cookie, so the frontend and backend should share a site (same registrable domain, for example `app.example.com` and `api.example.com`).
4. Build the frontend with `NEXT_PUBLIC_API_URL` set to the public backend URL.
5. Put both behind TLS and set `COOKIE_SECURE=true`. Without HTTPS the session cookie is sent in clear text.
6. **Accounts and keys.** The app has email/password accounts. Each user stores their own provider keys, encrypted with a Fernet key.
   - Set `APP_ENCRYPTION_KEY` explicitly in production and back it up. If unset, the backend generates `DATA_DIR/secret.key` on first start; losing that file (or the key) makes every saved API key unreadable and users must add them again. Keep `DATA_DIR` on a persistent volume (Docker Compose does this with `appdata`).
   - Rotating the key is not implemented.
   - `ALLOW_REGISTRATION=false` closes sign-up once your people have accounts. There is no email verification and no password reset yet.
   - `SERVER_KEYS_ENABLED=true` shares the `*_API_KEY` environment keys with every account. Leave it off unless that is what you want.
   - `OLLAMA_ENABLED=true` lets every account use the Ollama at `OLLAMA_BASE_URL`. On a public server, turn it off unless that is intended.
7. Login throttling (5 failures per client and email per 15 minutes) and the API rate limiter are per process. Run one backend instance or throttle at the gateway.
8. State-changing requests must carry the header `X-Requested-With: aimo` (the bundled frontend does); this is the CSRF defence together with `SameSite=Lax`.
9. Health: `GET /health`. Logs are structured JSON with secrets redacted.
10. Disable proxy buffering for `/api/chat/stream` (the backend sends `X-Accel-Buffering: no`).
