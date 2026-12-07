import { useEffect, useRef, useState } from "react";
import { api, fmtAgo } from "../lib/api";
import { ansiToHtml } from "../lib/markdown";
import type { Job, ToolCall } from "../lib/types";
import { useToast } from "./Toast";
import {
  IconAlert,
  IconCheck,
  IconChevron,
  IconTerminal,
  IconX,
} from "./Icons";

const STATUS: Record<
  string,
  { label: string; chip: string; dot: string }
> = {
  queued: {
    label: "queued",
    chip: "bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-500/25",
    dot: "bg-amber-500",
  },
  running: {
    label: "running",
    chip: "bg-sky-500/10 text-sky-700 dark:text-sky-300 border-sky-500/25",
    dot: "bg-sky-500",
  },
  done: {
    label: "done",
    chip: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-500/25",
    dot: "bg-emerald-500",
  },
  failed: {
    label: "failed",
    chip: "bg-red-500/10 text-red-700 dark:text-red-300 border-red-500/25",
    dot: "bg-red-500",
  },
  killed: {
    label: "killed",
    chip: "bg-ink-500/10 text-ink-600 dark:text-ink-300 border-ink-500/25",
    dot: "bg-ink-400",
  },
  killed_oom: {
    label: "killed · memory",
    chip: "bg-red-500/10 text-red-700 dark:text-red-300 border-red-500/25",
    dot: "bg-red-500",
  },
  lost: {
    label: "lost",
    chip: "bg-ink-500/10 text-ink-600 dark:text-ink-300 border-ink-500/25",
    dot: "bg-ink-400",
  },
  backgrounded: {
    label: "backgrounded",
    chip: "bg-violet-500/10 text-violet-700 dark:text-violet-300 border-violet-500/25",
    dot: "bg-violet-500",
  },
};

function statusKeyInitial(call: ToolCall): boolean {
  const done = call.status === "done" || call.status === "failed" || call.status === "killed";
  return !done;
}

