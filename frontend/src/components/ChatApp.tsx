"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  api, MAX_FILES_PER_MESSAGE, streamChat, uploadAttachment, type Attachment, type ConversationFull, type Message, type ModelRef, type ProviderStatus,
  type RegistryModel, type Strategy, type TraceEvent, type UserSettings,
} from "@/lib/api";
import { providerName } from "@/lib/format";
import { readPref, writePref } from "@/lib/storage";
import { useApp } from "./AppShell";
import { Composer } from "./Composer";
import { type Pending } from "./Attachments";
import { Timeline } from "./ExecutionDetails";
import { Markdown } from "./Markdown";
import { MessageView } from "./MessageView";
import { sortModels } from "./ModelPickers";
import { Button, Notice, StatusDot } from "./ui";

function parseKey(k: string): ModelRef | null {
  const i = k.indexOf(":"); // provider ids contain no colon; model ids may (e.g. llama3.2:3b)
  return i > 0 ? { provider: k.slice(0, i), model_id: k.slice(i + 1) } : null;
}

function EmptyState() {
  const [status, setStatus] = useState<ProviderStatus[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api<ProviderStatus[]>("/providers").then(setStatus).catch((e) => setError((e as Error).message));
  }, []);
  const anyReady = status?.some((s) => s.configured && s.reachable);
  return (
    <div className="mx-auto flex min-h-full max-w-[560px] flex-col justify-center py-16">
      <h1 className="text-[22px] font-semibold tracking-tight">What do you want to ask?</h1>
      <p className="mt-2 text-ink-2">
        Pick a strategy under the message box. Every answer keeps a record of which models were called, whether they agreed, and what it cost.
      </p>
      <div className="mt-8" aria-live="polite">
        {error && <Notice tone="err">{error}</Notice>}
        {status && (
          <>
            <h2 className="mb-2 text-sm font-medium">Providers</h2>
            <ul className="divide-y divide-line rounded-block border border-line">
              {status.map((s) => (
                <li key={s.provider} className="flex items-start gap-3 px-3.5 py-2.5 text-sm">
                  <span className="mt-[7px]"><StatusDot tone={!s.configured ? "off" : s.reachable ? "ok" : "err"} /></span>
                  <span className="min-w-0">
                    <span className="block font-medium">{providerName(s.provider)}</span>
                    <span className="block text-ink-2">{s.configured ? s.detail : `Not configured. ${s.detail}.`}</span>
                  </span>
                </li>
              ))}
            </ul>
            {!anyReady && (
              <p className="mt-3 text-sm text-ink-2">
                Add at least one provider key to the backend environment and restart it. Keys stay on the server and never reach this page.
              </p>
            )}
          </>
        )}
      </div>
    </div>
  );
}

