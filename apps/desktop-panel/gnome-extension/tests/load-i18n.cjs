const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require('node:path').join(__dirname, '../i18n.js'), 'utf8')
    .replace(/^export /gm, '') + '\nthis.api = {t, registerLanguages, setLanguage};';
const context = {};
vm.runInNewContext(source, context);
module.exports = context.api;
