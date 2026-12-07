import type { Attachment, Chat, Job, Me } from "./types";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(path, {
    credentials: "same-origin",
    headers:
      init.body instanceof FormData
        ? { ...(init.headers || {}) }
        : { "Content-Type": "application/json", ...(init.headers || {}) },
    ...init,
  });
  if (res.status === 401) throw new ApiError(401, "Not authenticated");
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      /* keep statusText */
    }
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  // ---- auth
  me: () => req<Me>("/api/me"),
  login: (token: string) =>
    req<{ ok: boolean; demo: boolean }>("/api/login", {
      method: "POST",
      body: JSON.stringify({ token }),
    }),
  logout: () => req<{ ok: boolean }>("/api/logout", { method: "POST" }),

  // ---- chats
  chats: (q = "", cursor?: number, limit = 30) => {
    const p = new URLSearchParams({ limit: String(limit) });
    if (q) p.set("q", q);
    if (cursor) p.set("cursor", String(cursor));
    return req<{ items: Chat[]; next_cursor: number | null }>(`/api/chats?${p}`);
  },
  createChat: () => req<Chat>("/api/chats", { method: "POST" }),
  renameChat: (id: string, title: string) =>
    req<{ ok: boolean; title: string }>(`/api/chats/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ title }),
    }),
  deleteChat: (id: string) => req<{ ok: boolean }>(`/api/chats/${id}`, { method: "DELETE" }),
  messages: (id: string) =>
    req<{
      chat?: Chat | null;
      messages: import("./types").Message[];
      files: Attachment[];
      turn: { running: boolean; stream_id?: string; started_at?: number } | null;
      event_cursor: number;
    }>(`/api/chats/${id}/messages`),
  send: (id: string, content: string, file_ids: string[]) =>
    req<{ stream_id: string; user_message?: { id: string } }>(`/api/chats/${id}/messages`, {
      method: "POST",
      body: JSON.stringify({ content, file_ids }),
    }),
  editMessage: (chatId: string, messageId: string, content: string) =>
    req<{ ok: boolean; stream_id: string }>(
      `/api/chats/${chatId}/messages/${messageId}`,
      { method: "PATCH", body: JSON.stringify({ content }) }
    ),
  stop: (id: string) => req<{ ok: boolean }>(`/api/chats/${id}/stop`, { method: "POST" }),
  regenerate: (id: string) =>
    req<{ stream_id: string }>(`/api/chats/${id}/regenerate`, { method: "POST" }),

  // ---- uploads (XHR for progress)
  upload: (
    chatId: string,
    file: File,
    onProgress: (pct: number) => void,
    signal?: AbortSignal
  ) =>
    new Promise<Attachment>((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      const fd = new FormData();
      fd.append("file", file);
      xhr.open("POST", `/api/chats/${chatId}/upload`);
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100));
      };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) resolve(JSON.parse(xhr.responseText));
        else {
          let msg = `upload failed (${xhr.status})`;
          try {
            msg = JSON.parse(xhr.responseText).detail || msg;
          } catch {
            /* ignore */
          }
          reject(new ApiError(xhr.status, msg));
        }
      };
      xhr.onerror = () => reject(new ApiError(0, "network error during upload"));
      xhr.onabort = () => reject(new ApiError(0, "upload cancelled"));
      signal?.addEventListener("abort", () => xhr.abort());
      xhr.send(fd);
    }),

  // ---- jobs
  job: (id: string) => req<Job>(`/api/jobs/${id}`),
  killJob: (id: string, forceKill = false) =>
    req<Job>(`/api/jobs/${id}/kill`, {
      method: "POST",
      body: JSON.stringify({ forceKill }),
    }),

  // ---- files
  files: (
    params: { scope?: string; q?: string; sort?: string; cursor?: number; sync?: boolean } = {}
  ) => {
    const p = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v === undefined || v === "" || v === false) return;
      p.set(k, String(v));
    });
    return req<{
      items: Attachment[];
      total: number;
      next_cursor: number | null;
      disk_used: number;
    }>(`/api/files?${p}`);
  },
  // server default is already "keep the workspace copy"; passing the flag makes
  // the destructive case explicit rather than implicit
  deleteFile: (id: string, keepWorkspace = true) =>
    req<{ ok: boolean; name: string }>(
      `/api/files/${id}?delete_from_workspace=${keepWorkspace ? "false" : "true"}`,
      { method: "DELETE" }
    ),

  // ---- downloads: stream straight to disk when the browser allows it, so a
  // 2 GB result never materialises in JS memory. Falls back to a blob.
  download: async (file: Attachment) => {
    const url = `/api/files/${file.id}/download`;
    const w = window as unknown as {
      showSaveFilePicker?: (o: unknown) => Promise<{
        // FileSystemWritableFileStream extends WritableStream, so the body is
        // piped in; write() takes BufferSource | Blob | string | WriteParams,
        // not a ReadableStream.
        createWritable: () => Promise<
          WritableStream<Uint8Array> & { abort?: () => Promise<void> }
        >;
      }>;
    };
    const canStream =
      typeof w.showSaveFilePicker === "function" && window.isSecureContext;

    if (canStream) {
      let handle: Awaited<ReturnType<NonNullable<typeof w.showSaveFilePicker>>> | null = null;
      try {
        handle = await w.showSaveFilePicker!({
          suggestedName: file.name,
        });
      } catch (e) {
        if ((e as DOMException)?.name === "AbortError") return; // user cancelled
        handle = null;
      }
      if (handle) {
        const res = await fetch(url, { credentials: "same-origin" });
        if (!res.ok || !res.body) throw new ApiError(res.status, "download failed");
        const writable = await handle.createWritable();
        try {
          // pipeTo closes the destination on success, so no write()/close() here.
          await res.body.pipeTo(writable);
        } catch (e) {
          // a failed pipe may have already errored/closed the stream
          try {
            await writable.abort?.();
          } catch {
            /* already closed */
          }
          throw e;
        }
        return;
      }
    }

    const res = await fetch(url, { credentials: "same-origin" });
    if (!res.ok) throw new ApiError(res.status, "download failed");
    const blob = await res.blob();
    const objectUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = objectUrl;
    a.download = file.name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(objectUrl), 4000);
  },
};

export function fmtBytes(n: number): string {
  if (!n) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.min(units.length - 1, Math.floor(Math.log(n) / Math.log(1024)));
  const v = n / Math.pow(1024, i);
  return `${v >= 100 || i === 0 ? Math.round(v) : v.toFixed(1)} ${units[i]}`;
}

export function fmtDate(ts?: number): string {
  if (!ts) return "";
  return new Date(ts * 1000).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function fmtAgo(ts?: number): string {
  if (!ts) return "";
  const s = Math.max(1, Math.floor(Date.now() / 1000 - ts));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  return `${Math.floor(s / 86400)}d`;
}

export function groupLabel(ts: number): string {
  const d = new Date(ts * 1000);
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const t = d.getTime();
  if (t >= startOfToday) return "Today";
  if (t >= startOfToday - 86400000) return "Yesterday";
  if (t >= startOfToday - 7 * 86400000) return "Previous 7 days";
  return "Older";
}
