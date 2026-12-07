import { useEffect, useMemo, useRef, useState } from "react";
import { highlight, renderMarkdown } from "../lib/markdown";
import { IconCheck, IconCopy } from "./Icons";

/** Renders sanitised markdown and upgrades <pre> blocks with copy + tinting. */
export default function Markdown({ content }: { content: string }) {
  const html = useMemo(() => renderMarkdown(content), [content]);
  const ref = useRef<HTMLDivElement>(null);
  const [copied, setCopied] = useState<string | null>(null);

  useEffect(() => {
    const root = ref.current;
    if (!root) return;
    root.querySelectorAll("pre").forEach((pre) => {
      if (pre.parentElement?.classList.contains("codeblock")) return;
      const codeEl = pre.querySelector("code");
      const raw = codeEl?.textContent ?? pre.textContent ?? "";
      const lang = /language-([\w-]+)/.exec(codeEl?.className || "")?.[1] || "";
      pre.textContent = "";
      codeEl ? pre.appendChild(codeEl) : pre.appendChild(document.createTextNode(""));
      if (codeEl) codeEl.innerHTML = highlight(raw, lang);

      const shell = document.createElement("div");
      shell.className = "codeblock";
      const head = document.createElement("div");
      head.className = "cb-head";
      const label = document.createElement("span");
      label.textContent = lang || "code";
      const copy = document.createElement("button");
      copy.className = "cb-copy";
      copy.type = "button";
      copy.textContent = "Copy";
      copy.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(raw);
          copy.textContent = "Copied";
          setTimeout(() => (copy.textContent = "Copy"), 1500);
        } catch {
          copy.textContent = "Failed";
        }
      });
      head.append(label, copy);
      pre.replaceWith(shell);
      shell.append(head, pre);
    });

    root.querySelectorAll("a").forEach((a) => {
      a.setAttribute("target", "_blank");
      a.setAttribute("rel", "noopener noreferrer nofollow");
    });
  }, [html]);

  return <div ref={ref} className="md" dangerouslySetInnerHTML={{ __html: html }} />;
}

export function CodeBlock({ code, lang }: { code: string; lang?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="codeblock">
      <div className="cb-head">
        <span>{lang || "output"}</span>
        <button
          type="button"
          className="cb-copy"
          onClick={async () => {
            await navigator.clipboard.writeText(code);
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
          }}
        >
          <span className="inline-flex items-center gap-1">
            {copied ? <IconCheck width={12} height={12} /> : <IconCopy width={12} height={12} />}
            {copied ? "Copied" : "Copy"}
          </span>
        </button>
      </div>
      <pre>
        <code dangerouslySetInnerHTML={{ __html: highlight(code, lang || "text") }} />
      </pre>
    </div>
  );
}
