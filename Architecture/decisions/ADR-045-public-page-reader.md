# ADR-045: Чтение явно выбранной публичной страницы

**Статус:** принято 2026-11-29.

## Решение

Добавить read-only page reader в настройки панели. URL вводит пользователь;
production WebReader извлекает bounded HTML/plain text. Core controller хранит
настройку и principal-bound источник, проверяет Registry/permission/opt-in и
передаёт excerpt выбранной текстовой модели через chat без tools.

Чтение и вопросы доступны через authenticated Unix API. Это отдельный reader
flow, а не новый model-selected execution handler. Existing browser open/search
и общая цепочка выполнения действий сохраняются. Контракты:
[Web Reading API v1](../api/web-reading-v1.md).

## Причины и последствия

Явный URL исключает незаметную подмену адреса моделью в первой версии. IP-pinned
transport проверяет public DNS/redirect targets и ограничивает сетевые ресурсы.
Он не использует environment proxies; инфраструктура, требующая прокси, пока
не поддержана этим transport. No-tools question не наделяет текст страницы
правами executor; качество ответа требует отдельных model checks.

Sources имеют ограниченный срок доступа, количество и размер; настройка
отключения инвалидирует их. Workspace model session запрещает смену модели и
конкурирующий submit во время ответа. Полные страницы не включаются в историю задач.

Настройки повторяют GNOME-карточки, поля и акценты проекта. Browser automation,
авторизация, формы и JS остаются отдельным будущим решением. API-провайдеры и
OCR в этот этап не входят.
