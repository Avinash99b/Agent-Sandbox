import { useEffect, useRef, useState } from "react";
import { fmtAgo } from "../lib/api";
import type { Message } from "../lib/types";
import { FileCardMini, FileTile } from "./FileCard";
import Markdown from "./Markdown";
import ToolCard from "./ToolCard";
import {
  IconChevron,
  IconCopy,
  IconPencil,
  IconRefresh,
  IconSpark,
} from "./Icons";

export default function MessageView({
  message,
  streaming,
  isLast,
  files,
  onEdit,
  onRegenerate,
  onDownload,
  onPreview,
  busy,
  turnWindow,
}: {
  message: Message;
  streaming: boolean;
  isLast: boolean;
  files: import("../lib/types").Attachment[];
  onEdit: (text: string) => void;
  onRegenerate: () => void;
  onDownload: (id: string) => void;
  onPreview: (id: string) => void;
  busy: boolean;
  turnWindow?: { start: number; end: number } | null;
}) {
  const [copied, setCopied] = useState(false);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(message.content);

  if (message.role === "tool") {
    let parsed: Record<string, unknown> = {};
    try {
      parsed = JSON.parse(message.content || "{}");
    } catch {
      parsed = { raw: message.content };
    }
    const name = (message.meta as { name?: string }).name || "tool";
    return (
      <div className="my-1 pl-0 sm:pl-1">
        <ToolCard
          call={{
            id: message.id,
            name,
            args: (message.meta as { args?: Record<string, unknown> }).args || {},
            job_id: (message.meta as { job_id?: string }).job_id,
            status: (message.meta as { status?: never })?.status,
            summary: (message.meta as { summary?: string }).summary,
            result: parsed,
          }}
        />
      </div>
    );
  }

  if (message.role === "user") {
    const atts = message.meta.attachments || [];
    return (
      <div className="group flex flex-col items-end gap-1.5 py-2.5">
        <div className="max-w-[85%] rounded-2xl rounded-br-md bg-ink-200/70 px-4 py-2.5 text-[15px] leading-6 whitespace-pre-wrap break-words dark:bg-white/10">
          {message.content}
        </div>
        {atts.length > 0 && (
          <div className="flex max-w-[85%] flex-wrap justify-end gap-1.5">
            {atts.map((a) => (
              <FileCardMini key={a.id} file={a} />
            ))}
          </div>
        )}
        <div className="flex items-center gap-1 pr-1 text-ink-400">
          <span className="text-[10.5px]">{fmtAgo(message.created_at)} ago</span>
          <button
            onClick={() => {
              setDraft(message.content);
              setEditing((e) => !e);
            }}
            className="grid h-6 w-6 place-items-center rounded opacity-0 transition hover:bg-black/5 group-hover:opacity-100 focus-visible:opacity-100 dark:hover:bg-white/10"
            aria-label="Edit message"
          >
            <IconPencil width={13} height={13} />
          </button>
        </div>
        {editing && (
          <div className="w-full max-w-[85%] rounded-xl border border-ink-300 bg-white p-2 dark:border-ink-600 dark:bg-ink-900">
            <textarea
              value={draft}
              autoFocus
              onChange={(e) => setDraft(e.target.value)}
              rows={Math.min(8, draft.split("\n").length + 1)}
              className="w-full resize-none bg-transparent px-1 text-[15px] outline-none"
              onKeyDown={(e) => {
                if (e.key === "Escape") setEditing(false);
                if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                  onEdit(draft);
                  setEditing(false);
                }
              }}
            />
            <div className="flex justify-end gap-1.5 pt-1">
              <button
                onClick={() => setEditing(false)}
                className="rounded-lg px-2.5 py-1 text-[12.5px] text-ink-500 hover:bg-black/5 dark:hover:bg-white/10"
              >
                Cancel
              </button>
              <button
                onClick={() => {
                  onEdit(draft);
                  setEditing(false);
                }}
                className="rounded-lg bg-accent px-2.5 py-1 text-[12.5px] font-medium text-white hover:bg-accent-hover"
              >
                Send
              </button>
            </div>
          </div>
        )}
      </div>
    );
  }

  // assistant
  const calls = message.meta.tool_calls || [];
  // Files presented *during this turn*: between the previous assistant message
  // and this one. (Before, every presented file in the chat was listed under the
  // last bubble, and older turns showed none.)
  const presented = files.filter((f) => f.kind === "presented");
  const turn = turnWindow;
  const turnFiles = turn
    ? presented.filter((f) => {
        const mine = f.created_at ?? 0;
        return mine >= turn.start && mine <= turn.end;
      })
    : isLast
      ? presented
      : [];
  const showActions = !streaming && message.content.trim().length > 0;

  return (
    <div className="group py-2.5">
      <div className="mb-1.5 flex items-center gap-2">
        <span className="grid h-6 w-6 place-items-center rounded-full bg-accent text-white">
          <IconSpark width={13} height={13} />
        </span>
        <span className="text-[12.5px] font-medium text-ink-600 dark:text-ink-300">
          Agent
        </span>
        {streaming && (
          <span className="inline-flex items-center gap-1 text-[11px] text-ink-500">
            <span className="h-1.5 w-1.5 animate-pulseSoft rounded-full bg-accent" />
            working
          </span>
        )}
      </div>

      {message.content && <Markdown content={message.content} />}

      {calls.length > 0 && (
        <div className="mt-2 space-y-0.5">
          {calls.map((c) => (
            <ToolCard key={c.id} call={c} />
          ))}
        </div>
      )}

      {turnFiles.length > 0 && (
        <div className="mt-3 space-y-2">
          <p className="text-[11px] font-medium uppercase tracking-wider text-ink-500">
            Presented files
          </p>
          {turnFiles.map((f) => (
            <FileTile
              key={f.id}
              file={f}
              onDownload={() => onDownload(f.id)}
              onPreview={() => onPreview(f.id)}
            />
          ))}
        </div>
      )}

      {streaming && !message.content && calls.length === 0 && (
        <div className="space-y-2 pt-1">
          <div className="skeleton h-3.5 w-[62%]" />
          <div className="skeleton h-3.5 w-[78%]" />
          <div className="skeleton h-3.5 w-[41%]" />
        </div>
      )}

      {showActions && (
        <div className="mt-1.5 flex items-center gap-1 text-ink-400">
          <button
            onClick={async () => {
              await navigator.clipboard.writeText(message.content);
              setCopied(true);
              setTimeout(() => setCopied(false), 1500);
            }}
            className="inline-flex h-7 items-center gap-1 rounded-md px-1.5 text-[11.5px] transition hover:bg-black/5 hover:text-ink-700 dark:hover:bg-white/10 dark:hover:text-white"
          >
            <IconCopy width={13} height={13} /> {copied ? "Copied" : "Copy"}
          </button>
          {isLast && (
            <button
              onClick={onRegenerate}
              disabled={busy}
              className="inline-flex h-7 items-center gap-1 rounded-md px-1.5 text-[11.5px] transition hover:bg-black/5 hover:text-ink-700 disabled:opacity-40 dark:hover:bg-white/10 dark:hover:text-white"
            >
              <IconRefresh width={13} height={13} /> Regenerate
            </button>
          )}
        </div>
      )}
    </div>
  );
}

