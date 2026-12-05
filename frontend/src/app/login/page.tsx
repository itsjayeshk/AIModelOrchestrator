"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, type AuthConfig } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { Button, inputClass, Notice } from "@/components/ui";

export default function LoginPage() {
  const { user, login, register } = useAuth();
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [open, setOpen] = useState(true);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<AuthConfig>("/auth/config").then((c) => setOpen(c.registration_open)).catch(() => {});
  }, []);
  useEffect(() => {
    if (user) router.replace("/");
  }, [user, router]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === "login") await login(email, password);
      else await register(email, password);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const registering = mode === "register";
  return (
    <main className="flex min-h-dvh items-center justify-center px-4">
      <div className="w-full max-w-sm">
        <h1 className="text-xl font-semibold">{registering ? "Create your account" : "Sign in"}</h1>
        <p className="mt-1 text-sm text-ink-2">
          {registering
            ? "Your account keeps your chats, settings and API keys private to you."
            : "Use the account you created to pick up your chats and saved API keys."}
        </p>
        <form onSubmit={submit} className="mt-6 space-y-4">
          <label className="block text-sm">
            <span className="mb-1 block font-medium">Email</span>
            <input
              type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)}
              className={inputClass}
            />
          </label>
          <label className="block text-sm">
            <span className="mb-1 block font-medium">Password</span>
            <input
              type="password" required minLength={registering ? 10 : 1} maxLength={200}
              autoComplete={registering ? "new-password" : "current-password"}
              value={password} onChange={(e) => setPassword(e.target.value)} className={inputClass}
            />
            {registering && <span className="mt-1 block text-xs text-ink-2">At least 10 characters.</span>}
          </label>
          {error && <Notice tone="err">{error}</Notice>}
          <Button type="submit" variant="primary" disabled={busy} className="w-full">
            {busy ? "Please wait" : registering ? "Create account" : "Sign in"}
          </Button>
        </form>
        <div className="mt-4 text-sm text-ink-2">
          {registering ? (
            <>Already have an account?{" "}
              <button className="font-medium text-ink underline" onClick={() => { setMode("login"); setError(null); }}>Sign in</button></>
          ) : open ? (
            <>New here?{" "}
              <button className="font-medium text-ink underline" onClick={() => { setMode("register"); setError(null); }}>Create an account</button></>
          ) : (
            "New accounts are turned off on this server."
          )}
        </div>
      </div>
    </main>
  );
}
