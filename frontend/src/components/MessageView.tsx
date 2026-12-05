"use client";

import { useEffect, useRef, useState } from "react";
import { Pencil, RefreshCw } from "lucide-react";
import type { Message } from "@/lib/api";
import { ExecutionDetails } from "./ExecutionDetails";
import { SentAttachments } from "./Attachments";
import { Markdown } from "./Markdown";
import { Button, CopyButton, IconButton } from "./ui";

function UserMessage({ m, busy, onEdit }: { m: Message; busy: boolean; onEdit: (text: string) => void }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(m.content);
  const ta = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (editing && ta.current) {
      ta.current.focus();
      ta.current.style.height = "auto";
      ta.current.style.height = `${ta.current.scrollHeight}px`;
    }
  }, [editing, draft]);

  if (editing) {
    return (
      <div className="ml-auto w-full max-w-[85%] rounded-block border border-ink bg-bg p-2">
        <textarea
          ref={ta} value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="Edit message" rows={2}
          onKeyDown={(e) => {
            if (e.key === "Escape") { setEditing(false); setDraft(m.content); }
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && draft.trim()) { setEditing(false); onEdit(draft.trim()); }
          }}
          className="max-h-60 w-full resize-none bg-transparent px-2 py-1 text-[15px] focus:outline-none"
        />
        <div className="flex items-center justify-between gap-2 px-1 pt-1">
          <span className="text-xs text-ink-3">Later messages in this chat are replaced.{(m.attachments?.length ?? 0) > 0 && " Attached files are sent again."}</span>
          <div className="flex gap-2">
            <Button variant="ghost" className="h-8" onClick={() => { setEditing(false); setDraft(m.content); }}>Cancel</Button>
            <Button variant="primary" className="h-8" disabled={!draft.trim()} onClick={() => { setEditing(false); onEdit(draft.trim()); }}>Resend</Button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="group relative ml-auto flex max-w-[85%] flex-col items-end">
      <SentAttachments items={m.attachments ?? []} />
      <div className="whitespace-pre-wrap break-words rounded-block bg-surface px-3.5 py-2.5 text-[15px]">{m.content}</div>
      <div className="absolute right-0 top-full z-10 flex gap-0.5 pt-0.5 opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100 max-md:opacity-100">
        <CopyButton text={m.content} label="Copy message" />
        <IconButton label="Edit and resend" disabled={busy} onClick={() => { setDraft(m.content); setEditing(true); }}><Pencil size={15} /></IconButton>
      </div>
    </div>
  );
}

function AssistantMessage({ m, busy, canRegenerate, onRegenerate }: { m: Message; busy: boolean; canRegenerate: boolean; onRegenerate: () => void }) {
  return (
    <div className="min-w-0">
      {m.is_error ? (
        <div role="alert" className="max-w-[68ch] rounded-block bg-err-bg px-3.5 py-2.5 text-sm text-err">
          <p className="font-medium">This request did not produce an answer.</p>
          <p className="mt-0.5 break-words">{m.content.replace(/^Request failed:\s*/, "")}</p>
        </div>
      ) : (
        <Markdown text={m.content} />
      )}
      <div className="-ml-2 mt-2 flex gap-0.5">
        {!m.is_error && <CopyButton text={m.content} label="Copy response" />}
        {canRegenerate && <IconButton label="Regenerate response" disabled={busy} onClick={onRegenerate}><RefreshCw size={15} /></IconButton>}
      </div>
      {m.execution && <ExecutionDetails execution={m.execution} />}
    </div>
  );
}

export function MessageView(props: {
  m: Message; busy: boolean; canRegenerate: boolean; onRegenerate: () => void; onEdit: (text: string) => void;
}) {
  return props.m.role === "user"
    ? <UserMessage m={props.m} busy={props.busy} onEdit={props.onEdit} />
    : <AssistantMessage m={props.m} busy={props.busy} canRegenerate={props.canRegenerate} onRegenerate={props.onRegenerate} />;
}
