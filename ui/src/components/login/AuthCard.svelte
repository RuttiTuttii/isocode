<script lang="ts" module>
  export type Sheet = "none" | "guest" | "done";
</script>

<script lang="ts">
  // the card of the sign-in screen: a textured panel on one half, the form on the other. it knows nothing about accounts,
  // it moves things. behaviour of the reference (docs/design/AUTH_REFERENCE.md), drawn with css transitions and the web
  // animations api so the motion levels of the app keep working:
  //   - an input gets focus: the form slides left by a quarter of the card, the panel slides right by half, the logo spins 360
  //     and grows to 1.2 (0.7 s, power3.inOut). a click on the panel or outside the form, or Escape, brings everything back
  //   - a page change: the old page blurs and shrinks out (0.5 s expo.inOut), the new one comes in from larger and blurred
  //     (0.6 s expo.out), the title and the line under it flip letter by letter
  //   - "reduced" and "off" levels (and prefers-reduced-motion): no slide, no spin, no blur; pages fade or change at once
  import { tick, untrack, type Snippet } from "svelte";
  import { COPY, type AuthPage } from "../../lib/account";
  import { motionLevel, play, settle } from "../../lib/motion";
  import SwapText from "./SwapText.svelte";

  interface Props {
    // the page that should be on screen; the card walks there with the transition
    page: AuthPage;
    // the page that is on screen now (it lags behind `page` while a transition runs)
    shown: AuthPage;
    // which pages exist in the card right now ("change" only while it is shown or asked for)
    pages: AuthPage[];
    // a sheet covers the form half: the guest card or the "signed in" seal
    sheet: Sheet;
    onnav: (page: AuthPage) => void;
    content: Snippet<[AuthPage]>;
    sheetBody: Snippet<[Sheet]>;
  }
  let { page, shown = $bindable(), pages, sheet, onnav, content, sheetBody }: Props = $props();

  let sheetShown = $state<Sheet>(untrack(() => sheet));
  let shifted = $state(false);
  let form = $state<HTMLElement>();
  let sheetEl = $state<HTMLElement>();
  let els = $state<Partial<Record<AuthPage, HTMLElement>>>({});
  let walking = false;

  const copy = $derived(COPY[shown]);
  const covered = $derived(sheetShown !== "none");

  // ---- the focus slide: a state on the root, the motion itself is css (see the style block) ----

  function release() {
    shifted = false;
    (document.activeElement as HTMLElement | null)?.blur?.();
  }

  const onfocusin = (e: FocusEvent) => {
    if (e.target instanceof HTMLInputElement) shifted = true;
  };
  const onpointerdown = (e: PointerEvent) => {
    if (shifted && form && !form.contains(e.target as Node)) release();
  };
  const onkeydown = (e: KeyboardEvent) => {
    if (e.key === "Escape" && shifted) release();
  };

  // ---- pages and sheets ----

  const EXPO_IN_OUT = "cubic-bezier(0.87, 0, 0.13, 1)";
  const EXPO_OUT = "cubic-bezier(0.16, 1, 0.3, 1)";
  const GONE = { opacity: 0, transform: "scale(0.9)", filter: "blur(15px)" };
  const FROM = { opacity: 0, transform: "scale(1.1)", filter: "blur(15px)" };
  const REST = { opacity: 1, transform: "scale(1)", filter: "blur(0)" };
  const FADE_OUT = [{ opacity: 1 }, { opacity: 0 }];
  const FADE_IN = [{ opacity: 0 }, { opacity: 1 }];

  // one element leaves: blur and shrink at "full", a short fade at "reduced", nothing at "off"
  const leave = (el: Element | undefined) =>
    el && (motionLevel() === "full"
      ? play(el, [REST, GONE], { duration: 500, easing: EXPO_IN_OUT, fill: "forwards" })
      : play(el, FADE_OUT, { duration: 120, fill: "forwards" }, true));
  const arrive = (el: Element | undefined) =>
    el && (motionLevel() === "full"
      ? play(el, [FROM, REST], { duration: 600, easing: EXPO_OUT, fill: "backwards" })
      : play(el, FADE_IN, { duration: 160, fill: "backwards" }, true));

  async function walkPage(next: AuthPage) {
    await leave(els[shown]);
    const old = els[shown];
    shown = next;
    await tick();
    if (old) settle(old);
    await arrive(els[next]);
  }

  async function walkSheet(next: Sheet) {
    if (next !== "none") release();
    if (sheetShown !== "none") {
      await leave(sheetEl);
      sheetShown = "none";
      await tick();
      if (next === "none") return;
    }
    sheetShown = next;
    await tick();
    await arrive(sheetEl);
  }

  // one walk at a time; whatever changed meanwhile is picked up by the loop
  async function walk() {
    if (walking) return;
    walking = true;
    try {
      while (shown !== page || sheetShown !== sheet) {
        if (sheetShown !== sheet) await walkSheet(sheet);
        else await walkPage(page);
      }
    } finally {
      walking = false;
    }
  }

  $effect(() => {
    void page;
    void sheet;
    untrack(() => void walk());
  });
