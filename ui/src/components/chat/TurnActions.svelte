<script lang="ts">
  // the buttons under an answer: copy its text as markdown, and on the last answer send the last message again
  import CopyButton from "../kit/CopyButton.svelte";
  import IconButton from "../kit/IconButton.svelte";

  interface Props {
    text: string;
    // without it there is no retry button
    onretry?: () => void;
  }
  let { text, onretry }: Props = $props();
</script>

{#if text}<CopyButton {text} label="Копировать ответ" compact />{/if}
{#if onretry}<IconButton icon="refresh" label="Повторить последнее сообщение" onclick={onretry} />{/if}
