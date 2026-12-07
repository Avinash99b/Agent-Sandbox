import { fmtBytes } from "../lib/api";
import type { Attachment } from "../lib/types";
import { IconDownload, IconEye, IconFile } from "./Icons";

const TINT: Record<string, string> = {
  PDF: "bg-red-500/12 text-red-600 dark:text-red-300",
  DOC: "bg-blue-500/12 text-blue-600 dark:text-blue-300",
  DOCX: "bg-blue-500/12 text-blue-600 dark:text-blue-300",
  XLS: "bg-emerald-500/12 text-emerald-600 dark:text-emerald-300",
  XLSX: "bg-emerald-500/12 text-emerald-600 dark:text-emerald-300",
  CSV: "bg-emerald-500/12 text-emerald-600 dark:text-emerald-300",
  PPT: "bg-orange-500/12 text-orange-600 dark:text-orange-300",
  PPTX: "bg-orange-500/12 text-orange-600 dark:text-orange-300",
  PNG: "bg-violet-500/12 text-violet-600 dark:text-violet-300",
  JPG: "bg-violet-500/12 text-violet-600 dark:text-violet-300",
  JPEG: "bg-violet-500/12 text-violet-600 dark:text-violet-300",
  WEBP: "bg-violet-500/12 text-violet-600 dark:text-violet-300",
  MP4: "bg-pink-500/12 text-pink-600 dark:text-pink-300",
  MP3: "bg-pink-500/12 text-pink-600 dark:text-pink-300",
  MD: "bg-sky-500/12 text-sky-600 dark:text-sky-300",
  ZIP: "bg-amber-500/12 text-amber-600 dark:text-amber-300",
};

export function extOf(name: string) {
  const i = name.lastIndexOf(".");
  return i > 0 ? name.slice(i + 1).toUpperCase().slice(0, 5) : "FILE";
}

export function FileTile({
  file,
  onDownload,
  onPreview,
  compact,
}: {
  file: Attachment;
  onDownload?: () => void;
  onPreview?: () => void;
  compact?: boolean;
}) {
  const ext = file.ext || extOf(file.name);
  const tint = TINT[ext] || "bg-ink-500/12 text-ink-600 dark:text-ink-300";
  return (
    <div
      className={`group flex items-center gap-3 rounded-xl border border-ink-200 bg-white p-2.5 transition hover:border-ink-300 dark:border-ink-700 dark:bg-ink-900 dark:hover:border-ink-600 ${
        compact ? "" : "sm:p-3"
      }`}
    >
      <div className={`grid h-10 w-10 shrink-0 place-items-center rounded-lg ${tint}`}>
        {["PNG", "JPG", "JPEG", "WEBP", "GIF"].includes(ext) ? (
          <img
            src={`/api/files/${file.id}/preview`}
            alt=""
            className="h-10 w-10 rounded-lg object-cover"
            loading="lazy"
          />
        ) : (
          <span className="text-[10px] font-semibold tracking-wide">{ext}</span>
        )}
      </div>
      <div className="min-w-0 flex-1">
        <p className="truncate text-[13.5px] font-medium" title={file.name}>
          {file.name}
        </p>
        <p className="mt-0.5 flex items-center gap-1.5 text-[11.5px] text-ink-500 dark:text-ink-400">
          <span>{fmtBytes(file.size)}</span>
          <span aria-hidden>·</span>
          <span className="truncate">{ext}</span>
          {file.chat_title && (
            <>
              <span aria-hidden>·</span>
              <span className="truncate">{file.chat_title}</span>
            </>
          )}
        </p>
      </div>
      <div className="flex shrink-0 items-center gap-0.5">
        {file.previewable && onPreview && (
          <button
            onClick={onPreview}
            className="grid h-9 w-9 place-items-center rounded-lg text-ink-500 transition hover:bg-black/5 hover:text-ink-800 dark:hover:bg-white/10 dark:hover:text-white"
            aria-label={`Preview ${file.name}`}
            title="Preview"
          >
            <IconEye width={16} height={16} />
          </button>
        )}
        <button
          onClick={onDownload}
          className="grid h-9 w-9 place-items-center rounded-lg text-ink-500 transition hover:bg-black/5 hover:text-ink-800 dark:hover:bg-white/10 dark:hover:text-white"
          aria-label={`Download ${file.name}`}
          title="Download"
        >
          <IconDownload width={16} height={16} />
        </button>
      </div>
    </div>
  );
}

export function FileCardMini({ file }: { file: Attachment }) {
  return (
    <span className="inline-flex max-w-full items-center gap-2 rounded-lg border border-ink-200 bg-ink-50 px-2.5 py-1.5 text-[12.5px] dark:border-ink-700 dark:bg-ink-800/60">
      <IconFile width={14} height={14} className="shrink-0 text-ink-500" />
      <span className="truncate">{file.name}</span>
      <span className="shrink-0 text-[11px] text-ink-500">{fmtBytes(file.size)}</span>
    </span>
  );
}
