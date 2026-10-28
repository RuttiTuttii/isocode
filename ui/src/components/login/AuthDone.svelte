<script lang="ts" module>
  export type DoneKind = "login" | "register" | "changed" | "already";
</script>

<script lang="ts">
  // the sheet after a sign-in: the seal draws itself, who is in and with what role, then the way on.
  // "already" is the same sheet for a person who opens #/login while signed in, with the way out
  import { onMount } from "svelte";
  import { roleLabel } from "../../lib/account";
  import AuthSeal from "./AuthSeal.svelte";

  interface Props {
    kind: DoneKind;
    login: string;
    role: string;
    onenter: () => void;
    onlogout: () => void;
  }
  let { kind, login, role, onenter, onlogout }: Props = $props();

  // Enter goes on at once: the way on has the focus
  let enter = $state<HTMLButtonElement>();
  onMount(() => enter?.focus({ preventScroll: true }));

  const title = $derived({ login: "Вы вошли", register: "Аккаунт создан", changed: "Пароль заменён", already: "Вы уже вошли" }[kind]);
  const lead = $derived(kind === "changed" ? "Можно работать." : "Модель теперь работает через ваш аккаунт.");
</script>

<div class="done" role="status">
  <AuthSeal size={80} />
  <h2 class="t-heading">{title}</h2>
  {#if login}<p class="who"><b>{login}</b><span class="pill">{roleLabel(role)}</span></p>{/if}
  <p class="lead">{lead}</p>
  <div class="actions">
    <button bind:this={enter} type="button" class="btn btn-primary btn-lg m-press" onclick={onenter}>Продолжить <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6" /></svg></button>
    {#if kind === "already"}<button type="button" class="btn btn-ghost m-press" onclick={onlogout}>Выйти из аккаунта</button>{/if}
  </div>
</div>

<style>
  .done { height: 100%; display: grid; align-content: center; justify-items: center; gap: var(--space-3); text-align: center; }
  .done :global(.seal) { margin-bottom: var(--space-2); }
  h2 { margin: 0; }
  .who { margin: 0; display: flex; align-items: center; gap: var(--space-2); font-size: var(--fs-md); }
  .lead { margin: 0; color: var(--text-muted); font-size: var(--fs-sm); }
  .actions { margin-top: var(--space-4); display: grid; justify-items: center; gap: var(--space-2); }
</style>
