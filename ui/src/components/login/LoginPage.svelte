<script lang="ts">
  // the login page: login and password, the main button, the way to recovery, and the guest as a quiet second way in.
  // the password lives in this component for the length of one call and is cleared when the call ends
  import { untrack } from "svelte";
  import { normalizeLogin, type AccountOk } from "../../lib/account";
  import { accountLogin } from "../../lib/accountApi";
  import { FormErrors } from "../../lib/formErrors.svelte";
  import AuthButton from "./AuthButton.svelte";
  import AuthField from "./AuthField.svelte";
  import AuthNote from "./AuthNote.svelte";

  interface Props {
    root: () => Promise<string>;
    // `typed` is the password only when the service says it is temporary (the change step needs it as the old one)
    onsuccess: (ok: AccountOk, typed: string) => void;
    onforgot: () => void;
    onguest: () => void;
    // browser preview: fill the demo values and press the button
    demo?: { login: string; password: string } | null;
  }
  let { root, onsuccess, onforgot, onguest, demo = null }: Props = $props();

  let login = $state("");
  let password = $state("");
  let busy = $state(false);
  const errs = new FormErrors();

  // a running lock keeps the button off: another try only extends it
  const ready = $derived(login.trim() !== "" && password !== "" && errs.left === 0);

  async function submit(e?: Event) {
    e?.preventDefault();
    if (!ready || busy) return;
    errs.clear();
    busy = true;
    const typed = password;
    const result = await accountLogin(await root(), normalizeLogin(login), typed);
    busy = false;
    password = "";
    if (result.ok) {
      login = "";
      onsuccess(result, result.mustChange ? typed : "");
    } else errs.show(result, "login");
  }

  $effect(() => {
    if (!demo) return;
    untrack(() => {
      login = demo.login;
      password = demo.password;
      void submit();
    });
  });
</script>

<form class="page" onsubmit={submit} novalidate>
  <AuthField label="Логин" icon="user" bind:value={login} placeholder="Ваш логин" autocomplete="username" maxlength={64} error={errs.fields.login} invalid={errs.all} />
  <AuthField label="Пароль" icon="lock" type="password" bind:value={password} placeholder="Пароль" autocomplete="current-password" maxlength={256} error={errs.fields.password} invalid={errs.all} />
  <AuthNote text={errs.fields.form?.text ?? ""} />
  <AuthButton label="Войти" busyLabel="Вход..." {ready} {busy} />
  <div class="links"><button type="button" class="quiet" onclick={onforgot}>Забыли пароль?</button></div>
  <div class="or" role="separator"><span>или</span></div>
  <button type="button" class="btn guest m-press" onclick={onguest}>
    <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 4 9 20" /></svg>Продолжить гостем
  </button>
</form>

<style>
  .links { display: flex; justify-content: center; margin-top: var(--space-4); }
  .quiet { padding: var(--space-1) var(--space-2); border: 0; background: none; border-radius: var(--radius-sm); color: var(--text-muted); font-size: var(--fs-sm); cursor: pointer; transition: color var(--dur-fast) var(--ease-standard); }
  .quiet:hover { color: var(--text); }
  .or { display: flex; align-items: center; gap: var(--space-3); margin: var(--space-4) 0 var(--space-3); color: var(--text-faint); font: 500 var(--fs-2xs) / 1 var(--font-sans); letter-spacing: var(--tracking-label); text-transform: uppercase; }
  .or::before, .or::after { content: ""; height: 1px; flex: 1; background: var(--border); }
  .guest { width: 100%; height: calc(var(--control-h) + var(--space-1)); border-radius: var(--radius-md); color: var(--text); }
  .guest .ico { color: var(--accent-text); }
</style>
