<script lang="ts">
  // screen 1: phase 0 setup wizard, reads env via doctor, writes via init
  import { runDoctor, runEvents, runInit, getMockMode, setMockMode } from "../lib/api";
  import { isFailure, type DoctorResult, type ExecutionEvent, type InitResult } from "../lib/types";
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
  let taskId = $state("");
  let events = $state<ExecutionEvent[]>([]);
  let eventsNote = $state("");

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
      doctorNote = `проверка не выполнена: ${result.error}`;
      providers = [];
      runtime = undefined;
    } else {
      providers = result.providers;
      runtime = result.runtime;
      dbPath = result.db;
      const down = result.providers.filter((p) => !p.alive).length;
      doctorNote =
        down === 0 && result.runtime
          ? "среда готова к запуску"
          : `требует внимания: недоступно провайдеров — ${down}${result.runtime ? "" : ", нет контейнерного исполнителя"}`;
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
      initNote = `готово: конфигурация ${result.config}, хранилище ${result.db} (${result.tables} таблиц)`;
    }
    busy = false;
  }

  async function loadEvents() {
    if (!taskId.trim()) {
      eventsNote = "укажи идентификатор задачи";
      events = [];
      return;
    }
    eventsNote = "";
    const result = await runEvents(projectRoot, taskId.trim());
    if (isFailure(result)) {
      eventsNote = `журнал не найден: ${result.error}`;
      events = [];
    } else {
      events = result.events;
      eventsNote = events.length ? "" : "событий пока нет";
    }
  }

  // run once on mount so the screen is never blank
  $effect(() => {
    void checkDoctor();
  });
</script>

<section class="wizard">
  <div class="topbar">
    <h2>подготовка среды <span class="phase">фаза 0</span></h2>
    <label class="mock">
      <input type="checkbox" checked={mock} onchange={toggleMock} />
      демонстрационный режим
    </label>
  </div>

  <div class="grid">
    <label>
      имя проекта
      <input type="text" bind:value={profile} placeholder="demo" />
    </label>
    <label>
      путь к проекту
      <input type="text" bind:value={projectRoot} placeholder="." />
    </label>
  </div>

  <h3>провайдеры моделей</h3>
  <ProviderList {providers} {keys} onkey={rememberKey} />

  <h3>исполнитель</h3>
  <p class="status">
    {#if runtime === undefined}
      not checked yet
    {:else if runtime}
      контейнерный исполнитель: <code>{runtime}</code>
    {:else}
      контейнерный исполнитель не найден
    {/if}
  </p>

  <h3>состояние</h3>
  <p class="status">хранилище: <code>{dbPath}</code></p>

  {#if doctorNote}
    <p class="note">{doctorNote}</p>
  {/if}

  <div class="actions">
    <button onclick={() => void checkDoctor()} disabled={busy}>проверить</button>
    <button class="primary" onclick={() => void doInit()} disabled={busy}>создать среду</button>
  </div>

  {#if initNote}
    <p class="note">{initNote}</p>
  {/if}
  <h3>журнал задачи</h3>
  <div class="event-query">
    <input type="text" bind:value={taskId} placeholder="идентификатор задачи" />
    <button onclick={() => void loadEvents()} disabled={busy}>загрузить</button>
  </div>
  {#if eventsNote}<p class="event-note">{eventsNote}</p>{/if}
  {#if events.length}
    <div class="timeline">
      {#each events as event (event.id)}
        <div class="event-row"><i></i><span>{event.event_type.replaceAll("_", " ")}</span><small>{event.node_id ?? "задача"} · {event.created_at}</small></div>
      {/each}
    </div>
  {/if}
  <p class="hint">проект «{profile}» · ключи остаются в переменных окружения.</p>
</section>

<style>
  .wizard { max-width:none; display:flex; flex-direction:column; gap:15px; padding:24px; border:1px solid #d4cbc3; border-radius:3px; background:#f7f4ef; box-shadow:8px 10px 0 #e7ddd5; }
  .topbar { display:flex; align-items:center; justify-content:space-between; padding-bottom:15px; border-bottom:1px solid #ded6ce; }
  h2 { margin:0; color:#302b27; font-family:Georgia,'Times New Roman',serif; font-size:25px; font-weight:400; letter-spacing:-.05em; }.phase { margin-left:8px; color:#bd9291; font:10px Arial,sans-serif; letter-spacing:.06em; text-transform:uppercase; }
  .mock { display:flex; gap:7px; align-items:center; color:#897f77; font-size:10px; text-transform:uppercase; letter-spacing:.06em; }.grid { display:grid; grid-template-columns:1fr 1fr; gap:13px; }
  label { display:flex; flex-direction:column; gap:6px; color:#897f77; font-size:10px; text-transform:uppercase; letter-spacing:.07em; } input[type="text"] { padding:10px 11px; color:#302b27; background:#f1ece5; border:1px solid #d4cbc3; border-radius:2px; outline:none; font:13px Arial,sans-serif; transition:border-color .2s; } input:focus { border-color:#bd9291; }
  h3 { margin:7px 0 -4px; color:#403a35; font-size:10px; text-transform:uppercase; letter-spacing:.1em; }.status { margin:0; color:#897f77; font-size:12px; }
  .note { margin:0; color:#5b514a; background:#efe2dc; border:1px solid #dec7bf; padding:10px 11px; border-radius:2px; font-size:11px; }.actions { display:flex; gap:8px; margin-top:5px; } button { padding:10px 14px; color:#4e4741; background:#eee8e1; border:1px solid #cfc5bd; border-radius:2px; cursor:pointer; font:11px Arial,sans-serif; text-transform:uppercase; letter-spacing:.06em; transition:background .2s,border-color .2s; } button:hover:not(:disabled) { background:#e5dbd3; border-color:#bd9291; } button.primary { color:#f7f4ef; background:#302b27; border-color:#302b27; } button:disabled { opacity:.45; cursor:default; }.hint { color:#9a9088; font-size:10px; margin:0; }
  .event-query { display:flex; gap:8px; }.event-query input { flex:1; padding:10px 11px; color:#302b27; background:#f1ece5; border:1px solid #d4cbc3; border-radius:2px; outline:none; font:13px Arial,sans-serif; }.event-note { margin:0; color:#9a9088; font-size:10px; }.timeline { border-top:1px solid #ded6ce; }.event-row { display:grid; grid-template-columns:10px 1fr auto; align-items:center; gap:8px; padding:9px 0; border-bottom:1px solid #e6ded7; color:#625951; font-size:11px; }.event-row i { width:5px; height:5px; background:#bd9291; border-radius:50%; }.event-row small { color:#a1978f; font-size:9px; }
  @media (max-width:600px) { .grid { grid-template-columns:1fr; } .topbar { align-items:flex-start; gap:10px; flex-direction:column; } }
</style>
