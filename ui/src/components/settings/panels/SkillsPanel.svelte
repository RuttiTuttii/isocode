<script lang="ts">
  // settings > Скиллы: what all skills cost in every request (a stacked bar per skill), then one row per skill with
  // source, status, the two prices and a switch. a row opens the skill text in a drawer
  import type { Failure, SkillRow } from "../../../lib/uiTypes";
  import Button from "../../kit/Button.svelte";
  import Chip from "../../kit/Chip.svelte";
  import Drawer from "../../kit/Drawer.svelte";
  import EmptyState from "../../kit/EmptyState.svelte";
  import Notice from "../../kit/Notice.svelte";
  import Odometer from "../../kit/Odometer.svelte";
  import Skeleton from "../../kit/Skeleton.svelte";
  import Toggle from "../../kit/Toggle.svelte";
  import { fmtInt, fmtTok, plural } from "../../kit/format";
  import Card from "./Card.svelte";
  import Section from "./Section.svelte";

  interface Props {
    skills: SkillRow[];
    loading?: boolean;
    error?: Failure | null;
    detail: string | null; // the text of the opened skill, null when closed
    checking?: boolean;
    ontoggle: (name: string, enabled: boolean) => void;
    onopen: (name: string) => void;
    onclose: () => void;
    oncheck: () => void;
  }
  let { skills, loading = false, error = null, detail, checking = false, ontoggle, onopen, onclose, oncheck }: Props = $props();

  const COLORS = ["var(--mark-accent)", "var(--mark-info)", "var(--mark-ok)", "var(--mark-warn)", "var(--text-faint)"];
  const STATUS: Record<SkillRow["status"], { text: string; tone: "ok" | "neutral" | "danger" | "info" }> = {
    on: { text: "включён", tone: "ok" },
    off: { text: "выключен", tone: "neutral" },
    invalid: { text: "ошибка", tone: "danger" },
    shadowed: { text: "перекрыт другим", tone: "info" }
  };

  const active = $derived(skills.filter((s) => s.status === "on"));
  const perRequest = $derived(active.reduce((a, s) => a + s.listing_tokens, 0));
  const maxBody = $derived(Math.max(1, ...skills.map((s) => s.body_tokens)));

  // the twelve biggest get their own segment, the tail shares one
  const segs = $derived.by(() => {
    const sorted = [...active].sort((a, b) => b.listing_tokens - a.listing_tokens);
    const head = sorted.slice(0, 12).map((s, i) => ({ key: s.name, label: s.name, tokens: s.listing_tokens, color: COLORS[i % COLORS.length]! }));
    const rest = sorted.slice(12).reduce((a, s) => a + s.listing_tokens, 0);
    if (rest > 0) head.push({ key: "\u0000rest", label: `ещё ${sorted.length - 12}`, tokens: rest, color: "var(--border-strong)" });
    return head;
  });

  // the outcome of "Проверить все" appears once the check is over
  let wasChecking = false;
  let result = $state<string | null>(null);
  $effect(() => {
    if (checking) result = null;
    else if (wasChecking) {
      const bad = skills.filter((s) => s.status === "invalid").length;
      result = bad === 0 ? `Проверено ${fmtInt(skills.length)}, ошибок нет` : `С ошибками: ${bad} из ${fmtInt(skills.length)}`;
    }
    wasChecking = checking;
  });

  let opened = $state<string | null>(null);
  function open(name: string) {
    opened = name;
    onopen(name);
  }
</script>

