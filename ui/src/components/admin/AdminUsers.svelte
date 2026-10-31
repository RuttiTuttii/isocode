<script lang="ts">
  // the users table: 40px rows with the initial, login, role switch, flags, creation date and a "⋯" menu.
  // search and sort by login or date. your own row can't be blocked or demoted. every risky action asks first,
  // a busy row spins and locks, a failed row shakes once. long lists grow by "Показать ещё" (100 at a time)
  import type { AdminUser, Failure, UserRole } from "../../lib/uiTypes";
  import Button from "../kit/Button.svelte";
  import Chip from "../kit/Chip.svelte";
  import EmptyState from "../kit/EmptyState.svelte";
  import Icon from "../kit/Icon.svelte";
  import IconButton from "../kit/IconButton.svelte";
  import Notice from "../kit/Notice.svelte";
  import Popover from "../kit/Popover.svelte";
  import Segmented from "../kit/Segmented.svelte";
  import Skeleton from "../kit/Skeleton.svelte";
  import Spinner from "../kit/Spinner.svelte";
  import { fmtDate, fmtInt } from "../kit/format";
  import { replay } from "../kit/motion";

  interface Props {
    users: AdminUser[];
    meId: string;
    loading?: boolean;
    error?: Failure | null;
    busy?: string | null; // id of the row being changed
    rowError?: { id: string; message: string } | null; // the last action on this row failed
    onrole: (id: string, role: UserRole) => void;
    ondisable: (id: string, disabled: boolean) => void;
    onreset: (id: string) => void;
  }
  let { users, meId, loading = false, error = null, busy = null, rowError = null, onrole, ondisable, onreset }: Props = $props();

  const PAGE = 100;
  let query = $state("");
  let sortKey = $state<"login" | "created">("login");
  let sortDir = $state<"asc" | "desc">("asc");
  let limit = $state(PAGE);

  const filtered = $derived.by(() => {
    const q = query.trim().toLowerCase();
    const list = q ? users.filter((u) => u.login.toLowerCase().includes(q)) : [...users];
    list.sort((a, b) => {
      const d = sortKey === "login" ? a.login.localeCompare(b.login) : a.created_at - b.created_at;
      return sortDir === "asc" ? d : -d;
    });
    return list;
  });
  const shown = $derived(filtered.slice(0, limit));

  function sortBy(k: "login" | "created") {
    if (sortKey === k) sortDir = sortDir === "asc" ? "desc" : "asc";
    else {
      sortKey = k;
      sortDir = k === "created" ? "desc" : "asc";
    }
  }

  // one open popover at a time: the row menu, then its confirmation in place
  type Pending = { id: string; kind: "menu" | "role" | "block" | "unblock" | "reset"; role?: UserRole; anchor: HTMLElement };
  let pending = $state<Pending | null>(null);
  const user = $derived(pending ? users.find((u) => u.id === pending!.id) : undefined);

  const rows: Record<string, HTMLElement | undefined> = {};
  $effect(() => {
    if (rowError) replay(rows[rowError.id], "k-shake");
  });

  function confirmText(p: Pending, u: AdminUser): { text: string; action: string } {
    if (p.kind === "role") return p.role === "admin"
      ? { text: `${u.login} получит доступ к пользователям и обращениям.`, action: "Сделать админом" }
      : { text: `${u.login} потеряет доступ к администрированию.`, action: "Снять права" };
    if (p.kind === "block") return { text: `${u.login} не сможет войти, пока его не разблокируют.`, action: "Заблокировать" };
    if (p.kind === "unblock") return { text: `${u.login} снова сможет войти.`, action: "Разблокировать" };
    return { text: `Текущий пароль ${u.login} перестанет работать. Покажем временный один раз.`, action: "Сбросить пароль" };
  }
  function run(p: Pending) {
    if (p.kind === "role" && p.role) onrole(p.id, p.role);
    else if (p.kind === "block") ondisable(p.id, true);
    else if (p.kind === "unblock") ondisable(p.id, false);
    else if (p.kind === "reset") onreset(p.id);
    pending = null;
  }
</script>

