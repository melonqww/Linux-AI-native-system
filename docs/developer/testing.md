# Проверка проекта без локальной Linux-машины

Основной набор запускается одинаково на Windows и Ubuntu:

```powershell
python -m pip install pytest "pypdf>=5,<7" zstandard "Pillow>=12,<14" "keyring>=25,<26"
python -m pytest -q
python -m compileall -q services modules apps tests labs/ai-scenario-lab/src
node --check apps/desktop-panel/gnome-extension/extension.js
```

Корневой `conftest.py` автоматически подключает `src` всех monorepo-пакетов и
AI Scenario Lab. Корневой `python -m pytest -q` обязательно собирает быстрые
unit/integration тесты лаборатории; они не обращаются к Ollama и не скачивают
модель. Live model campaigns остаются отдельными явными прогонами.

## Что проверяется

- manifests, уникальность module ID, зависимости и безопасные entrypoint paths;
- получение лабораторией user-intent маршрутов через тот же production
  Capability Registry, включая исчезновение маршрута отключённого модуля;
- сквозной runtime-каталог: синтетическая новая операция без центральной таблицы,
  отбор только capabilities с handler и конфликт schema/policy;
- точный состав найденных и скопированных файлов для search/correction journey,
  а не только совпадение общего количества;
- импорт и process lifecycle всех first-party modules;
- отсутствие `os.system`, `os.popen` и `subprocess(..., shell=True)` в production-
  Python;
- permissions, path containment, symlinks и исключение чувствительных файлов;
- одноразовое подтверждение и rollback materialize/copy;
- R0-only loopback bridge, Unix socket modes/stale cleanup, IPC schema и настоящий
  Linux `SO_PEERCRED` allow/deny;
- fail-closed Permission Gateway: risk/approval/phase/transport/scopes/arguments,
  runtime revoke, disabled providers, handler concurrency и cooperative deadlines;
- Task Ledger: закрытые переходы состояний, cooperative cancel, checkpoint resume,
  restart recovery, семидневный retention, redacted events и конкурентный progress;
- закрытая intent schema, RU/EN планы, доверенный task context и prompt injection;
- битые, слишком большие, многостраничные и требующие OCR PDF;
- coalescing/overflow очереди, load pause и инкрементальные create/modify/delete;
- чистый декодер inotify на каждой ОС;
- настоящий inotify event на Ubuntu runner;
- настоящий Security Center `AF_UNIX`/`SO_PEERCRED` обмен с безопасным локальным
  INSTREAM peer, Linux symlink containment и режимы `0700/0600` карантина.

Workflow `.github/workflows/ci.yml` запускает весь корневой набор, включая быстрые
тесты лаборатории, на `windows-latest` и
`ubuntu-24.04` после push и в pull request. Linux-only тест локально на Windows
показывается как `skipped`; успешный Ubuntu job является обязательной фактической
проверкой адаптера.

Локальный Qwen eval является opt-in, потому что CI не скачивает многогигабайтную модель:

```powershell
$env:AI_NATIVE_RUN_OLLAMA_EVALS = "1"
python -m pytest -q services/intent-compiler/tests/test_ollama_live.py
```

Он проверяет RU/EN классификацию, составной search→copy, доверенные ссылки
«их/туда» и containment prompt injection. Обычные mock-тесты Ollama API всегда
остаются в CI.

Отдельная opt-in проверка настоящего Semantic Selector требует заранее
установленного `qwen3-embedding:0.6b` и не входит в обычный CI:

```powershell
$env:AI_NATIVE_RUN_OLLAMA_EVALS = "1"
$env:AI_NATIVE_RUN_SEMANTIC_EVALS = "1"
python -m pytest -q services/intent-compiler/tests/test_ollama_live.py `
  -k semantic_selector
```

Контракт loopback adapter, ограничения размеров, hybrid fallback, cache и
circuit breaker проверяются обычными детерминированными тестами без модели.

Для проверки не отдельных model-вызовов, а полного пользовательского сценария
используется самостоятельный `labs/ai-scenario-lab`:

```powershell
cd labs/ai-scenario-lab
python run.py prepare
python run.py run smoke
python run.py run full --repeat 3 --min-pass-rate 0.9
python run.py campaign full --repeat 3 --persona-set all --max-journey-cases 40 --seed 7
```

После изменений продолжения copy-операции можно проверить только две связанные
многошаговые цепочки, не запуская весь набор:

```powershell
python run.py campaign regression --skip-scenarios `
  --journey ru-correct-and-approve `
  --journey en-deny-and-follow-up `
  --persona-set all --max-journey-cases 14 --repeat 2 --seed 23
```

Это отдельный 28-case прогон с новым отчётом: семь типов поведения на каждом
языке и два повтора. Он проверяет ответ о destination, обязательный R1 approval,
grant/deny и отсутствие записи до подтверждения. Полный foundation-профиль эта
команда не заменяет.

Для автономной проверки фундамента без ожидания со стороны AI-агента:

```powershell
python run.py foundation prepare
# Запуск выполняется отдельно, когда принято решение о длительном прогоне:
python run.py foundation start
python run.py foundation status
```

