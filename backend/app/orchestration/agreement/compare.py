"""Agreement detection. Comparators are pluggable; nothing here claims semantic equivalence."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Protocol

from app.orchestration.agreement.canonicalize import normalize_text


class Comparator(Protocol):
    name: str

    def agree(self, a: str, b: str) -> bool: ...


class ExactMatch:
    """Exact string equality after stripping surrounding whitespace only."""
    name = "exact"

    def agree(self, a: str, b: str) -> bool:
        return a.strip() == b.strip()


class NormalizedMatch:
    """Equality after SQuAD-style normalization."""
    name = "normalized"

    def agree(self, a: str, b: str) -> bool:
        return normalize_text(a) == normalize_text(b)


def token_f1(a: str, b: str) -> float:
    ta, tb = normalize_text(a).split(), normalize_text(b).split()
    if not ta and not tb:
        return 1.0
    if not ta or not tb:
        return 0.0
    common = Counter(ta) & Counter(tb)
    overlap = sum(common.values())
    if overlap == 0:
        return 0.0
    p, r = overlap / len(ta), overlap / len(tb)
    return 2 * p * r / (p + r)


class TokenF1Match:
    """Lexical overlap >= threshold. Lexical similarity is NOT factual equivalence."""
    name = "token_f1"

    def __init__(self, threshold: float = 0.8):
        if not 0.0 <= threshold <= 1.0:
            raise ValueError("threshold must be in [0, 1]")
        self.threshold = threshold

    def agree(self, a: str, b: str) -> bool:
        return token_f1(a, b) >= self.threshold


COMPARATORS = {"exact": ExactMatch, "normalized": NormalizedMatch, "token_f1": TokenF1Match}


def make_comparator(name: str, threshold: float = 0.8) -> Comparator:
    if name not in COMPARATORS:
        raise ValueError(f"Unknown comparator '{name}'. Options: {sorted(COMPARATORS)}")
    return TokenF1Match(threshold) if name == "token_f1" else COMPARATORS[name]()


@dataclass(frozen=True)
class VoteResult:
    clusters: list[list[int]]   # indices into the answers list, largest first (ties: earliest)
    plurality_index: int | None  # representative index of the largest cluster
    top_size: int
    n: int
    pattern: str                # e.g. "AA", "AAB", "ABC"
    tied: bool                  # more than one cluster has the top size

    @property
    def share(self) -> float:
        return self.top_size / self.n if self.n else 0.0

    @property
    def unanimous(self) -> bool:
        return self.n > 0 and self.top_size == self.n


def vote(answers: list[str], comparator: Comparator) -> VoteResult:
    """Greedy clustering: an answer joins the first cluster whose representative it agrees with."""
    clusters: list[list[int]] = []
    for i, ans in enumerate(answers):
        for c in clusters:
            if comparator.agree(answers[c[0]], ans):
                c.append(i)
                break
        else:
            clusters.append([i])
    if not clusters:
        return VoteResult([], None, 0, 0, "", False)
    label_of = {}
    for ci, c in enumerate(clusters):
        for i in c:
            label_of[i] = chr(ord("A") + ci)
    pattern = "".join(label_of[i] for i in range(len(answers)))
    ordered = sorted(range(len(clusters)), key=lambda ci: (-len(clusters[ci]), clusters[ci][0]))
    top = clusters[ordered[0]]
    tied = len(ordered) > 1 and len(clusters[ordered[1]]) == len(top)
    return VoteResult([clusters[ci] for ci in ordered], top[0], len(top), len(answers), pattern, tied)
