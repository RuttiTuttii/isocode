<script lang="ts">
  // recovery without mail: the login and a way to reach the person go to the admin as a ticket. the answer is always the
  // same calm one, whether the login exists or not (the service does not tell, and neither does this screen)
  import { untrack } from "svelte";
  import { CONTACT_MAX, normalizeLogin } from "../../lib/account";
  import { ticketSubmitReset } from "../../lib/accountApi";
  import { FormErrors } from "../../lib/formErrors.svelte";
  import AuthButton from "./AuthButton.svelte";
  import AuthField from "./AuthField.svelte";
  import AuthNote from "./AuthNote.svelte";
  import AuthSeal from "./AuthSeal.svelte";

  interface Props {
    root: () => Promise<string>;
    // the card is showing this page: when it is left after sending, the next visit starts over
    active: boolean;
    onback: () => void;
    demo?: { login: string; contact: string } | null;
  }
  let { root, active, onback, demo = null }: Props = $props();

  let login = $state("");
  let contact = $state("");
  let busy = $state(false);
  let sent = $state(false);
  const errs = new FormErrors();

  const ready = $derived(login.trim() !== "" && contact.trim() !== "");

  async function submit(e?: Event) {
    e?.preventDefault();
    if (!ready || busy) return;
    errs.clear();
    busy = true;
    const result = await ticketSubmitReset(await root(), { login: normalizeLogin(login), contact: contact.trim() });
    busy = false;
    if (result.ok) sent = true;
    else errs.show(result, "ticket");
  }

  $effect(() => {
    if (active || !sent) return;
    untrack(() => {
      sent = false;
      login = "";
      contact = "";
    });
  });

  $effect(() => {
    if (!demo) return;
    untrack(() => {
      login = demo.login;
      contact = demo.contact;
      void submit();
    });
  });
</script>

{#if sent}
  <div class="sent" role="status">
    <AuthSeal />
    <p class="words">Запрос отправлен. Админ свяжется с вами и выдаст временный пароль.</p>
    <p class="small">При первом входе приложение попросит заменить его на свой.</p>
    <button type="button" class="btn back m-press" onclick={onback}>Вернуться ко входу</button>
  </div>
{:else}
  <form class="page" onsubmit={submit} novalidate>
    <AuthField label="Логин" icon="user" bind:value={login} placeholder="Логин, под которым вы входили" autocomplete="username" maxlength={64} error={errs.fields.login} />
    <AuthField label="Как с вами связаться" icon="chat" bind:value={contact} placeholder="Telegram, например @name" maxlength={CONTACT_MAX} error={errs.fields.contact} />
    <AuthNote text={errs.fields.form?.text ?? ""} />
    <AuthButton label="Отправить админу" busyLabel="Отправка..." {ready} {busy} />
    <p class="note">Почты в IsoCode нет: пароль сбрасывает админ и передаёт новый вам лично.</p>
  </form>
{/if}

<style>
  .note { margin: var(--space-4) 0 0; text-align: center; color: var(--text-muted); font-size: var(--fs-xs); text-wrap: balance; }
  .sent { display: grid; justify-items: center; gap: var(--space-3); padding-top: var(--space-4); text-align: center; animation: m-fade var(--dur-base) var(--ease-standard) both; }
  .words { margin: var(--space-2) 0 0; max-width: 20rem; color: var(--text); font-size: var(--fs-md); line-height: 1.4; text-wrap: balance; }
  .small { margin: 0; color: var(--text-muted); font-size: var(--fs-sm); text-wrap: balance; }
  .back { margin-top: var(--space-3); min-width: 12rem; }
</style>
