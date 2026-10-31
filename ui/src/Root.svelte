<script lang="ts">
  // the app opens on setup until it has been completed once, then on the workspace. no landing page.
  // #/setup re-runs the setup (#/setup?step=provider opens on the model step), #/login is the sign-in (account, registration, recovery, guest and its quota), #/design is the design-system reference and exists in dev builds only.
  // before any of that, the app checks the machine (offline, fast): if something blocks, nothing else opens.
  // in a plain browser tab the guard only runs when the address asks for it (#/?preflight=fail and friends)
  import CriticalError, { envelopeReport, isReport } from "./components/CriticalError.svelte";
  import DesignSystem from "./components/DesignSystem.svelte";
  import Lab from "./components/lab/Lab.svelte";
  import AdminScreen from "./components/admin/AdminScreen.svelte";
  import Onboarding from "./components/Onboarding.svelte";
  import Login from "./components/login/Login.svelte";
  import TitleBar, { titleBarVisible } from "./components/TitleBar.svelte";
  import Settings from "./components/settings/Settings.svelte";
  import Workspace from "./components/Workspace.svelte";
  import AgentMark from "./components/ui/AgentMark.svelte";
  import { account } from "./lib/account.svelte";
  import { runPreflight } from "./lib/api";
  import { inTauri } from "./lib/env";
  import { applyPreview, previewFinished } from "./lib/preview";
  import { projects } from "./lib/projectStore.svelte";
  import { loadSetup, stopsApp, type PreflightReport } from "./lib/setup";
  import { parseSettingsHash } from "./lib/settings";
  import "./lib/theme.svelte";

  let hash = $state(location.hash);
  // the query part only feeds browser previews, the route is what comes before it
  const route = $derived(hash.split("?")[0]);
  // Windows draws no system frame (decorations are off there), so the shell draws its own bar above every screen
  // (the browser preview keeps it once asked for: screens rewrite the hash and drop the query)
  let titlebar = $state(titleBarVisible(location.hash));
  applyPreview();
  let finished = $state(loadSetup().done || previewFinished());

  // settings (#/settings, #/settings/<section>) open over the workspace, which stays mounted so closing brings back the same place
  const settings = $derived(parseSettingsHash(hash));
  let backTo = "#/";
  function onhash() {
    if (!settings.open && parseSettingsHash(location.hash).open) backTo = hash && hash !== "#" ? hash : "#/";
    hash = location.hash;
    if (!titlebar && titleBarVisible(hash)) titlebar = true;
  }
  const closeSettings = () => (location.hash = backTo);
  // ⌘, / Ctrl+, opens the settings from anywhere and closes them again
  function onkey(e: KeyboardEvent) {
    if (!(e.metaKey || e.ctrlKey) || e.shiftKey || e.altKey || (e.key !== "," && e.code !== "Comma")) return;
    e.preventDefault();
    if (settings.open) closeSettings();
    else location.hash = "#/settings";
  }

  const guarded = inTauri() || location.hash.includes("preflight=") || location.search.includes("preflight=");
  let gate = $state<"checking" | "blocked" | "open">(guarded ? "checking" : "open");
  let blocked = $state<PreflightReport | null>(null);

  const startCheck = () => runPreflight(".", "system", true);

  async function guard() {
    const result = await startCheck();
    const report = isReport(result) ? result : envelopeReport(result.error);
    if (stopsApp(report).length) {
      blocked = report;
      gate = "blocked";
    } else gate = "open";
  }
  if (guarded) void guard();

  // the workspace takes its root from the open project (lib/projectStore), so it waits for the project list
  let projectsReady = $state(false);
  void projects.ready.then(() => (projectsReady = true));

  // a saved account session survives a restart: the core is asked once (no password is kept anywhere)
  void projects.ready.then(() => account.start(projects.userRoot || "."));
  // a temporary password blocks the account until it is changed: the sign-in screen opens on that step
  $effect(() => {
    if (account.mustChange && route !== "#/login") location.hash = "#/login?page=change";
  });

  function finish() {
    finished = true;
    location.hash = "#/";
  }
</script>

<svelte:window onhashchange={onhash} onkeydown={onkey} />

{#if titlebar}<TitleBar />{/if}

{#if gate === "checking" || (gate === "open" && !projectsReady && route !== "#/setup" && finished)}
  <div class="boot" role="status">
    <span class="sr-only">Проверяю систему…</span>
    <span class="seal" aria-hidden="true"><AgentMark state="reading" size={40} /></span>
  </div>
{:else if gate === "blocked" && blocked}
  <CriticalError fullscreen report={blocked} retry={startCheck} onresolved={() => (gate = "open")} />
{:else if import.meta.env.DEV && route === "#/design"}
  <DesignSystem />
{:else if import.meta.env.DEV && route === "#/lab"}
  <Lab />
{:else if route === "#/admin"}
  <div class="adminpage">
    <a class="back" href="#/">К работе</a>
    <div class="adminbody"><AdminScreen /></div>
  </div>
{:else if route === "#/login"}
  <Login />
{:else if route === "#/setup" || (!finished && !(settings.open && !inTauri()))}
  <Onboarding onfinish={finish} />
{:else}
  <!-- another project is another dialog: the workspace starts over with the new root -->
  {#if finished}<div class="keep" hidden={settings.open} inert={settings.open}>{#key projects.currentId}<Workspace />{/key}</div>{/if}
  {#if settings.open}<Settings section={settings.section} stub={settings.state} onclose={closeSettings} />{/if}
{/if}

<style>
  .adminpage { display: flex; flex-direction: column; min-height: calc(100dvh - var(--titlebar-h)); background: var(--bg); }
  .adminbody { width: 100%; max-width: 1180px; margin: 0 auto; padding: var(--space-4) var(--space-5) var(--space-6); box-sizing: border-box; }
  .adminpage .back { align-self: flex-start; margin: var(--space-3) var(--space-4) 0; padding: var(--space-1) var(--space-2); border-radius: var(--radius-sm); color: var(--text-muted); font-size: var(--fs-sm); text-decoration: none; }
  .adminpage .back:hover { color: var(--text); background: var(--surface-sunken); }
  /* the offline check takes a blink; the mark only shows up if it takes longer than that */
  .boot { display: grid; place-items: center; min-height: calc(100vh - var(--titlebar-h)); min-height: calc(100dvh - var(--titlebar-h)); background: var(--bg); }
  .seal { display: grid; animation: m-fade var(--dur-slow) var(--ease-out) both; animation-delay: var(--dur-slow); }
  .sr-only { position: absolute; width: 1px; height: 1px; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
</style>
