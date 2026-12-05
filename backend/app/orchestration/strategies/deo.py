"""Disagreement-Escalation Orchestration strategies."""
from __future__ import annotations

from app.orchestration.context import ExecutionContext
from app.orchestration.strategies.base import ConfigurationError, Strategy
from app.orchestration.types import Outcome


def _failure_note(requested: int, ok_count: int) -> str:
    return f"{requested - ok_count} of {requested} cheap models failed; agreement cannot be established"


class UnanimousDEO(Strategy):
    id = "unanimous_deo"
    display_name = "Unanimous DEO"
    description = "Accept only if all cheap models agree; otherwise escalate to the strong model."

    async def run(self, ctx: ExecutionContext) -> Outcome:
        self.require_cheap(ctx, 2)
        refs = ctx.config.cheap_models
        records = await ctx.call_many(refs, "cheap")
        ok, v = await self.evaluate(ctx, records)
        if len(ok) < len(refs):
            return await self.escalate(ctx, self.id, _failure_note(len(refs), len(ok)), ok,
                                       v if ok else None)
        if v.unanimous:
            return await self.accept(ctx, self.id, ok, v, "all cheap models agree")
        return await self.escalate(ctx, self.id, "cheap models disagree", ok, v)


class MajorityDEO(Strategy):
    id = "majority_deo"
    display_name = "Majority DEO"
    description = ("Accept when the largest agreeing group is at least the configured share of the "
                   "cheap models; otherwise escalate. Failed models count as non-agreeing.")

    async def run(self, ctx: ExecutionContext) -> Outcome:
        self.require_cheap(ctx, 2)
        refs = ctx.config.cheap_models
        records = await ctx.call_many(refs, "cheap")
        ok, v = await self.evaluate(ctx, records)
        if not ok:
            return await self.escalate(ctx, self.id, "all cheap models failed", ok, None)
        share = v.top_size / len(refs)
        tau = ctx.config.majority_threshold
        if share >= tau and not v.tied:
            return await self.accept(ctx, self.id, ok, v,
                                     f"agreement share {share:.2f} >= threshold {tau:.2f}", share)
        why = (f"agreement share {share:.2f} < threshold {tau:.2f}" if share < tau
               else "tie between answer groups")
        return await self.escalate(ctx, self.id, why, ok, v, share)


class ProgressiveDEO(Strategy):
    id = "progressive_deo"
    display_name = "Progressive DEO"
    description = ("Query two cheap models; accept if they agree. Otherwise query a third and accept "
                   "a 2-of-3 majority; otherwise escalate.")

    async def run(self, ctx: ExecutionContext) -> Outcome:
        self.require_cheap(ctx, 2)
        refs = ctx.config.cheap_models
        first = await ctx.call_many(refs[:2], "cheap")
        ok, v = await self.evaluate(ctx, first)
        if len(ok) == 2 and v.unanimous:
            return await self.accept(ctx, self.id, ok, v, "first two cheap models agree")
        if len(refs) < 3:
            return await self.escalate(ctx, self.id,
                                       "first two models disagree or failed; no third model configured",
                                       ok, v if ok else None)
        if ctx.calls_remaining() < 1 or ctx.over_cost_budget():
            await ctx.emit("budget_limit", blocked="third cheap model")
            return await self.escalate(ctx, self.id, "disagreement; budget prevents a third opinion",
                                       ok, v if ok else None)
        await ctx.emit("progressive_third_model", reason="first two did not agree")
        third = await ctx.call_many(refs[2:3], "cheap")
        all_records = first + third
        ok, v = await self.evaluate(ctx, all_records)
        if ok and v.top_size >= 2 and not v.tied:
            return await self.accept(ctx, self.id, ok, v, f"{v.top_size}-of-{len(refs[:3])} majority",
                                     v.top_size / 3)
        return await self.escalate(ctx, self.id, "no 2-of-3 majority", ok, v if ok else None)


class CalibratedDEO(Strategy):
    id = "calibrated_deo"
    display_name = "Calibrated DEO"
    description = ("Uses per-pattern accuracy estimated from a labelled calibration set. Accepts when "
                   "(strong accuracy - vote accuracy) <= lambda x strong cost; otherwise escalates. "
                   "Requires a calibration table; nothing is assumed.")

    async def run(self, ctx: ExecutionContext) -> Outcome:
        c = ctx.config
        self.require_cheap(ctx, 2)
        missing = [n for n, val in (("calibration", c.calibration),
                                    ("calibration_lambda", c.calibration_lambda),
                                    ("strong_cost_estimate_usd", c.strong_cost_estimate_usd))
                   if val is None]
        if missing:
            raise ConfigurationError(
                "Calibrated DEO requires: " + ", ".join(missing) +
                ". Build a calibration table from a labelled dataset first.")
        records = await ctx.call_many(c.cheap_models, "cheap")
        ok, v = await self.evaluate(ctx, records)
        if len(ok) < len(c.cheap_models):
            return await self.escalate(ctx, self.id, _failure_note(len(c.cheap_models), len(ok)),
                                       ok, v if ok else None)
        key = calibration_key(v.pattern, ok[v.plurality_index].canonical,  # type: ignore[index]
                              c.calibration_include_label)
        entry = c.calibration.get(key)  # type: ignore[union-attr]
        await ctx.emit("calibration_lookup", key=key, found=entry is not None,
                       n=entry.n if entry else None)
        if entry is None or entry.n < c.calibration_min_n:
            return await self.escalate(
                ctx, self.id, f"pattern '{key}' unseen or fewer than {c.calibration_min_n} "
                "calibration observations", ok, v)
        if entry.strong_accuracy is None:
            return await self.escalate(ctx, self.id, f"no strong-model accuracy for '{key}'", ok, v)
        gain = entry.strong_accuracy - entry.vote_accuracy
        threshold = c.calibration_lambda * c.strong_cost_estimate_usd  # type: ignore[operator]
        await ctx.emit("calibration_decision", expected_gain=gain, price=threshold,
                       vote_accuracy=entry.vote_accuracy, strong_accuracy=entry.strong_accuracy)
        if gain <= threshold:
            return await self.accept(ctx, self.id, ok, v,
                                     f"expected gain {gain:.3f} <= price {threshold:.3f}")
        return await self.escalate(ctx, self.id,
                                   f"expected gain {gain:.3f} > price {threshold:.3f}", ok, v)


