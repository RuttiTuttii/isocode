<script lang="ts">
  // settings > Чаты: the section shell around ChatHistory, same props and callbacks passed straight through
  import type { ChatHit, ChatSummary, Failure } from "../../../lib/uiTypes";
  import ChatHistory from "../../chats/ChatHistory.svelte";
  import Notice from "../../kit/Notice.svelte";
  import Section from "./Section.svelte";

  interface Props {
    chats: ChatSummary[];
    hits: ChatHit[];
    query?: string;
    lines: string[] | null;
    opened: string | null;
    loading?: boolean;
    error?: Failure | null;
    saving?: boolean; // false: chats are not saved now (ContextSettings.saveChats)
    onsearch: (q: string) => void;
    onopen: (id: string, from?: number) => void;
    onremove: (id: string) => void;
  }
  let { query = $bindable(""), saving = true, ...rest }: Props = $props();
</script>

<Section title="Чаты" subtitle="Прошлые чаты этого проекта. Агент ищет в них сам, когда нужен старый факт">
  {#if !saving}
    <Notice tone="warn">Сохранение чатов выключено. Новые чаты сюда не попадут, включи его в разделе «Контекст»</Notice>
  {/if}
  <ChatHistory bind:query {...rest} />
</Section>
