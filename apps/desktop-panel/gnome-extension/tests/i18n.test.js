import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import {t, registerLanguages, setLanguage, availableLanguages, currentLanguage} from '../i18n.js';
import {activityLabel, runtimeErrorMessage} from '../panel-presenter.js';
import {sourceEvidenceText} from '../source-evidence.js';

const catalogs = ['ru', 'en'].map(code => JSON.parse(readFileSync(new URL(`../locales/${code}.json`, import.meta.url), 'utf8')));
const reset = () => { registerLanguages(catalogs); setLanguage('ru'); };

test('both shipped catalogs are complete and preserve every placeholder', () => {
    const [ru, en] = catalogs;
    assert.deepEqual(Object.keys(ru.messages).sort(), Object.keys(en.messages).sort());
    assert.ok(Object.keys(en.messages).length > 500);
    for (const [key, value] of Object.entries(en.messages)) {
        assert.equal(typeof value, 'string');
        assert.ok(value.length > 0, key);
        assert.doesNotMatch(value, /[А-Яа-яЁё]/u, key);
        assert.deepEqual((key.match(/\{\d+\}/g) ?? []).sort(), (value.match(/\{\d+\}/g) ?? []).sort(), key);
    }
});

test('language switching updates lazy presenter labels and preserves source data', () => {
    reset();
    assert.equal(activityLabel('documents.search'), 'Поиск документов');
    setLanguage('en');
    assert.equal(t('Настройки'), 'Settings');
    assert.equal(activityLabel('documents.search'), 'Document search');
    const source = 'Привет {1} — /home/sergey/Файл.pdf';
    assert.equal(t`Файл: ${source}`, `File: ${source}`);
    assert.equal(t`Найдено файлов: ${7}`, 'Files found: 7');
    assert.equal(runtimeErrorMessage('runtime_unavailable'), 'The core is not running or is unavailable.');
    setLanguage('ru');
    assert.equal(activityLabel('documents.search'), 'Поиск документов');
    assert.equal(t('Настройки'), 'Настройки');
});

test('new languages are discovered from data and incomplete translations fall back safely', () => {
    registerLanguages([...catalogs, {code: 'fr', name: 'Français', messages: {'Настройки': 'Paramètres', 'Файл: {0}': 'Fichier: {1}'}}]);
    assert.ok(availableLanguages().some(item => item.code === 'fr' && item.name === 'Français'));
    setLanguage('fr');
    assert.equal(t('Настройки'), 'Paramètres');
    assert.equal(t('Модели'), 'Модели');
    assert.equal(t`Файл: ${'data'}`, 'Файл: data');
    setLanguage('missing');
    assert.equal(currentLanguage(), 'ru');
    reset();
});

test('source references distinguish cited pages from model context and preserve excerpts', () => {
    reset();
    setLanguage('en');
    const evidence = [
        {id: 'S9', page: 12, start: 0, end: 20, excerpt: 'Русский текст {0}'},
        {id: 'S10', page: 13, start: 0, end: 18, excerpt: 'Other source text'},
    ];
    const cited = sourceEvidenceText({evidence, citations: ['S9']});
    assert.match(cited, /References in the answer:/);
    assert.match(cited, /Page 12/);
    assert.ok(cited.includes('Русский текст {0}'));
    assert.ok(!cited.includes('Page 13'));
    const context = sourceEvidenceText({evidence, citations: ['S999'], citation_warning: true});
    assert.match(context, /Excerpts sent to the model:/);
    assert.match(context, /Page 13/);
    assert.match(context, /unavailable references/);
    assert.equal(sourceEvidenceText({answer: 'old runtime'}), '');
    const page = sourceEvidenceText({evidence: [{id: 'S3', page: null, start: 9000, end: 9200, excerpt: 'page text'}]});
    assert.match(page, /Characters 9000–9200/);
    reset();
});

test('GNOME loader accepts catalog files dynamically and skips malformed entries', () => {
    const values = {'ru.json': JSON.stringify(catalogs[0]), 'fr.json': JSON.stringify({code: 'fr', name: 'Français', messages: {}}), 'en.json': 'invalid', 'wrong.json': JSON.stringify({code: 'de', name: 'Deutsch', messages: {}})};
    const files = Object.keys(values);
    let index = 0;
    let closed = false;
    let loaded;
    const context = {
        Gio: {FileQueryInfoFlags: {NOFOLLOW_SYMLINKS: 1}, FileType: {REGULAR: 1}},
        registerLanguages: value => { loaded = value; }, TextDecoder, log() {},
    };
    let source = readFileSync(new URL('../language-catalogs.js', import.meta.url), 'utf8')
        .replace(/^import .*;$/gm, '').replace('export function', 'function');
    source += '\nthis.load = loadLanguageCatalogs;';
    vm.runInNewContext(source, context);
    context.load({get_child: () => ({
        enumerate_children: () => ({next_file: () => index < files.length ? {get_name: () => files[index++], get_file_type: () => 1} : null, close() { closed = true; }}),
        get_child: name => ({load_contents: () => [true, new TextEncoder().encode(values[name])]}),
    })});
    assert.deepEqual(Array.from(loaded, value => value.code), ['ru', 'fr']);
    assert.equal(closed, true);
});

test('live switching recreates views, keeps the draft and disconnects old signals', () => {
    reset();
    const source = readFileSync(new URL('../extension.js', import.meta.url), 'utf8');
    const start = source.indexOf('    _detachPanel() {');
    const end = source.indexOf('\n    _attachPanel()', start);
    const removed = [];
    const methods = new Function('Main', 'setLanguage', `return ({${source.slice(start, end).replace('\n    _changeLanguage()', ',\n    _changeLanguage()')}});`)(
        {layoutManager: {disconnect: id => removed.push(id)}}, setLanguage);
    let destroyed = false;
    let draft;
    let tab;
    const view = {
        ...methods, _monitorChangedId: 1,
        _preferences: {get_string: () => 'en', disconnect: id => removed.push(id)},
        _panel: {_accentChangedId: 2, _selectedTab: 2, _workspace: {_entry: {get_text: () => 'Черновик {0}'}}, destroy: () => { destroyed = true; }},
        _attachPanel() { this._panel = {_selectTab: value => { tab = value; }, _workspace: {_entry: {set_text: value => { draft = value; }}}}; },
        _attachFallback() { assert.fail('unexpected fallback'); },
    };
    view._changeLanguage();
    assert.equal(currentLanguage(), 'en');
    assert.equal(destroyed, true);
    assert.deepEqual(removed, [1, 2]);
    assert.equal(draft, 'Черновик {0}');
    assert.equal(tab, 2);
    reset();
});
