# отчёт: новые экраны десктопа

> ограничения: компоненты проверены в headless chromium (svelte-check 0/0, vite build проходит, сценарии через CDP), в самом Tauri на WebKitGTK не запускались. `linear()` в `--ease-spring`, `backdrop-filter` и анимация `grid-template-rows` требуют WebKitGTK 2.42+ (уровень Safari 17.2). при `data-motion="reduced"` токены длительностей не сворачиваются (так устроен `motion.css`), гаснут только петли; при `off` и `prefers-reduced-motion` всё сворачивается в 1 мс, проверено. тестов на компоненты нет: в `ui` нет раннера для svelte, `package.json` трогать нельзя.

ветка `feat/ui-desktop`, коммиты от `a952118` до последнего, по одному на группу.

## как открыть галерею

```bash
# в корне worktree: зависимости симлинком, без сети
ln -s /home/eegor/Проекты/isocode/ui/node_modules ui/node_modules
# дев-сервер на своём порту
cd ui && npx vite --port 1431 --host 127.0.0.1
```

адрес `http://127.0.0.1:1431/#/lab`. параметры после `?`: `theme=light|dark`, `motion=full|reduced|off`, `g=kit|chat|composer|context|settings|chats|sort|admin` (группа), `s=normal|loading|empty|error|long|other` (состояние), `p=` подраздел (`memory|skills|mcp|context` у настроек, `users|tickets` у администрирования). адрес обновляется сам, его можно копировать для скриншота. колбэки пишутся в журнал под каждой рамкой.

## файлы

### примитивы `ui/src/components/kit/`

| файл | что |
|---|---|
| `motion.ts` | читает токены в рантайме: `ms()`, `ease()` (cubic-bezier и linear() в js-функцию), svelte-переходы `enter`, `leave`, `fade`, `fold`, `tween()` для счёта, `glide()` (FLIP), `replay()`, `portal`, `HOLD_MS` |
| `kit.css` | общие одноразовые эффекты: `.k-shake` (4px, 280 мс из токенов), `.k-flash` (1,2 с), `.k-fold`, `.k-sr` |
| `focus.ts` | `trapFocus`: Tab внутри слоя, Esc, автофокус `[data-autofocus]`, возврат фокуса |
| `format.ts` | `fmtInt` (`1 720`), `fmtK` (`43,6 тыс.`, `1 млн`), `fmtTok`, `fmtBytes`, `fmtSec`, `fmtDate`, `fmtAgo`, `fmtStamp`, `plural`, `midTrim` |
| `icons.ts`, `Icon.svelte` | 50 иконок на сетке 16px, `ink` рисует штрихом, `toolIcon(tool)` |
| `Button.svelte` | `variant`, `size`, `loading`, `icon`, `iconRight`, `el` (bindable), остальное в `<button>` |
| `IconButton.svelte` | `icon`, `label` (обязателен), `tip: top/bottom/none`, `tone`, `pressed`, `el` |
| `Toggle.svelte` | `checked` (bindable), `label`, `disabled`, `onchange(checked)` |
| `Segmented.svelte` | `options {value,label,count?,icon?}[]`, `value` (bindable), `size`, `label`, `warn`, `full`, `disabled`, `onchange(v)`: вернуть `false`, чтобы не переключать |
| `Tabs.svelte` | `tabs {value,label,badge?}[]`, `value` (bindable), `label`, `id`, `onchange`, сниппет `panel(value)` со сменой слайдом; числовой бейдж считает |
| `Chip.svelte` | `tone`, `icon`, `dashed`, `solid`, `mono`, `size`, `title`, `onclick` (тогда кнопка), `expanded`, `el` |
| `Sheet.svelte` | `open`, `title`, `subtitle`, `width`, `onclose`, `children`, сниппет `actions` |
| `Popover.svelte` | `open`, `anchor`, `placement`, `width`, `gap`, `role`, `label`, `focus`, `id`, `onclose` |
| `Drawer.svelte` | `open`, `title`, `subtitle`, `width` (420), `onclose`, `actions` |
| `Field.svelte` | `kind: input/textarea/select`, `label`, `hint`, `error`, `value` (bindable), `options`, `max` (счётчик), `mono`, `type`, `autofocus`, `onkeydown`, `oninput`, `onchange`, `onblur`, `el` |
| `Collapse.svelte` | `open` (bindable), сниппет `summary` (тогда своя кнопка с шевроном), `ontoggle` |
| `Skeleton.svelte` | `width`, `height`, `radius` |
| `EmptyState.svelte` | `icon`, `title`, `text`, `compact`, сниппет `action` |
| `Notice.svelte` | `tone: info/warn/danger/ok`, `title`, `onclose`, сниппет `action` |
| `Odometer.svelte` | `value`, `from` (счёт с этого числа при появлении), `format`, `dur` |
| `Spinner.svelte` | `size`, `label` |
| `CopyButton.svelte` | `text`, `label`, `compact`, `size`, `oncopy(text)`; копирует через `navigator.clipboard` |
| `Confirm.svelte` | поповер подтверждения: `open`, `anchor`, `text`, `action`, `danger`, `placement`, `onconfirm`, `onclose` (добавлен сверх брифа) |

