import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, ApiError, fmtBytes } from "../lib/api";
import type { Attachment, Message, ToolCall } from "../lib/types";
import Composer, { type PendingUpload } from "../components/Composer";
import MessageView, { WorkspaceStrip, useStickyScroll } from "../components/MessageView";
import PreviewModal from "../components/PreviewModal";
import { useToast } from "../components/Toast";
import {
  IconArrowDown,
  IconFile,
  IconMenu,
  IconPlus,
  IconSpark,
} from "../components/Icons";

const EXAMPLES = [
  { icon: "docx→pdf", text: "Convert this docx to PDF and keep the layout" },
  { icon: "pdf→xlsx", text: "Extract the tables from this PDF into Excel" },
  { icon: "video", text: "Compress this video to under 20 MB" },
  { icon: "scan", text: "OCR these scanned pages and give me searchable text" },
];

export default function Chat({
  onRefreshChats,
  openSidebar,
  demo,
}: {
  onRefreshChats: () => void;
  openSidebar: () => void;
  demo: boolean;
}) {
  const { chatId: routeId } = useParams();
  const navigate = useNavigate();
  const toast = useToast();

  const [chatId, setChatId] = useState<string | null>(routeId === "new" ? null : routeId || null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [files, setFiles] = useState<Attachment[]>([]);
  const [workspace, setWorkspace] = useState<{ path: string; size: number }[]>([]);
  const [input, setInput] = useState("");
  const [pending, setPending] = useState<PendingUpload[]>([]);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(!!routeId && routeId !== "new");
  const [offline, setOffline] = useState(!navigator.onLine);
  const [preview, setPreview] = useState<Attachment | null>(null);
  const [dragging, setDragging] = useState(false);
  const [title, setTitle] = useState<string>("New chat");
  // the SSE handlers are created once, so they must read the live chat id
  const chatIdRef = useRef<string | null>(null);

  const esRef = useRef<EventSource | null>(null);
  const cursorRef = useRef(0);
  const abortMap = useRef<Record<string, AbortController>>({});
  const createRef = useRef<Promise<string> | null>(null);
  const dragDepth = useRef(0);
  const { scroller, atBottom, jump } = useStickyScroll([messages, busy]);

  // --------------------------------------------------------------- data load
  /** Re-read a chat from REST (used when the stream cannot be trusted). */
  const reload = useCallback(async (cid: string) => {
    try {
      const d = await api.messages(cid);
      setMessages(d.messages);
      setFiles(d.files);
      if (d.chat?.title) setTitle(d.chat.title);
      cursorRef.current = d.event_cursor;
      setBusy(!!d.turn?.running);
    } catch {
      /* the stream will carry on / the page shows its own error */
    }
  }, []);

  useEffect(() => {
    setChatId(routeId === "new" ? null : routeId || null);
    chatIdRef.current = routeId && routeId !== "new" ? routeId : null;
    if (!routeId || routeId === "new") {
      setMessages([]);
      setFiles([]);
      setWorkspace([]);
      setLoading(false);
      setBusy(false);
      setTitle("New chat");
      return;
    }
    let alive = true;
    setLoading(true);
    api
      .messages(routeId)
      .then((data) => {
        if (!alive) return;
        setMessages(data.messages);
        setFiles(data.files);
        if (data.chat?.title) setTitle(data.chat.title);
        // event ids embed the server's boot epoch (see EventBus): if the one in
        // this cursor is not the epoch the stream is about to speak, start over
        cursorRef.current = data.event_cursor;
        setBusy(!!data.turn?.running);
        if (data.turn?.running) connect(routeId);
      })
      .catch((e) => {
        if (!alive) return;
        if (e instanceof ApiError && e.status === 404) {
          toast("That chat no longer exists", "error");
          navigate("/c/new", { replace: true });
        } else toast(e instanceof Error ? e.message : "could not load chat");
      })
      .finally(() => alive && setLoading(false));

    fetch(`/api/chats/${routeId}/workspace`, { credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => alive && d && setWorkspace(d.items))
      .catch(() => {});

    return () => {
      alive = false;
      esRef.current?.close();
      esRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [routeId]);

  useEffect(() => {
    const on = () => setOffline(false);
    const off = () => setOffline(true);
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    return () => {
      window.removeEventListener("online", on);
      window.removeEventListener("offline", off);
    };
  }, []);

  // ------------------------------------------------------------------- SSE
  // One connection per chat. EventSource cannot change its URL on reconnect, so
  // we hand it a bare URL and let the browser's Last-Event-ID header do the
  // resuming -- and we still dedupe by event id, because a replay is allowed to
  // overlap what we already have.
  const connect = useCallback((cid: string) => {
      const since = cursorRef.current;
      esRef.current?.close();
      const es = new EventSource(`/api/chats/${cid}/stream`);
      esRef.current = es;

      const onEvent = (type: string) => (e: MessageEvent) => {
        const id = Number(e.lastEventId || 0);
        if (type === "resync") {
          // the server could not keep up; re-read the chat instead of guessing
          cursorRef.current = 0;
          if (chatIdRef.current) void reload(chatIdRef.current);
          return;
        }
        if (id && id <= cursorRef.current && since !== 0) return; // already applied
        if (id > cursorRef.current) cursorRef.current = id;
        let data: Record<string, unknown> = {};
        try {
          data = JSON.parse(e.data);
        } catch {
          return;
        }
        handleEvent(type, data);
      };

      es.addEventListener("message_start", onEvent("message_start") as EventListener);
      es.addEventListener("delta", onEvent("delta") as EventListener);
      es.addEventListener("reset", onEvent("reset") as EventListener);
      es.addEventListener("resync", onEvent("resync") as EventListener);
      es.addEventListener("message_final", onEvent("message_final") as EventListener);
      es.addEventListener("tool_call", onEvent("tool_call") as EventListener);
      es.addEventListener("tool_result", onEvent("tool_result") as EventListener);
      es.addEventListener("job", onEvent("job") as EventListener);
      es.addEventListener("file", onEvent("file") as EventListener);
      es.addEventListener("files_changed", onEvent("files_changed") as EventListener);
      es.addEventListener("status", onEvent("status") as EventListener);
      es.addEventListener("done", onEvent("done") as EventListener);
      es.addEventListener("error", (e) => {
        const err = e as MessageEvent;
        if (err.data) {
          try {
            const d = JSON.parse(err.data);
            toast(String(d.message || "stream error"));
          } catch {
            /* ignore */
          }
        }
        setBusy(false);
      });
      return es;
  }, [toast]);

  function handleEvent(type: string, data: Record<string, unknown>) {
    if (type === "status") {
      setBusy(data.state === "thinking");
      if (data.state !== "thinking") {
        // the turn really is over: a presenter job may have registered its file
        // after the `done` frame, so reconcile the deliverable list here
        const cid = chatIdRef.current;
        if (cid) api.messages(cid).then((d) => setFiles(d.files)).catch(() => {});
      }
      return;
    }
    if (type === "message_start") {
      setBusy(true);
      setMessages((prev) => {
        const id = String(data.id);
        if (prev.some((m) => m.id === id)) return prev; // replayed event
        return [
          ...prev,
          {
            id,
            role: "assistant",
            content: "",
            meta: { tool_calls: [], streaming: true },
            seq: 1e9,
            created_at: Number(data.created_at || Date.now() / 1000),
          },
        ];
      });
      return;
    }
    if (type === "reset") {
      // the server abandoned a partially streamed step and is re-sending it
      const id = String(data.message_id);
      setMessages((prev) => prev.map((m) => (m.id === id ? { ...m, content: "" } : m)));
      return;
    }
    if (type === "delta") {
      const id = String(data.message_id);
      setMessages((prev) =>
        prev.map((m) =>
          m.id === id
            ? { ...m, content: (m.content || "") + String(data.text || ""), meta: { ...m.meta, streaming: true } }
            : m
        )
      );
      return;
    }
    if (type === "message_final") {
      const id = String(data.message_id);
      setMessages((prev) =>
        prev.map((m) =>
          m.id === id
            ? {
                ...m,
                content: String(data.content ?? m.content),
                meta: {
                  ...m.meta,
                  tool_calls: (data.tool_calls as Message["meta"]["tool_calls"]) || m.meta.tool_calls,
                  streaming: false,
                },
              }
            : m
        )
      );
      return;
    }
    if (type === "tool_call" || type === "tool_result") {
      const mid = String(data.message_id);
      setMessages((prev) =>
        prev.map((m) => {
          if (m.id !== mid) return m;
          const calls = [...(m.meta.tool_calls || [])];
          const idx = calls.findIndex((c) => c.id === String(data.tool_call_id));
          const next = {
            id: String(data.tool_call_id),
            name: String(data.name),
            args: (data.args as Record<string, unknown>) || {},
            job_id: data.job_id as string | undefined,
            status: (data.status as never) || "running",
            summary: (data.summary as string) || "",
            exit_code: data.exit_code as number | null | undefined,
            result: (data.result as Record<string, unknown>) || undefined,
          };
          if (idx >= 0) calls[idx] = { ...calls[idx], ...next };
          else calls.push(next);
          return { ...m, meta: { ...m.meta, tool_calls: calls } };
        })
      );
      return;
    }
    if (type === "job") {
      const jobId = String(data.id || "");
      if (!jobId) return;
      setMessages((prev) =>
        prev.map((m) => {
          const calls = m.meta.tool_calls || [];
          if (!calls.some((c) => c.job_id === jobId)) return m;
          return {
            ...m,
            meta: {
              ...m.meta,
              tool_calls: calls.map((c) =>
                c.job_id === jobId
                  ? { ...c, status: data.status as ToolCall["status"], exit_code: data.exit_code as number | null }
                  : c
              ),
            },
          };
        })
      );
      return;
    }
    if (type === "file") {
      const f = data as unknown as Attachment;
      setFiles((prev) => (prev.some((x) => x.id === f.id) ? prev : [...prev, f]));
      toast(`${f.name} published`, "success");
      return;
    }
    if (type === "files_changed") {
      const cid = chatIdRef.current;
      if (!cid) return;
      fetch(`/api/chats/${cid}/workspace`, { credentials: "same-origin" })
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => d && setWorkspace(d.items))
        .catch(() => {});
      api.messages(cid).then((d) => setFiles(d.files)).catch(() => {});
      return;
    }
    if (type === "done") {
      // Don't trust `done` alone: the server sends it before the presenter job
      // has necessarily published its `file` event (a background job finishes
      // after the turn loop returns). Keep the spinner honest with the server's
      // own turn state instead of latching idle on the first `done`.
      api.messages(chatIdRef.current || "").then((d) => {
        const working = !!(d.turn && d.turn.running);
        setBusy(working);
        setMessages((prev) =>
          prev.map((m) => ({ ...m, meta: { ...m.meta, streaming: working && !m.meta.done } }))
        );
      }).catch(() => {
        setBusy(false);
        setMessages((prev) =>
          prev.map((m) => ({ ...m, meta: { ...m.meta, streaming: false } }))
        );
      });
      onRefreshChats();
      const cid = chatIdRef.current;
      if (cid) {
        fetch(`/api/chats/${cid}/workspace`, { credentials: "same-origin" })
          .then((r) => (r.ok ? r.json() : null))
          .then((d) => d && setWorkspace(d.items))
          .catch(() => {});
      }
      if (data.stopped) toast("Generation stopped", "info");
      return;
    }
  }

  // ------------------------------------------------------------- attachments
  const ensureChat = useCallback(() => {
    if (chatId) return Promise.resolve(chatId);
    if (createRef.current) return createRef.current;
    const p = api.createChat()
      .then((c) => {
        setChatId(c.id);
        chatIdRef.current = c.id;
        cursorRef.current = 0;
        navigate(`/c/${c.id}`, { replace: true });
        onRefreshChats();
        return c.id;
      })
      .finally(() => {
        // never keep a settled promise: a failed create must be retryable
        createRef.current = null;
      });
    createRef.current = p;
    return p;
  }, [chatId, navigate, onRefreshChats]);

  const attach = useCallback(
    (picked: File[]) => {
      if (picked.length === 0) return;
      ensureChat()
        .then((cid) => {
          picked.forEach((file) => {
            const key = `${file.name}-${file.size}-${Math.random().toString(36).slice(2, 8)}`;
            const ctrl = new AbortController();
            abortMap.current[key] = ctrl;
            setPending((prev) => [
              ...prev,
              { key, name: file.name, size: file.size, progress: 0, file },
            ]);
            startUpload(cid, key, file, ctrl);
          });
        })
        .catch((e) => toast(e instanceof Error ? e.message : "could not create chat"));
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [ensureChat]
  );

  function startUpload(cid: string, key: string, file: File, ctrl: AbortController) {
    api
      .upload(
        cid,
        file,
        (pct) =>
          setPending((prev) => prev.map((p) => (p.key === key ? { ...p, progress: pct } : p))),
        ctrl.signal
      )
      .then((rec) => {
        setPending((prev) =>
          prev.map((p) => (p.key === key ? { ...p, id: rec.id, progress: 100, error: undefined } : p))
        );
        setFiles((prev) => [...prev, rec]);
        api
          .messages(cid)
          .then((d) => setFiles(d.files))
          .catch(() => {});
      })
      .catch((e) => {
        const msg = e instanceof ApiError ? e.message : "upload failed";
        setPending((prev) =>
          prev.map((p) => (p.key === key ? { ...p, error: msg, progress: 0 } : p))
        );
        toast(`${file.name}: ${msg}`);
      })
      .finally(() => {
        delete abortMap.current[key];
      });
  }

  const uploading = pending.some((p) => !p.id && !p.error);

  // -------------------------------------------------------------- sending
  async function send(textOverride?: string) {
    const text = (textOverride ?? input).trim();
    const readyIds = pending.filter((p) => p.id && !p.error).map((p) => p.id as string);
    if (!text && readyIds.length === 0) return;
    let cid: string;
    try {
      cid = await ensureChat();
    } catch {
      toast("Could not start a chat");
      return;
    }
    // keep the draft until the send is accepted, so a failure is not data loss
    const draft = input;
    const draftPending = pending;
    setInput("");
    setPending([]);
    setBusy(true);
    const optimistic: Message = {
      id: `tmp_${Date.now()}`,
      role: "user",
      content: text,
      meta: { attachments: pending.filter((p) => p.id).map((p) => ({
        id: p.id as string, name: p.name, size: p.size,
      })) },
      seq: 1e9,
      created_at: Date.now() / 1000,
    };
    setMessages((prev) => [...prev, optimistic]);
    try {
      // N4: adopt the server's id. The optimistic bubble is fine for paint, but
      // the id is what PATCH/delete/edit need -- keeping `tmp_…` made "edit
      // message" 404 on every message after the first in a session.
      const res = await api.send(cid, text, readyIds);
      const savedId = res?.user_message?.id;
      if (savedId) {
        setMessages((prev) =>
          prev.map((m) => (m.id === optimistic.id ? { ...m, id: savedId } : m))
        );
      }
      connect(cid);
      if (title === "New chat" && text) setTitle(text.slice(0, 60));
      onRefreshChats();
    } catch (e) {
      toast(e instanceof Error ? e.message : "send failed");
      // the bubble was never accepted: take it back out of the transcript
      setMessages((prev) => prev.filter((m) => m.id !== optimistic.id));
      setInput(draft);
      setPending(draftPending);
      setBusy(false);
    }
  }

  async function stop() {
    if (!chatId) return;
    try {
      await api.stop(chatId);
      setBusy(false);
    } catch (e) {
      toast(e instanceof Error ? e.message : "stop failed");
    }
  }

  async function regenerate() {
    if (!chatId) return;
    setBusy(true);
    try {
      await api.regenerate(chatId);
      const d = await api.messages(chatId);
      setMessages(d.messages);
      connect(chatId);
    } catch (e) {
      toast(e instanceof Error ? e.message : "regenerate failed");
      setBusy(false);
    }
  }

  async function editAndResend(messageId: string, text: string) {
    if (!chatId) return;
    setBusy(true);
    try {
      // truncate at the edited message server-side, then re-run the turn
      await api.editMessage(chatId, messageId, text);
      const d = await api.messages(chatId);
      setMessages(d.messages);
      setBusy(!!d.turn?.running);
      connect(chatId);
      onRefreshChats();
    } catch (e) {
      toast(e instanceof Error ? e.message : "edit failed");
      setBusy(false);
    }
  }

  // ------------------------------------------------------- drag & drop / paste
  useEffect(() => {
    const onDragEnter = (e: DragEvent) => {
      if (!e.dataTransfer?.types.includes("Files")) return;
      dragDepth.current += 1;
      setDragging(true);
    };
    const onDragLeave = () => {
      dragDepth.current = Math.max(0, dragDepth.current - 1);
      if (dragDepth.current === 0) setDragging(false);
    };
    const onDragOver = (e: DragEvent) => e.preventDefault();
    const onDrop = (e: DragEvent) => {
      e.preventDefault();
      dragDepth.current = 0;
      setDragging(false);
      const dropped = Array.from(e.dataTransfer?.files || []);
      if (dropped.length) attach(dropped);
    };
    const onPaste = (e: ClipboardEvent) => {
      const target = e.target as HTMLElement;
      if (target?.tagName === "TEXTAREA" || target?.tagName === "INPUT") {
        const items = Array.from(e.clipboardData?.items || []);
        const imgs = items.filter((i) => i.kind === "file");
        if (imgs.length === 0) return;
      }
      const pasted = Array.from(e.clipboardData?.files || []);
      if (pasted.length) {
        e.preventDefault();
        attach(pasted);
      }
    };
    window.addEventListener("dragenter", onDragEnter);
    window.addEventListener("dragleave", onDragLeave);
    window.addEventListener("dragover", onDragOver);
    window.addEventListener("drop", onDrop);
    window.addEventListener("paste", onPaste);
    return () => {
      window.removeEventListener("dragenter", onDragEnter);
      window.removeEventListener("dragleave", onDragLeave);
      window.removeEventListener("dragover", onDragOver);
      window.removeEventListener("drop", onDrop);
      window.removeEventListener("paste", onPaste);
    };
  }, [attach]);

  const visible = useMemo(() => messages.filter((m) => m.role !== "tool"), [messages]);
  const lastAssistantId = useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i--) {
      if (messages[i].role === "assistant") return messages[i].id;
    }
    return null;
  }, [messages]);

  const totalPresented = files.filter((f) => f.kind === "presented").length;

  /** Time window covered by assistant message `i`: from the previous assistant
   *  (or the user turn that prompted it) up to its own creation time. */
  /**
   * Files a turn produced, attached to the turn's *final* reply so a
   * multi-step turn shows one file strip instead of one per step. The window
   * runs from the user message that opened the turn to the next one.
   */
  function turnWindow(i: number): { start: number; end: number } | null {
    const m = visible[i];
    if (!m || m.role !== "assistant") return null;
    let end = Number.MAX_SAFE_INTEGER;
    for (let j = i + 1; j < visible.length; j++) {
      if (visible[j].role === "user") {
        end = visible[j].created_at;
        break;
      }
      if (visible[j].role === "assistant") return null; // not the last reply of this turn
    }
    let start = 0;
    for (let j = i - 1; j >= 0; j--) {
      if (visible[j].role === "user") {
        start = visible[j].created_at;
        break;
      }
    }
    return { start: start - 1, end };
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* top bar */}
      <header className="flex h-12 shrink-0 items-center gap-2 border-b border-ink-200/70 px-2 dark:border-white/10 sm:px-3">
        <button
          onClick={openSidebar}
          className="grid h-9 w-9 place-items-center rounded-lg text-ink-600 hover:bg-black/5 dark:text-ink-300 dark:hover:bg-white/10 md:hidden"
          aria-label="Open sidebar"
        >
          <IconMenu width={19} height={19} />
        </button>
        <div className="min-w-0 flex-1">
          <p className="truncate text-[13.5px] font-medium">{chatId ? title : "New chat"}</p>
        </div>
        {totalPresented > 0 && (
          <span className="hidden items-center gap-1 rounded-full bg-accent/10 px-2 py-1 text-[11px] font-medium text-accent sm:inline-flex">
            <IconFile width={12} height={12} /> {totalPresented} presented
          </span>
        )}
        <button
          onClick={() => navigate("/c/new")}
          className="grid h-9 w-9 place-items-center rounded-lg text-ink-600 hover:bg-black/5 dark:text-ink-300 dark:hover:bg-white/10 md:hidden"
          aria-label="New chat"
        >
          <IconPlus width={19} height={19} />
        </button>
      </header>

      {offline && (
        <div className="bg-amber-500/15 px-4 py-1.5 text-center text-[12px] text-amber-800 dark:text-amber-200">
          You're offline. Messages will fail until the connection returns.
        </div>
      )}

      {/* messages */}
      <div
        ref={scroller}
        data-testid="transcript"
        data-streaming={busy ? "1" : "0"}
        className="scroll-thin relative min-h-0 flex-1 overflow-y-auto"
      >
        {loading ? (
          <div className="mx-auto w-full max-w-3xl space-y-4 px-4 py-8">
            {[70, 92, 52, 84].map((w, i) => (
              <div key={i} className="skeleton h-4" style={{ width: `${w}%` }} />
            ))}
          </div>
        ) : visible.length === 0 ? (
          <EmptyState demo={demo} onPick={(t) => setInput(t)} />
        ) : (
          <div className="mx-auto w-full max-w-3xl px-3 pb-4 pt-3 sm:px-5">
            {visible.map((m, i) => (
              <MessageView
                turnWindow={turnWindow(i)}
                key={m.id}
                message={m}
                streaming={busy && m.id === lastAssistantId && (i === visible.length - 1 || !m.meta.done)}
                isLast={i === visible.length - 1}
                files={files}
                onEdit={(text) => editAndResend(m.id, text)}
                onRegenerate={regenerate}
                onDownload={(id) => {
                  const f = files.find((x) => x.id === id);
                  if (f) api.download(f).catch((e) => toast(e.message));
                }}
                onPreview={(id) => {
                  const f = files.find((x) => x.id === id);
                  if (f) setPreview(f);
                }}
                busy={busy}
              />
            ))}
            {busy && (
              <div className="flex items-center gap-2 py-3 text-[12px] text-ink-500" aria-live="polite">
                <span className="h-1.5 w-1.5 animate-pulseSoft rounded-full bg-accent" />
                agent is working — long jobs keep running in the background
              </div>
            )}
          </div>
        )}

        {!atBottom && visible.length > 0 && (
          <button
            onClick={jump}
            className="sticky bottom-3 left-1/2 z-10 -translate-x-1/2 rounded-full border border-ink-200 bg-white p-2 text-ink-600 shadow-lg dark:border-ink-700 dark:bg-ink-800 dark:text-ink-200"
            aria-label="Jump to latest message"
          >
            <IconArrowDown width={16} height={16} />
          </button>
        )}
      </div>

      {/* composer */}
      <div className="composer shrink-0 bg-gradient-to-t from-ink-50 via-ink-50 to-transparent pt-1 dark:from-ink-950 dark:via-ink-950">
        {chatId && <WorkspaceStrip items={workspace} />}
        <Composer
          value={input}
          onChange={setInput}
          onSend={() => send()}
          onStop={stop}
          busy={busy}
          uploading={uploading}
          pending={pending}
          onAttach={attach}
          onCancelUpload={(key) => {
            abortMap.current[key]?.abort();
            setPending((prev) => prev.filter((p) => p.key !== key));
          }}
          onRetryUpload={(key) => {
            const p = pending.find((x) => x.key === key);
            if (!p || !chatId) return;
            const ctrl = new AbortController();
            abortMap.current[key] = ctrl;
            setPending((prev) =>
              prev.map((x) => (x.key === key ? { ...x, error: undefined, progress: 0 } : x))
            );
            startUpload(chatId, key, p.file, ctrl);
          }}
          onRemovePending={(key) => setPending((prev) => prev.filter((p) => p.key !== key))}
          placeholder={
            visible.length === 0
              ? "Tell the agent what to do — or attach a file first"
              : "Ask for a change, a conversion, a summary…"
          }
        />
      </div>

      {dragging && (
        <div className="pointer-events-none fixed inset-0 z-40 grid place-items-center bg-accent/10 backdrop-blur-[2px]">
          <div className="rounded-2xl border-2 border-dashed border-accent bg-white/95 px-8 py-6 text-center shadow-xl dark:bg-ink-900/95">
            <p className="text-sm font-medium">Drop files anywhere</p>
            <p className="mt-1 text-[12px] text-ink-500">Any type. They land in this chat's workspace.</p>
          </div>
        </div>
      )}

      {preview && (
        <PreviewModal
          file={preview}
          onClose={() => setPreview(null)}
          onDownload={() => api.download(preview).catch((e) => toast(e.message))}
        />
      )}
    </div>
  );
}

