/** Art des PowerDNS-Dienstes fuer die Anzeige. PowerDNS meldet "authoritative"; andere Werte erscheinen wie gemeldet. */
export function daemonTypeLabel(type, t) {
    return type === 'authoritative' ? t('dashboard.daemonAuthoritative') : (type || '')
}
