# ADR-046: Локальный OCR с доверенным выбором файла и общими model questions

**Статус:** принято 2026-11-30.

## Решение

Добавить изолированный `documents.ocr` engine и явный reader в настройках панели.
Core принимает выбранный пользователем локальный файл по authenticated Unix,
проверяет разрешённые корни и opened handle, создаёт snapshot и одноразовый
receipt. Model arguments не дают права читать произвольные пути.

Engine извлекает native PDF text или использует локальный Tesseract; Poppler
рендерит сканированные страницы. Parsing/decoder/binaries выполняются в отдельном
ограниченном worker. Job API обеспечивает progress states, cancel, partial,
restart interruption и source provenance. Подробности: [Document OCR API v1](../api/document-ocr-v1.md).

## Независимость от модели

OCR возвращает текст и сведения о страницах, не вызывает AI и не знает API-ключей.
Общий `source_questions.py` обслуживает вопросы по OCR и web sources через
`respond_chat(ModelRequest)` выбранного provider. Provider-neutral контракт
проверяется отдельным API-style fake и реальной локальной моделью; это разные
виды evidence. API-адаптер и общий выбор провайдера теперь описаны в
[ADR-047](ADR-047-api-model-connections.md); внешний live API остаётся отдельной проверкой.

Источник передаётся как недоверенные данные с лимитами. No-tools questions не
создают plan и не обходят Permission Gateway/approval. Смена модели и конкурирующий
Workspace submit блокируются на время model session. Результаты привязаны к
principal, имеют bounded retention/access; имя/страницы сохраняют происхождение.

## Последствия и ограничения

Настройки используют карточки, акцент и layout существующей GNOME-панели.
Raw attachments основного чата не становятся разрешением читать файл. Не вводится
автоматическая индексация всех картинок, browser automation или unrestricted shell.
OCR не заменяет vision, не гарантирует таблицы/формулы/почерк. Обработка изображений
на native-text страницах PDF и отбор фрагментов теперь расширены в
[ADR-050](ADR-050-source-retrieval-and-mixed-pdf-pages.md); ошибки и неполнота
дополнительного OCR остаются явными.

Linux/GNOME/portal и фактический внешний API требуют отдельных проверок. Старый
117/117 Foundation не переносится на эти функции. Новый smoke фиксирует отдельно
real OCR, provider-neutral fixtures и live local-model response.