function EmptyState({ demo, onPick }: { demo: boolean; onPick: (t: string) => void }) {
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col items-center px-5 pb-6 pt-10 text-center sm:pt-16">
      <div className="grid h-11 w-11 place-items-center rounded-2xl bg-accent text-white shadow-lg shadow-accent/20">
        <IconSpark width={22} height={22} />
      </div>
      <h1 className="mt-4 text-[22px] font-semibold tracking-tight sm:text-2xl">
        What should I work on?
      </h1>
      <p className="mt-1.5 max-w-md text-[13.5px] text-ink-500 dark:text-ink-400">
        Upload any file and ask for a result. I have real shell, PDF, Office, image and
        ffmpeg tooling inside a sandbox that can only see this chat.
      </p>
      {demo && (
        <p className="mt-3 rounded-lg bg-amber-500/10 px-3 py-1.5 text-[11.5px] text-amber-700 dark:text-amber-300">
          Demo mode is on — the model is scripted, the tools are real.
        </p>
      )}
      <div className="mt-6 grid w-full gap-2 sm:grid-cols-2">
        {EXAMPLES.map((ex) => (
          <button
            key={ex.text}
            onClick={() => onPick(ex.text)}
            className="group flex items-center gap-3 rounded-xl border border-ink-200 bg-white px-3.5 py-3 text-left text-[13px] transition hover:border-accent/40 hover:shadow-sm dark:border-ink-700 dark:bg-ink-900 dark:hover:border-accent/40"
          >
            <span className="rounded-md bg-ink-100 px-1.5 py-0.5 font-mono text-[10px] text-ink-500 dark:bg-white/5">
              {ex.icon}
            </span>
            <span className="flex-1">{ex.text}</span>
          </button>
        ))}
      </div>
      <p className="mt-6 text-[11.5px] text-ink-400">
        {fmtBytes(0) && ""}Files are private to this chat · 0.2 vCPU / 512 MB sandbox · jobs
        background after 60s
      </p>
    </div>
  );
}
