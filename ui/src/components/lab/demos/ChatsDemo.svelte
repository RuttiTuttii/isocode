<script lang="ts">
  // chat history inside the settings section; opening a chat "loads" its lines after a short pause
  import { untrack } from "svelte";
  import type { ChatHit, ChatSummary } from "../../../lib/uiTypes";
  import ChatsPanel from "../../settings/panels/ChatsPanel.svelte";
  import Frame from "../Frame.svelte";
  import * as F from "../fixtures";

  let { st }: { st: F.DemoState } = $props();
  const s0 = untrack(() => st);

  let chats = $state<ChatSummary[]>(s0 === "empty" ? [] : F.CHATS);
  let hits = $state<ChatHit[]>([]);
  let query = $state("");
  let opened = $state<string | null>(s0 === "long" ? "chat:0c0ffee0" : null);
  let lines = $state<string[] | null>(s0 === "long" ? F.transcript(500) : null);
  const failure = s0 === "error" ? { message: "База чатов недоступна: .harness/harness.db занята другим процессом. Закрой второй экземпляр и повтори", reason: "conflict" } : null;
</script>

<Frame title="История чатов" note="поиск: «деплой» или «хост»; попадание открывает чат на строке" kind="settings">
  {#snippet children(log)}
    <ChatsPanel
      {chats}
      {hits}
      bind:query
      {lines}
      {opened}
      loading={s0 === "loading"}
      error={failure}
      saving={s0 !== "other"}
      onsearch={(q) => { log("onsearch", q); hits = q ? F.HITS.filter((h) => q.split(/\s+/).some((w) => h.snippet.toLowerCase().includes(w.toLowerCase()))) : []; }}
      onopen={(id, from) => {
        log("onopen", id, from);
        opened = id;
        lines = null;
        const n = chats.find((c) => c.id === id)?.messages ?? 9;
        setTimeout(() => (lines = F.transcript(Math.max(n, from ?? 0, 7))), 350);
      }}
      onremove={(id) => { log("onremove", id); chats = chats.filter((c) => c.id !== id); opened = null; lines = null; }}
    />
  {/snippet}
</Frame>
