import math

from app.experiments.stats import compare_runs, mcnemar_exact, paired_bootstrap
from tests.test_experiments import (  # noqa: F401
    BODY,
    env,  # noqa: F401
    upload,
    wait_done,
)


def test_mcnemar_exact_known_values():
    assert mcnemar_exact(0, 0) is None
    assert mcnemar_exact(5, 5) == 1.0
    # 0 vs 8 discordant: two-sided p = 2 * (1/2)^8 = 0.0078125
    assert math.isclose(mcnemar_exact(0, 8), 2 / 256)
    assert math.isclose(mcnemar_exact(1, 9), 2 * (1 + 10) / 1024)


def test_bootstrap_is_seeded_and_brackets_the_difference():
    a = [True] * 80 + [False] * 20
    b = [True] * 60 + [False] * 40
    r1, r2 = paired_bootstrap(a, b, seed=3), paired_bootstrap(a, b, seed=3)
    assert r1 == r2 and math.isclose(r1["diff"], 0.2)
    assert r1["ci95"][0] < 0.2 < r1["ci95"][1]
    assert paired_bootstrap([], []) is None


def row(i, correct, **kw):
    return {"item_index": i, "correct": correct, "error": None, "cost_usd": 0.01, "cost_kind": "estimated",
            "escalated": False, "n_calls": 2, **kw}


def test_compare_runs_pairs_only_common_labelled_items_and_counts_the_rest():
    a = [row(0, True), row(1, True), row(2, False), row(3, None), row(4, True, error="x"), row(9, True)]
    b = [row(0, True), row(1, False), row(2, True), row(3, True), row(4, True), row(5, True)]
    r = compare_runs(a, b)
    assert r["items_paired"] == 3 and r["items_dropped"] == 2 and r["items_only_in_one_run"] == 2
    assert (r["both_right"], r["a_right_b_wrong"], r["a_wrong_b_right"]) == (1, 1, 1)
    assert r["mcnemar_exact_p"] == 1.0 and r["regret_a_vs_b"] == 1 / 3
    assert r["notes"]


def test_compare_runs_without_pairs_says_so():
    assert compare_runs([row(0, None)], [row(0, True)])["available"] is False


async def test_compare_endpoint(env):  # noqa: F811
    sha = await upload(env)
    ids = []
    for strat in ("unanimous_deo", "always_ensemble"):
        r = await env.post("/api/experiments", json={**BODY, "dataset_sha": sha, "strategy": strat})
        ids.append(r.json()["ids"][0])
    for i in ids:
        await wait_done(env, i)
    r = await env.get(f"/api/compare-experiments?a={ids[0]}&b={ids[1]}")
    assert r.status_code == 200 and r.json()["items_paired"] == 2
    assert (await env.get(f"/api/compare-experiments?a={ids[0]}&b=nope")).status_code == 404
