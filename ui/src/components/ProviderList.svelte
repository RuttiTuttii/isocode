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
        title={provider.alive ? "reachable" : "unreachable"}
      ></span>
      <span class="name">{provider.name}</span>
      <span class="badge" class:alive={provider.alive}>
        {provider.alive ? "alive" : "down"}
      </span>
      <input
        class="key"
        type="password"
        placeholder="api key (env only, never stored)"
        autocomplete="off"
        value={keys[provider.name] ?? ""}
        oninput={(e) => onkey(provider.name, e.currentTarget.value)}
      />
    </li>
  {:else}
    <li class="empty">no providers reported by doctor yet</li>
  {/each}
</ul>

<style>
  .providers {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
  }
  .row {
    display: flex;
    align-items: center;
    gap: 0.6rem;
  }
  .dot {
    width: 0.7rem;
    height: 0.7rem;
    border-radius: 50%;
    background: #c0392b;
    flex: none;
  }
  .dot.alive {
    background: #27ae60;
  }
  .name {
    font-family: monospace;
    min-width: 12rem;
  }
  .badge {
    font-size: 0.75rem;
    padding: 0.1rem 0.5rem;
    border-radius: 999px;
    background: #f3d7d2;
    color: #922b21;
  }
  .badge.alive {
    background: #d5f0de;
    color: #1e8449;
  }
  .key {
    flex: 1;
    padding: 0.35rem 0.5rem;
  }
  .empty {
    color: #777;
  }
</style>
