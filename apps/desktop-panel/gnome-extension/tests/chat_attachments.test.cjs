const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
class Actor {
    constructor(props = {}) { Object.assign(this, props); this.children = []; this.handlers = {}; this.visible = true; this.clutter_text = {}; }
    connect(name, fn) { this.handlers[name] = fn; }
    add_child(child) { this.children.push(child); }
    set_child(child) { this.child = child; }
    hide() { this.visible = false; }
    show() { this.visible = true; }
    click() { this.handlers.clicked?.(); }
    destroy() { this.handlers.destroy?.(); }
}
const St = {BoxLayout: Actor, Widget: Actor, Button: Actor, Label: Actor, Icon: Actor};
const Clutter = {BinLayout: class {}, ActorAlign: {END: 1, START: 2}};
let timerId = 0; const timers = new Map();
const GLib = {PRIORITY_DEFAULT: 0, SOURCE_REMOVE: false, path_get_basename: path => path.split('/').pop(),
    timeout_add(_p, _ms, cb) { timers.set(++timerId, cb); return timerId; }, Source: {remove(id) { timers.delete(id); }}};
const opened = []; let failOpen = false;
const Gio = {AppInfo: {launch_default_for_uri(uri) { if (failOpen) throw Error('open failed'); opened.push(uri); }}, File: {new_for_path(path) { return {get_uri: () => `file://${path}`}; }}};
const source = fs.readFileSync('apps/desktop-panel/gnome-extension/chat-attachments.js', 'utf8')
    .replace(/^import .*;\r?\n/gm, '').replace('export function createChatAttachments', 'function createChatAttachments') + '\nthis.createChatAttachments = createChatAttachments;';
const Pango = {EllipsizeMode: {END: 1}};
const context = {St, Clutter, Gio, GLib, Pango, t: s => s}; vm.runInNewContext(source, context);
const tick = () => new Promise(resolve => setImmediate(resolve));
(async () => {
    const calls = []; let pending, statusFailure = false; let current = {job_id: 'j', state: 'running', source_name: 'scan.pdf'};
    const runtime = {request(_method, route, data) { calls.push([route, data]);
        if (route.endsWith('prepare')) return pending ? new Promise(resolve => { pending = resolve; }) : Promise.resolve(current);
        if (route.endsWith('status')) return statusFailure ? Promise.reject({status: 503}) : Promise.resolve(current);
        return Promise.resolve({}); }};
    const ui = context.createChatAttachments({runtime, chooseFile: async () => '/home/a/scan.pdf'});
    assert.equal(ui.canSubmit(), true); assert.equal(ui.hasAttachment(), false);
    await ui.addFromPicker(); assert.equal(ui.canSubmit(), false); assert.equal(ui.sourceName(), 'scan.pdf');
    assert.equal(calls[0][1].path, '/home/a/scan.pdf');
    ui.actor.children[0].children[0].click(); assert.equal(opened[0], 'file:///home/a/scan.pdf');
    current = {...current, state: 'completed', source_id: 'source'};
    const cb = [...timers.values()][0]; timers.clear(); cb(); await tick();
    failOpen = true; ui.actor.children[0].children[0].click(); failOpen = false;
    assert.equal(ui.actor.children[1].children[1].text, 'Не удалось открыть файл');
    assert.equal(ui.canSubmit(), true); assert.equal(JSON.stringify(ui.takeForSubmit()), '[{"source_id":"source"}]');
    assert.equal(ui.hasAttachment(), true);
    const snapshot = ui.snapshotReady(); ui.setBusy(true); ui.actor.children[0].children[1].click();
    assert.equal(ui.hasAttachment(), true); ui.setBusy(false); ui.clear(); ui.restoreReady(snapshot);
    assert.equal(ui.sourceName(), 'scan.pdf'); ui.commitSubmitted(); assert.equal(ui.hasAttachment(), false);
    current = {job_id: 'j2', state: 'running'}; await ui.addPath('/home/a/other.txt');
    ui.actor.children[0].children[1].click(); await tick();
    assert(calls.some(([r, p]) => r.endsWith('/cancel') && p.job_id === 'j2'));
    assert.equal(timers.size, 0); assert.equal(ui.actor.visible, false);
    pending = true; const added = ui.addPath('/home/a/late.pdf'); await tick(); ui.clear(); pending({job_id:'late', state:'running'}); await added;
    assert(calls.some(([r,p]) => r.endsWith('/cancel') && p.job_id === 'late'));
    assert.equal(ui.hasAttachment(), false);
    pending = false; current = {job_id:'retry-job', state:'running'}; statusFailure = true;
    await ui.addPath('/home/a/retry.pdf');
    for (let i = 0; i < 4; i++) { const cb = [...timers.values()][0]; assert(cb); timers.clear(); cb(); await tick(); }
    assert.equal(timers.size, 0); assert.equal(ui.canSubmit(), false);
    const retry = ui.actor.children[1].children[2]; assert.equal(retry.visible, true);
    statusFailure = false; current = {job_id:'retry-job', state:'completed', source_id:'recovered'};
    retry.click(); await tick(); assert.equal(ui.canSubmit(), true); assert.equal(retry.visible, false);
    ui.destroy();
    let finishPicker;
    const picker = context.createChatAttachments({runtime, chooseFile: () => new Promise(resolve => { finishPicker = resolve; })});
    const choosing = picker.addFromPicker(); assert.equal(picker.canSubmit(), false);
    finishPicker(null); await choosing; assert.equal(picker.canSubmit(), true); picker.destroy();
    console.log('chat attachment lifecycle passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