</script>

<div class="auth" data-shift={shifted ? "on" : "off"} data-sheet={sheetShown} {onpointerdown} {onkeydown} role="presentation">
  <aside class="texture" aria-hidden="true">
    <div class="glow"></div>
    <svg class="ghost" viewBox="220 170 560 680"><path d="M628 218c42-4 64 24 46 68-66 146-142 316-214 474l-68-14c68-172 150-352 226-504 0 0 4-18 10-24z" /></svg>
    <div class="grain"></div>
    <p class="wordmark">isocode<span>/</span></p>
    <svg class="flourish" viewBox="0 0 240 56">
      <path class="ink m-ink" pathLength="1" d="M4 44 C 22 14, 54 8, 66 26 C 76 42, 52 50, 48 36 C 44 22, 70 18, 96 26 C 124 34, 150 40, 178 26" />
      <path class="slash m-ink" style="--i:6" pathLength="1" d="M186 52 L 206 8" />
      <path class="ink m-ink" style="--i:9" pathLength="1" d="M214 22 C 222 18, 230 20, 236 24" />
    </svg>
    <p class="tagline">Изолированное рабочее место для агентов. Код меняется только через git.</p>
  </aside>

  <section class="form" bind:this={form} {onfocusin} aria-label="Вход и регистрация">
    <header class="head" inert={covered}>
      <svg class="logo" viewBox="220 170 560 680" aria-hidden="true">
        <g transform="translate(-44 -6)">
          <path class="rose" d="M672 228c40-2 62 26 44 68-62 142-134 304-206 462l-66-14c64-166 144-346 218-496 0 0 4-18 10-20z" />
          <path class="ink" d="M628 218c42-4 64 24 46 68-66 146-142 316-214 474l-68-14c68-172 150-352 226-504 0 0 4-18 10-24z" />
        </g>
      </svg>
      <h1 class="title"><SwapText text={copy.title} /></h1>
      <p class="lead"><SwapText text={copy.lead} />{#if copy.to}{" "}<button type="button" class="go" onclick={() => copy.to && onnav(copy.to)}><SwapText text={copy.link} /></button>{/if}</p>
    </header>

    <div class="stack" inert={covered}>
      {#each pages as p (p)}
        <div class="slot" hidden={p !== shown} inert={p !== shown} bind:this={els[p]}>{@render content(p)}</div>
      {/each}
    </div>

    {#if sheetShown !== "none"}
      <div class="sheet" bind:this={sheetEl}>{@render sheetBody(sheetShown)}</div>
    {/if}
  </section>
</div>

<style>
  .auth {
    --travel: 1;
    position: relative; isolation: isolate; overflow: hidden;
    width: 100%; height: var(--auth-h);
    border: 1px solid var(--border); border-radius: var(--radius-lg);
    background: var(--surface-raised); box-shadow: var(--shadow-3);
    color: var(--text);
  }
  /* less motion: the halves and the logo stay where they are (the travel factor scales every distance to zero) */
  :global(:root[data-motion="off"]) .auth, :global(:root[data-motion="reduced"]) .auth { --travel: 0; }
  @media (prefers-reduced-motion: reduce) { :global(:root:not([data-motion="full"])) .auth { --travel: 0; } }

  .texture, .form { position: absolute; top: 0; bottom: 0; width: 50%; }

  /* ---- the textured half: it stays dark in both themes, the rose is the brand accent ---- */
  .texture {
    left: 0; z-index: 1; overflow: hidden; color: var(--auth-panel-fg);
    background:
      radial-gradient(90% 55% at 15% 0%, color-mix(in oklab, var(--auth-panel-glow) 34%, transparent), transparent 70%),
      linear-gradient(180deg, var(--auth-panel-top) 0%, var(--auth-panel-mid) 48%, var(--auth-panel-bottom) 100%);
    transition: transform var(--auth-shift) var(--ease-in-out);
    animation: m-slide-left var(--dur-slower) var(--ease-out) backwards;
  }
  .auth[data-shift="on"] .texture { transform: translateX(calc(100% * var(--travel))); }
  .glow { position: absolute; left: -15%; top: -18%; width: 80%; aspect-ratio: 1; border-radius: 50%; background: radial-gradient(closest-side, color-mix(in oklab, var(--auth-panel-glow) 50%, transparent), transparent); filter: blur(28px); animation: drift 18s var(--ease-in-out) infinite alternate; }
  @keyframes drift { to { transform: translate(34%, 22%) scale(1.3); } }
  .ghost { position: absolute; right: -14%; bottom: -12%; height: 96%; fill: var(--auth-panel-fg); opacity: 0.06; }
  .grain { position: absolute; inset: 0; opacity: 0.16; mix-blend-mode: soft-light; background-image: url("data:image/svg+xml,%3Csvg viewBox='0 0 400 400' xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.8' numOctaves='3' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E"); }
  .wordmark { position: absolute; left: var(--space-6); top: var(--space-6); margin: 0; font: 400 var(--fs-xl) / 1 var(--font-display); letter-spacing: var(--tracking-display); }
  .wordmark span { color: var(--auth-panel-glow); }
  .flourish { position: absolute; left: var(--space-6); right: var(--space-6); top: 34%; width: calc(100% - var(--space-6) * 2); overflow: visible; }
  .flourish path { fill: none; stroke-linecap: round; stroke-linejoin: round; }
  .flourish .ink { stroke: var(--auth-panel-fg); stroke-width: 1.6; opacity: 0.9; }
  .flourish .slash { stroke: var(--auth-panel-glow); stroke-width: 2.4; }
  .tagline { position: absolute; left: var(--space-6); right: var(--space-6); bottom: var(--space-6); margin: 0; max-width: 17rem; color: var(--auth-panel-dim); font-size: var(--fs-sm); line-height: 1.45; text-wrap: balance; }

  /* ---- the form half: slides over the panel, so it has an edge ---- */
  .form {
    right: 0; z-index: 2; display: flex; flex-direction: column; overflow-x: hidden; overflow-y: auto;
    padding: var(--space-6) var(--space-7) var(--space-5);
    background: var(--surface-raised);
    box-shadow: -1px 0 0 var(--border), -28px 0 48px -32px var(--overlay);
    transition: transform var(--auth-shift) var(--ease-in-out);
    animation: m-slide-right var(--dur-slower) var(--ease-out) backwards;
  }
  .auth[data-shift="on"] .form { transform: translateX(calc(-50% * var(--travel))); }

  .head { display: flex; flex-direction: column; align-items: center; text-align: center; margin: var(--space-5) 0 var(--space-5); }
  .logo { width: 2.5rem; height: 3.05rem; margin-bottom: var(--space-3); overflow: visible; transform: rotate(0deg) scale(1); transition: transform var(--auth-shift) var(--ease-in-out); }
  .logo .rose { fill: var(--accent); }
  .logo .ink { fill: var(--text); }
  .auth[data-shift="on"] .logo { transform: rotate(calc(360deg * var(--travel))) scale(calc(1 + 0.2 * var(--travel))); }
  .title { margin: 0 0 var(--space-1); font: 400 var(--fs-2xl) / 1.15 var(--font-display); letter-spacing: var(--tracking-tight); text-wrap: balance; }
  .lead { margin: 0; color: var(--text-muted); font-size: var(--fs-sm); }
  .go { padding: 0; border: 0; background: none; color: var(--accent-text); font: inherit; font-weight: 600; cursor: pointer; }
  .go:hover { text-decoration: underline; text-underline-offset: 3px; }

  .stack { display: grid; }
  .slot { grid-area: 1 / 1; min-width: 0; }

  .sheet { position: absolute; inset: 0; z-index: 3; padding: var(--space-6) var(--space-6) var(--space-5); overflow-y: auto; background: var(--surface-raised); }

  /* a narrow window has room for one half: the form takes it all and nothing slides */
  @media (max-width: 760px) {
    .auth { --travel: 0; }
    .texture { display: none; }
    .form { width: 100%; padding-inline: var(--space-5); box-shadow: none; }
    .sheet { padding-inline: var(--space-5); }
  }

  /* the drifting light is decoration: it stops with the other loops (levels "reduced", "off", the system request) */
  :global(:root[data-motion="off"]) .glow, :global(:root[data-motion="reduced"]) .glow { animation: none; }
  @media (prefers-reduced-motion: reduce) { :global(:root:not([data-motion="full"])) .glow { animation: none; } }
</style>