/** Collapsible "what the agent sees" strip shown above the composer. */
export function WorkspaceStrip({
  items,
}: {
  items: { path: string; size: number }[];
}) {
  const [open, setOpen] = useState(false);
  if (items.length === 0) return null;
  return (
    <div className="mx-auto mb-1 w-full max-w-3xl px-3 sm:px-5">
      <button
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center gap-2 rounded-lg px-1 py-1 text-[11.5px] text-ink-500 transition hover:text-ink-700 dark:hover:text-ink-200"
        aria-expanded={open}
      >
        <IconChevron
          width={12}
          height={12}
          className={`transition-transform ${open ? "rotate-90" : ""}`}
        />
        workspace · {items.length} file{items.length === 1 ? "" : "s"}
      </button>
      {open && (
        <ul className="mb-1 max-h-32 overflow-auto rounded-lg border border-ink-200 bg-white/60 p-2 font-mono text-[11px] dark:border-ink-700 dark:bg-ink-900/60">
          {items.map((i) => (
            <li key={i.path} className="flex justify-between gap-3 py-0.5">
              <span className="truncate">{i.path}</span>
              <span className="shrink-0 text-ink-500">{i.size.toLocaleString()} B</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Auto-scroll that yields when the user scrolls up. */
export function useStickyScroll(deps: unknown[]) {
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const [atBottom, setAtBottom] = useState(true);

  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const onScroll = () => {
      const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
      stick.current = distance < 80;
      setAtBottom(distance < 80);
    };
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => el.removeEventListener("scroll", onScroll);
  }, []);

  useEffect(() => {
    const el = scroller.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  const jump = () => {
    const el = scroller.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  };
  return { scroller, atBottom, jump };
}
