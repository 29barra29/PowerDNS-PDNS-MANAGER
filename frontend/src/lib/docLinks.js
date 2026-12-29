// Links auf die Dokumentation im Repository. Deutsch und Englisch sind eigene Dateien; alle anderen Sprachen der
// Oberflaeche bekommen die englische (3.0.2; vorher immer die deutsche).
const REPO_FILES = 'https://github.com/29barra29/PowerDNS-PDNS-MANAGER/blob/main'

export function isGerman(lang) {
    return String(lang || '').toLowerCase().split('-')[0] === 'de'
}

export function installDocUrl(lang) {
    return `${REPO_FILES}/${isGerman(lang) ? 'INSTALL.md' : 'INSTALL.en.md'}`
}
