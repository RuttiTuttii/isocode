<script lang="ts">
  // a file the agent gave to the person: icon by type, name, size, the agent's note, a preview (picture or first lines of text)
  // and two actions that go to the core. a failure is shown by the host as a toast, the card only shows the busy state
  import type { FileCardData } from "../../../lib/uiTypes";
  import Button from "../../kit/Button.svelte";
  import Icon from "../../kit/Icon.svelte";
  import { fmtBytes } from "../../kit/format";
  import type { IconName } from "../../kit/icons";

  interface Props {
    data: FileCardData;
    // resolve when the core is done
    onopen?: (path: string) => Promise<unknown>;
    onreveal?: (path: string) => Promise<unknown>;
  }
  let { data, onopen, onreveal }: Props = $props();

  const ARCHIVES = /zip|tar|gzip|x-7z|rar|compressed/;
  const icon = $derived<IconName>(data.mime.startsWith("image/") ? "image" : ARCHIVES.test(data.mime) ? "archive" : "file");
  const ext = $derived(data.name.includes(".") ? data.name.split(".").pop()!.toUpperCase() : "");

  let busy = $state<"open" | "reveal" | null>(null);

  async function run(kind: "open" | "reveal") {
    const fn = kind === "open" ? onopen : onreveal;
    if (!fn || busy) return;
    busy = kind;
    try {
      await fn(data.path);
    } finally {
      busy = null;
    }
  }
</script>

<section class="file" aria-label="Файл: {data.name}">
  <header class="head">
    <span class="tile"><Icon name={icon} size={18} /></span>
    <div class="who">
      <span class="name" title={data.path}>{data.name}</span>
      <span class="meta">{#if ext}{ext} · {/if}{fmtBytes(data.bytes)}{#if data.path !== data.name} · <span class="path">{data.path}</span>{/if}</span>
    </div>
    <div class="acts">
      <Button size="sm" icon="open" loading={busy === "open"} disabled={!onopen} onclick={() => run("open")}>Открыть</Button>
      <Button size="sm" variant="ghost" icon="folder" loading={busy === "reveal"} disabled={!onreveal} onclick={() => run("reveal")}>Показать в папке</Button>
    </div>
  </header>
  {#if data.note}<p class="note">{data.note}</p>{/if}
  {#if data.preview?.kind === "image"}
    <div class="pic"><img src={data.preview.url} alt={data.note || data.name} loading="lazy" /></div>
  {:else if data.preview?.kind === "text"}
    <pre class="txt">{data.preview.lines.join("\n")}{data.preview.truncated ? "\n…" : ""}</pre>
  {/if}
</section>

<style>
  .file { border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface-raised); overflow: hidden; }
  .head { display: flex; align-items: center; gap: var(--space-3); padding: var(--space-3); flex-wrap: wrap; }
  .tile { display: inline-flex; align-items: center; justify-content: center; flex: none; width: 36px; height: 36px; border-radius: var(--radius-sm); background: var(--surface-sunken); color: var(--text-muted); }
  .who { display: flex; flex-direction: column; gap: 2px; min-width: 0; flex: 1 1 160px; }
  .name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font: 600 var(--fs-sm) / 1.2 var(--font-sans); }
  .meta { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--fs-xs); color: var(--text-muted); }
  .path { font-family: var(--font-mono); }
  .acts { display: inline-flex; gap: var(--space-1); flex: none; }
  .note { margin: 0; padding: 0 var(--space-3) var(--space-3); font-size: var(--fs-sm); line-height: var(--lh-body); text-wrap: pretty; }
  .pic { display: flex; justify-content: center; padding: var(--space-2); border-top: 1px solid var(--border); background: var(--surface-sunken); }
  .pic img { display: block; max-width: 100%; max-height: 260px; object-fit: contain; border-radius: var(--radius-xs); }
  .txt { margin: 0; padding: var(--space-2) var(--space-3); border-top: 1px solid var(--border); background: var(--surface-sunken); font: 400 var(--fs-xs) / 18px var(--font-mono); white-space: pre-wrap; overflow-wrap: anywhere; max-height: 200px; overflow: auto; }
</style>
