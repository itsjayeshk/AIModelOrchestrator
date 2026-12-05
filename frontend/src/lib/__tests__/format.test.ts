import { describe, expect, it } from "vitest";
import { costLabel, int, ms, pct, relativeDay, strategyName, UNAVAILABLE, usd } from "../format";

describe("missing values are never turned into numbers", () => {
  it("shows Unavailable for null and undefined", () => {
    for (const f of [ms, int, pct, usd]) {
      expect(f(null)).toBe(UNAVAILABLE);
      expect(f(undefined)).toBe(UNAVAILABLE);
    }
  });
  it("keeps real zeros", () => {
    expect(usd(0)).toBe("$0");
    expect(pct(0)).toBe("0.0%");
    expect(ms(0)).toBe("0 ms");
  });
});

describe("formatting", () => {
  it("scales latency units", () => {
    expect(ms(211)).toBe("211 ms");
    expect(ms(1500)).toBe("1.50 s");
    expect(ms(12000)).toBe("12.0 s");
  });
  it("keeps precision for sub-cent costs", () => {
    expect(usd(0.00009)).toBe("$0.000090");
    expect(usd(0.1234)).toBe("$0.1234");
  });
});

describe("costLabel keeps provenance", () => {
  it("labels estimates as estimates", () => {
    const l = costLabel({ kind: "estimated", amount: 0.0001 } as never);
    expect(l.value).toContain("(estimated)");
  });
  it("does not call local inference free", () => {
    const l = costLabel({ kind: "local_no_charge", amount: 0 } as never);
    expect(l.value).toBe("No provider charge");
    expect(l.note).toMatch(/electricity/i);
  });
  it("reports unavailable cost as Unavailable", () => {
    expect(costLabel({ kind: "unavailable", amount: null, note: "no price" } as never).value).toBe(UNAVAILABLE);
  });
});

describe("names and grouping", () => {
  it("falls back to the raw id for unknown strategies", () => {
    expect(strategyName("unanimous_deo")).toBe("Unanimous DEO");
    expect(strategyName("custom_x")).toBe("custom_x");
  });
  it("groups by local calendar day", () => {
    expect(relativeDay(new Date().toISOString())).toBe("Today");
    expect(relativeDay(new Date(Date.now() - 30 * 86_400_000).toISOString())).toBe("Older");
  });
});
