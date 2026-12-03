import {t} from './i18n.js';
import {sourceEvidenceText} from './source-evidence.js';
import St from 'gi://St';
import GLib from 'gi://GLib';
import Pango from 'gi://Pango';

export function createOcrSettings({runtime, chooseFile, onBack, accentColor = null}) {
    const root = new St.BoxLayout({vertical: true, style_class: 'ai-settings-content', x_expand: true});
    let disposed = false;
    let busy = false;
    let polling = false;
    let timer = 0;
    let settings = null;
    let job = null;
    let generation = 0;
    const finalStates = new Set(['completed', 'partial', 'failed', 'cancelled', 'interrupted']);
    const active = () => Boolean(job?.job_id && !finalStates.has(job.state));
    const stopTimer = () => {
        if (timer) GLib.Source.remove(timer);
        timer = 0;
    };
    root.connect('destroy', () => { disposed = true; stopTimer(); });
    const label = (text, style = 'ai-settings-row-detail') => {
        const actor = new St.Label({text, style_class: style, x_expand: true});
        actor.clutter_text.line_wrap = true;
        actor.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        return actor;
    };
    const button = text => new St.Button({label: text, style_class: 'ai-settings-action', can_focus: true});
    const back = button(t('← Назад'));
    back.connect('clicked', () => onBack?.());
    root.add_child(back);
    root.add_child(label(t('Распознавание документов'), 'ai-settings-heading-title'));
    root.add_child(label(t('Выберите изображение или PDF из домашней папки. Распознавание выполняется локально. При вопросе фрагмент текста передаётся выбранной модели.')));
    const card = new St.BoxLayout({vertical: true, style_class: 'ai-settings-card', x_expand: true});
    root.add_child(card);
    const state = label(t('Загрузка настроек…'));
    const engine = label('');
    const toggle = button(t('Включить'));
    card.add_child(state);
    card.add_child(engine);
    card.add_child(toggle);
    const choose = button(t('Выбрать изображение или PDF'));
    const cancel = button(t('Отменить распознавание'));
    cancel.hide();
    card.add_child(choose);
    card.add_child(cancel);
    const document = label('');
    const preview = label('');
    card.add_child(document);
    card.add_child(preview);
    card.add_child(label(t('Готовый текст PDF дополняется распознанным текстом изображений на странице. OCR может пропускать текст и не гарантирует понимание таблиц, формул и фотографий.')));
    const question = new St.Entry({style_class: 'ai-settings-entry', hint_text: t('Вопрос по документу'), can_focus: true, x_expand: true});
    const ask = button(t('Спросить модель'));
    const answer = label('');
    card.add_child(question);
    card.add_child(ask);
    card.add_child(answer);
    const refresh = button(t('Обновить состояние'));
    refresh.connect('clicked', () => load());
    card.add_child(refresh);
    const errorText = error => ({
        ocr_disabled: t('Распознавание выключено.'),
        ocr_unavailable: t('Модуль распознавания недоступен.'),
        ocr_source_not_permitted: t('Выберите обычный файл внутри домашней папки.'),
        ocr_invalid_source: t('Этот файл не подходит. Выберите обычное изображение или PDF.'),
        ocr_unreadable: t('Не удалось прочитать выбранный файл.'),
        ocr_too_large: t('Файл превышает допустимый размер.'),
        ocr_source_changed: t('Файл изменился. Выберите его снова.'),
        ocr_receipt_unavailable: t('Выбор файла устарел. Выберите файл снова.'),
        ocr_busy: t('Другой документ ещё обрабатывается.'),
        ocr_source_unavailable: t('Результат устарел. Обработайте документ снова.'),
        ocr_settings_changed: t('Настройки изменились. Повторите операцию.'),
        ocr_timeout: t('Время распознавания истекло.'),
        ocr_cancelled: t('Распознавание отменено.'),
        ocr_interrupted: t('Обработка прервана перезапуском. Выберите документ снова.'),
        ocr_no_text: t('Текст не извлечён. Проверьте страницы, наличие движка и языков.'),
        ocr_unsupported_type: t('Поддерживаются только PNG, JPEG и PDF.'),
        ocr_too_many_pages: t('В PDF слишком много страниц. Выберите документ меньшего размера.'),
        ocr_invalid_pdf: t('Не удалось разобрать этот PDF.'),
        ocr_encrypted: t('PDF защищён паролем. Выберите доступную копию документа.'),
        ocr_resource_limit_unavailable: t('Не удалось безопасно запустить обработчик.'),
        engine_unavailable: t('Движок OCR недоступен'),
        language_unavailable: t('Нужный язык не установлен'),
        page_inspection_failed: t('Не удалось проверить изображения страницы. Готовый текст сохранён.'),
        renderer_unavailable: t('Обработка сканов PDF недоступна'),
        invalid_image: t('Повреждённое или неподдерживаемое изображение'),
        too_many_pixels: t('Изображение превышает допустимые размеры'),
        ocr_failed: t('Не удалось распознать текст на странице'),
        model_unavailable: t('Выбранная модель недоступна.'),
        provider_unavailable: t('Модель не ответила. Повторите вопрос позже.'),
        workspace_model_busy: t('Модель занята. Дождитесь завершения текущей задачи.'),
    }[error?.code] ?? t('Не удалось выполнить операцию. Обновите состояние и повторите.'));
    function controls() {
        const available = settings?.available === true;
        toggle.label = settings?.enabled ? t('Выключить') : t('Включить');
        toggle.reactive = !busy && available;
        choose.reactive = !busy && !active() && available && settings?.enabled === true;
        cancel.reactive = !busy && active();
        refresh.reactive = !busy && !polling;
        ask.reactive = !busy && !active() && settings?.enabled === true && settings?.model_available === true && Boolean(job?.source_id);
        question.reactive = !busy;
        question.clutter_text.editable = !busy;
        if (active()) cancel.show(); else cancel.hide();
    }
    function schedule() {
        stopTimer();
        if (disposed || !active()) return;
        timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 750, () => {
            timer = 0;
            poll();
            return GLib.SOURCE_REMOVE;
        });
    }
    function renderJob(value) {
        job = value?.job_id ? value : null;
        if (!job) { document.text = ''; preview.text = ''; return; }
        document.text = t`${job.source_name} · страниц: ${job.page_count}`;
        const texts = {queued: t('Подготовка документа…'), running: t('Распознавание…'), cancelling: t('Отменяю обработку…'), completed: t('Текст извлечён.'), partial: t('Текст извлечён не полностью.'), cancelled: t('Распознавание отменено.'), failed: t('Обработка завершилась ошибкой.'), interrupted: t('Обработка была прервана.')};
        state.text = job.error_code ? errorText({code: job.error_code}) : (texts[job.state] ?? t('Обновите состояние.'));
        preview.text = (Array.isArray(job.pages) ? job.pages : []).map(page =>
            t`Страница ${page.number}${page.method === 'native' ? t(' · готовый текст') : page.method === 'mixed' ? t(' · готовый текст + OCR') : ' · OCR'}\n` +
            [page.error ? errorText({code: page.error}) : '', page.text || (!page.error ? t('Текст не найден') : '')].filter(Boolean).join('\n') +
            (page.preview_truncated ? t('\nПоказан сокращённый фрагмент.') : '')
        ).join('\n\n');
        if (job.truncated) state.text += t(' Достигнут лимит текста.');
    }
    function renderSettings(value) {
        settings = value;
        const info = value.engine ?? {};
        const availableLanguages = info.languages ?? [];
        const missing = [['eng', t('английского')], ['rus', t('русского')]]
            .filter(([code]) => !availableLanguages.includes(code)).map(([, name]) => name);
        engine.text = info.tesseract_available
            ? t`Русский и английский распознаются автоматически.${missing.length ? t` Нет данных для ${missing.join(t(' и '))} языка; результат может быть неполным.` : ''}${info.pdftoppm_available ? '' : t(' Обработка сканов PDF недоступна.')}`
            : t('Движок OCR не найден. Доступны PDF с готовым текстом.');
        state.text = !value.available ? t('Модуль недоступен.') : value.enabled ? t('Распознавание включено.') : t('Распознавание выключено.');
    }
    async function perform(title, operation) {
        if (busy || disposed) return;
        generation++;
        busy = true;
        state.text = title;
        controls();
        try { await operation(); }
        catch (error) { if (!disposed) state.text = errorText(error); }
        finally { busy = false; if (!disposed) { controls(); schedule(); } }
    }
    async function load() {
        return perform(t('Обновление…'), async () => {
            const value = await runtime.request('POST', '/v1/ocr/settings', {}, 30000);
            const current = await runtime.request('POST', '/v1/ocr/status', {});
            if (disposed) return;
            renderSettings(value);
            if (value.enabled) renderJob(current); else { job = null; preview.text = ''; document.text = ''; answer.text = ''; }
        });
    }
    async function save(payload) {
        return perform(t('Сохранение…'), async () => {
            const value = await runtime.request('POST', '/v1/ocr/settings', payload, 30000);
            if (disposed) return;
            renderSettings(value);
            answer.text = ''; preview.text = ''; job = null; document.text = '';
            if (value.enabled) {
                const current = await runtime.request('POST', '/v1/ocr/status', {});
                if (!disposed) renderJob(current);
            }
        });
    }
    async function poll() {
        if (disposed || !active()) return;
        if (busy || polling) { schedule(); return; }
        polling = true;
        const currentGeneration = generation;
        const jobId = job.job_id;
        try {
            const value = await runtime.request('POST', '/v1/ocr/status', {job_id: jobId});
            if (!disposed && generation === currentGeneration && job?.job_id === jobId)
                renderJob(value);
        } catch (error) { if (!disposed) state.text = errorText(error); }
        finally { polling = false; if (!disposed) { controls(); schedule(); } }
    }
    toggle.connect('clicked', () => save({enabled: !settings.enabled}));
    choose.connect('clicked', () => perform(t('Выбор файла…'), async () => {
        const path = await chooseFile();
        if (disposed || !path) { if (!disposed) state.text = t('Файл не выбран.'); return; }
        const receipt = await runtime.request('POST', '/v1/ocr/prepare', {path}, 30000);
        if (disposed) return;
        const value = await runtime.request('POST', '/v1/ocr/start', {receipt_id: receipt.receipt_id});
        if (!disposed) { answer.text = ''; renderJob(value); }
    }));
    cancel.connect('clicked', () => perform(t('Отмена…'), async () => {
        const value = await runtime.request('POST', '/v1/ocr/cancel', {job_id: job.job_id});
        if (!disposed) renderJob(value);
    }));
    ask.connect('clicked', () => {
        const text = question.get_text().trim();
        if (!text || !job?.source_id) { state.text = t('Введите вопрос по документу.'); return; }
        const sourceId = job.source_id;
        perform(t('Модель готовит ответ…'), async () => {
            const value = await runtime.request('POST', '/v1/ocr/ask', {source_id: sourceId, text}, 130000);
            if (disposed || job?.source_id !== sourceId) return;
            answer.text = t`${value.answer}\n\nИсточник: ${value.source_name}${value.source_truncated ? t('\nОтвет основан на неполном тексте документа.') : ''}${value.answer_truncated ? t('\nОтвет сокращён.') : ''}`;
            answer.text += sourceEvidenceText(value);
            state.text = t('Ответ готов.');
        });
    });
    controls();
    load();
    return root;
}
