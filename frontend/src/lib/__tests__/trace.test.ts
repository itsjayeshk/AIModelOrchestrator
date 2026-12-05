import { describe, expect, it } from "vitest";
import type { TraceEvent } from "../api";
import { describeEvent, timeline } from "../trace";

const ev = (seq: number, kind: string, detail: Record<string, unknown> = {}): TraceEvent =>
  ({ seq, kind, detail, at: "2026-01-01T00:00:00+00:00" }) as TraceEvent;

describe("describeEvent", () => {
  it("does not show a comparator for the direct strategy", () => {
    expect(describeEvent(ev(1, "strategy_selected", { strategy: "direct", comparator: "x" }))?.detail).toBeUndefined();
    expect(describeEvent(ev(1, "strategy_selected", { strategy: "unanimous_deo", comparator: "normalized" }))?.detail).toContain("normalized");
  });
  it("reports a failed call with its error and error tone", () => {
    const item = describeEvent(ev(2, "model_call_finished", { provider: "ollama", model: "m", status: "error", error: "not reachable" }));
    expect(item?.tone).toBe("err");
    expect(item?.detail).toContain("not reachable");
  });
  it("shows tokens as unavailable instead of inventing them", () => {
    const item = describeEvent(ev(3, "model_call_finished", { provider: "groq", model: "m", status: "success", latency_ms: 100, input_tokens: null, output_tokens: null }));
    expect(item?.detail).toMatch(/unavailable/);
  });
  it("makes fallbacks visible as errors", () => {
    const item = describeEvent(ev(4, "fallback", { why: "strong model failed", error: "timeout" }));
    expect(item?.tone).toBe("err");
    expect(item?.detail).toContain("timeout");
  });
  it("distinguishes agreement from disagreement", () => {
    expect(describeEvent(ev(5, "agreement_evaluated", { unanimous: true, pattern: "AAA", method: "normalized" }))?.text).toBe("Models agree");
    expect(describeEvent(ev(5, "agreement_evaluated", { unanimous: false, pattern: "ABB", method: "normalized" }))?.text).toBe("Models disagree");
  });
  it("explains a routing decision with its signals", () => {
    const item = describeEvent(ev(7, "routing_decision", { provider: "groq", model: "m", category: "code", complexity: "high", reason: "your rule for 'code' messages", signals: ["contains a code block"] }));
    expect(item?.text).toBe("Routed to Groq / m");
    expect(item?.detail).toContain("code, high complexity");
    expect(item?.detail).toContain("contains a code block");
  });
  it("keeps unknown event kinds readable", () => {
    expect(describeEvent(ev(6, "some_new_kind"))?.text).toBe("some new kind");
  });
});

describe("timeline", () => {
  it("preserves order and length", () => {
    const items = timeline([ev(1, "request_received"), ev(2, "final_answer", { source: "cheap" })]);
    expect(items.map((i) => i.seq)).toEqual([1, 2]);
  });
});