def calibration_key(pattern: str, voted_label: str | None, include_label: bool) -> str:
    return f"{pattern}:{voted_label}" if include_label and voted_label else pattern


class AuditGatedDEO(Strategy):
    """Label-free DEO. Learns, from the strong model's own answers, which cheap-tier agreement patterns are
    safe to accept. No ground-truth labels are used anywhere.

    * Every escalation yields a free observation: did the strong answer differ from the cheap-tier vote?
    * A random fraction `audit_rate` of *accepted* queries is also sent to the strong model (paid), so that
      trusted patterns keep being checked and can lose trust. The user still receives the cheap answer.
    * A pattern is accepted only after >= `audit_min_n` observations with a disagreement rate
      <= `audit_max_disagreement`. Patterns seen fewer than `audit_always_escalate_below` times always escalate.
    "Differed from the strong model" is not "wrong": the strong model can be wrong, and the two can agree
    on a wrong answer. It is a proxy for avoidable error, never a measured accuracy.
    """
    id = "audit_gated_deo"
    display_name = "Audit-gated DEO"
    description = ("Learns from the strong model's answers which agreement patterns of the cheap models are "
                   "safe to accept, with no labels. Starts cautious (escalates until a pattern has enough "
                   "observations) and keeps auditing a random share of accepted answers. Costs more at first.")

    async def run(self, ctx: ExecutionContext) -> Outcome:
        import random

        c = ctx.config
        self.require_cheap(ctx, 2)
        if c.audit is None:
            raise ConfigurationError("Audit-gated DEO needs an audit table (an empty one is fine).")
        records = await ctx.call_many(c.cheap_models, "cheap")
        ok, v = await self.evaluate(ctx, records)
        if len(ok) < len(c.cheap_models) or v.tied or v.plurality_index is None:
            why = _failure_note(len(c.cheap_models), len(ok)) if len(ok) < len(c.cheap_models) \
                else "tie between answer groups"
            out = await self.escalate(ctx, self.id, why, ok, v if ok else None)
            return out  # no observation: a failed/tied vote has no single answer to compare
        key = v.pattern
        entry = c.audit.get(key)
        n = entry.n if entry else 0
        rate = entry.disagreement if entry else None
        await ctx.emit("audit_lookup", key=key, n=n, disagreement=rate, min_n=c.audit_min_n,
                       max_disagreement=c.audit_max_disagreement)
        if n < c.audit_always_escalate_below:
            reason = f"pattern '{key}' seen {n} time(s); fewer than {c.audit_always_escalate_below}"
            trusted = False
        elif n < c.audit_min_n:
            reason = f"pattern '{key}' has {n} of {c.audit_min_n} observations needed"
            trusted = False
        elif rate is not None and rate > c.audit_max_disagreement:
            reason = f"pattern '{key}' disagreed with the strong model {rate:.1%} of the time (limit {c.audit_max_disagreement:.1%})"
            trusted = False
        else:
            reason = f"pattern '{key}' trusted: {n} observations, {rate:.1%} disagreement"
            trusted = True
        cheap_canon = ok[v.plurality_index].canonical
        if not trusted:
            out = await self.escalate(ctx, self.id, reason, ok, v)
            self._observe_from_escalation(ctx, out, key, cheap_canon)
            return out
        # Trusted pattern: accept; with probability audit_rate also pay for an audit call.
        out = await self.accept(ctx, self.id, ok, v, reason)
        if out.escalated:  # the hardness gate overrode the acceptance
            self._observe_from_escalation(ctx, out, key, cheap_canon)
            return out
        rng = random.Random(None if c.audit_seed is None else f"{c.audit_seed}:{ctx.query}")
        strong = c.strong_model
        if strong and rng.random() < c.audit_rate and ctx.calls_remaining() >= 1 and not ctx.over_cost_budget():
            await ctx.emit("audit_sample", key=key, strong=strong.key)
            rec = await ctx.call(strong, "audit")
            if rec.result.ok and rec.canonical is not None:
                self._record(ctx, out, key, cheap_canon, rec.canonical, "audit")
        return out

    @staticmethod
    def _observe_from_escalation(ctx: ExecutionContext, out: Outcome, key: str, cheap_canon: str | None) -> None:
        strong = next((r for r in ctx.calls if r.role == "strong" and r.result.ok and r.canonical is not None), None)
        if strong is not None and out.escalated:
            AuditGatedDEO._record(ctx, out, key, cheap_canon, strong.canonical, "escalation")

    @staticmethod
    def _record(ctx: ExecutionContext, out: Outcome, key: str, cheap_canon: str | None,
                strong_canon: str | None, source: str) -> None:
        from app.orchestration.agreement.compare import make_comparator
        from app.orchestration.types import AuditEntry
        cmp = make_comparator(ctx.config.comparator, ctx.config.similarity_threshold)
        differed = not cmp.agree(cheap_canon or "", strong_canon or "")
        entry = ctx.config.audit.setdefault(key, AuditEntry())  # type: ignore[union-attr]
        entry.n += 1
        entry.differed += int(differed)
        out.audit_observation = {"key": key, "differed": differed, "source": source}
