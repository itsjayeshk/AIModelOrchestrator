"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { FlaskConical, MoreHorizontal, Moon, PanelLeftClose, Pencil, LogOut, Search, Settings, SquarePen, Sun, Trash2 } from "lucide-react";
import { api, type Conversation } from "@/lib/api";
import { relativeDay } from "@/lib/format";
import { useAuth } from "@/lib/auth";
import { useApp } from "./AppShell";
import { cx, IconButton } from "./ui";

const GROUPS = ["Today", "Yesterday", "Previous 7 days", "Older"] as const;

function ConversationRow({ c, active, onChanged }: { c: Conversation; active: boolean; onChanged: () => void }) {
  const router = useRouter();
  const [menu, setMenu] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [title, setTitle] = useState(c.title);
  const [error, setError] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!menu) return;
    const close = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setMenu(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setMenu(false); };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", esc); };
  }, [menu]);

  async function saveTitle() {
    const next = title.trim();
    setRenaming(false);
    if (!next || next === c.title) { setTitle(c.title); return; }
    try {
      await api(`/conversations/${c.id}`, { method: "PATCH", body: JSON.stringify({ title: next }) });
      onChanged();
    } catch (e) {
      setError((e as Error).message);
      setTitle(c.title);
    }
  }

  async function remove() {
    setMenu(false);
    if (!window.confirm(`Delete "${c.title}"? This cannot be undone.`)) return;
    try {
      await api(`/conversations/${c.id}`, { method: "DELETE" });
      if (active) router.push("/");
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  if (renaming) {
    return (
      <input
        autoFocus value={title} maxLength={200} aria-label="Conversation title"
        onChange={(e) => setTitle(e.target.value)} onBlur={saveTitle}
        onKeyDown={(e) => { if (e.key === "Enter") saveTitle(); if (e.key === "Escape") { setTitle(c.title); setRenaming(false); } }}
        className="w-full rounded-control border border-ink bg-bg px-2 py-1.5 text-sm"
      />
    );
  }

  return (
    <div ref={ref} className="group relative">
      <Link
        href={`/?c=${c.id}`}
        aria-current={active ? "page" : undefined}
        title={error ?? c.title}
        className={cx(
          "block truncate rounded-control px-2.5 py-1.5 pr-8 text-sm transition-colors",
          active ? "bg-surface-2 text-ink" : "text-ink-2 hover:bg-surface-2 hover:text-ink",
          error && "text-err",
        )}
      >
        {c.title}
      </Link>
      <button
        aria-label={`Options for ${c.title}`} aria-expanded={menu} onClick={() => setMenu((m) => !m)}
        className={cx(
          "absolute right-1 top-1/2 flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded text-ink-2 hover:text-ink",
          menu ? "opacity-100" : "opacity-0 focus-visible:opacity-100 group-hover:opacity-100 max-md:opacity-100",
        )}
      >
        <MoreHorizontal size={16} />
      </button>
      {menu && (
        <div role="menu" className="absolute right-0 top-full z-20 mt-1 w-36 rounded-block border border-line bg-bg p-1 shadow-sm">
          <button role="menuitem" onClick={() => { setMenu(false); setRenaming(true); }} className="flex w-full items-center gap-2 rounded-control px-2 py-1.5 text-sm hover:bg-surface-2">
            <Pencil size={14} /> Rename
          </button>
          <button role="menuitem" onClick={remove} className="flex w-full items-center gap-2 rounded-control px-2 py-1.5 text-sm text-err hover:bg-err-bg">
            <Trash2 size={14} /> Delete
          </button>
        </div>
      )}
    </div>
  );
}

function SidebarBody() {
  const { conversations, listError, search, setSearch, refresh, setSidebarOpen, theme, toggleTheme } = useApp();
  const { user, logout } = useAuth();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const activeId = pathname === "/" ? params.get("c") : null;

  const grouped = useMemo(() => {
    const out = new Map<string, Conversation[]>();
    for (const c of conversations) {
      const g = relativeDay(c.updated_at);
      out.set(g, [...(out.get(g) ?? []), c]);
    }
    return out;
  }, [conversations]);

  const closeOnMobile = () => { if (window.matchMedia("(max-width: 767px)").matches) setSidebarOpen(false); };
  const navLink = (href: string, label: string, icon: React.ReactNode) => {
    const on = pathname.startsWith(href);
    return (
      <Link
        href={href} onClick={closeOnMobile} aria-current={on ? "page" : undefined}
        className={cx("flex items-center gap-2.5 rounded-control px-2.5 py-1.5 text-sm transition-colors", on ? "bg-surface-2 text-ink" : "text-ink-2 hover:bg-surface-2 hover:text-ink")}
      >
        {icon} {label}
      </Link>
    );
  };

  return (
    <>
      <div className="flex items-center justify-between px-3 pb-2 pt-3">
        <span className="px-1 text-[15px] font-semibold tracking-tight">AI Orchestrator</span>
        <IconButton label="Close sidebar" onClick={() => setSidebarOpen(false)}><PanelLeftClose size={18} /></IconButton>
      </div>

      <div className="space-y-2 px-3 pb-2">
        <button
          onClick={() => { router.push("/"); closeOnMobile(); }}
          className="flex w-full items-center gap-2 rounded-control border border-line-strong px-3 py-2 text-sm font-medium transition-colors hover:bg-surface-2"
        >
          <SquarePen size={16} /> New chat
        </button>
        <div className="relative">
          <Search size={15} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-3" />
          <input
            type="search" value={search} onChange={(e) => setSearch(e.target.value)}
            placeholder="Search conversations" aria-label="Search conversations"
            className="w-full rounded-control border border-transparent bg-bg py-1.5 pl-8 pr-2 text-sm placeholder:text-ink-3 focus:border-ink"
          />
        </div>
      </div>

      <nav aria-label="Conversations" className="min-h-0 flex-1 overflow-y-auto px-3 pb-2" onClick={(e) => { if ((e.target as HTMLElement).closest("a")) closeOnMobile(); }}>
        {listError && <p className="px-2.5 py-2 text-xs text-err">{listError}</p>}
        {!listError && conversations.length === 0 && (
          <p className="px-2.5 py-3 text-sm text-ink-3">{search ? "No conversations match." : "Your conversations will appear here."}</p>
        )}
        {GROUPS.filter((g) => grouped.has(g)).map((g) => (
          <section key={g} className="mb-3">
            <h2 className="px-2.5 pb-1 pt-2 text-xs font-medium text-ink-3">{g}</h2>
            <div className="space-y-0.5">
              {grouped.get(g)!.map((c) => <ConversationRow key={c.id} c={c} active={c.id === activeId} onChanged={refresh} />)}
            </div>
          </section>
        ))}
      </nav>

      <div className="space-y-0.5 border-t border-line px-3 py-2">
        {navLink("/experiments", "Experiments", <FlaskConical size={16} />)}
        {navLink("/settings", "Settings and API keys", <Settings size={16} />)}
        <button
          onClick={toggleTheme}
          className="flex w-full items-center gap-2.5 rounded-control px-2.5 py-1.5 text-sm text-ink-2 transition-colors hover:bg-surface-2 hover:text-ink"
        >
          {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />} {theme === "dark" ? "Light theme" : "Dark theme"}
        </button>
        <div className="flex items-center gap-1 pt-1">
          <span className="min-w-0 flex-1 truncate px-2.5 text-xs text-ink-2" title={user?.email}>{user?.email}</span>
          <button
            onClick={async () => { await logout(); router.replace("/login"); }}
            className="flex items-center gap-1.5 rounded-control px-2 py-1.5 text-sm text-ink-2 transition-colors hover:bg-surface-2 hover:text-ink"
          >
            <LogOut size={15} /> Sign out
          </button>
        </div>
      </div>
    </>
  );
}

export function Sidebar() {
  const { sidebarOpen } = useApp();
  if (!sidebarOpen) return null;
  return (
    <aside aria-label="Sidebar" className="fixed inset-y-0 left-0 z-40 flex w-[272px] shrink-0 flex-col border-r border-line bg-surface md:static md:z-auto">
      <Suspense fallback={null}>
        <SidebarBody />
      </Suspense>
    </aside>
  );
}
