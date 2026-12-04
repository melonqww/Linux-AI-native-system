import St from 'gi://St';
import GLib from 'gi://GLib';
import {t} from './i18n.js';

export function createContextSettings({runtime}) {
    const root = new St.BoxLayout({vertical: true, style_class: 'ai-settings-card', x_expand: true});
    const title = new St.Label({text: t('Контекст модели'), style_class: 'ai-settings-card-title'});
    const usage = new St.Label({text: t('Загрузка контекста…'), style_class: 'ai-settings-row-detail'});
    usage.clutter_text.line_wrap = true;
    const scope = new St.Label({text: '', style_class: 'ai-settings-row-detail'});
    scope.clutter_text.line_wrap = true;
    const choices = new St.BoxLayout({style_class: 'ai-context-choices', x_expand: true});
    const buttons = [16384, 32768, 65536].map(size => {
        const button = new St.Button({label: `${size / 1024}K`, style_class: 'ai-settings-action', can_focus: true});
        choices.add_child(button);
        return {size, button};
    });
    const refresh = new St.Button({label: t('Обновить состояние'), style_class: 'ai-settings-action', can_focus: true});
    const compress = new St.Button({label: t('Сжать контекст'), style_class: 'ai-settings-action', can_focus: true});
    const unavailable = new St.Label({text: '', style_class: 'ai-settings-row-detail'});
    unavailable.clutter_text.line_wrap = true;
    for (const child of [title, usage, scope, choices, refresh, compress, unavailable]) root.add_child(child);
    let disposed = false, pending = false, snapshot = null, error = null;
    let pollId = 0;
    root.connect('destroy', () => { disposed = true; if (pollId) GLib.Source.remove(pollId); });
    const render = () => {
        if (disposed) return;
        const estimate = snapshot?.estimated_input_tokens;
        const reserve = snapshot?.reserved_output_tokens;
        const required = Number.isFinite(snapshot?.required_tokens) ? snapshot.required_tokens :
            Number.isFinite(estimate) && Number.isFinite(reserve) ? estimate + reserve : null;
        if (snapshot) {
            usage.text = estimate === null || estimate === undefined
                ? t('Оценка появится после запроса.')
                : `${t('Занятость контекста (оценка):')} ${estimate} + ${reserve ?? '—'} ${t('токенов резерва')}`;
            scope.text = snapshot.provider_scope === 'api'
                ? t('Для API это локальный бюджет запроса, не настройка удалённой модели.')
                : t('Для локальной модели размер применяется к запросам.');
        }
        if (error) usage.text = error;
        for (const {size, button} of buttons) {
            const selected = size === snapshot?.context_tokens;
            button.label = `${selected ? '✓ ' : ''}${size / 1024}K`;
            button.reactive = Boolean(snapshot) && !pending && !snapshot.busy && !selected &&
                (size > snapshot.context_tokens || required === null || size >= required);
        }
        refresh.reactive = !pending;
        compress.reactive = Boolean(snapshot) && !pending && !snapshot.busy;
        unavailable.text = snapshot?.compression?.state === 'running'
            ? t('Идёт сжатие контекста. Это может занять несколько минут.')
            : snapshot?.compression?.state === 'failed'
            ? t('Не удалось сжать контекст. Прежняя история сохранена.')
            : snapshot?.compression?.state === 'completed'
            ? snapshot.compression.changed === false ? t('Сжатие не требуется.') : t('Контекст сжат.') : '';
    };
    const load = async () => {
        if (pending || disposed) return;
        pending = true; error = null; render();
        try { const result = await runtime.request('POST', '/v1/workspace/context/status', {}); if (!disposed) snapshot = result; }
        catch (_) { if (!disposed) { snapshot = null; error = t('Не удалось загрузить настройки контекста.'); } }
        finally { if (!disposed) { pending = false; render(); } }
    };
    for (const {size, button} of buttons) button.connect('clicked', async () => {
        if (!button.reactive || pending || disposed) return;
        pending = true; error = null; render();
        try { const result = await runtime.request('POST', '/v1/workspace/context/update', {context_tokens: size}, 120000); if (!disposed) snapshot = result; }
        catch (failure) {
            if (!disposed) error = failure?.code === 'context_too_small'
                ? t('Текущий контекст не помещается в выбранный размер. Сначала сожмите контекст.')
                : failure?.code === 'context_apply_failed'
                ? t('Не удалось перенастроить Ollama. Прежний размер сохранён.')
                : failure?.code === 'workspace_model_busy'
                ? t('Дождитесь завершения текущего запроса и обновите состояние.')
                : t('Не удалось изменить контекст. Обновите состояние.');
        }
        finally { if (!disposed) { pending = false; render(); } }
    });
    refresh.connect('clicked', load);
    compress.connect('clicked', async () => {
        if (!compress.reactive || pending || disposed) return;
        pending = true; error = null; render();
        try { const result = await runtime.request('POST', '/v1/workspace/context/compress', {}); if (!disposed) snapshot = result; }
        catch (failure) { if (!disposed) error = failure?.code === 'workspace_model_busy'
            ? t('Дождитесь завершения текущего запроса и обновите состояние.')
            : t('Не удалось сжать контекст. Прежняя история сохранена.'); }
        finally { if (!disposed) { pending = false; render(); } }
    });
    pollId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1500, () => {
        if (disposed) return GLib.SOURCE_REMOVE;
        load(); return GLib.SOURCE_CONTINUE;
    });
    load();
    return root;
}
