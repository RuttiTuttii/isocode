// markdown of the model's answers rendered to an html string. pure (no dom), scripts/markdown.test.ts covers it.
// safety: raw html in the text is escaped, never passed through; links keep only http(s) and mailto,
// relative paths become file links the host opens itself; images are never loaded, they become links.
import { Marked, Renderer, type Tokens } from "marked";
import hljs from "highlight.js/lib/core";
import bash from "highlight.js/lib/languages/bash";
import c from "highlight.js/lib/languages/c";
import cpp from "highlight.js/lib/languages/cpp";
import css from "highlight.js/lib/languages/css";
import diff from "highlight.js/lib/languages/diff";
import dockerfile from "highlight.js/lib/languages/dockerfile";
import go from "highlight.js/lib/languages/go";
import ini from "highlight.js/lib/languages/ini";
import java from "highlight.js/lib/languages/java";
import javascript from "highlight.js/lib/languages/javascript";
import json from "highlight.js/lib/languages/json";
import markdown from "highlight.js/lib/languages/markdown";
import python from "highlight.js/lib/languages/python";
import rust from "highlight.js/lib/languages/rust";
import shell from "highlight.js/lib/languages/shell";
import sql from "highlight.js/lib/languages/sql";
import typescript from "highlight.js/lib/languages/typescript";
import xml from "highlight.js/lib/languages/xml";
import yaml from "highlight.js/lib/languages/yaml";

// a small set keeps the bundle light; aliases (py, ts, sh, yml, html, toml) come with each language
const LANGS = { bash, c, cpp, css, diff, dockerfile, go, ini, java, javascript, json, markdown, python, rust, shell, sql, typescript, xml, yaml };
for (const [name, lang] of Object.entries(LANGS)) hljs.registerLanguage(name, lang);

const ESC: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, (ch) => ESC[ch] ?? ch);
}

export type LinkTarget = { kind: "external"; url: string } | { kind: "file"; path: string } | { kind: "none" };

// what a link in the answer may point to. anything with another scheme (javascript:, data:, file:, tauri:) is dropped
export function linkTarget(href: string): LinkTarget {
  const raw = href.trim();
  if (!raw) return { kind: "none" };
  if (/^(https?:\/\/|mailto:)/i.test(raw)) return { kind: "external", url: raw };
  // a scheme or a protocol-relative url that is not on the list above
  if (/^[a-z][a-z0-9+.-]*:/i.test(raw) || raw.startsWith("//")) return { kind: "none" };
  // relative or absolute path, an anchor is not a file
  if (raw.startsWith("#")) return { kind: "none" };
  let path = raw;
  try { path = decodeURI(raw); } catch { /* keep the raw path */ }
  return { kind: "file", path: path.replace(/^\.\//, "") };
}

function anchor(target: LinkTarget, inner: string, title?: string | null): string {
  const t = title ? ` title="${escapeHtml(title)}"` : "";
  if (target.kind === "external") return `<a href="${escapeHtml(target.url)}" data-ext="${escapeHtml(target.url)}"${t}>${inner}</a>`;
  if (target.kind === "file") return `<a href="#" class="md-file" data-file="${escapeHtml(target.path)}"${t}>${inner}</a>`;
  return inner;
}

export function highlight(code: string, lang: string): string {
  if (lang && hljs.getLanguage(lang)) {
    try {
      return hljs.highlight(code, { language: lang, ignoreIllegals: true }).value;
    } catch { /* fall through to plain text */ }
  }
  return escapeHtml(code);
}

const md = new Marked({ gfm: true, breaks: true });
md.use({
  renderer: {
    // raw html from the model is shown as text, never parsed
    html({ text }: Tokens.HTML | Tokens.Tag) {
      return escapeHtml(text);
    },
    code({ text, lang }: Tokens.Code) {
      const name = ((lang ?? "").trim().split(/\s+/)[0] ?? "").toLowerCase();
      const label = name ? escapeHtml(name) : "текст";
      return `<div class="md-code"><div class="md-code-head"><span>${label}</span><button type="button" class="md-copy" data-copy>Копировать</button></div>`
        + `<pre><code class="hljs">${highlight(text.replace(/\n$/, ""), name)}</code></pre></div>`;
    },
    link(this: Renderer, { href, title, tokens }: Tokens.Link) {
      return anchor(linkTarget(href), this.parser.parseInline(tokens), title);
    },
    // images are not fetched: no tracking pixels and no remote content in the app window
    image({ href, title, text }: Tokens.Image) {
      const label = `картинка: ${escapeHtml(text || href)}`;
      const target = linkTarget(href);
      return target.kind === "none" ? label : anchor(target, label, title);
    },
    table(this: Renderer, token: Tokens.Table) {
      return `<div class="md-table">${Renderer.prototype.table.call(this, token)}</div>`;
    },
  },
});

// full answer to html. called on every streamed chunk, so it stays a single synchronous pass
export function renderMarkdown(text: string): string {
  if (!text) return "";
  return md.parse(text, { async: false }) as string;
}
