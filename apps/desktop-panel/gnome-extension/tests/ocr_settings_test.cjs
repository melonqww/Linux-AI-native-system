const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

class Actor {
    constructor(props = {}) { Object.assign(this, props); this.children = []; this.handlers = {}; this.clutter_text = {}; this.visible = true; }
    connect(signal, callback) { this.handlers[signal] = callback; }
    add_child(actor) { this.children.push(actor); }
    hide() { this.visible = false; }
    show() { this.visible = true; }
    get_text() { return this.text || ''; }
    set_style(style) { this.style = style; }
    click() { if (this.reactive !== false) this.handlers.clicked?.(); }
    destroy() { this.handlers.destroy?.(); }
}
const St = {BoxLayout: Actor, Button: Actor, Label: Actor, Entry: Actor};
let nextTimer = 1;
const timers = new Map();
const GLib = {PRIORITY_DEFAULT: 0, SOURCE_REMOVE: false,
    timeout_add(_priority, _delay, callback) { const id = nextTimer++; timers.set(id, callback); return id; },
    Source: {remove(id) { timers.delete(id); }}};
const Pango = {WrapMode: {WORD_CHAR: 1}};
const source = fs.readFileSync('apps/desktop-panel/gnome-extension/ocr-settings.js', 'utf8')
    .replace(/import .* from 'gi:\/\/.*';/g, '')
    .replace("import {t} from './i18n.js';", '').replace("import {sourceEvidenceText} from './source-evidence.js';", '').replace('export function createOcrSettings', 'function createOcrSettings') + '\nthis.createOcrSettings = createOcrSettings;';
const context = {St, GLib, Pango, t: require('./load-i18n.cjs').t, sourceEvidenceText: require('./load-i18n.cjs').sourceEvidenceText}; vm.runInNewContext(source, context);
const tick = () => new Promise(resolve => setImmediate(resolve));
const fireTimer = async () => { const [id, callback] = timers.entries().next().value; timers.delete(id); callback(); await tick(); };

(async () => {
    let enabled = false, fail = false, current = null, resolveAsk, deferPoll = false, resolvePoll;
    const calls = [];
    const settings = () => ({enabled, available: true, model_available: true,
        engine: {tesseract_available: true, pdftoppm_available: true, languages: ['eng']}});
    const runtime = {async request(method, route, payload) {
        calls.push([route, payload]);
        if (fail) { fail = false; throw {code: 'ocr_unavailable'}; }
        if (route.endsWith('/settings')) { if (typeof payload.enabled === 'boolean') enabled = payload.enabled; return settings(); }
        if (route.endsWith('/prepare')) return {receipt_id: 'receipt'};
        if (route.endsWith('/start')) { current = {job_id: 'job', state: 'running', source_name: 'scan.png', page_count: 0, pages: []}; return current; }
        if (route.endsWith('/status')) {
            if (deferPoll && payload.job_id) return new Promise(resolve => { resolvePoll = resolve; });
            return current || {job: null};
        }
        if (route.endsWith('/cancel')) { current = {...current, state: 'cancelled'}; return current; }
        if (route.endsWith('/ask')) return new Promise(resolve => { resolveAsk = resolve; });
        throw new Error(`unexpected route ${route}`);
    }};
    const root = context.createOcrSettings({runtime, chooseFile: async () => '/home/user/scan.png', onBack() {}, accentColor: '#abc'});
    await tick();
    const card = root.children[3];
    const [state, engine, toggle, choose, cancel, document, preview, , question, ask, answer, refresh] = card.children;
    assert.equal(choose.reactive, false); assert.equal(ask.reactive, false);
    assert.match(engine.text, /автоматически/); assert.match(engine.text, /русского/);
    assert(!card.children.some(actor => ['English', 'Русский', 'Оба языка'].includes(actor.label)));
    toggle.click(); await tick(); assert.equal(choose.reactive, true);
    choose.click(); await tick();
    assert.equal(calls.filter(([r]) => r.endsWith('/prepare'))[0][1].path, '/home/user/scan.png');
    assert.equal(calls.filter(([r]) => r.endsWith('/start'))[0][1].receipt_id, 'receipt');
    assert.equal(choose.reactive, false); assert.equal(cancel.visible, true); assert.equal(timers.size, 1);
    current = {job_id: 'job', state: 'completed', source_id: 'source', source_name: 'scan.png', page_count: 1,
        pages: [{number: 1, method: 'ocr', text: 'The ticket costs 12 credits.'}]};
    await fireTimer(); assert.match(preview.text, /12 credits/); assert.match(document.text, /scan.png/);
    assert.equal(ask.reactive, true); assert.equal(timers.size, 0);
    question.text = 'How much?'; ask.click(); await tick();
    assert.equal(calls.filter(([r]) => r.endsWith('/ask'))[0][1].source_id, 'source');
    resolveAsk({answer: '12 credits. [S9]', source_name: 'scan.png', source_truncated: true,
        evidence: [{id: 'S9', page: 12, excerpt: 'The ticket costs 12 credits.'}], citations: ['S9']}); await tick();
    assert.match(answer.text, /12 credits/); assert.match(answer.text, /неполном/);
    assert.match(answer.text, /Страница 12/);
    current = {...current, state: 'partial', pages: [{number: 1, method: 'mixed', text: 'Native text retained.', error: 'engine_unavailable'}]};
    refresh.click(); await tick(); assert.match(preview.text, /Native text retained/); assert.match(preview.text, /готовый текст \+ OCR/);
    fail = true; refresh.click(); await tick(); assert.match(state.text, /недоступен/);
    refresh.click(); await tick(); assert.equal(ask.reactive, true);
    fail = true; toggle.click(); await tick(); assert.equal(enabled, true); assert.equal(toggle.label, 'Выключить');
    assert.match(state.text, /недоступен/);
    choose.click(); await tick(); assert.equal(timers.size, 1);
    cancel.click(); await tick(); assert.equal(cancel.visible, false); assert.equal(timers.size, 0);
    choose.click(); await tick(); assert.equal(timers.size, 1);
    root.destroy(); assert.equal(timers.size, 0);

    let resolveSelection;
    const second = context.createOcrSettings({runtime, chooseFile: () => new Promise(resolve => { resolveSelection = resolve; }), onBack() {}});
    await tick();
    const secondCard = second.children[3];
    const secondChoose = secondCard.children[3];
    // The server's latest job is active: cancel it before testing late file selection.
    secondCard.children[4].click(); await tick();
    const preparesBefore = calls.filter(([r]) => r.endsWith('/prepare')).length;
    secondChoose.click(); await tick(); second.destroy(); resolveSelection('/home/user/late.png'); await tick();
    assert.equal(calls.filter(([r]) => r.endsWith('/prepare')).length, preparesBefore);
    assert.equal(timers.size, 0);

    const third = context.createOcrSettings({runtime, chooseFile: async () => '/home/user/scan.png', onBack() {}});
    await tick();
    const thirdCard = third.children[3];
    thirdCard.children[3].click(); await tick();
    deferPoll = true;
    await fireTimer();
    thirdCard.children[2].click(); await tick();
    assert.equal(enabled, false);
    resolvePoll({job_id: 'job', state: 'completed', source_id: 'late', source_name: 'old', page_count: 1, pages: []});
    await tick();
    assert.equal(thirdCard.children[9].reactive, false);
    assert.equal(thirdCard.children[5].text, '');
    assert.equal(timers.size, 0);
    third.destroy();
    console.log('OCR settings behavior passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
