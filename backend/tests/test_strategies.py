import pytest

from app.costing.calculator import CostKind
from app.orchestration.engine import Orchestrator
from app.orchestration.strategies import ConfigurationError, all_strategies
from app.orchestration.types import CalibrationEntry
from tests.fakes import boom, cfg, setup


def kinds(out):
    return [e.kind for e in out.events]


async def run(strategy, answers, config, prompt="q?"):
    mgr, reg, provs = setup(answers)
    out = await Orchestrator(mgr, reg).run(prompt, strategy, config)
    return out, provs


A = {"g": {"m1": "Paris"}, "q": {"m2": "paris."}, "o": {"m3": "Lyon", "strong": "Paris!"}}


async def test_unanimous_accepts_on_agreement():
    out, provs = await run("unanimous_deo", {"g": {"m1": "Paris"}, "q": {"m2": "paris."}, "s": {"big": "X"}},
                           cfg([("g", "m1"), ("q", "m2")], ("s", "big")))
    assert not out.escalated and out.agreed and out.agreement_pattern == "AA"
    assert out.final_answer == "Paris" and provs["s"].calls == []  # strong never called
    assert len(out.calls) == 2 and "escalation_started" not in kinds(out)


async def test_unanimous_escalates_on_disagreement():
    out, provs = await run("unanimous_deo", {"g": {"m1": "Paris"}, "q": {"m2": "Lyon"}, "s": {"big": "Paris"}},
                           cfg([("g", "m1"), ("q", "m2")], ("s", "big")))
    assert out.escalated and out.agreed is False and out.final_answer == "Paris"
    assert out.final_source == "s:big" and out.escalation_reason == "cheap models disagree"
    assert provs["s"].calls == ["big"] and len(out.calls) == 3
    ks = kinds(out)
    assert ks.index("agreement_evaluated") < ks.index("escalation_started") < ks.index("final_answer")


async def test_unanimous_escalates_when_cheap_model_fails_and_records_it():
    out, _ = await run("unanimous_deo",
                       {"g": {"m1": "A"}, "q": {"m2": boom("down")}, "s": {"big": "A!"}},
                       cfg([("g", "m1"), ("q", "m2")], ("s", "big")))
    assert out.escalated and "1 of 2 cheap models failed" in out.escalation_reason
    failed = [c for c in out.calls if not c.result.ok]
    assert len(failed) == 1 and failed[0].cost.kind == CostKind.UNAVAILABLE


async def test_strong_failure_falls_back_visibly():
    out, _ = await run("unanimous_deo",
                       {"g": {"m1": "A"}, "q": {"m2": "B"}, "s": {"big": boom("strong down")}},
                       cfg([("g", "m1"), ("q", "m2")], ("s", "big")))
    assert out.escalated and out.final_answer == "A" and "cheap plurality" in out.final_source
    assert any("Strong model failed" in w for w in out.warnings) and "fallback" in kinds(out)


async def test_no_strong_model_configured_is_recorded():
    out, _ = await run("unanimous_deo", {"g": {"m1": "A"}, "q": {"m2": "B"}}, cfg([("g", "m1"), ("q", "m2")]))
    assert not out.escalated and out.final_answer == "A"
    assert any("no strong model" in w for w in out.warnings)


async def test_everything_fails_returns_error_not_fake_answer():
    out, _ = await run("unanimous_deo",
                       {"g": {"m1": boom()}, "q": {"m2": boom()}, "s": {"big": boom()}},
                       cfg([("g", "m1"), ("q", "m2")], ("s", "big")))
    assert out.final_answer is None and out.error


async def test_majority_threshold():
    ans = {"a": {"m1": "x", "m2": "x", "m3": "y"}, "s": {"big": "z"}}
    c = cfg([("a", "m1"), ("a", "m2"), ("a", "m3")], ("s", "big"), majority_threshold=0.6)
    out, _ = await run("majority_deo", ans, c)
    assert not out.escalated and out.final_answer == "x" and out.vote_share == pytest.approx(2 / 3)
    out, _ = await run("majority_deo", ans, c.model_copy(update={"majority_threshold": 0.9}))
    assert out.escalated and out.final_answer == "z" and "< threshold" in out.escalation_reason


