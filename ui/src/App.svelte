<script lang="ts">
  // app shell, screens get swapped here as later phases land
  import SetupWizard from "./components/SetupWizard.svelte";
</script>

<main>
  <header>
    <h1>agent-git harness</h1>
    <p>isolated multi-agent development, desktop console</p>
  </header>
  <SetupWizard />
</main>

<style>
  main {
    font-family: system-ui, sans-serif;
    max-width: 48rem;
    margin: 0 auto;
    padding: 1.5rem;
    color: #222;
  }
  header {
    border-bottom: 1px solid #ddd;
    margin-bottom: 1rem;
    padding-bottom: 0.6rem;
  }
  h1 {
    margin: 0;
    font-size: 1.4rem;
  }
  header p {
    margin: 0.2rem 0 0;
    color: #666;
  }
</style>
