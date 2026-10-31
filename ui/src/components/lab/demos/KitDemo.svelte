<script lang="ts">
  // the primitives in every variant; state "loading" spins the buttons, "error" shows field errors, "long" stresses labels
  import Button from "../../kit/Button.svelte";
  import Chip from "../../kit/Chip.svelte";
  import Collapse from "../../kit/Collapse.svelte";
  import CopyButton from "../../kit/CopyButton.svelte";
  import Drawer from "../../kit/Drawer.svelte";
  import EmptyState from "../../kit/EmptyState.svelte";
  import Field from "../../kit/Field.svelte";
  import IconButton from "../../kit/IconButton.svelte";
  import Notice from "../../kit/Notice.svelte";
  import Odometer from "../../kit/Odometer.svelte";
  import Popover from "../../kit/Popover.svelte";
  import Segmented from "../../kit/Segmented.svelte";
  import Sheet from "../../kit/Sheet.svelte";
  import Skeleton from "../../kit/Skeleton.svelte";
  import Spinner from "../../kit/Spinner.svelte";
  import Tabs from "../../kit/Tabs.svelte";
  import Toggle from "../../kit/Toggle.svelte";
  import { fmtK } from "../../kit/format";
  import Frame from "../Frame.svelte";
  import { LONG_LOGIN, LONG_PATH, type DemoState } from "../fixtures";

  let { st }: { st: DemoState } = $props();

  const loading = $derived(st === "loading");
  const long = $derived(st === "long");

  let on = $state(true);
  let off = $state(false);
  let seg = $state("project");
  let tab = $state("users");
  let sheet = $state(false);
  let drawer = $state(false);
  let pop = $state(false);
  let anchor: HTMLButtonElement | null = $state(null);
  let open = $state(false);
  let num = $state(43_600);
  let name = $state("");
  let notes = $state("");
  let pick = $state("a");
  let notices = $state<("info" | "warn" | "danger" | "ok")[]>(["info", "warn", "danger", "ok"]);
</script>

