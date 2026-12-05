"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { api, type Comparison, type Experiment } from "@/lib/api";
import { int, ms, num, pct, strategyName, usd } from "@/lib/format";
import { AccuracyCostChart } from "./AccuracyCostChart";
import { Button, Notice, StatusDot } from "../ui";

const statusText: Record<Experiment["status"], string> = {
  pending: "Queued", running: "Running", completed: "Completed", failed: "Failed", cancelled: "Cancelled", stopped_budget: "Stopped at budget",
};
const tone = (s: Experiment["status"]) => (s === "completed" ? "ok" : s === "failed" ? "err" : s === "running" || s === "pending" ? "warn" : "off") as "ok" | "err" | "warn" | "off";

function PairedTest({ a, b }: { a: Experiment; b: Experiment }) {
  const [res, setRes] = useState<Comparison | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    setRes(null);
    setErr(null);
    api<Comparison>(`/compare-experiments?a=${a.id}&b=${b.id}`).then(setRes).catch((e) => setErr((e as Error).message));
  }, [a.id, b.id]);
  if (err) return <Notice tone="warn">Paired test unavailable: {err}</Notice>;
  if (!res) return <p className="text-sm text-ink-2">Computing paired test</p>;
  if (!res.available) return <Notice tone="warn">{res.reason}</Notice>;
  const p = res.mcnemar_exact_p;
  return (
    <div className="space-y-2 text-sm">
      <h3 className="font-medium">Paired test: {strategyName(a.strategy)} (A) vs {strategyName(b.strategy)} (B)</h3>
      <p>
        {res.items_paired} items paired{res.items_dropped ? `, ${res.items_dropped} left out (unlabelled or failed in one run)` : ""}. A is right where B is wrong on {res.a_right_b_wrong} items; B is right where A is wrong on {res.a_wrong_b_right}.
      </p>
      <p>
        Accuracy difference (A − B): {num(res.bootstrap?.diff, 3)}, bootstrap 95% interval {res.bootstrap ? `${num(res.bootstrap.ci95[0], 3)} to ${num(res.bootstrap.ci95[1], 3)}` : "unavailable"}.
        McNemar exact p = {p == null ? "undefined (the runs never differ)" : p.toFixed(4)}.
      </p>
      <p className="text-ink-2">Where A got it wrong and B got it right: {pct(res.regret_a_vs_b)} of items. If B is the strong model run directly, this is A’s avoidable error.</p>
      <ul className="list-disc pl-5 text-xs text-ink-2">{res.notes?.map((n) => <li key={n}>{n}</li>)}</ul>
    </div>
  );
}

