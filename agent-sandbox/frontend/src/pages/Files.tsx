import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, fmtBytes, fmtDate } from "../lib/api";
import type { Attachment } from "../lib/types";
import PreviewModal from "../components/PreviewModal";
import { useToast } from "../components/Toast";
import { extOf } from "../components/FileCard";
import {
  IconDownload,
  IconEye,
  IconFile,
  IconMenu,
  IconRefresh,
  IconSearch,
  IconTrash,
  IconX,
} from "../components/Icons";

const SCOPES = [
  { id: "all", label: "All" },
  { id: "presented", label: "Presented" },
  { id: "uploaded", label: "Uploaded" },
  { id: "workspace", label: "Workspace" },
];
const SORTS = [
  { id: "date", label: "Newest" },
  { id: "size", label: "Largest" },
  { id: "name", label: "Name" },
];

const ROW_H = 68;

export default function Files({ openSidebar }: { openSidebar: () => void }) {
  const toast = useToast();
  const [scope, setScope] = useState("all");
  const [sort, setSort] = useState("date");
  const [q, setQ] = useState("");
  const [items, setItems] = useState<Attachment[]>([]);
  const [total, setTotal] = useState(0);
  const [diskUsed, setDiskUsed] = useState(0);
  const [loading, setLoading] = useState(true);
  const [preview, setPreview] = useState<Attachment | null>(null);
  const [confirm, setConfirm] = useState<string | null>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const viewportH = useRef(720);
  const listRef = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      // first page syncs workspaces (new agent output), the rest are cheap
      const data = await api.files({ scope, q, sort, cursor: 0, sync: true });
      // /api/files pages server-side; pull the rest for smooth virtual scrolling
      let all = data.items;
      let cursor = data.next_cursor;
      while (cursor) {
        const more = await api.files({ scope, q, sort, cursor });
        all = [...all, ...more.items];
        cursor = more.next_cursor;
      }
      setItems(all);
      setTotal(data.total);
      setDiskUsed(data.disk_used);
    } catch (e) {
      toast(e instanceof Error ? e.message : "could not load files");
    } finally {
      setLoading(false);
    }
  }, [scope, q, sort, toast]);

  useEffect(() => {
    const t = setTimeout(load, q ? 250 : 0);
    return () => clearTimeout(t);
  }, [load, q]);

  useEffect(() => {
    const measure = () => {
      viewportH.current = listRef.current?.clientHeight || 720;
      setScrollTop((s) => s + 0);
    };
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, []);

  // --- windowed rendering: only the visible rows are in the DOM
  const start = Math.max(0, Math.floor(scrollTop / ROW_H) - 6);
  const count = Math.ceil(viewportH.current / ROW_H) + 12;
  const slice = items.slice(start, start + count);

  async function doDelete(f: Attachment, keepWorkspace = false) {
    setConfirm(null);
    try {
      await api.deleteFile(f.id, keepWorkspace);
      setItems((prev) => prev.filter((x) => x.id !== f.id));
      setTotal((t) => Math.max(0, t - 1));
      toast(`Deleted ${f.name}`, "info");
    } catch (e) {
      toast(e instanceof Error ? e.message : "delete failed");
    }
  }

  const grouped = useMemo(() => items, [items]);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex h-12 shrink-0 items-center gap-2 border-b border-ink-200/70 px-2 dark:border-white/10 sm:px-4">
        <button
          onClick={openSidebar}
          className="grid h-9 w-9 place-items-center rounded-lg text-ink-600 hover:bg-black/5 dark:text-ink-300 dark:hover:bg-white/10 md:hidden"
          aria-label="Open sidebar"
        >
          <IconMenu width={19} height={19} />
        </button>
        <h1 className="flex-1 text-[15px] font-semibold">Files</h1>
        <button
          onClick={load}
          className="grid h-9 w-9 place-items-center rounded-lg text-ink-500 hover:bg-black/5 dark:hover:bg-white/10"
          aria-label="Refresh"
        >
          <IconRefresh width={17} height={17} />
        </button>
      </header>

      <div className="shrink-0 space-y-2.5 px-3 py-3 sm:px-5">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-0 flex-1 sm:max-w-xs">
            <IconSearch
              width={15}
              height={15}
              className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-400"
            />
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search file names"
              aria-label="Search files"
              className="h-9 w-full rounded-lg border border-ink-200 bg-white pl-8 pr-7 text-[13px] outline-none focus:border-accent dark:border-ink-700 dark:bg-ink-900"
            />
            {q && (
              <button
                onClick={() => setQ("")}
                className="absolute right-1.5 top-1/2 grid h-6 w-6 -translate-y-1/2 place-items-center rounded text-ink-400"
                aria-label="Clear"
              >
                <IconX width={13} height={13} />
              </button>
            )}
          </div>
          <div
            className="flex items-center gap-0.5 rounded-lg bg-ink-100 p-0.5 text-[12.5px] dark:bg-white/[0.07]"
            role="tablist"
            aria-label="File scope"
          >
            {SCOPES.map((s) => (
              <button
                key={s.id}
                role="tab"
                aria-selected={scope === s.id}
                onClick={() => setScope(s.id)}
                className={`rounded-md px-2.5 py-1.5 transition ${
                  scope === s.id
                    ? "bg-white font-medium shadow-sm dark:bg-ink-700"
                    : "text-ink-500 hover:text-ink-800 dark:hover:text-ink-200"
                }`}
              >
                {s.label}
              </button>
            ))}
          </div>
          <select
            value={sort}
            onChange={(e) => setSort(e.target.value)}
            aria-label="Sort files"
            className="h-9 rounded-lg border border-ink-200 bg-white px-2 text-[12.5px] outline-none dark:border-ink-700 dark:bg-ink-900"
          >
            {SORTS.map((s) => (
              <option key={s.id} value={s.id}>
                {s.label}
              </option>
            ))}
          </select>
        </div>
        <p className="text-[12px] text-ink-500">
          {total} file{total === 1 ? "" : "s"} · {fmtBytes(diskUsed)} used on disk
        </p>
      </div>

      <div
        ref={listRef}
        onScroll={(e) => setScrollTop((e.target as HTMLDivElement).scrollTop)}
        className="scroll-thin min-h-0 flex-1 overflow-y-auto px-3 pb-6 sm:px-5"
      >
        {loading ? (
          <div className="space-y-2">
            {Array.from({ length: 6 }).map((_, i) => (
              <div key={i} className="skeleton h-16 rounded-xl" />
            ))}
          </div>
        ) : items.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-20 text-center">
            <div className="mb-3 grid h-12 w-12 place-items-center rounded-2xl bg-ink-100 text-ink-400 dark:bg-white/5">
              <IconFile width={22} height={22} />
            </div>
            <p className="text-sm font-medium">No files here yet</p>
            <p className="mt-1 max-w-xs text-[12.5px] text-ink-500">
              Upload something in a chat, or ask the agent to make a file — anything it publishes
              shows up here.
            </p>
            <Link
              to="/c/new"
              className="mt-4 rounded-lg bg-accent px-3 py-2 text-[13px] font-medium text-white hover:bg-accent-hover"
            >
              Start a chat
            </Link>
          </div>
        ) : (
          <div style={{ height: grouped.length * ROW_H, position: "relative" }}>
            <div style={{ transform: `translateY(${start * ROW_H}px)` }}>
              {slice.map((f) => {
                const ext = f.ext || extOf(f.name);
                return (
                  <div key={f.id} style={{ height: ROW_H }} className="relative py-1">
                    <div className="flex h-full items-center gap-3 rounded-xl border border-ink-200 bg-white px-3 transition hover:border-ink-300 dark:border-ink-700 dark:bg-ink-900 dark:hover:border-ink-600">
                      <div className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-ink-100 font-mono text-[9.5px] font-semibold text-ink-600 dark:bg-white/5 dark:text-ink-300">
                        {ext.slice(0, 4)}
                      </div>
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-[13.5px] font-medium">{f.name}</p>
                        <p className="flex items-center gap-1.5 truncate text-[11.5px] text-ink-500">
                          <span>{fmtBytes(f.size)}</span>
                          <span aria-hidden>·</span>
                          <span>{ext}</span>
                          <span aria-hidden>·</span>
                          {f.chat_id ? (
                            <Link
                              to={`/c/${f.chat_id}`}
                              className="truncate hover:text-accent hover:underline"
                            >
                              {f.chat_title || "chat"}
                            </Link>
                          ) : (
                            <span>no chat</span>
                          )}
                          <span aria-hidden>·</span>
                          <span className="shrink-0">{fmtDate(f.created_at)}</span>
                          {f.kind === "presented" && (
                            <span className="shrink-0 rounded-full bg-accent/10 px-1.5 py-0.5 text-[10px] font-medium text-accent">
                              presented
                            </span>
                          )}
                          {f.missing && (
                            <span className="shrink-0 rounded-full bg-red-500/10 px-1.5 py-0.5 text-[10px] font-medium text-red-600 dark:text-red-300">
                              missing
                            </span>
                          )}
                        </p>
                      </div>
                      <div className="flex shrink-0 items-center gap-0.5">
                        {f.previewable && (
                          <button
                            onClick={() => setPreview(f)}
                            className="grid h-9 w-9 place-items-center rounded-lg text-ink-500 hover:bg-black/5 hover:text-ink-900 dark:hover:bg-white/10 dark:hover:text-white"
                            aria-label={`Preview ${f.name}`}
                            title="Preview"
                          >
                            <IconEye width={16} height={16} />
                          </button>
                        )}
                        <button
                          onClick={() => api.download(f).catch((e) => toast(e.message))}
                          className="grid h-9 w-9 place-items-center rounded-lg text-ink-500 hover:bg-black/5 hover:text-ink-900 dark:hover:bg-white/10 dark:hover:text-white"
                          aria-label={`Download ${f.name}`}
                          title="Download"
                        >
                          <IconDownload width={16} height={16} />
                        </button>
                        <button
                          onClick={() => setConfirm(f.id)}
                          className="grid h-9 w-9 place-items-center rounded-lg text-ink-500 hover:bg-red-500/10 hover:text-red-600"
                          aria-label={`Delete ${f.name}`}
                          title="Delete"
                        >
                          <IconTrash width={16} height={16} />
                        </button>
                      </div>
                    </div>
                    {confirm === f.id && (
                      // overlay: the row has a fixed height for virtual scrolling
                      <div className="absolute inset-x-0 top-1 z-20 rounded-xl border border-red-500/40 bg-red-50 p-2.5 text-[12.5px] shadow-lg dark:bg-ink-800">
                        <p className="mb-1.5">
                          Delete <strong className="break-all">{f.name}</strong>?{" "}
                          {f.kind === "presented" && (
                            <>This also deletes the copy in its chat's workspace (
                              <span className="font-mono">workspace/</span>).</>
                          )}{" "}
                          This cannot be undone.
                        </p>
                        <div className="flex gap-1.5">
                          <button
                            onClick={() => doDelete(f)}
                            className="rounded-md bg-red-600 px-2.5 py-1 font-medium text-white hover:bg-red-700"
                          >
                            Delete file
                          </button>
                          {f.kind === "presented" && (
                            <button
                              onClick={() => doDelete(f, true)}
                              className="rounded-md border border-ink-300 px-2.5 py-1 dark:border-ink-600"
                              title="Remove the copy in present/ but keep the workspace file"
                            >
                              Keep workspace copy
                            </button>
                          )}
                          <button
                            onClick={() => setConfirm(null)}
                            className="rounded-md border border-ink-300 px-2.5 py-1 dark:border-ink-600"
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>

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
