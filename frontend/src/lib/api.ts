// Typed client for the AIModelOrchestrator backend. No provider keys ever reach the browser.

// An empty value means "same origin": the frontend server forwards /api/* to the backend (see next.config.ts).
// That is how a phone on a different domain than the API still gets a first-party session cookie.
export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/+$/, "");

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

// Sent on every request. The backend refuses state-changing requests without it (CSRF defence), and the
// session cookie is httpOnly, so this page never sees or stores a token.
export const BASE_HEADERS = { "Content-Type": "application/json", "X-Requested-With": "aimo" };

/** Fired when the server says the session is gone, so the app can send the person to the sign-in page. */
export const SESSION_EXPIRED_EVENT = "aimo:session-expired";

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}/api${path}`, {
      ...init,
      credentials: "include",
      headers: { ...BASE_HEADERS, ...(init?.headers ?? {}) },
    });
  } catch {
    throw new ApiError("Cannot reach the backend. Check that it is running and NEXT_PUBLIC_API_URL is correct.", 0);
  }
  if (res.status === 401 && !path.startsWith("/auth/")) {
    if (typeof window !== "undefined") window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
  }
  if (!res.ok) {
    let message = `Request failed (HTTP ${res.status})`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") message = body.detail;
      else if (Array.isArray(body.detail)) {
        message = body.detail.map((d: { msg: string; loc?: (string | number)[] }) => {
          const field = (d.loc ?? []).filter((x) => x !== "body").join(".");
          return field ? `${field}: ${d.msg}` : d.msg;
        }).join("; ");
      }
      else if (typeof body.error === "string") message = body.error;
    } catch {
      /* keep default */
    }
    throw new ApiError(message, res.status);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

// ---------- types ----------
export type ModelRef = { provider: string; model_id: string };

export type Cost = { amount: number | null; currency: string | null; kind: "estimated" | "local_no_charge" | "unavailable"; note: string | null };

export type CallDetail = {
  provider: string;
  model: string;
  role: "cheap" | "strong" | "direct" | "routed" | "audit";
  status: string;
  error: string | null;
  input_tokens: number | null;
  output_tokens: number | null;
  cost: Cost;
  latency_ms: number | null;
  retries: number;
  cached: boolean;
  answer: string | null;
};

export type TraceEvent = { seq: number; kind: string; detail: Record<string, unknown>; at: string };

export type Execution = {
  trace_id: string;
  strategy: string;
  agreement: { method: string | null; pattern: string | null; agreed: boolean | null; vote_share: number | null };
  escalated: boolean;
  escalation_reason: string | null;
  final_source: string | null;
  providers: string[];
  model_call_count: number;
  tokens: { input: number | null; output: number | null; complete: boolean };
  cost: Cost;
  latency_ms: number | null;
  calls: CallDetail[];
  events: TraceEvent[];
  warnings: string[];
  error: string | null;
};

export type Message = {
  id: string;
  role: "user" | "assistant";
  content: string;
  is_error: boolean;
  created_at: string;
  execution: Execution | null;
  attachments?: Attachment[];
};

export type Attachment = {
  id: string; filename: string; mime: string; kind: "image" | "document"; size: number; chars: number | null; truncated: boolean;
};

export function attachmentUrl(id: string): string {
  return `${API_URL}/api/attachments/${id}/content`;
}

/** Upload one file. Sent as multipart, so the JSON content type must not be set (the browser adds the boundary). */
export async function uploadAttachment(file: File): Promise<Attachment> {
  const form = new FormData();
  form.append("file", file);
  let res: Response;
  try {
    res = await fetch(`${API_URL}/api/attachments`, {
      method: "POST", credentials: "include", headers: { "X-Requested-With": "aimo" }, body: form,
    });
  } catch {
    throw new ApiError("Cannot reach the backend. Check that it is running.", 0);
  }
  if (res.status === 401 && typeof window !== "undefined") window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
  if (!res.ok) {
    let message = `Upload failed (HTTP ${res.status})`;
    try {
      const b = await res.json();
      if (typeof b.detail === "string") message = b.detail;
    } catch { /* keep default */ }
    throw new ApiError(message, res.status);
  }
  return res.json() as Promise<Attachment>;
}

export const MAX_FILES_PER_MESSAGE = 5;

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export type Conversation = { id: string; title: string; created_at: string; updated_at: string };
export type ConversationFull = Conversation & { messages: Message[] };

export type RoutingCategory = { id: string; name: string; description: string };

export type Strategy = { id: string; name: string; description: string };

export type ProviderStatus = { provider: string; configured: boolean; reachable: boolean | null; detail: string };

export type Price = { input_per_mtok: number; output_per_mtok: number; currency: string; source: string; verified_on: string };
export type RegistryModel = {
  provider: string;
  model_id: string;
  display_name: string;
  tier: "cheap" | "strong" | "unassigned";
  is_local: boolean;
  context_window: number | null;
  /** Whether the model reads images: "unknown" is not a no. Only "no" is refused by the server. */
  images?: "yes" | "no" | "unknown";
  price: Price | null;
};

export type UserSettings = {
  default_strategy: string;
  cheap_models: ModelRef[];
  strong_model: ModelRef | null;
  direct_model: ModelRef | null;
  preferred_providers: string[];
  comparator: "exact" | "normalized" | "token_f1";
  similarity_threshold: number;
  majority_threshold: number;
  answer_format: "free" | "numeric" | "option" | "yes_no" | "label" | "auto";
  escalation_mode: "answer" | "synthesize";
  max_model_calls: number;
  max_cost_usd: number | null;
  timeout_seconds: number;
  system_prompt: string | null;
  max_output_tokens: number | null;
  routing_rules: Record<string, ModelRef>;
  router_strong_from: "medium" | "high";
  calibration_id: string | null;
  calibration_lambda: number | null;
  strong_cost_estimate_usd: number | null;
  hardness_gate: boolean;
  audit_rate: number;
  audit_min_n: number;
  audit_max_disagreement: number;
};

export type User = { id: string; email: string };
export type AuthConfig = { registration_open: boolean };

export type KeyRow = {
  provider: string;
  label: string;
  key_url: string;
  note: string;
  takes_key: boolean;
  source: "user" | "server" | "shared" | "none";
  hint: string | null;
  status: "valid" | "invalid" | "unreachable" | null;
  status_detail: string | null;
  checked_at: string | null;
};

export type TierWarning = { code: string; message: string };
export type AuditStats = {
  min_n: number;
  max_disagreement: number;
  patterns: { pattern: string; n: number; differed: number; disagreement: number | null; trusted: boolean }[];
};

export type Comparison = {
  available: boolean;
  reason?: string;
  items_paired: number;
  items_dropped: number;
  a: Experiment;
  b: Experiment;
  accuracy_a?: number;
  accuracy_b?: number;
  a_right_b_wrong?: number;
  a_wrong_b_right?: number;
  mcnemar_exact_p?: number | null;
  bootstrap?: { diff: number; ci95: [number, number]; resamples: number } | null;
  regret_a_vs_b?: number;
  notes?: string[];
};

export type Metrics = {
  scope: string;
  total_requests: number;
  total_model_calls: number;
  avg_call_latency_ms: number | null;
  avg_request_latency_ms: number | null;
  estimated_cost: { currency: string | null; amount: number | null; calls: number }[];
  calls_with_unavailable_cost: number;
  escalation_rate: number | null;
  agreement_rate: number | null;
  agreement_judged_requests: number;
  provider_error_rate: number | null;
  by_provider: { provider: string; calls: number; errors: number; error_rate: number | null }[];
  by_strategy: { strategy: string; requests: number; escalated: number; escalation_rate: number | null }[];
  notes: string[];
};

export type DatasetInfo = { sha256: string; name: string; n_items: number; n_labelled: number };

export type ExperimentSummary = {
  error?: string;
  audit_table?: Record<string, { n: number; differed: number }>;
  progress?: { done: number };
  items_total?: number;
  items_run?: number;
  items_failed?: number;
  items_labelled?: number;
  stopped_reason?: string | null;
  accuracy?: { value: number; n: number; wilson_95: [number, number] | null } | null;
  classification?: { available: boolean; reason?: string; macro_precision?: number | null; macro_recall?: number | null; macro_f1?: number | null; classes?: number };
  cost?: { queries_with_known_cost: number; queries_total: number; total_usd: number | null; per_query_usd: number | null; complete: boolean; note: string };
  latency_ms?: { mean: number | null; p50: number | null; p95: number | null; items_measured_live?: number; items_total?: number; note: string };
  mean_model_calls?: number | null;
  escalation_rate?: number | null;
  agreement?: {
    judged: number;
    agreement_rate: number | null;
    mean_vote_share: number | null;
    auroc_disagreement_detects_cheap_error: number | null;
    cheap_error_rate_when_agreed?: number | null;
    cheap_error_rate_when_disagreed?: number | null;
    agree_but_wrong_rate_overall?: number | null;
    n?: number;
  };
  routing?: {
    available?: boolean;
    reason?: string;
    escalation_recall_of_cheap_errors?: number | null;
    escalation_precision?: number | null;
    n?: number;
    not_computed?: string[];
  };
  spent_usd_estimated?: number | null;
  failure_reasons?: Record<string, number>;
};

export type Experiment = {
  id: string;
  name: string;
  strategy: string;
  status: "pending" | "running" | "completed" | "failed" | "cancelled" | "stopped_budget";
  dataset_name: string;
  dataset_sha256: string;
  seed: number;
  group_id: string | null;
  created_at: string;
  summary: ExperimentSummary;
  config?: Record<string, unknown>;
};

export type ExperimentRow = {
  item_index: number;
  query: string;
  gold: string | null;
  final_answer: string | null;
  correct: boolean | null;
  cheap_correct: boolean | null;
  escalated: boolean;
  agreement_pattern: string | null;
  agreed: boolean | null;
  vote_share: number | null;
  cost_usd: number | null;
  cost_kind: string | null;
  n_calls: number;
  latency_ms: number | null;
  error: string | null;
};

export type CalibrationStatus = {
  dataset_sha: string;
  status: "idle" | "running" | "completed" | "failed";
  done?: number;
  total?: number | null;
  error?: string | null;
  stats?: { items: number; used: number; skipped_incomplete: number } | null;
  table: Record<string, { n: number; vote_accuracy: number; strong_accuracy: number | null }>;
};

// ---------- streaming chat (POST + SSE) ----------
export type StreamHandlers = {
  onMeta?: (m: { conversation_id: string; user_message_id: string; strategy: string; streams_tokens: boolean }) => void;
  onTrace?: (e: TraceEvent) => void;
  onDelta?: (text: string) => void;
  onFinal?: (f: { conversation_id: string; message: Message }) => void;
  onError?: (message: string) => void;
};

export async function streamChat(
  body: { message: string; conversation_id?: string | null; strategy?: string; direct_model?: ModelRef | null; attachment_ids?: string[] },
  h: StreamHandlers,
  signal: AbortSignal,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}/api/chat/stream`, {
      method: "POST",
      credentials: "include",
      headers: BASE_HEADERS,
      body: JSON.stringify(body),
      signal,
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") return;
    h.onError?.("Cannot reach the backend. Check that it is running.");
    return;
  }
  if (!res.ok || !res.body) {
    let message = `Request failed (HTTP ${res.status})`;
    try {
      const b = await res.json();
      message = typeof b.detail === "string" ? b.detail : (b.error ?? message);
    } catch {
      /* keep default */
    }
    h.onError?.(message);
    return;
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let idx: number;
      while ((idx = buffer.indexOf("\n\n")) !== -1) {
        const block = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);
        dispatch(block, h);
      }
    }
  } catch (e) {
    if ((e as Error).name !== "AbortError") h.onError?.("The connection was interrupted.");
  }
}

function dispatch(block: string, h: StreamHandlers) {
  let event = "message";
  const dataLines: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
  }
  if (!dataLines.length) return;
  let data: unknown;
  try {
    data = JSON.parse(dataLines.join("\n"));
  } catch {
    return;
  }
  switch (event) {
    case "meta": h.onMeta?.(data as Parameters<NonNullable<StreamHandlers["onMeta"]>>[0]); break;
    case "trace": h.onTrace?.(data as TraceEvent); break;
    case "delta": h.onDelta?.((data as { text: string }).text); break;
    case "final": h.onFinal?.(data as Parameters<NonNullable<StreamHandlers["onFinal"]>>[0]); break;
    case "error": h.onError?.((data as { message: string }).message); break;
  }
}
