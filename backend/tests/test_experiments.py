import asyncio
import csv
import io
import json

import httpx
import pytest

from app.core.config import get_settings
from app.db import session as dbs
from app.experiments.cache import CachingProviderManager, MemoryResponseStore
from app.experiments.calibration import CalibrationObservation, build_table
from app.experiments.datasets import DatasetError, load_dataset, parse_dataset, save_dataset
from app.experiments.metrics import (
    auroc,
    classification_metrics,
    summarize_results,
    wilson_interval,
)
from app.experiments.runner import ExperimentConfig, build_calibration, run_experiment, select_items
from app.orchestration.types import ModelRef
from app.providers.manager import ProviderManager
from tests.fakes import CSRF, FakeProvider, boom, register, use_fake_providers


# ---------- metrics ----------
def test_auroc_known_values():
    assert auroc([0.1, 0.4, 0.35, 0.8], [False, False, True, True]) == 0.75   # classic example
    assert auroc([1, 2, 3, 4], [False, False, True, True]) == 1.0
    assert auroc([0.5, 0.5], [True, False]) == 0.5                              # ties -> 0.5
    assert auroc([1, 2], [True, True]) is None                                  # single class -> unavailable


def test_wilson():
    lo, hi = wilson_interval(50, 100)
    assert 0.40 < lo < 0.41 and 0.59 < hi < 0.60
    assert wilson_interval(0, 0) is None


def test_classification_metrics_macro():
    m = classification_metrics(["a", "a", "b", "b"], ["a", "b", "b", "b"])
    # a: P=1/2 R=1 ; b: P=1 R=2/3
    assert m["per_class"]["a"]["precision"] == 0.5 and m["per_class"]["a"]["recall"] == 1.0
    assert m["per_class"]["b"]["recall"] == pytest.approx(2 / 3)
    assert m["macro_precision"] == pytest.approx(0.75)
    big = classification_metrics([str(i) for i in range(30)], [str(i) for i in range(30)])
    assert big["available"] is False


def row(**kw):
    base = dict(correct=True, cheap_correct=True, escalated=False, agreed=True, vote_share=1.0,
                cost_amount=0.001, cost_kind="estimated", latency_ms=100.0, n_calls=2, n_cached=0, error=None,
                pred_canonical="a", gold_canonical="a")
    base.update(kw)
    return base


def test_summary_accuracy_cost_and_unavailable_handling():
    rows = [row(), row(correct=False, pred_canonical="b"), row(cost_amount=None, cost_kind="unavailable")]
    s = summarize_results(rows, 3)
    assert s["accuracy"]["value"] == pytest.approx(2 / 3)
    assert s["cost"]["queries_with_known_cost"] == 2 and s["cost"]["complete"] is False
    assert s["cost"]["per_query_usd"] == pytest.approx(0.001)


def test_summary_without_labels_claims_no_accuracy():
    s = summarize_results([row(correct=None, cheap_correct=None, gold_canonical=None)], 1)
    assert s["accuracy"] is None and s["classification"]["available"] is False
    assert s["routing"]["available"] is False


def test_routing_and_agreement_metrics():
    rows = [
        row(agreed=True, vote_share=1.0, cheap_correct=True),
        row(agreed=True, vote_share=1.0, cheap_correct=False, correct=False),   # agree-but-wrong
        row(agreed=False, vote_share=0.5, cheap_correct=False, escalated=True),
        row(agreed=False, vote_share=0.5, cheap_correct=True, escalated=True),
    ]
    s = summarize_results(rows, 4)
    a, r = s["agreement"], s["routing"]
    assert a["agreement_rate"] == 0.5
    assert a["cheap_error_rate_when_agreed"] == 0.5 and a["cheap_error_rate_when_disagreed"] == 0.5
    assert a["agree_but_wrong_rate_overall"] == 0.25
    assert a["auroc_disagreement_detects_cheap_error"] == 0.5   # hand-computed from the 4 rows
    assert r["escalation_recall_of_cheap_errors"] == 0.5     # 1 of 2 cheap errors escalated
    assert r["escalation_precision"] == 0.5                  # 1 of 2 escalated were cheap errors
    assert s["escalation_rate"] == 0.5


def test_failed_items_are_counted_not_hidden():
    s = summarize_results([row(), row(error="boom", correct=None)], 2)
    assert s["items_failed"] == 1 and s["failure_reasons"] == {"boom": 1}


