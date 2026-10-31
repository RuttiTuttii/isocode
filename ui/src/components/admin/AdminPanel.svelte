<script lang="ts">
  // Администрирование: two tabs that slide, users and tickets, plus the one-time temporary password sheet.
  // props of both halves pass through; names that both have get a users/tickets prefix
  import type {
    AdminUser,
    Failure,
    TicketCounts,
    TicketDetail,
    TicketKind,
    TicketRow,
    TicketSortKey,
    TicketStatus,
    UserRole
  } from "../../lib/uiTypes";
  import Tabs from "../kit/Tabs.svelte";
  import AdminTickets from "./AdminTickets.svelte";
  import AdminUsers from "./AdminUsers.svelte";
  import TempPasswordSheet from "./TempPasswordSheet.svelte";

  interface Props {
    tab?: "users" | "tickets";
    // users
    users: AdminUser[];
    meId: string;
    usersLoading?: boolean;
    usersError?: Failure | null;
    busy?: string | null;
    rowError?: { id: string; message: string } | null;
    onrole: (id: string, role: UserRole) => void;
    ondisable: (id: string, disabled: boolean) => void;
    onreset: (id: string) => void;
    // the password the core returned after a reset, shown once
    temp?: { login: string; password: string } | null;
    ontempclose?: () => void;
    // tickets
    tickets: TicketRow[];
    counts: TicketCounts;
    status?: TicketStatus | "all";
    kind?: TicketKind | "all";
    sort?: TicketSortKey;
    selected: TicketDetail | null;
    ticketsLoading?: boolean;
    ticketsError?: Failure | null;
    hasMore?: boolean;
    sending?: boolean;
    now?: number;
    onselect: (id: number) => void;
    onmore: () => void;
    onstatus: (id: number, status: TicketStatus) => void;
    oncomment: (id: number, body: string) => boolean | void | Promise<boolean | void>;
    onresetfor: (login: string) => void;
    onclose: () => void;
  }
  let {
    tab = $bindable("users"),
    users,
    meId,
    usersLoading = false,
    usersError = null,
    busy = null,
    rowError = null,
    onrole,
    ondisable,
    onreset,
    temp = null,
    ontempclose,
    tickets,
    counts,
    status = $bindable("open"),
    kind = $bindable("all"),
    sort = $bindable("newest"),
    selected,
    ticketsLoading = false,
    ticketsError = null,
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

  // keep the last password while the sheet plays its exit
  let shown = $state<{ login: string; password: string }>({ login: "", password: "" });
  $effect(() => {
    if (temp) shown = temp;
  });
</script>

<section class="admin">
  <header class="head">
    <h2 class="title">Администрирование</h2>
    <p class="sub">Пользователи шлюза и их обращения</p>
  </header>
  <Tabs
    label="Разделы администрирования"
    id="admin"
    bind:value={tab}
    tabs={[
      { value: "users", label: "Пользователи" },
      { value: "tickets", label: "Обращения", badge: counts.open }
    ]}
  >
    {#snippet panel(v)}
      <div class="pane">
        {#if v === "users"}
          <AdminUsers {users} {meId} loading={usersLoading} error={usersError} {busy} {rowError} {onrole} {ondisable} {onreset} />
        {:else}
          <AdminTickets
            {tickets}
            {counts}
            bind:status
            bind:kind
            bind:sort
            {selected}
            loading={ticketsLoading}
            error={ticketsError}
            {hasMore}
            {sending}
            {now}
            {onselect}
            {onmore}
            {onstatus}
            {oncomment}
            {onresetfor}
            {onclose}
          />
        {/if}
      </div>
    {/snippet}
  </Tabs>
</section>

<TempPasswordSheet open={temp !== null} login={shown.login} password={shown.password} onclose={() => ontempclose?.()} />

<style>
  .admin { display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; }
  .title { margin: 0; font: 400 var(--fs-xl) / var(--lh-snug) var(--font-display); letter-spacing: var(--tracking-tight); }
  .sub { margin: var(--space-1) 0 0; color: var(--text-muted); font-size: var(--fs-sm); }
  .pane { padding-top: var(--space-4); }
</style>
