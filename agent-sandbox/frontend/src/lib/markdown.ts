import DOMPurify from "dompurify";
import { marked } from "marked";

marked.setOptions({ gfm: true, breaks: true });

/** Render markdown to sanitised HTML. Never trust model output. */
export function renderMarkdown(src: string): string {
  const raw = marked.parse(src || "", { async: false }) as string;
  return DOMPurify.sanitize(raw, {
    ALLOWED_URI_REGEXP: /^(?:https?:|mailto:|#|\/)/i,
    FORBID_TAGS: ["style", "iframe", "form", "input", "script"],
    FORBID_ATTR: ["style", "onerror", "onload"],
    ADD_ATTR: ["target", "rel"],
  });
}

const KEYWORDS =
  /\b(async|await|break|case|catch|class|const|continue|def|default|delete|do|elif|else|except|export|False|finally|for|from|function|if|import|in|instanceof|lambda|let|new|None|not|or|pass|print|raise|return|self|static|super|switch|then|throw|True|try|type|var|while|with|yield|and|as|is)\b/g;

const TOKEN_RE =
  /(#[^\n]*|\/\/[^\n]*)|("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|`(?:[^`\\]|\\.)*`)|(\b\d+(?:\.\d+)?\b)|([A-Za-z_$][\w$]*)/g;

/** Tiny, dependency-free syntax tinting for the languages we see most. */
export function highlight(code: string, lang = ""): string {
  const esc = (s: string) =>
    s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  if (["text", "plain", "log", "output", ""].includes(lang)) return esc(code);
  return esc(code).replace(TOKEN_RE, (m, comment, str, num, ident) => {
    if (comment) return `<span class="tok-c">${comment}</span>`;
    if (str) return `<span class="tok-s">${str}</span>`;
    if (num) return `<span class="tok-n">${num}</span>`;
    if (ident) {
      if (KEYWORDS.test(ident)) {
        KEYWORDS.lastIndex = 0;
        return `<span class="tok-k">${ident}</span>`;
      }
      KEYWORDS.lastIndex = 0;
      if (/^[A-Z][A-Za-z0-9_]*$/.test(ident)) return `<span class="tok-f">${ident}</span>`;
    }
    return m;
  });
}

/** Strip ANSI colour codes into spans (basic SGR support). */
export function ansiToHtml(input: string): string {
  const esc = (s: string) =>
    s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const classes: Record<string, string> = {
    "31": "a-red", "32": "a-green", "33": "a-yellow", "34": "a-blue",
    "35": "a-magenta", "36": "a-cyan", "1": "a-bold", "2": "a-dim",
  };
  let out = "";
  let open = false;
  const parts = (input || "").split(/\u001b\[([0-9;]*)m/);
  parts.forEach((part, i) => {
    if (i % 2 === 1) {
      const codes = part.split(";").filter(Boolean);
      const isReset = codes.length === 0 || codes.includes("0");
      if (open) {
        out += "</span>";
        open = false;
      }
      if (!isReset) {
        const cls = codes.map((c) => classes[c]).filter(Boolean).join(" ");
        if (cls) {
          out += `<span class="${cls}">`;
          open = true;
        }
      }
      return;
    }
    out += esc(part);
  });
  if (open) out += "</span>";
  return out;
}
