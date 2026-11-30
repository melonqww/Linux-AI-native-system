import St from 'gi://St';

// The runtime owns persistence and policy; this view only displays confirmed state.
export function createWebSettings({runtime, onBack}) {
    const root = new St.BoxLayout({vertical: true, style_class: 'ai-settings-content', x_expand: true});
    let destroyed = false;
    let busy = false;
    let settings = null;
    let source = null;
    let pending = null;
    let urlRevision = 0;
    root.connect('destroy', () => { destroyed = true; });

    const heading = new St.BoxLayout({vertical: true, style_class: 'ai-settings-heading', x_expand: true});
    const back = new St.Button({label: '← Назад', style_class: 'ai-settings-action', can_focus: true});
    back.connect('clicked', () => onBack?.());
    heading.add_child(back);
    heading.add_child(new St.Label({text: 'Чтение сайтов', style_class: 'ai-settings-heading-title'}));
    const detail = new St.Label({text: 'Одна публичная HTTP(S) страница. Скрипты, вход в аккаунт и действия на сайте не выполняются.', style_class: 'ai-settings-heading-subtitle', x_expand: true});
    detail.clutter_text.line_wrap = true;
    heading.add_child(detail);
    const privacy = new St.Label({text: 'Источник хранится локально и доступен до 24 часов. При вопросе фрагмент страницы передаётся выбранной модели.', style_class: 'ai-settings-heading-subtitle', x_expand: true});
    privacy.clutter_text.line_wrap = true;
    heading.add_child(privacy);
    root.add_child(heading);
    const card = new St.BoxLayout({vertical: true, style_class: 'ai-settings-card', x_expand: true});
    root.add_child(card);
    const status = new St.Label({text: 'Загрузка настроек…', style_class: 'ai-settings-row-detail', x_expand: true});
    status.clutter_text.line_wrap = true;
    card.add_child(status);
    const toggle = new St.Button({label: 'Включить', style_class: 'ai-settings-action', can_focus: true, reactive: false});
    card.add_child(toggle);
    const url = new St.Entry({style_class: 'ai-settings-entry', hint_text: 'https://example.org/', can_focus: true, x_expand: true});
    card.add_child(url);
    const read = new St.Button({label: 'Прочитать страницу', style_class: 'ai-settings-action', can_focus: true, reactive: false});
    card.add_child(read);
    const sourceLabel = new St.Label({text: '', style_class: 'ai-settings-row-detail', x_expand: true});
    sourceLabel.clutter_text.line_wrap = true;
    card.add_child(sourceLabel);
    const question = new St.Entry({style_class: 'ai-settings-entry', hint_text: 'Вопрос по странице', can_focus: true, x_expand: true});
    card.add_child(question);
    const ask = new St.Button({label: 'Спросить модель', style_class: 'ai-settings-action', can_focus: true, reactive: false});
    card.add_child(ask);
    const answer = new St.Label({text: '', style_class: 'ai-settings-row-detail', x_expand: true});
    answer.clutter_text.line_wrap = true;
    card.add_child(answer);
    const retry = new St.Button({label: 'Повторить', style_class: 'ai-settings-action', can_focus: true});
    retry.hide();
    card.add_child(retry);
    url.clutter_text.connect('text-changed', () => {
        urlRevision++;
        source = null;
        sourceLabel.text = '';
        answer.text = '';
        pending = null;
        retry.hide();
        if (!busy && settings?.enabled) status.text = 'Адрес изменён. Прочитайте страницу.';
        refreshControls();
    });

    function refreshControls() {
        const available = settings?.available === true;
        for (const entry of [url, question]) {
            entry.reactive = !busy;
            entry.clutter_text.editable = !busy;
        }
        toggle.reactive = !busy && available;
        toggle.label = settings?.enabled ? 'Выключить' : 'Включить';
        read.reactive = !busy && available && settings?.enabled === true;
        ask.reactive = !busy && available && settings?.enabled === true && !!source && settings?.model_available === true;
    }
    function message(error) {
        const code = error?.code ?? '';
        const messages = {
            web_disabled: 'Чтение сайтов выключено.',
            web_invalid_url: 'Введите корректный публичный HTTP(S) адрес без учётных данных.',
            web_address_blocked: 'Этот сетевой адрес запрещён.',
            web_no_readable_text: 'Страница не содержит доступного текста. Возможно, для неё нужен JavaScript или вход.',
            web_unsupported_content_type: 'Этот формат страницы не поддерживается.',
            web_timeout: 'Время ожидания страницы истекло.',
            web_tls_verification_failed: 'Не удалось проверить сертификат сайта. Проверьте сертификаты системы или выберите другой сайт.',
            web_model_unavailable: 'Модель недоступна.',
            web_settings_changed: 'Настройки изменились. Повторите запрос.',
            web_source_unavailable: 'Источник больше недоступен. Прочитайте страницу снова.',
            model_unavailable: 'Модель недоступна.',
            workspace_model_busy: 'Модель занята. Повторите позже.',
        };
        return messages[code] ?? 'Не удалось выполнить запрос. Проверьте адрес и подключение и повторите попытку.';
    }
    async function perform(label, operation, apply) {
        if (busy || destroyed) return;
        pending = () => perform(label, operation, apply);
        busy = true;
        retry.hide();
        status.text = label;
        refreshControls();
        try {
            const result = await operation();
            if (destroyed) return;
            apply(result);
            pending = null;
        } catch (error) {
            if (destroyed) return;
            if (!pending) {
                status.text = 'Адрес изменён. Прочитайте страницу снова.';
                return;
            }
            status.text = message(error);
            retry.show();
        } finally {
            busy = false;
            if (!destroyed) refreshControls();
        }
    }
    function applySettings(value) {
        settings = value;
        if (!value.enabled) { source = null; sourceLabel.text = ''; answer.text = ''; }
        status.text = !value.available ? 'Чтение сайтов недоступно в этом runtime.' :
            value.enabled ? 'Чтение сайтов включено.' : 'Чтение сайтов выключено.';
        if (value.enabled && !value.model_available) status.text += ' Модель сейчас недоступна.';
    }
    function load() { perform('Загрузка настроек…', () => runtime.request('POST', '/v1/web/settings', {}), applySettings); }
    toggle.connect('clicked', () => perform('Сохранение…', () => runtime.request('POST', '/v1/web/settings', {enabled: !settings.enabled}), applySettings));
    read.connect('clicked', () => {
        const value = url.get_text().trim();
        const revision = urlRevision;
        source = null; sourceLabel.text = ''; answer.text = '';
        perform('Чтение страницы…', () => runtime.request('POST', '/v1/web/read', {url: value}, 30000), result => {
            if (urlRevision !== revision) {
                status.text = 'Адрес изменён во время чтения. Прочитайте страницу снова.';
                return;
            }
            source = result;
            sourceLabel.text = `${result.title || 'Без названия'}\n${result.final_url}\n\n${result.text.slice(0, 1200)}${result.text.length > 1200 ? '…' : ''}`;
            status.text = result.truncated || result.partial ? 'Страница прочитана частично.' : 'Страница прочитана. Текст сайта является недоверенным.';
        });
    });
    ask.connect('clicked', () => {
        const text = question.get_text().trim();
        if (!text || !source) { status.text = 'Введите вопрос по странице.'; return; }
        const sourceId = source.source_id;
        perform('Модель готовит ответ…', () => runtime.request('POST', '/v1/web/ask', {source_id: sourceId, text}, 130000), result => {
            if (!source || source.source_id !== sourceId) {
                status.text = 'Источник изменён. Прочитайте страницу и задайте вопрос снова.';
                return;
            }
            const partial = result.source_truncated || source.partial || source.truncated;
            answer.text = `${result.answer}\n\nИсточник: ${result.source_url}${partial ? '\nОтвет основан на неполном тексте страницы.' : ''}${result.answer_truncated ? '\nОтвет сокращён до лимита отображения.' : ''}`;
            status.text = partial ? 'Ответ готов по неполному тексту страницы.' : 'Ответ готов.';
        });
    });
    retry.connect('clicked', () => pending?.());
    load();
    return root;
}