export function ChatApp() {
  const params = useSearchParams();
  const urlId = params.get("c");
  const { refresh } = useApp();

  const [messages, setMessages] = useState<Message[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [liveText, setLiveText] = useState("");
  const [liveEvents, setLiveEvents] = useState<TraceEvent[]>([]);
  const [sendError, setSendError] = useState<string | null>(null);
  const [stopped, setStopped] = useState(false);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState<Pending[]>([]);

  const [strategies, setStrategies] = useState<Strategy[]>([]);
  const [models, setModels] = useState<RegistryModel[]>([]);
  const [settings, setSettings] = useState<UserSettings | null>(null);
  const [strategy, setStrategy] = useState("direct");
  const [directKey, setDirectKey] = useState("");
  const [configError, setConfigError] = useState<string | null>(null);

  const convIdRef = useRef<string | null>(null);
  const streamingRef = useRef(false);
  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const stickRef = useRef(true);

  // ---- load configuration for the selectors ----
  useEffect(() => {
    Promise.all([api<Strategy[]>("/strategies"), api<RegistryModel[]>("/models"), api<UserSettings>("/settings")])
      .then(([st, ms, us]) => {
        setStrategies(st);
        setModels(ms);
        setSettings(us);
        const savedStrategy = readPref("aimo-strategy");
        setStrategy(savedStrategy && st.some((s) => s.id === savedStrategy) ? savedStrategy : us.default_strategy);
        const savedModel = readPref("aimo-direct-model");
        const fromSettings = us.direct_model ? `${us.direct_model.provider}:${us.direct_model.model_id}` : "";
        setDirectKey(savedModel && ms.some((m) => `${m.provider}:${m.model_id}` === savedModel) ? savedModel : fromSettings);
      })
      .catch((e) => setConfigError((e as Error).message));
  }, []);

  const changeStrategy = (id: string) => { setStrategy(id); writePref("aimo-strategy", id); };
  const changeModel = (k: string) => { setDirectKey(k); writePref("aimo-direct-model", k); };

  // ---- load / reset when the URL conversation changes ----
  const loadConversation = useCallback(async (id: string) => {
    setLoading(true);
    setLoadError(null);
    try {
      const conv = await api<ConversationFull>(`/conversations/${id}`);
      if (convIdRef.current === id) setMessages(conv.messages);
    } catch (e) {
      setLoadError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (streamingRef.current || urlId === convIdRef.current) return;
    convIdRef.current = urlId;
    setMessages([]);
    setSendError(null);
    setStopped(false);
    setLiveText("");
    setLiveEvents([]);
    stickRef.current = true;
    if (urlId) void loadConversation(urlId);
    else setLoadError(null);
  }, [urlId, loadConversation]);

  // ---- scrolling: follow new content unless the reader scrolled up ----
  useEffect(() => {
    const el = scrollRef.current;
    if (el && stickRef.current) el.scrollTo({ top: el.scrollHeight });
  }, [messages, liveText, liveEvents, sendError]);

  const onScroll = () => {
    const el = scrollRef.current;
    if (el) stickRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  };

  // ---- sending ----
  const run = useCallback(async (text: string, replaceFrom?: string, files: Attachment[] = []) => {
    if (streamingRef.current) return;
    setSendError(null);
    setStopped(false);
    const cid = convIdRef.current;

    if (replaceFrom) {
      if (cid && !replaceFrom.startsWith("tmp-")) {
        try {
          await api(`/conversations/${cid}/messages/from/${replaceFrom}`, { method: "DELETE" });
        } catch (e) {
          setSendError((e as Error).message);
          return;
        }
      }
      setMessages((ms) => {
        const i = ms.findIndex((m) => m.id === replaceFrom);
        return i < 0 ? ms : ms.slice(0, i);
      });
    }

    const tempId = `tmp-${Date.now()}`;
    setMessages((ms) => [...ms, { id: tempId, role: "user", content: text, is_error: false, created_at: new Date().toISOString(), execution: null, attachments: files }]);
    stickRef.current = true;
    streamingRef.current = true;
    setStreaming(true);
    setLiveText("");
    setLiveEvents([]);
    const ctl = new AbortController();
    abortRef.current = ctl;
    let finished = false;
    let failed = false;

    await streamChat(
      { message: text, conversation_id: cid, strategy, direct_model: strategy === "direct" ? parseKey(directKey) : null, attachment_ids: files.map((f) => f.id) },
      {
        onMeta: (m) => {
          setMessages((ms) => ms.map((x) => (x.id === tempId ? { ...x, id: m.user_message_id } : x)));
          if (!convIdRef.current) {
            convIdRef.current = m.conversation_id;
            window.history.replaceState(null, "", `/?c=${m.conversation_id}`);
          }
          refresh();
        },
        onTrace: (e) => setLiveEvents((ev) => [...ev, e]),
        onDelta: (t) => setLiveText((x) => x + t),
        onFinal: (f) => {
          finished = true;
          setMessages((ms) => [...ms, f.message]);
          refresh();
        },
        onError: (msg) => {
          failed = true;
          setSendError(msg);
        },
      },
      ctl.signal,
    );

    streamingRef.current = false;
    setStreaming(false);
    abortRef.current = null;
    if (!finished) {
      if (!failed) setStopped(true);
      // Re-sync with the server so message ids are real (edit/regenerate depend on them).
      if (convIdRef.current) await loadConversation(convIdRef.current);
      refresh();
    }
    setLiveText("");
    setLiveEvents([]);
  }, [strategy, directKey, refresh, loadConversation]);

  const addFiles = (incoming: File[]) => {
    const room = MAX_FILES_PER_MESSAGE - pending.length;
    const take = incoming.slice(0, Math.max(room, 0));
    if (incoming.length > take.length) setSendError(`At most ${MAX_FILES_PER_MESSAGE} files per message.`);
    for (const f of take) {
      const key = `f-${Date.now()}-${Math.random().toString(36).slice(2)}`;
      const preview = f.type.startsWith("image/") && f.type !== "image/svg+xml" ? URL.createObjectURL(f) : undefined;
      setPending((ps) => [...ps, { key, name: f.name, size: f.size, status: "uploading", preview }]);
      uploadAttachment(f).then(
        (att) => setPending((ps) => ps.map((x) => (x.key === key ? { ...x, status: "ready", att } : x))),
        (e: Error) => setPending((ps) => ps.map((x) => (x.key === key ? { ...x, status: "error", error: e.message } : x))),
      );
    }
  };
  const removeFile = (key: string) => {
    const item = pending.find((x) => x.key === key);
    if (item?.preview) URL.revokeObjectURL(item.preview);
    setPending((ps) => ps.filter((x) => x.key !== key));
    if (item?.att) void api(`/attachments/${item.att.id}`, { method: "DELETE" }).catch(() => undefined);
  };

  const send = () => {
    const files = pending.flatMap((x) => (x.status === "ready" && x.att ? [x.att] : []));
    const text = draft.trim() || (files.length ? "Describe the attached file(s)." : "");
    if (!text) return;
    setDraft("");
    pending.forEach((x) => x.preview && URL.revokeObjectURL(x.preview));
    setPending([]);
    void run(text, undefined, files);
  };

  const stop = () => abortRef.current?.abort();

  const lastUser = useMemo(() => [...messages].reverse().find((m) => m.role === "user"), [messages]);
  const lastAssistantId = useMemo(() => {
    const last = messages[messages.length - 1];
    return last?.role === "assistant" ? last.id : null;
  }, [messages]);

  const regenerate = () => { if (lastUser) void run(lastUser.content, lastUser.id, lastUser.attachments ?? []); };

  // Warn before sending an image to a model the server would refuse.
  const attachNote = useMemo<string | null>(() => {
    if (!pending.some((x) => x.att?.kind === "image")) return null;
    const blocked = (m: RegistryModel | undefined) => m?.images === "no";
    if (strategy === "direct") {
      const ref = parseKey(directKey);
      const m = ref && models.find((x) => x.provider === ref.provider && x.model_id === ref.model_id);
      return blocked(m || undefined) ? "This model does not read images. Pick another model, or remove the image." : null;
    }
    const names = models.filter((m) => m.images === "no").length;
    return names > 0 ? "Images only go to models that read them. If any chosen model cannot, the message is refused and you are told which." : null;
  }, [pending, strategy, directKey, models]);

  // ---- composer problems, caught before the request is sent ----
  const problem = useMemo<string | null>(() => {
    if (!settings) return null;
    if (models.length === 0 && strategy === "direct") return "No models are available yet. Configure a provider and refresh the model list.";
    if (strategy === "direct") return directKey ? null : "Choose a model for direct mode.";
    if (strategy === "auto_router") return settings.cheap_models.length === 0 && !settings.strong_model ? "Automatic mode needs at least one cheap-tier or strong-tier model." : null;
    if (settings.cheap_models.length < 2) return "This strategy needs at least two cheap-tier models.";
    if (strategy !== "always_ensemble" && !settings.strong_model) return "Escalation needs a strong-tier model, otherwise a disagreement can only return the cheap answer.";
    return null;
  }, [settings, models, strategy, directKey]);

  const empty = messages.length === 0 && !streaming && !loading;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div ref={scrollRef} onScroll={onScroll} className="min-h-0 flex-1 overflow-y-auto" aria-busy={streaming}>
        <div className="mx-auto w-full max-w-[760px] px-4 pb-6 pt-10">
          {configError && <div className="mb-4"><Notice tone="err">{configError}</Notice></div>}
          {loadError && <Notice tone="err">{loadError}</Notice>}
          {loading && <p className="text-sm text-ink-2" role="status">Loading conversation</p>}
          {empty && !loadError && <EmptyState />}

          <div className="space-y-9" aria-live="off">
            {messages.map((m) => (
              <MessageView
                key={m.id} m={m} busy={streaming}
                canRegenerate={m.id === lastAssistantId}
                onRegenerate={regenerate}
                onEdit={(text) => void run(text, m.id, m.attachments ?? [])}
              />
            ))}

            {streaming && (
              <div role="status" aria-label="Generating a response">
                {liveText ? (
                  <div className="caret"><Markdown text={liveText} /></div>
                ) : (
                  <div>
                    <p className="mb-3 text-sm font-medium">Working on it</p>
                    <Timeline events={liveEvents} live />
                  </div>
                )}
              </div>
            )}

            {stopped && !streaming && (
              <div className="flex items-center gap-3 text-sm text-ink-2">
                <span>Generation stopped. Nothing was saved for this reply.</span>
                {lastUser && <Button variant="ghost" className="h-8" onClick={regenerate}>Try again</Button>}
              </div>
            )}

            {sendError && (
              <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-block bg-err-bg px-3.5 py-2.5 text-sm text-err">
                <span className="min-w-0 break-words">{sendError}</span>
                {lastUser && <Button variant="danger" className="h-8" onClick={regenerate}>Try again</Button>}
              </div>
            )}
          </div>
        </div>
      </div>

      <Composer
        value={draft} onChange={setDraft} onSend={send} onStop={stop} streaming={streaming}
        strategies={strategies} strategy={strategy} onStrategy={changeStrategy}
        models={sortModels(models, settings?.preferred_providers ?? [])} directKey={directKey} onDirectKey={changeModel} problem={problem}
        pending={pending} onFiles={addFiles} onRemoveFile={removeFile} note={attachNote}
      />
    </div>
  );
}
