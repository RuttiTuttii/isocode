<script lang="ts">
  // "/" palette above the composer card: skills, commands and built-ins filtered by the query, the match marked,
  // a skill shows what loading it costs. focus stays in the textarea: forward its keydown to key(e)
  import type { SlashItem } from "../../../lib/uiTypes";
  import Icon from "../../kit/Icon.svelte";
  import { fmtTok } from "../../kit/format";
  import type { IconName } from "../../kit/icons";
  import Palette from "./Palette.svelte";
  import { splitMatch, type Row } from "./palette";

  interface Props {
    items: SlashItem[];
    query: string; // what follows the slash
    open: boolean;
    anchor: HTMLElement | null | undefined; // the composer card
    id?: string;
    onpick: (item: SlashItem) => void;
    onclose: () => void;
  }
  let { items, query, open, anchor, id = "slash-palette", onpick, onclose }: Props = $props();

  const GROUPS: { kind: SlashItem["kind"]; label: string; icon: IconName }[] = [
    { kind: "skill", label: "Скиллы", icon: "skill" },
    { kind: "command", label: "Команды", icon: "terminal" },
    { kind: "builtin", label: "Встроенные", icon: "spark" }
  ];
  const ICON: Record<SlashItem["kind"], IconName> = { skill: "skill", command: "terminal", builtin: "spark" };

  // the name a person types: /skill:name for skills, /name otherwise
  const typed = (it: SlashItem) => (it.kind === "skill" ? `skill:${it.name}` : it.name);

  const rows = $derived.by(() => {
    const q = query.trim().toLowerCase();
    const out: Row<SlashItem>[] = [];
    for (const g of GROUPS) {
      for (const it of items) {
        if (it.kind !== g.kind) continue;
        if (q && !typed(it).toLowerCase().includes(q) && !it.description.toLowerCase().includes(q)) continue;
        out.push({ id: `${it.kind}:${it.name}`, group: g.label, item: it, disabled: it.disabled });
      }
    }
    return out;
  });

  let pal: Palette<SlashItem> | undefined = $state();
  export function key(e: KeyboardEvent): boolean {
    return pal?.key(e) ?? false;
  }
  export function activeId(): string | undefined {
    return pal?.activeId();
  }
</script>

<Palette bind:this={pal} {open} {anchor} {rows} {id} label="Команды и скиллы" empty="Ничего не найдено" {onpick} {onclose}>
  {#snippet row(it: SlashItem)}
    {@const [a, m, b] = splitMatch(`/${typed(it)}`, query)}
    <span class="ic"><Icon name={ICON[it.kind]} size={14} /></span>
    <span class="name">{a}{#if m}<mark>{m}</mark>{/if}{b}</span>
    <span class="x-desc">{it.description}</span>
    {#if it.kind === "skill" && it.tokens !== undefined}<span class="tok">{fmtTok(it.tokens)}</span>{/if}
  {/snippet}
</Palette>

<style>
  .ic { display: inline-flex; color: var(--text-muted); }
  .name { flex: none; max-width: 45%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font: 500 var(--fs-sm) / 1 var(--font-mono); }
  mark { background: transparent; color: var(--accent-text); font-weight: 700; }
  .x-desc { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-muted); font-size: var(--fs-xs); }
  .tok { flex: none; color: var(--text-muted); font: 400 var(--fs-2xs) / 1 var(--font-mono); font-variant-numeric: tabular-nums; }
</style>