<Section title="Скиллы" subtitle="Инструкции, которые агент подгружает по задаче">
  {#snippet actions()}
    {#if result}<span class="result m-fade" class:bad={result.startsWith("С ошибками")}>{result}</span>{/if}
    <Button icon="refresh" loading={checking} onclick={oncheck}>Проверить все</Button>
  {/snippet}

  {#if error}<Notice tone="danger" title="Скиллы не загрузились.">{error.message}</Notice>{/if}

  <Card>
    <div class="cost">
      <p class="big">В каждом запросе: <span class="x-mono">~<Odometer value={perRequest} from={0} /> ток.</span></p>
      <p class="sub">{active.length} {plural(active.length, "скилл включён", "скилла включены", "скиллов включены")}, по строке описания на каждый</p>
    </div>
    <div class="bar" role="img" aria-label="Цена описаний по скиллам">
      {#each segs as s, i (s.key)}
        <span class="x-seg" style:flex-grow={s.tokens} style:background={s.color} style:--i={Math.min(i, 7)} title="{s.label}: {fmtTok(s.tokens)}"></span>
      {/each}
      {#if segs.length === 0}<span class="none"></span>{/if}
    </div>
  </Card>

  <Card flush>
    {#if loading}
      {#each [0, 1, 2, 3] as i (i)}
        <div class="sk"><Skeleton width="140px" height="13px" /><Skeleton width="70%" height="10px" /></div>
      {/each}
    {:else if skills.length === 0}
      <EmptyState compact icon="skill" title="Скиллов пока нет" text="Положи папку со SKILL.md в ~/.harness/skills/ или в .harness/skills/ проекта." />
    {:else}
      <ul class="list">
        {#each skills as s, i (s.path)}
          {@const st = STATUS[s.status]}
          <li class="row m-rise" class:off={s.status !== "on"} style:--i={Math.min(i, 7)}>
            <div class="x-main">
              <div class="x-line">
                <button type="button" class="name" onclick={() => open(s.name)}>{s.name}</button>
                <Chip>{s.source === "plugin" ? "плагин" : s.source === "user" ? "пользовательский" : "проектный"}</Chip>
                {#if !s.auto}<Chip tone="warn" dashed>только вручную</Chip>{/if}
              </div>
              <p class="x-desc">{s.description}</p>
              {#if s.status === "invalid" && s.error}<p class="x-err">{s.error}</p>{/if}
            </div>
            <div class="price" title="Строка описания в каждом запросе и полный текст при загрузке">
              <span class="pl">постоянно <b>~{fmtInt(s.listing_tokens)}</b> / при загрузке <b>~{fmtInt(s.body_tokens)}</b> ток.</span>
              <span class="mini"><span class="x-fill" style:transform="scaleX({s.body_tokens / maxBody})"></span></span>
            </div>
            <div class="state">
              <Chip tone={st.tone} icon={s.status === "on" ? "check" : s.status === "invalid" ? "alert" : undefined}>{st.text}</Chip>
              <Toggle
                label="Скилл {s.name}"
                checked={s.status === "on"}
                disabled={s.status === "invalid" || s.status === "shadowed"}
                onchange={(v) => ontoggle(s.name, v)}
              />
            </div>
          </li>
        {/each}
      </ul>
    {/if}
  </Card>
</Section>

<Drawer open={detail !== null} title={opened ?? "Скилл"} subtitle="Текст так, как его получает модель" onclose={() => { opened = null; onclose(); }}>
  <pre class="detail">{detail ?? ""}</pre>
  {#snippet actions()}
    <Button onclick={() => { opened = null; onclose(); }}>Закрыть</Button>
  {/snippet}
</Drawer>

<style>
  .result { color: var(--success); font-size: var(--fs-xs); align-self: center; }
  .result.bad { color: var(--danger); }
  .cost { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-3); flex-wrap: wrap; margin-bottom: var(--space-3); }
  .big { margin: 0; font: 600 var(--fs-sm) / 1.4 var(--font-sans); }
  .x-mono { font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
  .sub { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); }
  .bar { display: flex; gap: 2px; height: 8px; border-radius: var(--radius-pill); background: var(--surface-sunken); overflow: hidden; }
  .x-seg { flex-basis: 0; min-width: 2px; transform-origin: left center; animation: m-draw var(--dur-slower) var(--ease-out) both; animation-delay: calc(var(--i) * var(--stagger)); }
  .none { flex: 1; }
  .list { list-style: none; margin: 0; padding: 0; }
  .row {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 190px auto;
    align-items: center;
    gap: var(--space-4);
    padding: var(--space-3) var(--space-5);
    transition: background-color var(--dur-fast) var(--ease-standard);
  }
  .row + .row { border-top: 1px solid var(--border); }
  .row:hover { background: color-mix(in oklab, var(--text) 4%, transparent); }
  .x-main { min-width: 0; }
  .x-line { display: flex; align-items: center; gap: var(--space-2); min-width: 0; flex-wrap: wrap; }
  .name {
    padding: 0;
    border: 0;
    background: none;
    color: var(--text);
    font: 600 var(--fs-sm) / 1.4 var(--font-mono);
    text-align: left;
    cursor: pointer;
    overflow: hidden;
    text-overflow: ellipsis;
    max-width: 100%;
  }
  .name:hover { color: var(--accent-text); }
  .name:focus-visible { box-shadow: var(--ring); }
  .off .name, .off .x-desc { color: var(--text-muted); }
  .x-desc {
    margin: 4px 0 0;
    color: var(--text-muted);
    font-size: var(--fs-xs);
    line-height: var(--lh-body);
    display: -webkit-box;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
  }
  .x-err { margin: 4px 0 0; color: var(--danger); font: 400 var(--fs-xs) / var(--lh-body) var(--font-mono); overflow-wrap: anywhere; }
  .price { display: flex; flex-direction: column; gap: 5px; min-width: 0; }
  .pl { color: var(--text-muted); font-size: var(--fs-2xs); line-height: 1.4; font-variant-numeric: tabular-nums; }
  .pl b { color: var(--text); font-weight: 500; }
  .mini { height: 3px; border-radius: 2px; background: var(--surface-sunken); overflow: hidden; }
  .x-fill { display: block; height: 100%; background: var(--mark-info); transform-origin: left center; transition: transform var(--dur-slow) var(--ease-out); }
  .state { display: flex; align-items: center; justify-content: flex-end; gap: var(--space-3); min-width: 170px; }
  .sk { display: flex; flex-direction: column; gap: var(--space-2); padding: var(--space-4) var(--space-5); }
  .sk + .sk { border-top: 1px solid var(--border); }
  .detail { margin: 0; font: 400 var(--fs-xs) / 1.65 var(--font-mono); white-space: pre-wrap; overflow-wrap: anywhere; color: var(--text); }
</style>
