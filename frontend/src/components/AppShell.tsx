"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { PanelLeft } from "lucide-react";
import { api, type Conversation } from "@/lib/api";
import { readPref, writePref } from "@/lib/storage";
import { Sidebar } from "./Sidebar";
import { IconButton } from "./ui";

type Ctx = {
  conversations: Conversation[];
  listError: string | null;
  search: string;
  setSearch: (s: string) => void;
  refresh: () => void;
  sidebarOpen: boolean;
  setSidebarOpen: (v: boolean) => void;
  theme: "light" | "dark";
  toggleTheme: () => void;
};

const AppCtx = createContext<Ctx | null>(null);
export function useApp(): Ctx {
  const c = useContext(AppCtx);
  if (!c) throw new Error("useApp must be used inside AppShell");
  return c;
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [listError, setListError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [sidebarOpen, setSidebarOpenState] = useState(true);
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [tick, setTick] = useState(0);

  // Restore preferences after mount (avoids server/client markup mismatch).
  useEffect(() => {
    const small = window.matchMedia("(max-width: 767px)").matches;
    setSidebarOpenState(small ? false : readPref("aimo-sidebar") !== "closed");
    setTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light");
  }, []);

  const setSidebarOpen = useCallback((v: boolean) => {
    setSidebarOpenState(v);
    writePref("aimo-sidebar", v ? "open" : "closed");
  }, []);

  const toggleTheme = useCallback(() => {
    setTheme((t) => {
      const next = t === "dark" ? "light" : "dark";
      if (next === "dark") document.documentElement.setAttribute("data-theme", "dark");
      else document.documentElement.removeAttribute("data-theme");
      writePref("aimo-theme", next);
      return next;
    });
  }, []);

  const refresh = useCallback(() => setTick((t) => t + 1), []);

  useEffect(() => {
    const ctl = new AbortController();
    const t = setTimeout(async () => {
      try {
        const q = search.trim() ? `?q=${encodeURIComponent(search.trim())}` : "";
        const list = await api<Conversation[]>(`/conversations${q}`, { signal: ctl.signal });
        setConversations(list);
        setListError(null);
      } catch (e) {
        if ((e as Error).name !== "AbortError") setListError((e as Error).message);
      }
    }, search ? 250 : 0);
    return () => {
      clearTimeout(t);
      ctl.abort();
    };
  }, [search, tick]);

  const value = useMemo<Ctx>(
    () => ({ conversations, listError, search, setSearch, refresh, sidebarOpen, setSidebarOpen, theme, toggleTheme }),
    [conversations, listError, search, refresh, sidebarOpen, setSidebarOpen, theme, toggleTheme],
  );

  return (
    <AppCtx.Provider value={value}>
      <div className="flex h-dvh overflow-hidden">
        {sidebarOpen && (
          <button
            aria-label="Close sidebar" tabIndex={-1} onClick={() => setSidebarOpen(false)}
            className="fixed inset-0 z-30 bg-black/30 md:hidden"
          />
        )}
        <Sidebar />
        <main className="relative flex min-w-0 flex-1 flex-col">
          {!sidebarOpen && (
            <div className="absolute left-2 top-2 z-20">
              <IconButton label="Open sidebar" onClick={() => setSidebarOpen(true)}>
                <PanelLeft size={18} />
              </IconButton>
            </div>
          )}
          {children}
        </main>
      </div>
    </AppCtx.Provider>
  );
}
