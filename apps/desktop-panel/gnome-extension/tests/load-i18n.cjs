const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require('node:path').join(__dirname, '../i18n.js'), 'utf8')
    .replace(/^export /gm, '') + '\nthis.api = {t, registerLanguages, setLanguage};';
const context = {};
vm.runInNewContext(source, context);
const evidenceSource = fs.readFileSync(require('node:path').join(__dirname, '../source-evidence.js'), 'utf8')
    .replace(/^import .*;$/gm, '').replace(/^export /gm, '') + '\nthis.sourceEvidenceText = sourceEvidenceText;';
const evidenceContext = {t: context.api.t};
vm.runInNewContext(evidenceSource, evidenceContext);
context.api.sourceEvidenceText = evidenceContext.sourceEvidenceText;
module.exports = context.api;
