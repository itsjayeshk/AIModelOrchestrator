"""Baseline strategies: Direct model and Always Ensemble."""
from __future__ import annotations

from app.orchestration.context import ExecutionContext
from app.orchestration.strategies.base import ConfigurationError, Strategy
from app.orchestration.types import Outcome


class DirectModel(Strategy):
    id = "direct"
    display_name = "Direct model"
    description = "Call one selected model with no orchestration (baseline). No fallback."

    async def run(self, ctx: ExecutionContext) -> Outcome:
        ref = ctx.config.direct_model or (ctx.config.cheap_models[0] if ctx.config.cheap_models else None)
        if ref is None:
            raise ConfigurationError("Direct strategy needs a direct_model (or a cheap-tier model).")
        rec = await ctx.call(ref, "direct")
        out = self.base_outcome(ctx, self.id)
        out.agreement_method = None
        if rec.result.ok:
            out.final_answer, out.final_source = rec.result.text, ref.key
        else:
            out.error = rec.result.error or "Model call failed"
        return out


class AlwaysEnsemble(Strategy):
    id = "always_ensemble"
    display_name = "Always ensemble"
    description = ("Query every cheap model for every request and return the plurality answer "
                   "(baseline; never escalates).")

    async def run(self, ctx: ExecutionContext) -> Outcome:
        self.require_cheap(ctx, 2)
        records = await ctx.call_many(ctx.config.cheap_models, "cheap")
        ok, v = await self.evaluate(ctx, records)
        out = self.base_outcome(ctx, self.id)
        if not ok:
            out.error = "All ensemble members failed"
            return out
        if v.tied:
            ctx.warnings.append("Tie between answer groups; first group (by model order) was returned.")
        await ctx.emit("decision", action="accept", reason="plurality vote (no escalation in this strategy)")
        rep = ok[v.plurality_index]  # type: ignore[index]
        out.final_answer, out.final_source = rep.result.text, rep.ref.key
        out.agreement_pattern, out.agreed, out.vote_share = v.pattern, v.unanimous, v.share
        return out


class AutoRouter(Strategy):
    id = "auto_router"
    display_name = "Auto router"
    description = ("Reads your message, classifies it with fixed rules (not a trained model, so it can "
                   "misjudge), and sends it to one model: your rule for that category, otherwise a cheap "
                   "model for easier messages and the strong model for harder ones. If that model fails, "
                   "the other tier is tried and the fallback is recorded.")

    async def run(self, ctx: ExecutionContext) -> Outcome:
        from app.orchestration.router import RoutingError, analyze_query, choose_route
        analysis = analyze_query(ctx.query)
        try:
            route = choose_route(analysis, ctx.config)
        except RoutingError as e:
            raise ConfigurationError(str(e)) from e
        await ctx.emit("routing_decision", category=analysis.category, complexity=analysis.complexity,
                       signals=analysis.signals, provider=route.primary.provider,
                       model=route.primary.model_id, reason=route.reason,
                       fallback=route.fallback.key if route.fallback else None)
        out = self.base_outcome(ctx, self.id)
        out.agreement_method = None
        rec = await ctx.call(route.primary, "routed")
        if rec.result.ok:
            out.final_answer, out.final_source = rec.result.text, route.primary.key
            return out
        if route.fallback is None or ctx.calls_remaining() < 1 or ctx.over_cost_budget():
            out.error = rec.result.error or "Model call failed"
            return out
        await ctx.emit("fallback", why=f"{route.primary.key} failed; trying {route.fallback.key}",
                       error=rec.result.error)
        ctx.warnings.append(f"Routed model {route.primary.key} failed ({rec.result.error}); "
                            f"answered by {route.fallback.key} instead.")
        rec2 = await ctx.call(route.fallback, "routed")
        if rec2.result.ok:
            out.final_answer, out.final_source = rec2.result.text, route.fallback.key
        else:
            out.error = rec2.result.error or "Model call failed"
        return out
