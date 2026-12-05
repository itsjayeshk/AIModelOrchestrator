"use client";

import { useMemo, useState } from "react";
import { api, type RegistryModel } from "@/lib/api";
import { int, providerName } from "@/lib/format";
import { Section } from "../Section";
import { Button, Field, inputClass, Notice } from "../ui";

const PAGE = 60;

function PriceEditor({ m, onDone }: { m: RegistryModel; onDone: () => void }) {
  const [inp, setInp] = useState(String(m.price?.input_per_mtok ?? ""));
  const [out, setOut] = useState(String(m.price?.output_per_mtok ?? ""));
  const [source, setSource] = useState(m.price?.source ?? "");
  const [date, setDate] = useState(m.price?.verified_on ?? new Date().toISOString().slice(0, 10));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function save(clear = false) {
    setBusy(true);
    setError(null);
    try {
      const body = clear ? { price: null } : { price: { input_per_mtok: Number(inp), output_per_mtok: Number(out), source, verified_on: date, currency: "USD" } };
      if (!clear && source.trim().length < 3) throw new Error("Enter where you found this price, such as a URL. Prices without a source are not accepted.");
      if (!clear && (inp === "" || out === "" || Number.isNaN(Number(inp)) || Number.isNaN(Number(out)))) throw new Error("Enter both prices as numbers.");
      await api(`/models/${m.provider}/${m.model_id}/price`, { method: "PUT", body: JSON.stringify(body) });
      onDone();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-2 space-y-3 rounded-block border border-line bg-surface/50 p-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Input, USD per million tokens"><input className={inputClass} inputMode="decimal" value={inp} onChange={(e) => setInp(e.target.value)} /></Field>
        <Field label="Output, USD per million tokens"><input className={inputClass} inputMode="decimal" value={out} onChange={(e) => setOut(e.target.value)} /></Field>
        <Field label="Source" hint="A URL or document where you read this price."><input className={inputClass} value={source} onChange={(e) => setSource(e.target.value)} /></Field>
        <Field label="Verified on"><input type="date" className={inputClass} value={date} onChange={(e) => setDate(e.target.value)} /></Field>
      </div>
      {error && <Notice tone="err">{error}</Notice>}
      <div className="flex gap-2">
        <Button variant="primary" disabled={busy} onClick={() => save()}>Save price</Button>
        {m.price && <Button variant="danger" disabled={busy} onClick={() => save(true)}>Remove price</Button>}
        <Button variant="ghost" onClick={onDone}>Cancel</Button>
      </div>
    </div>
  );
}

export function ModelsSection({ models, onChanged }: { models: RegistryModel[]; onChanged: () => void }) {
  const [q, setQ] = useState("");
  const [shown, setShown] = useState(PAGE);
  const [editing, setEditing] = useState<string | null>(null);

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return models.filter((m) => !needle || `${m.provider} ${m.model_id} ${m.display_name}`.toLowerCase().includes(needle));
  }, [models, q]);

  return (
    <Section
      id="models" title="Models and prices"
      intro="Prices are never assumed. Without a price, cost shows as Unavailable. Local Ollama models are reported as no provider charge."
    >
      {models.length === 0 ? (
        <p className="text-sm text-ink-2">No models yet. Configure a provider above, then choose Discover models.</p>
      ) : (
        <>
          <input className={`${inputClass} mb-3 max-w-sm`} type="search" placeholder="Filter models" aria-label="Filter models" value={q} onChange={(e) => { setQ(e.target.value); setShown(PAGE); }} />
          <ul className="divide-y divide-line">
            {filtered.slice(0, shown).map((m) => {
              const key = `${m.provider}:${m.model_id}`;
              return (
                <li key={key} className="py-2.5 text-sm">
                  <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                    <div className="min-w-0 flex-1">
                      <div className="truncate font-mono text-[13px]" title={m.model_id}>{m.model_id}</div>
                      <div className="text-xs text-ink-2">
                        {providerName(m.provider)}
                        {m.context_window ? `, ${int(m.context_window)} token context` : ""}
                        {m.tier !== "unassigned" ? `, ${m.tier} tier` : ""}
                      </div>
                    </div>
                    <div className="text-xs text-ink-2">
                      {m.is_local ? "Local, no provider charge"
                        : m.price ? `$${m.price.input_per_mtok} in / $${m.price.output_per_mtok} out per M tokens, verified ${m.price.verified_on}`
                        : "No price set"}
                    </div>
                    {!m.is_local && <Button variant="ghost" className="h-8" onClick={() => setEditing(editing === key ? null : key)}>{m.price ? "Edit price" : "Set price"}</Button>}
                  </div>
                  {editing === key && <PriceEditor m={m} onDone={() => { setEditing(null); onChanged(); }} />}
                </li>
              );
            })}
          </ul>
          {filtered.length === 0 && <p className="text-sm text-ink-2">No models match.</p>}
          {filtered.length > shown && <Button className="mt-3" onClick={() => setShown((s) => s + PAGE)}>Show more ({filtered.length - shown} left)</Button>}
        </>
      )}
    </Section>
  );
}