### блоки чата `ui/src/components/chat/blocks/`

| файл | пропсы и колбэки |
|---|---|
| `ansi.ts` | `parseAnsi(lines)` в прогоны текста с цветом из `--term-*`, `stripAnsi()`; 38/48 (256 и rgb) пропускаются, OSC и прочие CSI выбрасываются |
| `ToolCallRow.svelte` | `data: ToolCallData`, `open` (bindable) |
| `SnippetBlock.svelte` | `data: SnippetData`, `onopen(path)`, `onrefresh(id)` |
| `TodoBlock.svelte` | `data: TodoData` |
| `AskForm.svelte` | `data: AskData`, `onsubmit(answers)`, `onskip()` |
| `MemoryChip.svelte` | `data: MemoryChipData`, `onedit(id)`, `onremove(id)` |
| `MemorySource.svelte` | чип источника и области, общий для чата и настроек: `source`, `scope?` |
| `SkillChip.svelte` | `data: SkillChipData` |
| `CheckpointChip.svelte` | `data: CheckpointChipData`, `onrestore(checkpoint)` |
| `CompactionNotice.svelte` | `data: CompactionNoticeData` |
| `JobBlock.svelte` | `data: JobData`, `onkill(job)` |

ошибка истории это `kit/Notice` с `tone="danger"`, отдельного файла нет.

### поле ввода `ui/src/components/chat/composer/`

| файл | пропсы и колбэки |
|---|---|
| `SlashPalette.svelte` | `items`, `query`, `open`, `anchor` (карточка ввода), `id` (`slash-palette`), `onpick(item)`, `onclose()`; методы `key(e): boolean`, `activeId()` |
| `MentionPicker.svelte` | `items`, `query`, `open`, `anchor`, `id` (`mention-picker`), `onpick(item)`, `onclose()`; методы `key(e)`, `activeId()` |
| `Palette.svelte`, `palette.ts` | общий список обеих палитр, `splitMatch()` для подсветки |
| `FileChips.svelte` | `paths`, `onremove(path)` |
| `ModeSwitch.svelte` | `mode: RunMode`, `onchange(mode)`, `disabled`; сам значение не меняет |

### контекст `ui/src/components/context/`

| файл | пропсы и колбэки |
|---|---|
| `ContextPopover.svelte` | `report`, `compacting`, `open`, `anchor` (кольцо), `onclose()`, `oncompact(focus: string)` (пустая строка без фокуса) |
| `CompactPlaque.svelte` | `open`, `models`, `current`, `onchoose(model: string \| null)` |

### настройки `ui/src/components/settings/panels/`

