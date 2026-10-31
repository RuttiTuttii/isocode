<script lang="ts">
  // support tickets as a split view. left: status tabs with counting numbers, kind chips, a sort menu, the list and
  // "Показать ещё". right: the ticket slides in with its status switch, meta, text, the comment feed and a reply box
  import type { Failure, TicketDetail, TicketKind, TicketRow, TicketSortKey, TicketStatus, TicketCounts } from "../../lib/uiTypes";
  import Button from "../kit/Button.svelte";
  import Chip from "../kit/Chip.svelte";
  import EmptyState from "../kit/EmptyState.svelte";
  import Icon from "../kit/Icon.svelte";
  import IconButton from "../kit/IconButton.svelte";
  import Notice from "../kit/Notice.svelte";
  import Popover from "../kit/Popover.svelte";
  import Segmented from "../kit/Segmented.svelte";
  import Skeleton from "../kit/Skeleton.svelte";
  import Tabs from "../kit/Tabs.svelte";
  import { fmtAgo, fmtInt } from "../kit/format";
  import { enter, leave } from "../kit/motion";

  interface Props {
    tickets: TicketRow[];
    counts: TicketCounts;
    status?: TicketStatus | "all";
    kind?: TicketKind | "all";
    sort?: TicketSortKey;
    selected: TicketDetail | null;
    loading?: boolean;
    error?: Failure | null;
    hasMore?: boolean;
    sending?: boolean; // a reply is on its way
    now?: number; // unix seconds for relative times, the lab pins it
    onselect: (id: number) => void;
    onmore: () => void;
    onstatus: (id: number, status: TicketStatus) => void;
    oncomment: (id: number, body: string) => boolean | void | Promise<boolean | void>; // false keeps the draft
    onresetfor: (login: string) => void;
    onclose: () => void;
  }
  let {
    tickets,
    counts,
    status = $bindable("open"),
    kind = $bindable("all"),
    sort = $bindable("newest"),
    selected,
    loading = false,
    error = null,
    hasMore = false,
    sending = false,
    now,
    onselect,
    onmore,
    onstatus,
    oncomment,
    onresetfor,
    onclose
  }: Props = $props();

  const KIND: Record<TicketKind, { label: string; tone: "danger" | "info" | "warn" }> = {
    bug: { label: "баг", tone: "danger" },
    question: { label: "вопрос", tone: "info" },
    password_reset: { label: "сброс пароля", tone: "warn" }
  };
  const STATUS_LABEL: Record<TicketStatus, string> = { open: "открыто", in_progress: "в работе", closed: "закрыто" };
  const SORTS: { value: TicketSortKey; label: string }[] = [
    { value: "newest", label: "Сначала новые" },
    { value: "oldest", label: "Сначала старые" },
    { value: "updated", label: "По обновлению" }
  ];
  const MAX = 2000;

  const total = $derived(counts.open + counts.in_progress + counts.closed);
  const ago = (t: number) => fmtAgo(t, now);

  let sortOpen = $state(false);
  let sortBtn: HTMLButtonElement | null = $state(null);

  // reply draft per ticket, so switching tickets never loses text
  let drafts = $state<Record<number, string>>({});
  const draft = $derived(selected ? drafts[selected.id] ?? "" : "");
  async function send() {
    if (!selected) return;
    const body = draft.trim();
    if (!body || body.length > MAX || sending) return;
    const id = selected.id;
    const ok = await oncomment(id, body);
    if (ok !== false) drafts[id] = "";
  }
  function replyKeys(e: KeyboardEvent) {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      send();
    }
  }

  // the login a password reset is about: the ticket's own login, or what the anonymous person wrote
  const resetLogin = $derived(
    selected ? selected.login || (typeof selected.meta.login === "string" ? selected.meta.login : "") || selected.contact : ""
  );
  const meta = $derived(
    selected
      ? Object.entries(selected.meta).filter(([k, v]) => k !== "login" && (typeof v === "string" || typeof v === "number"))
      : []
  );
</script>