export function ExperimentList({ refreshKey }: { refreshKey: number }) {
  const [items, setItems] = useState<Experiment[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [tick, setTick] = useState(0);
  const active = items.some((e) => e.status === "running" || e.status === "pending");

  useEffect(() => {
    let stop = false;
    api<Experiment[]>("/experiments").then((l) => { if (!stop) { setItems(l); setError(null); } }).catch((e) => !stop && setError((e as Error).message));
    return () => { stop = true; };
  }, [refreshKey, tick]);
  useEffect(() => {
    if (!active) return;
    const t = setTimeout(() => setTick((x) => x + 1), 2000);
    return () => clearTimeout(t);
  }, [active, tick]);

  const compared = useMemo(() => items.filter((e) => picked.includes(e.id)), [items, picked]);
  const mixed = new Set(compared.map((e) => `${e.dataset_sha256}|${e.seed}|${(e.config as { limit?: number } | undefined)?.limit ?? ""}`)).size > 1;

  if (error) return <Notice tone="err">{error}</Notice>;
  if (items.length === 0) return <p className="text-sm text-ink-2">No experiments yet. Add a dataset and run one above.</p>;

  return (
    <div className="space-y-8">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[760px] text-left text-sm">
          <thead>
            <tr className="text-ink-2">
              <th className="w-8 border-b border-line py-1.5"><span className="sr-only">Select to compare</span></th>
              {["Name", "Strategy", "Status", "Accuracy", "Cost per query", "Escalation", "Started"].map((h) => <th key={h} className="border-b border-line py-1.5 pr-4 font-medium">{h}</th>)}
            </tr>
          </thead>
          <tbody>
            {items.map((e) => (
              <tr key={e.id}>
                <td className="border-b border-line py-2"><input type="checkbox" aria-label={`Compare ${e.name}`} checked={picked.includes(e.id)} onChange={(ev) => setPicked((p) => ev.target.checked ? [...p, e.id] : p.filter((x) => x !== e.id))} /></td>
                <td className="border-b border-line py-2 pr-4"><Link className="underline decoration-line-strong underline-offset-2 hover:decoration-ink" href={`/experiments/${e.id}`}>{e.name}</Link><div className="text-xs text-ink-2">{e.dataset_name}</div></td>
                <td className="border-b border-line py-2 pr-4">{strategyName(e.strategy)}</td>
                <td className="border-b border-line py-2 pr-4"><span className="inline-flex items-center gap-2"><StatusDot tone={tone(e.status)} />{statusText[e.status]}{e.status === "running" && e.summary.progress ? `, ${e.summary.progress.done} done` : ""}</span></td>
                <td className="border-b border-line py-2 pr-4">{pct(e.summary.accuracy?.value)}</td>
                <td className="border-b border-line py-2 pr-4">{usd(e.summary.cost?.per_query_usd)}</td>
                <td className="border-b border-line py-2 pr-4">{pct(e.summary.escalation_rate)}</td>
                <td className="border-b border-line py-2 text-ink-2">{new Date(e.created_at).toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {compared.length >= 2 && (
        <section aria-label="Comparison" className="space-y-6">
          <div className="flex items-center justify-between border-b border-line pb-2">
            <h2 className="text-base font-semibold">Comparison</h2>
            <Button variant="ghost" onClick={() => setPicked([])}>Clear</Button>
          </div>
          {mixed && <Notice tone="warn">These runs differ in dataset, seed or item limit, so their numbers are not directly comparable.</Notice>}
          {compared.length === 2 && !mixed && <PairedTest a={compared[0]} b={compared[1]} />}
          <AccuracyCostChart experiments={compared} />
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-sm">
              <thead><tr className="text-ink-2"><th className="border-b border-line py-1.5 pr-4 font-medium">Metric</th>{compared.map((e) => <th key={e.id} className="border-b border-line py-1.5 pr-4 font-medium">{strategyName(e.strategy)}</th>)}</tr></thead>
              <tbody>
                {([
                  ["Accuracy", (e: Experiment) => pct(e.summary.accuracy?.value)],
                  ["Macro F1", (e: Experiment) => num(e.summary.classification?.macro_f1)],
                  ["Cost per query", (e: Experiment) => usd(e.summary.cost?.per_query_usd)],
                  ["Total estimated cost", (e: Experiment) => usd(e.summary.cost?.total_usd)],
                  ["Escalation rate", (e: Experiment) => pct(e.summary.escalation_rate)],
                  ["Mean model calls", (e: Experiment) => num(e.summary.mean_model_calls, 2)],
                  ["Mean latency", (e: Experiment) => ms(e.summary.latency_ms?.mean)],
                  ["95th percentile latency", (e: Experiment) => ms(e.summary.latency_ms?.p95)],
                  ["Agreement rate", (e: Experiment) => pct(e.summary.agreement?.agreement_rate)],
                  ["AUROC, disagreement vs cheap error", (e: Experiment) => num(e.summary.agreement?.auroc_disagreement_detects_cheap_error)],
                  ["Items run", (e: Experiment) => int(e.summary.items_run)],
                ] as [string, (e: Experiment) => string][]).map(([label, fn]) => (
                  <tr key={label}><th scope="row" className="border-b border-line py-2 pr-4 text-left font-normal text-ink-2">{label}</th>{compared.map((e) => <td key={e.id} className="border-b border-line py-2 pr-4">{fn(e)}</td>)}</tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
