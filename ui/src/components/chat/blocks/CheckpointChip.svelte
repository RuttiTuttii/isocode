<script lang="ts">
  // a restore point. saved: "Точка отката · cp3 · 12 файлов" and "Откатить" behind a confirmation popover.
  // restored: "Откат выполнен", no button
  import type { CheckpointChipData } from "../../../lib/uiTypes";
  import Button from "../../kit/Button.svelte";
  import Icon from "../../kit/Icon.svelte";
  import Popover from "../../kit/Popover.svelte";
  import { fmtInt, plural } from "../../kit/format";

  interface Props {
    data: CheckpointChipData;
    onrestore?: (checkpoint: string) => void;
  }
  let { data, onrestore }: Props = $props();

  let confirm = $state(false);
  let anchor: HTMLButtonElement | null = $state(null);
</script>

<div class="cp" class:restored={data.state === "restored"}>
  {#key data.state}
    <span class="ic m-pop">
      <Icon name={data.state === "restored" ? "check" : "checkpoint"} size={14} ink={data.state === "restored"} />
    </span>
  {/key}
  {#if data.state === "saved"}
    <span class="txt">
      Точка отката · <span class="x-mono">{data.checkpoint}</span> · {fmtInt(data.files)}
      {plural(data.files, "файл", "файла", "файлов")}
    </span>
    <Button bind:el={anchor} size="sm" variant="ghost" icon="refresh" aria-expanded={confirm} onclick={() => (confirm = !confirm)}>
      Откатить
    </Button>
  {:else}
    <span class="txt m-fade">Откат выполнен · <span class="x-mono">{data.checkpoint}</span></span>
  {/if}
</div>

<Popover open={confirm} {anchor} placement="bottom-end" width={300} label="Подтверждение отката" onclose={() => (confirm = false)}>
  <div class="pop">
    <p class="q">Файлы вернутся к этой точке, текущее состояние сохранится.</p>
    <div class="acts">
      <Button size="sm" variant="ghost" onclick={() => (confirm = false)}>Отмена</Button>
      <Button size="sm" variant="primary" data-autofocus onclick={() => { confirm = false; onrestore?.(data.checkpoint); }}>
        Откатить
      </Button>
    </div>
  </div>
</Popover>

<style>
  .cp {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-height: 36px;
    padding: 0 var(--space-1) 0 var(--space-3);
    border: 1px dashed var(--border-strong);
    border-radius: var(--radius-md);
    color: var(--text-muted);
    font-size: var(--fs-sm);
    transition: border-color var(--dur-base) var(--ease-standard), background-color var(--dur-base) var(--ease-standard);
  }
  .restored { border-style: solid; border-color: color-mix(in oklab, var(--success) 30%, transparent); background: var(--success-soft); padding-right: var(--space-3); }
  .ic { display: inline-flex; }
  .restored .ic { color: var(--success); }
  .txt { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .x-mono { font: 500 var(--fs-xs) / 1 var(--font-mono); color: var(--text); }
  .pop { padding: var(--space-3); }
  .q { margin: 0 0 var(--space-3); font-size: var(--fs-sm); line-height: var(--lh-body); }
  .acts { display: flex; justify-content: flex-end; gap: var(--space-2); }
</style>
