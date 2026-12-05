"use client";

import { useEffect, useState } from "react";
import { api, type AuditStats, type TierWarning } from "@/lib/api";
import { Notice } from "../ui";

/** Heuristic warnings about the saved tiers. `version` changes after each save so the list refreshes. */
export function TierWarnings({ version }: { version: number }) {
  const [warnings, setWarnings] = useState<TierWarning[] | null>(null);
  useEffect(() => {
    api<{ warnings: TierWarning[] }>("/tier-health").then((r) => setWarnings(r.warnings)).catch(() => setWarnings(null));
  }, [version]);
  if (!warnings?.length) return null;
  return (
    <div className="space-y-1.5" aria-label="Tier warnings">
      {warnings.map((w) => (
        <Notice key={w.code} tone={w.code === "agree_but_wrong" ? "neutral" : "warn"}>{w.message}</Notice>
      ))}
      <p className="text-xs text-ink-2">These are name-based heuristics about your saved settings, not measurements of your models.</p>
    </div>
  );
}

/** What Audit-gated DEO has learned so far from the strong model's answers. */
export function AuditTable({ version }: { version: number }) {
  const [stats, setStats] = useState<AuditStats | null>(null);
  useEffect(() => {
    api<AuditStats>("/audit").then(setStats).catch(() => setStats(null));
  }, [version]);
  if (!stats) return null;
  if (!stats.patterns.length) return <p className="text-xs text-ink-2">Nothing learned yet. Chat with Audit-gated DEO and each escalation adds an observation.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <caption className="mb-1 text-left text-xs text-ink-2">
          A pattern is trusted after {stats.min_n} observations with at most {(stats.max_disagreement * 100).toFixed(0)}% differing from the strong model. “Differing” is not the same as wrong.
        </caption>
        <thead className="text-xs text-ink-2">
          <tr><th className="py-1 pr-4 font-medium">Pattern</th><th className="pr-4 font-medium">Observed</th><th className="pr-4 font-medium">Differed</th><th className="pr-4 font-medium">Rate</th><th className="font-medium">Status</th></tr>
        </thead>
        <tbody className="divide-y divide-line">
          {stats.patterns.map((p) => (
            <tr key={p.pattern}>
              <td className="py-1.5 pr-4 font-mono">{p.pattern}</td>
              <td className="pr-4">{p.n}</td>
              <td className="pr-4">{p.differed}</td>
              <td className="pr-4">{p.disagreement == null ? "—" : `${(p.disagreement * 100).toFixed(1)}%`}</td>
              <td>{p.trusted ? "Trusted" : "Still escalating"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
