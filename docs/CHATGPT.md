# вход через chatgpt

> ограничения: поток входа и запросы к `api.openai.com/v1/responses` не проверены на живом сервисе openai, только на локальных заглушках (`tests/test_chatgpt_auth.py`, `tests/test_responses_adapter.py`). протокол взят из документации openai для локальных приложений с открытым кодом (developers.openai.com/siwc/token-sharing-open-source) и из реализации microsoft/FreeHand (MIT). условия, лимиты и список моделей определяет openai и они могут измениться.

провайдер `chatgpt` даёт модели от openai без api-ключа: запросы идут по подписке пользователя на chatgpt и расходуют её лимиты. приложение регистрируется у openai под своим именем (`IsoCode`), клиентский id Codex CLI не используется и `chatgpt.com/backend-api` не вызывается.

## как войти

```bash
# откроет браузер и напечатает ссылку в stderr
harness chatgpt login --json
# только напечатать ссылку, браузер не трогать
harness chatgpt login --no-browser
# другой порт loopback, если 1455 занят чем-то своим
harness chatgpt login --port 1456
```

что происходит:

```
harness ---> браузер: auth.openai.com/api/accounts/authorize (PKCE S256, state, nonce)
браузер ---> http://127.0.0.1:1455/auth/callback?code=...&state=...&client_id=...
harness ---> auth.openai.com/api/accounts/oauth/token (code + verifier)
harness: проверка id token (iss, aud, exp, nonce, sub), запись токенов, запись провайдера chatgpt в config.yaml
```

* первый вход идёт с `client_id=dynamic_agent_client`, openai возвращает выданный client id, он сохраняется и используется при всех следующих входах и обновлениях
* scope: `openid profile email offline_access resource.invoke chatgpt.tokens.use.direct`, resource `https://api.openai.com/v1`
* порт по умолчанию 1455; если он занят, берётся свободный, меняется только порт
* ждём браузер `--timeout` секунд (600 по умолчанию)
* вход под другим аккаунтом поверх сохранённого отклоняется: сначала `harness chatgpt logout`

после входа в `config.yaml` появляется провайдер `chatgpt` (`protocol_type: chatgpt`, `base_url: https://api.openai.com/v1`, ключа нет). остальные провайдеры не выключаются; новая запись идёт последней, `--primary` ставит её первой. модель по умолчанию это `--model` или первая из списка аккаунта.

## команды

```bash
# вошли ли, почта, флаг plan_usage, срок access token; токены не печатаются
harness chatgpt status --json
# модели, которые аккаунту разрешены
harness chatgpt models --json
# отозвать refresh token и стереть токены
harness chatgpt logout --json
```

контракт json: [API_CONTRACT.md](API_CONTRACT.md), раздел chatgpt.

## где лежат токены

* `$HARNESS_HOME/chatgpt_auth.json` (по умолчанию `~/.harness`), режим 0600, запись атомарная (временный файл и rename)
* `$HARNESS_HOME/chatgpt_host_id`: стабильный id установки (`urn:uuid:...`), уходит в запрос входа как `ext_agent_host_id`
* `$HARNESS_HOME/chatgpt_auth.lock`: блокировка на время обновления, refresh token ротируется, и два процесса не должны тратить один и тот же. на windows блокировки нет
* токены не попадают в config.yaml, secrets.env, stdout, stderr и тексты ошибок

access token обновляется за 300 секунд до истечения. если сервер ответил на запрос 401, адаптер один раз принудительно обновляет токен и повторяет запрос. терминальные ошибки обновления (`invalid_grant`, `refresh_token_reused`, `refresh_token_expired` и похожие) стирают токены: нужен новый `harness chatgpt login`, выданный client id сохраняется.

## лимиты по подписке

токен с scope `chatgpt.tokens.use.direct` расходует лимиты плана chatgpt пользователя (страница использования: https://chatgpt.com/settings/usage). если scope не выдан, `plan_usage` в `status` и в ответе `login` равен false, и запросы на лимиты плана не рассчитывай. при исчерпании лимита сервис отвечает 429, шлюз переходит на `fallback` провайдера, если он задан.

## как это ходит по проводу

адаптер `ResponsesAdapter` (`src/harness/providers/responses.py`), `POST {base_url}/responses`:

* стриминг обязателен, ответ читается как server-sent events и собирается в один ответ из событий `response.output_item.done` и `response.completed`
* `store: false`, `max_output_tokens` не отправляется при входе через chatgpt (сервис его отклоняет); с обычным ключом (`openai-responses`) отправляется
* `temperature` не отправляется: reasoning-модели её отклоняют
* системные сообщения в начале истории идут в `instructions`, остальные как `developer`; вызовы инструментов как `function_call`, результаты как `function_call_output`; схемы как `{"type":"function","name","description","parameters"}`
* нативные вызовы инструментов включены: `harness chat --tools auto` выбирает native для `chatgpt` и `openai-responses`
* в ответе: usage `input_tokens` и `output_tokens`, вызовы функций с невалидным json в аргументах получают поле `error`, цикл чата возвращает его модели

## протоколы в config.yaml

| `protocol_type` | адрес | ключ |
|---|---|---|
| `openai-responses` | корень api вместе с версией, например `https://api.openai.com/v1` (голый хост получит `/v1`) | статический, как у остальных |
| `chatgpt` | `https://api.openai.com/v1` | нет, токен из `chatgpt_auth.json` |

`harness models list`, `provider test` и `doctor` понимают оба протокола. список моделей для плана приходит как `{"models": [{slug, display_name, visibility}]}`, показываются только `visibility: list`. встроенные подсказки (`gpt-5`, `gpt-5-mini`) показываются, только если сервер не вернул список, и названы по памяти, не по проверке.

## что не проверено на живом сервисе

* регистрация `dynamic_agent_client`, обмен кода, обновление с ротацией и отзыв против настоящего `auth.openai.com`
* реальный `/responses` с токеном плана: форма тела, обязательность `instructions`, заголовок `session_id` (в FreeHand он включает кэш префикса, у нас не измерялся), список моделей и `visibility`
* поведение на тарифах и в рабочих пространствах без права на прямое использование токенов
* вход на windows и macos, вызов из собранного tauri
* ui для входа не сделан

## для ui

кнопка «Войти через ChatGPT»: `harness chatgpt login --json [--root R --config C]`. процесс сам открывает браузер и висит до завершения входа (до `--timeout`), stdout в конце одна строка json, ссылка входа печатается в stderr. состояние: `harness chatgpt status --json`, выход: `harness chatgpt logout --json`.
