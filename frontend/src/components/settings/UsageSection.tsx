"use client";

import { useEffect, useState } from "react";
import { api, type Metrics } from "@/lib/api";
import { int, ms, pct, providerName, strategyName, usd, UNAVAILABLE } from "@/lib/format";
import { Section, Stat } from "../Section";
import { Notice } from "../ui";

export function UsageSection() {
  const [m, setM] = useState<Metrics | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { api<Metrics>("/metrics").then(setM).catch((e) => setError((e as Error).message)); }, []);

  return (
    <Section id="usage" title="Usage" intro="Computed from stored chat requests. Experiment runs are not included.">
      {error && <Notice tone="err">{error}</Notice>}
      {m && (m.total_requests === 0 ? (
        <p className="text-sm text-ink-2">No chat requests yet.</p>
      ) : (
        <>
          <dl className="grid grid-cols-2 gap-x-6 sm:grid-cols-4">
            <Stat label="Requests" value={int(m.total_requests)} />
            <Stat label="Model calls" value={int(m.total_model_calls)} />
            <Stat label="Average call latency" value={ms(m.avg_call_latency_ms)} />
            <Stat label="Average request latency" value={ms(m.avg_request_latency_ms)} />
            <Stat label="Escalation rate" value={pct(m.escalation_rate)} />
            <Stat label="Agreement rate" value={pct(m.agreement_rate)} note={`Over ${m.agreement_judged_requests} requests where models were compared`} />
            <Stat label="Provider error rate" value={pct(m.provider_error_rate)} />
            <Stat
              label="Estimated cost"
              value={m.estimated_cost.length ? m.estimated_cost.map((c) => `${usd(c.amount)}`).join(", ") : UNAVAILABLE}
              note={m.calls_with_unavailable_cost ? `${m.calls_with_unavailable_cost} calls have no price or usage and are excluded` : undefined}
            />
          </dl>
          <div className="mt-6 grid gap-8 md:grid-cols-2">
            <table className="w-full text-left text-sm">
              <caption className="mb-1 text-left text-sm font-medium">By provider</caption>
              <thead><tr className="text-ink-2"><th className="border-b border-line py-1 font-medium">Provider</th><th className="border-b border-line py-1 font-medium">Calls</th><th className="border-b border-line py-1 font-medium">Errors</th></tr></thead>
              <tbody>{m.by_provider.map((p) => <tr key={p.provider}><td className="border-b border-line py-1.5">{providerName(p.provider)}</td><td className="border-b border-line py-1.5">{p.calls}</td><td className="border-b border-line py-1.5">{p.errors} ({pct(p.error_rate, 0)})</td></tr>)}</tbody>
            </table>
            <table className="w-full text-left text-sm">
              <caption className="mb-1 text-left text-sm font-medium">By strategy</caption>
              <thead><tr className="text-ink-2"><th className="border-b border-line py-1 font-medium">Strategy</th><th className="border-b border-line py-1 font-medium">Requests</th><th className="border-b border-line py-1 font-medium">Escalated</th></tr></thead>
              <tbody>{m.by_strategy.map((p) => <tr key={p.strategy}><td className="border-b border-line py-1.5">{strategyName(p.strategy)}</td><td className="border-b border-line py-1.5">{p.requests}</td><td className="border-b border-line py-1.5">{p.escalated} ({pct(p.escalation_rate, 0)})</td></tr>)}</tbody>
            </table>
          </div>
          <ul className="mt-4 space-y-0.5 text-xs text-ink-2">{m.notes.map((n) => <li key={n}>{n}</li>)}</ul>
        </>
      ))}
    </Section>
  );
}
