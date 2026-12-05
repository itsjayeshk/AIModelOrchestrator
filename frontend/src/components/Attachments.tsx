"use client";

import { FileText, Loader2, X } from "lucide-react";
import { attachmentUrl, formatBytes, type Attachment } from "@/lib/api";
import { cx } from "./ui";

export type Pending = {
  key: string;
  name: string;
  size: number;
  status: "uploading" | "ready" | "error";
  att?: Attachment;
  error?: string;
  preview?: string; // local blob URL for images, so the thumbnail shows before the upload ends
};

/** Files shown above the text box, before sending. */
export function PendingStrip({ items, onRemove }: { items: Pending[]; onRemove: (key: string) => void }) {
  if (items.length === 0) return null;
  return (
    <ul className="flex flex-wrap gap-2 px-3 pt-3" aria-label="Attached files">
      {items.map((p) => (
        <li key={p.key} className={cx("flex max-w-[220px] items-center gap-2 rounded-control border bg-surface py-1 pl-1 pr-1.5 text-xs",
          p.status === "error" ? "border-err text-err" : "border-line")}>
          {p.preview
            // eslint-disable-next-line @next/next/no-img-element
            ? <img src={p.preview} alt="" className="h-8 w-8 shrink-0 rounded object-cover" />
            : <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded bg-surface-2 text-ink-2"><FileText size={16} /></span>}
          <span className="min-w-0 flex-1">
            <span className="block truncate text-ink">{p.name}</span>
            <span className={cx("block text-ink-3", p.status !== "error" && "truncate")} title={p.error}>
              {p.status === "uploading" ? "Uploading" : p.status === "error" ? p.error : p.att?.truncated ? `${formatBytes(p.size)}, cut to fit` : formatBytes(p.size)}
            </span>
          </span>
          {p.status === "uploading" && <Loader2 size={14} className="shrink-0 animate-spin text-ink-3" aria-label="Uploading" />}
          <button type="button" onClick={() => onRemove(p.key)} aria-label={`Remove ${p.name}`}
            className="shrink-0 rounded p-0.5 text-ink-3 hover:bg-surface-2 hover:text-ink">
            <X size={14} />
          </button>
        </li>
      ))}
    </ul>
  );
}

/** Files shown on a sent message. Images are fetched with the session cookie; documents show as chips. */
export function SentAttachments({ items }: { items: Attachment[] }) {
  if (!items.length) return null;
  return (
    <ul className="mb-1.5 flex flex-wrap justify-end gap-2" aria-label="Files sent with this message">
      {items.map((a) => (
        <li key={a.id}>
          {a.kind === "image" ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={attachmentUrl(a.id)} alt={a.filename} title={a.filename} className="max-h-40 max-w-[240px] rounded-block border border-line object-cover" />
          ) : (
            <span className="flex items-center gap-1.5 rounded-control border border-line bg-surface px-2 py-1 text-xs text-ink-2" title={a.truncated ? "Only the first part was sent" : undefined}>
              <FileText size={14} /> <span className="max-w-[180px] truncate">{a.filename}</span>
              {a.truncated && <span className="text-warn">cut</span>}
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}
