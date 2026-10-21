<script lang="ts">
  // sign-in by mail. the server has no accounts yet: with enabled=false (data-accounts="soon") the card is quiet,
  // dashed, every control is disabled and nothing is ever sent. enabling it is a prop flip, the markup stays
  let { enabled = false }: { enabled?: boolean } = $props();

  let mode = $state<"in" | "up">("in");
  const soon = $derived(!enabled);

  // arrows move between the tabs, Tab leaves for the fields
  function onTabKey(e: KeyboardEvent) {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    mode = mode === "in" ? "up" : "in";
    queueMicrotask(() => document.getElementById(`tab-${mode}`)?.focus());
  }
</script>

<section class="card acc" class:soon aria-labelledby="a-title" data-accounts={soon ? "soon" : "on"}>
  {#if soon}<span class="pill soon-badge">скоро</span>{/if}
  <div class="card-head">
    <span class="tile" aria-hidden="true"><svg viewBox="0 0 24 24" class="ico"><circle cx="12" cy="9" r="3.5" /><path d="M5 20c1.2-3.6 4-5 7-5s5.8 1.4 7 5" /></svg></span>
    <div>
      <p class="t-label">аккаунт</p>
      <h2 id="a-title" class="t-heading">Почта и пароль</h2>
    </div>
  </div>
  <ul class="perks">
    <li>квота больше, чем у гостя</li>
    <li>не привязан к устройству и сети</li>
  </ul>

  <div class="tabs" role="tablist" aria-label="вход или регистрация" tabindex="-1" onkeydown={onTabKey}>
    <button role="tab" type="button" id="tab-in" aria-selected={mode === "in"} tabindex={mode === "in" ? 0 : -1} disabled={soon} onclick={() => (mode = "in")}>Войти</button>
    <button role="tab" type="button" id="tab-up" aria-selected={mode === "up"} tabindex={mode === "up" ? 0 : -1} disabled={soon} onclick={() => (mode = "up")}>Создать аккаунт</button>
  </div>
  <form class="acc-form" onsubmit={(e) => e.preventDefault()} aria-describedby={soon ? "soon-note" : undefined}>
    <label class="field">Почта <input type="email" autocomplete="email" placeholder="name@example.com" disabled={soon} /></label>
    <label class="field">Пароль <input type="password" autocomplete={mode === "in" ? "current-password" : "new-password"} placeholder="не короче 10 символов" disabled={soon} /></label>
    <div><button class="btn btn-primary" type="submit" disabled={soon}>{mode === "in" ? "Войти" : "Создать аккаунт"}</button></div>
  </form>
  {#if soon}
    <p class="soon-note" id="soon-note">Аккаунты появятся в одной из следующих версий. Пока можно начать гостем: перенесём на аккаунт, когда он будет.</p>
  {/if}
</section>

<style>
  .card { position: relative; padding: var(--space-6); background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-lg); }
  .soon { border-style: dashed; }
  .soon .acc-form { opacity: 0.6; }
  .card-head { display: flex; align-items: flex-start; gap: var(--space-4); }
  .card-head > div { flex: 1; display: grid; gap: var(--space-1); }
  .card-head .t-label { color: var(--text-muted); }
  .tile { width: var(--space-7); height: var(--space-7); flex: none; display: grid; place-items: center; border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface); box-shadow: var(--shadow-1); color: var(--mark-accent); }
  .tile svg { width: 55%; height: 55%; }
  .soon-badge { position: absolute; top: var(--space-5); right: var(--space-5); }
  .perks { margin: var(--space-4) 0 0; padding: 0; list-style: none; display: grid; gap: var(--space-1); font-size: var(--fs-sm); color: var(--text-muted); }
  .perks li::before { content: "+ "; color: var(--accent-text); font-family: var(--font-mono); }
  .tabs { margin-top: var(--space-5); display: inline-flex; padding: 3px; gap: 2px; background: var(--surface-sunken); border-radius: var(--radius-sm); }
  .tabs button { border: 0; background: transparent; padding: var(--space-1) var(--space-3); border-radius: var(--radius-xs); font-size: var(--fs-sm); color: var(--text-muted); cursor: pointer; }
  .tabs button[aria-selected="true"] { background: var(--surface-raised); color: var(--text); box-shadow: var(--shadow-1); }
  .tabs button:disabled { cursor: not-allowed; }
  .acc-form { margin-top: var(--space-4); display: grid; gap: var(--space-3); }
  .field { display: grid; gap: var(--space-1); font-size: var(--fs-sm); }
  .field input { height: var(--control-h); padding: 0 var(--space-3); border: 1px solid var(--border-strong); border-radius: var(--radius-sm); background: var(--surface-raised); }
  .field input::placeholder { color: var(--text-faint); }
  .field input:disabled { background: var(--surface-sunken); cursor: not-allowed; }
  .soon-note { margin-top: var(--space-4); font-size: var(--fs-sm); color: var(--text-muted); }
</style>
