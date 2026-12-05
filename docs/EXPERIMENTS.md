# Experiments and reproduction

## Datasets
Upload JSONL, CSV or JSON. The query column may be named `query`, `question`, `prompt`, `input` or `text`; ground truth `answer`, `gold`, `label`, `target` or `output`. Datasets are stored by sha256, and experiments record that hash. Items without ground truth are excluded from accuracy.

## Running
Choose a dataset, strategy, cheap pool, strong model, comparator, budgets (`max_model_calls`, `max_budget_usd`), seed, and item limit. Selecting several strategies runs them one after another on the same items. Results show accuracy with a Wilson interval, cost per query, escalation rate, latency, and where supported AUROC, macro precision/recall/F1 (not reported above 20 classes), and routing precision/recall. Cost shows Unavailable unless every call had a price and token counts. Latency uses only items where every call was live.

## Calibrated strategy
Build a calibration table from a labelled run, then reference it by id. Build it on data **disjoint from the evaluation set**; evaluating on the data a table was built from leaks labels and inflates results (the UI warns).

## Audit-gated strategy
Runs with an empty audit table that is learned during the run, item by item (offline default: 50 observations per pattern before trusting it). Results include the learned table. Early items escalate heavily, so use a long enough run; report that cold-start cost honestly.

## Comparing two runs
Run both strategies on the **same dataset, seed and limit**, then tick both on the Experiments page (or call `/api/compare-experiments`, or run `research/compare_exports.py` on two exported JSON files). You get the exact McNemar test on discordant items, a paired bootstrap 95% interval for the accuracy difference, and regret (items A got wrong that B got right). No correction for multiple comparisons is applied.

## Reproducing a run
1. Export JSON from the experiment page. It holds the config, seed, dataset sha256 and per-item results.
2. Upload the same dataset (the hash must match) and recreate the experiment with the same config and seed.
3. With `use_cache` on, identical requests replay from the response cache, so the replay is exact; cached items are marked and excluded from latency.
4. Without the cache, live providers may answer differently run to run even at temperature 0. Treat live reruns as statistically comparable, not identical.
5. Export CSV for spreadsheets. Cells that could be read as formulas are neutralised.

No benchmark numbers are bundled and none should be quoted from this repository: results come only from runs you perform with your own models and data.
