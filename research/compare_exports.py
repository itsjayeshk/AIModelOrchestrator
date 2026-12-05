#!/usr/bin/env python3
"""Paired comparison of two experiment exports (JSON from Experiments -> Export).

    python research/compare_exports.py run_a.json run_b.json [--seed 0]

Uses the same statistics as the app (exact McNemar, paired bootstrap CI, regret). Run from the repo root
with the backend virtualenv, or `pip install -e backend` first. Prints JSON; nothing is invented: items
that are unlabelled or failed in either run are counted and left out of the pairing.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.experiments.stats import compare_runs  # noqa: E402


def load(path):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    return d["experiment"], d["results"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    (ea, ra), (eb, rb) = load(args.a), load(args.b)
    if ea["dataset_sha256"] != eb["dataset_sha256"]:
        sys.exit("The two exports used different datasets; they cannot be paired.")
    out = {"a": {"name": ea["name"], "strategy": ea["strategy"]},
           "b": {"name": eb["name"], "strategy": eb["strategy"]}, **compare_runs(ra, rb, args.seed)}
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
