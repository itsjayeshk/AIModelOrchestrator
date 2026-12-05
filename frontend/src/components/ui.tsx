"use client";
import { Check, Copy } from "lucide-react";
import { useId, useState } from "react";

export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

export function IconButton({
  label, onClick, children, className, disabled, pressed,
}: {
  label: string; onClick?: () => void; children: React.ReactNode; className?: string; disabled?: boolean; pressed?: boolean;
}) {
  return (
    <button
      type="button" aria-label={label} title={label} onClick={onClick} disabled={disabled} aria-pressed={pressed}
      className={cx(
        "inline-flex h-8 w-8 items-center justify-center rounded-control text-ink-2 transition-colors",
        "hover:bg-surface-2 hover:text-ink disabled:opacity-40 disabled:hover:bg-transparent", className,
      )}
    >
      {children}
    </button>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string | (() => string); label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <IconButton
      label={done ? "Copied" : label}
      onClick={async () => {
        const ok = await copyText(typeof text === "function" ? text() : text);
        if (ok) {
          setDone(true);
          setTimeout(() => setDone(false), 1500);
        }
      }}
    >
      {done ? <Check size={15} /> : <Copy size={15} />}
    </IconButton>
  );
}

export function Button({
  variant = "secondary", className, ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "ghost" | "danger" }) {
  return (
    <button
      {...props}
      className={cx(
        "inline-flex h-9 items-center justify-center gap-2 rounded-control px-3.5 text-sm font-medium transition-colors disabled:opacity-50",
        variant === "primary" && "bg-ink text-bg hover:opacity-90",
        variant === "secondary" && "border border-line-strong text-ink hover:bg-surface-2",
        variant === "ghost" && "text-ink-2 hover:bg-surface-2 hover:text-ink",
        variant === "danger" && "border border-line-strong text-err hover:bg-err-bg",
        className,
      )}
    />
  );
}

export function Field({ label, hint, children, className }: { label: string; hint?: string; children: React.ReactNode; className?: string }) {
  return (
    <label className={cx("block text-sm", className)}>
      <span className="mb-1 block font-medium text-ink">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-ink-2">{hint}</span>}
    </label>
  );
}

/** For composite widgets (lists with several controls). A <label> must wrap only one control. */
export function Group({ label, hint, children, className }: { label: string; hint?: string; children: React.ReactNode; className?: string }) {
  const id = useId();
  return (
    <div role="group" aria-labelledby={id} className={cx("text-sm", className)}>
      <span id={id} className="mb-1 block font-medium text-ink">{label}</span>
      {hint && <span className="mb-2 block text-xs text-ink-2">{hint}</span>}
      {children}
    </div>
  );
}

export const inputClass =
  "w-full rounded-control border border-line-strong bg-bg px-3 py-2 text-sm text-ink placeholder:text-ink-3 focus:border-ink disabled:opacity-60";

export function Notice({ tone = "neutral", children }: { tone?: "neutral" | "warn" | "err" | "ok"; children: React.ReactNode }) {
  return (
    <div
      role={tone === "err" ? "alert" : undefined}
      className={cx(
        "rounded-control px-3 py-2 text-sm",
        tone === "neutral" && "bg-surface text-ink-2",
        tone === "warn" && "bg-warn-bg text-warn",
        tone === "err" && "bg-err-bg text-err",
        tone === "ok" && "bg-ok-bg text-ok",
      )}
    >
      {children}
    </div>
  );
}

export function StatusDot({ tone }: { tone: "ok" | "warn" | "err" | "off" }) {
  return (
    <span
      aria-hidden
      className={cx(
        "inline-block h-2 w-2 shrink-0 rounded-full",
        tone === "ok" && "bg-ok", tone === "warn" && "bg-warn", tone === "err" && "bg-err", tone === "off" && "border border-ink-3",
      )}
    />
  );
}
