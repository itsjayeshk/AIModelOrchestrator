import pytest

from app.orchestration.engine import Orchestrator
from app.orchestration.router import analyze_query
from app.orchestration.strategies import ConfigurationError
from app.orchestration.types import ModelRef
from tests.fakes import boom, cfg, setup


@pytest.mark.parametrize("text,category", [
    ("Write a python function that reverses a string", "code"),
    ("```js\nconsole.log(1)\n``` why does this fail?", "code"),
    ("What is 12 * 7?", "math"),
    ("Translate 'good morning' into French", "translation"),
    ("Summarize this article for me", "summarization"),
    ("Write a poem about the sea", "creative"),
    ("Explain why the sky is blue", "reasoning"),
    ("What is the capital of France?", "factual"),
    ("Tell me something interesting about your day", "general"),
])
def test_categories(text, category):
    assert analyze_query(text).category == category


def test_complexity_grows_with_depth_and_length():
    assert analyze_query("What is the capital of France?").complexity == "low"
    hard = analyze_query("Explain in detail, step by step, the trade-offs of this architecture. " + "word " * 80)
    assert hard.complexity == "high"
    assert any("depth" in s or "long" in s or "medium-length" in s for s in hard.signals)


def test_analysis_is_deterministic_and_explains_itself():
    a, b = analyze_query("Prove that sqrt(2) is irrational"), analyze_query("Prove that sqrt(2) is irrational")
    assert a == b and a.signals


async def run(answers, config, query):
    mgr, reg, provs = setup(answers)
    out = await Orchestrator(mgr, reg).run(f"Conversation so far: {query}", "auto_router", config, query=query)
    return out, provs


def routing(out):
    return next(e.detail for e in out.events if e.kind == "routing_decision")


async def test_easy_query_goes_to_first_cheap_model_and_strong_untouched():
    out, provs = await run({"a": {"c1": "Paris", "c2": "x"}, "s": {"big": "Paris!"}},
                           cfg([("a", "c1"), ("a", "c2")], ("s", "big")), "What is the capital of France?")
    assert out.final_answer == "Paris" and out.final_source == "a:c1"
    assert provs["s"].calls == [] and provs["a"].calls == ["c1"] and not out.escalated
    r = routing(out)
    assert r["complexity"] == "low" and r["model"] == "c1" and r["signals"]


async def test_hard_query_goes_to_strong_model():
    q = "Explain in detail, step by step, why this architecture has trade-offs. " + "word " * 80
    out, provs = await run({"a": {"c1": "cheap"}, "s": {"big": "deep"}}, cfg([("a", "c1")], ("s", "big")), q)
    assert out.final_source == "s:big" and provs["a"].calls == []


async def test_decision_uses_latest_message_not_history():
    long_history = "word " * 400
    mgr, reg, provs = setup({"a": {"c1": "ok"}, "s": {"big": "deep"}})
    out = await Orchestrator(mgr, reg).run(long_history + " What is the capital of France?", "auto_router",
                                           cfg([("a", "c1")], ("s", "big")), query="What is the capital of France?")
    assert out.final_source == "a:c1"


async def test_user_rule_overrides_complexity():
    config = cfg([("a", "c1")], ("s", "big"), routing_rules={"code": ModelRef(provider="a", model_id="coder")})
    out, provs = await run({"a": {"c1": "x", "coder": "def f(): pass"}, "s": {"big": "y"}}, config,
                           "Write a python function")
    assert out.final_source == "a:coder" and "your rule" in routing(out)["reason"]


async def test_failure_falls_back_visibly():
    out, provs = await run({"a": {"c1": boom("bad gateway")}, "s": {"big": "Paris"}},
                           cfg([("a", "c1")], ("s", "big")), "What is the capital of France?")
    assert out.final_answer == "Paris" and out.final_source == "s:big"
    assert "fallback" in [e.kind for e in out.events]
    assert out.warnings and "failed" in out.warnings[0]


async def test_failure_without_alternative_reports_error():
    out, _ = await run({"a": {"c1": boom("bad gateway")}}, cfg([("a", "c1")]), "What is the capital of France?")
    assert out.final_answer is None and out.error


async def test_medium_setting_sends_medium_queries_to_strong():
    q = "Explain why the sky is blue"  # reasoning => medium
    base = await run({"a": {"c1": "c"}, "s": {"big": "s"}}, cfg([("a", "c1")], ("s", "big")), q)
    assert base[0].final_source == "a:c1"
    opt = await run({"a": {"c1": "c"}, "s": {"big": "s"}}, cfg([("a", "c1")], ("s", "big"), router_strong_from="medium"), q)
    assert opt[0].final_source == "s:big"


async def test_hard_query_without_strong_model_uses_cheap_and_says_so():
    q = "Prove step by step, in detail, the trade-offs here. " + "word " * 80
    out, _ = await run({"a": {"c1": "ok"}}, cfg([("a", "c1")]), q)
    assert out.final_source == "a:c1" and "no strong model" in routing(out)["reason"]


async def test_no_models_is_a_configuration_error():
    mgr, reg, _ = setup({"a": {"c1": "x"}})
    with pytest.raises(ConfigurationError):
        await Orchestrator(mgr, reg).run("hi", "auto_router", cfg([]), query="hi")