# ---------- datasets ----------
def test_parse_jsonl_and_csv_variants():
    items = parse_dataset('{"question":"q1","answer":"a1"}\n{"prompt":"q2"}\n', "jsonl")
    assert [(i.query, i.gold) for i in items] == [("q1", "a1"), ("q2", None)]
    items = parse_dataset("Question,Label\nq,pos\n", "csv")
    assert items[0].gold == "pos"
    for bad, fmt in (("", "jsonl"), ("{bad", "jsonl"), ('{"x":1}', "jsonl"), ("a,b\n", "csv")):
        with pytest.raises(DatasetError):
            parse_dataset(bad, fmt)


def test_dataset_is_content_addressed_and_path_safe(tmp_path):
    a = save_dataset(str(tmp_path), "n1", '{"query":"q","answer":"a"}', "jsonl")
    b = save_dataset(str(tmp_path), "n2", "query,answer\nq,a\n", "csv")
    assert a.sha256 == b.sha256 and a.n_labelled == 1
    with pytest.raises(DatasetError):
        load_dataset(str(tmp_path), "../../etc/passwd")


def test_select_items_is_seeded():
    items = parse_dataset("\n".join(json.dumps({"query": f"q{i}"}) for i in range(20)), "jsonl")
    a = select_items(items, 7, 5, True)
    assert [i.query for i in a] == [i.query for i in select_items(items, 7, 5, True)]
    assert [i.query for i in a] != [i.query for i in select_items(items, 8, 5, True)]
    assert len(a) == 5 and [i.query for i in select_items(items, 1, None, False)] == [f"q{i}" for i in range(20)]


# ---------- runner ----------
def mk_items(pairs):
    return parse_dataset("\n".join(json.dumps({"query": q, "answer": a}) for q, a in pairs), "jsonl")


class ScriptedProvider(FakeProvider):
    """Answers depend on the prompt: table[prompt][model_id]."""
    def __init__(self, name, table):
        super().__init__(name, {})
        self.table = table

    async def _generate_once(self, req):
        self.calls.append(req.prompt)
        a = self.table[req.prompt][req.model]
        if isinstance(a, Exception):
            raise a
        from app.providers.base import Usage
        return a, Usage(10, 5)


def scripted_mgr(table_by_provider):
    from app.registry.models import ModelEntry, ModelRegistry, Tier
    reg = ModelRegistry()
    for p, table in table_by_provider.items():
        for models in table.values():
            for mid in models:
                reg.upsert(ModelEntry(p, mid, mid, Tier.CHEAP))
    return ProviderManager({p: ScriptedProvider(p, t) for p, t in table_by_provider.items()}), reg


def exp_cfg(**kw):
    base = dict(name="t", dataset_sha="0" * 64, strategy="unanimous_deo",
                cheap_models=[ModelRef(provider="a", model_id="m1"), ModelRef(provider="b", model_id="m2")],
                strong_model=ModelRef(provider="s", model_id="big"), shuffle=False, concurrency=2)
    base.update(kw)
    return ExperimentConfig(**base)


async def test_runner_computes_metrics_from_real_outcomes():
    items = mk_items([("q1", "x"), ("q2", "y"), ("q3", "z")])
    mgr, reg = scripted_mgr({
        "a": {"q1": {"m1": "x"}, "q2": {"m1": "y"}, "q3": {"m1": "WRONG"}},
        "b": {"q1": {"m2": "x"}, "q2": {"m2": "Q"}, "q3": {"m2": "WRONG"}},
        "s": {"q1": {"big": "x"}, "q2": {"big": "y"}, "q3": {"big": "z"}}})
    out = await run_experiment(exp_cfg(), items, mgr, reg)
    s = out.summary
    assert [r.correct for r in out.results] == [True, True, False]   # q3: cheap agree on WRONG
    assert s["accuracy"]["value"] == pytest.approx(2 / 3)
    assert s["escalation_rate"] == pytest.approx(1 / 3)               # only q2 escalated
    assert s["agreement"]["agree_but_wrong_rate_overall"] == pytest.approx(1 / 3)
    assert s["mean_model_calls"] == pytest.approx((2 + 3 + 2) / 3)
    assert s["cost"]["queries_with_known_cost"] == 0 and s["cost"]["total_usd"] is None  # no prices -> unavailable


