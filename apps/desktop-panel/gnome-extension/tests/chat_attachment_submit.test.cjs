const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const src = fs.readFileSync('apps/desktop-panel/gnome-extension/extension.js', 'utf8');
const start = src.indexOf('    async _submitEntry(entry) {');
const end = src.indexOf('\n    async _loadWorkspace()', start);
assert(start >= 0 && end > start);
const context = {t: s => s};
vm.runInNewContext(`class Chat {${src.slice(start, end)}}; this.Chat = Chat;`, context);
(async () => {
    const chat = new context.Chat(); let sent, fail = true, committed = 0, value = '', newFile = true, documentMode = true;
    const entry = {get_text: () => value, set_text: v => { value = v; }};
    Object.assign(chat, {_busy:false, _modelSelectionInFlight:false, _disposed:false,
        _attachments: {canSubmit: () => true, takeForSubmit: () => newFile ? [{source_id:'s'}] : [], sourceName: () => 'file.txt', commitSubmitted: () => committed++},
        _activeDocument: {canSubmit: () => true, sources: () => documentMode ? [{source_id:'s'}] : [], activate: () => {}, reconcile: () => {}},
        _runtime: {workspaceSubmit: async (text, files) => { sent = {text, files}; if (fail) throw Error('failure'); return {run_id:'run'}; }},
        _setBusy: (_e, v) => { chat._busy = v; }, _user: s => s, _append() {},
        _workspaceErrorNotice: e => e, _friendlyError: e => e.message, _rememberWorkspaceRun() {}, _startWorkspacePolling() {}});
    value = 'Question'; await chat._submitEntry(entry);
    assert.equal(value, 'Question'); assert.equal(committed, 0); assert.equal(chat._busy, false);
    assert.equal(sent.text, 'Question'); assert.equal(JSON.stringify(sent.files), '[{"source_id":"s"}]');
    fail = false; value = ''; await chat._submitEntry(entry);
    assert.equal(sent.text, 'Кратко изложи содержимое вложенного файла.'); assert.equal(committed, 1);
    assert.equal(chat._workspaceRunId, 'run'); assert.equal(chat._busy, true);
    newFile = false; value = 'Follow-up'; chat._busy = false; await chat._submitEntry(entry);
    assert.equal(JSON.stringify(sent.files), '[{"source_id":"s"}]'); assert.equal(committed, 1);
    documentMode = false; value = 'Open settings'; chat._busy = false; await chat._submitEntry(entry);
    assert.equal(JSON.stringify(sent.files), '[]');
    console.log('chat attachment submission passed');
})().catch(e => { console.error(e); process.exitCode = 1; });
