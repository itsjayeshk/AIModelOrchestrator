"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { ArrowLeft } from "lucide-react";
import { API_URL, api, type Experiment, type ExperimentRow } from "@/lib/api";
import { ms, pct, strategyName, usd } from "@/lib/format";
import { MetricsView } from "@/components/experiments/MetricsView";
import { PageShell, Section } from "@/components/Section";
import { Button, Notice, StatusDot } from "@/components/ui";

const PAGE = 50;

export default function ExperimentDetail() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [exp, setExp] = useState<Experiment | null>(null);
  const [rows, setRows] = useState<ExperimentRow[]>([]);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const running = exp?.status === "running" || exp?.status === "pending";

  const load = useCallback(async () => {
    try {
      const e = await api<Experiment>(`/experiments/${id}`);
      setExp(e);
      setRows(await api<ExperimentRow[]>(`/experiments/${id}/results?offset=${offset}&limit=${PAGE}`));
      setError(null);
    } catch (err) { setError((err as Error).message); }
  }, [id, offset]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!running) return;
    const t = setTimeout(load, 2000);
    return () => clearTimeout(t);
  }, [running, load, exp]);

  async function cancel() { try { await api(`/experiments/${id}/cancel`, { method: "POST" }); } catch (e) { setError((e as Error).message); } }
  async function remove() {
    if (!window.confirm("Delete this experiment and its results?")) return;
    try { await api(`/experiments/${id}`, { method: "DELETE" }); router.push("/experiments"); } catch (e) { setError((e as Error).message); }
  }

  const total = exp?.summary.items_run ?? 0;
  return (
    <PageShell wide title={exp?.name ?? "Experiment"}>
      <div className="-mt-6 flex flex-wrap items-center justify-between gap-3">
        <Link href="/experiments" className="inline-flex items-center gap-1.5 text-sm text-ink-2 hover:text-ink"><ArrowLeft size={15} /> All experiments</Link>
        {exp && (
          <div className="flex items-center gap-2">
            {running && <Button onClick={cancel}>Cancel run</Button>}
            <a className="inline-flex h-9 items-center rounded-control border border-line-strong px-3.5 text-sm font-medium hover:bg-surface-2" href={`${API_URL}/api/experiments/${id}/export?format=json`}>Export JSON</a>
            <a className="inline-flex h-9 items-center rounded-control border border-line-strong px-3.5 text-sm font-medium hover:bg-surface-2" href={`${API_URL}/api/experiments/${id}/export?format=csv`}>Export CSV</a>
            {!running && <Button variant="danger" onClick={remove}>Delete</Button>}
          </div>
        )}
      </div>
      {error && <Notice tone="err">{error}</Notice>}
      {exp && (
        <>
          <dl className="grid gap-x-8 gap-y-1 text-sm sm:grid-cols-2">
            <div className="flex gap-2"><dt className="w-28 text-ink-2">Status</dt><dd className="inline-flex items-center gap-2"><StatusDot tone={exp.status === "completed" ? "ok" : exp.status === "failed" ? "err" : running ? "warn" : "off"} />{exp.status.replace("_", " ")}{running && exp.summary.progress ? `, ${exp.summary.progress.done} items done` : ""}</dd></div>
            <div className="flex gap-2"><dt className="w-28 text-ink-2">Strategy</dt><dd>{strategyName(exp.strategy)}</dd></div>
            <div className="flex gap-2"><dt className="w-28 text-ink-2">Dataset</dt><dd className="min-w-0 truncate" title={exp.dataset_sha256}>{exp.dataset_name}</dd></div>
            <div className="flex gap-2"><dt className="w-28 text-ink-2">Random seed</dt><dd>{exp.seed}</dd></div>
          </dl>
          <Section title="Results"><MetricsView s={exp.summary} /></Section>
          <Section title="Items" intro="One row per query. Correctness is blank when the dataset has no label for it.">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[820px] text-left text-sm">
                <thead><tr className="text-ink-2">{["#", "Query", "Ground truth", "Answer", "Correct", "Escalated", "Pattern", "Calls", "Cost", "Latency"].map((h) => <th key={h} className="border-b border-line py-1.5 pr-3 font-medium">{h}</th>)}</tr></thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.item_index} className="align-top">
                      <td className="border-b border-line py-2 pr-3 text-ink-2">{r.item_index}</td>
                      <td className="max-w-[16rem] border-b border-line py-2 pr-3"><div className="line-clamp-2" title={r.query}>{r.query}</div></td>
                      <td className="max-w-[9rem] border-b border-line py-2 pr-3"><div className="line-clamp-2">{r.gold ?? "None"}</div></td>
                      <td className="max-w-[12rem] border-b border-line py-2 pr-3"><div className="line-clamp-2" title={r.final_answer ?? ""}>{r.error ? <span className="text-err">{r.error}</span> : r.final_answer}</div></td>
                      <td className="border-b border-line py-2 pr-3">{r.correct == null ? "" : r.correct ? "Yes" : "No"}</td>
                      <td className="border-b border-line py-2 pr-3">{r.escalated ? "Yes" : "No"}</td>
                      <td className="border-b border-line py-2 pr-3 font-mono text-[13px]">{r.agreement_pattern ?? ""}</td>
                      <td className="border-b border-line py-2 pr-3">{r.n_calls}</td>
                      <td className="border-b border-line py-2 pr-3">{usd(r.cost_usd)}</td>
                      <td className="border-b border-line py-2 pr-3">{ms(r.latency_ms)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="mt-3 flex items-center gap-2">
              <Button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous</Button>
              <Button disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>Next</Button>
              <span className="text-sm text-ink-2">{total ? `${offset + 1} to ${Math.min(offset + PAGE, total)} of ${total}` : ""}</span>
            </div>
          </Section>
          <Section title="Configuration" intro="Everything needed to repeat this run.">
            <pre className="overflow-x-auto rounded-block bg-surface p-4 font-mono text-xs">{JSON.stringify({ dataset_sha256: exp.dataset_sha256, ...exp.config }, null, 2)}</pre>
            <p className="mt-2 text-xs text-ink-2">Accuracy {pct(exp.summary.accuracy?.value)} is computed on labelled items only.</p>
          </Section>
        </>
      )}
    </PageShell>
  );
}
