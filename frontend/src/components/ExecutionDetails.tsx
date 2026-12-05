"use client";

import { useId, useState } from "react";
import { ChevronRight } from "lucide-react";
import type { CallDetail, Execution, TraceEvent } from "@/lib/api";
import { costLabel, int, ms, providerName, strategyName, UNAVAILABLE } from "@/lib/format";
import { timeline, type Tone } from "@/lib/trace";
import { cx } from "./ui";

const dotTone: Record<Tone, string> = {
  neutral: "bg-line-strong",
  ok: "bg-ok",
  warn: "bg-warn",
  err: "bg-err",
};

/** The timeline: one line per recorded event, on a thin vertical rule. */
export function Timeline({ events, live = false }: { events: TraceEvent[]; live?: boolean }) {
  const items = timeline(events);
  return (
    <ol className="relative ml-[5px] border-l border-line-strong">
      {items.map((it, i) => (
        <li key={it.seq} className="relative pb-3.5 pl-5 last:pb-0">
          <span
            aria-hidden
            className={cx(
              "absolute -left-[5.5px] top-[7px] h-[10px] w-[10px] rounded-full ring-4 ring-bg",
              live && i === items.length - 1 ? "border-2 border-ink bg-bg" : dotTone[it.tone],
            )}
          />
          <p className="text-sm leading-snug text-ink">{it.text}</p>
          {it.detail && <p className="mt-0.5 text-xs leading-snug text-ink-2">{it.detail}</p>}
        </li>
      ))}
    </ol>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[8.5rem_1fr] gap-3 py-1.5 text-sm max-sm:grid-cols-1 max-sm:gap-0">
      <dt className="text-ink-2">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  );
}

function agreementText(x: Execution): string {
  const a = x.agreement;
  if (a.agreed === null) return "Not applicable for this strategy";
  const method = a.method ? `${a.method} comparison` : "";
  const bits = [a.agreed ? "All answering models agree" : "Models disagree", a.pattern ? `pattern ${a.pattern}` : "", method].filter(Boolean);
  return bits.join(", ");
}

function summaryLine(x: Execution): string {
  const parts = [strategyName(x.strategy)];
  if (x.agreement.agreed !== null || x.strategy !== "direct" && x.strategy !== "auto_router") parts.push(x.escalated ? "escalated" : "not escalated");
  parts.push(`${x.model_call_count} ${x.model_call_count === 1 ? "call" : "calls"}`);
  parts.push(ms(x.latency_ms));
  return parts.join(", ");
}

const statusLabel: Record<string, string> = {
  success: "Succeeded", error: "Failed", timeout: "Timed out", not_configured: "Not configured",
  unavailable: "Unavailable", rate_limited: "Rate limited",
};

function CallsTable({ calls }: { calls: CallDetail[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] border-collapse text-left text-[13px]">
        <thead>
          <tr className="text-ink-2">
            {["Model", "Role", "Status", "Latency", "Tokens in / out", "Estimated cost"].map((h) => (
              <th key={h} className="border-b border-line py-1.5 pr-4 font-medium">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {calls.map((c, i) => {
            const cost = costLabel(c.cost);
            return (
              <tr key={i} className="align-top">
                <td className="border-b border-line py-2 pr-4">
                  <div>{providerName(c.provider)}</div>
                  <div className="font-mono text-xs text-ink-2">{c.model}</div>
                </td>
                <td className="border-b border-line py-2 pr-4 capitalize">{c.role}</td>
                <td className={cx("border-b border-line py-2 pr-4", c.status !== "success" && "text-err")}>
                  {statusLabel[c.status] ?? c.status}
                  {c.retries > 0 && <span className="text-ink-2">, {c.retries} {c.retries === 1 ? "retry" : "retries"}</span>}
                  {c.cached && <span className="text-ink-2">, replayed from cache</span>}
                  {c.error && <div className="text-xs">{c.error}</div>}
                </td>
                <td className="border-b border-line py-2 pr-4">{ms(c.latency_ms)}</td>
                <td className="border-b border-line py-2 pr-4">{c.input_tokens == null ? UNAVAILABLE : `${int(c.input_tokens)} / ${int(c.output_tokens)}`}</td>
                <td className="border-b border-line py-2 pr-4" title={cost.note}>{cost.value}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function ExecutionDetails({ execution: x, defaultOpen = false }: { execution: Execution; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();
  const cost = costLabel(x.cost);
  const tokens =
    x.tokens.input == null && x.tokens.output == null
      ? UNAVAILABLE
      : `${int(x.tokens.input)} in, ${int(x.tokens.output)} out${x.tokens.complete ? "" : " (partial: some calls did not report usage)"}`;

  return (
    <div className="mt-3">
      <button
        type="button" aria-expanded={open} aria-controls={id} onClick={() => setOpen((o) => !o)}
        className="group -ml-1 flex max-w-full items-center gap-1.5 rounded-control px-1 py-0.5 text-left text-[13px] text-ink-2 transition-colors hover:text-ink"
      >
        <ChevronRight size={14} className={cx("shrink-0 transition-transform", open && "rotate-90")} />
        <span className="font-medium text-ink">Execution details</span>
        <span className="truncate">{summaryLine(x)}</span>
      </button>

      {open && (
        <div id={id} className="mt-2 space-y-6 rounded-block border border-line bg-surface/50 p-4">
          {x.warnings.length > 0 && (
            <ul className="space-y-1" aria-label="Warnings">
              {x.warnings.map((w, i) => <li key={i} className="rounded-control bg-warn-bg px-3 py-1.5 text-sm text-warn">{w}</li>)}
            </ul>
          )}

          <dl className="divide-y divide-line">
            <Row label="Strategy">{strategyName(x.strategy)}</Row>
            <Row label="Models called">
              {x.model_call_count} {x.model_call_count === 1 ? "call" : "calls"} across {x.providers.length ? x.providers.map(providerName).join(", ") : "no providers"}
            </Row>
            <Row label="Agreement">{agreementText(x)}</Row>
            <Row label="Escalation">
              {x.escalated ? `Yes. ${x.escalation_reason ?? ""}` : x.escalation_reason ? `No. ${x.escalation_reason}` : "No"}
            </Row>
            <Row label="Answer from">{x.final_source ?? UNAVAILABLE}</Row>
            <Row label="Tokens">{tokens}</Row>
            <Row label="Estimated cost">
              {cost.value}
              {cost.note && <span className="block text-xs text-ink-2">{cost.note}</span>}
            </Row>
            <Row label="Latency">
              {ms(x.latency_ms)} <span className="text-xs text-ink-2">measured wall-clock for the whole request</span>
            </Row>
          </dl>

          <section aria-label="Timeline">
            <h3 className="mb-3 text-sm font-semibold">Timeline</h3>
            <Timeline events={x.events} />
          </section>

          <section aria-label="Model calls">
            <h3 className="mb-2 text-sm font-semibold">Model calls</h3>
            <CallsTable calls={x.calls} />
          </section>
        </div>
      )}
    </div>
  );
}
