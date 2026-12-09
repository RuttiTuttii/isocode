<script lang="ts">
  // an answer of the model as markdown. the html comes from lib/markdown.ts (raw html escaped, links filtered),
  // clicks are delegated here: external links open in the system browser, file links go to the host, code blocks copy
  import { renderMarkdown } from "../../lib/markdown";
  import { inTauri } from "../../lib/env";

  interface Props {
    text: string;
    streaming?: boolean;
    onopenfile?: (path: string) => void;
  }

  let { text, streaming = false, onopenfile }: Props = $props();
  const html = $derived(renderMarkdown(text));

  async function openExternal(url: string) {
    if (inTauri()) {
      const { open } = await import("@tauri-apps/plugin-shell");
      await open(url);
    } else {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  }

  async function copy(button: HTMLElement) {
    const code = button.closest(".md-code")?.querySelector("code")?.textContent ?? "";
    try {
      await navigator.clipboard.writeText(code);
      button.textContent = "Скопировано";
    } catch {
      button.textContent = "Не вышло";
    }
    setTimeout(() => (button.textContent = "Копировать"), 1400);
  }

  function onclick(event: MouseEvent) {
    const el = event.target as HTMLElement | null;
    const button = el?.closest<HTMLElement>("[data-copy]");
    if (button) return void copy(button);
    const link = el?.closest<HTMLAnchorElement>("a");
    if (!link) return;
    // never let the webview navigate away from the app
    event.preventDefault();
    if (link.dataset.ext) void openExternal(link.dataset.ext);
    else if (link.dataset.file) onopenfile?.(link.dataset.file);
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="md" class:live={streaming} {onclick}>{@html html}</div>

<style>
  .md { min-width: 0; line-height: var(--lh-body); overflow-wrap: anywhere; text-wrap: pretty; }
  .md :global(> :first-child) { margin-top: 0; }
  .md :global(> :last-child) { margin-bottom: 0; }
  .md :global(p), .md :global(ul), .md :global(ol), .md :global(blockquote), .md :global(.md-code), .md :global(.md-table), .md :global(hr) { margin: 0 0 var(--space-3); }
  .md :global(h1), .md :global(h2), .md :global(h3), .md :global(h4), .md :global(h5), .md :global(h6) {
    margin: var(--space-4) 0 var(--space-2); font-family: var(--font-sans); font-weight: 600; line-height: var(--lh-snug); letter-spacing: var(--tracking-tight);
  }
  .md :global(h1) { font-size: var(--fs-xl); }
  .md :global(h2) { font-size: var(--fs-lg); }
  .md :global(h3), .md :global(h4), .md :global(h5), .md :global(h6) { font-size: var(--fs-md); }
  .md :global(ul), .md :global(ol) { padding-left: 1.4em; }
  .md :global(li) { margin: 2px 0; }
  .md :global(li > ul), .md :global(li > ol) { margin: 2px 0 0; }
  .md :global(li:has(> input[type="checkbox"])) { list-style: none; margin-left: -1.2em; }
  .md :global(input[type="checkbox"]) { margin: 0 6px 0 0; vertical-align: -1px; accent-color: var(--accent); }
  .md :global(blockquote) { padding: 0 0 0 var(--space-3); border-left: 3px solid var(--border-strong); color: var(--text-muted); }
  .md :global(hr) { border: 0; border-top: 1px solid var(--border); }
  .md :global(a) { color: var(--accent-text); text-decoration: underline; text-underline-offset: 2px; text-decoration-thickness: 1px; cursor: pointer; }
  .md :global(a.md-file) { font-family: var(--font-mono); font-size: 0.9em; }
  .md :global(:not(pre) > code) { font: 0.86em var(--font-mono); padding: 1px 6px; background: var(--surface-sunken); border: 1px solid var(--border); border-radius: var(--radius-xs); }

  /* code blocks: same palette as the terminal block */
  .md :global(.md-code) { border: 1px solid var(--term-border); border-radius: var(--radius-md); background: var(--term-bg); overflow: hidden; }
  .md :global(.md-code-head) { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); padding: 4px var(--space-2) 4px var(--space-3); background: var(--term-bar); color: var(--term-dim); font: 500 var(--fs-2xs) / 1.6 var(--font-sans); letter-spacing: var(--tracking-label); text-transform: uppercase; }
  .md :global(.md-copy) { padding: 2px 8px; border: 0; border-radius: var(--radius-xs); background: transparent; color: var(--term-dim); font: inherit; cursor: pointer; }
  .md :global(.md-copy:hover) { color: var(--term-fg); background: color-mix(in srgb, var(--term-fg) 10%, transparent); }
  .md :global(pre) { margin: 0; padding: var(--space-3); overflow-x: auto; }
  .md :global(pre code) { font: var(--fs-sm) / 1.55 var(--font-mono); color: var(--term-fg); white-space: pre; }
  .md :global(.hljs-keyword), .md :global(.hljs-selector-tag), .md :global(.hljs-built_in), .md :global(.hljs-meta .hljs-keyword) { color: var(--term-info); }
  .md :global(.hljs-string), .md :global(.hljs-regexp), .md :global(.hljs-addition), .md :global(.hljs-attr) { color: var(--term-ok); }
  .md :global(.hljs-number), .md :global(.hljs-literal), .md :global(.hljs-symbol), .md :global(.hljs-variable), .md :global(.hljs-template-variable) { color: var(--term-warn); }
  .md :global(.hljs-comment), .md :global(.hljs-quote), .md :global(.hljs-meta) { color: var(--term-dim); font-style: italic; }
  .md :global(.hljs-deletion), .md :global(.hljs-title.class_), .md :global(.hljs-type) { color: var(--term-err); }
  .md :global(.hljs-title), .md :global(.hljs-section), .md :global(.hljs-name), .md :global(.hljs-tag) { color: var(--term-prompt); }

  .md :global(.md-table) { overflow-x: auto; border: 1px solid var(--border); border-radius: var(--radius-md); }
  .md :global(table) { width: 100%; border-collapse: collapse; font-size: var(--fs-sm); font-variant-numeric: tabular-nums; }
  .md :global(th), .md :global(td) { padding: 6px var(--space-3); border-bottom: 1px solid var(--border); vertical-align: top; }
  .md :global(th:not([align])), .md :global(td:not([align])) { text-align: start; }
  .md :global(th) { background: var(--surface-sunken); font-weight: 600; }
  .md :global(tr:last-child td) { border-bottom: 0; }

  /* streaming caret sits after the last block */
  .md.live :global(> :last-child::after) { content: ""; display: inline-block; width: 0.5ch; height: 1.05em; margin-left: 2px; vertical-align: text-bottom; background: var(--accent-strong); animation: m-blink 1s steps(1) infinite; }
  .md.live:empty::after { content: ""; display: inline-block; width: 0.5ch; height: 1.05em; background: var(--accent-strong); animation: m-blink 1s steps(1) infinite; }
  :global(:root[data-motion="off"]) .md.live :global(> :last-child::after), :global(:root[data-motion="reduced"]) .md.live :global(> :last-child::after) { animation: none; }
</style>
