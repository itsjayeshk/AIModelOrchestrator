import { cx } from "./ui";

export function PageShell({ title, intro, children, wide }: { title: string; intro?: string; children: React.ReactNode; wide?: boolean }) {
  return (
    <div className="h-full overflow-y-auto">
      <div className={cx("mx-auto w-full px-4 pb-24 pt-14 md:px-8", wide ? "max-w-[1040px]" : "max-w-[820px]")}>
        <h1 className="text-[22px] font-semibold tracking-tight">{title}</h1>
        {intro && <p className="mt-1.5 max-w-[62ch] text-ink-2">{intro}</p>}
        <div className="mt-8 space-y-12">{children}</div>
      </div>
    </div>
  );
}

export function Section({ id, title, intro, children, action }: { id?: string; title: string; intro?: string; children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <section id={id} aria-labelledby={id ? `${id}-h` : undefined}>
      <div className="mb-3 flex items-end justify-between gap-4 border-b border-line pb-2">
        <div>
          <h2 id={id ? `${id}-h` : undefined} className="text-base font-semibold">{title}</h2>
          {intro && <p className="mt-0.5 max-w-[62ch] text-sm text-ink-2">{intro}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

/** A plain label/value pair. Used for metrics instead of boxed cards. */
export function Stat({ label, value, note }: { label: string; value: React.ReactNode; note?: string }) {
  return (
    <div className="min-w-0 py-2">
      <dt className="text-xs text-ink-2">{label}</dt>
      <dd className="mt-0.5 text-lg font-semibold leading-tight">{value}</dd>
      {note && <p className="mt-0.5 text-xs text-ink-2">{note}</p>}
    </div>
  );
}
