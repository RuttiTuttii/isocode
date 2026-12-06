<script lang="ts">
  // the settings screen: one long page with the contents list on the left (docs/design/settings-projects/SPEC.md, "экран В").
  // it takes the place of the workspace while open; the workspace stays mounted behind it, so closing brings back the same
  // chat, scroll and focus. every setting saves at once. #/settings and #/settings/<section> open it, Esc or «К работе» close it.
  // in a plain browser tab #/settings?state=... shows a state of the design (lib/settings.ts STUB_STATES)
  import { onMount, tick, untrack } from "svelte";
  import { runPreflight } from "../../lib/api";
  import { preferences } from "../../lib/theme.svelte";
  import {
    SECTIONS, currentSection, navBadges, sectionHash, smoothScroll, stubReport,
    type SectionId, type StubState,
  } from "../../lib/settings";
  import { checkById, type PreflightReport } from "../../lib/setup";
  import { isFailure } from "../../lib/types";
  import About from "./About.svelte";
  import ChatSections from "./ChatSections.svelte";
  import Appearance from "./Appearance.svelte";
  import Git from "./Git.svelte";
  import Model from "./Model.svelte";
  import Projects from "./Projects.svelte";
  import Sandbox from "./Sandbox.svelte";
  import Updates from "./Updates.svelte";

  interface Props {
    section?: SectionId | null;
    stub?: StubState | null;
    onclose: () => void;
  }
  let { section = null, stub = null, onclose }: Props = $props();

  const mac = typeof navigator !== "undefined" && /mac/i.test(navigator.platform);

  let scroller = $state<HTMLElement>();
  let current = $state<SectionId>("appearance");
  let report = $state<PreflightReport | null>(untrack(() => (stub ? stubReport(stub) : null)));
  let errorIn = $state<SectionId | null>(null);
  let errorText = $state("");
  let updateVersion = $state<string | null>(null);
  let appVersion = $state("");
  let model = $state<{ kind: "guest" | "key" | ""; quotaPct: number | null }>({ kind: "", quotaPct: null });
  let systemReduced = $state(preferences.systemReduced);

  const gitMissing = $derived(!!report && checkById(report, "git")?.status === "fail");
  const badges = $derived(navBadges({ gitMissing, saveErrorIn: errorIn, updateVersion }));
  const modLabel = mac ? "⌘" : "Ctrl";

  // one machine check serves the git, sandbox and about sections
  onMount(() => {
    if (!stub) {
      void runPreflight(".", "system").then((r) => {
        if (!isFailure(r) && Array.isArray((r as PreflightReport).checks)) report = r as PreflightReport;
      });
    }
    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    const sync = () => (systemReduced = reduced.matches);
    reduced.addEventListener("change", sync);
    return () => reduced.removeEventListener("change", sync);
  });

  const smooth = $derived(smoothScroll(preferences.motion, systemReduced));

  function scrollTo(id: SectionId, instant = false) {
    const el = scroller?.querySelector<HTMLElement>(`#${id}`);
    if (!el || !scroller) return;
    scroller.scrollTo({ top: Math.max(0, el.offsetTop - 24), behavior: instant || !smooth ? "auto" : "smooth" });
  }

  // the address names a section (or a preview state does): open on it, and follow later changes of the address
  let first = true;
  $effect(() => {
    const target = section;
    const instant = first;
    first = false;
    if (!target) return;
    void tick().then(() => {
      scrollTo(target, instant);
      current = target;
    });
  });

  // the contents list follows the scroll: the last section whose top has passed a line near the top
  function spy() {
    if (!scroller) return;
    const box = scroller.getBoundingClientRect();
    const tops = SECTIONS.map((s) => ({ id: s.id, top: (scroller!.querySelector<HTMLElement>(`#${s.id}`)?.getBoundingClientRect().top ?? 0) - box.top }));
    const atEnd = scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 2;
    current = atEnd ? SECTIONS[SECTIONS.length - 1]!.id : currentSection(tops, 96);
  }

  function go(e: MouseEvent, id: SectionId) {
    e.preventDefault();
    scrollTo(id);
    current = id;
    // the address follows without a new history entry, and without a hashchange the route would answer to
    history.replaceState(null, "", sectionHash(id));
  }

  // Esc closes unless the focus is in a field with something typed that was not committed yet
  let focusValue = "";
  function focusin(e: FocusEvent) {
    const t = e.target;
    if (t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement) focusValue = t.value;
  }
  function keydown(e: KeyboardEvent) {
    // the workspace behind keeps its own shortcuts (search) but they are not for a hidden screen
    if ((e.metaKey || e.ctrlKey) && (e.key.toLowerCase() === "k" || e.code === "KeyK")) {
      e.stopPropagation();
      e.preventDefault();
      return;
    }
    if (e.key !== "Escape" || e.defaultPrevented) return;
    // a dialog of a section (providers) owns Esc, and so does a download that must not be dropped by a stray key
    if (document.querySelector(".settings [aria-modal='true'], .settings [data-keep-open]")) return;
    const t = document.activeElement;
    if ((t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement) && !t.readOnly && t.value !== focusValue) return;
    e.preventDefault();
    onclose();
  }
  onMount(() => {
    // capture phase: before the workspace's own handler
    window.addEventListener("keydown", keydown, true);
    return () => window.removeEventListener("keydown", keydown, true);
  });

  function saveFailed(where: SectionId) {
    return (text: string | null) => {
      if (text) {
        errorIn = where;
        errorText = text;
      } else if (errorIn === where) {
        errorIn = null;
        errorText = "";
      }
    };
  }

  function showError() {
    if (errorIn) scrollTo(errorIn);
  }