async def test_majority_failed_models_count_against_share():
    ans = {"a": {"m1": "x", "m2": "x", "m3": boom()}, "s": {"big": "z"}}
    out, _ = await run("majority_deo", ans,
                       cfg([("a", "m1"), ("a", "m2"), ("a", "m3")], ("s", "big"), majority_threshold=0.9))
    assert out.escalated  # 2/3 < 0.9 because failure counts as non-agreeing


async def test_progressive_skips_third_when_first_two_agree():
    ans = {"a": {"m1": "x", "m2": "x", "m3": "y"}, "s": {"big": "z"}}
    out, provs = await run("progressive_deo", ans, cfg([("a", "m1"), ("a", "m2"), ("a", "m3")], ("s", "big")))
    assert not out.escalated and len(out.calls) == 2 and "m3" not in provs["a"].calls


async def test_progressive_uses_third_for_majority():
    ans = {"a": {"m1": "x", "m2": "y", "m3": "y"}, "s": {"big": "z"}}
    out, provs = await run("progressive_deo", ans, cfg([("a", "m1"), ("a", "m2"), ("a", "m3")], ("s", "big")))
    assert not out.escalated and out.final_answer == "y" and len(out.calls) == 3
    assert "progressive_third_model" in kinds(out) and provs["s"].calls == []


async def test_progressive_escalates_without_majority():
    ans = {"a": {"m1": "x", "m2": "y", "m3": "w"}, "s": {"big": "z"}}
    out, _ = await run("progressive_deo", ans, cfg([("a", "m1"), ("a", "m2"), ("a", "m3")], ("s", "big")))
    assert out.escalated and out.final_answer == "z" and out.escalation_reason == "no 2-of-3 majority"


async def test_progressive_with_only_two_models_escalates_on_disagreement():
    ans = {"a": {"m1": "x", "m2": "y"}, "s": {"big": "z"}}
    out, _ = await run("progressive_deo", ans, cfg([("a", "m1"), ("a", "m2")], ("s", "big")))
    assert out.escalated and "no third model" in out.escalation_reason


async def test_direct_no_orchestration_no_fallback():
    out, provs = await run("direct", {"a": {"m1": "x"}, "s": {"big": "z"}},
                           cfg([("a", "m1")], ("s", "big"), direct_model={"provider": "a", "model_id": "m1"}))
    assert out.final_answer == "x" and len(out.calls) == 1 and out.agreed is None and not out.escalated
    out, provs = await run("direct", {"a": {"m1": boom("nope")}, "s": {"big": "z"}},
                           cfg([("a", "m1")], ("s", "big")))
    assert out.error and out.final_answer is None and provs["s"].calls == []  # no silent fallback


async def test_always_ensemble_queries_everyone_and_never_escalates():
    ans = {"a": {"m1": "x", "m2": "y", "m3": "y"}, "s": {"big": "z"}}
    out, provs = await run("always_ensemble", ans, cfg([("a", "m1"), ("a", "m2"), ("a", "m3")], ("s", "big")))
    assert len(out.calls) == 3 and out.final_answer == "y" and not out.escalated and provs["s"].calls == []


async def test_ensemble_tie_is_flagged():
    out, _ = await run("always_ensemble", {"a": {"m1": "x", "m2": "y"}}, cfg([("a", "m1"), ("a", "m2")]))
    assert out.final_answer == "x" and any("Tie" in w for w in out.warnings)


async def test_max_model_calls_blocks_escalation_and_is_recorded():
    ans = {"g": {"m1": "A"}, "q": {"m2": "B"}, "s": {"big": "C"}}
    out, provs = await run("unanimous_deo", ans,
                           cfg([("g", "m1"), ("q", "m2")], ("s", "big"), max_model_calls=2))
    assert provs["s"].calls == [] and not out.escalated
    assert any("max_model_calls" in w for w in out.warnings) and "budget_limit" in kinds(out)


async def test_max_cost_blocks_escalation():
    ans = {"g": {"m1": "A"}, "q": {"m2": "B"}, "s": {"big": "C"}}
    out, provs = await run("unanimous_deo", ans,
                           cfg([("g", "m1"), ("q", "m2")], ("s", "big"), max_cost_usd=0.0))
    assert provs["s"].calls == [] and any("max_cost_usd" in w for w in out.warnings)


