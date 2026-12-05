"""Audit-gated DEO and the hardness gate."""
import pytest

from app.orchestration.engine import Orchestrator
from app.orchestration.strategies import ConfigurationError
from app.orchestration.types import AuditEntry
from tests.fakes import cfg, setup

AGREE = {"g": {"m1": "Paris"}, "q": {"m2": "Paris"}, "s": {"big": "Paris"}}
SPLIT = {"g": {"m1": "Paris"}, "q": {"m2": "Lyon"}, "s": {"big": "Paris"}}
CHEAP = [("g", "m1"), ("q", "m2")]


async def run(answers, config, prompt="Capital of France?"):
    mgr, reg, provs = setup(answers)
    return await Orchestrator(mgr, reg).run(prompt, "audit_gated_deo", config), provs


async def test_requires_an_audit_table():
    with pytest.raises(ConfigurationError, match="audit table"):
        await run(AGREE, cfg(CHEAP, ("s", "big")))


async def test_unseen_pattern_escalates_and_records_observation():
    c = cfg(CHEAP, ("s", "big"), audit={})
    out, provs = await run(AGREE, c)
    assert out.escalated and "seen 0 time" in out.escalation_reason
    assert out.audit_observation == {"key": "AA", "differed": False, "source": "escalation"}
    assert c.audit["AA"].n == 1 and c.audit["AA"].differed == 0


async def test_observation_marks_difference_from_strong_answer():
    c = cfg(CHEAP, ("s", "big"), audit={"AA": AuditEntry(n=10, differed=0)})
    out, _ = await run({"g": {"m1": "Lyon"}, "q": {"m2": "Lyon"}, "s": {"big": "Paris"}}, c)
    assert out.escalated and out.audit_observation["differed"] is True
    assert c.audit["AA"].differed == 1


async def test_trusted_pattern_is_accepted_without_strong_call():
    c = cfg(CHEAP, ("s", "big"), audit={"AA": AuditEntry(n=40, differed=0)}, audit_rate=0.0)
    out, provs = await run(AGREE, c)
    assert not out.escalated and provs["s"].calls == [] and out.audit_observation is None
    assert "trusted" in [e for e in out.events if e.kind == "decision"][0].detail["reason"]


async def test_pattern_with_high_disagreement_is_not_trusted():
    c = cfg(CHEAP, ("s", "big"), audit={"AA": AuditEntry(n=40, differed=5)})
    out, _ = await run(AGREE, c)
    assert out.escalated and "limit" in out.escalation_reason


async def test_pattern_below_min_observations_escalates():
    c = cfg(CHEAP, ("s", "big"), audit={"AA": AuditEntry(n=10, differed=0)})
    out, _ = await run(AGREE, c)
    assert out.escalated and "10 of 30" in out.escalation_reason


async def test_audit_sampling_pays_for_a_strong_call_but_returns_cheap_answer():
    c = cfg(CHEAP, ("s", "big"), audit={"AA": AuditEntry(n=40, differed=0)}, audit_rate=1.0)
    out, provs = await run({"g": {"m1": "Lyon"}, "q": {"m2": "Lyon"}, "s": {"big": "Paris"}}, c)
    assert not out.escalated and out.final_answer == "Lyon"           # user keeps the accepted answer
    assert provs["s"].calls == ["big"]
    assert out.audit_observation == {"key": "AA", "differed": True, "source": "audit"}
    assert [r.role for r in out.calls].count("audit") == 1


async def test_audit_sampling_is_reproducible_with_seed():
    def one(seed):
        return cfg(CHEAP, ("s", "big"), audit={"AA": AuditEntry(n=40, differed=0)}, audit_rate=0.5,
                   audit_seed=seed)
    a, _ = await run(AGREE, one(1), "same query")
    b, _ = await run(AGREE, one(1), "same query")
    assert (a.audit_observation is None) == (b.audit_observation is None)


async def test_failed_cheap_model_escalates_without_observation():
    from tests.fakes import boom
    c = cfg(CHEAP, ("s", "big"), audit={})
    out, _ = await run({"g": {"m1": "A"}, "q": {"m2": boom("down")}, "s": {"big": "A"}}, c)
    assert out.escalated and out.audit_observation is None and c.audit == {}


async def test_hardness_gate_escalates_even_when_models_agree():
    hard = ("Prove rigorously, step by step, that the sum of the first n cubes equals the square of the "
            "sum of the first n integers, and derive the general formula. Is it also true for negative n?")
    mgr, reg, provs = setup({"g": {"m1": "X"}, "q": {"m2": "X"}, "s": {"big": "Y"}})
    c = cfg(CHEAP, ("s", "big"), hardness_gate=True)
    out = await Orchestrator(mgr, reg).run(hard, "unanimous_deo", c, query=hard)
    from app.orchestration.router import analyze_query
    assert analyze_query(hard).complexity == "high"
    assert out.escalated and "hardness gate" in out.escalation_reason
    # off by default: the same agreeing query is accepted
    mgr, reg, provs = setup({"g": {"m1": "X"}, "q": {"m2": "X"}, "s": {"big": "Y"}})
    out = await Orchestrator(mgr, reg).run(hard, "unanimous_deo", cfg(CHEAP, ("s", "big")), query=hard)
    assert not out.escalated


def test_tier_warnings():
    from app.orchestration.types import ModelRef
    from app.services.tier_health import tier_warnings
    r = lambda p, m: ModelRef(provider=p, model_id=m)  # noqa: E731
    codes = {w["code"] for w in tier_warnings(
        [r("groq", "llama-3.1-8b"), r("openrouter", "meta-llama/llama-3.3-70b")], r("openrouter", "meta-llama/llama-3.3-70b"))}
    assert {"two_models", "same_developer", "strong_in_cheap", "strong_same_developer"} <= codes
    clean = {w["code"] for w in tier_warnings(
        [r("gemini", "gemini-flash"), r("groq", "llama-8b"), r("openrouter", "qwen-7b")], r("openrouter", "claude-x"))}
    assert clean == {"agree_but_wrong"}
    assert "no_strong" in {w["code"] for w in tier_warnings([r("a", "x"), r("b", "y")], None)}
