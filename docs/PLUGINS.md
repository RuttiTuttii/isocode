# плагины и маркетплейсы

> статус: работает как `harness plugin`. проверено на локальных git-репозиториях и на копии форматов из `~/.claude/plugins`, против настоящего GitHub и реальных маркетплейсов не гонялось. из плагина берутся скиллы, команды и mcp-серверы. hooks, agents, lsp и output styles пока не используются: `plugin show` пишет про них "not supported yet". плагины из npm и других источников кроме git и путей внутри маркетплейса не ставятся.

плагин это папка с манифестом и набором частей. маркетплейс это git-репозиторий (или локальная папка) со списком плагинов. форматы те же, что у claude code и codex, поэтому маркетплейсы claude code работают как есть.

## что читается

| что | где |
|---|---|
| манифест маркетплейса | `.claude-plugin/marketplace.json`, затем `.agents/plugins/marketplace.json` |
| манифест плагина | `.claude-plugin/plugin.json`, затем `.codex-plugin/plugin.json`. без манифеста плагин работает по имени из маркетплейса |
| скиллы | `skills/*/SKILL.md` и пути из поля `skills` манифеста. имена `плагин:скилл` |
| команды | `commands/*.md` и пути из поля `commands`. вызов `/плагин:команда аргументы` |
| mcp-серверы | `.mcp.json` в корне и поле `mcpServers` манифеста (путь к файлу или записи прямо в манифесте) |

в записях mcp-серверов `${CLAUDE_PLUGIN_ROOT}` и `${PLUGIN_ROOT}` заменяются папкой установки плагина. имя сервера приводится к `[A-Za-z0-9_-]{1,40}` и получает префикс плагина: плагин `demo` с сервером `tools` даёт `demo-tools`. другие переменные (`${TOKEN}`) остаются как есть, их раскрывает загрузчик mcp.json из окружения.

источники плагина в маркетплейсе:

| источник | пример |
|---|---|
| путь внутри маркетплейса | `"./plugins/x"` или `{"source": "local", "path": "./plugins/x"}` |
| github | `{"source": "github", "repo": "owner/repo", "ref": "v1", "sha": "..."}` |
| git | `{"source": "url"` или `"git", "url": "...", "ref": "...", "sha": "..."}` |
| папка в git-репозитории | `{"source": "git-subdir", "url": "...", "path": "plugins/x", "sha": "..."}` |
| остальное (npm и т.д.) | не ставится, `plugin list --available` показывает `supported: false` и причину |

## команды

```bash
# добавить маркетплейс: owner/repo, git url или локальная папка (папка регистрируется на месте, не копируется)
harness plugin marketplace add anthropics/claude-plugins-official
# зарегистрированные маркетплейсы
harness plugin marketplace list
# обновить один или все (git clone заново, локальные папки пропускаются)
harness plugin marketplace update
# забыть маркетплейс и удалить его клон
harness plugin marketplace remove NAME
# что предлагают маркетплейсы
harness plugin list --available
# установить, плагин выключен
harness plugin install frontend-design@claude-plugins-official
# установить и сразу включить
harness plugin install frontend-design@claude-plugins-official --enable
# включить, выключить, что внутри, удалить
harness plugin enable frontend-design@claude-plugins-official
harness plugin disable frontend-design@claude-plugins-official
harness plugin show frontend-design@claude-plugins-official
harness plugin uninstall frontend-design@claude-plugins-official
# перенести маркетплейсы из claude code (плагины и включение по флагам)
harness plugin import claude --with-plugins --dry-run
```

`plugin import claude` читает `~/.claude/plugins/known_marketplaces.json`, `installed_plugins.json` и `enabledPlugins` из `~/.claude/settings.json` (корень переопределяется `HARNESS_CLAUDE_HOME`). маркетплейсы клонируются заново в нашу папку, в `~/.claude` ничего не пишется. с `--with-plugins` ставятся только плагины, включённые в claude code; они остаются выключенными, пока не передан `--enable`.

## где что лежит

```
$HARNESS_HOME/plugins/
  known_marketplaces.json         имя -> source, installLocation, lastUpdated, commit
  installed_plugins.json          имя@маркетплейс -> version, commit, installPath, enabled
  marketplaces/NAME/              клон маркетплейса
  cache/MARKETPLACE/PLUGIN/VER/   установленная копия, VER это version из манифеста или первые 12 символов коммита
```

при повторной установке старые версии плагина удаляются. состояние пишется атомарно (временный файл и rename).

## безопасность

* установка ничего не запускает: файлы копируются или клонируются, скрипты, hooks и mcp-серверы не стартуют
* `git clone` идёт с `-c core.hooksPath=<null>`, без запросов пароля, с разрешёнными протоколами file, git, http, https, ssh (`ext::` запрещён), без подмодулей. адрес с логином и паролем в сообщениях об ошибках очищается
* пути из манифестов (`skills`, `commands`, `mcpServers`) и из маркетплейса (`./x`, `path`) должны оставаться внутри папки плагина. абсолютные пути, `..` и симлинки, ведущие наружу, отклоняются: установка падает целиком, в кэше ничего не остаётся. путь из манифеста, выходящий наружу, пропускается с предупреждением в `warnings`
* mcp-серверы плагина запускают программы на твоей машине, поэтому установка оставляет плагин выключенным, пока нет `--enable` или `plugin enable`. перед включением смотри `plugin show`: он печатает команду каждого сервера
* имена маркетплейсов и плагинов проверяются (`[A-Za-z0-9._-]`, до 64 символов), они попадают в пути
* скиллы и команды включённого плагина это инструкции для модели от автора плагина. включай то, чему доверяешь

## как это подключено

* скиллы: `harness chat` и `harness skill` добавляют папки включённых плагинов в поиск (id `plugins`, приоритет ниже пользовательских и проектных), см. [SKILLS.md](SKILLS.md)
* команды: `harness chat` добавляет `/плагин:команда` к командам из `commands/`
* mcp: `harness.plugins.plugin_mcp_servers()` возвращает `{имя: запись}` в форме mcp.json claude code. в загрузчик серверов (`mcp/servers.py`) пока не подключено, чат плагинные серверы не стартует

## ограничения

* hooks, agents, lsp-серверы и output styles из плагинов игнорируются
* источник `npm` и неизвестные виды не ставятся
* обновление плагина это повторная `install`, автоматических обновлений и проверки версий нет
* настоящий GitHub и реальные маркетплейсы не проверялись, тесты идут на локальных репозиториях через `file://`