async def test_cost_and_tokens_flow_into_call_records():
    out, _ = await run("unanimous_deo", {"g": {"m1": "A"}, "q": {"m2": "A"}}, cfg([("g", "m1"), ("q", "m2")]))
    c = out.calls[0]
    assert c.result.usage.total_tokens == 15 and c.cost.kind == CostKind.ESTIMATED
    assert c.cost.amount == pytest.approx((10 * 1.0 + 5 * 2.0) / 1e6)


async def test_synthesize_mode_shows_strong_the_conflicting_answers():
    seen = {}
    mgr, reg, provs = setup({"g": {"m1": "A"}, "q": {"m2": "B"}, "s": {"big": "C"}})
    orig = provs["s"]._generate_once

    async def spy(req):
        seen["prompt"] = req.prompt
        return await orig(req)
    provs["s"]._generate_once = spy
    await Orchestrator(mgr, reg).run("Q?", "unanimous_deo",
                                     cfg([("g", "m1"), ("q", "m2")], ("s", "big"), escalation_mode="synthesize"))
    assert "g:m1: A" in seen["prompt"] and "q:m2: B" in seen["prompt"]


# ---- Calibrated ----
CAL = {"AA": CalibrationEntry(n=100, vote_accuracy=0.99, strong_accuracy=0.995),
       "AB": CalibrationEntry(n=80, vote_accuracy=0.5, strong_accuracy=0.9),
       "AC": CalibrationEntry(n=2, vote_accuracy=0.5, strong_accuracy=0.9)}


def cal_cfg(**kw):
    base = dict(calibration=CAL, calibration_lambda=1.0, strong_cost_estimate_usd=0.05)
    base.update(kw)
    return cfg([("g", "m1"), ("q", "m2")], ("s", "big"), **base)


async def test_calibrated_requires_explicit_calibration():
    mgr, reg, _ = setup({"g": {"m1": "A"}, "q": {"m2": "A"}, "s": {"big": "A"}})
    with pytest.raises(ConfigurationError, match="calibration"):
        await Orchestrator(mgr, reg).run("q", "calibrated_deo", cfg([("g", "m1"), ("q", "m2")], ("s", "big")))


async def test_calibrated_accepts_when_gain_below_price():
    out, provs = await run("calibrated_deo", {"g": {"m1": "A"}, "q": {"m2": "A"}, "s": {"big": "Z"}}, cal_cfg())
    assert not out.escalated and provs["s"].calls == [] and "calibration_decision" in kinds(out)


async def test_calibrated_escalates_when_gain_exceeds_price():
    out, _ = await run("calibrated_deo", {"g": {"m1": "A"}, "q": {"m2": "B"}, "s": {"big": "Z"}}, cal_cfg())
    assert out.escalated and out.final_answer == "Z" and "expected gain" in out.escalation_reason


async def test_calibrated_unseen_or_sparse_pattern_escalates():
    out, _ = await run("calibrated_deo", {"g": {"m1": "A"}, "q": {"m2": "A"}, "s": {"big": "Z"}},
                       cal_cfg(calibration={"AB": CAL["AB"]}))
    assert out.escalated and "unseen" in out.escalation_reason


def test_all_strategies_registered():
    assert {s.id for s in all_strategies()} == {"direct", "unanimous_deo", "majority_deo",
                                                  "progressive_deo", "calibrated_deo", "always_ensemble", "auto_router",
                                                  "audit_gated_deo"}


async def test_too_few_cheap_models_is_a_clear_error():
    mgr, reg, _ = setup({"g": {"m1": "A"}})
    with pytest.raises(ConfigurationError, match="at least 2"):
        await Orchestrator(mgr, reg).run("q", "unanimous_deo", cfg([("g", "m1")]))


async def test_direct_streaming_emits_real_deltas():
    mgr, reg, _ = setup({"a": {"m1": "hey"}})
    got = []

    async def sink(t):
        got.append(t)
    out = await Orchestrator(mgr, reg).run("q", "direct", cfg([("a", "m1")]), delta_sink=sink)
    assert "".join(got) == "hey" == out.final_answer and out.calls[0].result.usage.total_tokens == 15
