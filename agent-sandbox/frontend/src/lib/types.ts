export type Role = "user" | "assistant" | "tool";

export interface ToolCall {
  id: string;
  name: string;
  args: Record<string, unknown>;
  status?: JobStatus;
  job_id?: string;
  summary?: string;
  exit_code?: number | null;
  result?: Record<string, unknown>;
}

export type JobStatus =
  | "queued"
  | "running"
  | "done"
  | "failed"
  | "killed"
  | "killed_oom"
  | "lost";

export interface Message {
  id: string;
  role: Role;
  content: string;
  meta: {
    attachments?: Attachment[];
    tool_calls?: ToolCall[];
    tool_call_id?: string;
    streaming?: boolean;
    done?: boolean;
    stopped?: boolean;
    error?: string;
  };
  seq: number;
  created_at: number;
}

export interface Attachment {
  id: string;
  name: string;
  size: number;
  mime?: string;
  kind?: FileKind;
  ext?: string;
  previewable?: boolean;
  chat_id?: string;
  chat_title?: string;
  created_at?: number;
  missing?: boolean;
}

export type FileKind = "uploaded" | "presented" | "workspace";

export interface Chat {
  id: string;
  title: string;
  created_at: number;
  updated_at: number;
  snippet?: string;
}

export interface Me {
  ok: boolean;
  demo: boolean;
  model: string;
  sandbox: { mode: string; network: boolean; reason?: string };
  limits: { max_concurrent_jobs: number; job_grace_seconds: number; max_upload_mb: number };
  running_jobs: number;
}

export interface Job {
  id: string;
  chat_id: string;
  tool: string;
  status: JobStatus;
  summary: string;
  exit_code?: number | null;
  error?: string | null;
  created_at?: number;
  started_at?: number;
  finished_at?: number;
  stdout?: string;
  stderr?: string;
}