<div class="users">
  <div class="tools">
    <label class="search">
      <Icon name="search" size={14} />
      <input type="search" placeholder="Поиск по логину" aria-label="Поиск по логину" bind:value={query} oninput={() => (limit = PAGE)} />
    </label>
    <span class="count">{fmtInt(filtered.length)} из {fmtInt(users.length)}</span>
  </div>

  {#if error}<Notice tone="danger" title="Пользователи не загрузились.">{error.message}</Notice>{/if}

  <div class="table" role="table" aria-label="Пользователи">
    <div class="thead" role="row">
      <button type="button" class="th sortable" role="columnheader" aria-sort={sortKey === "login" ? (sortDir === "asc" ? "ascending" : "descending") : "none"} onclick={() => sortBy("login")}>
        Логин <span class="arr" class:x-on={sortKey === "login"} class:down={sortKey === "login" && sortDir === "desc"}><Icon name="arrow-up" size={12} /></span>
      </button>
      <span class="th" role="columnheader">Роль</span>
      <span class="th" role="columnheader">Состояние</span>
      <button type="button" class="th sortable" role="columnheader" aria-sort={sortKey === "created" ? (sortDir === "asc" ? "ascending" : "descending") : "none"} onclick={() => sortBy("created")}>
        Создан <span class="arr" class:x-on={sortKey === "created"} class:down={sortKey === "created" && sortDir === "desc"}><Icon name="arrow-up" size={12} /></span>
      </button>
      <span class="th" role="columnheader"><span class="k-sr">Действия</span></span>
    </div>

    {#if loading}
      {#each [0, 1, 2, 3, 4] as i (i)}
        <div class="tr" role="row"><Skeleton width="28px" height="28px" radius="sm" /><Skeleton width="40%" height="12px" /></div>
      {/each}
    {:else if shown.length === 0}
      <EmptyState compact icon="users" title={query ? "Никого с таким логином" : "Пользователей нет"} text={query ? "Проверь написание или очисти поиск." : undefined} />
    {:else}
      {#each shown as u, i (u.id)}
        {@const me = u.id === meId}
        {@const isBusy = busy === u.id}
        {@const bad = rowError?.id === u.id}
        <div bind:this={rows[u.id]} class="tr" class:me class:isBusy class:bad class:blocked={u.disabled} role="row" style:--i={Math.min(i, 7)}>
          <span class="td who" role="cell">
            <span class="ava" aria-hidden="true">{u.login.slice(0, 1).toUpperCase()}</span>
            <span class="login" title={u.login}>{u.login}</span>
            {#if me}<Chip tone="accent">это ты</Chip>{/if}
          </span>
          <span class="td" role="cell" title={me ? "Это ты: свою роль понизить нельзя" : undefined}>
            <Segmented
              label="Роль {u.login}"
              size="sm"
              value={u.role}
              disabled={me || isBusy}
              options={[{ value: "user", label: "user" }, { value: "admin", label: "admin" }]}
              onchange={(r) => { const a = rows[u.id]?.querySelector<HTMLElement>("[role=radiogroup]"); if (a) pending = { id: u.id, kind: "role", role: r, anchor: a }; return false; }}
            />
          </span>
          <span class="td flags" role="cell">
            {#if u.disabled}<Chip tone="danger" icon="lock">Заблокирован</Chip>{/if}
            {#if u.must_change}<Chip tone="warn" icon="key">Сменить пароль</Chip>{/if}
            {#if bad}<Chip tone="danger" icon="alert" title={rowError?.message}>{rowError?.message}</Chip>{/if}
          </span>
          <span class="td date" role="cell">{fmtDate(u.created_at)}</span>
          <span class="td act" role="cell">
            {#if isBusy}
              <span class="x-spin"><Spinner size={14} label="Применяется" /></span>
            {:else}
              <IconButton
                icon="more"
                label={me ? "Это ты" : `Действия с ${u.login}`}
                tip={me ? "top" : "none"}
                disabled={me}
                aria-haspopup="menu"
                onclick={(e) => (pending = { id: u.id, kind: "menu", anchor: e.currentTarget as HTMLElement })}
              />
            {/if}
          </span>
        </div>
      {/each}
      {#if filtered.length > shown.length}
        <div class="more">
          <Button variant="ghost" onclick={() => (limit += PAGE)}>Показать ещё {fmtInt(Math.min(PAGE, filtered.length - shown.length))}</Button>
        </div>
      {/if}
    {/if}
  </div>
</div>

<Popover open={pending !== null} anchor={pending?.anchor} placement="bottom-end" width={pending?.kind === "menu" ? 220 : 280} role={pending?.kind === "menu" ? "menu" : "dialog"} label="Действия" onclose={() => (pending = null)}>
  {#if pending && user}
    {#key pending.kind}
      <div class="pop m-fade">
        {#if pending.kind === "menu"}
          <button type="button" role="menuitem" class="mi" data-autofocus onclick={() => pending && (pending = { ...pending, kind: user!.disabled ? "unblock" : "block" })}>
            <Icon name="lock" size={14} />{user.disabled ? "Разблокировать" : "Заблокировать"}
          </button>
          <button type="button" role="menuitem" class="mi" onclick={() => pending && (pending = { ...pending, kind: "reset" })}>
            <Icon name="key" size={14} />Сбросить пароль
          </button>
        {:else}
          {@const c = confirmText(pending, user)}
          <p class="ct">{c.text}</p>
          <div class="acts">
            <Button size="sm" variant="ghost" onclick={() => (pending = null)}>Отмена</Button>
            <Button size="sm" variant={pending.kind === "unblock" || (pending.kind === "role" && pending.role === "admin") ? "primary" : "danger"} data-autofocus onclick={() => pending && run(pending)}>{c.action}</Button>
          </div>
        {/if}
      </div>
    {/key}
  {/if}
</Popover>

<style>
  .users { display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; }
  .tools { display: flex; align-items: center; gap: var(--space-3); }
  .search {
    flex: 1;
    display: flex;
    align-items: center;
    gap: var(--space-2);
    height: 32px;
    padding: 0 var(--space-3);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    background: var(--surface-sunken);
    color: var(--text-muted);
  }
  .search:focus-within { border-color: var(--focus); box-shadow: var(--ring); }
  .search input { flex: 1; min-width: 0; border: 0; outline: none; background: transparent; color: var(--text); font-size: var(--fs-sm); }
  .search input:focus-visible { box-shadow: none; }
  .count { color: var(--text-muted); font-size: var(--fs-xs); font-variant-numeric: tabular-nums; }
  .table { border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface-raised); overflow: hidden; }
  .thead, .tr {
    display: grid;
    grid-template-columns: minmax(0, 1.6fr) 132px minmax(0, 1.2fr) 110px 44px;
    align-items: center;
    gap: var(--space-3);
    padding: 0 var(--space-3) 0 var(--space-4);
  }
  .thead { height: 32px; border-bottom: 1px solid var(--border); background: var(--surface); }
  .th { display: inline-flex; align-items: center; gap: 4px; padding: 0; border: 0; background: none; color: var(--text-muted); font: 500 var(--fs-2xs) / 1 var(--font-sans); letter-spacing: var(--tracking-label); text-transform: uppercase; text-align: left; }
  .sortable { cursor: pointer; height: 24px; }
  .sortable:hover { color: var(--text); }
  .sortable:focus-visible { box-shadow: var(--ring); }
  .arr { display: inline-flex; opacity: 0; transition: opacity var(--dur-fast) var(--ease-standard), transform var(--dur-slow) var(--ease-spring); }
  .arr.x-on, .sortable:hover .arr { opacity: 1; }
  .arr.down { transform: rotate(180deg); }
  .tr { height: 40px; border-top: 1px solid var(--border); transition: background-color var(--dur-base) var(--ease-standard), opacity var(--dur-base) var(--ease-standard); }
  .thead + .tr { border-top: 0; }
  .tr:hover { background: color-mix(in oklab, var(--text) 3%, transparent); }
  .tr.isBusy { opacity: 0.6; pointer-events: none; }
  .tr.bad { background: var(--danger-soft); }
  .td { display: flex; align-items: center; gap: var(--space-2); min-width: 0; }
  .who { gap: var(--space-3); }
  .ava {
    flex: none;
    display: grid;
    place-items: center;
    width: 26px;
    height: 26px;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--accent-text);
    font: 400 var(--fs-sm) / 1 var(--font-display);
  }
  .login { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font: 500 var(--fs-sm) / 1 var(--font-mono); }
  .blocked .login { color: var(--text-muted); text-decoration: line-through; text-decoration-color: color-mix(in oklab, var(--text-muted) 60%, transparent); }
  .flags { overflow: hidden; }
  .date { color: var(--text-muted); font-size: var(--fs-xs); font-variant-numeric: tabular-nums; white-space: nowrap; }
  .act { justify-content: flex-end; }
  .x-spin { display: grid; place-items: center; width: 28px; height: 28px; color: var(--text-muted); }
  .more { display: flex; justify-content: center; padding: var(--space-2); border-top: 1px solid var(--border); }
  .pop { padding: var(--space-1); }
  .mi {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    width: 100%;
    height: 32px;
    padding: 0 var(--space-2);
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--text);
    font-size: var(--fs-sm);
    text-align: left;
    cursor: pointer;
  }
  .mi:hover, .mi:focus-visible { background: var(--accent-soft); box-shadow: none; }
  .ct { margin: var(--space-2) var(--space-2) var(--space-3); font-size: var(--fs-sm); line-height: var(--lh-body); }
  .acts { display: flex; justify-content: flex-end; gap: var(--space-2); padding: 0 var(--space-2) var(--space-2); }
</style>
