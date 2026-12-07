import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "../lib/api";
import { IconEye, IconSpark } from "../components/Icons";

export default function Login({ onAuthed }: { onAuthed: () => void }) {
  const [token, setToken] = useState("");
  const [show, setShow] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setError(null);
    setBusy(true);
    try {
      await api.login(token.trim());
      onAuthed();
      navigate("/c/new", { replace: true });
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.status === 401
            ? "That token is not right."
            : err.status === 429
              ? "Too many attempts — wait a minute."
              : err.message
          : "Could not reach the server.";
      setError(msg);
      inputRef.current?.select();
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-full flex-col items-center justify-center px-5 py-10">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex flex-col items-center text-center">
          <div className="mb-4 grid h-12 w-12 place-items-center rounded-2xl bg-accent text-white shadow-lg shadow-accent/25">
            <IconSpark width={24} height={24} />
          </div>
          <h1 className="text-2xl font-semibold tracking-tight">Agent-Sandbox</h1>
          <p className="mt-2 text-sm text-ink-500 dark:text-ink-400">
            Drop in a file, tell the agent what to do, take the result.
          </p>
        </div>

        <form
          onSubmit={submit}
          className="rounded-2xl border border-black/10 bg-white p-6 shadow-sm dark:border-white/10 dark:bg-ink-900"
        >
          <label htmlFor="token" className="mb-1.5 block text-sm font-medium">
            Access token
          </label>
          <div className="relative">
            <input
              id="token"
              ref={inputRef}
              type={show ? "text" : "password"}
              value={token}
              onChange={(e) => {
                setToken(e.target.value);
                setError(null);
              }}
              autoComplete="current-password"
              spellCheck={false}
              className="w-full rounded-xl border border-ink-200 bg-ink-50 px-3.5 py-2.5 pr-11 text-[15px] outline-none transition focus:border-accent focus:bg-white dark:border-ink-700 dark:bg-ink-800/60 dark:focus:bg-ink-800"
              placeholder="••••••••••••"
              aria-invalid={!!error}
              aria-describedby={error ? "token-error" : undefined}
            />
            <button
              type="button"
              onClick={() => setShow((s) => !s)}
              className="absolute right-1 top-1/2 grid h-9 w-9 -translate-y-1/2 place-items-center rounded-lg text-ink-500 hover:bg-black/5 dark:hover:bg-white/10"
              aria-label={show ? "Hide token" : "Show token"}
              aria-pressed={show}
            >
              <IconEye width={18} height={18} />
            </button>
          </div>

          {error && (
            <p
              id="token-error"
              className="mt-2.5 flex items-start gap-1.5 text-sm text-red-600 dark:text-red-400"
              role="alert"
            >
              {error}
            </p>
          )}

          <button
            type="submit"
            disabled={busy || !token.trim()}
            className="mt-5 flex h-11 w-full items-center justify-center gap-2 rounded-xl bg-accent font-medium text-white transition hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-50"
          >
            {busy ? (
              <>
                <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white" />
                Checking…
              </>
            ) : (
              "Continue"
            )}
          </button>

          <p className="mt-4 text-center text-xs text-ink-500 dark:text-ink-500">
            Stay signed in for 30 days. One shared token, no accounts.
          </p>
        </form>
      </div>
    </main>
  );
}
