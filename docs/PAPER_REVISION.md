# Paper revision kit: "When Do Cheap LLMs Need a Second Opinion?"

This file is for the authors. It does three things: (1) audits what the paper says about the system against what the code in this repository actually does, (2) gives replacement and new text that describes **only what is implemented**, and (3) gives protocols for the experiments the new features need.

**What this file does not contain: any new experimental result.** Every number the paper already reports comes from your offline benchmark pipeline and is not touched here. Every new result in this file is marked **TBD** and must come from a run you perform. Do not fill a TBD from memory, from a plot you remember, or from the stand-in servers used in development.

**Novelty and publishability are not established.** The author of this kit did not search the literature. Before submitting, search for prior work on each item in section 3 (for example label-free audits of agreement-based cascades, rule-based routers, agreement plus a hardness gate) and cite or drop accordingly. Whether a venue accepts the paper is the authors' and reviewers' call.

---

## 1. Claim audit: paper vs. repository

| Paper says | Repository today | Action |
|---|---|---|
| Abstract: "FastAPI, web and mobile clients, 11 strategies" | FastAPI + a **web** client only. 8 strategies are registered: Direct, Auto router, Unanimous, Majority, Progressive, Calibrated, Audit-gated, Always ensemble | Say "a web client" and "eight strategies", or add the missing ones |
| Baselines FrugalGPT-style cascade, ABC tiers, query-only router (TF-IDF + logistic regression), DEO + scorer, MoT / self-consistency, LLM-Blender, MoA | **Not in the application.** They belong to the offline benchmark pipeline, whose code is not in this repository. The app has a rule-based Auto router (not trained) | Either release the pipeline beside the app, or state clearly that the app implements DEO and simple baselines and the comparison was run offline |
| Providers: "commercial APIs" incl. Anthropic, OpenAI | Adapters: Gemini, Groq, OpenRouter, Ollama. Claude and GPT models are reachable only through OpenRouter | Describe the adapters accurately |
| Complexity estimator (scikit-learn) | Not present. Query analysis is fixed rules (`orchestration/router.py`) | Remove, or describe the rule-based analyser |
| Redis cache | Response cache is a database table (replay for experiments) | Reword |
| Flutter / mobile client | Not present | Remove |
| "43 tests" | 194 backend tests (9 live-provider tests skipped) and 24 frontend tests, plus browser runs against stand-in servers | Update the count and say what the tests are |
| Online label-free audit (Section III-B) | **Implemented** as Audit-gated DEO: observations on every escalation plus a random share of accepted queries; a pattern is accepted at ≥ N observations with ≤ 2% difference; patterns seen < 5 times always escalate. N = 30 online (setting), 50 in experiments | Use section 2.3 |
| Calibrated rule `Q_S(p) − Q_T(p) ≤ λ c_S(p)`, pattern includes voted label | Implemented (`calibrated_deo`, option `calibration_include_label`) | Keep |
| Progressive rule, k=3 | Implemented | Keep |
| Synthesising escalation (MoA-style) | Implemented as `escalation_mode = synthesize` | Keep |
| Latency = slowest tier member + S | Cheap calls run in parallel; latency is measured per request and p50/p95 are reported (only for live calls, never for cache replays) | Keep |
| Metrics: McNemar, paired bootstrap, regret, AUROC, APGR, label-budget study | McNemar (exact), paired bootstrap, regret and AUROC are implemented for experiment runs. **APGR and the label-budget study are not in the app** | Keep APGR/label-budget as offline-pipeline results |
| Self-consistency baseline (RQ3) | **Not implemented in the app** | Keep RQ3 as an offline result only |
| Template placeholders `XXX-X-XXXX-XXXX-X/XX/$XX.00 ©20XX IEEE` | Still present in the paper text | Replace with the venue's real notice |

## 2. New text, written to match the code

Paste and adapt. Bracketed items are for you to decide. Nothing below claims a measured benefit.

### 2.1 System overview (replaces the current system section)