export default function ToolCard({ call }: { call: ToolCall }) {
  const [job, setJob] = useState<Job | null>(null);
  const [loading, setLoading] = useState(false);
  const toast = useToast();
  const first = useRef(true);

  // the polled job is fresher than the status frozen into the message meta
  const [liveStatus, setLiveStatus] = useState<string | null>(null);
  const statusKey: string = liveStatus || job?.status || call.status || "running";
  const meta = STATUS[statusKey] || STATUS.running;
  const live = statusKey === "running" || statusKey === "queued";
  // finished jobs start collapsed; running/backgrounded ones start open
  const [openFlag, setOpenFlag] = useState(statusKeyInitial(call));
  const open = openFlag;
  const touched = useRef(false);

  // auto-collapse once a card we opened for the user finishes running
  useEffect(() => {
    if (!touched.current && !live) setOpenFlag(false);
  }, [live]);

  // backgrounded: the model was handed a job_id while the job kept running
  const backgrounded = statusKey === "running" && !!call.result && !!call.job_id;

  useEffect(() => {
    if (!call.job_id) return;
    let cancelled = false;
    let timer: number | undefined;

    async function pull() {
      try {
        const j = await api.job(call.job_id!);
        if (cancelled) return;
        setJob(j);
        setLiveStatus(j.status);
        if (j.status !== "running" && j.status !== "queued") setOpenFlag(false);
        setLoading(false);
        if (j.status === "running" || j.status === "queued") {
          timer = window.setTimeout(pull, 1500);
        }
      } catch {
        if (!cancelled) setLoading(false);
      }
    }

    if (live || open) pull();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [call.job_id, live, open]);

  async function kill() {
    if (!call.job_id) return;
    try {
      // graceful first: SIGTERM, then SIGKILL after 5 s (same as the API default)
      const j = await api.killJob(call.job_id, false);
      setJob(j);
      toast(`Killed ${call.job_id}`, "info");
    } catch (e) {
      toast(e instanceof Error ? e.message : "kill failed");
    }
  }

  const summary =
    call.summary ||
    (typeof call.args === "object" && call.args
      ? String((call.args as Record<string, unknown>).path ?? (call.args as Record<string, unknown>).query ?? "")
      : "");

  const logOut = job?.stdout || "";
  const logErr = job?.stderr || "";

  return (
    <div className="my-2 overflow-hidden rounded-xl border border-ink-200 bg-white/70 dark:border-ink-700 dark:bg-ink-900/60">
      <button
        type="button"
        onClick={() => {
          touched.current = true;
          setOpenFlag((o) => !o);
          if (first.current) {
            first.current = false;
            setLoading(true);
          }
        }}
        className="flex w-full items-center gap-3 px-3 py-2.5 text-left transition hover:bg-black/[0.03] dark:hover:bg-white/[0.04]"
        aria-expanded={open}
      >
        <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-ink-100 text-ink-600 dark:bg-white/5 dark:text-ink-300">
          <IconTerminal width={16} height={16} />
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-2">
            <span className="font-mono text-[12.5px] font-medium">{call.name}</span>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10.5px] font-medium ${
                backgrounded ? STATUS.backgrounded.chip : meta.chip
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  backgrounded ? STATUS.backgrounded.dot : meta.dot
                } ${live ? "animate-pulseSoft" : ""}`}
              />
              {backgrounded ? `backgrounded (${call.job_id})` : meta.label}
              {job?.exit_code !== null && job?.exit_code !== undefined && statusKey === "failed"
                ? ` · exit ${job.exit_code}`
                : ""}
            </span>
          </span>
          {summary && (
            <span className="mt-0.5 block truncate font-mono text-[11.5px] text-ink-500 dark:text-ink-400">
              {summary}
            </span>
          )}
        </span>
        <span className="shrink-0 text-ink-400">
          <IconChevron
            width={16}
            height={16}
            className={`transition-transform ${open ? "rotate-90" : ""}`}
          />
        </span>
      </button>

      {open && (
        <div className="border-t border-ink-200 px-3 py-2.5 dark:border-ink-700">
          <div className="mb-2 flex flex-wrap items-center gap-2 text-[11px] text-ink-500 dark:text-ink-400">
            {call.job_id && <span className="font-mono">{call.job_id}</span>}
            {job?.created_at && (
              <span>· started {fmtAgo(job.started_at || job.created_at)} ago</span>
            )}
            {job?.finished_at && job?.started_at && (
              <span>· took {(job.finished_at - job.started_at).toFixed(1)}s</span>
            )}
            {live && call.job_id && (
              <button
                onClick={kill}
                className="ml-auto inline-flex items-center gap-1 rounded-md border border-red-500/30 bg-red-500/10 px-2 py-1 font-medium text-red-600 hover:bg-red-500/20 dark:text-red-300"
              >
                <IconX width={12} height={12} /> Kill
              </button>
            )}
          </div>

          {Object.keys(call.args || {}).length > 0 && (
            <pre className="mb-2 max-h-40 overflow-auto rounded-lg bg-ink-100 p-2.5 font-mono text-[11.5px] leading-5 text-ink-700 dark:bg-black/40 dark:text-ink-300">
              {JSON.stringify(call.args, null, 2)}
            </pre>
          )}

          {loading && !job && (
            <div className="space-y-1.5">
              <div className="skeleton h-3 w-2/3" />
              <div className="skeleton h-3 w-1/2" />
            </div>
          )}

          {job?.error && (
            <p className="mb-2 flex items-start gap-1.5 rounded-lg bg-red-500/10 px-2.5 py-2 text-[12px] text-red-700 dark:text-red-300">
              <IconAlert width={14} height={14} className="mt-0.5 shrink-0" />
              {job.error}
            </p>
          )}

          {(logOut || logErr) && (
            <div className="tool-card space-y-2">
              {logOut && (
                <div>
                  <div className="mb-1 flex items-center gap-1.5 text-[10.5px] uppercase tracking-wide text-ink-500">
                    <IconCheck width={11} height={11} /> stdout
                  </div>
                  <pre>
                    <code
                      className="ansi"
                      dangerouslySetInnerHTML={{ __html: ansiToHtml(trimLog(logOut)) }}
                    />
                  </pre>
                </div>
              )}
              {logErr && (
                <div>
                  <div className="mb-1 flex items-center gap-1.5 text-[10.5px] uppercase tracking-wide text-ink-500">
                    <IconAlert width={11} height={11} /> stderr
                  </div>
                  <pre>
                    <code
                      className="ansi"
                      dangerouslySetInnerHTML={{ __html: ansiToHtml(trimLog(logErr)) }}
                    />
                  </pre>
                </div>
              )}
            </div>
          )}

          {!logOut && !logErr && !loading && job && !job.error && (
            <p className="text-[12px] text-ink-500">No output.</p>
          )}
        </div>
      )}
    </div>
  );
}

function trimLog(text: string): string {
  const lines = text.split("\n");
  const max = 120;
  if (lines.length <= max) return text;
  return `… ${lines.length - max} earlier lines hidden …\n` + lines.slice(-max).join("\n");
}
