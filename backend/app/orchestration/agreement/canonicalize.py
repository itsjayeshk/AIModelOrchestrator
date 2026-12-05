"""Answer canonicalization. Deterministic, modular, no model calls."""
from __future__ import annotations

import re
import string
from enum import Enum

_ARTICLES = re.compile(r"\b(a|an|the)\b")
_PUNCT = set(string.punctuation)
_NUM = re.compile(r"[-+]?\$?\d[\d,]*\.?\d*(?:e[-+]?\d+)?", re.IGNORECASE)
_OPTION = re.compile(r"^\W*\(?([A-Ha-h])\)?(?:[\.\):\s]|$)")
_YES = re.compile(r"^\W*(yes|true|correct)\b", re.IGNORECASE)
_NO = re.compile(r"^\W*(no|false|incorrect)\b", re.IGNORECASE)


class AnswerFormat(str, Enum):
    FREE = "free"          # normalized free text
    NUMERIC = "numeric"
    OPTION = "option"      # A/B/C/D
    YES_NO = "yes_no"
    LABEL = "label"        # first label from a known set mentioned
    AUTO = "auto"          # yes/no, option letter, or number if short; else free text


def normalize_text(text: str) -> str:
    """SQuAD-style: lowercase, strip punctuation and articles, collapse whitespace."""
    t = text.lower()
    t = "".join(ch for ch in t if ch not in _PUNCT)
    t = _ARTICLES.sub(" ", t)
    return " ".join(t.split())


def extract_number(text: str) -> str | None:
    m = _NUM.search(text)
    if not m:
        return None
    raw = m.group(0).replace(",", "").replace("$", "")
    try:
        val = float(raw)
    except ValueError:
        return None
    return str(int(val)) if val == int(val) else repr(round(val, 10))


def extract_option(text: str) -> str | None:
    m = _OPTION.match(text.strip())
    return m.group(1).upper() if m else None


def extract_yes_no(text: str) -> str | None:
    if _YES.match(text.strip()):
        return "yes"
    if _NO.match(text.strip()):
        return "no"
    return None


def extract_label(text: str, labels: list[str]) -> str | None:
    """First label (from `labels`) mentioned in the text, by position."""
    low = text.lower()
    best: tuple[int, str] | None = None
    for lab in labels:
        m = re.search(rf"\b{re.escape(lab.lower())}\b", low)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), lab.lower())
    return best[1] if best else None


def canonicalize(text: str, fmt: AnswerFormat = AnswerFormat.FREE, labels: list[str] | None = None,
                 auto_max_words: int = 12) -> str:
    """Return a canonical form. Falls back to normalized text when extraction fails."""
    text = text or ""
    if fmt == AnswerFormat.NUMERIC:
        return extract_number(text) or normalize_text(text)
    if fmt == AnswerFormat.OPTION:
        return extract_option(text) or normalize_text(text)
    if fmt == AnswerFormat.YES_NO:
        return extract_yes_no(text) or normalize_text(text)
    if fmt == AnswerFormat.LABEL:
        return (extract_label(text, labels or []) if labels else None) or normalize_text(text)
    if fmt == AnswerFormat.AUTO and len(text.split()) <= auto_max_words:
        for fn in (extract_yes_no, extract_option):
            v = fn(text)
            if v:
                return v
        if extract_number(text) and len(normalize_text(text).split()) <= 3:
            return extract_number(text)  # type: ignore[return-value]
    return normalize_text(text)