| файл | пропсы и колбэки |
|---|---|
| `Section.svelte`, `Card.svelte`, `Row.svelte` | оболочка раздела, карточка, ряд «название слева, контрол справа» |
| `MemoryPanel.svelte` | `entries`, `loading`, `error`, `saveError`, `scope` (bindable), `onadd(scope, text)`, `onedit(id, text)`, `ontoggle(id, enabled)`, `onremove(id)`, `onopensource(entry)` |
| `MemoryRow.svelte` | ряд записи с правкой на месте (внутренний для `MemoryPanel`) |
| `SkillsPanel.svelte` | `skills`, `loading`, `error`, `detail`, `checking`, `ontoggle(name, enabled)`, `onopen(name)`, `onclose()`, `oncheck()` |
| `McpPanel.svelte` | `servers`, `loading`, `error`, `checking` (имя, `"*"` или `null`), `saveError`, `ontoggle(name, enabled)`, `oncheck(name \| null)`, `onremove(name)`, `onadd(spec)` |
| `shell.ts` | `splitArgs()` и `joinArgs()` для строки аргументов MCP |
| `ContextPanel.svelte` | `value`, `models`, `onchange(next)` |
| `ChatsPanel.svelte` | всё от `ChatHistory` плюс `saving` (false даёт плашку «сохранение выключено») |

### история чатов `ui/src/components/chats/`

| файл | пропсы и колбэки |
|---|---|
| `ChatHistory.svelte` | `chats`, `hits`, `query` (bindable), `lines`, `opened`, `loading`, `error`, `onsearch(q)`, `onopen(id, from?)`, `onremove(id)` |

### сортировка

| файл | пропсы и колбэки |
|---|---|
| `ui/src/components/search/SortMenu.svelte` | `value: TaskSort`, `onchange(next)` |

### администрирование `ui/src/components/admin/`

| файл | пропсы и колбэки |
|---|---|
| `AdminPanel.svelte` | `tab` (bindable); пользователи: `users`, `meId`, `usersLoading`, `usersError`, `busy`, `rowError`, `onrole`, `ondisable`, `onreset`, `temp`, `ontempclose`; обращения: `tickets`, `counts`, `status`, `kind`, `sort` (все три bindable), `selected`, `ticketsLoading`, `ticketsError`, `hasMore`, `sending`, `now`, `onselect`, `onmore`, `onstatus`, `oncomment`, `onresetfor`, `onclose` |
| `AdminAccessDenied.svelte` | `onback()` |
| `AdminUsers.svelte` | `users`, `meId`, `loading`, `error`, `busy`, `rowError`, `onrole(id, role)`, `ondisable(id, disabled)`, `onreset(id)` |
| `TempPasswordSheet.svelte` | `open`, `login`, `password`, `onclose()` |
| `AdminTickets.svelte` | `tickets`, `counts`, `status`, `kind`, `sort` (bindable), `selected`, `loading`, `error`, `hasMore`, `sending`, `now`, `onselect(id)`, `onmore()`, `onstatus(id, status)`, `oncomment(id, body)`, `onresetfor(login)`, `onclose()` |

### галерея `ui/src/components/lab/`

| файл | что |
|---|---|
| `Lab.svelte` | группы слева, тема, анимации и состояние сверху, параметры в адресе |
| `Frame.svelte` | рамка-место (колонка чата 760px с плиткой агента, настройки 880px, поле ввода) и журнал колбэков |
| `fixtures.ts` | данные и крайние случаи: логин 40 символов, путь 120, сниппет 2 000 строк с ANSI, 100 скиллов, ошибка сервера 600 символов, чат 500 строк, запись памяти 500 символов, пустые списки, 1 000 пользователей |
| `demos/*.svelte`, `demos/panel.ts` | по демо на группу, колбэки меняют фикстуры, чтобы были видны переходы |

## отклонения от брифа

