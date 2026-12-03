const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

class Actor {
    constructor(props = {}) { Object.assign(this, props); this.children = []; this.handlers = {}; this.clutter_text = {connect: (name, callback) => { this.handlers[name] = callback; }}; this.visible = true; }
    connect(signal, callback) { this.handlers[signal] = callback; }
    add_child(actor) { this.children.push(actor); }
    hide() { this.visible = false; }
    show() { this.visible = true; }
    get_text() { return this.text || ''; }
    click() { if (this.reactive !== false) this.handlers.clicked?.(); }
    edit(value) { this.text = value; this.handlers['text-changed']?.(); }
    destroy() { this.handlers.destroy?.(); }
}
const St = {BoxLayout: Actor, Button: Actor, Label: Actor, Entry: Actor};
const source = fs.readFileSync('apps/desktop-panel/gnome-extension/web-settings.js', 'utf8')
    .replace("import St from 'gi://St';", '').replace("import {t} from './i18n.js';", '').replace("import {sourceEvidenceText} from './source-evidence.js';", '').replace('export function createWebSettings', 'function createWebSettings') + '\nthis.createWebSettings = createWebSettings;';
const context = {St, t: require('./load-i18n.cjs').t, sourceEvidenceText: require('./load-i18n.cjs').sourceEvidenceText}; vm.runInNewContext(source, context);
const tick = () => new Promise(resolve => setImmediate(resolve));
(async () => {
    let enabled = false; let calls = []; let fail = false; let deferRead = false; let resolveRead;
    const runtime = {async request(method, route, payload) {
        calls.push([route, payload]);
        if (fail) { fail = false; throw {code: 'web_timeout'}; }
        if (route.endsWith('/settings')) { if (typeof payload.enabled === 'boolean') enabled = payload.enabled; return {available: true, enabled, model_available: true}; }
        if (route.endsWith('/read')) {
            const result = {source_id: 'id', title: 'Title', final_url: 'https://example.org/', text: 'fact', truncated: false};
            if (deferRead) return new Promise(resolve => { resolveRead = () => resolve(result); });
            return result;
        }
        return {answer: 'Fact.', source_url: 'https://example.org/', source_truncated: true};
    }};
    const root = context.createWebSettings({runtime, onBack() {}}); await tick();
    const card = root.children[1];
    const [status, toggle, url, read, sourceLabel, question, ask, answer, retry] = card.children;
    assert.equal(read.reactive, false);
    toggle.click(); await tick(); assert.equal(read.reactive, true);
    url.edit('https://example.org/'); fail = true; read.click(); await tick();
    assert.match(status.text, /ожидания/); assert.equal(retry.visible, true);
    url.edit('https://changed.example/');
    assert.equal(retry.visible, false); assert.equal(ask.reactive, false);
    read.click(); await tick(); assert.match(sourceLabel.text, /fact/); assert.equal(ask.reactive, true);
    assert.equal(calls.filter(([r]) => r.endsWith('/read'))[1][1].url, 'https://changed.example/');
    question.text = 'What?'; ask.click(); await tick(); assert.match(answer.text, /Fact/);
    assert.match(answer.text, /https:\/\/example.org\//); assert.match(answer.text, /неполном/);
    assert.equal(calls.filter(([r]) => r.endsWith('/ask'))[0][1].source_id, 'id');
    url.edit('https://third.example/'); assert.equal(ask.reactive, false); assert.equal(sourceLabel.text, '');
    assert.equal(answer.text, '');
    deferRead = true; read.click(); await tick();
    url.edit('https://fourth.example/'); resolveRead(); await tick();
    assert.equal(ask.reactive, false); assert.equal(sourceLabel.text, '');
    assert.match(status.text, /изменён/); deferRead = false;
    toggle.click(); await tick(); assert.equal(ask.reactive, false); assert.equal(sourceLabel.text, '');
    assert.equal(calls.filter(([r]) => r.endsWith('/read')).length, 3);
    root.destroy(); console.log('web settings behavior passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
