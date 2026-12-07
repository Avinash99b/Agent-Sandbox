import { useEffect, useMemo, useState } from "react";
import Markdown from "./Markdown";
import { fmtBytes } from "../lib/api";
import type { Attachment } from "../lib/types";
import { IconDownload, IconX } from "./Icons";
import { extOf } from "./FileCard";

/** Inline preview for md / txt / pdf / images only. Everything else downloads. */
export default function PreviewModal({
  file,
  onClose,
  onDownload,
}: {
  file: Attachment;
  onClose: () => void;
  onDownload: () => void;
}) {
  const ext = (file.ext || extOf(file.name)).toLowerCase();
  const url = `/api/files/${file.id}/preview`;
  const [text, setText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [zoom, setZoom] = useState(1);
  const isText = ["md", "markdown", "txt", "log", "csv", "json"].includes(ext);
  const isImage = ["png", "jpg", "jpeg", "gif", "webp", "svg", "bmp"].includes(ext);
  const isPdf = ext === "pdf";
  const isMedia = ["mp4", "webm", "mp3", "wav"].includes(ext);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = "";
    };
  }, [onClose]);

  useEffect(() => {
    if (!isText) return;
    let alive = true;
    fetch(url, { credentials: "same-origin" })
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(`preview failed (${r.status})`))))
      .then((t) => alive && setText(t))
      .catch((e) => alive && setError(e.message));
    return () => {
      alive = false;
    };
  }, [url, isText]);

  const body = useMemo(() => {
    if (isText && text !== null) {
      if (ext === "md" || ext === "markdown") return <Markdown content={text} />;
      return (
        <pre className="whitespace-pre-wrap break-words font-mono text-[12.5px] leading-6 text-ink-800 dark:text-ink-200">
          {text}
        </pre>
      );
    }
    if (isImage)
      return (
        <div className="grid min-h-[50vh] place-items-center overflow-auto">
          <img
            src={url}
            alt={file.name}
            style={{ transform: `scale(${zoom})` }}
            className="max-h-[76vh] max-w-full origin-center rounded-lg transition-transform"
          />
        </div>
      );
    if (isPdf)
      // browsers render PDFs natively in an <object>; sandboxed by our headers
      return (
        <object
          data={url}
          type="application/pdf"
          className="h-[76vh] w-full rounded-lg bg-white"
          aria-label={file.name}
        >
          <p className="p-6 text-sm">
            This browser can't show PDFs inline.{" "}
            <button onClick={onDownload} className="text-accent underline">
              Download it instead
            </button>
            .
          </p>
        </object>
      );
    if (isMedia) {
      return ext === "mp3" || ext === "wav" ? (
        <audio src={url} controls className="w-full" />
      ) : (
        <video src={url} controls className="max-h-[76vh] w-full rounded-lg" />
      );
    }
    return <p className="text-sm text-ink-500">No inline preview for this type.</p>;
  }, [isText, text, ext, isImage, isPdf, isMedia, url, file.name, zoom, onDownload]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-0 backdrop-blur-sm sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-label={`Preview of ${file.name}`}
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div className="flex h-full w-full max-w-5xl flex-col overflow-hidden bg-white shadow-2xl dark:bg-ink-900 sm:h-auto sm:max-h-[90vh] sm:rounded-2xl">
        <header className="flex items-center gap-3 border-b border-ink-200 px-4 py-3 dark:border-ink-700">
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium">{file.name}</p>
            <p className="text-[11.5px] text-ink-500">
              {fmtBytes(file.size)} · {ext.toUpperCase()}
            </p>
          </div>
          {isImage && (
            <div className="hidden items-center gap-1 rounded-lg bg-ink-100 p-0.5 text-[12px] dark:bg-ink-800 sm:flex">
              {[0.5, 1, 1.5, 2].map((z) => (
                <button
                  key={z}
                  onClick={() => setZoom(z)}
                  className={`rounded-md px-2 py-1 ${
                    zoom === z ? "bg-white shadow-sm dark:bg-ink-700" : "text-ink-500"
                  }`}
                >
                  {z}×
                </button>
              ))}
            </div>
          )}
          <button
            onClick={onDownload}
            className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-ink-100 px-3 text-[12.5px] font-medium hover:bg-ink-200 dark:bg-ink-800 dark:hover:bg-ink-700"
          >
            <IconDownload width={15} height={15} /> Download
          </button>
          <button
            onClick={onClose}
            className="grid h-9 w-9 place-items-center rounded-lg text-ink-500 hover:bg-black/5 dark:hover:bg-white/10"
            aria-label="Close preview"
          >
            <IconX width={18} height={18} />
          </button>
        </header>
        <div className="scroll-thin flex-1 overflow-auto p-4 sm:p-6">
          {error ? (
            <p className="text-sm text-red-600 dark:text-red-400">{error}</p>
          ) : (
            body
          )}
        </div>
      </div>
    </div>
  );
}
