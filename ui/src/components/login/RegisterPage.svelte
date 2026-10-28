<script lang="ts">
  // the register page: login, password, repeat. the rules show live under each field (a mark and words, never color alone)
  // and the strength bar is a local guess. a broken rule found on the button shakes its field; the service has the last word
  import { untrack } from "svelte";
  import {
    LOGIN_MAX, LOGIN_MIN, LOGIN_PROBLEMS, MISMATCH, PASSWORD_MAX, PASSWORD_MIN, PASSWORD_PROBLEMS,
    loginProblem, loginRule, matchRule, normalizeLogin, passwordProblem, passwordRule, passwordStrength, type AccountOk, type RuleState,
  } from "../../lib/account";
  import { accountRegister } from "../../lib/accountApi";
  import { FormErrors } from "../../lib/formErrors.svelte";
  import AuthButton from "./AuthButton.svelte";
  import AuthField from "./AuthField.svelte";
  import AuthNote from "./AuthNote.svelte";

  interface Props {
    root: () => Promise<string>;
    onsuccess: (ok: AccountOk) => void;
    demo?: { login: string; password: string } | null;
  }
  let { root, onsuccess, demo = null }: Props = $props();

  let login = $state("");
  let password = $state("");
  let repeat = $state("");
  let busy = $state(false);
  const errs = new FormErrors();

  const ready = $derived(login.trim() !== "" && password !== "" && repeat !== "");
  const loginState = $derived(loginRule(login));
  const passState = $derived(passwordRule(password, login));
  const matchState = $derived(matchRule(password, repeat));
  const strength = $derived(passwordStrength(password));
  // score 0 still shows one red segment: something was typed
  const filled = $derived(strength.empty ? 0 : Math.max(1, strength.score));

  const MARK: Record<RuleState, string> = { idle: "○", bad: "✕", ok: "✓" };

  async function submit(e?: Event) {
    e?.preventDefault();
    if (!ready || busy) return;
    errs.clear();
    const lp = loginProblem(login);
    const pp = passwordProblem(password, login);
    if (lp) errs.raise("login", LOGIN_PROBLEMS[lp]);
    if (pp) errs.raise("password", PASSWORD_PROBLEMS[pp]);
    if (password !== repeat) errs.raise("repeat", MISMATCH);
    if (lp || pp || password !== repeat) return;
    busy = true;
    const result = await accountRegister(await root(), normalizeLogin(login), password);
    busy = false;
    password = "";
    repeat = "";
    if (result.ok) {
      login = "";
      onsuccess(result);
    } else errs.show(result, "register");
  }

  $effect(() => {
    if (!demo) return;
    untrack(() => {
      login = demo.login;
      password = demo.password;
      repeat = demo.password;
      void submit();
    });
  });
</script>

<form class="page" onsubmit={submit} novalidate>
  <AuthField label="Логин" icon="user" bind:value={login} placeholder="Придумайте логин" autocomplete="username" maxlength={64} error={errs.fields.login} invalid={errs.all}>
    {#snippet hint()}<span class="rule {loginState}"><i aria-hidden="true">{MARK[loginState]}</i>{LOGIN_MIN}-{LOGIN_MAX} символа: a-z, 0-9, _ . -</span>{/snippet}
  </AuthField>
  <AuthField label="Пароль" icon="lock" type="password" bind:value={password} placeholder="Не короче {PASSWORD_MIN} символов" autocomplete="new-password" maxlength={256} error={errs.fields.password} invalid={errs.all}>
    {#snippet hint()}
      <div class="meter" data-score={strength.empty ? "" : strength.score} role="meter" aria-label="надёжность пароля" aria-valuemin="0" aria-valuemax="4" aria-valuenow={strength.score} aria-valuetext={strength.empty ? "пароль не введён" : strength.label}>
        {#each [1, 2, 3, 4] as seg (seg)}<i class:on={seg <= filled}></i>{/each}
      </div>
      <span class="rule {passState}"><i aria-hidden="true">{MARK[passState]}</i>{PASSWORD_MIN}-{PASSWORD_MAX} символов<span class="word">{strength.empty ? "" : strength.label}</span></span>
    {/snippet}
  </AuthField>
  <AuthField label="Повтор пароля" icon="lock" type="password" bind:value={repeat} placeholder="Ещё раз тот же пароль" autocomplete="new-password" maxlength={256} error={errs.fields.repeat} invalid={errs.all}>
    {#snippet hint()}<span class="rule {matchState}"><i aria-hidden="true">{MARK[matchState]}</i>{matchState === "bad" ? MISMATCH : matchState === "ok" ? "Пароли совпадают" : "Повторите пароль"}</span>{/snippet}
  </AuthField>
  <AuthNote text={errs.fields.form?.text ?? ""} />
  <AuthButton label="Создать аккаунт" busyLabel="Регистрация..." {ready} {busy} />
</form>

<style>
  /* the page is taller than login: tighter rows */
  .page :global(.group) { margin-bottom: var(--space-3); }
  .rule { display: flex; align-items: baseline; gap: var(--space-2); transition: color var(--dur-base) var(--ease-standard); }
  .rule i { width: 1em; flex: none; font-style: normal; text-align: center; font-family: var(--font-mono); }
  .rule.ok { color: var(--success); }
  .rule.bad { color: var(--danger); }
  .rule .word { margin-left: auto; color: var(--text-muted); }

  /* four segments that fill from the left; the colour follows the guess and the word says it too */
  .meter { display: grid; grid-template-columns: repeat(4, 1fr); gap: var(--space-1); margin-bottom: var(--space-2); }
  .meter i { height: 3px; border-radius: var(--radius-pill); background: var(--surface-sunken); transform-origin: left center; transition: background-color var(--dur-base) var(--ease-standard); }
  .meter i.on { background: var(--meter, var(--danger)); animation: m-draw var(--dur-slow) var(--ease-out) both; }
  .meter[data-score="0"] { --meter: var(--danger); }
  .meter[data-score="1"] { --meter: var(--warning); }
  .meter[data-score="2"] { --meter: var(--info); }
  .meter[data-score="3"], .meter[data-score="4"] { --meter: var(--success); }
</style>
