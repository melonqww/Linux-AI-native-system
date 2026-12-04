import St from 'gi://St';
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Pango from 'gi://Pango';
import {t} from './i18n.js';

// One selected file is explicit consent for this preparation only.
export function createChatAttachments({runtime, chooseFile, onChanged = () => {}}) {
    const actor = new St.BoxLayout({style_class: 'ai-attachment-tray', x_expand: true});
    const tile = new St.Widget({layout_manager: new Clutter.BinLayout(), style_class: 'ai-attachment-tile'});
    const open = new St.Button({style_class: 'ai-attachment-open', can_focus: true,
        accessible_name: t('Открыть вложение')});
    const icon = new St.Icon({icon_name: 'text-x-generic-symbolic', style_class: 'ai-attachment-icon'});
    open.set_child(icon);
    const remove = new St.Button({style_class: 'ai-attachment-remove', label: '×', can_focus: true,
        accessible_name: t('Удалить вложение'), x_align: Clutter.ActorAlign.END, y_align: Clutter.ActorAlign.START});
    tile.add_child(open);
    tile.add_child(remove);
    const details = new St.BoxLayout({vertical: true, style_class: 'ai-attachment-details', x_expand: true});
    const name = new St.Label({style_class: 'ai-attachment-name'});
    name.clutter_text.ellipsize = Pango.EllipsizeMode.END;
    const state = new St.Label({style_class: 'ai-attachment-state'});
    details.add_child(name);
    details.add_child(state);
    const retry = new St.Button({label: t('Повторить проверку'), style_class: 'ai-attachment-retry', can_focus: true});
    retry.hide();
    details.add_child(retry);
    actor.add_child(tile);
    actor.add_child(details);
    actor.hide();
    let item = null, generation = 0, timer = 0, disposed = false, busy = false, picking = false;
    const terminal = new Set(['completed', 'partial', 'failed', 'cancelled', 'interrupted']);
    const stopTimer = () => { if (timer) GLib.Source.remove(timer); timer = 0; };
    const notify = () => { if (!disposed) onChanged(); };
    const cancel = async jobId => {
        if (!jobId) return;
        try { await runtime.request('POST', '/v1/attachments/cancel', {job_id: jobId}); } catch (_) {}
    };
    const reset = (cancelJob = true) => {
        generation++; stopTimer();
        const old = item; item = null;
        if (cancelJob && old?.jobId && !terminal.has(old.state)) cancel(old.jobId);
        if (!disposed) { actor.hide(); notify(); }
    };
    const render = () => {
        if (disposed || !item) return;
        name.text = item.name;
        state.text = item.openError ? t('Не удалось открыть файл') : item.error ? t('Не удалось обработать файл') :
            item.sourceId ? (item.state === 'partial' ? t('Текст извлечён частично') : t('Готово')) : t('Обработка файла…');
        if (item.retryable) retry.show(); else retry.hide();
        actor.show(); notify();
    };
    const apply = result => {
        item.pollFailures = 0; item.retryable = false; item.openError = false;
        item.jobId = result.job_id || item.jobId;
        item.state = result.state;
        item.name = result.source_name || item.name;
        item.sourceId = ['completed', 'partial'].includes(result.state) ? result.source_id : null;
        item.error = terminal.has(result.state) && !item.sourceId;
        render();
    };
    const poll = async token => {
        timer = 0;
        if (disposed || token !== generation || !item?.jobId) return;
        try {
            const result = await runtime.request('POST', '/v1/attachments/status', {job_id: item.jobId});
            if (disposed || token !== generation || !item) return;
            apply(result);
            if (!terminal.has(item.state)) schedule(token);
        } catch (error) {
            if (disposed || token !== generation || !item) return;
            const status = Number(error?.status || 0);
            const transient = status === 0 || status === 429 || status >= 500;
            item.pollFailures = (item.pollFailures || 0) + 1;
            if (transient && item.pollFailures <= 3) { schedule(token, 1000 * item.pollFailures); return; }
            item.error = true; item.retryable = transient; render();
        }
    };
    const schedule = (token, delay = 1000) => { stopTimer(); timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, delay, () => { poll(token); return GLib.SOURCE_REMOVE; }); };
    const addPath = async path => {
        if (disposed || busy || item || typeof path !== 'string' || !path.startsWith('/') || path.includes('\0')) return false;
        const token = ++generation;
        item = {path, name: GLib.path_get_basename(path), state: 'preparing', jobId: null, sourceId: null, error: false};
        render();
        try {
            const result = await runtime.request('POST', '/v1/attachments/prepare', {path});
            if (disposed || token !== generation || !item) { cancel(result?.job_id); return false; }
            apply(result);
            if (!terminal.has(item.state) && item.jobId) schedule(token);
            else if (!terminal.has(item.state)) { item.error = true; render(); }
            return true;
        } catch (_) {
            if (!disposed && token === generation && item) { item.error = true; render(); }
            return false;
        }
    };
    const addFromPicker = async () => {
        if (disposed || busy || picking || item) return false;
        picking = true; notify(); const token = generation;
        try {
            const path = await chooseFile();
            if (disposed || token !== generation || !path) return false;
            return await addPath(path);
        } catch (_) { return false; }
        finally { picking = false; notify(); }
    };
    open.connect('clicked', () => {
        if (!item || disposed) return;
        try { Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(item.path).get_uri(), null); }
        catch (_) { item.openError = true; render(); }
    });
    retry.connect('clicked', () => {
        if (busy || !item?.jobId || !item.retryable) return;
        item.error = false; item.retryable = false; item.pollFailures = 0; render(); poll(generation);
    });
    remove.connect('clicked', () => { if (!busy) reset(); });
    const destroy = () => { if (disposed) return; reset(); disposed = true; };
    actor.connect('destroy', destroy);
    return {actor, addFromPicker, addPath,
        canSubmit: () => !busy && !picking && (!item || Boolean(item.sourceId)),
        takeForSubmit: () => item?.sourceId ? [{source_id: item.sourceId}] : [],
        commitSubmitted: () => reset(false), hasAttachment: () => Boolean(item),
        snapshotReady: () => !busy && item?.sourceId ? {...item} : null,
        restoreReady: snapshot => {
            if (disposed || busy || item || !snapshot?.sourceId || !snapshot.path?.startsWith('/')) return;
            item = {...snapshot}; generation++; render();
        },
        isBusy: () => busy || picking || Boolean(item && !item.sourceId && !item.error),
        sourceName: () => item?.name ?? null,
        clear: () => reset(), setBusy: value => { busy = Boolean(value); remove.reactive = !busy; open.reactive = !busy; retry.reactive = !busy; }, destroy};
}
