import Gio from 'gi://Gio';
import {registerLanguages} from './i18n.js';

export function loadLanguageCatalogs(extensionDir) {
    const values = [];
    const directory = extensionDir.get_child('locales');
    let enumerator;
    try {
        enumerator = directory.enumerate_children('standard::name,standard::type', Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, null);
        let info;
        while ((info = enumerator.next_file(null))) {
            const name = info.get_name();
            if (info.get_file_type() !== Gio.FileType.REGULAR || !/^[a-z]{2,3}(?:-[A-Za-z0-9]+)*\.json$/.test(name)) continue;
            try {
                const [ok, contents] = directory.get_child(name).load_contents(null);
                if (!ok || contents.length > 1024 * 1024) continue;
                const value = JSON.parse(new TextDecoder().decode(contents));
                if (value.code + '.json' === name) values.push(value);
            } catch {
                // An incomplete optional language must not prevent panel startup.
                log(`AI-native Linux: skipped language catalog ${name}`);
            }
        }
    } catch {
        log('AI-native Linux: language catalogs unavailable; using Russian');
    } finally {
        try { enumerator?.close(null); } catch { /* Keep the fallback usable. */ }
    }
    registerLanguages(values);
}
