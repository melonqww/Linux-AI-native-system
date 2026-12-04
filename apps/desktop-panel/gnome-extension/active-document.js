import St from 'gi://St';
import {t} from './i18n.js';

// Active document mode is explicit: turning it off sends normal workspace requests.
export function createActiveDocument({runtime, onChanged = () => {}}) {
    const actor = new St.BoxLayout({style_class: 'ai-active-document', x_expand: true});
    const toggle = new St.Button({style_class: 'ai-active-document-toggle', can_focus: true, x_expand: true});
    const clear = new St.Button({label: '×', style_class: 'ai-active-document-clear', can_focus: true,
        accessible_name: t('Закрыть документ')});
    actor.add_child(toggle); actor.add_child(clear); actor.hide();
    let source = null, enabled = false, disposed = false, busy = false, clearing = false, loading = false, generation = 0, preferredMode = null, error = false;
    const notify = () => { if (!disposed) onChanged(); };
    const render = (changed = true) => {
        if (disposed) return;
        if (!source) { actor.hide(); if (changed) notify(); return; }
        toggle.label = error ? t('Не удалось закрыть документ') : `${enabled ? '✓ ' : ''}${t('Вопросы по документу')}: ${source.name}`;
        toggle.reactive = !busy && !clearing;
        clear.reactive = !busy && !clearing;
        actor.show(); if (changed) notify();
    };
    toggle.connect('clicked', () => { if (!busy && !clearing && source) { enabled = !enabled; error = false; render(); } });
    clear.connect('clicked', async () => {
        if (busy || clearing || !source) return;
        clearing = true; error = false; const token = ++generation; render();
        try {
            await runtime.request('POST', '/v1/attachments/clear', {});
            if (!disposed && generation === token) { source = null; enabled = false; }
        } catch (_) {
            if (!disposed && generation === token) error = true;
        } finally {
            if (!disposed && generation === token) { clearing = false; render(); }
        }
    });
    const load = async () => {
        loading = true; const token = ++generation; notify();
        try {
            const result = await runtime.request('POST', '/v1/attachments/active', {});
            if (disposed || generation !== token) return;
            source = result.source_id ? {id: result.source_id, name: result.source_name || t('Документ')} : null;
            enabled = Boolean(source) && (preferredMode ?? true); render();
        } catch (_) { /* Existing normal chat remains available on connection errors. */ }
        finally { if (!disposed && generation === token) { loading = false; notify(); } }
    };
    const destroy = () => { disposed = true; generation++; };
    actor.connect('destroy', destroy);
    return {actor, load, destroy,
        setBusy(value) { busy = Boolean(value); render(false); },
        canSubmit: () => !clearing && !loading,
        sources: () => enabled && source ? [{source_id: source.id}] : [],
        activate(id, name) { generation++; loading = false; source = {id, name: name || t('Документ')}; enabled = true; render(); },
        async reconcile(id) {
            const token = ++generation;
            try {
                const result = await runtime.request('POST', '/v1/attachments/active', {});
                if (disposed || generation !== token || result.source_id !== id) return false;
                source = {id, name: result.source_name || t('Документ')}; enabled = true; render();
                return true;
            } catch (_) { return false; }
        },
        snapshotMode: () => enabled,
        restoreMode(value) { preferredMode = Boolean(value); enabled = preferredMode && Boolean(source); render(); },
    };
}
