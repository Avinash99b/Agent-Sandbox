import { useEffect, useRef, useState } from "react";
import { fmtBytes } from "../lib/api";
import type { Attachment } from "../lib/types";
import { IconPaperclip, IconSend, IconStop, IconX } from "./Icons";

export interface PendingUpload {
  key: string;
  name: string;
  size: number;
  progress: number;
  error?: string;
  file: File;
  /** set once the server returns the indexed file */
  id?: string;
}

interface Props {
  value: string;
  onChange: (v: string) => void;
  onSend: () => void;
  onStop: () => void;
  busy: boolean;
  uploading: boolean;
  pending: PendingUpload[];
  onAttach: (files: File[]) => void;
  onCancelUpload: (key: string) => void;
  onRetryUpload: (key: string) => void;
  onRemovePending: (key: string) => void;
  placeholder?: string;
}

export default function Composer(props: Props) {
  const ta = useRef<HTMLTextAreaElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  // auto-grow, capped by CSS max-height
  useEffect(() => {
    const el = ta.current;
    if (!el) return;
    el.style.height = "0px";
    el.style.height = `${Math.min(el.scrollHeight, window.innerHeight * 0.42)}px`;
  }, [props.value]);

  useEffect(() => {
    if (window.innerWidth > 768) ta.current?.focus();
  }, []);

  const canSend =
    !props.busy &&
    !props.uploading &&
    (props.value.trim().length > 0 || props.pending.some((p) => p.id)) &&
    !props.pending.some((p) => p.error || !p.id);

  function keydown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      if (canSend) props.onSend();
    }
    if (e.key === "Escape") ta.current?.blur();
  }

  return (
    <div className="composer-wrap mx-auto w-full max-w-3xl px-3 pb-3 sm:px-5 sm:pb-5">
      {props.pending.length > 0 && (
        <ul className="mb-2 flex flex-wrap gap-2">
          {props.pending.map((p) => (
            <li
              key={p.key}
              className="relative flex w-[210px] items-center gap-2 overflow-hidden rounded-xl border border-ink-200 bg-white px-2.5 py-2 text-[12px] dark:border-ink-700 dark:bg-ink-900"
            >
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium" title={p.name}>
                  {p.name}
                </p>
                <p className="text-[10.5px] text-ink-500">
                  {p.error ? (
                    <span className="text-red-600 dark:text-red-400">{p.error}</span>
                  ) : p.id ? (
                    fmtBytes(p.size)
                  ) : (
                    `uploading ${p.progress}%`
                  )}
                </p>
                {!p.id && !p.error && (
                  <div className="mt-1 h-1 overflow-hidden rounded-full bg-ink-200 dark:bg-white/10">
                    <div
                      className="h-full rounded-full bg-accent transition-[width]"
                      style={{ width: `${p.progress}%` }}
                    />
                  </div>
                )}
              </div>
              {p.error ? (
                <button
                  onClick={() => props.onRetryUpload(p.key)}
                  className="shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium text-accent hover:underline"
                >
                  Retry
                </button>
              ) : null}
              <button
                onClick={() =>
                  p.id && !p.error ? props.onRemovePending(p.key) : props.onCancelUpload(p.key)
                }
                className="grid h-6 w-6 shrink-0 place-items-center rounded-md text-ink-400 hover:bg-black/5 dark:hover:bg-white/10"
                aria-label={p.id ? `Remove ${p.name}` : `Cancel upload of ${p.name}`}
              >
                <IconX width={13} height={13} />
              </button>
            </li>
          ))}
        </ul>
      )}

      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (canSend) props.onSend();
        }}
        className="flex items-end gap-1.5 rounded-[22px] border border-ink-200 bg-white p-1.5 pl-1 shadow-[0_2px_12px_rgba(0,0,0,0.06)] transition focus-within:border-ink-300 dark:border-white/15 dark:bg-ink-900 dark:shadow-none dark:focus-within:border-white/25"
      >
        <button
          type="button"
          onClick={() => fileInput.current?.click()}
          className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-ink-500 transition hover:bg-black/5 hover:text-ink-800 dark:hover:bg-white/10 dark:hover:text-white"
          aria-label="Attach files"
          title="Attach files (any type)"
        >
          <IconPaperclip width={19} height={19} />
        </button>
        <input
          ref={fileInput}
          type="file"
          multiple
          className="hidden"
          onChange={(e) => {
            const files = Array.from(e.target.files || []);
            if (files.length) props.onAttach(files);
            e.target.value = "";
          }}
        />

        <textarea
          id="composer-input"
          ref={ta}
          rows={1}
          value={props.value}
          onChange={(e) => props.onChange(e.target.value)}
          onKeyDown={keydown}
          placeholder={props.placeholder || "Message the agent…"}
          className="flex-1 px-1 py-2 text-[15px]"
          aria-label="Message the agent"
        />

        {props.busy ? (
          <button
            type="button"
            onClick={props.onStop}
            className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-ink-900 text-white transition hover:bg-ink-700 dark:bg-white dark:text-ink-900 dark:hover:bg-ink-200"
            aria-label="Stop generating"
            title="Stop"
          >
            <IconStop width={16} height={16} />
          </button>
        ) : (
          <button
            type="submit"
            disabled={!canSend}
            className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-accent text-white transition hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-ink-200 disabled:text-ink-400 dark:disabled:bg-white/10 dark:disabled:text-ink-500"
            aria-label="Send message"
            title="Send (Enter)"
          >
            <IconSend width={18} height={18} />
          </button>
        )}
      </form>
      <p className="mt-1.5 hidden text-center text-[11px] text-ink-500 sm:block">
        Enter sends · Shift+Enter newline · drop or paste files anywhere · the agent only sees this
        chat's workspace
      </p>
    </div>
  );
}
