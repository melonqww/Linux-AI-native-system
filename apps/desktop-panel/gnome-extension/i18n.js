// Pure translation core; catalog discovery belongs to the GNOME adapter.
let catalogs = new Map();
let language = 'ru';
const fallback = {code: 'ru', name: 'Русский', messages: {}};

export function registerLanguages(values) {
    const next = new Map([['ru', fallback]]);
    for (const value of values) {
        if (!value || !/^[a-z]{2,3}(?:-[A-Za-z0-9]+)*$/.test(value.code ?? '') ||
            typeof value.name !== 'string' || !value.name.trim() ||
            !value.messages || typeof value.messages !== 'object' || Array.isArray(value.messages))
            continue;
        if (Object.values(value.messages).some(message => typeof message !== 'string'))
            continue;
        const placeholders = text => JSON.stringify((text.match(/\{\d+\}/g) ?? []).sort());
        const messages = Object.fromEntries(Object.entries(value.messages)
            .filter(([key, text]) => placeholders(key) === placeholders(text)));
        next.set(value.code, {code: value.code, name: value.name, messages});
    }
    catalogs = next;
    setLanguage(language);
}

export function availableLanguages() {
    return [...catalogs.values()].map(({code, name}) => ({code, name}));
}

export function setLanguage(code) {
    language = catalogs.has(code) ? code : 'ru';
    return language;
}

export function currentLanguage() { return language; }

export function t(source, ...values) {
    const tagged = Array.isArray(source);
    const key = tagged ? source.map((part, index) => part + (index < values.length ? `{${index}}` : '')).join('') : source;
    const messages = catalogs.get(language)?.messages ?? {};
    const base = catalogs.get('ru')?.messages ?? {};
    const translated = Object.hasOwn(messages, key) ? messages[key] : Object.hasOwn(base, key) ? base[key] : key;
    if (!tagged) return translated;
    // Substitute once: source text containing placeholders is never reinterpreted.
    return translated.replace(/\{(\d+)\}/g, (match, index) => index < values.length ? String(values[index]) : match);
}

registerLanguages([]);
