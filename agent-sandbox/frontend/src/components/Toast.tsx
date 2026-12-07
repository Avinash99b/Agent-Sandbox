import { createContext, useCallback, useContext, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { IconAlert, IconCheck, IconX } from "./Icons";

type Kind = "error" | "success" | "info";
interface Toast {
  id: number;
  kind: Kind;
  text: string;
}

const Ctx = createContext<(text: string, kind?: Kind) => void>(() => {});
export const useToast = () => useContext(Ctx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);

  const push = useCallback((text: string, kind: Kind = "error") => {
    const id = Date.now() + Math.random();
    setItems((prev) => [...prev.slice(-3), { id, kind, text }]);
    setTimeout(() => setItems((prev) => prev.filter((t) => t.id !== id)), 6000);
  }, []);

  const value = useMemo(() => push, [push]);

  return (
    <Ctx.Provider value={value}>
      {children}
      <div
        className="fixed inset-x-0 bottom-4 z-[100] flex flex-col items-center gap-2 px-4 sm:bottom-6"
        role="status"
        aria-live="polite"
      >
        {items.map((t) => (
          <div
            key={t.id}
            className="animate-slideUp flex w-full max-w-md items-start gap-3 rounded-xl border border-black/10 bg-white px-4 py-3 text-sm shadow-lg dark:border-white/10 dark:bg-ink-800"
          >
            <span
              className={
                t.kind === "error"
                  ? "mt-0.5 text-red-500"
                  : t.kind === "success"
                    ? "mt-0.5 text-accent"
                    : "mt-0.5 text-ink-400"
              }
            >
              {t.kind === "success" ? <IconCheck width={16} height={16} /> : <IconAlert width={16} height={16} />}
            </span>
            <span className="flex-1 break-words">{t.text}</span>
            <button
              className="rounded p-1 text-ink-400 hover:bg-black/5 dark:hover:bg-white/10"
              onClick={() => setItems((prev) => prev.filter((x) => x.id !== t.id))}
              aria-label="Dismiss"
            >
              <IconX width={14} height={14} />
            </button>
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}
