<script lang="ts">
  // one row of the card: the label with the message on its right, the input with its icon, an eye for passwords, a hint below.
  // an error gives a red border, a shake of the input box and a message that fades after 3 s (the reference's showError)
  import { untrack, type Snippet } from "svelte";
  import type { HTMLInputAttributes } from "svelte/elements";
  import type { FieldError } from "../../lib/account";
  import { play } from "../../lib/motion";

  type Icon = "user" | "lock" | "key" | "chat";
  interface Props {
    label: string;
    value: string;
    type?: "text" | "password";
    icon?: Icon;
    placeholder?: string;
    autocomplete?: HTMLInputAttributes["autocomplete"];
    maxlength?: number;
    disabled?: boolean;
    error?: FieldError | null;
    // red border without a message of its own (the other field of a wrong login and password)
    invalid?: boolean;
    // the line under the input: rules and live hints
    hint?: Snippet;
  }
  let { label, value = $bindable(), type = "text", icon = "user", placeholder = "", autocomplete = "off", maxlength, disabled = false, error = null, invalid = false, hint }: Props = $props();

  let box = $state<HTMLElement>();
  let shown = $state(false);
  let text = $state("");
  let revealed = $state(false);
  let timer: ReturnType<typeof setTimeout> | undefined;
  let lastId = 0;

  const SHAKE: Keyframe[] = [-10, 10, -5, 5, 0].map((x) => ({ transform: `translateX(${x}px)` }));

  $effect(() => {
    const e = error;
    untrack(() => {
      clearTimeout(timer);
      if (!e) {
        shown = false;
        return;
      }
      text = e.text;
      shown = true;
      if (e.id !== lastId && box) void play(box, [{ transform: "translateX(0)" }, ...SHAKE], { duration: 400, easing: "ease-in-out" });
      lastId = e.id;
      if (!e.sticky) timer = setTimeout(() => (shown = false), 3000);
    });
    return () => clearTimeout(timer);
  });

  const id = `f-${Math.random().toString(36).slice(2, 8)}`;
  const bad = $derived(shown || invalid);
</script>

<div class="group">
  <div class="row">
    <label for={id}>{label}</label>
    <span class="msg" class:on={shown} role="status" aria-live="polite">{text}</span>
  </div>
  <div class="box" class:error={bad} bind:this={box}>
    <svg class="ico lead" viewBox="0 0 24 24" aria-hidden="true">
      {#if icon === "user"}<circle cx="12" cy="8.5" r="3.5" /><path d="M5 20c1.2-3.6 4-5 7-5s5.8 1.4 7 5" />
      {:else if icon === "lock"}<rect x="5" y="11" width="14" height="9" rx="2" /><path d="M8 11V8a4 4 0 0 1 8 0v3" />
      {:else if icon === "key"}<circle cx="8" cy="15" r="4" /><path d="m11 12 8-8M16 7l2 2M14 9l2 2" />
      {:else}<path d="M21 4 3 11l7 2.5L12.5 21 21 4z" /><path d="m10 13.5 4.5-4" />{/if}
    </svg>
    <input {id} bind:value type={type === "password" && revealed ? "text" : type} {placeholder} {autocomplete} {maxlength} {disabled} spellcheck="false" autocapitalize="off" aria-invalid={bad} />
    {#if type === "password"}
      <button type="button" class="eye" aria-label="Показать пароль" aria-pressed={revealed} onclick={() => (revealed = !revealed)}>
        <svg class="ico" viewBox="0 0 24 24" aria-hidden="true">
          <path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z" /><circle cx="12" cy="12" r="3" />
          {#if revealed}<path d="M4 4l16 16" />{/if}
        </svg>
      </button>
    {/if}
  </div>
  {#if hint}<div class="hint">{@render hint()}</div>{/if}
</div>

<style>
  .group { margin-bottom: var(--space-4); }
  .row { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); margin-bottom: var(--space-2); min-height: 1rem; }
  label { font: 600 var(--fs-2xs) / 1 var(--font-sans); letter-spacing: var(--tracking-label); text-transform: uppercase; color: var(--text-muted); }
  .msg { font-size: var(--fs-xs); font-weight: 600; color: var(--danger); opacity: 0; transition: opacity var(--dur-slow) var(--ease-standard); pointer-events: none; white-space: nowrap; text-align: right; }
  .msg.on { opacity: 1; }

  .box { position: relative; height: calc(var(--control-h) + var(--space-1)); }
  .lead { position: absolute; left: var(--space-3); top: 50%; transform: translateY(-50%); color: var(--text-faint); pointer-events: none; transition: color var(--dur-base) var(--ease-standard); }
  input { width: 100%; height: 100%; padding: 0 var(--space-3) 0 calc(var(--space-3) * 2 + 1rem); background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-md); color: var(--text); font-size: var(--fs-md); transition: background-color var(--dur-base) var(--ease-standard), border-color var(--dur-base) var(--ease-standard), outline-color var(--dur-base) var(--ease-standard); }
  input::placeholder { color: var(--text-faint); }
  input[type="password"] { padding-right: calc(var(--space-3) * 2 + 1rem); }
  /* the focus ring of the reference: 2px, offset 2px, quiet. it replaces the global ring on these inputs */
  input:focus, input:focus-visible { outline: 2px solid color-mix(in oklab, var(--text) 16%, transparent); outline-offset: 2px; box-shadow: none; border-color: var(--border-strong); background: var(--surface-raised); }
  .box:has(input:focus) .lead { color: var(--text-muted); }
  input:disabled { cursor: not-allowed; opacity: 0.6; }
  .box.error input, .box.error input:focus { border-color: var(--danger); outline-color: transparent; }
  .box.error .lead { color: var(--danger); }

  .eye { position: absolute; right: var(--space-1); top: 50%; transform: translateY(-50%); display: grid; place-items: center; width: calc(var(--control-h) - var(--space-1)); height: calc(var(--control-h) - var(--space-1)); padding: 0; border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--text-faint); cursor: pointer; transition: color var(--dur-fast) var(--ease-standard), background-color var(--dur-fast) var(--ease-standard); }
  .eye:hover { color: var(--text); background: var(--surface-sunken); }
  .eye:focus-visible { box-shadow: var(--ring); }

  .hint { margin-top: var(--space-2); font-size: var(--fs-xs); color: var(--text-muted); min-height: 1.1em; }
</style>
