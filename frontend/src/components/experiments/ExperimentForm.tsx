"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, type CalibrationStatus, type DatasetInfo, type ModelRef, type RegistryModel, type Strategy, type UserSettings } from "@/lib/api";
import { pct } from "@/lib/format";
import { ModelListEditor, ModelSelect, sortModels } from "../ModelPickers";
import { Button, Field, Group, inputClass, Notice } from "../ui";

const numOrNull = (v: string) => (v.trim() === "" ? null : Number(v));

function DatasetUpload({ onUploaded }: { onUploaded: (d: DatasetInfo) => void }) {
  const [name, setName] = useState("");
  const [fmt, setFmt] = useState<"jsonl" | "csv">("jsonl");
  const [content, setContent] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  async function onFile(f: File | undefined) {
    if (!f) return;
    setName((n) => n || f.name.replace(/\.[^.]+$/, ""));
    setFmt(f.name.toLowerCase().endsWith(".csv") ? "csv" : "jsonl");
    setContent(await f.text());
  }
  async function upload() {
    setBusy(true);
    setError(null);
    try {
      const d = await api<DatasetInfo>("/datasets", { method: "POST", body: JSON.stringify({ name: name.trim(), format: fmt, content }) });
      onUploaded(d);
      setContent("");
      setName("");
      if (fileRef.current) fileRef.current.value = "";
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <details className="rounded-block border border-line px-4 py-3">
      <summary className="cursor-pointer text-sm font-medium">Add a dataset</summary>
      <div className="mt-3 space-y-3">
        <p className="text-xs text-ink-2">JSONL (one object per line) or CSV. Each row needs a question field (<code>query</code>, <code>question</code> or <code>prompt</code>) and, for scoring, an <code>answer</code>.</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Name"><input className={inputClass} value={name} onChange={(e) => setName(e.target.value)} /></Field>
          <Field label="File"><input ref={fileRef} type="file" accept=".jsonl,.json,.csv,.txt" className="text-sm" onChange={(e) => onFile(e.target.files?.[0])} /></Field>
        </div>
        <Field label="Or paste rows">
          <textarea className={`${inputClass} min-h-24 font-mono text-xs`} value={content} onChange={(e) => setContent(e.target.value)} placeholder={'{"query": "…", "answer": "…"}'} />
        </Field>
        <label className="flex items-center gap-2 text-sm">Format
          <select className="rounded-control border border-line-strong bg-bg px-2 py-1 text-sm" value={fmt} onChange={(e) => setFmt(e.target.value as "jsonl" | "csv")}><option value="jsonl">JSONL</option><option value="csv">CSV</option></select>
        </label>
        {error && <Notice tone="err">{error}</Notice>}
        <Button variant="primary" disabled={busy || !name.trim() || !content.trim()} onClick={upload}>{busy ? "Uploading" : "Add dataset"}</Button>
      </div>
    </details>
  );
}

export function ExperimentForm({ onCreated }: { onCreated: () => void }) {
  const [datasets, setDatasets] = useState<DatasetInfo[]>([]);
  const [strategies, setStrategies] = useState<Strategy[]>([]);
  const [models, setModels] = useState<RegistryModel[]>([]);
  const [settings, setSettings] = useState<UserSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [started, setStarted] = useState<number | null>(null);

  const [name, setName] = useState("");
  const [dataset, setDataset] = useState("");
  const [chosen, setChosen] = useState<string[]>(["unanimous_deo"]);
  const [cheap, setCheap] = useState<ModelRef[]>([]);
  const [strong, setStrong] = useState<ModelRef | null>(null);
  const [direct, setDirect] = useState<ModelRef | null>(null);
  const [o, setO] = useState({
    comparator: "normalized", similarity_threshold: 0.8, majority_threshold: 0.5, answer_format: "free", escalation_mode: "answer",
    num_models: "", seed: 0, limit: "", max_budget_usd: "", shuffle: true, correctness: "exact", correctness_threshold: 0.5,
    use_cache: true, concurrency: 4, temperature: 0, calibration_id: "", calibration_lambda: "", strong_cost_estimate_usd: "", calibration_min_n: 5,
    hardness_gate: false, audit_rate: 0.05, audit_min_n: 50,
  });
  const set = <K extends keyof typeof o>(k: K, v: (typeof o)[K]) => setO((p) => ({ ...p, [k]: v }));

  const loadDatasets = useCallback(() => api<DatasetInfo[]>("/datasets").then(setDatasets), []);
  useEffect(() => {
    Promise.all([api<Strategy[]>("/strategies"), api<RegistryModel[]>("/models"), api<UserSettings>("/settings"), loadDatasets()])
      .then(([st, ms, us]) => {
        setStrategies(st); setModels(ms); setSettings(us);
        setCheap(us.cheap_models); setStrong(us.strong_model); setDirect(us.direct_model);
        setO((p) => ({ ...p, comparator: us.comparator, similarity_threshold: us.similarity_threshold, majority_threshold: us.majority_threshold, answer_format: us.answer_format, escalation_mode: us.escalation_mode }));
      })
      .catch((e) => setError((e as Error).message));
  }, [loadDatasets]);

  const sorted = sortModels(models, settings?.preferred_providers ?? []);
  const ds = datasets.find((d) => d.sha256 === dataset);
  const needsCal = chosen.includes("calibrated_deo");

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      const body = {
        name: name.trim(), dataset_sha: dataset, strategies: chosen, cheap_models: cheap, strong_model: strong, direct_model: direct,
        comparator: o.comparator, similarity_threshold: o.similarity_threshold, majority_threshold: o.majority_threshold,
        answer_format: o.answer_format, escalation_mode: o.escalation_mode, num_models: numOrNull(o.num_models), seed: o.seed,
        limit: numOrNull(o.limit), max_budget_usd: numOrNull(o.max_budget_usd), shuffle: o.shuffle, correctness: o.correctness,
        correctness_threshold: o.correctness_threshold, use_cache: o.use_cache, concurrency: o.concurrency, temperature: o.temperature,
        calibration_id: o.calibration_id || null, calibration_lambda: numOrNull(o.calibration_lambda),
        strong_cost_estimate_usd: numOrNull(o.strong_cost_estimate_usd), calibration_min_n: o.calibration_min_n,
        hardness_gate: o.hardness_gate, audit_rate: o.audit_rate, audit_min_n: o.audit_min_n,
      };
      await api("/experiments", { method: "POST", body: JSON.stringify(body) });
      setName("");
      setStarted(chosen.length);
      onCreated();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const toggle = (id: string) => setChosen((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]));
  const ready = name.trim() && dataset && chosen.length > 0;

  return (
    <div className="space-y-6">
      <DatasetUpload onUploaded={(d) => { void loadDatasets(); setDataset(d.sha256); setName((n) => n || `${d.name} run`); }} />

      <div className="grid gap-5 sm:grid-cols-2">
        <Field label="Experiment name"><input className={inputClass} value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Dataset" hint={ds ? `${ds.n_items} items, ${ds.n_labelled} with ground truth` : undefined}>
          <select className={inputClass} value={dataset} onChange={(e) => setDataset(e.target.value)}>
            <option value="">Choose a dataset</option>
            {datasets.map((d) => <option key={d.sha256} value={d.sha256}>{d.name}</option>)}
          </select>
        </Field>
      </div>

      <fieldset>
        <legend className="mb-1 text-sm font-medium">Strategies</legend>
        <p className="mb-2 text-xs text-ink-2">Pick several to run them on the same items and compare. Responses are cached, so strategies reuse identical model answers.</p>
        <div className="grid gap-x-6 gap-y-1.5 sm:grid-cols-2">
          {strategies.map((s) => (
            <label key={s.id} className="flex items-start gap-2 text-sm"><input className="mt-1" type="checkbox" checked={chosen.includes(s.id)} onChange={() => toggle(s.id)} /><span>{s.name}</span></label>
          ))}
        </div>
      </fieldset>

      <Group label="Cheap model pool" hint="Order matters. The number-of-models option uses the first k."><ModelListEditor value={cheap} onChange={setCheap} models={sorted} /></Group>
      <div className="grid gap-5 sm:grid-cols-2">
        <Field label="Escalation model"><ModelSelect label="Escalation model" value={strong} onChange={setStrong} models={sorted} /></Field>
        {chosen.includes("direct") && <Field label="Direct baseline model"><ModelSelect label="Direct model" value={direct} onChange={setDirect} models={sorted} emptyLabel="First cheap model" /></Field>}
      </div>

      <details className="rounded-block border border-line px-4 py-3">
        <summary className="cursor-pointer text-sm font-medium">Options</summary>
        <div className="mt-4 grid gap-5 sm:grid-cols-2">
          <Field label="Comparison"><select className={inputClass} value={o.comparator} onChange={(e) => set("comparator", e.target.value)}><option value="exact">Exact match</option><option value="normalized">Normalized text</option><option value="token_f1">Token F1</option></select></Field>
          {o.comparator === "token_f1" && <Field label="Similarity threshold"><input className={inputClass} type="number" min={0} max={1} step={0.05} value={o.similarity_threshold} onChange={(e) => set("similarity_threshold", Number(e.target.value))} /></Field>}
          <Field label="Answer format"><select className={inputClass} value={o.answer_format} onChange={(e) => set("answer_format", e.target.value)}><option value="free">Free text</option><option value="auto">Auto</option><option value="numeric">Number</option><option value="option">Option letter</option><option value="yes_no">Yes or no</option><option value="label">Label (from dataset answers)</option></select></Field>
          <Field label="Majority threshold"><input className={inputClass} type="number" min={0.05} max={1} step={0.05} value={o.majority_threshold} onChange={(e) => set("majority_threshold", Number(e.target.value))} /></Field>
          <Field label="Number of cheap models" hint="Empty uses all."><input className={inputClass} type="number" min={1} value={o.num_models} onChange={(e) => set("num_models", e.target.value)} /></Field>
          <Field label="Escalation mode"><select className={inputClass} value={o.escalation_mode} onChange={(e) => set("escalation_mode", e.target.value)}><option value="answer">Ask the original question</option><option value="synthesize">Show it the cheap answers</option></select></Field>
          <Field label="Random seed" hint="Controls which items are sampled."><input className={inputClass} type="number" value={o.seed} onChange={(e) => set("seed", Number(e.target.value))} /></Field>
          <Field label="Item limit" hint="Empty runs the whole dataset."><input className={inputClass} type="number" min={1} value={o.limit} onChange={(e) => set("limit", e.target.value)} /></Field>
          <Field label="Maximum budget, USD" hint="Stops the run once estimated spend reaches this."><input className={inputClass} type="number" min={0} step="any" value={o.max_budget_usd} onChange={(e) => set("max_budget_usd", e.target.value)} /></Field>
          <Field label="Temperature"><input className={inputClass} type="number" min={0} max={2} step={0.1} value={o.temperature} onChange={(e) => set("temperature", Number(e.target.value))} /></Field>
          <Field label="How correctness is judged"><select className={inputClass} value={o.correctness} onChange={(e) => set("correctness", e.target.value)}><option value="exact">Canonical answers match</option><option value="token_f1">Token F1 against ground truth</option></select></Field>
          {o.correctness === "token_f1" && <Field label="Correctness threshold"><input className={inputClass} type="number" min={0} max={1} step={0.05} value={o.correctness_threshold} onChange={(e) => set("correctness_threshold", Number(e.target.value))} /></Field>}
          {chosen.includes("audit_gated_deo") && <>
            <Field label="Audit-gated: observations before trusting a pattern" hint="The paper's offline setting is 50. The table starts empty for each run."><input className={inputClass} type="number" min={1} value={o.audit_min_n} onChange={(e) => set("audit_min_n", Number(e.target.value))} /></Field>
            <Field label="Audit-gated: share of accepted answers also checked" hint="0 to 1."><input className={inputClass} type="number" min={0} max={1} step={0.01} value={o.audit_rate} onChange={(e) => set("audit_rate", Number(e.target.value))} /></Field>
          </>}
          <Field label="Parallel items"><input className={inputClass} type="number" min={1} max={16} value={o.concurrency} onChange={(e) => set("concurrency", Number(e.target.value))} /></Field>
          <div className="space-y-2 pt-6">
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={o.shuffle} onChange={(e) => set("shuffle", e.target.checked)} /> Shuffle items using the seed</label>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={o.hardness_gate} onChange={(e) => set("hardness_gate", e.target.checked)} /> Hardness gate: escalate hard-looking queries</label>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={o.use_cache} onChange={(e) => set("use_cache", e.target.checked)} /> Reuse recorded model responses</label>
          </div>
        </div>
      </details>

      {needsCal && (
        <CalibrationPanel
          datasets={datasets} evalDataset={dataset} o={o} set={set}
          build={{ cheap, strong, comparator: o.comparator, similarity_threshold: o.similarity_threshold, answer_format: o.answer_format, seed: o.seed, limit: numOrNull(o.limit), correctness: o.correctness, correctness_threshold: o.correctness_threshold, use_cache: o.use_cache, concurrency: o.concurrency, temperature: o.temperature, num_models: numOrNull(o.num_models) }}
        />
      )}

      {error && <Notice tone="err">{error}</Notice>}
      <div className="flex items-center gap-3">
        <Button variant="primary" disabled={busy || !ready} onClick={() => { setStarted(null); void submit(); }}>{busy ? "Starting" : chosen.length > 1 ? `Run ${chosen.length} strategies` : "Run experiment"}</Button>
        {started !== null && <span role="status" className="text-sm text-ok">{started === 1 ? "Run started." : `${started} runs queued. They run one after another so later strategies reuse earlier answers.`} Progress is listed under Runs.</span>}
      </div>
      <p className="text-xs text-ink-2">Runs call real models and may incur provider charges. Set a limit or a budget on large datasets.</p>
    </div>
  );
}