async def test_runner_budget_stops_run():
    from datetime import date

    from app.registry.models import Price
    items = mk_items([(f"q{i}", "x") for i in range(6)])
    table = {f"q{i}": {"m1": "x", "m2": "x"} for i in range(6)}
    mgr, reg = scripted_mgr({"a": {k: {"m1": v["m1"]} for k, v in table.items()},
                             "b": {k: {"m2": v["m2"]} for k, v in table.items()}})
    for e in reg.all():
        e.price = Price(1000.0, 1000.0, "test", date(2026, 1, 1))
    out = await run_experiment(exp_cfg(max_budget_usd=0.01, concurrency=1), items, mgr, reg)
    assert out.stopped_reason == "budget" and len(out.results) < 6 and out.summary["stopped_reason"] == "budget"


async def test_runner_failed_items_recorded_not_dropped():
    items = mk_items([("q1", "x")])
    mgr, reg = scripted_mgr({"a": {"q1": {"m1": boom()}}, "b": {"q1": {"m2": boom()}},
                             "s": {"q1": {"big": boom()}}})
    out = await run_experiment(exp_cfg(), items, mgr, reg)
    assert out.results[0].error and out.summary["items_failed"] == 1 and out.summary["accuracy"] is None


async def test_runner_is_reproducible_with_cache():
    items = mk_items([("q1", "x"), ("q2", "y")])
    table = {"a": {"q1": {"m1": "x"}, "q2": {"m1": "y"}}, "b": {"q1": {"m2": "x"}, "q2": {"m2": "n"}},
             "s": {"q1": {"big": "x"}, "q2": {"big": "y"}}}
    store = MemoryResponseStore()
    mgr, reg = scripted_mgr(table)
    first = await run_experiment(exp_cfg(), items, CachingProviderManager(mgr, store), reg)
    assert all(not c.result.cached for r in first.results for c in r.outcome.calls)
    live_calls = sum(len(p.calls) for p in mgr._providers.values())
    second = await run_experiment(exp_cfg(), items, CachingProviderManager(mgr, store), reg)
    assert sum(len(p.calls) for p in mgr._providers.values()) == live_calls     # zero new provider calls
    assert all(c.result.cached for r in second.results for c in r.outcome.calls)
    # latency is only reported for live calls; a replay measures the cache
    assert first.summary["latency_ms"]["mean"] is not None and first.summary["latency_ms"]["items_measured_live"] == 2
    assert second.summary["latency_ms"]["mean"] is None and second.summary["latency_ms"]["items_measured_live"] == 0
    keys = ("accuracy", "escalation_rate", "mean_model_calls")
    assert {k: first.summary[k] for k in keys} == {k: second.summary[k] for k in keys}


async def test_strategies_compared_on_same_cached_responses():
    items = mk_items([("q1", "x"), ("q2", "y")])
    table = {"a": {"q1": {"m1": "x"}, "q2": {"m1": "y"}}, "b": {"q1": {"m2": "x"}, "q2": {"m2": "n"}},
             "s": {"q1": {"big": "x"}, "q2": {"big": "y"}}}
    store = MemoryResponseStore()
    mgr, reg = scripted_mgr(table)
    res = {}
    for strat in ("always_ensemble", "unanimous_deo"):
        res[strat] = await run_experiment(exp_cfg(strategy=strat), items, CachingProviderManager(mgr, store), reg)
    assert res["always_ensemble"].summary["escalation_rate"] == 0
    assert res["unanimous_deo"].summary["escalation_rate"] == 0.5
    assert res["unanimous_deo"].summary["accuracy"]["value"] >= res["always_ensemble"].summary["accuracy"]["value"]


def test_build_table_from_observations():
    t = build_table([CalibrationObservation("AA", True, True), CalibrationObservation("AA", True, True),
                     CalibrationObservation("AA", False, True), CalibrationObservation("AB", False, True),
                     CalibrationObservation("AB", True, None)])
    assert t["AA"].n == 3 and t["AA"].vote_accuracy == pytest.approx(2 / 3) and t["AA"].strong_accuracy == 1.0
    assert t["AB"].n == 2 and t["AB"].vote_accuracy == 0.5 and t["AB"].strong_accuracy == 1.0


