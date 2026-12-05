# Phone app (installable web app) and hosting

The mobile app is the website itself, made installable (a PWA): on Android (Chrome) use **Install app** / **Add to Home screen**; on iPhone (Safari) use **Share > Add to Home Screen**. It opens full-screen with its own icon. It is **not** an App Store or Play Store app, and it needs an internet connection: chats, keys and uploads always go to the server (the service worker never caches `/api/`).

## Why a proxy
A phone only keeps the sign-in cookie if the page and the API look like one site. If the frontend is on `*.vercel.app` and the API on `*.onrender.com`, iPhones block that cookie. So the frontend server **forwards `/api/*` to the backend** and the browser only ever talks to the frontend's address. This is set up with two frontend build variables:

| Variable | Value |
|---|---|
| `NEXT_PUBLIC_API_URL` | `/` (same origin) |
| `BACKEND_URL` | your backend's public URL, e.g. `https://aimo-backend.onrender.com` |

Alternative with no proxy: put both on subdomains of one domain you own (`app.example.com`, `api.example.com`) and set `NEXT_PUBLIC_API_URL=https://api.example.com`, `CORS_ORIGINS=https://app.example.com`, `COOKIE_SECURE=true`.

## Steps
1. **Generate an encryption key** (it protects users' saved API keys; losing it makes them unreadable, so back it up):
   `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
2. **Backend on Render:** push the project to GitHub, create a Blueprint from `render.yaml` (or a Docker web service with root `backend`). Set `APP_ENCRYPTION_KEY` and `CORS_ORIGINS`. The container runs the database migration on start and listens on Render's `PORT`.
3. **Frontend:** deploy the `frontend` folder (Vercel: root directory `frontend`; or Render/Docker using `frontend/Dockerfile` with build args `NEXT_PUBLIC_API_URL=/` and `BACKEND_URL=...`). Set the two variables above **before building** (they are baked in at build time).
4. Open the frontend URL on your phone, create an account, add your own API keys in Settings, then install the app.

## Things to know (not tested on real hosting)
- Everything here was tested **locally**: the proxy, streaming through it, an image upload, the install files and a phone-sized browser. Nothing has been deployed to Render or Vercel by me. In particular, check on your host that (a) streamed answers arrive word by word, (b) uploads up to 10 MB go through, and (c) a long ensemble answer is not cut off. Some hosts limit proxied request size or duration; if so, use the subdomain option above or a host without that limit.
- **Free Render web services have no persistent disk.** Uploaded files are stored on disk and are lost on restart. Chats and keys live in the database and survive. `APP_ENCRYPTION_KEY` must be set, or saved keys become unreadable after a restart.
- The first request after idle can take tens of seconds on a free plan.
- You are putting an app that stores people's provider API keys on the internet. Use HTTPS only, keep `ALLOW_REGISTRATION=false` if it is just for you, and note the app has not been independently security-reviewed.
- Ollama (local models) does not work from a hosted backend.
