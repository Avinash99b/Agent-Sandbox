import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { api, fmtAgo, groupLabel } from "../lib/api";
import type { Chat } from "../lib/types";
import { useToast } from "./Toast";
import {
  IconFiles,
  IconLogout,
  IconMoon,
  IconPencil,
  IconPlus,
  IconSearch,
  IconSpark,
  IconSun,
  IconTrash,
  IconX,
} from "./Icons";

interface Props {
  me: { demo: boolean; model: string } | null;
  theme: string;
  onToggleTheme: () => void;
  onLogout: () => void;
  collapsed: boolean;
  onCollapse: (v: boolean) => void;
  /** bumped by the chat page after sends / renames so the list refreshes */
  refreshKey: number;
  mobileOpen: boolean;
  onMobileClose: () => void;
}

export default function Sidebar(props: Props) {
  const { chatId } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const toast = useToast();
  const [items, setItems] = useState<Chat[]>([]);
  const [cursor, setCursor] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [q, setQ] = useState("");
  const [renaming, setRenaming] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  // `load` is memoised on the query, so pagination must not read a stale cursor
  const cursorRef = useRef<number | null>(null);
  const sentinel = useRef<HTMLDivElement>(null);

  const load = useCallback(
    async (reset = true) => {
      try {
        if (reset) setLoading(true);
        const before = reset ? undefined : cursorRef.current || undefined;
        const data = await api.chats(q, before);
        setItems((prev) => {
          if (reset) return data.items;
          const seen = new Set(prev.map((c) => c.id));
          return [...prev, ...data.items.filter((c) => !seen.has(c.id))];
        });
        cursorRef.current = data.next_cursor;
        setCursor(data.next_cursor);
      } catch (e) {
        if ((e as { status?: number }).status !== 401)
          toast(e instanceof Error ? e.message : "could not load chats");
      } finally {
        setLoading(false);
        setLoadingMore(false);
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [q]
  );

  useEffect(() => {
    const t = setTimeout(() => load(true), q ? 250 : 0);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, props.refreshKey]);

  useEffect(() => {
    const el = sentinel.current;
    if (!el) return;
    const io = new IntersectionObserver((entries) => {
      if (entries[0].isIntersecting && cursor && !loadingMore) {
        setLoadingMore(true);
        load(false);
      }
    });
    io.observe(el);
    return () => io.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cursor, loadingMore, q]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        searchRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const grouped = useMemo(() => {
    const groups: { label: string; chats: Chat[] }[] = [];
    for (const c of items) {
      const label = groupLabel(c.updated_at);
      const last = groups[groups.length - 1];
      if (last && last.label === label) last.chats.push(c);
      else groups.push({ label, chats: [c] });
    }
    return groups;
  }, [items]);

  async function newChat() {
    try {
      const chat = await api.createChat();
      props.onMobileClose();
      navigate(`/c/${chat.id}`);
    } catch (e) {
      toast(e instanceof Error ? e.message : "could not create chat");
    }
  }

  async function commitRename(id: string, title: string) {
    const clean = title.trim();
    setRenaming(null);
    if (!clean) return;
    setItems((prev) => prev.map((c) => (c.id === id ? { ...c, title: clean } : c)));
    try {
      await api.renameChat(id, clean);
    } catch (e) {
      toast(e instanceof Error ? e.message : "rename failed");
      load(true);
    }
  }

  async function doDelete(id: string) {
    setConfirmDelete(null);
    try {
      await api.deleteChat(id);
      setItems((prev) => prev.filter((c) => c.id !== id));
      if (chatId === id) navigate("/c/new", { replace: true });
      toast("Chat deleted", "info");
    } catch (e) {
      toast(e instanceof Error ? e.message : "delete failed");
    }
  }

  const width = props.collapsed ? "md:w-[68px]" : "md:w-[268px]";

  return (
    <>
      {/* mobile scrim */}
      <div
        className={`fixed inset-0 z-30 bg-black/40 backdrop-blur-[2px] transition-opacity md:hidden ${
          props.mobileOpen ? "opacity-100" : "pointer-events-none opacity-0"
        }`}
        onClick={props.onMobileClose}
        aria-hidden
      />
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex w-[280px] shrink-0 flex-col border-r border-ink-200 bg-ink-100/80 transition-transform duration-200 dark:border-white/10 dark:bg-ink-950 ${width} md:static md:translate-x-0 ${
          props.mobileOpen ? "translate-x-0" : "-translate-x-full"
        }`}
        style={{ paddingBottom: "env(safe-area-inset-bottom)" }}
      >
        <div className="flex items-center gap-1.5 px-2.5 pb-1 pt-2.5">
          <button
            onClick={newChat}
            className="flex h-10 flex-1 items-center gap-2 rounded-xl px-2.5 text-sm font-medium transition hover:bg-black/5 dark:hover:bg-white/10"
          >
            <span className="grid h-6 w-6 place-items-center rounded-lg bg-accent text-white">
              <IconPlus width={15} height={15} />
            </span>
            {!props.collapsed && <span className="truncate">New chat</span>}
          </button>
          <button
            onClick={props.onMobileClose}
            className="grid h-9 w-9 place-items-center rounded-lg text-ink-500 hover:bg-black/5 dark:hover:bg-white/10 md:hidden"
            aria-label="Close sidebar"
          >
            <IconX width={18} height={18} />
          </button>
        </div>

        {!props.collapsed && (
          <div className="px-2.5 pb-2">
            <div className="relative">
              <IconSearch
                width={15}
                height={15}
                className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-400"
              />
              <input
                ref={searchRef}
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="Search chats"
                aria-label="Search chats"
                className="h-9 w-full rounded-lg border border-transparent bg-black/[0.04] pl-8 pr-7 text-[13px] outline-none transition placeholder:text-ink-500 focus:border-accent focus:bg-white dark:bg-white/[0.06] dark:focus:bg-ink-900"
              />
              {q && (
                <button
                  onClick={() => setQ("")}
                  className="absolute right-1.5 top-1/2 grid h-6 w-6 -translate-y-1/2 place-items-center rounded text-ink-400 hover:bg-black/5 dark:hover:bg-white/10"
                  aria-label="Clear search"
                >
                  <IconX width={13} height={13} />
                </button>
              )}
            </div>
          </div>
        )}

        <nav
          className="scroll-thin flex-1 overflow-y-auto px-2 pb-2"
          aria-label="Chat history"
        >
          {loading &&
            Array.from({ length: 6 }).map((_, i) => (
              <div key={i} className="mb-1 flex items-center gap-2 px-2 py-2.5">
                <div className="skeleton h-3 flex-1" style={{ maxWidth: `${85 - i * 8}%` }} />
              </div>
            ))}

          {!loading && items.length === 0 && (
            <p className="px-2.5 py-6 text-center text-[12.5px] text-ink-500">
              {q ? `No chats match “${q}”.` : "No chats yet. Start one above."}
            </p>
          )}

          {grouped.map((group) => (
            <div key={group.label} className="mb-2">
              {!props.collapsed && (
                <p className="px-2.5 pb-1 pt-2 text-[11px] font-medium uppercase tracking-wider text-ink-500">
                  {group.label}
                </p>
              )}
              <ul className="space-y-0.5">
                {group.chats.map((c) => {
                  const active = c.id === chatId;
                  return (
                    <li key={c.id} className="group relative">
                      {renaming === c.id ? (
                        <form
                          onSubmit={(e) => {
                            e.preventDefault();
                            const input = e.currentTarget.elements.namedItem(
                              "title"
                            ) as HTMLInputElement;
                            commitRename(c.id, input.value);
                          }}
                        >
                          <input
                            name="title"
                            defaultValue={c.title}
                            autoFocus
                            onBlur={(e) => commitRename(c.id, e.target.value)}
                            onKeyDown={(e) => e.key === "Escape" && setRenaming(null)}
                            className="h-9 w-full rounded-lg border border-accent bg-white px-2.5 text-[13px] outline-none dark:bg-ink-900"
                          />
                        </form>
                      ) : (
                        <Link
                          to={`/c/${c.id}`}
                          onClick={props.onMobileClose}
                          title={c.title}
                          className={`flex h-9 items-center gap-2 rounded-lg px-2.5 text-[13.5px] transition ${
                            active
                              ? "bg-white shadow-sm dark:bg-white/10"
                              : "hover:bg-black/5 dark:hover:bg-white/[0.06]"
                          }`}
                        >
                          {props.collapsed ? (
                            <IconSpark width={15} height={15} className="shrink-0 text-ink-400" />
                          ) : (
                            <span className="min-w-0 flex-1 truncate">
                              {q ? <Highlight text={c.title} term={q} /> : c.title}
                            </span>
                          )}
                          {!props.collapsed && (
                            <span className="shrink-0 text-[10.5px] text-ink-400 opacity-0 transition group-hover:opacity-100">
                              {fmtAgo(c.updated_at)}
                            </span>
                          )}
                        </Link>
                      )}

                      {q && c.snippet && !props.collapsed && (
                        <p className="-mt-1 mb-1 pl-2.5 pr-2 text-[11px] leading-4 text-ink-500 line-clamp-2">
                          <Highlight text={c.snippet} term={q} />
                        </p>
                      )}

                      {!props.collapsed && renaming !== c.id && (
                        <div className="absolute right-1 top-1/2 flex -translate-y-1/2 gap-0.5 opacity-0 transition group-hover:opacity-100 group-focus-within:opacity-100">
                          <button
                            onClick={(e) => {
                              e.preventDefault();
                              setRenaming(c.id);
                            }}
                            className="grid h-7 w-7 place-items-center rounded-md bg-white/90 text-ink-500 hover:text-ink-900 dark:bg-ink-800/90 dark:hover:text-white"
                            aria-label={`Rename ${c.title}`}
                          >
                            <IconPencil width={13} height={13} />
                          </button>
                          <button
                            onClick={(e) => {
                              e.preventDefault();
                              setConfirmDelete(c.id);
                            }}
                            className="grid h-7 w-7 place-items-center rounded-md bg-white/90 text-ink-500 hover:text-red-600 dark:bg-ink-800/90"
                            aria-label={`Delete ${c.title}`}
                          >
                            <IconTrash width={13} height={13} />
                          </button>
                        </div>
                      )}

                      {confirmDelete === c.id && (
                        <div className="mt-1 rounded-lg border border-red-500/30 bg-red-500/5 p-2 text-[12px]">
                          <p className="mb-1.5">
                            Delete <strong className="break-all">{c.title}</strong> and all its
                            files?
                          </p>
                          <div className="flex gap-1.5">
                            <button
                              onClick={() => doDelete(c.id)}
                              className="rounded-md bg-red-600 px-2 py-1 font-medium text-white hover:bg-red-700"
                            >
                              Delete
                            </button>
                            <button
                              onClick={() => setConfirmDelete(null)}
                              className="rounded-md border border-ink-300 px-2 py-1 dark:border-ink-600"
                            >
                              Cancel
                            </button>
                          </div>
                        </div>
                      )}
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
          <div ref={sentinel} className="h-6" />
          {loadingMore && <div className="skeleton mx-2 h-8" />}
        </nav>

        <div className="border-t border-ink-200/70 p-2 dark:border-white/10">
          {props.me?.demo && !props.collapsed && (
            <p className="mb-2 rounded-lg bg-amber-500/10 px-2.5 py-2 text-[11.5px] leading-4 text-amber-700 dark:text-amber-300">
              DEMO mode — scripted model, real tools. Set <code>OPENAI_KEY</code> for a real agent.
            </p>
          )}
          <Link
            to="/files"
            onClick={props.onMobileClose}
            className={`flex h-10 items-center gap-2.5 rounded-lg px-2.5 text-[13.5px] transition hover:bg-black/5 dark:hover:bg-white/10 ${
              location.pathname === "/files" ? "bg-white shadow-sm dark:bg-white/10" : ""
            }`}
          >
            <IconFiles width={18} height={18} className="shrink-0" />
            {!props.collapsed && <span>All files</span>}
          </Link>
          <div className="mt-1 flex items-center gap-1">
            <button
              onClick={props.onToggleTheme}
              className="grid h-10 w-10 place-items-center rounded-lg text-ink-600 hover:bg-black/5 dark:text-ink-300 dark:hover:bg-white/10"
              aria-label={`Switch to ${props.theme === "dark" ? "light" : "dark"} theme`}
            >
              {props.theme === "dark" ? <IconSun width={18} height={18} /> : <IconMoon width={18} height={18} />}
            </button>
            <button
              onClick={props.onLogout}
              className="grid h-10 w-10 place-items-center rounded-lg text-ink-600 hover:bg-black/5 dark:text-ink-300 dark:hover:bg-white/10"
              aria-label="Log out"
              title="Log out"
            >
              <IconLogout width={18} height={18} />
            </button>
            {!props.collapsed && (
              <button
                onClick={() => props.onCollapse(true)}
                className="ml-auto hidden h-10 items-center gap-1.5 rounded-lg px-2.5 text-[12px] text-ink-500 hover:bg-black/5 dark:hover:bg-white/10 md:flex"
              >
                Collapse
              </button>
            )}
            {props.collapsed && (
              <button
                onClick={() => props.onCollapse(false)}
                className="hidden h-10 w-10 place-items-center rounded-lg text-ink-500 hover:bg-black/5 dark:hover:bg-white/10 md:grid"
                aria-label="Expand sidebar"
              >
                <IconSpark width={18} height={18} />
              </button>
            )}
          </div>
        </div>
      </aside>
    </>
  );
}

/** Highlights every case-insensitive occurrence of `term` inside `text`. */
function Highlight({ text, term }: { text: string; term: string }) {
  const needle = term.trim();
  if (!needle) return <>{text}</>;
  const parts = text.split(new RegExp(`(${needle.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "ig"));
  return (
    <>
      {parts.map((part, i) =>
        part.toLowerCase() === needle.toLowerCase() ? (
          <mark key={i} className="rounded bg-accent/25 px-0.5 text-inherit">
            {part}
          </mark>
        ) : (
          <span key={i}>{part}</span>
        )
      )}
    </>
  );
}
