<script lang="ts">
  // screen 1: phase 0 setup wizard, reads env via doctor, writes via init
  import { runDoctor, runInit, getMockMode, setMockMode } from "../lib/api";
  import { isFailure, type DoctorResult, type InitResult } from "../lib/types";
  import ProviderList from "./ProviderList.svelte";

  // form state, keys live in memory only and never hit disk or the bundle
  let profile = $state("demo");
  let projectRoot = $state(".");
  let dbPath = $state("not checked yet");
  let runtime: string | null | undefined = $state(undefined);
  let providers = $state<{ name: string; alive: boolean }[]>([]);
  let keys = $state<Record<string, string>>({});
  let doctorNote = $state("");
  let initNote = $state("");
  let busy = $state(false);
  let mock = $state(getMockMode());

  function toggleMock() {
    // flip the api data source and re-check so the switch is visible at once
    mock = !mock;
    setMockMode(mock);
    void checkDoctor();
  }

  function rememberKey(name: string, value: string) {
    keys = { ...keys, [name]: value };
  }

  async function checkDoctor() {
    // one sidecar call fills providers, runtime and db path together
    busy = true;
    doctorNote = "";
    const result: DoctorResult = await runDoctor(projectRoot);
    if (isFailure(result)) {
      doctorNote = `doctor failed: ${result.error}`;
      providers = [];
      runtime = undefined;
    } else {
      providers = result.providers;
      runtime = result.runtime;
      dbPath = result.db;
      const down = result.providers.filter((p) => !p.alive).length;
      doctorNote =
        down === 0 && result.runtime
          ? "environment looks healthy"
          : `attention: ${down} provider(s) down${result.runtime ? "" : ", no container runtime"}`;
    }
    busy = false;
  }

  async function doInit() {
    // creates config + sqlite via the backend, shows where they landed
    busy = true;
    initNote = "";
    const result: InitResult = await runInit(projectRoot);
    if (isFailure(result)) {
      initNote = `init failed: ${result.error}`;
    } else {
      dbPath = result.db;
      initNote = `ready: config at ${result.config}, db at ${result.db} (${result.tables} tables)`;
    }
    busy = false;
  }

  // run once on mount so the screen is never blank
  $effect(() => {
    void checkDoctor();
  });
</script>

<section class="wizard">
  <div class="topbar">
    <h2>setup wizard <span class="phase">phase 0</span></h2>
    <label class="mock">
      <input type="checkbox" checked={mock} onchange={toggleMock} />
      mock mode
    </label>
  </div>

  <div class="grid">
    <label>
      profile name
      <input type="text" bind:value={profile} placeholder="demo" />
    </label>
    <label>
      project path (passed as --root)
      <input type="text" bind:value={projectRoot} placeholder="." />
    </label>
  </div>

  <h3>providers</h3>
  <ProviderList {providers} {keys} onkey={rememberKey} />

  <h3>runtime</h3>
  <p class="status">
    {#if runtime === undefined}
      not checked yet
    {:else if runtime}
      container runtime detected: <code>{runtime}</code>
    {:else}
      no container runtime found, sandbox steps will be limited
    {/if}
  </p>

  <h3>database</h3>
  <p class="status">sqlite path: <code>{dbPath}</code></p>

  {#if doctorNote}
    <p class="note">{doctorNote}</p>
  {/if}

  <div class="actions">
    <button onclick={() => void checkDoctor()} disabled={busy}>re-check</button>
    <button class="primary" onclick={() => void doInit()} disabled={busy}>init environment</button>
  </div>

  {#if initNote}
    <p class="note">{initNote}</p>
  {/if}
  <p class="hint">profile “{profile}” is a display label for now, the backend only needs --root.</p>
</section>

<style>
  .wizard {
    max-width: 44rem;
    display: flex;
    flex-direction: column;
    gap: 0.6rem;
  }
  .topbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }
  .phase {
    font-size: 0.75rem;
    font-weight: normal;
    background: #eaf2f8;
    color: #2e86c1;
    border-radius: 999px;
    padding: 0.15rem 0.6rem;
  }
  .mock {
    display: flex;
    gap: 0.4rem;
    align-items: center;
    font-size: 0.85rem;
  }
  .grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 0.6rem;
  }
  label {
    display: flex;
    flex-direction: column;
    gap: 0.25rem;
    font-size: 0.85rem;
  }
  input[type="text"] {
    padding: 0.4rem 0.55rem;
  }
  .status {
    margin: 0;
  }
  .note {
    background: #fef9e7;
    border: 1px solid #f9e79f;
    padding: 0.5rem 0.7rem;
    border-radius: 0.4rem;
  }
  .actions {
    display: flex;
    gap: 0.6rem;
    margin-top: 0.4rem;
  }
  button {
    padding: 0.5rem 1rem;
    cursor: pointer;
  }
  button.primary {
    background: #2e86c1;
    color: white;
    border: none;
    border-radius: 0.35rem;
  }
  button:disabled {
    opacity: 0.5;
    cursor: default;
  }
  .hint {
    color: #777;
    font-size: 0.8rem;
  }
</style>
