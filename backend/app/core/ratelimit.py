"""In-process sliding-window rate limiter (per client IP). Single-instance deployments only;
a multi-instance deployment should move this to a shared store."""
from __future__ import annotations

import time
from collections import defaultdict, deque

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, per_minute: int, prefixes: tuple[str, ...] = ("/api/",)):
        super().__init__(app)
        self.per_minute = per_minute
        self.prefixes = prefixes
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    async def dispatch(self, request: Request, call_next):
        if not request.url.path.startswith(self.prefixes):
            return await call_next(request)
        ip = request.client.host if request.client else "unknown"
        now = time.monotonic()
        q = self._hits[ip]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_minute:
            retry = max(1, int(60 - (now - q[0])))
            return JSONResponse({"error": "Rate limit exceeded"}, status_code=429,
                                headers={"Retry-After": str(retry)})
        q.append(now)
        return await call_next(request)
