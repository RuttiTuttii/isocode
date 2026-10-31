<script lang="ts">
  // run mode in the composer: shield "Изоляция" or terminal "Локально". going local asks first in a sheet;
  // onchange fires only after the confirmation. the parent owns the value (mode), this control never moves on its own
  import type { RunMode } from "../../../lib/uiTypes";
  import Button from "../../kit/Button.svelte";
  import Icon from "../../kit/Icon.svelte";
  import Segmented from "../../kit/Segmented.svelte";
  import Sheet from "../../kit/Sheet.svelte";

  interface Props {
    mode: RunMode;
    disabled?: boolean;
    onchange: (mode: RunMode) => void;
  }
  let { mode, disabled = false, onchange }: Props = $props();

  let asking = $state(false);

  function pick(v: RunMode): false {
    if (v === "direct") asking = true;
    else onchange(v);
    return false;
  }
</script>

<Segmented
  label="Где выполнять команды"
  size="sm"
  value={mode}
  warn={mode === "direct"}
  {disabled}
  onchange={pick}
  options={[
    { value: "strict", label: "Изоляция", icon: "shield" },
    { value: "direct", label: "Локально", icon: "terminal" }
  ]}
/>

<Sheet open={asking} title="Выполнять локально?" width={460} onclose={() => (asking = false)}>
  <div class="x-warn">
    <span class="ic"><Icon name="warn" size={20} /></span>
    <p>Команды будут выполняться на этом компьютере без изоляции. Агент получит доступ к твоим файлам, сети и ключам в окружении.</p>
  </div>
  <p class="x-hint">Вернуть изоляцию можно тем же переключателем.</p>
  {#snippet actions()}
    <Button variant="ghost" onclick={() => (asking = false)} data-autofocus>Оставить изоляцию</Button>
    <Button variant="primary" icon="terminal" onclick={() => { asking = false; onchange("direct"); }}>Выполнять локально</Button>
  {/snippet}
</Sheet>

<style>
  .x-warn {
    display: flex;
    gap: var(--space-3);
    padding: var(--space-3) var(--space-4);
    border-radius: var(--radius-md);
    background: var(--warning-soft);
    color: var(--text);
    font-size: var(--fs-sm);
    line-height: var(--lh-body);
  }
  .x-warn p { margin: 0; }
  .ic { display: inline-flex; color: var(--warning); padding-top: 1px; }
  .x-hint { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); }
</style>
