"use client";

import type { ExperimentSummary } from "@/lib/api";
import { int, ms, num, pct, usd, UNAVAILABLE } from "@/lib/format";
import { Section, Stat } from "../Section";
import { Notice } from "../ui";

export function MetricsView({ s }: { s: ExperimentSummary }) {
  if (s.error) return <Notice tone="err">{s.error}</Notice>;
  if (s.items_run == null) return <p className="text-sm text-ink-2">No results yet.</p>;
  const acc = s.accuracy;
  const cls = s.classification;
  const ag = s.agreement;
  const ro = s.routing;
  return (
    <div className="space-y-10">
      <p className="text-sm text-ink-2">
        {s.items_run} of {s.items_total} items run{s.items_failed ? `, ${s.items_failed} failed` : ""}
        {s.stopped_reason ? `. Stopped early: ${s.stopped_reason === "budget" ? "budget reached" : s.stopped_reason}` : ""}.
        {" "}{s.items_labelled} had ground-truth labels.
      </p>

      <Section title="Correctness" intro="Only computed on items that have a ground-truth label.">
        {acc ? (
          <dl className="grid grid-cols-2 gap-x-6 sm:grid-cols-4">
            <Stat label="Accuracy" value={pct(acc.value)} note={acc.wilson_95 ? `95% interval ${pct(acc.wilson_95[0])} to ${pct(acc.wilson_95[1])}, n=${acc.n}` : `n=${acc.n}`} />
            {cls?.available ? (
              <>
                <Stat label="Macro precision" value={num(cls.macro_precision)} note={`${cls.classes} classes`} />
                <Stat label="Macro recall" value={num(cls.macro_recall)} />
                <Stat label="Macro F1" value={num(cls.macro_f1)} />
              </>
            ) : (
              <div className="col-span-3 py-2 text-sm text-ink-2">Precision, recall and F1: {UNAVAILABLE}. {cls?.reason}</div>
            )}
          </dl>
        ) : <p className="text-sm text-ink-2">Accuracy is {UNAVAILABLE.toLowerCase()}: this dataset has no ground-truth labels.</p>}
      </Section>

      <Section title="Cost and latency">
        <dl className="grid grid-cols-2 gap-x-6 sm:grid-cols-4">
          <Stat label="Cost per query" value={usd(s.cost?.per_query_usd)} note={s.cost && !s.cost.complete ? `Known for ${s.cost.queries_with_known_cost} of ${s.cost.queries_total} queries` : undefined} />
          <Stat label="Total estimated cost" value={usd(s.cost?.total_usd)} />
          <Stat label="Mean model calls" value={num(s.mean_model_calls, 2)} />
          <Stat label="Escalation rate" value={pct(s.escalation_rate)} />
          <Stat label="Mean latency" value={ms(s.latency_ms?.mean)} note={s.latency_ms?.items_total != null ? `Measured live on ${s.latency_ms.items_measured_live} of ${s.latency_ms.items_total} items` : undefined} />
          <Stat label="Median latency" value={ms(s.latency_ms?.p50)} />
          <Stat label="95th percentile latency" value={ms(s.latency_ms?.p95)} />
        </dl>
        <p className="mt-2 max-w-[70ch] text-xs text-ink-2">{s.cost?.note} {s.latency_ms?.note}</p>
      </Section>

      <Section title="Agreement" intro="How the cheap models agreed with each other. This is separate from whether they were right.">
        {ag && ag.judged > 0 ? (
          <dl className="grid grid-cols-2 gap-x-6 sm:grid-cols-4">
            <Stat label="Agreement rate" value={pct(ag.agreement_rate)} note={`${ag.judged} items compared`} />
            <Stat label="Mean vote share" value={pct(ag.mean_vote_share)} />
            <Stat label="AUROC, disagreement vs cheap error" value={num(ag.auroc_disagreement_detects_cheap_error)} note={ag.auroc_disagreement_detects_cheap_error == null ? "Needs both correct and incorrect cheap answers" : "0.5 is chance"} />
            <Stat label="Cheap error rate when they agree" value={pct(ag.cheap_error_rate_when_agreed)} />
            <Stat label="Cheap error rate when they disagree" value={pct(ag.cheap_error_rate_when_disagreed)} />
            <Stat label="Agreed but wrong, of all items" value={pct(ag.agree_but_wrong_rate_overall)} />
          </dl>
        ) : <p className="text-sm text-ink-2">Not applicable: this strategy does not compare several models.</p>}
      </Section>

      <Section title="Routing" intro="Whether escalation went to the queries that needed it.">
        {ro && ro.escalation_recall_of_cheap_errors !== undefined ? (
          <>
            <dl className="grid grid-cols-2 gap-x-6 sm:grid-cols-4">
              <Stat label="Cheap errors that were escalated" value={pct(ro.escalation_recall_of_cheap_errors)} />
              <Stat label="Escalations that were needed" value={pct(ro.escalation_precision)} note="Share of escalated queries where the cheap answer was wrong" />
            </dl>
            {ro.not_computed?.length ? <p className="mt-2 text-xs text-ink-2">Not computed: {ro.not_computed.join("; ")}.</p> : null}
          </>
        ) : <p className="text-sm text-ink-2">{ro?.reason ?? UNAVAILABLE}</p>}
      </Section>

      {s.audit_table && (
        <Section title="Audit table learned during this run" intro="Label-free counts: how often the strong model’s answer differed from the cheap-tier vote, per agreement pattern. The table starts empty and grows as the run goes.">
          {Object.keys(s.audit_table).length === 0 ? <p className="text-sm text-ink-2">No observations were recorded.</p> : (
            <table className="text-sm">
              <thead className="text-xs text-ink-2"><tr><th className="py-1 pr-6 text-left font-medium">Pattern</th><th className="pr-6 text-left font-medium">Observed</th><th className="text-left font-medium">Differed</th></tr></thead>
              <tbody>{Object.entries(s.audit_table).map(([k, v]) => <tr key={k}><td className="py-1 pr-6 font-mono">{k}</td><td className="pr-6">{int(v.n)}</td><td>{int(v.differed)}</td></tr>)}</tbody>
            </table>
          )}
        </Section>
      )}

      {s.failure_reasons && Object.keys(s.failure_reasons).length > 0 && (
        <Section title="Failures">
          <ul className="text-sm">{Object.entries(s.failure_reasons).map(([k, v]) => <li key={k}>{int(v)} × {k}</li>)}</ul>
        </Section>
      )}
    </div>
  );
}