> AIModelOrchestrator is an open-source system (FastAPI back end, Next.js web client) that exposes each strategy behind one streaming API. It has adapters for Google Gemini, Groq, OpenRouter and Ollama. A request runs through an execution context that calls the tier members in parallel, canonicalises their answers, clusters them, applies the strategy's accept/escalate rule, and records a trace of every call: provider, model, status, token counts, latency, estimated cost, and the decision with its reason. Cost is computed only from a user-supplied price with a stated source and date and from provider-reported token counts; otherwise it is reported as unavailable. A fallback (no strong model configured, budget limit, strong-model failure) is never silent: it is a recorded warning. Experiments run any strategy over a labelled dataset, store a content hash of the data, record every model response so that runs can be replayed exactly, and report accuracy with Wilson intervals, cost, escalation rate, p50/p95 latency, AUROC, and routing precision and recall.

### 2.2 Per-user provider keys and multi-tenant isolation (new)

> A deployment serves several people who each hold their own provider credentials. Each account stores its own API keys. Keys are checked with the provider when saved, encrypted at rest with a symmetric key held outside the database, and never returned by the API: the interface shows only the last four characters. The set of models offered to a user, and the set of providers the orchestrator may call for them, is derived from the keys that user holds, so an account cannot invoke, or even list, a provider it has no key for. Conversations, traces, experiments, datasets, calibration tables, audit observations and cached model responses are scoped to the account; the response-cache key includes the account identifier so that one account can never be served another account's model output. Passwords are hashed with scrypt; sessions are server-side records identified by an `httpOnly`, `SameSite=Lax` cookie whose value is stored only as a hash; state-changing requests require a custom header as a cross-site request defence; sign-in attempts are throttled. Endpoint addresses (Ollama, an OpenRouter gateway) are server configuration, not user input, to avoid server-side request forgery.

*Be careful with this paragraph:* it describes design and unit/integration tests. It has not had an independent security review, and it has no email verification, password reset, key rotation or multi-factor sign-in. Say so in the limitations.

### 2.3 Audit-gated DEO (implements Section III-B's online audit)

> **Audit-gated DEO** removes the need for a labelled calibration set. For every query the tier answers in parallel and the vote yields an agreement pattern p (for example AA, AAB). The system keeps, per user, counts n(p) of how often p was observed together with the strong model's answer, and d(p) of how often the vote differed from that answer. An observation arises (i) whenever the query is escalated, at no extra cost, and (ii) with probability r on an accepted query, for which the strong model is called only to audit; the user still receives the accepted cheap-tier answer. A pattern is accepted when n(p) ≥ N and d(p)/n(p) ≤ δ; patterns with n(p) < 5 always escalate. [State r, N, δ. The application defaults are r = 0.05, N = 30 online and 50 offline, δ = 2%.] Ties and failed tier members escalate and create no observation. Because the strong model is not an oracle, d(p)/n(p) is a proxy for avoidable error, not a measured accuracy.
>
> *Consequence to report honestly:* the policy starts with an empty table and escalates almost everything until patterns accumulate observations. Report the cold-start cost and the number of queries to convergence (E1 below).

### 2.4 Hardness gate (new, optional)

> The **hardness gate** is a pre-registered guard against agree-but-wrong answers on hard queries (Section V-E). When enabled, an accepted answer is overridden and the query is escalated if a fixed-rule analyser (length, rigour and proof cues, math and reasoning categories, code blocks) rates the query "high". The analyser is not trained and has not been validated against error rates; whether it helps is an empirical question (E2).

### 2.5 Tier-health warnings (new)

> Because errors correlate within a developer (Section V-E), the configuration interface warns when two or more cheap-tier models share a developer (a name-based lookup), when the tier has fewer than three members, when a model is repeated, and when the strong model is also in the cheap tier or shares a developer with it. These are heuristics over model names, not measurements. [Optionally validate against your correlation results: do flagged tiers have higher agree-but-wrong rates? (E4)]

### 2.6 Rule-based automatic model choice (new, a query-only baseline)

> The application can choose one model per message with fixed rules: a category (code, math, translation, summarisation, writing, analysis, short question, general), a difficulty (low, medium, high), and either a user-assigned model for the category or the strong model from a chosen difficulty upward. It is a query-only router in the sense of Section IV-B but uses no training and no data. It has not been benchmarked; E3 compares it with the trained query-only router and with DEO.

### 2.7 Paired statistics in the tool (new)

