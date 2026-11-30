# Inference Lifecycle API v1

Дополнение 2026-11-30: при выборе [API-модели](api-model-connections-v1.md)
снимок содержит `provider_id: api` и единственную выбранную модель Workspace.
Состояние выбранного API не блокируется установкой Ollama и не предлагает
скачать локальные модели. `ready` означает наличие включённой конфигурации,
каталога и ключа для попытки запроса; не является подтверждением оплаты,
доступа к генерации или поддержки tools. `active_model_display_name` содержит
читаемое имя, а `active_model` — стабильный идентификатор выбора.

Единый backend-снимок зависимости `Ollama → выбранная модель Workspace`
и дополнительных модельных компонентов. Frontend не должен
самостоятельно объединять ответы provider и model-модулей или угадывать порядок
показа окон.

`POST /v1/inference/status` с пустым `{}` доступен только через защищённый Unix
socket и всегда возвращает публичный снимок:

```json
{
  "schema_version": 1,
  "state": "action_required",
  "provider": {
    "provider_id": "ollama",
    "state": "consent_required",
    "installed": false,
    "prompt_required": true
  },
  "models": [
    {
      "model_id": "workspace.qwen",
      "state": "consent_required",
      "effective_state": "blocked",
      "blocked_by": "provider.ollama",
      "effective_prompt_required": false
    },
    {
      "model_id": "assistant.llama",
      "state": "consent_required",
      "effective_state": "blocked",
      "blocked_by": "provider.ollama",
      "effective_prompt_required": false
    }
  ],
  "errors": []
}
```

Публичные общие состояния:

- `action_required` — нужно решение пользователя;
- `provider_preparing` — Ollama загружается, устанавливается или запускается;
- `models_preparing` — загружается Qwen или LLaMA;
- `ready` — обязательная выбранная модель готова, optional-модель может быть отклонена;
- `blocked` — пользователь отложил или запретил обязательную зависимость;
- `error` — один из lifecycle-компонентов недоступен или завершился ошибкой.

Provider проверяется первым. Пока он не готов, модели всё равно присутствуют в
ответе, но получают `effective_state: blocked`. После готовности Ollama backend
автоматически открывает model stage без специальной команды frontend.
Поле `installed` само по себе не означает готовность: coordinator принимает
provider только при `state: ready`, то есть после ответа `/api/version`.

Если module worker не запустился или его ответ некорректен, endpoint не исчезает:
он возвращает стабильные placeholder-записи Qwen и LLaMA со state `error` и
без технических деталей. Поэтому окно ошибки можно отрисовать даже при частично
сломавшемся backend.


## Ручной выбор модели Workspace

Если настроен контроллер выбора, ответ дополнительно содержит `active_model`
с именем используемой модели Ollama. [Контракт выбора](workspace-model-selection-v1.md)
описывает её сохранение и переключение.

Заменённая модель с ролью `workspace_base` получает `required: false`,
`state: unused`, `effective_state: unused` и отключённый prompt. Выбранная модель
получает `required: true` и актуальную готовность; при неготовом Ollama её
`effective_state` остаётся `blocked`. Если выбранной модели нет в install-каталоге,
появляется дополнительная запись `workspace.selected`.

`unused` — состояние проекции зависимости, а не новое состояние установки.
Ошибка fallback model status возвращает запись со `state: error` и
`reason: model_status_unavailable`, сохраняя остальные компоненты снимка.
