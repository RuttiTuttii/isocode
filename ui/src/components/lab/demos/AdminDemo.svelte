<script lang="ts">
  // administration with fixtures that react: role, block and reset go through a busy pause, a reset shows the
  // temporary password sheet, ticket replies land in the feed. "Прочее" shows the access denied screen
  import { untrack } from "svelte";
  import type { AdminUser, TicketDetail, TicketKind, TicketRow, TicketSortKey, TicketStatus } from "../../../lib/uiTypes";
  import AdminAccessDenied from "../../admin/AdminAccessDenied.svelte";
  import AdminPanel from "../../admin/AdminPanel.svelte";
  import Frame from "../Frame.svelte";
  import * as F from "../fixtures";
  import { panelFromQuery } from "./panel";

  let { st }: { st: F.DemoState } = $props();
  const s0 = untrack(() => st);

  const failure = s0 === "error" ? { message: "Шлюз ответил 503. Проверь, что он запущен, и обнови страницу", reason: "unreachable" } : null;
  let tab = $state<"users" | "tickets">(panelFromQuery(["users", "tickets"], "users"));
  let users = $state<AdminUser[]>(s0 === "empty" ? [F.USERS[0]!] : s0 === "long" ? F.USERS_1000 : F.USERS);
  let busy = $state<string | null>(null);
  let rowError = $state<{ id: string; message: string } | null>(null);
  let temp = $state<{ login: string; password: string } | null>(null);

  let all = $state<TicketRow[]>(s0 === "empty" ? [] : F.TICKETS);
  let status = $state<TicketStatus | "all">("open");
  let kind = $state<TicketKind | "all">("all");
  let sort = $state<TicketSortKey>("newest");
  let selected = $state<TicketDetail | null>(null);
  let sending = $state(false);
  let counts = $state(s0 === "empty" ? { open: 0, in_progress: 0, closed: 0 } : F.TICKET_COUNTS);

  const tickets = $derived(
    all
      .filter((t) => (status === "all" || t.status === status) && (kind === "all" || t.kind === kind))
      .sort((a, b) => (sort === "oldest" ? a.created_at - b.created_at : sort === "updated" ? b.updated_at - a.updated_at : b.created_at - a.created_at))
  );

  const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
  async function act(id: string, fn: () => void, fail = false) {
    busy = id;
    rowError = null;
    await wait(700);
    busy = null;
    if (fail) rowError = { id, message: "Шлюз отказал: нельзя снять права с последнего админа" };
    else fn();
  }
</script>

<Frame title="Администрирование" note="anna.k: снятие прав падает с ошибкой строки; сброс пароля показывает лист">
  {#snippet children(log)}
    {#if s0 === "other"}
      <AdminAccessDenied onback={() => log("onback")} />
    {:else}
      <AdminPanel
        bind:tab
        {users}
        meId={F.ME}
        usersLoading={s0 === "loading"}
        usersError={failure}
        {busy}
        {rowError}
        onrole={(id, role) => { log("onrole", id, role); act(id, () => (users = users.map((u) => (u.id === id ? { ...u, role } : u))), id === "u2" && role === "user"); }}
        ondisable={(id, d) => { log("ondisable", id, d); act(id, () => (users = users.map((u) => (u.id === id ? { ...u, disabled: d } : u)))); }}
        onreset={(id) => {
          log("onreset", id);
          act(id, () => {
            users = users.map((u) => (u.id === id ? { ...u, must_change: true } : u));
            temp = { login: users.find((u) => u.id === id)?.login ?? id, password: "k7Qm2xPa9vRt4bWz" };
          });
        }}
        {temp}
        ontempclose={() => { log("ontempclose"); temp = null; }}
        {tickets}
        {counts}
        bind:status
        bind:kind
        bind:sort
        {selected}
        ticketsLoading={s0 === "loading"}
        ticketsError={failure}
        hasMore={s0 === "long"}
        {sending}
        now={F.NOW}
        onselect={(id) => { log("onselect", id); selected = F.ticketDetail(id); }}
        onmore={() => log("onmore")}
        onstatus={(id, s) => {
          log("onstatus", id, s);
          const was = all.find((t) => t.id === id)?.status;
          all = all.map((t) => (t.id === id ? { ...t, status: s } : t));
          if (was && was !== s) counts = { ...counts, [was]: counts[was] - 1, [s]: counts[s] + 1 };
          if (selected?.id === id) selected = { ...selected, status: s };
        }}
        oncomment={async (id, body) => {
          log("oncomment", id, body);
          sending = true;
          await wait(500);
          sending = false;
          if (selected?.id === id) selected = { ...selected, comments: [...selected.comments, { id: Date.now(), author: F.ME, is_admin: true, body, created_at: F.NOW }] };
        }}
        onresetfor={(login) => { log("onresetfor", login); temp = { login, password: "Hn4tLp8sQz2wYc6e" }; }}
        onclose={() => { log("onclose"); selected = null; }}
      />
    {/if}
  {/snippet}
</Frame>
