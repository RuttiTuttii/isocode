<script lang="ts">
  // tiny hash router: #/design is the design-system reference, anything else is the app
  import App from "./App.svelte";
  import DesignSystem from "./components/DesignSystem.svelte";
  import "./lib/theme.svelte";

  let route = $state(location.hash);
</script>

<svelte:window onhashchange={() => (route = location.hash)} />

{#if route === "#/design"}
  <DesignSystem />
{:else}
  <App />
{/if}
