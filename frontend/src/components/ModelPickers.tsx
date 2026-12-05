"use client";

import { ArrowDown, ArrowUp, X } from "lucide-react";
import type { ModelRef, RegistryModel } from "@/lib/api";
import { providerName } from "@/lib/format";
import { IconButton, inputClass } from "./ui";

export const keyOf = (r: ModelRef) => `${r.provider}:${r.model_id}`;
export function parseKey(k: string): ModelRef | null {
  const i = k.indexOf(":");
  return i > 0 ? { provider: k.slice(0, i), model_id: k.slice(i + 1) } : null;
}

/** Providers listed in `preferred` come first. */
export function sortModels(models: RegistryModel[], preferred: string[]): RegistryModel[] {
  const rank = (p: string) => { const i = preferred.indexOf(p); return i < 0 ? 999 : i; };
  return [...models].sort((a, b) => rank(a.provider) - rank(b.provider) || a.provider.localeCompare(b.provider) || a.model_id.localeCompare(b.model_id));
}

export function ModelSelect({ label, value, onChange, models, allowEmpty = true, emptyLabel = "None" }: {
  label: string; value: ModelRef | null; onChange: (r: ModelRef | null) => void; models: RegistryModel[]; allowEmpty?: boolean; emptyLabel?: string;
}) {
  const groups = new Map<string, RegistryModel[]>();
  for (const m of models) groups.set(m.provider, [...(groups.get(m.provider) ?? []), m]);
  const current = value ? keyOf(value) : "";
  const known = !value || models.some((m) => keyOf(m) === current);
  return (
    <select aria-label={label} className={inputClass} value={current} onChange={(e) => onChange(e.target.value ? parseKey(e.target.value) : null)}>
      {allowEmpty && <option value="">{emptyLabel}</option>}
      {!known && <option value={current}>{current} (not in model list)</option>}
      {[...groups].map(([p, ms]) => (
        <optgroup key={p} label={providerName(p)}>
          {ms.map((m) => <option key={keyOf(m)} value={keyOf(m)}>{m.model_id}</option>)}
        </optgroup>
      ))}
    </select>
  );
}

/** Ordered list of models. Order matters: Progressive DEO asks the first two before the third. */
export function ModelListEditor({ value, onChange, models }: { value: ModelRef[]; onChange: (v: ModelRef[]) => void; models: RegistryModel[] }) {
  const move = (i: number, d: number) => {
    const next = [...value];
    const j = i + d;
    if (j < 0 || j >= next.length) return;
    [next[i], next[j]] = [next[j], next[i]];
    onChange(next);
  };
  const available = models.filter((m) => !value.some((v) => keyOf(v) === keyOf(m)));
  return (
    <div className="space-y-2">
      {value.length === 0 && <p className="text-sm text-ink-2">No models chosen.</p>}
      <ol className="space-y-1.5">
        {value.map((r, i) => (
          <li key={keyOf(r)} className="flex items-center gap-2 rounded-control border border-line px-2.5 py-1.5 text-sm">
            <span className="w-5 text-ink-3">{i + 1}</span>
            <span className="min-w-0 flex-1 truncate"><span className="text-ink-2">{providerName(r.provider)} / </span><span className="font-mono text-[13px]">{r.model_id}</span></span>
            <IconButton label="Move up" disabled={i === 0} onClick={() => move(i, -1)}><ArrowUp size={14} /></IconButton>
            <IconButton label="Move down" disabled={i === value.length - 1} onClick={() => move(i, 1)}><ArrowDown size={14} /></IconButton>
            <IconButton label={`Remove ${r.model_id}`} onClick={() => onChange(value.filter((x) => keyOf(x) !== keyOf(r)))}><X size={14} /></IconButton>
          </li>
        ))}
      </ol>
      <ModelSelect
        label="Add a model" value={null} models={available} emptyLabel="Add a model"
        onChange={(r) => { if (r) onChange([...value, r]); }}
      />
    </div>
  );
}
