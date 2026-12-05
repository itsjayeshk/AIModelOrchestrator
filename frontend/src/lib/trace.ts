// Turns recorded trace events into plain-language timeline lines.
// Every line is derived from a stored event; nothing is inferred or embellished.

import type { TraceEvent } from "./api";
import { ms, strategyName, providerName, UNAVAILABLE } from "./format";

export type Tone = "neutral" | "ok" | "warn" | "err";
export type TimelineItem = { seq: number; text: string; detail?: string; tone: Tone };

const s = (v: unknown) => (typeof v === "string" ? v : v == null ? "" : String(v));
const model = (d: Record<string, unknown>) => `${providerName(s(d.provider))} / ${s(d.model)}`;

export function describeEvent(e: TraceEvent): TimelineItem | null {
  const d = e.detail;
  switch (e.kind) {
    case "request_received":
      return { seq: e.seq, text: "Request received", tone: "neutral" };
    case "strategy_selected":
      return { seq: e.seq, text: `Strategy: ${strategyName(s(d.strategy))}`, detail: s(d.strategy) === "direct" || s(d.strategy) === "auto_router" ? undefined : `Comparison method: ${s(d.comparator)}`, tone: "neutral" };
    case "model_call_started":
      return { seq: e.seq, text: `Calling ${model(d)}`, detail: s(d.role) === "strong" ? "Stronger model" : undefined, tone: "neutral" };
    case "model_call_finished": {
      const ok = d.status === "success";
      const tok = d.input_tokens != null && d.output_tokens != null ? `${d.input_tokens} in, ${d.output_tokens} out` : `tokens ${UNAVAILABLE.toLowerCase()}`;
      const bits = ok ? [ms(d.latency_ms as number | null), tok] : [s(d.error) || s(d.status)];
      if ((d.retries as number) > 0) bits.push(`${d.retries} retr${d.retries === 1 ? "y" : "ies"}`);
      return { seq: e.seq, text: ok ? `${model(d)} answered` : `${model(d)} failed`, detail: bits.join(", "), tone: ok ? "neutral" : "err" };
    }
    case "routing_decision": {
      const sig = Array.isArray(d.signals) ? (d.signals as string[]).join("; ") : "";
      return {
        seq: e.seq,
        text: `Routed to ${model(d)}`,
        detail: `Message looks like: ${s(d.category)}, ${s(d.complexity)} complexity. Chosen because of ${s(d.reason)}.${sig ? ` Signals: ${sig}.` : ""}`,
        tone: "neutral",
      };
    }
    case "responses_normalized":
      return { seq: e.seq, text: "Answers normalized", tone: "neutral" };
    case "agreement_evaluated": {
      const agreed = d.unanimous === true;
      return {
        seq: e.seq,
        text: agreed ? "Models agree" : "Models disagree",
        detail: `Pattern ${s(d.pattern) || "none"} (same letter means same answer), ${s(d.method)} comparison${d.tied ? ", tied" : ""}`,
        tone: agreed ? "ok" : "warn",
      };
    }
    case "progressive_third_model":
      return { seq: e.seq, text: "First two disagreed, asking a third model", tone: "warn" };
    case "calibration_lookup":
      return { seq: e.seq, text: d.found ? `Calibration entry found for ${s(d.key)}` : `No calibration entry for ${s(d.key)}`, detail: d.n != null ? `${d.n} observations` : undefined, tone: d.found ? "neutral" : "warn" };
    case "calibration_decision":
      return { seq: e.seq, text: "Expected gain compared with escalation price", detail: `Gain ${(d.expected_gain as number).toFixed(3)}, price ${(d.price as number).toFixed(3)}`, tone: "neutral" };
    case "decision":
      return d.action === "accept"
        ? { seq: e.seq, text: "Accepted the cheap-tier answer", detail: s(d.reason), tone: "ok" }
        : { seq: e.seq, text: "Escalating", detail: s(d.reason), tone: "warn" };
    case "escalation_started":
      return { seq: e.seq, text: `Escalated to ${providerName(s(d.provider))} / ${s(d.model)}`, detail: d.mode === "synthesize" ? "Shown the conflicting answers" : "Asked the original question", tone: "warn" };
    case "budget_limit":
      return { seq: e.seq, text: "Budget limit reached", detail: [s(d.limit), d.blocked ? `blocked ${s(d.blocked)}` : "", Array.isArray(d.skipped) ? `skipped ${(d.skipped as string[]).join(", ")}` : ""].filter(Boolean).join(", "), tone: "warn" };
    case "fallback":
      return { seq: e.seq, text: "Fallback used", detail: [s(d.why), s(d.error)].filter(Boolean).join(": "), tone: "err" };
    case "final_answer":
      return { seq: e.seq, text: "Final answer returned", detail: s(d.source), tone: "ok" };
    case "final_error":
      return { seq: e.seq, text: "No answer could be produced", detail: s(d.error), tone: "err" };
    default:
      return { seq: e.seq, text: e.kind.replace(/_/g, " "), tone: "neutral" };
  }
}

export function timeline(events: TraceEvent[]): TimelineItem[] {
  return events.map(describeEvent).filter((x): x is TimelineItem => x !== null);
}
