# Document OCR API v1

**Состояние:** реализовано; сверено 2026-12-03. Отдельный reader в настройках.

Все маршруты `/v1/ocr/*` доступны только через authenticated Unix IPC;
loopback HTTP даёт `403 secure_transport_required`. Core проверяет opt-in,
Registry capability `documents.ocr.extract` и R0 policy `filesystem.read-content`.
Путь от модели или обычные attachment(kind,name) не являются разрешением чтения.

## Пользовательский путь

Настройки → Документы → Распознавание текста → включить → выбрать PNG/JPEG/PDF
через desktop portal → дождаться извлечения → задать вопрос выбранной модели.
В production CLI выбор ограничен обычными файлами внутри домашней папки.
Symlink/junction, путь за разрешёнными корнями и неподходящий объект отклоняются.

## Настройки

`POST /v1/ocr/settings`, body `{}` либо непустое подмножество:

```json
{"enabled":true}
```

Ответ: `schema_version:1`, `enabled`, `available`, `model_available`, `engine` и
`limits`. По умолчанию выключено. Язык/формат пользователь не выбирает: worker
обрабатывает доступными `eng`/`rus` пакетами вместе и сообщает о недостающих.
Ручное поле `languages` не принимается; установленный состав пакетов возвращается
в `engine.languages`. `available` означает включённую capability, а не наличие
всех внешних утилит; `model_available` означает настроенную модельную цепочку,
реальная готовность проверяется перед вопросом.

`engine` отдельно сообщает `tesseract_available`, `pdftoppm_available` и
установленные `languages`. Native PDF text доступен без Tesseract; для изображений
нужны Tesseract/traineddata, для сканов PDF ещё `pdftoppm`.

Изменение настройки инвалидирует receipts и sources, очищает прежние previews и
source IDs в истории jobs и запрашивает отмену текущей обработки. Поздний результат
после изменения/отключения не становится доступным для вопроса.

## Выбор и подготовка

`POST /v1/ocr/prepare`, body `{"path":"/home/user/Documents/scan.pdf"}`.
Путь принимается от доверенного локального frontend после выбора пользователя;
он не публикуется как semantic model argument. Backend проверяет обычный файл,
разрешённые корни, компоненты пути и фактический opened-file handle, затем
сохраняет приватный snapshot, digest и identity. Ответ:

```json
{
  "schema_version":1,
  "receipt_id":"6f02d873-30af-4e92-a39a-e45953902c6b",
  "source_name":"scan.pdf",
  "size_bytes":4096,
  "expires_in_seconds":600
}
```

Receipt одноразовый, principal-bound, действует 10 минут и инвалидируется при
перезапуске. Перед start повторно проверяется identity оригинала; после подготовки
и перед обработкой проверяется digest snapshot. Raw paths не возвращаются модели.

## Job

`POST /v1/ocr/start`, body `{"receipt_id":"..."}` возвращает job snapshot.
Одна обработка одновременно; при занятости — `429 ocr_busy`.

`POST /v1/ocr/status` с `{"job_id":"..."}` возвращает собственный job principal;
с `{}` — его последнюю запись, включая завершённую, или `{"schema_version":1,"job":null}`.
`POST /v1/ocr/cancel` с `{"job_id":"..."}` отменяет незавершённый job. Отмена
уже завершённого результата не возвращает его в `cancelling`.

```json
{
  "schema_version":1,
  "job_id":"6f02d873-30af-4e92-a39a-e45953902c6b",
  "state":"completed",
  "source_id":"91ab2659-7023-4f18-9625-92a30bf9f061",
  "source_name":"scan.pdf",
  "page_count":1,
  "pages":[{"number":1,"method":"ocr","text":"Example text","error":null,"preview_truncated":false}],
  "partial":false,
  "truncated":false,
  "error_code":null
}
```

