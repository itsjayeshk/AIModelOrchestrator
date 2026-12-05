"use client";

import { useCallback, useEffect, useState } from "react";
import { ExternalLink } from "lucide-react";
import { api, type KeyRow } from "@/lib/api";
import { Section } from "../Section";
import { Button, inputClass, Notice, StatusDot } from "../ui";

type RowMsg = { tone: "ok" | "err"; text: string };

function KeyRowView({ row, onChanged }: { row: KeyRow; onChanged: () => void }) {
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState<"save" | "test" | "remove" | null>(null);
  const [msg, setMsg] = useState<RowMsg | null>(null);

  async function run<T>(kind: "save" | "test" | "remove", fn: () => Promise<T>, done: (r: T) => string) {
    setBusy(kind);
    setMsg(null);
    try {
      const r = await fn();
      setMsg({ tone: "ok", text: done(r) });
      onChanged();
    } catch (e) {
      setMsg({ tone: "err", text: (e as Error).message });
    } finally {
      setBusy(null);
    }
  }

  const save = () =>
    run("save", () => api<{ models_found: number | null }>(`/keys/${row.provider}`, { method: "PUT", body: JSON.stringify({ api_key: value }) }),
      (r) => { setValue(""); return r.models_found == null ? "Key saved. Models could not be listed yet." : `Key saved. ${r.models_found} models found.`; });
  const test = () =>
    run("test", () => api<{ status: string; detail: string }>(`/keys/${row.provider}/check`, { method: "POST" }),
      (r) => (r.status === "valid" ? "The provider accepted the key." : `Check result: ${r.status}. ${r.detail}`));
  const remove = () => {
    if (!window.confirm(`Remove your ${row.label} key? Its models will disappear from your lists.`)) return;
    void run("remove", () => api(`/keys/${row.provider}`, { method: "DELETE" }), () => "Key removed.");
  };

  const tone = row.source === "none" ? "off" : row.status === "invalid" ? "err" : row.status === "unreachable" ? "warn" : "ok";
  const has = row.source === "user";
  return (
    <li className="py-4 text-sm">
      <div className="flex items-start gap-3">
        <span className="mt-[7px]"><StatusDot tone={tone} /></span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline gap-x-3">
            <span className="font-medium">{row.label}</span>
            {row.takes_key && (
              <a href={row.key_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-xs text-ink-2 underline hover:text-ink">
                Get a key <ExternalLink size={12} />
              </a>
            )}
          </div>
          <p className="mt-0.5 text-ink-2">{row.note}</p>

          {!row.takes_key && (
            <p className="mt-1 text-xs text-ink-2">
              {row.source === "shared" ? "Provided by the server this app runs on. Its address is set by whoever runs the server, not here." : "Not available on this server."}
            </p>
          )}
          {row.source === "server" && <p className="mt-1 text-xs text-ink-2">The server administrator supplied a shared key. You can add your own to use instead.</p>}

          {has && (
            <p className="mt-1 text-xs text-ink-2">
              Saved key <code className="rounded bg-surface px-1 font-mono">{row.hint}</code>
              {row.status === "valid" && " — accepted by the provider"}
              {row.status === "invalid" && " — the provider rejected it"}
              {row.status === "unreachable" && " — could not be verified last time"}
              . Stored encrypted; it is never shown again.
            </p>
          )}

          {row.takes_key && (
            <form
              className="mt-2 flex flex-wrap items-center gap-2"
              onSubmit={(e) => { e.preventDefault(); if (value.trim()) void save(); }}
            >
              <input
                type="password" autoComplete="off" spellCheck={false} value={value} onChange={(e) => setValue(e.target.value)}
                aria-label={`${row.label} API key`} placeholder={has ? "Paste a new key to replace it" : "Paste your API key"}
                className={`${inputClass} max-w-sm flex-1`}
              />
              <Button type="submit" variant="primary" disabled={!value.trim() || busy !== null}>{busy === "save" ? "Checking" : has ? "Replace" : "Save key"}</Button>
              {has && <Button type="button" onClick={test} disabled={busy !== null}>{busy === "test" ? "Testing" : "Test"}</Button>}
              {has && <Button type="button" variant="danger" onClick={remove} disabled={busy !== null}>Remove</Button>}
            </form>
          )}
          {msg && <div className="mt-2"><Notice tone={msg.tone}>{msg.text}</Notice></div>}
        </div>
      </div>
    </li>
  );
}

export function KeysSection({ onModelsChanged }: { onModelsChanged: () => void }) {
  const [rows, setRows] = useState<KeyRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api<KeyRow[]>("/keys").then(setRows).catch((e) => setError((e as Error).message));
  }, []);
  useEffect(load, [load]);

  const [discovering, setDiscovering] = useState(false);
  const [report, setReport] = useState<string | null>(null);
  async function discover() {
    setDiscovering(true);
    setReport(null);
    try {
      const r = await api<Record<string, { status: string; added: number; message?: string }>>("/models/refresh", { method: "POST" });
      const parts = Object.entries(r).filter(([, v]) => v.status !== "not_configured")
        .map(([k, v]) => `${k}: ${v.status === "ok" ? `${v.added} new` : `failed (${v.message ?? "error"})`}`);
      setReport(parts.length ? `Model lists refreshed. ${parts.join("; ")}.` : "No provider to refresh yet. Add a key first.");
      onModelsChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setDiscovering(false);
    }
  }

  const none = rows != null && rows.every((r) => r.source === "none" || r.source === "shared");
  return (
    <Section
      id="keys" title="Your API keys"
      action={<Button onClick={discover} disabled={discovering}>{discovering ? "Discovering" : "Refresh model lists"}</Button>}
      intro="Add keys for the providers you have. Only models from those providers appear in your lists. Keys are checked with the provider, saved encrypted to your account, and never sent back to this page."
    >
      {error && <Notice tone="err">{error}</Notice>}
      {report && <Notice tone="ok">{report}</Notice>}
      {none && <Notice tone="warn">No keys yet. Pick a provider below, follow its “Get a key” link, and paste the key here. Gemini and Groq have free tiers.</Notice>}
      <ul className="divide-y divide-line">
        {rows?.map((r) => (
          <KeyRowView key={r.provider} row={r} onChanged={() => { load(); onModelsChanged(); }} />
        ))}
        {!rows && !error && <li className="py-3 text-sm text-ink-2">Loading</li>}
      </ul>
    </Section>
  );
}
