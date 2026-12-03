import {t} from './i18n.js';

// These are runtime-owned excerpts, not page numbers guessed by the model.
export function sourceEvidenceText(result) {
    const evidence = Array.isArray(result?.evidence) ? result.evidence : [];
    if (!evidence.length) return '';
    const cited = new Set(Array.isArray(result.citations) ? result.citations : []);
    const references = evidence.filter(item => cited.has(item.id));
    const shown = references.length ? references : evidence;
    const heading = references.length ? t('Ссылки в ответе:') : t('Фрагменты, переданные модели:');
    const lines = shown.map(item => {
        const location = Number.isInteger(item.page)
            ? t`Страница ${item.page}`
            : t`Символы ${item.start}–${item.end}`;
        return `[${item.id}] ${location}\n${item.excerpt}${item.excerpt_truncated ? '…' : ''}`;
    });
    const warning = result.citation_warning ? t('\nМодель указала недоступные ссылки. Проверьте фрагменты источника.') : '';
    return `\n\n${heading}\n${lines.join('\n\n')}${warning}`;
}
