"""Paired statistics for comparing two experiment runs on the same dataset. Pure functions."""
from __future__ import annotations

import math
import random
from collections.abc import Sequence


def mcnemar_exact(a_only: int, b_only: int) -> float | None:
    """Two-sided exact McNemar p-value from the discordant counts (A right/B wrong, A wrong/B right).
    None when there are no discordant pairs (the runs never differ)."""
    n = a_only + b_only
    if n == 0:
        return None
    k = min(a_only, b_only)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def paired_bootstrap(a: Sequence[bool], b: Sequence[bool], n_boot: int = 2000, seed: int = 0) -> dict | None:
    """Percentile bootstrap 95% CI for accuracy(A) - accuracy(B), resampling items."""
    n = len(a)
    if n == 0 or n != len(b):
        return None
    d = [int(x) - int(y) for x, y in zip(a, b, strict=True)]
    rng = random.Random(seed)
    means = sorted(sum(d[rng.randrange(n)] for _ in range(n)) / n for _ in range(n_boot))
    lo, hi = means[int(0.025 * n_boot)], means[min(n_boot - 1, int(0.975 * n_boot))]
    return {"diff": sum(d) / n, "ci95": [lo, hi], "resamples": n_boot, "seed": seed}


def compare_runs(rows_a: list[dict], rows_b: list[dict], seed: int = 0) -> dict:
    """rows: result dicts with item_index, correct, error, cost_usd, cost_kind, escalated, n_calls.
    Only items labelled and error-free in BOTH runs are paired; everything else is counted, not hidden."""
    ia = {r["item_index"]: r for r in rows_a}
    ib = {r["item_index"]: r for r in rows_b}
    common = sorted(set(ia) & set(ib))
    pairs = [(ia[i], ib[i]) for i in common
             if ia[i]["correct"] is not None and ib[i]["correct"] is not None
             and not ia[i].get("error") and not ib[i].get("error")]
    out: dict = {"items_in_both": len(common), "items_paired": len(pairs),
                 "items_dropped": len(common) - len(pairs),
                 "items_only_in_one_run": len(set(ia) ^ set(ib))}
    if not pairs:
        out["available"] = False
        out["reason"] = "No items are labelled and error-free in both runs."
        return out
    ca = [bool(a["correct"]) for a, _ in pairs]
    cb = [bool(b["correct"]) for _, b in pairs]
    a_only = sum(1 for x, y in zip(ca, cb, strict=True) if x and not y)
    b_only = sum(1 for x, y in zip(ca, cb, strict=True) if y and not x)
    n = len(pairs)
    out.update({
        "available": True,
        "accuracy_a": sum(ca) / n, "accuracy_b": sum(cb) / n,
        "both_right": sum(1 for x, y in zip(ca, cb, strict=True) if x and y),
        "both_wrong": sum(1 for x, y in zip(ca, cb, strict=True) if not x and not y),
        "a_right_b_wrong": a_only, "a_wrong_b_right": b_only,
        "mcnemar_exact_p": mcnemar_exact(a_only, b_only),
        "bootstrap": paired_bootstrap(ca, cb, seed=seed),
        # If B is a Direct run of the strong model, this is A's avoidable error: queries A got wrong that the
        # strong model alone would have got right. Otherwise it is only "A wrong where B right".
        "regret_a_vs_b": b_only / n,
    })
    cost = {}
    for name, side in (("a", [p[0] for p in pairs]), ("b", [p[1] for p in pairs])):
        known = [r["cost_usd"] for r in side if r.get("cost_usd") is not None and r.get("cost_kind") != "unavailable"]
        cost[name] = {"known": len(known), "of": n, "total_usd": sum(known) if known else None,
                      "per_query_usd": sum(known) / len(known) if known else None}
    out["cost"] = cost
    out["escalation_rate"] = {"a": sum(1 for p in pairs if p[0].get("escalated")) / n,
                              "b": sum(1 for p in pairs if p[1].get("escalated")) / n}
    out["mean_model_calls"] = {"a": sum(p[0].get("n_calls", 0) for p in pairs) / n,
                               "b": sum(p[1].get("n_calls", 0) for p in pairs) / n}
    out["notes"] = [
        "McNemar's exact test uses only items the runs disagree on; with few discordant pairs it has little power.",
        "The bootstrap resamples items, so it does not capture variation from model nondeterminism or from a "
        "different dataset sample.",
        "No correction is applied for comparing several run pairs; adjust yourself if you test many.",
        "Both runs must use the same dataset and the same item selection (seed/limit) for pairing to mean anything.",
    ]
    return out
