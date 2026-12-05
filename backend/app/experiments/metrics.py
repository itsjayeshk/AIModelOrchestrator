"""Evaluation metrics. Pure functions; every value is computed from recorded results only."""
from __future__ import annotations

import math
import statistics
from collections import Counter
from dataclasses import dataclass


def wilson_interval(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, centre - half), min(1.0, centre + half)


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    pos = (len(s) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def auroc(scores: list[float], positives: list[bool]) -> float | None:
    """Rank-based AUROC (ties get average rank). None unless both classes are present."""
    n_pos = sum(positives)
    n_neg = len(positives) - n_pos
    if n_pos == 0 or n_neg == 0:
        return None
    order = sorted(range(len(scores)), key=lambda i: scores[i])
    ranks = [0.0] * len(scores)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and scores[order[j + 1]] == scores[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    rank_sum = sum(r for r, p in zip(ranks, positives, strict=True) if p)
    return (rank_sum - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg)


@dataclass(frozen=True)
class ClassMetrics:
    precision: float | None
    recall: float | None
    f1: float | None
    support: int


def classification_metrics(preds: list[str], golds: list[str], max_classes: int = 20) -> dict:
    """Macro precision/recall/F1 over gold classes. Unavailable for free-form answers."""
    classes = sorted(set(golds))
    if len(classes) > max_classes:
        return {"available": False, "reason": f"{len(classes)} distinct gold answers (> {max_classes}); "
                "treated as free-form, not classification"}
    per: dict[str, ClassMetrics] = {}
    for c in classes:
        tp = sum(1 for p, g in zip(preds, golds, strict=True) if p == c and g == c)
        fp = sum(1 for p, g in zip(preds, golds, strict=True) if p == c and g != c)
        fn = sum(1 for p, g in zip(preds, golds, strict=True) if p != c and g == c)
        prec = tp / (tp + fp) if tp + fp else None
        rec = tp / (tp + fn) if tp + fn else None
        f1 = 2 * prec * rec / (prec + rec) if prec is not None and rec is not None and prec + rec else \
            (0.0 if prec is not None and rec is not None else None)
        per[c] = ClassMetrics(prec, rec, f1, tp + fn)

    def macro(attr: str) -> float | None:
        vals = [getattr(m, attr) if getattr(m, attr) is not None else 0.0 for m in per.values()]
        return sum(vals) / len(vals) if vals else None
    return {"available": True, "classes": len(classes), "macro_precision": macro("precision"),
            "macro_recall": macro("recall"), "macro_f1": macro("f1"),
            "per_class": {c: m.__dict__ for c, m in per.items()}}


def summarize_results(rows: list[dict], total_items: int, stopped_reason: str | None = None) -> dict:
    """rows: dicts with keys correct, cheap_correct, escalated, agreed, vote_share, cost_amount,
    cost_kind, latency_ms, n_calls, error, pred_canonical, gold_canonical."""
    done = [r for r in rows if not r.get("error")]
    errors = [r for r in rows if r.get("error")]
    labelled = [r for r in done if r["correct"] is not None]
    k = sum(1 for r in labelled if r["correct"])
    out: dict = {
        "items_total": total_items, "items_run": len(rows), "items_failed": len(errors),
        "items_labelled": len(labelled), "stopped_reason": stopped_reason,
    }
    if labelled:
        out["accuracy"] = {"value": k / len(labelled), "n": len(labelled),
                           "wilson_95": wilson_interval(k, len(labelled))}
        out["classification"] = classification_metrics([r["pred_canonical"] for r in labelled],
                                                       [r["gold_canonical"] for r in labelled])
    else:
        out["accuracy"] = None
        out["classification"] = {"available": False, "reason": "No ground-truth labels in dataset"}
    # cost
    known = [r["cost_amount"] for r in done if r["cost_amount"] is not None and r["cost_kind"] != "unavailable"]
    out["cost"] = {
        "queries_with_known_cost": len(known), "queries_total": len(done),
        "total_usd": sum(known) if known else None,
        "per_query_usd": (sum(known) / len(known)) if known else None,
        "complete": bool(done) and len(known) == len(done),
        "note": "Estimates from provider-reported tokens x configured prices; not billing data. "
                "Local inference counts as 0 (hardware/power excluded). Unknown cost is excluded, not guessed.",
    }
    out["accuracy_vs_cost"] = ({"accuracy": out["accuracy"]["value"], "cost_per_query_usd": out["cost"]["per_query_usd"]}
                               if out["accuracy"] and out["cost"]["per_query_usd"] is not None else None)
    # Latency only from items whose every call was live. A cache replay measures the cache, not the model.
    live = [r for r in done if r["latency_ms"] is not None and not r.get("n_cached")]
    lat = [r["latency_ms"] for r in live]
    out["latency_ms"] = {
        "mean": statistics.fmean(lat) if lat else None, "p50": percentile(lat, .5), "p95": percentile(lat, .95),
        "items_measured_live": len(live), "items_total": len(done),
        "note": ("Wall-clock time per query, only for items where every model call was live. " +
                 ("" if len(live) == len(done) else
                  "Items served from the response cache are excluded because replaying a cache says nothing about "
                  "model speed. Turn off response reuse to measure latency."))}
    out["mean_model_calls"] = (sum(r["n_calls"] for r in done) / len(done)) if done else None
    out["escalation_rate"] = (sum(1 for r in done if r["escalated"]) / len(done)) if done else None
    # agreement & routing (separate from accuracy)
    judged = [r for r in done if r["agreed"] is not None]
    agreement: dict = {"judged": len(judged),
                       "agreement_rate": (sum(1 for r in judged if r["agreed"]) / len(judged)) if judged else None,
                       "mean_vote_share": (statistics.fmean([r["vote_share"] for r in judged
                                                             if r["vote_share"] is not None])
                                           if any(r["vote_share"] is not None for r in judged) else None)}
    with_cheap = [r for r in labelled if r["cheap_correct"] is not None and r["vote_share"] is not None]
    if with_cheap:
        wrong = [r for r in with_cheap if not r["cheap_correct"]]
        agreed = [r for r in with_cheap if r["agreed"]]
        disagreed = [r for r in with_cheap if r["agreed"] is False]
        escalated = [r for r in with_cheap if r["escalated"]]
        agreement.update({
            "auroc_disagreement_detects_cheap_error": auroc([1 - r["vote_share"] for r in with_cheap],
                                                            [not r["cheap_correct"] for r in with_cheap]),
            "cheap_error_rate_when_agreed": (sum(1 for r in agreed if not r["cheap_correct"]) / len(agreed))
            if agreed else None,
            "cheap_error_rate_when_disagreed": (sum(1 for r in disagreed if not r["cheap_correct"]) / len(disagreed))
            if disagreed else None,
            "agree_but_wrong_rate_overall": sum(1 for r in agreed if not r["cheap_correct"]) / len(with_cheap),
            "n": len(with_cheap)})
        out["routing"] = {
            "escalation_recall_of_cheap_errors": (sum(1 for r in wrong if r["escalated"]) / len(wrong))
            if wrong else None,
            "escalation_precision": (sum(1 for r in escalated if not r["cheap_correct"]) / len(escalated))
            if escalated else None,
            "n": len(with_cheap),
            "not_computed": ["avoidable-error (regret): needs the strong model's answer on every query"]}
    else:
        agreement["auroc_disagreement_detects_cheap_error"] = None
        out["routing"] = {"available": False,
                          "reason": "Needs labelled data and at least two cheap-tier answers per query"}
    out["agreement"] = agreement
    out["failure_reasons"] = dict(Counter(r["error"] for r in errors).most_common(5))
    return out
