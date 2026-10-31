<script lang="ts">
  // "@" picker above the composer card: project paths with the match marked, folders with a chevron, sizes on the
  // right. same keyboard contract as SlashPalette: forward the textarea keydown to key(e)
  import type { MentionItem } from "../../../lib/uiTypes";
  import Icon from "../../kit/Icon.svelte";
  import { fmtBytes, midTrim } from "../../kit/format";
  import Palette from "./Palette.svelte";
  import { splitMatch, type Row } from "./palette";

  interface Props {
    items: MentionItem[];
    query: string; // what follows the @
    open: boolean;
    anchor: HTMLElement | null | undefined;
    id?: string;
    onpick: (item: MentionItem) => void;
    onclose: () => void;
  }
  let { items, query, open, anchor, id = "mention-picker", onpick, onclose }: Props = $props();

  // folders first, then files, each in the order the integration gave
  const rows = $derived.by(() => {
    const q = query.trim().toLowerCase();
    const hit = items.filter((it) => !q || it.path.toLowerCase().includes(q));
    const out: Row<MentionItem>[] = [];
    for (const kind of ["dir", "file"] as const) {
      for (const it of hit) if (it.kind === kind) out.push({ id: it.path, group: kind === "dir" ? "Папки" : "Файлы", item: it });
    }
    return out;
  });

  let pal: Palette<MentionItem> | undefined = $state();
  export function key(e: KeyboardEvent): boolean {
    return pal?.key(e) ?? false;
  }
  export function activeId(): string | undefined {
    return pal?.activeId();
  }

  // a long path keeps its head and the file name; the match is marked only when it survives the cut
  function shown(path: string): string {
    return midTrim(path, 64);
  }
</script>

<Palette bind:this={pal} {open} {anchor} {rows} {id} label="Файлы проекта" empty="Таких путей нет" {onpick} {onclose}>
  {#snippet row(it: MentionItem)}
    {@const [a, m, b] = splitMatch(shown(it.path), query)}
    <span class="ic"><Icon name={it.kind === "dir" ? "folder" : "file"} size={14} /></span>
    <span class="x-path" title={it.path}>{a}{#if m}<mark>{m}</mark>{/if}{b}</span>
    {#if it.kind === "dir"}
      <span class="chev"><Icon name="chevron-right" size={12} /></span>
    {:else if it.bytes !== undefined}
      <span class="size">{fmtBytes(it.bytes)}</span>
    {/if}
  {/snippet}
</Palette>

<style>
  .ic { display: inline-flex; color: var(--text-muted); }
  .x-path { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font: 400 var(--fs-sm) / 1 var(--font-mono); }
  mark { background: transparent; color: var(--accent-text); font-weight: 700; }
  .chev { display: inline-flex; color: var(--text-muted); }
  .size { flex: none; color: var(--text-muted); font: 400 var(--fs-2xs) / 1 var(--font-mono); font-variant-numeric: tabular-nums; }
</style>
