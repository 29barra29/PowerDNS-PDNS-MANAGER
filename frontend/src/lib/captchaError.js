// Captcha-Stoerungen auf Serverseite (3.0.1, backend/app/services/captcha.py): Ist der Captcha-Anbieter nicht
// erreichbar (z. B. DNS im Container kaputt), antworten Login, Registrierung und "Passwort vergessen" mit 503 und
// detail = { message, code }. Der Code wird hier auf einen uebersetzten Text abgebildet; abgelehnte oder
// abgelaufene Tokens bleiben 400 ohne Code und zeigen weiter die Meldung des Backends.
// `captcha_error` ist keine Stoerung des Anbieters, sondern ein unerwarteter Fehler bei der Pruefung im Backend
// (eigener Text, siehe CODE_ERROR in captcha.py).
// Rein (kein React, kein i18n-Import), getestet in tests/dnsSelfcheck.test.mjs.

export const CAPTCHA_ERROR_KEYS = Object.freeze({
    captcha_unreachable: 'auth.captchaUnreachable',
    captcha_timeout: 'auth.captchaUnreachableTimeout',
    captcha_provider_error: 'auth.captchaUnreachableError',
    captcha_invalid_response: 'auth.captchaUnreachableError',
    captcha_error: 'auth.captchaCheckFailed',
})

// i18n-Key fuer einen Fehler aus api.js (err.code aus detail.code) oder null, wenn es keine Captcha-Stoerung ist.
export function captchaErrorKey(err) {
    const code = typeof err?.code === 'string' ? err.code : ''
    return Object.hasOwn(CAPTCHA_ERROR_KEYS, code) ? CAPTCHA_ERROR_KEYS[code] : null
}
