import {t} from './i18n.js';
import St from 'gi://St';

// Keys never enter GSettings, logs, or model-list responses.
export function createApiSettings({runtime, onBack}) {
    const root = new St.BoxLayout({vertical: true, style_class: 'ai-settings-content', x_expand: true});
    let destroyed = false;
    let busy = false;
    let state = null;
    let offset = 0;
    let nextOffset = null;
    let searchRevision = 0;
    let connectionDirty = false;
    const controls = [];
    root.connect('destroy', () => { destroyed = true; key.set_text(''); });
    function label(text, parent, style = 'ai-settings-row-detail') {
        const actor = new St.Label({text, style_class: style, x_expand: true});
        actor.clutter_text.line_wrap = true;
        parent.add_child(actor);
        return actor;
    }
    function button(text, parent, callback) {
        const actor = new St.Button({label: text, style_class: 'ai-settings-action', can_focus: true});
        actor.connect('clicked', callback);
        parent.add_child(actor);
        controls.push(actor);
        return actor;
    }
    const heading = new St.BoxLayout({vertical: true, style_class: 'ai-settings-heading', x_expand: true});
    root.add_child(heading);
    button(t('← Назад'), heading, () => onBack?.());
    label(t('Модели'), heading, 'ai-settings-heading-title');
    label(t('Локальные модели Ollama и подключение API в одном списке чата.'), heading);
    const card = new St.BoxLayout({vertical: true, style_class: 'ai-settings-card', x_expand: true});
    root.add_child(card);
    label(t('API-подключение'), card, 'ai-settings-card-title');
    label(t('OpenAI-совместимый API: базовый URL сервиса и ключ. Включённые модели появятся в выборе модели чата. При выборе API текст запросов и документов передаётся этому сервису.'), card);
    const toggleRow = new St.BoxLayout({x_expand: true});
    card.add_child(toggleRow);
    label(t('Использовать API-модели'), toggleRow);
    const toggle = button('○', toggleRow, () => perform(async () => {
        state = await request('settings', {enabled: !state.enabled});
        if (destroyed) return;
        renderState();
    }));
    toggle.accessible_name = t('Использовать API-модели');
    toggle.style_class = 'toggle-switch ai-settings-switch';
    toggle.toggle_mode = true;
    toggle.label = '';
    const url = new St.Entry({style_class: 'ai-settings-entry', hint_text: 'https://service.example/v1', can_focus: true, x_expand: true});
    card.add_child(url);
    const key = new St.PasswordEntry({style_class: 'ai-settings-entry', hint_text: t('API-ключ'), can_focus: true, x_expand: true});
    card.add_child(key);
    const connect = button(t('Подключить и загрузить модели'), card, () => perform(async () => {
        state = await request('connect', {base_url: url.get_text().trim(), api_key: key.get_text().trim()}, 60000);
        if (destroyed) return;
        key.set_text('');
        connectionDirty = false;
        renderState();
        await loadModels(0);
    }));
    const status = label(t('Загрузка настроек…'), card);
    const storage = label('', card);
    const catalogCard = new St.BoxLayout({vertical: true, style_class: 'ai-settings-card', x_expand: true});
    root.add_child(catalogCard);
    label(t('Доступные модели'), catalogCard, 'ai-settings-card-title');
    const search = new St.Entry({style_class: 'ai-settings-entry', hint_text: t('Поиск моделей'), can_focus: true, x_expand: true});
    catalogCard.add_child(search);
    const actions = new St.BoxLayout({x_expand: true});
    catalogCard.add_child(actions);
    const all = button(t('Включить всё'), actions, () => mutate({all: true, enabled: true}));
    const none = button(t('Выключить всё'), actions, () => mutate({all: true, enabled: false}));
    const count = label('', catalogCard);
    const rows = new St.BoxLayout({vertical: true, x_expand: true});
    catalogCard.add_child(rows);
    const pages = new St.BoxLayout({x_expand: true});
    catalogCard.add_child(pages);
    const previous = button(t('‹ Назад'), pages, () => perform(() => loadModels(Math.max(0, offset - 50))));
    const next = button(t('Далее ›'), pages, () => perform(() => loadModels(nextOffset ?? 0)));
    const reload = button(t('Обновить'), catalogCard, () => perform(async () => {
        state = await request('settings', {});
        if (destroyed) return;
        renderState();
        await loadModels(0);
    }));
    const rowControls = [];
    function refreshControls() {
        for (const actor of controls) actor.reactive = !busy;
        toggle.reactive = !busy && !!state;
        if (state) toggle.checked = state.enabled;
        connect.reactive = !busy && !!state;
        for (const actor of [url, key]) {
            actor.reactive = !busy;
            actor.clutter_text.editable = !busy;
        }
        const catalogReady = !busy && state?.catalog_loaded && !connectionDirty;
        all.reactive = !!catalogReady;
        none.reactive = !!catalogReady;
        for (const actor of rowControls) {
            actor.reactive = !!catalogReady;
            actor.checked = actor.confirmedEnabled;
        }
        previous.reactive = !!catalogReady && offset > 0;
        next.reactive = !!catalogReady && nextOffset !== null;
        reload.reactive = !busy;
    }
    function renderState() {
        if (!state) return;
        toggle.checked = state.enabled;
        key.hint_text = state.has_key ? t('Ключ сохранён · оставьте пустым для повторного подключения') : t('API-ключ');
        storage.text = state.has_key && state.credential_storage === 'system'
            ? t('Ключ хранится в системном хранилище учётных данных.')
            : t('Ключ доступен только до перезапуска runtime, если системное хранилище недоступно.');
        status.text = state.catalog_loaded
            ? t`${state.enabled ? t('API включён.') : t('API выключен.')} Каталог загружен. Доступ к генерации проверяется при первом запросе.`
            : t('Введите базовый URL и API-ключ сервиса.');
        if (state.catalog_loaded && !state.has_key) status.text = t('Введите ключ заново: он не сохранился после перезапуска runtime.');
    }
    function errorText(error) {
        return ({
            api_invalid_url: t('Проверьте базовый URL: нужен HTTPS, без ключа, параметров и /chat/completions.'),
            api_key_required: t('Введите API-ключ.'),
            api_invalid_key: t('Ключ содержит недопустимые символы.'),
            api_authentication_failed: t('Сервис отклонил ключ. Проверьте ключ и адрес.'),
            api_permission_denied: t('Сервис не разрешил доступ к этому API.'),
            api_rate_limited: t('Сервис ограничил число запросов. Повторите позже.'),
            api_timeout: t('Сервис не ответил вовремя.'),
            api_invalid_response: t('Ответ сервиса не соответствует совместимому API.'),
            api_tls_verification_failed: t('Не удалось проверить сертификат сервиса. Проверьте системные сертификаты и адрес.'),
            api_request_rejected: t('Сервис отклонил совместимый запрос. Проверьте возможности выбранной модели.'),
            workspace_model_busy: t('Дождитесь завершения задачи или ответа модели.'),
            api_connection_busy: t('Каталог моделей уже загружается. Дождитесь завершения.'),
            api_settings_changed: t('Настройки изменились во время загрузки. Подключитесь снова.'),
            api_settings_save_failed: t('Не удалось сохранить настройки. Изменения не применены.'),
        })[error?.code] ?? t('Подключение не удалось. Проверьте URL, ключ и доступность сервиса.');
    }
    function request(operation, payload, timeout = 30000) {
        return runtime.request('POST', `/v1/api/${operation}`, payload, timeout);
    }
    async function perform(operation) {
        if (busy || destroyed) return;
        busy = true;
        refreshControls();
        try {
            await operation();
        } catch (error) {
            if (!destroyed) status.text = errorText(error);
        } finally {
            busy = false;
            if (!destroyed) {
                refreshControls();
                // Search remains editable while requests run; discard stale pages.
                if (loadedRevision !== searchRevision) perform(() => loadModels(0));
            }
        }
    }
    let loadedRevision = 0;
    async function loadModels(newOffset, mutation = {}) {
        const revision = searchRevision;
        loadedRevision = revision;
        const result = await request('models', {...mutation, search: search.get_text(), offset: newOffset});
        if (destroyed) return;
        loadedRevision = revision;
        if (revision !== searchRevision) return;
        state = result;
        offset = result.offset;
        nextOffset = result.next_offset;
        rows.destroy_all_children();
        rowControls.length = 0;
        count.text = t`Включено ${result.enabled_count} из ${result.total} · найдено ${result.filtered_total}`;
        if (!result.models.length) label(t('Модели не найдены.'), rows);
        for (const model of result.models) {
            const row = new St.BoxLayout({style_class: 'ai-settings-row', x_expand: true});
            label(model.name, row);
            const control = new St.Button({style_class: 'toggle-switch ai-settings-switch', toggle_mode: true, checked: model.enabled, can_focus: true, accessible_name: `${model.name}: ${model.enabled ? t('выключить') : t('включить')}`});
            control.confirmedEnabled = model.enabled;
            control.connect('clicked', () => mutate({name: model.name, enabled: !model.enabled}));
            row.add_child(control);
            rowControls.push(control);
            rows.add_child(row);
        }
    }
    function mutate(payload) { perform(() => loadModels(offset, payload)); }
    url.clutter_text.connect('text-changed', () => { connectionDirty = true; refreshControls(); });
    key.clutter_text.connect('text-changed', () => { connectionDirty = true; refreshControls(); });
    search.clutter_text.connect('text-changed', () => {
        searchRevision++;
        if (!busy) perform(() => loadModels(0));
    });
    perform(async () => {
        state = await request('settings', {});
        if (destroyed) return;
        url.set_text(state.base_url || '');
        connectionDirty = false;
        renderState();
        await loadModels(0);
    });
    return root;
}
