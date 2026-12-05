"""Strategy interface and shared decision helpers."""
from __future__ import annotations

from abc import ABC, abstractmethod

from app.orchestration.agreement.compare import VoteResult, make_comparator, vote
from app.orchestration.context import ExecutionContext
from app.orchestration.types import CallRecord, Outcome


class ConfigurationError(ValueError):
    """The request's configuration cannot support this strategy (user-fixable)."""


class Strategy(ABC):
    id: str
    display_name: str
    description: str

    @abstractmethod
    async def run(self, ctx: ExecutionContext) -> Outcome: ...

    # ---------- helpers shared by strategies ----------
    @staticmethod
    def require_cheap(ctx: ExecutionContext, minimum: int) -> None:
        n = len(ctx.config.cheap_models)
        if n < minimum:
            raise ConfigurationError(
                f"This strategy needs at least {minimum} cheap-tier models; {n} configured.")

    @staticmethod
    async def evaluate(ctx: ExecutionContext, records: list[CallRecord]) -> tuple[
            list[CallRecord], VoteResult]:
        """Cluster canonical answers of successful calls and record the agreement step."""
        ok = [r for r in records if r.result.ok and r.canonical is not None]
        cmp = make_comparator(ctx.config.comparator, ctx.config.similarity_threshold)
        await ctx.emit("responses_normalized", answers=[
            {"model": r.ref.key, "canonical": r.canonical} for r in ok])
        v = vote([r.canonical for r in ok], cmp)  # type: ignore[misc]
        await ctx.emit("agreement_evaluated", method=cmp.name, pattern=v.pattern, n=v.n,
                       top_size=v.top_size, unanimous=v.unanimous, tied=v.tied,
                       threshold=ctx.config.similarity_threshold if cmp.name == "token_f1" else None)
        return ok, v

    @staticmethod
    def base_outcome(ctx: ExecutionContext, strategy_id: str, **kw) -> Outcome:
        return Outcome(strategy_id=strategy_id, final_answer=None, final_source=None,
                       calls=ctx.calls, events=ctx.events, warnings=ctx.warnings,
                       agreement_method=ctx.config.comparator, **kw)

    @staticmethod
    async def accept(ctx: ExecutionContext, strategy_id: str, ok: list[CallRecord], v: VoteResult,
                     reason: str, share: float | None = None) -> Outcome:
        if ctx.config.hardness_gate and ctx.config.strong_model is not None:
            from app.orchestration.router import analyze_query
            a = analyze_query(ctx.query)
            if a.complexity == "high":
                await ctx.emit("hardness_gate", complexity=a.complexity, category=a.category, signals=a.signals)
                return await Strategy.escalate(
                    ctx, strategy_id, f"hardness gate: the query looks {a.complexity}-complexity "
                    f"({a.category}); cheap models agreeing is not trusted here ({reason})", ok, v)
        rep = ok[v.plurality_index]  # type: ignore[index]
        await ctx.emit("decision", action="accept", reason=reason)
        out = Strategy.base_outcome(ctx, strategy_id)
        out.final_answer, out.final_source = rep.result.text, rep.ref.key
        out.agreement_pattern, out.agreed = v.pattern, v.unanimous
        out.vote_share = share if share is not None else v.share
        out.escalated = False
        return out

    @staticmethod
    async def escalate(ctx: ExecutionContext, strategy_id: str, reason: str,
                       ok: list[CallRecord], v: VoteResult | None,
                       share: float | None = None) -> Outcome:
        """Escalate to the strong model. Every fallback is recorded, never silent."""
        await ctx.emit("decision", action="escalate", reason=reason)
        out = Strategy.base_outcome(ctx, strategy_id)
        out.agreement_pattern = v.pattern if v else None
        out.agreed = v.unanimous if v else None
        out.vote_share = share if share is not None else (v.share if v else None)
        out.escalation_reason = reason

        def fallback_to_plurality(why: str) -> Outcome:
            ctx.warnings.append(why)
            if v is not None and v.plurality_index is not None:
                rep = ok[v.plurality_index]
                out.final_answer, out.final_source = rep.result.text, f"{rep.ref.key} (cheap plurality)"
            else:
                out.error = f"{why}; no cheap answer available either."
            return out

        strong = ctx.config.strong_model
        if strong is None:
            await ctx.emit("fallback", why="no strong model configured")
            return fallback_to_plurality("Escalation wanted but no strong model is configured; "
                                         "returned the cheap-tier plurality answer instead.")
        if ctx.calls_remaining() < 1 or ctx.over_cost_budget():
            limit = "max_model_calls" if ctx.calls_remaining() < 1 else "max_cost_usd"
            await ctx.emit("budget_limit", limit=limit, blocked="escalation")
            return fallback_to_plurality(f"Escalation blocked by {limit}; returned the cheap-tier "
                                         "plurality answer instead.")

        out.escalated = True
        await ctx.emit("escalation_started", provider=strong.provider, model=strong.model_id,
                       mode=ctx.config.escalation_mode)
        prompt = None
        if ctx.config.escalation_mode == "synthesize" and ok:
            lines = "\n".join(f"- {r.ref.key}: {r.result.text}" for r in ok)
            prompt = (f"{ctx.prompt}\n\nSeveral models gave these (possibly conflicting) answers:\n"
                      f"{lines}\n\nDecide which is correct, or give a better answer. "
                      "Reply with the final answer only.")
        rec = await ctx.call(strong, "strong", prompt)
        if rec.result.ok:
            out.final_answer, out.final_source = rec.result.text, strong.key
            return out
        out.escalated = True  # it was attempted
        await ctx.emit("fallback", why="strong model failed", error=rec.result.error)
        return fallback_to_plurality(
            f"Strong model failed ({rec.result.error}); returned the cheap-tier plurality answer.")
