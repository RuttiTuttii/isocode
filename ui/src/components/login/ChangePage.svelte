<script lang="ts">
  // the change step after a login with a temporary password: the old one is what the person just typed (no second field),
  // so the new one and its repeat are all that is asked. when the app was restarted in between, the old one is asked again.
  // the old password is held by the screen (a function, not a store) only until the change or the sign-out
  import { untrack } from "svelte";
  import { MISMATCH, PASSWORD_MIN, PASSWORD_PROBLEMS, passwordProblem, passwordRule, passwordStrength, matchRule } from "../../lib/account";
  import { accountPassword } from "../../lib/accountApi";
  import { account } from "../../lib/account.svelte";
  import { FormErrors } from "../../lib/formErrors.svelte";
  import AuthButton from "./AuthButton.svelte";
  import AuthField from "./AuthField.svelte";
  import AuthNote from "./AuthNote.svelte";

  interface Props {
    root: () => Promise<string>;
    // the temporary password the person typed on the login page, or "" when there is none
    remembered: () => string;
    ondone: () => void;
    onlogout: () => void;
    demo?: { password: string } | null;
  }
  let { root, remembered, ondone, onlogout, demo = null }: Props = $props();

  let old = $state("");
  let next = $state("");
  let repeat = $state("");
  let busy = $state(false);
  const errs = new FormErrors();

  // decided once, when the step opens: a remembered temporary password means no field for it
  const askOld = untrack(() => remembered() === "");
  const ready = $derived((!askOld || old !== "") && next !== "" && repeat !== "");
  const passState = $derived(passwordRule(next, account.login));
  const matchState = $derived(matchRule(next, repeat));
  const strength = $derived(passwordStrength(next));
  const MARK = { idle: "○", bad: "✕", ok: "✓" } as const;

  async function submit(e?: Event) {
    e?.preventDefault();
    if (!ready || busy) return;
    errs.clear();
    const pp = passwordProblem(next, account.login);
    if (pp) errs.raise("password", PASSWORD_PROBLEMS[pp]);
    if (next !== repeat) errs.raise("repeat", MISMATCH);
    if (pp || next !== repeat) return;
    busy = true;
    const result = await accountPassword(await root(), askOld ? old : remembered(), next);
    busy = false;
    old = "";
    next = "";
    repeat = "";
    if (result.ok) ondone();
    else errs.show(result, "change");
  }

  // preview: the demo values the stub accepts
  $effect(() => {
    if (!demo) return;
    untrack(() => {
      old = demo.password;
      next = "a-new-password-2";
      repeat = next;
      void submit();
    });
  });
</script>

<form class="page" onsubmit={submit} novalidate>
  {#if askOld}
    <AuthField label="Временный пароль" icon="key" type="password" bind:value={old} placeholder="Тот, что выдал админ" autocomplete="current-password" maxlength={256} error={errs.fields.old} />
  {/if}
  <AuthField label="Новый пароль" icon="lock" type="password" bind:value={next} placeholder="Не короче {PASSWORD_MIN} символов" autocomplete="new-password" maxlength={256} error={errs.fields.password}>
    {#snippet hint()}<span class="rule {passState}"><i aria-hidden="true">{MARK[passState]}</i>{PASSWORD_MIN} символов или больше<span class="word">{strength.empty ? "" : strength.label}</span></span>{/snippet}
  </AuthField>
  <AuthField label="Повтор пароля" icon="lock" type="password" bind:value={repeat} placeholder="Ещё раз тот же пароль" autocomplete="new-password" maxlength={256} error={errs.fields.repeat}>
    {#snippet hint()}<span class="rule {matchState}"><i aria-hidden="true">{MARK[matchState]}</i>{matchState === "bad" ? MISMATCH : matchState === "ok" ? "Пароли совпадают" : "Повторите пароль"}</span>{/snippet}
  </AuthField>
  <AuthNote text={errs.fields.form?.text ?? ""} />
  <AuthButton label="Сменить пароль" busyLabel="Сохранение..." {ready} {busy} />
  <div class="links"><button type="button" class="quiet" onclick={onlogout}>Выйти из аккаунта</button></div>
</form>

<style>
  .rule { display: flex; align-items: baseline; gap: var(--space-2); transition: color var(--dur-base) var(--ease-standard); }
  .rule i { width: 1em; flex: none; font-style: normal; text-align: center; font-family: var(--font-mono); }
  .rule.ok { color: var(--success); }
  .rule.bad { color: var(--danger); }
  .rule .word { margin-left: auto; color: var(--text-muted); }
  .links { display: flex; justify-content: center; margin-top: var(--space-4); }
  .quiet { padding: var(--space-1) var(--space-2); border: 0; background: none; border-radius: var(--radius-sm); color: var(--text-muted); font-size: var(--fs-sm); cursor: pointer; transition: color var(--dur-fast) var(--ease-standard); }
  .quiet:hover { color: var(--text); }
</style>
