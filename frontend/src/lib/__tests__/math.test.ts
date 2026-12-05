import { describe, expect, it } from "vitest";
import { normalizeMath } from "../math";

describe("normalizeMath", () => {
  it("turns \\( \\) into inline math and \\[ \\] into display math", () => {
    expect(normalizeMath("For \\(n \\ge 0\\) we get")).toBe("For $n \\ge 0$ we get");
    expect(normalizeMath("so \\[ x^2 \\] holds")).toBe("so \n\n$$\nx^2\n$$\n\n holds");
  });
  it("handles multi-line display math", () => {
    expect(normalizeMath("\\[\na+b\n=c\n\\]")).toContain("$$\na+b\n=c\n$$");
  });
  it("leaves code untouched", () => {
    const code = "Use `\\(x\\)` or\n```\n\\[y\\]\n```";
    expect(normalizeMath(code)).toBe(code);
  });
  it("leaves ordinary text and existing dollar maths alone", () => {
    expect(normalizeMath("Cost is (about) [1] and $a+b$")).toBe("Cost is (about) [1] and $a+b$");
  });
});