async def test_build_calibration_end_to_end_and_then_calibrated_strategy():
    items = mk_items([("q1", "x"), ("q2", "y"), ("q3", "z"), ("q4", "w")])
    mgr, reg = scripted_mgr({
        # q3/q4: the models disagree and the first model (tie-break winner) is wrong
        "a": {"q1": {"m1": "x"}, "q2": {"m1": "y"}, "q3": {"m1": "NO"}, "q4": {"m1": "NO"}},
        "b": {"q1": {"m2": "x"}, "q2": {"m2": "y"}, "q3": {"m2": "z"}, "q4": {"m2": "w"}},
        "s": {"q1": {"big": "x"}, "q2": {"big": "y"}, "q3": {"big": "z"}, "q4": {"big": "w"}}})
    cfg = exp_cfg()
    table, stats = await build_calibration(cfg, items, mgr, reg)
    assert stats["used"] == 4 and table["AA"].n == 2 and table["AA"].vote_accuracy == 1.0
    assert table["AB"].n == 2 and table["AB"].vote_accuracy == 0.0 and table["AB"].strong_accuracy == 1.0
    cal_cfg = exp_cfg(strategy="calibrated_deo", calibration_lambda=1.0, strong_cost_estimate_usd=0.1,
                      calibration_min_n=2)
    out = await run_experiment(cal_cfg, items, mgr, reg, table)
    assert [r.outcome.escalated for r in out.results] == [False, False, True, True]
    assert out.summary["accuracy"]["value"] == 1.0
    # no table passed -> the strategy refuses rather than inventing one
    from app.orchestration.strategies.base import ConfigurationError
    with pytest.raises(ConfigurationError, match="calibration"):
        await run_experiment(cal_cfg, items, mgr, reg, None)


# ---------- API ----------
@pytest.fixture
async def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/t.db")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1000")
    get_settings.cache_clear()
    dbs.reset_engine()
    from app.main import create_app
    app = create_app()
    table = {"gemini": {"q1": {"g": "x"}, "q2": {"g": "y"}}, "groq": {"q1": {"q": "x"}, "q2": {"q": "NOPE"}},
             "openrouter": {"q1": {"big": "x"}, "q2": {"big": "y"}}}
    base = ProviderManager({p: ScriptedProvider(p, t) for p, t in table.items()})
    use_fake_providers(app, monkeypatch, base)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", headers=CSRF) as c:
            await register(c)
            c.base = base
            yield c
    get_settings.cache_clear()


async def wait_done(c, eid, timeout=10):
    for _ in range(int(timeout / 0.05)):
        e = (await c.get(f"/api/experiments/{eid}")).json()
        if e["status"] not in ("pending", "running"):
            return e
        await asyncio.sleep(0.05)
    raise AssertionError("experiment did not finish")


BODY = {"name": "exp", "cheap_models": [{"provider": "gemini", "model_id": "g"}, {"provider": "groq", "model_id": "q"}],
        "strong_model": {"provider": "openrouter", "model_id": "big"}, "shuffle": False}


async def upload(c):
    r = await c.post("/api/datasets", json={"name": "toy", "format": "jsonl",
                                            "content": '{"query":"q1","answer":"x"}\n{"query":"q2","answer":"y"}'})
    assert r.status_code == 200, r.text
    return r.json()["sha256"]


async def test_api_experiment_lifecycle_and_exports(env):
    sha = await upload(env)
    assert (await env.get("/api/datasets")).json()[0]["n_labelled"] == 2
    r = await env.post("/api/experiments", json={**BODY, "dataset_sha": sha, "strategy": "unanimous_deo"})
    assert r.status_code == 201
    eid = r.json()["ids"][0]
    e = await wait_done(env, eid)
    assert e["status"] == "completed", e
    s = e["summary"]
    assert s["accuracy"]["value"] == 1.0 and s["escalation_rate"] == 0.5 and s["items_run"] == 2
    rows = (await env.get(f"/api/experiments/{eid}/results")).json()
    assert [r["escalated"] for r in rows] == [False, True] and rows[1]["agreed"] is False
    js = (await env.get(f"/api/experiments/{eid}/export?format=json")).json()
    assert js["experiment"]["config"]["seed"] == 0 and js["experiment"]["dataset_sha256"] == sha
    assert len(js["results"]) == 2
    csv_text = (await env.get(f"/api/experiments/{eid}/export?format=csv")).text
    assert len(list(csv.DictReader(io.StringIO(csv_text)))) == 2
    # model-call rows are stored for experiment runs but excluded from chat metrics
    m = (await env.get("/api/metrics")).json()
    assert m["total_model_calls"] == 0