* **колбэки сохранения могут вернуть `false`.** `MemoryPanel.onadd/onedit`, `McpPanel.onadd`, `AdminTickets.oncomment` возвращают `boolean | void | Promise<boolean | void>`. `false` оставляет лист или редактор открытым, текст отказа ядра идёт в `saveError` дословно. иначе компонент не знает, закрываться ли.
* **лишние пропсы состояния:** `saveError` (память, MCP), `checking` (скиллы, MCP), `rowError` (пользователи, для встряски ряда), `sending` и `now` (обращения), `saving` (чаты), `scope` (память, bindable), `open/anchor/onclose/oncompact` у `ContextPopover`, `open/anchor/onclose` у палитр. без них нельзя нарисовать загрузку, ошибку ряда и поповер.
* **`AdminPanel`:** совпадающие имена получили префикс: `usersLoading/usersError`, `ticketsLoading/ticketsError`. временный пароль показывает сам по `temp: {login, password} | null` и `ontempclose`.
* **`CompactPlaque.onchoose("")`** для «Как в чате»: пустая строка совпадает с `ContextSettings.compactModel = ""` (как в чате). `null` только у Esc и «Не сейчас».
* **`SnippetBlock.onrefresh(id)`** получает id сниппета.
* **палитры не держат фокус.** textarea остаётся в фокусе, её `keydown` надо передать в `palette.key(e)` (вернёт `true`, если клавиша съедена), `aria-activedescendant` брать из `activeId()`, `aria-controls` это `id` палитры. пример в `lab/demos/ComposerDemo.svelte`.
* **`ModeSwitch` и `Segmented` управляемые:** значение берётся только из пропса, `onchange` вызывается после подтверждения, сам контрол не переключается.
* **сортировка:** вместо символов `↑`/`↓` стрелка-иконка, она поворачивается на пружине.
* **классы:** глобальные стили приложения задают `.ok`, `.warn`, `.seg`, `.hint`, `.glyph` и ещё около 80 простых имён, они протекали в новые компоненты. совпадающие имена получили префикс `x-`, модификаторы короткие префиксы (`v-`, `z-`, `tn-`, `ms-`, `cs-`, `d-`).
* **поповер внутри листа** поднимается на `calc(var(--z-modal) + 1)`, иначе он под листом.
* **задержки, а не анимации, заданы числом:** `HOLD_MS = 1600` (сколько держится «Скопировано»), debounce поиска 250 мс по брифу, остаток сниппета грузится чанками по 300 строк за кадр.

## что не сделано и известные места

* в Tauri не проверено, только chromium.
* скриншоты просмотрены выборочно: обычное, длинные данные и ошибка для чата, настроек, контекста, администрирования, поля ввода в обеих темах. перекрытий не нашёл, но полного прохода 8 групп x 6 состояний x 2 темы нет.
* `SnippetBlock` в свёрнутом виде считает 12 строк по 20px; длинные строки переносятся, тогда видно меньше 12. развёрнутый сниппет прокручивается внутри 480px.
* таблетка `Segmented` и подчёркивание `Tabs` едут через `translateX + scaleX` (FLIP): пока идёт анимация, радиус таблетки чуть искажается.
* у `AdminUsers` окно рендера заменено пагинацией «Показать ещё» по 100.
* в `kit/` повторены сущности, которые уже есть в `components/ui/` (`Collapse`, `Segmented`, `Toggle`, `Odometer`): код существующих читать было нельзя.
* `ui/node_modules` (симлинк) удалён перед сдачей, чтобы `git status` был чистым; для галереи его надо создать заново.

## вопросы

1. `password_reset` от анонима: `TicketRow.login` пустой. кнопка берёт логин из `login`, иначе из `meta.login`, иначе из `contact`. откуда ядро на самом деле отдаёт заявленный логин?
2. формат строк читаемой записи чата: я разбираю `user: …`, `assistant: …`, `tool имя: …` в начале сообщения, остальные строки считаю продолжением. если формат другой, поправь регулярку в `ChatHistory.svelte` (`parsed`).
3. `data-motion="reduced"` должен сворачивать длительности, как написано в брифе, или только гасить петли, как сейчас в `motion.css`?
4. `ContextReportData.segments` может прийти больше шести? цвета идут по кругу, шестой смешан из `--mark-info` и `--mark-ok`, потому что `--mark-err` почти не отличается от акцента.
5. `CopyButton` копирует через `navigator.clipboard`; если в Tauri нужен плагин буфера обмена, `CopyButton` надо научить брать функцию копирования снаружи.
