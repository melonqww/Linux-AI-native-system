const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

class Actor {
    constructor(props = {}) {
        Object.assign(this, props);
        this.children = [];
        this.handlers = {};
        this.text = this.text || '';
        this.clutter_text = {connect: (signal, cb) => { this.handlers[signal] = cb; }};
    }
    connect(signal, callback) { this.handlers[signal] = callback; }
    add_child(actor) { this.children.push(actor); }
    destroy_all_children() { this.children = []; }
    set_text(text) { this.text = text; this.handlers['text-changed']?.(); }
    get_text() { return this.text; }
    click() { if (this.reactive !== false) this.handlers.clicked?.(); }
    destroy() { this.handlers.destroy?.(); }
}
class PasswordEntry extends Actor {}
const St = {BoxLayout: Actor, Button: Actor, Label: Actor, Entry: Actor, PasswordEntry};
const source = fs.readFileSync('apps/desktop-panel/gnome-extension/api-settings.js', 'utf8')
    .replace("import St from 'gi://St';", '')
    .replace("import {t} from './i18n.js';", '').replace('export function createApiSettings', 'function createApiSettings') + '\nthis.createApiSettings = createApiSettings;';
const context = {St, t: require('./load-i18n.cjs').t}; vm.runInNewContext(source, context);
const tick = () => new Promise(resolve => setImmediate(resolve));

(async () => {
    let enabled = false, connected = false, fail = null, defer = null, release, deferConnect = false, releaseConnect;
    const calls = [];
    const entries = Array.from({length: 60}, (_, i) => ({name: `model-${String(i).padStart(2, '0')}`, enabled: false}));
    const settings = () => ({enabled, catalog_loaded: connected, has_key: connected,
        credential_storage: 'system', base_url: connected ? 'https://example.test/v1' : ''});
    const runtime = {async request(method, route, payload) {
        calls.push({method, route, payload});
        if (fail) { const code = fail; fail = null; throw {code}; }
        if (route.endsWith('/settings')) {
            if (typeof payload.enabled === 'boolean') enabled = payload.enabled;
            return settings();
        }
        if (route.endsWith('/connect')) {
            if (deferConnect) return new Promise(resolve => { releaseConnect = () => resolve(settings()); });
            connected = true; return settings();
        }
        if (!route.endsWith('/models')) throw new Error(`unexpected ${route}`);
        if (payload.name) entries.find(model => model.name === payload.name).enabled = payload.enabled;
        if (payload.all) for (const model of entries) model.enabled = payload.enabled;
        const filtered = connected ? entries.filter(model => model.name.includes(payload.search)) : [];
        const result = {...settings(), models: filtered.slice(payload.offset, payload.offset + 50).map(model => ({...model})),
            offset: payload.offset, next_offset: payload.offset + 50 < filtered.length ? payload.offset + 50 : null,
            total: connected ? entries.length : 0, filtered_total: filtered.length,
            enabled_count: entries.filter(model => model.enabled).length};
        if (defer === payload.search) { defer = null; return new Promise(resolve => { release = () => resolve(result); }); }
        return result;
    }};

    const root = context.createApiSettings({runtime, onBack() {}});
    await tick();
    const card = root.children[1], catalog = root.children[2];
    const toggle = card.children[2].children[1], url = card.children[3], key = card.children[4],
        connect = card.children[5], status = card.children[6], storage = card.children[7];
    const search = catalog.children[1], all = catalog.children[2].children[0], none = catalog.children[2].children[1],
        count = catalog.children[3], rows = catalog.children[4], previous = catalog.children[5].children[0],
        next = catalog.children[5].children[1], reload = catalog.children[6];
    assert(key instanceof PasswordEntry);
    assert.equal(all.reactive, false);
    assert.equal(toggle.checked, false);
    url.set_text('https://example.test/v1'); key.set_text('secret-value');
    connect.click(); await tick();
    assert.equal(key.get_text(), '');
    assert.equal(calls.find(call => call.route.endsWith('/connect')).payload.api_key, 'secret-value');
    assert.match(storage.text, /системном/); assert.equal(rows.children.length, 50);
    assert.equal(next.reactive, true); assert.equal(previous.reactive, false);
    toggle.click(); await tick(); assert.equal(toggle.checked, true);
    rows.children[0].children[1].click(); await tick(); assert.equal(entries[0].enabled, true);
    all.click(); await tick(); assert(entries.every(model => model.enabled));
    none.click(); await tick(); assert(entries.every(model => !model.enabled));
    next.click(); await tick(); assert.equal(rows.children.length, 10); assert.equal(previous.reactive, true);
    assert.equal(calls.filter(call => call.route.endsWith('/models')).at(-1).payload.offset, 50);
    previous.click(); await tick(); assert.equal(rows.children.length, 50);
    search.set_text('model-59'); await tick(); assert.equal(rows.children.length, 1);
    assert.equal(rows.children[0].children[0].text, 'model-59'); assert.match(count.text, /найдено 1/);

    defer = 'model-0'; search.set_text('model-0'); await tick();
    search.set_text('model-59'); release(); await tick(); await tick();
    assert.equal(rows.children[0].children[0].text, 'model-59');
    assert.equal(calls.filter(call => call.route.endsWith('/models')).at(-1).payload.search, 'model-59');
    fail = 'workspace_model_busy'; toggle.click(); await tick();
    assert.match(status.text, /Дождитесь/); assert.equal(toggle.checked, true);
    reload.click(); await tick(); assert.match(status.text, /Каталог загружен/);
    key.set_text('private'); assert.equal(all.reactive, false);
    root.destroy(); assert.equal(key.get_text(), '');

    const second = context.createApiSettings({runtime, onBack() {}}); await tick();
    const secondCard = second.children[1], secondKey = secondCard.children[4], secondConnect = secondCard.children[5];
    secondKey.set_text('secret-while-pending');
    deferConnect = true; secondConnect.click(); await tick();
    assert.equal(secondConnect.reactive, false); assert.equal(secondKey.clutter_text.editable, false);
    const countBeforeDestroy = calls.length;
    second.destroy(); assert.equal(secondKey.get_text(), '');
    releaseConnect(); await tick();
    assert.equal(calls.length, countBeforeDestroy);
    console.log('API settings behavior passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
