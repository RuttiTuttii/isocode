<script lang="ts">
  // the administration screen (#/admin), for accounts with the admin role only: users and support tickets of the gateway.
  // the panels only draw; this component holds their data and talks to the core (lib/chatApi.ts)
  import { onMount } from "svelte";
  import {
    adminComment, adminDisable, adminReset, adminRole, adminStatus, adminTicket, adminTickets, adminUsers,
  } from "../../lib/chatApi";
  import { account } from "../../lib/account.svelte";
  import { projects } from "../../lib/projectStore.svelte";
  import type {
    AdminUser, Failure, TicketCounts, TicketDetail, TicketKind, TicketRow, TicketSortKey, TicketStatus, UserRole,
  } from "../../lib/uiTypes";
  import AdminAccessDenied from "./AdminAccessDenied.svelte";
  import AdminPanel from "./AdminPanel.svelte";

  const root = $derived(projects.current?.path ?? ".");
  const PAGE = 50;
  const fail = (e: { error: string; reason: string }): Failure => ({ message: e.error, reason: e.reason });

  let tab = $state<"users" | "tickets">("users");
  let denied = $state(false);

  // ---- users
  let users = $state<AdminUser[]>([]);
  let usersLoading = $state(true);
  let usersError = $state<Failure | null>(null);
  let busy = $state<string | null>(null);
  let rowError = $state<{ id: string; message: string } | null>(null);
  let temp = $state<{ login: string; password: string } | null>(null);
  const meId = $derived(users.find((u) => u.login === account.login)?.id ?? "");

  async function loadUsers() {
    usersLoading = true;
    const r = await adminUsers(root);
    usersLoading = false;
    if (r.ok) (users = r.users, (usersError = null));
    else if (r.reason === "forbidden") denied = true;
    else usersError = fail(r);
  }
  async function act(id: string, run: () => Promise<{ ok: boolean; error?: string }>) {
    busy = id;
    rowError = null;
    const r = await run();
    busy = null;
    if (r.ok) await loadUsers();
    else rowError = { id, message: r.error ?? "Не получилось" };
  }
  const onrole = (id: string, role: UserRole) => act(id, () => adminRole(root, id, role));
  const ondisable = (id: string, disabled: boolean) => act(id, () => adminDisable(root, id, disabled));
  async function onreset(id: string) {
    const user = users.find((u) => u.id === id);
    if (!user) return;
    busy = id;
    rowError = null;
    const r = await adminReset(root, id);
    busy = null;
    if (r.ok) {
      temp = { login: user.login, password: r.password };
      await loadUsers();
    } else rowError = { id, message: r.error };
  }
  const onresetfor = (login: string) => {
    const user = users.find((u) => u.login === login);
    if (user) void onreset(user.id);
  };

  // ---- tickets
  let tickets = $state<TicketRow[]>([]);
  let counts = $state<TicketCounts>({ open: 0, in_progress: 0, closed: 0 });
  let status = $state<TicketStatus | "all">("open");
  let kind = $state<TicketKind | "all">("all");
  let sort = $state<TicketSortKey>("newest");
  let selected = $state<TicketDetail | null>(null);
  let ticketsLoading = $state(false);
  let ticketsError = $state<Failure | null>(null);
  let hasMore = $state(false);
  let sending = $state(false);

  const ordered = $derived(
    [...tickets].sort((a, b) => (sort === "oldest" ? a.created_at - b.created_at : sort === "updated" ? b.updated_at - a.updated_at : b.created_at - a.created_at)),
  );

  async function loadTickets(more = false) {
    ticketsLoading = true;
    const r = await adminTickets(root, status, kind === "all" ? "" : kind, PAGE, more ? tickets.length : 0);
    ticketsLoading = false;
    if (!r.ok) return void (r.reason === "forbidden" ? (denied = true) : (ticketsError = fail(r)));
    tickets = more ? [...tickets, ...r.tickets] : r.tickets;
    counts = r.counts;
    hasMore = r.tickets.length === PAGE;
    ticketsError = null;
  }
  // a filter changed: the list starts again
  let ready = false;
  $effect(() => {
    void status;
    void kind;
    if (ready) void loadTickets();
  });
  $effect(() => {
    if (tab === "tickets" && !tickets.length && !ticketsLoading && !ticketsError) void loadTickets();
  });

  async function onselect(id: number) {
    const r = await adminTicket(root, id);
    if (r.ok) selected = r.ticket;
    else ticketsError = fail(r);
  }
  async function onstatus(id: number, next: TicketStatus) {
    const r = await adminStatus(root, id, next);
    if (!r.ok) return void (ticketsError = fail(r));
    await Promise.all([loadTickets(), onselect(id)]);
  }
  async function oncomment(id: number, body: string) {
    sending = true;
    const r = await adminComment(root, id, body);
    sending = false;
    if (!r.ok) return false;
    await onselect(id);
    return true;
  }

  onMount(() => {
    ready = true;
    void loadUsers();
  });
</script>

{#if denied || !account.isAdmin}
  <AdminAccessDenied onback={() => (location.hash = "#/")} />
{:else}
  <AdminPanel
    bind:tab bind:status bind:kind bind:sort
    {users} {meId} {usersLoading} {usersError} {busy} {rowError} {onrole} {ondisable} {onreset}
    {temp} ontempclose={() => (temp = null)}
    tickets={ordered} {counts} {selected} {ticketsLoading} {ticketsError} {hasMore} {sending} now={Date.now()}
    {onselect} onmore={() => loadTickets(true)} {onstatus} {oncomment} {onresetfor} onclose={() => (selected = null)}
  />
{/if}
