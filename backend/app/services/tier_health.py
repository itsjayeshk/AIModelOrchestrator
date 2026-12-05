"""Static checks on a model-tier configuration, drawn from the caveats of the DEO paper.

These are heuristics over model names, not measurements: they flag setups where agreement is a weaker
signal than it looks. They never block a request.
"""
from __future__ import annotations

from app.orchestration.types import ModelRef

# Substring of the model id -> developer family. Best-effort and deliberately small; unknown models
# are simply not grouped (no warning) rather than guessed.
FAMILIES = (
    ("gemini", "Google"), ("gemma", "Google"), ("llama", "Meta"), ("qwen", "Alibaba"),
    ("mistral", "Mistral"), ("mixtral", "Mistral"), ("deepseek", "DeepSeek"), ("claude", "Anthropic"),
    ("gpt", "OpenAI"), ("phi", "Microsoft"), ("grok", "xAI"), ("command", "Cohere"),
)


def family_of(ref: ModelRef) -> str | None:
    ident = ref.model_id.lower()
    for needle, fam in FAMILIES:
        if needle in ident:
            return fam
    return None


def tier_warnings(cheap: list[ModelRef], strong: ModelRef | None) -> list[dict]:
    out: list[dict] = []

    def add(code: str, message: str) -> None:
        out.append({"code": code, "message": message})

    if len(cheap) < 2:
        add("too_few", "Disagreement needs at least 2 cheap models.")
    elif len(cheap) == 2:
        add("two_models", "With 2 cheap models a split vote is a tie; 3 or more gives a majority signal.")
    keys = [m.key for m in cheap]
    if len(set(keys)) < len(keys):
        add("duplicate", "The same model is listed more than once; its copies will always agree with each other.")
    fams: dict[str, list[str]] = {}
    for m in cheap:
        if (f := family_of(m)):
            fams.setdefault(f, []).append(m.model_id)
    for fam, ids in fams.items():
        if len(ids) >= 2:
            add("same_developer", f"{', '.join(ids)} are all from {fam}. Models from one developer tend to make "
                "the same mistakes, so their agreement is weaker evidence.")
    if strong is not None:
        if strong.key in keys:
            add("strong_in_cheap", "The strong model is also in the cheap tier, so escalation cannot add a second opinion.")
        sf = family_of(strong)
        if sf and sf in fams:
            add("strong_same_developer", f"The strong model is also from {sf}; its answer is less independent of the cheap tier.")
    else:
        add("no_strong", "No strong model: disagreements fall back to the cheap plurality answer.")
    add("agree_but_wrong", "Cheap models can agree on a wrong answer, especially on hard questions. "
        "Agreement lowers risk; it does not remove it.") if len(cheap) >= 2 else None
    return out
