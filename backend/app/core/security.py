"""CSRF defence for cookie sessions: every state-changing API request must carry a custom header.
Browsers only send custom headers cross-origin after a CORS preflight, which only the configured
frontend origin passes; combined with SameSite cookies this blocks cross-site request forgery."""
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

SAFE = {"GET", "HEAD", "OPTIONS"}
HEADER, VALUE = "x-requested-with", "aimo"


class CSRFHeaderMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.method not in SAFE and request.url.path.startswith("/api/") \
                and request.headers.get(HEADER) != VALUE:
            return JSONResponse({"detail": "Missing required request header"}, status_code=403)
        return await call_next(request)
