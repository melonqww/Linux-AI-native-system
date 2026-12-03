# Public Page Reader API v1

**Состояние:** реализовано 2026-11-29; отдельный поток в настройках GNOME-панели.

Все методы доступны только через authenticated Unix IPC. Loopback HTTP даёт
`403 secure_transport_required`. Нужны включённый module capability
`browser.page.read`, пользовательский opt-in и core R0 policy с разрешением
`browser.read-public-page`. Существующее открытие URL в браузере не меняется.

## Настройки

`POST /v1/web/settings`, body `{}` читает настройку, `{"enabled":true}` меняет её.
Ответ содержит `schema_version:1`, `enabled`, `available`, `model_available`,
`limits` и `limitations`. По умолчанию чтение выключено. `model_available`
указывает наличие настроенной модельной цепочки; реальная готовность проверяется
перед вопросом. Настройка хранится рядом с памятью в sidecar `.web.sqlite3`.
Изменение настройки удаляет сохранённые источники и инвалидирует старые запросы.

## Чтение

`POST /v1/web/read`, body `{"url":"https://example.org/"}` возвращает:

```json
{
  "schema_version": 1,
  "source_id": "6f02d873-30af-4e92-a39a-e45953902c6b",
  "requested_url": "https://example.org/",
  "final_url": "https://example.org/",
  "title": "Example Domain",
  "text": "Example page text.",
  "truncated": false,
  "partial": false,
  "limitations": []
}
```

Пример условный. Поддерживаются публичные HTTP(S) HTML/plain-text страницы без
учётных данных. Transport проверяет все DNS-ответы и redirects, подключается к
проверенному публичному IP, сохраняет TLS hostname verification. Loopback,
private/link-local/metadata адреса, небезопасные URL и переходы к ним запрещены.
Environment proxy, browser cookies и JS не используются. Прокси-сети, где прямые
соединения запрещены, могут возвращать сетевую ошибку.

Стандартные границы reader: 10 секунд, 4 redirects, 512 KiB wire/decompressed,
24 000 символов текста, 500 символов title. Runtime дополнительно ограничивает
текст 24 000 UTF-8 bytes и размер JSON body 48 000 bytes для IPC frame 64 KiB.
Сокращённый источник отмечается `partial`/`truncated`; пустая или JS-only страница
даёт ошибку, а не выдуманный текст. Одновременно разрешены два fetch-запроса.

Источники привязаны к principal, действуют 24 часа, сохраняются локально, общий
лимит — 64. TTL ограничивает доступ: физическая очистка просроченных записей
выполняется при последующем успешном чтении или изменении настройки. Сохранённые
URL/текст не помещаются в Task Ledger или диагностические события.

## Вопрос по источнику

`POST /v1/web/ask`:

```json
{"source_id":"6f02d873-30af-4e92-a39a-e45953902c6b","text":"What is this page about?"}
```

Ответ: `schema_version`, `source_id`, `answer`, `source_url`, `title`,
`source_truncated`, `answer_truncated`, `evidence`, `citations`, `citation_warning`,
`selection_method`. Вопрос ограничен 2000 символами; модель получает до 6000
символов контекста вместе с заголовками фрагментов. Отбор идёт по вопросу из всего
сохранённого текста страницы, не только его начала. Для коротких источников,
помещающихся в лимиты, сохраняется полный контекст. Фрагменты содержат character
offsets, а не выдуманные номера страниц. [Контракт](source-excerpts-v1.md).
Тот же source_id позволяет задать следующий
вопрос по странице; история диалога этого reader не накапливается.

Выбранная модель используется в text-only chat без tools и без исполнения
действий. Содержимое страницы передаётся как недоверенные данные. Это ограничивает
полномочия потока; смысловая устойчивость ответа к prompt injection не гарантируется.
Вопрос резервирует общую модель: во время него смена модели и новый Workspace
submit блокируются; активная Workspace-задача/approval блокирует reader question.
При ошибке reservation освобождается. Длинные ответы могут сокращаться для IPC.

## Ошибки и границы

- `409 web_disabled`, `web_settings_changed`, `workspace_model_busy`;
- `404 web_source_unavailable`: неизвестный, чужой или просроченный источник;
- `400 invalid_request`/`web_invalid_url`, `403 web_address_blocked` или permission denial;
- `429 web_busy`, `504 web_timeout`, `502 web_network_error`,
  `web_tls_verification_failed` и bounded reader codes;
- `503 model_unavailable`/`web_model_unavailable`, `502 web_model_invalid_response`.

Это reader одной страницы, не произвольное управление браузером. Login/CAPTCHA,
формы, покупки, JS rendering и обход сайтов отсутствуют. Semantic chat tool
чтения URL пока не опубликован: пользователь задаёт URL в разделе настроек,
поэтому модель не может незаметно подменить адрес или начать обход ссылок.

Тесты: browser module, agent-runtime web controller, GNOME component behavior и
web-reading journeys в AI Scenario Lab. Отдельно различать fixture transport,
живую модель, публичную сеть и реальный GNOME smoke.
