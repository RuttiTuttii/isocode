<script lang="ts">
  // a calm dead end for anyone who is not an admin
  import Button from "../kit/Button.svelte";
  import EmptyState from "../kit/EmptyState.svelte";

  let { onback }: { onback: () => void } = $props();
</script>

<div class="deny">
  <EmptyState icon="lock" title="Раздел для администраторов" text="Здесь управляют пользователями и обращениями шлюза. Если доступ нужен по работе, попроси администратора выдать роль admin.">
    {#snippet action()}<Button icon="arrow-left" onclick={onback}>Вернуться</Button>{/snippet}
  </EmptyState>
</div>

<style>
  .deny { display: grid; place-items: center; min-height: 360px; }
</style>
