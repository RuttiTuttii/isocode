<script lang="ts">
  // the app opens on setup until it has been completed once, then on the workspace. no landing page.
  // #/setup re-runs the setup, #/design is the design-system reference and exists in dev builds only
  import DesignSystem from "./components/DesignSystem.svelte";
  import Onboarding from "./components/Onboarding.svelte";
  import Workspace from "./components/Workspace.svelte";
  import { loadSetup } from "./lib/setup";
  import "./lib/theme.svelte";

  let route = $state(location.hash);
  let finished = $state(loadSetup().done);

  function finish() {
    finished = true;
    location.hash = "#/";
    // the workspace reads its project root at startup, a fresh load is the simplest correct handover
    location.reload();
  }
</script>

<svelte:window onhashchange={() => (route = location.hash)} />

{#if import.meta.env.DEV && route === "#/design"}
  <DesignSystem />
{:else if route === "#/setup" || !finished}
  <Onboarding onfinish={finish} />
{:else}
  <Workspace />
{/if}
