"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, SESSION_EXPIRED_EVENT, type User } from "./api";

type AuthCtx = {
  /** undefined while the first check runs; null when signed out. */
  user: User | null | undefined;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
};

const Ctx = createContext<AuthCtx | null>(null);

export function useAuth(): AuthCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useAuth must be used inside AuthProvider");
  return c;
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null | undefined>(undefined);

  useEffect(() => {
    let live = true;
    api<User>("/auth/me")
      .then((u) => live && setUser(u))
      .catch(() => {
        // 401 means "not signed in". A down backend is also shown as signed out; the sign-in page then
        // reports the connection error when the person tries.
        if (live) setUser(null);
      });
    const expired = () => setUser(null);
    window.addEventListener(SESSION_EXPIRED_EVENT, expired);
    return () => {
      live = false;
      window.removeEventListener(SESSION_EXPIRED_EVENT, expired);
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    setUser(await api<User>("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }));
  }, []);
  const register = useCallback(async (email: string, password: string) => {
    setUser(await api<User>("/auth/register", { method: "POST", body: JSON.stringify({ email, password }) }));
  }, []);
  const logout = useCallback(async () => {
    try {
      await api("/auth/logout", { method: "POST" });
    } finally {
      setUser(null);
    }
  }, []);

  const value = useMemo(() => ({ user, login, register, logout }), [user, login, register, logout]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
