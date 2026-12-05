// Display helpers. Missing values are shown as "Unavailable", never as a made-up number.

export const UNAVAILABLE = "Unavailable";

export function ms(v: number | null | undefined): string {
  if (v == null) return UNAVAILABLE;
  return v < 1000 ? `${Math.round(v)} ms` : `${(v / 1000).toFixed(v < 10000 ? 2 : 1)} s`;
}

export function int(v: number | null | undefined): string {
  return v == null ? UNAVAILABLE : v.toLocaleString("en-US");
}

export function pct(v: number | null | undefined, digits = 1): string {
  return v == null ? UNAVAILABLE : `${(v * 100).toFixed(digits)}%`;
}

export function num(v: number | null | undefined, digits = 3): string {
  return v == null ? UNAVAILABLE : v.toFixed(digits);
}

export function usd(v: number | null | undefined): string {
  if (v == null) return UNAVAILABLE;
  if (v === 0) return "$0";
  return v < 0.01 ? `$${v.toPrecision(2)}` : `$${v.toFixed(4)}`;
}

import type { Cost } from "./api";

/** Cost with its provenance, so an estimate is never mistaken for a bill. */
export function costLabel(c: Cost): { value: string; note: string } {
  if (c.kind === "unavailable") return { value: UNAVAILABLE, note: c.note ?? "" };
  if (c.kind === "local_no_charge") return { value: "No provider charge", note: "Local inference. Hardware and electricity are not counted." };
  return { value: `${usd(c.amount)} (estimated)`, note: c.note ?? "Provider-reported tokens × configured price. Not billing data." };
}

export function relativeDay(iso: string): "Today" | "Yesterday" | "Previous 7 days" | "Older" {
  const d = new Date(iso);
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  const diff = (start.getTime() - d.getTime()) / 86_400_000;
  if (diff <= 0) return "Today";
  if (diff <= 1) return "Yesterday";
  if (diff <= 7) return "Previous 7 days";
  return "Older";
}

export const STRATEGY_FALLBACK_NAMES: Record<string, string> = {
  direct: "Direct model",
  auto_router: "Auto router",
  unanimous_deo: "Unanimous DEO",
  majority_deo: "Majority DEO",
  progressive_deo: "Progressive DEO",
  calibrated_deo: "Calibrated DEO",
  audit_gated_deo: "Audit-gated DEO",
  always_ensemble: "Always ensemble",
};

export function strategyName(id: string): string {
  return STRATEGY_FALLBACK_NAMES[id] ?? id;
}

export const PROVIDER_NAMES: Record<string, string> = {
  gemini: "Google Gemini",
  openrouter: "OpenRouter",
  groq: "Groq",
  ollama: "Ollama (local)",
  openai: "OpenAI",
  anthropic: "Anthropic",
  mistral: "Mistral",
  deepseek: "DeepSeek",
  xai: "xAI",
  together: "Together AI",
};

export function providerName(id: string): string {
  return PROVIDER_NAMES[id] ?? id;
}
