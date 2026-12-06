# third party notices

код и детали протоколов, взятые из других проектов. у каждого проекта свой раздел.

## microsoft/freehand

* проект: FreeHand
* url: https://github.com/microsoft/FreeHand
* лицензия: MIT, Copyright (c) Microsoft Corporation
* где: `src/harness/chatgpt_auth.py` (вход через ChatGPT: хранилище, pkce, обновление и отзыв токенов, список моделей, по `src/freehand/runtime/auth.py`), `src/harness/providers/responses.py` (responses api поверх server-sent events, по `src/freehand/runtime/providers.py`)

```
MIT License

Copyright (c) Microsoft Corporation.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## openai/codex

* проект: openai/codex
* url: https://github.com/openai/codex
* лицензия: Apache-2.0
* где: `src/harness/plugins.py` (расположение манифестов маркетплейса и плагина, виды источников плагинов по `codex-rs/core-plugins/src/{marketplace.rs,manifest.rs,loader.rs,marketplace_add.rs}`). код не копировался, из исходников взяты только форматы и правила