<div class="tix">
  <aside class="side">
    <Tabs
      label="Статус обращений"
      bind:value={status}
      tabs={[
        { value: "open", label: "Открытые", badge: counts.open },
        { value: "in_progress", label: "В работе", badge: counts.in_progress },
        { value: "closed", label: "Закрытые", badge: counts.closed },
        { value: "all", label: "Все", badge: total }
      ]}
    />
    <div class="filters">
      <div class="kinds" role="group" aria-label="Тип обращения">
        {#each [["all", "все"], ["bug", "баг"], ["question", "вопрос"], ["password_reset", "сброс пароля"]] as [v, l] (v)}
          <button type="button" class="kchip" aria-pressed={kind === v} onclick={() => (kind = v as TicketKind | "all")}>{l}</button>
        {/each}
      </div>
      <button bind:this={sortBtn} type="button" class="sortbtn" aria-haspopup="dialog" aria-expanded={sortOpen} onclick={() => (sortOpen = !sortOpen)}>
        <Icon name="sort" size={12} />{SORTS.find((s) => s.value === sort)?.label}
      </button>
    </div>

    {#if error}<div class="pad"><Notice tone="danger">{error.message}</Notice></div>{/if}

    <ul class="list" aria-label="Обращения">
      {#if loading && tickets.length === 0}
        {#each [0, 1, 2, 3] as i (i)}
          <li class="sk"><Skeleton width="30%" height="10px" /><Skeleton width="85%" height="12px" /></li>
        {/each}
      {:else}
        {#each tickets as t, i (t.id)}
          <li in:enter={{ y: 8, delay: Math.min(i % 20, 7) }}>
            <button type="button" class="item" class:sel={selected?.id === t.id} aria-current={selected?.id === t.id || undefined} onclick={() => onselect(t.id)}>
              <span class="top">
                <span class="x-num">#{t.id}</span>
                <Chip tone={KIND[t.kind].tone}>{KIND[t.kind].label}</Chip>
                {#if status === "all"}<span class="st st-{t.status}">{STATUS_LABEL[t.status]}</span>{/if}
                <span class="when">{ago(t.updated_at)}</span>
              </span>
              <span class="title">{t.title}</span>
              <span class="who">{t.login || "аноним"}</span>
            </button>
          </li>
        {:else}
          <li class="none">
            <EmptyState compact icon="ticket" title="Обращений нет" text={status === "open" ? "Новые обращения появятся здесь." : "В этом разделе пусто."} />
          </li>
        {/each}
      {/if}
    </ul>
    {#if hasMore}
      <div class="morewrap"><Button variant="ghost" loading={loading && tickets.length > 0} onclick={onmore}>Показать ещё</Button></div>
    {/if}
  </aside>

  <section class="detail" aria-label="Обращение">
    {#key selected?.id}
      <div class="pane" in:enter={{ x: 24, dur: "--dur-slow" }} out:leave={{ x: -8 }}>
        {#if !selected}
          <div class="placeholder"><EmptyState compact icon="ticket" title="Выбери обращение" text="Слева список по статусам и типам." /></div>
        {:else}
          <header class="head">
            <div class="ht">
              <p class="hnum">#{selected.id} · {selected.login || "аноним"}{selected.contact ? ` · ${selected.contact}` : ""}</p>
              <h3 class="htitle">{selected.title}</h3>
            </div>
            <IconButton icon="x" label="Закрыть обращение" tip="bottom" onclick={onclose} />
          </header>
          <div class="body">
            {#if selected.kind === "password_reset"}
              <div class="reset">
                <span class="ri"><Icon name="key" size={18} /></span>
                <div class="rt">
                  <p><b>Анонимный запрос.</b> Проверь личность вне системы, потом сбрось пароль.</p>
                  <Button size="sm" variant="primary" icon="key" disabled={!resetLogin} onclick={() => onresetfor(resetLogin)}>
                    Сбросить пароль для {resetLogin || "…"}
                  </Button>
                </div>
              </div>
            {/if}
            <div class="row">
              <Chip tone={KIND[selected.kind].tone}>{KIND[selected.kind].label}</Chip>
              <span class="sp"></span>
              <Segmented
                label="Статус обращения"
                size="sm"
                value={selected.status}
                options={[{ value: "open", label: "Открыто" }, { value: "in_progress", label: "В работе" }, { value: "closed", label: "Закрыто" }]}
                onchange={(s) => { if (selected) onstatus(selected.id, s); return false; }}
              />
            </div>
            {#if meta.length > 0}
              <dl class="meta">
                {#each meta as [k, v] (k)}<dt>{k}</dt><dd>{String(v)}</dd>{/each}
              </dl>
            {/if}
            <p class="text">{selected.body}</p>
            <p class="stamp">создано {ago(selected.created_at)}{selected.closed_by ? ` · закрыл ${selected.closed_by}` : ""}</p>

            <ol class="feed" aria-label="Комментарии">
              {#each selected.comments as c, i (c.id)}
                <li class="msg" class:admin={c.is_admin} in:enter={{ y: 10, delay: Math.min(i, 7) }}>
                  <span class="bubble">{c.body}</span>
                  <span class="by">{c.is_admin ? "администратор" : c.author === "anonymous" ? "аноним" : c.author} · {ago(c.created_at)}</span>
                </li>
              {/each}
            </ol>
          </div>
          <footer class="reply">
            {#if selected.status === "closed"}
              <p class="closed"><Icon name="lock" size={14} /> Обращение закрыто, ответить нельзя</p>
            {:else}
              <textarea
                rows="3"
                placeholder="Ответ пользователю"
                aria-label="Ответ"
                value={draft}
                disabled={sending}
                oninput={(e) => selected && (drafts[selected.id] = e.currentTarget.value)}
                onkeydown={replyKeys}
              ></textarea>
              <div class="rbar">
                <span class="x-hint">Ctrl+Enter отправить</span>
                <span class="cnt" class:over={draft.length > MAX}>{fmtInt(draft.length)} / {fmtInt(MAX)}</span>
                <Button variant="primary" size="sm" icon="send" loading={sending} disabled={!draft.trim() || draft.length > MAX} onclick={send}>Отправить</Button>
              </div>
            {/if}
          </footer>
        {/if}
      </div>
    {/key}
  </section>
</div>

<Popover open={sortOpen} anchor={sortBtn} placement="bottom-end" width={200} role="menu" label="Сортировка обращений" onclose={() => (sortOpen = false)}>
  <div class="menu">
    {#each SORTS as s (s.value)}
      <button type="button" role="menuitemradio" aria-checked={sort === s.value} class="mi" data-autofocus={sort === s.value || undefined} onclick={() => { sort = s.value; sortOpen = false; }}>
        <span class="mc">{#if sort === s.value}<Icon name="check" size={14} ink />{/if}</span>{s.label}
      </button>
    {/each}
  </div>
</Popover>

<style>
  .tix {
    display: grid;
    grid-template-columns: 400px minmax(0, 1fr);
    height: 600px;
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--surface-raised);
    overflow: hidden;
  }
  .side { display: flex; flex-direction: column; min-height: 0; padding: var(--space-2) 0 0; border-right: 1px solid var(--border); background: var(--surface); }
  .side > :global(.tabs) { padding: 0 var(--space-4); }
  .filters { display: flex; align-items: center; gap: var(--space-2); padding: var(--space-3) var(--space-4) var(--space-2); }
  .kinds { display: flex; gap: 4px; flex-wrap: wrap; flex: 1; }
  .kchip {
    height: 24px;
    padding: 0 9px;
    border: 1px solid var(--border);
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--text-muted);
    font: 500 var(--fs-2xs) / 1 var(--font-sans);
    cursor: pointer;
    transition: background-color var(--dur-fast) var(--ease-standard), color var(--dur-fast) var(--ease-standard), border-color var(--dur-fast) var(--ease-standard);
  }
  .kchip:hover { color: var(--text); border-color: var(--border-strong); }
  .kchip[aria-pressed="true"] { background: var(--text); border-color: var(--text); color: var(--text-inverse); }
  .kchip:focus-visible { box-shadow: var(--ring); }
  .sortbtn { display: inline-flex; align-items: center; gap: 5px; height: 24px; padding: 0 var(--space-2); border: 0; border-radius: var(--radius-pill); background: transparent; color: var(--text-muted); font-size: var(--fs-xs); white-space: nowrap; cursor: pointer; }
  .sortbtn:hover, .sortbtn[aria-expanded="true"] { background: color-mix(in oklab, var(--text) 5%, transparent); color: var(--text); }
  .sortbtn:focus-visible { box-shadow: var(--ring); }
  .pad { padding: 0 var(--space-4) var(--space-2); }
  .list { flex: 1; min-height: 0; overflow: auto; margin: 0; padding: 0 var(--space-2) var(--space-2); list-style: none; }
  .item {
    display: flex;
    flex-direction: column;
    gap: 4px;
    width: 100%;
    padding: var(--space-2) var(--space-3);
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--text);
    text-align: left;
    cursor: pointer;
    transition: background-color var(--dur-fast) var(--ease-standard);
  }
  .item:hover { background: color-mix(in oklab, var(--text) 4%, transparent); }
  .item.sel { background: var(--accent-soft); }
  .item:focus-visible { box-shadow: var(--ring); }
  .top { display: flex; align-items: center; gap: var(--space-2); min-width: 0; }
  .x-num { font: 500 var(--fs-xs) / 1 var(--font-mono); color: var(--text-muted); font-variant-numeric: tabular-nums; }
  .st { font-size: var(--fs-2xs); color: var(--text-muted); }
  .st-open { color: var(--accent-text); }
  .st-in_progress { color: var(--info); }
  .when { margin-left: auto; color: var(--text-muted); font-size: var(--fs-2xs); white-space: nowrap; }
  .title { font: 500 var(--fs-sm) / 1.35 var(--font-sans); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .who { color: var(--text-muted); font: 400 var(--fs-2xs) / 1.3 var(--font-mono); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .sk { display: flex; flex-direction: column; gap: 6px; padding: var(--space-3); }
  .none { list-style: none; }
  .morewrap { display: flex; justify-content: center; padding: var(--space-2); border-top: 1px solid var(--border); }
  .detail { display: grid; min-width: 0; min-height: 0; }
  .pane { grid-area: 1 / 1; display: flex; flex-direction: column; min-width: 0; min-height: 0; }
  .placeholder { margin: auto; }
  .head { display: flex; align-items: flex-start; gap: var(--space-3); padding: var(--space-4) var(--space-3) var(--space-3) var(--space-5); border-bottom: 1px solid var(--border); }
  .ht { flex: 1; min-width: 0; }
  .hnum { margin: 0 0 2px; color: var(--text-muted); font: 400 var(--fs-xs) / 1.4 var(--font-mono); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .htitle { margin: 0; font: 400 var(--fs-lg) / var(--lh-snug) var(--font-display); letter-spacing: var(--tracking-tight); overflow-wrap: anywhere; }
  .body { flex: 1; min-height: 0; overflow: auto; display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-4) var(--space-5); }
  .reset { display: flex; gap: var(--space-3); padding: var(--space-3) var(--space-4); border: 1px solid color-mix(in oklab, var(--warning) 30%, transparent); border-radius: var(--radius-md); background: var(--warning-soft); }
  .ri { color: var(--warning); padding-top: 2px; }
  .rt { display: flex; flex-direction: column; align-items: flex-start; gap: var(--space-2); font-size: var(--fs-sm); line-height: var(--lh-body); }
  .rt p { margin: 0; }
  .row { display: flex; align-items: center; gap: var(--space-2); }
  .sp { flex: 1; }
  .meta { display: grid; grid-template-columns: max-content 1fr; gap: 4px var(--space-4); margin: 0; padding: var(--space-2) var(--space-3); border-radius: var(--radius-sm); background: var(--surface-sunken); font-size: var(--fs-xs); }
  .meta dt { color: var(--text-muted); }
  .meta dd { margin: 0; font-family: var(--font-mono); overflow-wrap: anywhere; }
  .text { margin: 0; font-size: var(--fs-sm); line-height: var(--lh-body); white-space: pre-wrap; overflow-wrap: anywhere; }
  .stamp { margin: 0; color: var(--text-muted); font-size: var(--fs-2xs); }
  .feed { display: flex; flex-direction: column; gap: var(--space-3); margin: var(--space-2) 0 0; padding: var(--space-3) 0 0; border-top: 1px solid var(--border); list-style: none; }
  .msg { display: flex; flex-direction: column; align-items: flex-start; gap: 3px; max-width: 80%; }
  .msg.admin { align-self: flex-end; align-items: flex-end; }
  .bubble { padding: var(--space-2) var(--space-3); border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface-raised); font-size: var(--fs-sm); line-height: var(--lh-body); white-space: pre-wrap; overflow-wrap: anywhere; }
  .admin .bubble { border-color: transparent; background: var(--accent-soft); }
  .by { color: var(--text-muted); font-size: var(--fs-2xs); }
  .reply { padding: var(--space-3) var(--space-5) var(--space-4); border-top: 1px solid var(--border); }
  textarea {
    width: 100%;
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface-raised);
    color: var(--text);
    font: 400 var(--fs-sm) / var(--lh-body) var(--font-sans);
    resize: vertical;
    outline: none;
  }
  textarea:focus { border-color: var(--focus); box-shadow: var(--ring); }
  .rbar { display: flex; align-items: center; gap: var(--space-3); margin-top: var(--space-2); }
  .rbar .x-hint { flex: 1; color: var(--text-muted); font-size: var(--fs-2xs); }
  .cnt { color: var(--text-muted); font: 400 var(--fs-2xs) / 1 var(--font-mono); font-variant-numeric: tabular-nums; }
  .cnt.over { color: var(--danger); }
  .closed { display: flex; align-items: center; gap: var(--space-2); margin: 0; padding: var(--space-3); border-radius: var(--radius-sm); background: var(--surface-sunken); color: var(--text-muted); font-size: var(--fs-sm); }
  .menu { padding: var(--space-1); }
  .mi { display: flex; align-items: center; gap: var(--space-2); width: 100%; height: 30px; padding: 0 var(--space-2); border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--text); font-size: var(--fs-sm); text-align: left; cursor: pointer; }
  .mi:hover, .mi:focus-visible { background: var(--accent-soft); box-shadow: none; }
  .mc { display: inline-flex; width: 14px; color: var(--accent-strong); }
</style>
