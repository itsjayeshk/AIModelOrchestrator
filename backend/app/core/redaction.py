"""Secret redaction for logs, traces and error messages."""
import re

_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),          # Google API keys
    re.compile(r"sk-or-[0-9A-Za-z_\-]{10,}"),        # OpenRouter
    re.compile(r"gsk_[0-9A-Za-z]{10,}"),             # Groq
    re.compile(r"(?i)bearer\s+[0-9A-Za-z._\-]{8,}"),
    re.compile(r"(?i)(api[_-]?key|authorization|x-goog-api-key)(\"?\s*[:=]\s*\"?)[^\s\",}]+"),
]
REDACTED = "[REDACTED]"


def redact(text: str) -> str:
    out = text
    for p in _PATTERNS[:-1]:
        out = p.sub(REDACTED, out)
    return _PATTERNS[-1].sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", out)


def redact_mapping(data: dict) -> dict:
    """Recursively redact string values and sensitive keys."""
    sensitive = {"api_key", "authorization", "x-goog-api-key", "apikey"}
    result: dict = {}
    for k, v in data.items():
        if k.lower() in sensitive:
            result[k] = REDACTED
        elif isinstance(v, dict):
            result[k] = redact_mapping(v)
        elif isinstance(v, str):
            result[k] = redact(v)
        else:
            result[k] = v
    return result
