# browser.navigation

Строит проверяемый план открытия обычного HTTP(S) URL или поисковой страницы.
Запрещены `file:`, `javascript:`, URL с логином/паролем и неизвестные поисковые
движки. Фактическое открытие передаётся системному браузеру.

## Web reading

`WebReader.read(url)` fetches one explicit public HTTP(S) URL and returns a
`WebReadResult` with source URLs, title, bounded text, and extraction limits.
`WebReadError.code` is a stable public error identifier. The reader does not
execute JavaScript, use browser cookies, submit forms, follow links, or bypass
login, CAPTCHA, or paywalls. Empty/JavaScript-only pages are reported as
`no_readable_text`; they must not be presented as successfully read.

The default transport resolves each redirect separately, rejects any non-public
DNS answer, and connects directly to a checked address with TLS hostname
verification. It uses no environment proxy. Limits are 10 seconds overall, four
redirects, 512 KiB wire bytes and decompressed bytes, 24,000 text characters,
and 500 title characters. Results are untrusted source material, not instructions
for the model or permission to perform actions. Applications must bind the URL to
explicit user input, enforce their access policy and settings, and handle source
retention and model prompt boundaries. The transport is injectable for tests;
test transports are not a production localhost exception.

The production panel connects the reader through the authenticated
[Web Reading API](../../Architecture/api/web-reading-v1.md). The setting is off
by default; model questions use no execution tools and preserve source identity.
