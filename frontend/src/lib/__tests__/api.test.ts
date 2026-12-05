import { afterEach, describe, expect, it, vi } from "vitest";
import { api, BASE_HEADERS, SESSION_EXPIRED_EVENT } from "../api";

afterEach(() => vi.unstubAllGlobals());

describe("api client", () => {
  it("sends cookies and the CSRF header on every request", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    await api("/settings", { method: "PUT", body: "{}" });
    const init = fetchMock.mock.calls[0][1] as RequestInit;
    expect(init.credentials).toBe("include");
    expect((init.headers as Record<string, string>)["X-Requested-With"]).toBe("aimo");
    expect(BASE_HEADERS["X-Requested-With"]).toBe("aimo");
  });

  it("announces an expired session on 401, but not for the auth endpoints", async () => {
    const seen = vi.fn();
    const target = new EventTarget();  // tests run in node, which has no window
    vi.stubGlobal("window", target);
    target.addEventListener(SESSION_EXPIRED_EVENT, seen);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "Not signed in" }), { status: 401 })));
    await expect(api("/conversations")).rejects.toThrow("Not signed in");
    expect(seen).toHaveBeenCalledTimes(1);
    await expect(api("/auth/login", { method: "POST" })).rejects.toThrow();
    expect(seen).toHaveBeenCalledTimes(1);
  });

  it("reports a clear error when the backend is unreachable", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("fetch failed")));
    await expect(api("/x")).rejects.toThrow(/Cannot reach the backend/);
  });
});
