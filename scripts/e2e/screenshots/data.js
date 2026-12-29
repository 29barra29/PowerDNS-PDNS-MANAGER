// Beispielfirma der Produktbilder, je Sprache. Nur Dokumentationswerte: example.com/.net/.org (RFC 2606),
// 192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24 (RFC 5737), 2001:db8::/32 (RFC 3849).
// Neue Texte immer in beiden Sprachen pflegen; Namen, die im Bild stehen, gehoeren hierher und nicht in seed.js/shoot.js.

const TEXT = {
  de: {
    users: {
      admin: { username: 'anna.becker', display_name: 'Anna Becker' },
      ops: { username: 'jonas.weber', display_name: 'Jonas Weber' },
      web: { username: 'mira.schulz', display_name: 'Mira Schulz' },
    },
    servers: {
      ns1: ['Nameserver 1', 'Rechenzentrum Frankfurt, Primary'],
      ns2: ['Nameserver 2', 'Rechenzentrum Nürnberg, Primary'],
      ns3: ['Nameserver 3', 'Externer Standort, Secondary per AXFR'],
    },
    acmeToken: 'Certbot Webserver',
    customers: 'kunden',
    internal: 'intern',
    office: 'standort',
    officeText: 'Büro Köln: Gebäude 3, Empfang im Erdgeschoss',
    officeTextNew: 'Büro Köln: Gebäude 5, Empfang im 1. Stock, Zufahrt über Hofstraße',
  },
  en: {
    users: {
      admin: { username: 'emma.clark', display_name: 'Emma Clark' },
      ops: { username: 'james.miller', display_name: 'James Miller' },
      web: { username: 'olivia.hughes', display_name: 'Olivia Hughes' },
    },
    servers: {
      ns1: ['Nameserver 1', 'Frankfurt site, primary'],
      ns2: ['Nameserver 2', 'Amsterdam site, primary'],
      ns3: ['Nameserver 3', 'Off-site backup, secondary via AXFR'],
    },
    acmeToken: 'Certbot web server',
    customers: 'customers',
    internal: 'internal',
    office: 'office',
    officeText: 'Zürich office: building 3, reception on the ground floor',
    officeTextNew: 'Zürich office: building 5, reception on the 1st floor, access via Café Rössli',
  },
}

const NS = ['ns1.example.com.', 'ns2.example.com.', 'ns3.example.com.']
const REV4 = '2.0.192.in-addr.arpa.'
const REV4B = '100.51.198.in-addr.arpa.'
const REV6 = '0.1.0.0.8.b.d.0.1.0.0.2.ip6.arpa.' // 2001:db8:10::/48

/** ip6.arpa-Name zu 2001:db8:10::<hex> */
const ptr6 = (hex) => `${hex.padStart(20, '0').split('').reverse().join('.')}.${REV6}`

/** Hauptzone example.com: [Name relativ, Typ, TTL, Werte] */
function mainRecords(L) {
  return [
    ['@', 'A', 3600, ['192.0.2.80']],
    ['api', 'A', 3600, ['192.0.2.71']],
    ['mail', 'A', 3600, ['192.0.2.25']],
    ['ns1', 'A', 86400, ['192.0.2.11']],
    ['ns2', 'A', 86400, ['192.0.2.12']],
    ['ns3', 'A', 86400, ['192.0.2.13']],
    ['@', 'AAAA', 3600, ['2001:db8:10::80']],
    ['api', 'AAAA', 3600, ['2001:db8:10::81']],
    ['mail', 'AAAA', 3600, ['2001:db8:10::25']],
    ['www', 'CNAME', 3600, ['example.com.']],
    ['autodiscover', 'CNAME', 3600, ['mail.example.com.']],
    ['ftp', 'CNAME', 3600, ['example.com.']],
    ['@', 'MX', 3600, ['10 mail.example.com.', '20 mx2.example.net.']],
    ['@', 'TXT', 3600, ['"v=spf1 mx -all"']],
    ['_dmarc', 'TXT', 3600, ['"v=DMARC1; p=none; rua=mailto:dmarc@example.com"']],
    // oeffentlicher Beispielschluessel aus RFC 8463
    ['mail2026._domainkey', 'TXT', 3600, ['"v=DKIM1; k=ed25519; p=11qYAYKxCrfVS/7TyWQHOg7hcvPapiMlrwIaaPcHURo="']],
    [L.office, 'TXT', 3600, [`"${L.officeText}"`]],
    ['@', 'CAA', 3600, ['0 issue "letsencrypt.org"', '0 iodef "mailto:security@example.com"']],
    ['_submission._tcp', 'SRV', 3600, ['0 1 587 mail.example.com.']],
    ['_imaps._tcp', 'SRV', 3600, ['0 1 993 mail.example.com.']],
  ]
}

/** Weitere Zonen: Name, letzter Aenderungstag (Arbeitstage zurueck), Aenderungen an diesem Tag, Records */
function otherZones(L) {
  return [
    ['example.net.', 9, 2, [
      ['@', 'A', 3600, ['198.51.100.80']], ['www', 'CNAME', 3600, ['example.net.']],
      ['mx2', 'A', 3600, ['198.51.100.25']], ['@', 'MX', 3600, ['10 mx2.example.net.']],
      ['@', 'TXT', 3600, ['"v=spf1 mx -all"']],
    ]],
    ['example.org.', 23, 1, [
      ['@', 'A', 3600, ['203.0.113.80']], ['www', 'CNAME', 3600, ['example.org.']],
      ['@', 'TXT', 3600, ['"v=spf1 -all"']],
    ]],
    [`${L.customers}.example.com.`, 6, 4, [['@', 'A', 3600, ['192.0.2.85']], ['login', 'A', 3600, ['192.0.2.86']]]],
    [`${L.internal}.example.com.`, 15, 3, [['git', 'A', 3600, ['192.0.2.60']], ['wiki', 'A', 3600, ['192.0.2.61']]]],
    ['shop.example.com.', 3, 2, [['@', 'A', 300, ['198.51.100.90']], ['www', 'CNAME', 300, ['shop.example.com.']]]],
    ['status.example.net.', 41, 1, [['@', 'A', 3600, ['203.0.113.90']]]],
    [REV4, 4, 1, [
      [`11.${REV4}`, 'PTR', 86400, ['ns1.example.com.']], [`12.${REV4}`, 'PTR', 86400, ['ns2.example.com.']],
      [`13.${REV4}`, 'PTR', 86400, ['ns3.example.com.']], [`25.${REV4}`, 'PTR', 86400, ['mail.example.com.']],
      [`80.${REV4}`, 'PTR', 86400, ['example.com.']], [`81.${REV4}`, 'PTR', 86400, ['api.example.com.']],
    ]],
    [REV4B, 9, 1, [[`25.${REV4B}`, 'PTR', 86400, ['mx2.example.net.']]]],
    [REV6, 4, 1, [[ptr6('25'), 'PTR', 86400, ['mail.example.com.']], [ptr6('80'), 'PTR', 86400, ['example.com.']]]],
  ]
}

/** Text fuer das Bild der Mehrfachbearbeitung: zweiter Standort fuer Web und API, neue Namen blog und cdn */
const BULK_TEXT = `example.com.       300  IN A      198.51.100.80
example.com.       300  IN AAAA   2001:db8:20::80
api.example.com.   300  IN A      198.51.100.81
blog.example.com.  3600 IN CNAME  www.example.com.
cdn.example.com.   300  IN A      198.51.100.82
cdn.example.com.   300  IN A      198.51.100.83
`

module.exports = { TEXT, NS, mainRecords, otherZones, BULK_TEXT }
