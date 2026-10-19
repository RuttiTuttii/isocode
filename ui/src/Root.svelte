<script lang="ts">
  // tiny hash router: #/design is the design-system reference, #/setup the legacy setup screen,
  // anything else is the workspace
  import App from "./App.svelte";
  import DesignSystem from "./components/DesignSystem.svelte";
  import Workspace from "./components/Workspace.svelte";
  import "./lib/theme.svelte";

  let route = $state(location.hash);
</script>

<svelte:window onhashchange={() => (route = location.hash)} />

{#if route === "#/design"}
  <DesignSystem />
{:else if route === "#/setup"}
  <App />
{:else}
  <Workspace />
{/if}