function CalibrationPanel({ datasets, evalDataset, o, set, build }: {
  datasets: DatasetInfo[]; evalDataset: string; o: { calibration_id: string; calibration_lambda: string; strong_cost_estimate_usd: string; calibration_min_n: number };
  set: (k: "calibration_id" | "calibration_lambda" | "strong_cost_estimate_usd" | "calibration_min_n", v: never) => void; build: Record<string, unknown>;
}) {
  const [status, setStatus] = useState<CalibrationStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const sha = o.calibration_id;

  useEffect(() => {
    if (!sha) { setStatus(null); return; }
    let stop = false;
    const tick = async () => {
      try {
        const s = await api<CalibrationStatus>(`/calibrations/${sha}`);
        if (stop) return;
        setStatus(s);
        if (s.status === "running") setTimeout(tick, 1500);
      } catch (e) { if (!stop) setError((e as Error).message); }
    };
    void tick();
    return () => { stop = true; };
  }, [sha]);

  async function start() {
    setError(null);
    try {
      await api("/calibrations", { method: "POST", body: JSON.stringify({ name: "calibration", dataset_sha: sha, strategy: "always_ensemble", cheap_models: build.cheap, strong_model: build.strong, ...build }) });
      setStatus({ dataset_sha: sha, status: "running", table: {}, done: 0, total: null });
      const poll = async () => {
        const s = await api<CalibrationStatus>(`/calibrations/${sha}`);
        setStatus(s);
        if (s.status === "running") setTimeout(poll, 1500);
      };
      setTimeout(poll, 1000);
    } catch (e) { setError((e as Error).message); }
  }

  const labelled = datasets.filter((d) => d.n_labelled > 0);
  return (
    <fieldset className="rounded-block border border-line p-4">
      <legend className="px-1 text-sm font-medium">Calibration for Calibrated DEO</legend>
      <p className="mb-3 text-xs text-ink-2">The table records, for each agreement pattern, how often the cheap vote and the strong model were right on a labelled dataset.</p>
      <Notice tone="warn">Build the table from a different labelled dataset than the one you evaluate on. Using the same data lets the strategy see the answers and inflates its accuracy.</Notice>
      <div className="mt-4 grid gap-4 sm:grid-cols-2">
        <Field label="Calibration dataset">
          <select className={inputClass} value={o.calibration_id} onChange={(e) => set("calibration_id", e.target.value as never)}>
            <option value="">Choose a labelled dataset</option>
            {labelled.map((d) => <option key={d.sha256} value={d.sha256}>{d.name} ({d.n_labelled} labelled)</option>)}
          </select>
        </Field>
        <Field label="Minimum observations per pattern" hint="Rarer patterns always escalate."><input className={inputClass} type="number" min={1} value={o.calibration_min_n} onChange={(e) => set("calibration_min_n", Number(e.target.value) as never)} /></Field>
        <Field label="Cost weight (lambda)" hint="Accept when strong accuracy minus vote accuracy is at most lambda times the strong call cost."><input className={inputClass} type="number" min={0} step="any" value={o.calibration_lambda} onChange={(e) => set("calibration_lambda", e.target.value as never)} /></Field>
        <Field label="Strong call cost, USD"><input className={inputClass} type="number" min={0} step="any" value={o.strong_cost_estimate_usd} onChange={(e) => set("strong_cost_estimate_usd", e.target.value as never)} /></Field>
      </div>
      {sha && sha === evalDataset && <div className="mt-3"><Notice tone="warn">This is also the evaluation dataset.</Notice></div>}
      {error && <div className="mt-3"><Notice tone="err">{error}</Notice></div>}
      <div className="mt-4 flex items-center gap-3">
        <Button disabled={!sha || status?.status === "running"} onClick={start}>{Object.keys(status?.table ?? {}).length ? "Rebuild table" : "Build table"}</Button>
        {status?.status === "running" && <span role="status" className="text-sm text-ink-2">Building, {status.done ?? 0}{status.total ? ` of ${status.total}` : ""} items</span>}
        {status?.status === "failed" && <span role="alert" className="text-sm text-err">{status.error}</span>}
      </div>
      {status && Object.keys(status.table).length > 0 && (
        <table className="mt-4 w-full text-left text-sm">
          <thead><tr className="text-ink-2"><th className="border-b border-line py-1 font-medium">Pattern</th><th className="border-b border-line py-1 font-medium">Observations</th><th className="border-b border-line py-1 font-medium">Vote accuracy</th><th className="border-b border-line py-1 font-medium">Strong accuracy</th></tr></thead>
          <tbody>{Object.entries(status.table).map(([k, v]) => <tr key={k}><td className="border-b border-line py-1.5 font-mono text-[13px]">{k}</td><td className="border-b border-line py-1.5">{v.n}</td><td className="border-b border-line py-1.5">{pct(v.vote_accuracy)}</td><td className="border-b border-line py-1.5">{pct(v.strong_accuracy)}</td></tr>)}</tbody>
        </table>
      )}
      {status?.stats && <p className="mt-2 text-xs text-ink-2">{status.stats.used} of {status.stats.items} items used{status.stats.skipped_incomplete ? `, ${status.stats.skipped_incomplete} skipped because a cheap model failed` : ""}.</p>}
    </fieldset>
  );
}