async def test_api_compare_strategies_group_and_reproduce_from_cache(env):
    sha = await upload(env)
    r = await env.post("/api/experiments", json={**BODY, "dataset_sha": sha,
                                                 "strategies": ["always_ensemble", "unanimous_deo"]})
    ids, group = r.json()["ids"], r.json()["group_id"]
    assert len(ids) == 2 and group
    done = [await wait_done(env, i) for i in ids]
    assert {d["strategy"] for d in done} == {"always_ensemble", "unanimous_deo"} and all(d["group_id"] == group for d in done)
    # second run: identical config -> served from cache, provider not called again
    before = sum(len(p.calls) for p in env.base._providers.values())
    r = await env.post("/api/experiments", json={**BODY, "dataset_sha": sha, "strategy": "unanimous_deo"})
    again = await wait_done(env, r.json()["ids"][0])
    assert sum(len(p.calls) for p in env.base._providers.values()) == before
    first = next(d for d in done if d["strategy"] == "unanimous_deo")
    assert again["summary"]["accuracy"] == first["summary"]["accuracy"]


async def test_api_validation(env):
    sha = await upload(env)
    assert (await env.post("/api/experiments", json={**BODY, "dataset_sha": sha})).status_code == 422
    assert (await env.post("/api/experiments", json={**BODY, "dataset_sha": sha, "strategy": "zzz"})).status_code == 422
    assert (await env.post("/api/experiments", json={**BODY, "dataset_sha": "f" * 64, "strategy": "direct"})).status_code == 422
    assert (await env.post("/api/datasets", json={"name": "x", "format": "jsonl", "content": "{bad"})).status_code == 422
    assert (await env.get("/api/datasets/not-a-hash")).status_code == 404
    assert (await env.get("/api/experiments/missing")).status_code == 404


async def test_api_calibrated_without_table_fails_honestly(env):
    sha = await upload(env)
    r = await env.post("/api/experiments", json={**BODY, "dataset_sha": sha, "strategy": "calibrated_deo"})
    e = await wait_done(env, r.json()["ids"][0])
    assert e["status"] == "failed" and "calibration" in e["summary"]["error"].lower()


async def test_api_calibration_then_calibrated_run(env):
    sha = await upload(env)
    r = await env.post("/api/calibrations", json={**BODY, "dataset_sha": sha, "strategy": "always_ensemble"})
    assert r.status_code == 202
    for _ in range(200):
        st = (await env.get(f"/api/calibrations/{sha}")).json()
        if st["status"] in ("completed", "failed"):
            break
        await asyncio.sleep(0.05)
    assert st["status"] == "completed" and set(st["table"]) == {"AA", "AB"}
    r = await env.post("/api/experiments", json={**BODY, "dataset_sha": sha, "strategy": "calibrated_deo",
                                                 "calibration_id": sha, "calibration_lambda": 1.0,
                                                 "strong_cost_estimate_usd": 0.01, "calibration_min_n": 1})
    e = await wait_done(env, r.json()["ids"][0])
    assert e["status"] == "completed"


def test_csv_export_neutralises_formula_injection():
    from app.experiments.service import to_csv
    out = to_csv([{"item_index": 0, "query": "=HYPERLINK(\"x\")", "gold": "+1"}])
    assert "'=HYPERLINK" in out and "'+1" in out


async def test_concurrent_cache_writes_of_same_key_do_not_fail(env):
    from app.experiments.cache import CachedResponse, DBResponseStore
    v = CachedResponse("x", 1, 2, 3.0)
    await asyncio.gather(*(DBResponseStore("u1").put("k" * 64, "p", "m", v) for _ in range(8)))
    got = await DBResponseStore("u1").get("k" * 64)
    assert got is not None and got.text == "x"


async def test_cache_failures_never_fail_a_request():
    from app.experiments.cache import CachingProvider
    from app.providers.base import GenerateRequest

    class BrokenStore:
        async def get(self, key): raise RuntimeError("db down")
        async def put(self, *a): raise RuntimeError("db down")

    inner = FakeProvider("a", {"m": "ok"})
    res = await CachingProvider(inner, BrokenStore()).generate(GenerateRequest("m", "q"))
    assert res.ok and res.text == "ok" and not res.cached


async def test_group_runs_sequentially_so_later_strategies_reuse_calls(env):
    sha = await upload(env)
    before = sum(len(p.calls) for p in env.base._providers.values())
    r = await env.post("/api/experiments", json={**BODY, "dataset_sha": sha,
                                                 "strategies": ["always_ensemble", "unanimous_deo"]})
    done = [await wait_done(env, i) for i in r.json()["ids"]]
    assert all(d["status"] == "completed" and d["summary"]["items_failed"] == 0 for d in done)
    # 2 items x 2 cheap models (ensemble) + 1 strong call for the one escalated item. Unanimous reuses the
    # cheap answers, so no cheap call is repeated.
    assert sum(len(p.calls) for p in env.base._providers.values()) - before == 5
