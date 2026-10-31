<script lang="ts">
  // a confirmation popover for destructive actions: one sentence, "Отмена" and the action itself
  import Button from "./Button.svelte";
  import Popover from "./Popover.svelte";

  interface Props {
    open: boolean;
    anchor: HTMLElement | null | undefined;
    text: string;
    action: string; // "Удалить"
    danger?: boolean;
    placement?: "bottom-start" | "bottom-end" | "top-start" | "top-end";
    onconfirm: () => void;
    onclose: () => void;
  }
  let { open, anchor, text, action, danger = true, placement = "bottom-end", onconfirm, onclose }: Props = $props();
</script>

<Popover {open} {anchor} {placement} width={280} role="dialog" label={action} {onclose}>
  <div class="cf">
    <p class="t">{text}</p>
    <div class="acts">
      <Button size="sm" variant="ghost" onclick={onclose}>Отмена</Button>
      <Button size="sm" variant={danger ? "danger" : "primary"} data-autofocus onclick={() => { onclose(); onconfirm(); }}>{action}</Button>
    </div>
  </div>
</Popover>

<style>
  .cf { padding: var(--space-3); }
  .t { margin: 0 0 var(--space-3); font-size: var(--fs-sm); line-height: var(--lh-body); }
  .acts { display: flex; justify-content: flex-end; gap: var(--space-2); }
</style>
