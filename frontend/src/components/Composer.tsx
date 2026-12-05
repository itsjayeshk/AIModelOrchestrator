"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { ArrowUp, ChevronDown, Paperclip, Square } from "lucide-react";
import type { RegistryModel, Strategy } from "@/lib/api";
import { providerName } from "@/lib/format";
import { PendingStrip, type Pending } from "./Attachments";
import { cx, IconButton } from "./ui";

function Select({ label, value, onChange, children, className }: {
  label: string; value: string; onChange: (v: string) => void; children: React.ReactNode; className?: string;
}) {
  return (
    <div className={cx("relative", className)}>
      <select
        aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}
        className="h-8 w-full max-w-full cursor-pointer appearance-none text-ellipsis rounded-control bg-transparent py-0 pl-2.5 pr-7 text-[13px] text-ink-2 transition-colors hover:bg-surface-2 hover:text-ink"
      >
        {children}
      </select>
      <ChevronDown size={14} className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-ink-3" />
    </div>
  );
}

export type ComposerProps = {
  value: string;
  onChange: (v: string) => void;
  onSend: () => void;
  onStop: () => void;
  streaming: boolean;
  strategies: Strategy[];
  strategy: string;
  onStrategy: (id: string) => void;
  models: RegistryModel[];
  directKey: string;
  onDirectKey: (k: string) => void;
  problem: string | null;
  pending: Pending[];
  onFiles: (files: File[]) => void;
  onRemoveFile: (key: string) => void;
  /** Set when files are attached and the chosen model is known not to read images. */
  note: string | null;
};

export function Composer(p: ComposerProps) {
  const ta = useRef<HTMLTextAreaElement>(null);
  const isDirect = p.strategy === "direct";
  const uploading = p.pending.some((x) => x.status === "uploading");
  const hasReady = p.pending.some((x) => x.status === "ready");
  const canSend = (p.value.trim().length > 0 || hasReady) && !p.problem && !p.streaming && !uploading;
  const fileInput = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);

  useEffect(() => {
    const el = ta.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
  }, [p.value]);

  const byProvider = new Map<string, RegistryModel[]>();
  for (const m of p.models) byProvider.set(m.provider, [...(byProvider.get(m.provider) ?? []), m]);

  return (
    <div className="mx-auto w-full max-w-[760px] px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-2">
      <div
        className={cx("rounded-block border bg-bg transition-colors focus-within:border-ink", drag ? "border-ink bg-surface" : "border-line-strong")}
        onDragOver={(e) => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); setDrag(true); } }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); p.onFiles([...e.dataTransfer.files]); }}
      >
        <PendingStrip items={p.pending} onRemove={p.onRemoveFile} />
        <textarea
          ref={ta} rows={1} value={p.value} aria-label="Message" placeholder={p.pending.length ? "Add a question about the files" : "Ask anything"}
          onChange={(e) => p.onChange(e.target.value)}
          onPaste={(e) => {
            const files = [...e.clipboardData.files];
            if (files.length) { e.preventDefault(); p.onFiles(files); }
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              if (canSend) p.onSend();
            }
          }}
          className="block max-h-[220px] min-h-[48px] w-full resize-none bg-transparent px-3.5 pb-1 pt-3 text-[15px] placeholder:text-ink-3 focus:outline-none"
        />
        <div className="flex items-center gap-1 px-1.5 pb-1.5">
          <input ref={fileInput} type="file" multiple hidden aria-label="Attach files"
            accept="image/png,image/jpeg,image/gif,image/webp,application/pdf,.docx,.txt,.md,.csv,.json,.py,.js,.ts,.tsx,.html,.css,.xml,.yaml,.yml,.log,.sql"
            onChange={(e) => { p.onFiles([...(e.target.files ?? [])]); e.target.value = ""; }} />
          <IconButton label="Attach images or files" onClick={() => fileInput.current?.click()} disabled={p.streaming}><Paperclip size={17} /></IconButton>
          <Select label="Orchestration strategy" value={p.strategy} onChange={p.onStrategy} className="min-w-0 max-w-[50%] shrink-0 sm:max-w-none">
            <optgroup label="Who chooses the model">
              <option value="direct">Manual: I choose the model</option>
              <option value="auto_router">Automatic: pick per message</option>
            </optgroup>
            <optgroup label="Several models">
              {p.strategies.filter((s) => s.id !== "direct" && s.id !== "auto_router").map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </optgroup>
          </Select>
          {isDirect && (
            <Select label="Model" value={p.directKey} onChange={p.onDirectKey} className="min-w-0">
              <option value="">Choose a model</option>
              {[...byProvider].map(([prov, ms]) => (
                <optgroup key={prov} label={providerName(prov)}>
                  {ms.map((m) => <option key={`${m.provider}:${m.model_id}`} value={`${m.provider}:${m.model_id}`}>{m.display_name}</option>)}
                </optgroup>
              ))}
            </Select>
          )}
          {p.strategy === "auto_router" && (
            <span className="hidden truncate px-1 text-xs text-ink-3 sm:inline">Reads each message and picks one model. See Execution details.</span>
          )}
          <div className="ml-auto">
            {p.streaming ? (
              <button type="button" onClick={p.onStop} aria-label="Stop generating" title="Stop generating"
                className="flex h-8 w-8 items-center justify-center rounded-full bg-ink text-bg transition-opacity hover:opacity-85">
                <Square size={12} fill="currentColor" />
              </button>
            ) : (
              <button type="button" onClick={p.onSend} disabled={!canSend} aria-label="Send message" title="Send"
                className="flex h-8 w-8 items-center justify-center rounded-full bg-ink text-bg transition-opacity hover:opacity-85 disabled:opacity-25">
                <ArrowUp size={16} />
              </button>
            )}
          </div>
        </div>
      </div>
      {p.note && <p className="mt-2 px-1 text-xs text-warn" role="status">{p.note}</p>}
      {p.pending.length > 0 && !p.note && (
        <p className="mt-2 px-1 text-xs text-ink-3">Text from files is sent to the model as part of your message. Files apply to this message only.</p>
      )}
      {p.problem && (
        <p className="mt-2 px-1 text-xs text-warn" role="status">
          {p.problem} <Link href="/settings" className="underline underline-offset-2">Open settings</Link>
        </p>
      )}
    </div>
  );
}
