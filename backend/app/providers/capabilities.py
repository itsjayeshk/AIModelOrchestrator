"""Best-effort knowledge of which models accept images. Name-based: providers do not report this uniformly,
so the answer is one of "yes", "no" (confident) or "unknown". Only "no" blocks an image; "unknown" is tried
and any provider error is shown as is."""
from __future__ import annotations


def _any(s: str, needles: tuple[str, ...]) -> bool:
    return any(n in s for n in needles)


def image_support(provider: str, model_id: str) -> str:
    mid = model_id.lower()
    if provider == "openrouter" and "/" in mid:
        vendor, _, mid = mid.partition("/")
        provider = {"openai": "openai", "anthropic": "anthropic", "google": "gemini", "mistralai": "mistral",
                    "x-ai": "xai", "deepseek": "deepseek", "meta-llama": "together"}.get(vendor, "openrouter")
    if "vision" in mid or "-vl" in mid or "llava" in mid:
        return "yes"
    if provider == "deepseek":
        return "no"
    if provider == "gemini":
        return "yes" if mid.startswith("gemini") else "unknown"
    if provider == "anthropic":
        return "no" if _any(mid, ("claude-2", "claude-instant")) else "yes"
    if provider == "openai":
        if _any(mid, ("gpt-3.5", "gpt-4-0314", "gpt-4-0613", "davinci", "o1-mini", "o1-preview")):
            return "no"
        return "yes" if _any(mid, ("gpt-4o", "gpt-4.1", "gpt-4.5", "gpt-5", "gpt-4-turbo", "o1", "o3", "o4")) else "unknown"
    if provider == "mistral":
        if "ministral" in mid:
            return "unknown"
        if _any(mid, ("codestral", "embed")):
            return "no"
        return "yes" if _any(mid, ("pixtral", "mistral-medium")) else "unknown"
    if provider == "xai":
        return "yes" if _any(mid, ("grok-4", "grok-2-vision")) else "unknown"
    if provider in ("groq", "together"):
        if _any(mid, ("llama-4", "qwen2.5-vl", "qwen2-vl")):
            return "yes"
        return "no" if _any(mid, ("llama-3.1", "llama-3.3", "llama3-", "gemma2", "mixtral", "whisper")) else "unknown"
    if provider == "ollama":
        return "yes" if _any(mid, ("llava", "bakllava", "minicpm-v", "moondream", "gemma3", "qwen2.5vl",
                                    "llama4", "mistral-small3")) else "unknown"
    return "unknown"