</script>

<div class="settings" role="region" aria-label="Настройки" onfocusin={focusin}>
  <nav class="snav" aria-label="разделы настроек">
    <button class="back" type="button" onclick={onclose}>
      <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 6l-6 6 6 6" /></svg>К работе <span class="kbd">esc</span>
    </button>
    <h1>Настройки</h1>
    <ul>
      {#each SECTIONS as s (s.id)}
        {@const b = badges[s.id]}
        <li>
          <a href={sectionHash(s.id)} aria-current={current === s.id ? "true" : undefined} onclick={(e) => go(e, s.id)}>
            <svg class="ico" viewBox="0 0 24 24" aria-hidden="true">
              {#if s.id === "appearance"}<circle cx="12" cy="12" r="7" /><path d="M12 5a7 7 0 0 1 0 14z" fill="currentColor" stroke="none" />
              {:else if s.id === "model"}<path d="M15 4 9 20" />
              {:else if s.id === "git"}<circle cx="6" cy="6" r="2" /><circle cx="6" cy="18" r="2" /><circle cx="18" cy="9" r="2" /><path d="M6 8v8M18 11c0 4-6 3-10 6" />
              {:else if s.id === "projects"}<path d="M3 7h6l2 2h10v10H3z" />
              {:else if s.id === "updates"}<path d="M20 12a8 8 0 1 1-2.3-5.6M20 4v4h-4" />
              {:else if s.id === "sandbox"}<rect x="3" y="7" width="18" height="12" rx="2" /><path d="M7 7V5h10v2" />
              {:else if s.id === "memory"}<path d="M6 4h12v16l-6-4-6 4z" />
              {:else if s.id === "skills"}<path d="M12 4l2.5 5 5.5.8-4 3.9.9 5.5-4.9-2.6-4.9 2.6.9-5.5-4-3.9 5.5-.8z" />
              {:else if s.id === "mcp"}<path d="M9 4v5M15 4v5M7 9h10v4a5 5 0 0 1-10 0zM12 18v3" />
              {:else if s.id === "plugins"}<path d="M5 8h5V6a2 2 0 1 1 4 0v2h5v5h-2a2 2 0 1 0 0 4h2v3H5z" />
              {:else if s.id === "context"}<circle cx="12" cy="12" r="8" /><path d="M12 4a8 8 0 0 1 8 8h-8z" fill="currentColor" stroke="none" />
              {:else if s.id === "chats"}<path d="M4 6h16v10H9l-5 4z" />
              {:else}<circle cx="12" cy="12" r="8" /><path d="M12 11v5M12 8v.01" />{/if}
            </svg>{s.title}
            {#if b?.kind === "warn"}
              <span class="badge stat err"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" /><path d="M12 8v5M12 16v.01" /></svg><span class="sr">{b.label}</span></span>
            {:else if b?.kind === "version"}
              <span class="badge pill pill-ok"><span class="sr">есть версия </span>{b.label}</span>
            {/if}
          </a>
        </li>
      {/each}
    </ul>
    <div class="ver"><span>IsoCode {appVersion}</span><span>{modLabel} ,</span></div>
  </nav>

  <main class="main">
    <div class="scroll" bind:this={scroller} onscroll={spy}>
      <div class="page">
        <Appearance {stub} onerror={(t) => saveFailed("appearance")(t)} />
        <Model {stub} onmodel={(kind, quotaPct) => (model = { kind, quotaPct })} />
        <Git {report} {stub} onreport={(r) => (report = r)} />
        <Projects onerror={(t) => saveFailed("projects")(t)} />
        <Updates {stub} onerror={(t) => saveFailed("updates")(t)} onupdate={(v) => (updateVersion = v)} />
        <Sandbox {report} />
        <ChatSections onerror={(t) => saveFailed("memory")(t)} />
        <About {report} {stub} {model} onversion={(v) => (appVersion = v)} />
      </div>
    </div>
  </main>

  {#if errorIn}
    <div class="toast" role="alert">
      <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" /><path d="M12 8v5M12 16v.01" /></svg>Настройка не сохранилась
      <button class="btn btn-sm btn-ghost" type="button" title={errorText} onclick={showError}>Показать</button>
    </div>
  {/if}
</div>