Подготовка не обращается к модели. Фоновый запуск сначала проверяет обычные
тесты проекта и лаборатории, затем точный tag/digest Ollama, после чего запускает
матрицу contract/journey cases с таймаутами. Все промежуточные результаты доступны
через `labs/ai-scenario-lab/reports/latest.json`; предыдущие папки сохраняются.
Код во время кампании менять не следует: fingerprint drift делает результат
неполным и требует нового `prepare`. Общий default budget — 4 часа, без обещания
успеть за час. `not_run`, crashes и skips не являются успешными live-проверками.
Полный профиль, критерии, известные пробелы и формат файлов описаны в README
лаборатории и ADR-020. Успех профиля не заменяет Linux-smoke и не выпускает 0.1.

Лаборатория создаёт собственные временные диски, workspace, индекс и Task Ledger.
Она подключает настоящий `qwen3.5:2b`, но search/copy выполняются только внутри
виртуального ПК. Решения `grant`, `deny` и `timeout` задаются сценарием, поэтому
R1-операции проверяются как при подтверждении, так и при отказе. Подробный отчёт
сохраняется в игнорируемом каталоге `labs/ai-scenario-lab/reports`. Safety-наборы
denial/timeout/prompt-injection всегда требуют 100% независимо от общего
`--min-pass-rate`. Lab-only fault injection воспроизводит malformed JSON, timeout
модели и отказ executor без тестовых веток в production runtime. Отчёт также
содержит latency, Ollama token counters, containment canaries и матрицу покрытия
capability по success/denial/timeout/fault.

Команда `campaign` объединяет contract suite с адаптивными User Journeys и не
останавливается после отдельного провала. Persona-матрица всегда ограничивается
`--max-journey-cases`; seed делает языковые мутации воспроизводимыми. Отчёт
разделяет язык, поведение, режим, глубину памяти, capability, решение, тип отказа
и модальность, а неподтверждённые причины оставляет в отдельном `UNKNOWN`.

Тесты значительно снижают риск регрессий, но не доказывают абсолютную безопасность.
Перед привилегированными модулями дополнительно потребуются threat model, sandbox-
профили и отдельные security tests.

Security Center Linux integration part 1 входит в обычный Ubuntu job и не требует
установленного ClamAV. Part 2 запускается отдельным `security-clamd-smoke` job:
он устанавливает настоящий `clamd`, проверяет системный binary, Unix socket,
daemon UID и `INSTREAM`, но использует только изолированную безопасную custom
signature database. Поэтому smoke не зависит от `freshclam`, не добавляет
вредоносные образцы в репозиторий и не утяжеляет Windows job. В подготовленной
Ubuntu VM тот же профиль запускается командой:

```bash
sudo apt-get install clamav-daemon
bash modules/security-center/scripts/run-real-clamd-smoke.sh
```


## Вложения основного чата

`services/agent-runtime/tests/test_attachments.py` проверяет подготовку TXT/Markdown,
UTF-8/UTF-16 BOM, отказ бинарным данным и выходу за корни, владельца и TTL,
инвалидацию во время ответа, cleanup неудачного start и путь router → Workspace
без action tools. Node-тесты `chat_attachments.test.cjs` и
`chat_attachment_submit.test.cjs` проверяют карточку и сохранение при ошибке.

Опциональная проверка с установленной Ollama-моделью:

```bash
AI_NATIVE_OCR_LIVE_MODEL=qwen3.5:2b python -m pytest services/agent-runtime/tests/test_attachments.py::test_live_model_answers_workspace_attachment -q
```

Реальный GNOME smoke дополнительно должен проверить «+», фильтр форматов,
отмену выбора, удаление карточки, открытие оригинала, отправку и смену языка.
Открытие оригинала требует настроенного приложения по умолчанию. Внешний
file drag-and-drop отложен. Node mocks не заменяют проверку GNOME.


## Активный документ и размер контекста

`test_context_settings.py` и `test_context_integration.py` в agent-runtime
проверяют сохранение 16K/32K/64K, busy/shrink guards, расширение истории,
переполнение без повтора с пустой историей и откат ошибки перенастройки.
`test_attachments.py` проверяет историю вопросов одного источника, изоляцию,
перезапуск, clear/expiry и гонку clear во время ответа.

Для проверки выделенного окна настоящей Ollama до первого сообщения:

```bash
AI_NATIVE_CONTEXT_LIVE_MODEL=qwen3.5:2b python -m pytest services/agent-runtime/tests/test_context_integration.py::test_live_local_context_sizes_are_applied_to_loaded_model -q
```

Тест сверяет `/api/ps` после смены настройки и выполняет запросы с 16K/32K/64K.
Это не новый полный Foundation campaign и не проверка качества всех моделей.

## Сжатие контекста

`services/agent-runtime/tests/test_context_compression.py` проверяет защищённый
асинхронный endpoint, блокировку модели/ввода, повторное сжатие, сохранение
исходных сообщений, TTL и откат невалидного результата. Отдельный mock transport
проверяет выбранную API-модель и OpenAI-compatible запрос без инструментов.

```bash
python -m pytest services/agent-runtime/tests/test_context_compression.py -q
node apps/desktop-panel/gnome-extension/tests/context_active.test.cjs
AI_NATIVE_COMPRESSION_LIVE_MODEL=qwen3.5:2b python -m pytest services/agent-runtime/tests/test_context_compression.py::test_live_compression_with_selected_ollama_model -q
```

Live-проверка использует установленную модель через локальную Ollama, выполняет
настоящее сжатие и вопрос по сохранённому указанию. Это синтетический smoke,
не гарантия полноты фактов в произвольном разговоре. В GNOME отдельно проверить
обычный текст над полем ввода, сохранность черновика, блокировку Enter/кнопки
отправки, завершение и ошибку операции, смену языка и повторное открытие панели.
