"use client";

import { useEffect, useState } from "react";
import { api, type DatasetInfo, type RegistryModel, type RoutingCategory, type Strategy, type UserSettings } from "@/lib/api";
import { providerName } from "@/lib/format";
import { ModelListEditor, ModelSelect, sortModels } from "../ModelPickers";
import { Section } from "../Section";
import { Button, Field, Group, inputClass, Notice } from "../ui";
import { AuditTable, TierWarnings } from "./TierAudit";

const PROVIDERS = ["gemini", "openrouter", "groq", "openai", "anthropic", "mistral", "deepseek", "xai", "together", "ollama"];

const numOrNull = (v: string) => (v.trim() === "" ? null : Number(v));

export function OrchestrationSection({ models }: { models: RegistryModel[] }) {
  const [s, setS] = useState<UserSettings | null>(null);
  const [strategies, setStrategies] = useState<Strategy[]>([]);
  const [datasets, setDatasets] = useState<DatasetInfo[]>([]);
  const [categories, setCategories] = useState<RoutingCategory[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    Promise.all([api<UserSettings>("/settings"), api<Strategy[]>("/strategies"), api<DatasetInfo[]>("/datasets"), api<RoutingCategory[]>("/routing/categories")])
      .then(([a, b, c, d]) => { setS(a); setStrategies(b); setDatasets(c); setCategories(d); })
      .catch((e) => setError((e as Error).message));
  }, []);

  if (!s) return <Section id="orchestration" title="Orchestration">{error ? <Notice tone="err">{error}</Notice> : <p className="text-sm text-ink-2">Loading</p>}</Section>;

  const set = <K extends keyof UserSettings>(k: K, v: UserSettings[K]) => { setS({ ...s, [k]: v }); setSaved(false); };
  const sorted = sortModels(models, s.preferred_providers);
  const strat = strategies.find((x) => x.id === s.default_strategy);

  async function save() {
    if (!s) return;
    setBusy(true);
    setError(null);
    try {
      setS(await api<UserSettings>("/settings", { method: "PUT", body: JSON.stringify(s) }));
      setSaved(true);
      setVersion((v) => v + 1);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Section
      id="orchestration" title="Orchestration"
      intro="Choose which models count as cheap and which is strong, and how disagreement is judged. These apply to chat. Experiments have their own copy of these options."
    >
      <div className="space-y-6">
        <div className="grid gap-5 sm:grid-cols-2">
          <Field label="Default strategy" hint={strat?.description}>
            <select className={inputClass} value={s.default_strategy} onChange={(e) => set("default_strategy", e.target.value)}>
              {strategies.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
            </select>
          </Field>
          <Field label="Escalation model (strong tier)" hint="Asked when the cheap models disagree.">
            <ModelSelect label="Strong model" value={s.strong_model} onChange={(r) => set("strong_model", r)} models={sorted} />
          </Field>
        </div>

        <Group label="Cheap tier" hint="Order matters: Progressive DEO asks the first two before the third.">
          <ModelListEditor value={s.cheap_models} onChange={(v) => set("cheap_models", v)} models={sorted} />
        </Group>

        <TierWarnings version={version} />

        <Field label="Default model for direct mode">
          <ModelSelect label="Direct model" value={s.direct_model} onChange={(r) => set("direct_model", r)} models={sorted} />
        </Field>

        <fieldset>
          <legend className="mb-1 text-sm font-medium">Preferred providers</legend>
          <p className="mb-2 text-xs text-ink-2">Preferred providers are listed first in every model picker. They do not change routing.</p>
          <div className="flex flex-wrap gap-x-5 gap-y-1.5">
            {PROVIDERS.map((p) => (
              <label key={p} className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={s.preferred_providers.includes(p)}
                  onChange={(e) => set("preferred_providers", e.target.checked ? [...s.preferred_providers, p] : s.preferred_providers.filter((x) => x !== p))} />
                {providerName(p)}
              </label>
            ))}
          </div>
        </fieldset>

        <div className="grid gap-5 sm:grid-cols-2">
          <Field label="How answers are compared" hint="Normalized: lowercase, no punctuation or articles. Token F1 is lexical overlap, not proof of the same meaning.">
            <select className={inputClass} value={s.comparator} onChange={(e) => set("comparator", e.target.value as UserSettings["comparator"])}>
              <option value="exact">Exact match</option>
              <option value="normalized">Normalized text</option>
              <option value="token_f1">Token F1 similarity</option>
            </select>
          </Field>
          {s.comparator === "token_f1" && (
            <Field label="Similarity threshold" hint="Two answers agree when token F1 is at least this (0 to 1).">
              <input className={inputClass} type="number" min={0} max={1} step={0.05} value={s.similarity_threshold} onChange={(e) => set("similarity_threshold", Number(e.target.value))} />
            </Field>
          )}
          <Field label="Answer format" hint="Extracts a number, option letter or yes/no before comparing. Free text compares whole answers.">
            <select className={inputClass} value={s.answer_format} onChange={(e) => set("answer_format", e.target.value as UserSettings["answer_format"])}>
              <option value="free">Free text</option><option value="auto">Auto (short answers)</option><option value="numeric">Number</option>
              <option value="option">Option letter</option><option value="yes_no">Yes or no</option>
            </select>
          </Field>
          <Field label="Majority threshold" hint="Majority DEO accepts when at least this share of cheap models agree.">
            <input className={inputClass} type="number" min={0.05} max={1} step={0.05} value={s.majority_threshold} onChange={(e) => set("majority_threshold", Number(e.target.value))} />
          </Field>
          <Field label="When escalating" hint="Synthesize shows the strong model the conflicting answers.">
            <select className={inputClass} value={s.escalation_mode} onChange={(e) => set("escalation_mode", e.target.value as UserSettings["escalation_mode"])}>
              <option value="answer">Ask the original question</option><option value="synthesize">Show it the cheap answers</option>
            </select>
          </Field>
          <Field label="Maximum answer length, tokens" hint="Caps every reply. Leave empty for each provider's own default, which can be very large and may be rejected if your account balance is low.">
            <input className={inputClass} type="number" min={1} max={200000} value={s.max_output_tokens ?? ""} onChange={(e) => set("max_output_tokens", e.target.value === "" ? null : Number(e.target.value))} />
          </Field>
          <Field label="Request timeout, seconds"><input className={inputClass} type="number" min={1} max={600} value={s.timeout_seconds} onChange={(e) => set("timeout_seconds", Number(e.target.value))} /></Field>
          <Field label="Maximum model calls per request"><input className={inputClass} type="number" min={1} max={50} value={s.max_model_calls} onChange={(e) => set("max_model_calls", Number(e.target.value))} /></Field>
          <Field label="Maximum estimated cost per request, USD" hint="Blocks escalation once known cost reaches this. Leave empty for no limit.">
            <input className={inputClass} type="number" min={0} step="any" value={s.max_cost_usd ?? ""} onChange={(e) => set("max_cost_usd", numOrNull(e.target.value))} />
          </Field>
        </div>

        <Field label="System prompt" hint="Sent with every call. Optional.">
          <textarea className={`${inputClass} min-h-20`} maxLength={4000} value={s.system_prompt ?? ""} onChange={(e) => set("system_prompt", e.target.value || null)} />
        </Field>

        <fieldset className="rounded-block border border-line p-4">
          <legend className="px-1 text-sm font-medium">Automatic model selection</legend>
          <p className="mb-3 text-xs text-ink-2">
            Used when the strategy under the message box is set to Automatic. A fixed set of rules reads the wording of each message
            (length, keywords, code, numbers) and sorts it into a category and a difficulty. It is not a trained model and can misjudge;
            the reason for every choice is shown in Execution details. Nothing here assumes which model is good at what: you decide below.
          </p>
          <Field label="Use the strong model for" hint="Messages below this difficulty go to your first cheap model. Needs a strong model above.">
            <select className={inputClass} value={s.router_strong_from} onChange={(e) => set("router_strong_from", e.target.value as UserSettings["router_strong_from"])}>
              <option value="high">Hard messages only</option>
              <option value="medium">Medium and hard messages</option>
            </select>
          </Field>
          <div className="mt-5" />
          <Group label="Model for a category (optional)" hint="A category with a model here always uses it, whatever the difficulty. Leave on Use difficulty to follow the rule above.">
            <div className="mt-2 grid gap-x-5 gap-y-3 sm:grid-cols-2">
              {categories.map((c) => (
                <div key={c.id}>
                  <div className="mb-1 text-sm">{c.name}</div>
                  <ModelSelect
                    label={`Model for ${c.name} messages`} emptyLabel="Use difficulty" models={sorted}
                    value={s.routing_rules[c.id] ?? null}
                    onChange={(r) => {
                      const next = { ...s.routing_rules };
                      if (r) next[c.id] = r; else delete next[c.id];
                      set("routing_rules", next);
                    }}
                  />
                  <p className="mt-1 text-xs text-ink-3">{c.description}</p>
                </div>
              ))}
            </div>
          </Group>
        </fieldset>

        <fieldset className="rounded-block border border-line p-4">
          <legend className="px-1 text-sm font-medium">Calibrated DEO</legend>
          <p className="mb-3 text-xs text-ink-2">Needs a calibration table built from a labelled dataset (Experiments page). Nothing is assumed when there is none.</p>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Calibration table">
              <select className={inputClass} value={s.calibration_id ?? ""} onChange={(e) => set("calibration_id", e.target.value || null)}>
                <option value="">None</option>
                {datasets.map((d) => <option key={d.sha256} value={d.sha256}>{d.name}</option>)}
              </select>
            </Field>
            <Field label="Cost weight (lambda)"><input className={inputClass} type="number" min={0} step="any" value={s.calibration_lambda ?? ""} onChange={(e) => set("calibration_lambda", numOrNull(e.target.value))} /></Field>
            <Field label="Strong call cost, USD"><input className={inputClass} type="number" min={0} step="any" value={s.strong_cost_estimate_usd ?? ""} onChange={(e) => set("strong_cost_estimate_usd", numOrNull(e.target.value))} /></Field>
          </div>
        </fieldset>

        <fieldset className="rounded-block border border-line p-4">
          <legend className="px-1 text-sm font-medium">Audit-gated DEO and hardness gate</legend>
          <p className="mb-3 text-xs text-ink-2">
            Audit-gated DEO needs no labels. It escalates until it has seen enough of each agreement pattern to know the strong model rarely disagrees, and keeps checking a random share of accepted answers (those checks cost extra calls). The hardness gate escalates messages the rule-based classifier rates hard, even when the cheap models agree.
          </p>
          <label className="mb-4 flex items-center gap-2 text-sm">
            <input type="checkbox" checked={s.hardness_gate} onChange={(e) => set("hardness_gate", e.target.checked)} />
            Escalate hard-looking messages even when the cheap models agree
          </label>
          <div className="mb-4 grid gap-4 sm:grid-cols-3">
            <Field label="Audit share of accepted answers" hint="0 to 1. Each audit pays for one strong call.">
              <input className={inputClass} type="number" min={0} max={1} step="0.01" value={s.audit_rate} onChange={(e) => set("audit_rate", Number(e.target.value))} />
            </Field>
            <Field label="Observations before trusting a pattern">
              <input className={inputClass} type="number" min={1} step={1} value={s.audit_min_n} onChange={(e) => set("audit_min_n", Number(e.target.value))} />
            </Field>
            <Field label="Largest allowed difference rate" hint="0 to 1, e.g. 0.02 is 2%.">
              <input className={inputClass} type="number" min={0} max={1} step="0.01" value={s.audit_max_disagreement} onChange={(e) => set("audit_max_disagreement", Number(e.target.value))} />
            </Field>
          </div>
          <AuditTable version={version} />
        </fieldset>

        {error && <Notice tone="err">{error}</Notice>}
        <div className="flex items-center gap-3">
          <Button variant="primary" onClick={save} disabled={busy}>{busy ? "Saving" : "Save settings"}</Button>
          {saved && <span role="status" className="text-sm text-ok">Settings saved.</span>}
        </div>
      </div>
    </Section>
  );
}