> The experiment module compares two runs on the same dataset item by item: exact McNemar test on discordant pairs, a paired bootstrap interval for the accuracy difference, and the regret of A relative to B (the share of items where A is wrong and B is right; when B is the strong model run directly this is A's avoidable-error rate). Unlabelled or failed items are counted and excluded from the pairing, never silently dropped. No multiple-comparison correction is applied.

### 2.8 Suggested abstract edit

Replace "(FastAPI, web and mobile clients, 11 strategies)" by "(FastAPI and a web client, with per-user encrypted provider keys, eight strategies including a label-free audit-gated variant of DEO)". Add a clause on the audit-gated policy **only after E1 has produced a result** you can state.

### 2.9 Contribution list edit

Contribution (2) can add "a label-free, online audit-gated variant" once E1 exists. Contribution (5) can add "per-user encrypted key handling" as a system property (not a research contribution). Do not claim novelty for items in 2.2, 2.5, 2.6 or 2.7 without a literature check.

## 3. Experiments the new features need (all results TBD)

Run each on your benchmark (the same 2023 and 2024 tiers as Table I) using the app's Experiments page or the offline pipeline. Fix seeds, record dataset hashes, and report the cache state. Use `research/compare_exports.py` for paired tests.

| # | Question | Setup | Report | Result |
|---|---|---|---|---|
| E1 | How much does the label-free audit cost, and how fast does it learn? | Audit-gated DEO vs Unanimous DEO vs Calibrated DEO (labels from a disjoint split) on one stream in fixed order; N=50, δ=2%, r∈{0, 0.02, 0.05, 0.1} | Accuracy − S (paired), cost % of S, escalation rate **as a function of items seen**, items until each common pattern is trusted | **TBD** |
| E2 | Does the hardness gate cut agree-but-wrong errors, and at what cost? | Unanimous k=2/3 with the gate off vs on | Agree-but-wrong rate, regret, escalation rate, cost, McNemar | **TBD** |
| E3 | Is the rule-based router any good? | Auto router (cheap-first, strong from "high") vs trained query-only router vs best cheap model vs S | Accuracy − S, cost, regret, AUROC of "high" as a predictor of cheap-model error | **TBD** |
| E4 | Do tier-health warnings flag riskier tiers? | Tiers with and without a same-developer pair, same size | Agree-but-wrong rate, AUROC of disagreement | **TBD** |
| E5 | Is the audit estimate trustworthy? | Compare d(p)/n(p) against labelled error of the vote and of S per pattern | Calibration plot: audit difference rate vs labelled avoidable error; correlation | **TBD** |
| E6 | Does the audit detect silent degradation? | Replay a stream where one tier member's quality drops (swap in a weaker model mid-stream) | Items until a trusted pattern loses trust | **TBD** |

For every row: state the sample size, the number of seeds or stream orderings (audit results depend on order), and confidence intervals. If a result is negative or null, report it.

Statistics notes: the McNemar test uses only discordant items and has little power when few exist; the bootstrap resamples items only; with many comparisons, correct the p-values yourself (for example Holm).

## 4. Limitations paragraph (add)

> The application has been exercised against scripted and stand-in model servers and mocked provider clients; the adapters have not been validated across providers' full behaviour. Audit-gated DEO treats the strong model's answer as a reference, so its guarantees are bounded by that model's own errors and by correlated errors between the strong and cheap models. The rule-based analyser and the hardness gate are heuristics. Tier-health warnings are based on model names. Accounts are email and password only. Self-consistency and several offline baselines are not part of the released application.

## 5. Before you submit

- Verify novelty with a real literature search (items 2.3 to 2.7); add the related work you find.
- Replace the IEEE placeholders (`XXX-X-XXXX…`, `©20XX IEEE`) and check the venue's template, page limit and double-blind rules (remove author names and institution, and anonymise the repository link if required).
- Make sure code and data release terms are right: the FrugalGPT and MoT releases have their own licences, and provider terms may restrict redistributing model outputs.
- Re-check every number in the abstract against the tables; fix "11 strategies" and "web and mobile clients".
- Include the application's exact version or commit and the seeds so the reproduction commands in `docs/EXPERIMENTS.md` work.
- If a reviewer asks for results with real providers through the application itself, run E1 to E3 live and report cost from the application's trace (estimated from your own price entries, not billing data).