Состояния: `queued`, `running`, `cancelling`, `completed`, `partial`, `failed`,
`cancelled`, `interrupted`. Engine errors у страниц публичные, без traceback.
`source_id` появляется только при наличии пригодного текста. Ошибка OCR, пустой
результат или отсутствие движка не считаются успешным чтением документа.
Preview ограничен 512 символами на страницу и общим UTF-8 budget 24 000 bytes.
`preview_truncated` отличает сокращение preview от потери данных при извлечении.

Восстановление jobs выполняется после получения runtime уникального транспорта.
Прерванные jobs не возобновляются автоматически. Private staging удаляется после
обработки/закрытия и при восстановлении. Expiry receipt ограничивает доступ;
очистка просроченных неподтверждённых snapshots выполняется при следующей подготовке,
смене настройки или закрытии/restart, а не отдельным таймером.

## Вопрос по документу

`POST /v1/ocr/ask`, body `{"source_id":"...","text":"О чём этот документ?"}`.
Ответ: `schema_version`, `source_id`, `source_name`, `answer`, `source_truncated`,
`answer_truncated`, `evidence`, `citations`, `citation_warning`, `selection_method`.
Вопрос до 2000 символов; модель получает до 6000 символов контекста вместе с
заголовками фрагментов. Короткий источник передаётся полностью, длинный — после
локального отбора по вопросу из всего сохранённого текста. Номера страниц берутся
из результата worker, а не из содержимого PDF или ответа модели. Если передан
фрагмент или извлечение неполное, ответ помечается. Возвращаемый текст ответа
дополнительно ограничен для IPC. История диалога reader не накапливается.

Общий provider-neutral `answer_source_question` использует выбранный
`workspace.model.respond_chat(ModelRequest)`. Источник передаётся как недоверенные
данные; tools/operations не передаются и действия не выполняются. Model session
сериализована со сменой модели/новым Workspace submit. Сам OCR не зависит от
Ollama, сети или API-ключа. Вопросы используют выбранный Ollama либо совместимый
API provider; фактический внешний сервис требует отдельной проверки с его ключом.
Контракт фрагментов и ссылок: [Source excerpts v1](source-excerpts-v1.md).

Sources principal-bound, TTL доступа 24 часа, максимум 32 результата; очистка
просроченных sources выполняется при последующей успешной обработке или смене
настройки. Job history ограничена 64 записями и содержит имя и preview текста.
TTL source не является сроком физического удаления всей истории. Исходные файлы
не изменяются, staged bytes и абсолютные пути не передаются модели.

## Границы и ошибки

По умолчанию: 20 MiB файл, 25 страниц, 20M pixels, 60 секунд, 100k символов.
Linux worker имеет RLIMIT_AS 1 GiB; Windows — job-wide 1 GiB с owned-tree cleanup
до начала parsing. При невозможности установить Windows limit обработка не идёт.
Engine honoring cancellation не означает мгновенное завершение произвольного OS IO.

Основные коды: `ocr_disabled`, `ocr_unavailable`, `ocr_source_not_permitted`,
`ocr_source_changed`, `ocr_receipt_unavailable`, `ocr_job_unavailable`,
`ocr_source_unavailable`, `ocr_timeout`, `ocr_cancelled`, `ocr_no_text`,
`ocr_settings_changed`, `ocr_resource_limit_unavailable`, `model_unavailable`,
`provider_unavailable`, `model_invalid_response`, `workspace_model_busy`.

Native PDF страницы без изображений не требуют OCR. Если изображения есть,
рендерится страница, распознанный текст дополняет исходный, а совпадающие строки
удаляются консервативно. Метод такой страницы — `mixed`; при ошибке OCR/renderer
native-текст сохраняется, ошибка страницы и `partial` сообщают о неполноте.
Одиночные числа и отличающиеся значения не удаляются как приблизительные дубликаты.
Формулы, таблицы, почерк и смысл фотографий не гарантируются. Main Workspace
attachments остаются неподдержанным вводом; этот контракт предоставляет отдельный
явный reader. OCR не добавляет vision-возможности текстовой модели.
