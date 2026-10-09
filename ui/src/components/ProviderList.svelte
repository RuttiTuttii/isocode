<script lang="ts">
  // provider rows with alive dots, kept separate so the wizard stays readable
  import type { ProviderStatus } from "../lib/types";

  interface Props {
    providers: ProviderStatus[];
    keys: Record<string, string>;
    onkey: (name: string, value: string) => void;
  }

  let { providers, keys, onkey }: Props = $props();
</script>

<ul class="providers">
  {#each providers as provider (provider.name)}
    <li class="row">
      <span
        class="dot"
        class:alive={provider.alive}
        title={provider.alive ? "доступен" : "недоступен"}
      ></span>
      <span class="name">{provider.name}</span>
      <span class="badge" class:alive={provider.alive}>
        {provider.alive ? "доступен" : "недоступен"}
      </span>
      <input
        class="key"
        type="password"
        placeholder="ключ из переменной окружения"
        autocomplete="off"
        value={keys[provider.name] ?? ""}
        oninput={(e) => onkey(provider.name, e.currentTarget.value)}
      />
    </li>
  {:else}
    <li class="empty">провайдеры ещё не проверены</li>
  {/each}
</ul>

<style>
  .providers { list-style:none; margin:0; padding:0; display:flex; flex-direction:column; gap:7px; }.row { display:flex; align-items:center; gap:9px; padding:9px 0; border-bottom:1px solid #e6ded7; }.dot { width:7px; height:7px; border-radius:50%; background:#b8aea6; flex:none; }.dot.alive { background:#302b27; }.name { color:#403a35; font:12px ui-monospace,monospace; min-width:12rem; }.badge { color:#9b9088; font-size:9px; text-transform:uppercase; letter-spacing:.06em; }.badge.alive { color:#665c54; }.key { flex:1; padding:8px 9px; color:#302b27; background:#f1ece5; border:1px solid #d4cbc3; border-radius:2px; font-size:11px; }.empty { color:#9a9088; font-size:11px; }
</style>
