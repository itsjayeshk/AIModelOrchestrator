"""Query analysis and route selection for the Auto router strategy.

This is a fixed, rule-based heuristic. It is NOT a trained model and has not been benchmarked: it reads
only the wording of the message (length, keywords, code, numbers) and can misjudge. Every decision it
makes is recorded with the signals that led to it, so it can be inspected and corrected.

It never assumes what a particular model is good at. Which model handles which category is the user's
choice (routing rules); without a rule it falls back to the user's own cheap/strong tiers.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.orchestration.types import ModelRef, OrchestrationConfig

CATEGORIES: dict[str, tuple[str, str]] = {
    "code": ("Code", "Programming, debugging, SQL, regular expressions, code blocks."),
    "math": ("Math", "Calculations, equations, probability, numeric problems."),
    "translation": ("Translation", "Asks to translate text."),
    "summarization": ("Summarization", "Asks to summarize or shorten text."),
    "creative": ("Writing", "Stories, poems, emails, speeches, brainstorming."),
    "reasoning": ("Analysis", "Explanations, comparisons, trade-offs, step-by-step reasoning."),
    "factual": ("Short question", "A short who/what/when/where question."),
    "general": ("General", "Anything that matches no other category."),
}
COMPLEXITIES = ("low", "medium", "high")

_RE = lambda p: re.compile(p, re.IGNORECASE)  # noqa: E731
_CODE = _RE(r"```|\b(def|function|const|elif|printf|println|console\.log|traceback|stack ?trace|segfault|"
            r"python|javascript|typescript|java|c\+\+|rust|golang|sql|html|css|regex|bash|dockerfile|"
            r"compile[rd]?|debug|refactor|unit test|exception|syntax error)\b|\bSELECT\b.+\bFROM\b")
_MATH = _RE(r"\d\s*[-+*/^=×÷]\s*\d|\b(solve|calculate|compute|equation|integral|derivative|probability|"
            r"percent(age)?|prime|factorial|matrix|algebra|geometry|sum of|how many|square root)\b")
_TRANSLATE = _RE(r"\btranslate\b|\btranslation of\b")
_SUMMARY = _RE(r"\b(summari[sz]e|summary of|tl;?dr|key points|shorten this|condense)\b")
_CREATIVE = _RE(r"\b(write|draft|compose)\b.{0,40}\b(story|poem|song|essay|email|letter|speech|post|"
                r"caption|slogan|blog|script)\b|\b(brainstorm|lyrics|haiku|limerick)\b")
_REASONING = _RE(r"\b(why|explain|compare|contrast|analy[sz]e|pros and cons|trade-?offs?|step by step|"
                 r"prove|evaluate|justify|difference between|should i|implications?|critique)\b")
_FACT_START = _RE(r"^\s*(who|what|when|where|which|is|are|was|were|does|do|did|name|how (old|tall|far|much))\b")
_HARD_WORDS = _RE(r"\b(step by step|prove|derive|in depth|in detail|detailed|comprehensive|architecture|"
                  r"trade-?offs?|optimi[sz]e|rigorous|edge cases|from scratch|end to end)\b")
_LIST_ITEM = re.compile(r"^\s*(\d+[.)]|[-*•])\s+", re.MULTILINE)


@dataclass(frozen=True)
class QueryAnalysis:
    category: str
    complexity: str           # low | medium | high
    signals: list[str] = field(default_factory=list)
    words: int = 0


def analyze_query(text: str) -> QueryAnalysis:
    t = text.strip()
    words = len(t.split())
    signals: list[str] = []

    if _CODE.search(t):
        cat = "code"
    elif _TRANSLATE.search(t):
        cat = "translation"
    elif _SUMMARY.search(t):
        cat = "summarization"
    elif _MATH.search(t):
        cat = "math"
    elif _CREATIVE.search(t):
        cat = "creative"
    elif _REASONING.search(t):
        cat = "reasoning"
    elif words <= 14 and _FACT_START.search(t):
        cat = "factual"
    else:
        cat = "general"
    signals.append(f"category rule matched: {cat}")

    score = 0
    if words > 150:
        score += 2
        signals.append(f"long message ({words} words)")
    elif words > 60:
        score += 1
        signals.append(f"medium-length message ({words} words)")
    if "```" in t:
        score += 1
        signals.append("contains a code block")
    if t.count("?") >= 2 or len(_LIST_ITEM.findall(t)) >= 3:
        score += 1
        signals.append("several questions or list items")
    if _HARD_WORDS.search(t):
        score += 2
        signals.append("asks for depth or rigor")
    if cat in ("math", "reasoning"):
        score += 1
        signals.append(f"{cat} tasks are treated as harder")
    if cat in ("factual", "translation") and words <= 30:
        score = max(0, score - 1)

    complexity = "high" if score >= 3 else "medium" if score >= 1 else "low"
    return QueryAnalysis(cat, complexity, signals, words)


@dataclass(frozen=True)
class Route:
    primary: ModelRef
    reason: str
    fallback: ModelRef | None = None


class RoutingError(ValueError):
    """No model is available to route to (user-fixable configuration problem)."""


def choose_route(a: QueryAnalysis, cfg: OrchestrationConfig) -> Route:
    cheap = cfg.cheap_models[0] if cfg.cheap_models else None
    strong = cfg.strong_model
    if cheap is None and strong is None:
        raise RoutingError("Auto router needs at least one cheap-tier or strong-tier model in Settings.")

    rule = cfg.routing_rules.get(a.category)
    wants_strong = a.complexity == "high" or (a.complexity == "medium" and cfg.router_strong_from == "medium")

    if rule is not None:
        primary, reason = rule, f"your rule for '{a.category}' messages"
    elif wants_strong and strong is not None:
        primary, reason = strong, f"{a.complexity} complexity: using the strong model"
    elif cheap is not None:
        primary = cheap
        reason = f"{a.complexity} complexity: using the first cheap model"
        if wants_strong:
            reason += " (no strong model is configured)"
    else:
        primary, reason = strong, "only a strong model is configured"  # type: ignore[assignment]

    alt = strong if primary != strong else cheap
    fallback = alt if alt is not None and alt != primary else None
    return Route(primary, reason, fallback)
