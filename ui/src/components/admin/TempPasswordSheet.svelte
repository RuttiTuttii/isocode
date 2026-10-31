<script lang="ts">
  // a temporary password shown once: big mono in groups of four, characters cascade in. closing is allowed at once,
  // but if the password was never copied the sheet asks first
  import Button from "../kit/Button.svelte";
  import CopyButton from "../kit/CopyButton.svelte";
  import Icon from "../kit/Icon.svelte";
  import Sheet from "../kit/Sheet.svelte";
  import { fold } from "../kit/motion";

  interface Props {
    open: boolean;
    login: string;
    password: string;
    onclose: () => void;
  }
  let { open, login, password, onclose }: Props = $props();

  let copied = $state(false);
  let asking = $state(false);
  // a new password resets the copy state
  $effect(() => {
    void password;
    copied = false;
    asking = false;
  });

  const groups = $derived(password.match(/.{1,4}/g) ?? []);

  function close() {
    if (!copied && !asking) asking = true;
    else onclose();
  }
</script>

<Sheet {open} title="Временный пароль для {login}" width={520} onclose={close}>
  <div class="pw" aria-label="Временный пароль: {password.split('').join(' ')}">
    {#each groups as g, gi (gi)}
      <span class="grp" aria-hidden="true">
        {#each g.split("") as ch, ci (ci)}
          <span class="ch" style:--i={gi * 4 + ci}>{ch}</span>
        {/each}
      </span>
    {/each}
  </div>
  <div class="copy"><CopyButton text={password} size="md" oncopy={() => { copied = true; asking = false; }} /></div>
  <div class="x-warn">
    <Icon name="warn" size={16} />
    <p>Показан один раз и нигде не сохраняется. Передай его человеку сам, не через систему. Пользователь сменит его при входе.</p>
  </div>
  {#if asking}
    <div class="k-fold" transition:fold>
      <div><div class="ask"><p><b>Пароль ещё не скопирован.</b> После закрытия его не будет видно, сбрасывать придётся заново.</p></div></div>
    </div>
  {/if}
  {#snippet actions()}
    {#if asking}
      <Button variant="ghost" onclick={() => (asking = false)}>Вернуться</Button>
      <Button variant="danger" onclick={onclose}>Закрыть без копирования</Button>
    {:else}
      <Button variant="primary" onclick={close}>Закрыть</Button>
    {/if}
  {/snippet}
</Sheet>

<style>
  .pw {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: var(--space-3);
    padding: var(--space-5) var(--space-4);
    border-radius: var(--radius-md);
    background: var(--surface-sunken);
    font: 500 var(--fs-2xl) / 1 var(--font-mono);
    letter-spacing: 0.04em;
    -webkit-user-select: all;
    user-select: all;
  }
  .grp { display: inline-flex; }
  /* the cascade is capped at the token stagger, a 24 character password lands in about a second */
  .ch { display: inline-block; animation: m-rise var(--dur-slow) var(--ease-out) both; animation-delay: calc(var(--i) * var(--stagger) * 0.6 + var(--dur-base)); }
  .copy { display: flex; justify-content: center; }
  .x-warn {
    display: flex;
    gap: var(--space-3);
    padding: var(--space-3) var(--space-4);
    border-radius: var(--radius-md);
    background: var(--warning-soft);
    color: var(--text);
    font-size: var(--fs-sm);
    line-height: var(--lh-body);
  }
  .x-warn :global(svg) { color: var(--warning); margin-top: 2px; }
  .x-warn p { margin: 0; }
  .ask { padding: var(--space-3) var(--space-4); border: 1px solid color-mix(in oklab, var(--danger) 30%, transparent); border-radius: var(--radius-md); background: var(--danger-soft); font-size: var(--fs-sm); line-height: var(--lh-body); animation: k-shake calc(var(--dur-base) + var(--dur-instant) / 2) var(--ease-standard) 1; }
  .ask p { margin: 0; }
</style>