<div class="grid">
  <Frame title="Кнопки" note="default, primary, accent, danger, ghost; sm 28 и md 32; loading не меняет ширину">
    {#snippet children(log)}
      <div class="row">
        <Button {loading} onclick={() => log("click", "default")}>{long ? "Проверить все серверы и скиллы" : "Проверить"}</Button>
        <Button variant="primary" icon="plus" {loading} onclick={() => log("click", "primary")}>Добавить сервер</Button>
        <Button variant="accent" {loading} onclick={() => log("click", "accent")}>Выбрать и сжать</Button>
        <Button variant="danger" icon="trash" onclick={() => log("click", "danger")}>Удалить</Button>
        <Button variant="ghost" onclick={() => log("click", "ghost")}>Решай сам</Button>
        <Button disabled>Недоступно</Button>
      </div>
      <div class="row">
        <Button size="sm" {loading}>Маленькая</Button>
        <Button size="sm" variant="primary" iconRight="arrow-right">Дальше</Button>
        <Button size="sm" variant="ghost" icon="refresh">Повторить</Button>
        <IconButton icon="pencil" label="Править" onclick={() => log("click", "pencil")} />
        <IconButton icon="trash" label="Удалить" tone="danger" />
        <IconButton icon="more" label="Ещё действия" tip="bottom" />
        <IconButton icon="copy" label="Недоступно" disabled />
        <CopyButton text="chat:1a2b3c4d" oncopy={(t) => log("oncopy", t)} />
        <CopyButton text="chat:1a2b3c4d" compact />
      </div>
    {/snippet}
  </Frame>

  <Frame title="Переключатели и сегменты">
    {#snippet children(log)}
      <div class="row">
        <Toggle label="Сохранять чаты" bind:checked={on} onchange={(v) => log("onchange", v)} />
        <Toggle label="Автоматическое сжатие" bind:checked={off} />
        <Toggle label="Недоступно" checked disabled />
      </div>
      <div class="row">
        <Segmented
          label="Область"
          bind:value={seg}
          onchange={(v) => log("onchange", v)}
          options={[
            { value: "global", label: "Глобальная", count: 4 },
            { value: "project", label: long ? "Проект isocode-monorepo-very-long" : "Проект", count: 7 }
          ]}
        />
        <Segmented
          label="Порядок"
          size="sm"
          value="asc"
          options={[{ value: "asc", label: "По возрастанию" }, { value: "desc", label: "По убыванию" }]}
        />
        <Segmented
          label="Режим"
          size="sm"
          value="direct"
          warn
          options={[{ value: "strict", label: "Изоляция", icon: "shield" }, { value: "direct", label: "Локально", icon: "terminal" }]}
        />
      </div>
    {/snippet}
  </Frame>

  <Frame title="Вкладки" note="подчёркивание переезжает, содержимое уходит влево и приходит справа">
    {#snippet children(log)}
      <Tabs
        label="Разделы"
        bind:value={tab}
        onchange={(v) => log("onchange", v)}
        tabs={[{ value: "users", label: "Пользователи" }, { value: "tickets", label: "Обращения", badge: 3 }, { value: "log", label: "Журнал" }]}
      >
        {#snippet panel(v)}
          <p class="pane">
            {v === "users" ? "Список пользователей." : v === "tickets" ? "Три открытых обращения ждут ответа." : "Журнал входов за неделю."}
          </p>
        {/snippet}
      </Tabs>
    {/snippet}
  </Frame>

  <Frame title="Чипы">
    {#snippet children()}
      <div class="row">
        <Chip>нейтральный</Chip>
        <Chip tone="accent" solid icon="quote">твои слова</Chip>
        <Chip tone="accent" dashed>вывод агента</Chip>
        <Chip tone="ok" icon="check">включён</Chip>
        <Chip tone="warn">только вручную</Chip>
        <Chip tone="danger">Заблокирован</Chip>
        <Chip tone="info" size="md">перекрыт другим</Chip>
        <Chip mono>src/app.py:40-60</Chip>
        <span class="narrow"><Chip mono>{LONG_PATH}</Chip></span>
      </div>
    {/snippet}
  </Frame>

  <Frame title="Поля" note="state «Ошибка» показывает ошибки, поле встряхивается один раз">
    {#snippet children()}
      <div class="fields">
        <Field label="Имя сервера" placeholder="rea" bind:value={name} error={st === "error" ? "Только латиница, цифры, _ и -, до 40 символов" : null} hint="Так сервер будет виден модели" />
        <Field label="Модель для резюме" kind="select" bind:value={pick} options={[{ value: "a", label: "Как в чате" }, { value: "b", label: "deepseek/deepseek-v4.1-flash" }]} />
        <Field label="Запись" kind="textarea" bind:value={notes} max={500} placeholder="Например: отвечай по-русски" error={st === "error" ? "Запись пустая" : null} />
        <Field label="Логин" mono value={long ? LONG_LOGIN : "admin"} />
      </div>
    {/snippet}
  </Frame>

  <Frame title="Слои" note="лист, поповер, боковая панель; Esc закрывает, фокус возвращается">
    {#snippet children(log)}
      <div class="row">
        <Button onclick={() => (sheet = true)}>Открыть лист</Button>
        <Button bind:el={anchor} onclick={() => (pop = !pop)} aria-expanded={pop}>Поповер</Button>
        <Button onclick={() => (drawer = true)}>Боковая панель</Button>
      </div>
      <Sheet open={sheet} title="Добавить запись" subtitle="Запись попадёт в каждый запрос" onclose={() => (sheet = false)}>
        <Segmented label="Область" value="global" options={[{ value: "global", label: "Глобальная" }, { value: "project", label: "Проект" }]} />
        <Field label="Текст" kind="textarea" max={500} autofocus />
        <p class="pane">Секреты и ключи сюда не попадают.</p>
        {#snippet actions()}
          <Button variant="ghost" onclick={() => (sheet = false)}>Отмена</Button>
          <Button variant="primary" onclick={() => { log("save"); sheet = false; }}>Сохранить</Button>
        {/snippet}
      </Sheet>
      <Popover open={pop} {anchor} onclose={() => (pop = false)} width={280} label="Пример поповера">
        <div class="popbody">
          <p class="pane">Файлы вернутся к этой точке, текущее состояние сохранится.</p>
          <div class="row end">
            <Button size="sm" variant="ghost" onclick={() => (pop = false)}>Отмена</Button>
            <Button size="sm" variant="primary" onclick={() => { log("confirm"); pop = false; }}>Откатить</Button>
          </div>
        </div>
      </Popover>
      <Drawer open={drawer} title="pdf-tools" subtitle="~/.harness/skills/pdf-tools/SKILL.md" onclose={() => (drawer = false)}>
        <pre class="x-mono">---
name: pdf-tools
description: Extract text and tables from PDF files.
---
# pdf tools</pre>
      </Drawer>
    {/snippet}
  </Frame>

  <Frame title="Сворачивание, числа, ожидание">
    {#snippet children()}
      <Collapse bind:open>
        {#snippet summary()}<span class="sum">Что сюда попадает</span>{/snippet}
        <p class="pane">Как ты хочешь общаться, язык, инструменты, роль и опыт.</p>
      </Collapse>
      <div class="row">
        <span class="big"><Odometer value={num} format={fmtK} /></span>
        <Button size="sm" onclick={() => (num = num > 40_000 ? 12_300 : 43_600)}>Пересчитать</Button>
        <Spinner />
        <Spinner size={18} label="Загрузка" />
      </div>
      <div class="sk">
        <Skeleton width="40%" height="14px" />
        <Skeleton height="10px" />
        <Skeleton width="70%" height="10px" />
      </div>
    {/snippet}
  </Frame>

  <Frame title="Уведомления и пусто">
    {#snippet children(log)}
      <div class="col">
        {#each notices as tone (tone)}
          <Notice {tone} onclose={() => { notices = notices.filter((t) => t !== tone); log("onclose", tone); }}>
            {tone === "danger" ? "Сервер не отвечает. Проверь команду запуска" : tone === "warn" ? "Файл изменился после показа" : tone === "ok" ? "Скиллы проверены, ошибок нет" : "Оценка: символы / 4"}
          </Notice>
        {/each}
      </div>
      <EmptyState icon="comment" title="Чатов пока нет" text="Новые чаты появятся здесь, когда ты начнёшь задачу." />
    {/snippet}
  </Frame>
</div>

<style>
  .grid { display: flex; flex-direction: column; gap: var(--space-6); max-width: 980px; }
  .row { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); margin-bottom: var(--space-3); }
  .row:last-child { margin-bottom: 0; }
  .end { justify-content: flex-end; margin: 0; }
  .col { display: flex; flex-direction: column; gap: var(--space-2); }
  .fields { display: grid; grid-template-columns: 1fr 1fr; gap: var(--space-4); }
  .pane { margin: var(--space-3) 0 0; color: var(--text-muted); font-size: var(--fs-sm); }
  .popbody { padding: var(--space-3); }
  .popbody .pane { margin: 0 0 var(--space-3); color: var(--text); }
  .sum { font-weight: 600; font-size: var(--fs-sm); }
  .big { font: 400 var(--fs-2xl) / 1 var(--font-display); }
  :global(.fold) + .row { margin-top: var(--space-3); }
  .sk { display: flex; flex-direction: column; gap: var(--space-2); max-width: 420px; margin-top: var(--space-3); }
  .narrow { max-width: 260px; display: inline-flex; min-width: 0; }
  .x-mono { margin: 0; font: 400 var(--fs-xs) / var(--lh-body) var(--font-mono); white-space: pre-wrap; }
</style>
