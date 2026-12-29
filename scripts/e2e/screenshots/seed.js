// Beispielfirma im frisch gestarteten Panel anlegen (nach run.sh, vor shoot.js). Alles laeuft ueber die Panel-API mit
// den Konten der Firma, damit Verlauf, Fan-out und DNSSEC echte Daten sind. Direkt gesetzt werden nur Zeitstempel und
// Nummern des Protokolls (Datenbank) sowie die SOA-Serials (PowerDNS): sonst truege alles das Datum des Laufs.
const { request } = require('@playwright/test')
const { PanelApi, pdns, enc } = require('../ui/fixtures/api')
const { db } = require('../ui/fixtures/db')
const { ADMIN_PASSWORD, BASE_URL, PDNS } = require('../ui/fixtures/env')
const { TEXT, NS, mainRecords, otherZones } = require('./data')

const LANG = process.env.SHOTS_LANG || 'de'
const L = TEXT[LANG]
const MAIN = 'example.com.'
const DAY = 86_400_000

const fqdn = (name, zone) => (name === '@' ? zone : name.endsWith('.') ? name : `${name}.${zone}`)
const pad = (n) => String(n).padStart(2, '0')

const HOLIDAYS = ['12-24', '12-25', '12-26', '12-31', '01-01']
/** Der n-te Arbeitstag vor heute um hh:mm Uhr (Europe/Berlin) als Date. */
function workday(n, time) {
  let d = new Date()
  for (let left = n; left > 0;) {
    d = new Date(d.getTime() - DAY)
    if (![0, 6].includes(d.getUTCDay()) && !HOLIDAYS.includes(d.toISOString().slice(5, 10))) left -= 1
  }
  const day = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Berlin' }).format(d)
  const utc = new Date(`${day}T${time}:${pad((n * 23 + 11) % 60)}Z`)
  const berlin = new Date(`${new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Berlin', dateStyle: 'short', timeStyle: 'medium' }).format(utc).replace(' ', 'T')}Z`)
  return new Date(utc.getTime() - (berlin.getTime() - utc.getTime()))
}

const sqlTime = (d) => d.toISOString().slice(0, 19).replace('T', ' ')
const dateSerial = (d, n) => Number(`${d.getUTCFullYear()}${pad(d.getUTCMonth() + 1)}${pad(d.getUTCDate())}${pad(n)}`)

/** Aufruf der PowerDNS-API eines Servers (Schluessel und Secondary-Zonen kennt das Panel bewusst nicht). */
async function pdnsApi(server, method, path, data) {
  const { url, key } = PDNS[server]
  const ctx = await request.newContext({ baseURL: url, extraHTTPHeaders: { 'X-API-Key': key } })
  try {
    const res = await ctx.fetch(`/api/v1/servers/localhost/${path}`, { method, data })
    const text = await res.text()
    if (!res.ok()) throw new Error(`PowerDNS ${server} ${method} ${path}: ${res.status()} ${text}`)
    return text ? JSON.parse(text) : null
  } finally {
    await ctx.dispose()
  }
}

/** Schritt ausfuehren und seine Protokolleintraege auf den Zeitpunkt des Schritts datieren. */
let clock = null
async function at(when, fn) {
  if (clock && when <= clock) throw new Error(`Zeitfolge verletzt: ${when.toISOString()}`)
  clock = when
  const [{ last }] = await db('SELECT COALESCE(MAX(id), 0) AS last FROM audit_logs')
  const result = await fn()
  await db('UPDATE audit_logs SET timestamp = ? WHERE id > ?', [sqlTime(when), last])
  return result
}

/** SOA-Serial auf ns1 und ns2 setzen (SOA-EDIT-API waehrenddessen aus, sonst zaehlt PowerDNS selbst weiter). */
async function setSerial(zone, serial) {
  for (const server of ['ns1', 'ns2']) {
    const path = `zones/${enc(zone)}`
    const data = await pdnsApi(server, 'GET', path)
    const soa = data.rrsets.find((r) => r.type === 'SOA')
    const content = soa.records[0].content.split(/\s+/)
    content[2] = String(serial)
    await pdnsApi(server, 'PUT', path, { soa_edit_api: '' })
    await pdns.patch(server, zone, [{
      name: zone, type: 'SOA', ttl: soa.ttl, changetype: 'REPLACE', records: [{ content: content.join(' '), disabled: false }],
    }])
    await pdnsApi(server, 'PUT', path, { soa_edit_api: 'DEFAULT' })
    const after = await pdnsApi(server, 'GET', path)
    if (after.serial !== serial) throw new Error(`${zone} auf ${server}: Serial ${after.serial} statt ${serial}`)
  }
}

/** Zone auf ns3 als Secondary von ns1 anlegen und den ersten AXFR abwarten. */
async function addSecondary(zone) {
  await pdnsApi('ns3', 'POST', 'zones', { name: zone, kind: 'Slave', masters: ['192.0.2.11'], nameservers: [] })
  const want = (await pdnsApi('ns1', 'GET', `zones/${enc(zone)}`)).serial
  for (let i = 0; ; i += 1) {
    if (i % 10 === 0) await pdnsApi('ns3', 'PUT', `zones/${enc(zone)}/axfr-retrieve`)
    if ((await pdnsApi('ns3', 'GET', `zones/${enc(zone)}`)).serial === want) return
    if (i > 60) throw new Error(`${zone}: AXFR auf ns3 kommt nicht an`)
    await new Promise((r) => setTimeout(r, 500)) // Abfrage-Intervall
  }
}

/** Warten, bis ns1 und ns2 die aktuelle Serial per NOTIFY gemeldet haben (sonst steht es als Hinweis im Bild). */
async function notified(zone) {
  for (const server of ['ns1', 'ns2']) {
    for (let i = 0; ; i += 1) {
      const z = await pdnsApi(server, 'GET', `zones/${enc(zone)}`)
      if (z.notified_serial === z.serial) break
      if (i > 60) throw new Error(`${zone} auf ${server}: NOTIFY fuer ${z.serial} steht noch aus`)
      await new Promise((r) => setTimeout(r, 500)) // Abfrage-Intervall
    }
  }
}

async function main() {
  const root = await PanelApi.admin()
  const ids = {}
  for (const [key, u] of Object.entries(L.users)) {
    const res = await root.post('auth/users', {
      ...u, email: `${u.username}@example.com`, password: ADMIN_PASSWORD, role: key === 'admin' ? 'admin' : 'user',
    })
    ids[key] = res?.id ?? res?.user?.id
  }
  for (const key of ['ops', 'web']) await root.setUserZones(ids[key], { [MAIN]: 'manage' })
  await root.dispose()

  const login = (key) => PanelApi.login(L.users[key].username, ADMIN_PASSWORD)
  const [admin, ops, web] = [await login('admin'), await login('ops'), await login('web')]
  for (const api of [admin, ops, web]) await api.put('auth/me', { preferred_language: LANG })

  const { servers } = await admin.get('settings/servers')
  for (const s of servers) {
    const [display_name, description] = L.servers[s.name]
    await admin.put(`settings/servers/${s.id}`, { display_name, description, allow_writes: s.name !== 'ns3' })
  }
  await admin.put('settings/propagation', { enabled: true, check_authoritative: true, ipv6: false })
  await db('ALTER TABLE audit_logs AUTO_INCREMENT = 2418')

  const bulk = (api, zone, records) => api.post(`records/ns1/${enc(zone)}/bulk`, {
    source: 'text',
    merge: records.map(([name, type, ttl, values]) => ({
      name: fqdn(name, zone), type, ttl, records: values.map((content) => ({ content })),
    })),
  })
  const create = (zone) => admin.post('zones', { name: zone, kind: 'Master', nameservers: NS, servers: ['ns1', 'ns2'] })
  const record = (api, zone, name, type, ttl, contents) => api.addRecord('ns1', zone, { name: fqdn(name, zone), type, ttl, contents })
  const change = (api, zone, name, type, ttl, old, content) => api.put(`records/ns1/${enc(zone)}`, {
    name: fqdn(name, zone), type, ttl, old_content: old, new_content: content,
  })
  const remove = (api, zone, name, type, content) => api.del(`records/ns1/${enc(zone)}/delete`, { name: fqdn(name, zone), type, content })

  // Reihenfolge = Reihenfolge der Zonenliste (das Panel zeigt sie, wie PowerDNS sie liefert)
  await at(workday(64, '09:12'), () => create(MAIN))
  await at(workday(64, '09:26'), () => bulk(admin, MAIN, mainRecords(L)))
  const zones = otherZones(L)
  await at(workday(63, '10:05'), async () => {
    for (const [zone, , , records] of zones) {
      await create(zone)
      await bulk(admin, zone, records)
    }
  })

  // ----- Verlauf von example.com --------------------------------------------------------------------
  await at(workday(41, '14:05'), () => record(ops, MAIN, 'vpn', 'A', 3600, ['192.0.2.90']))
  await at(workday(27, '10:31'), () => change(ops, MAIN, '@', 'TXT', 3600, '"v=spf1 mx -all"', '"v=spf1 mx ip4:198.51.100.25 -all"'))
  await at(workday(18, '11:47'), () => admin.post(`dnssec/ns1/${enc(MAIN)}/enable`, { nsec_mode: 'nsec3' }))
  // gleicher Schluessel auf ns2 (eigene Datenbank): beide Server signieren uebereinstimmend
  const [key] = await pdnsApi('ns1', 'GET', `zones/${enc(MAIN)}/cryptokeys`)
  const full = await pdnsApi('ns1', 'GET', `zones/${enc(MAIN)}/cryptokeys/${key.id}`)
  await pdnsApi('ns2', 'POST', `zones/${enc(MAIN)}/cryptokeys`, { keytype: key.keytype, active: true, published: true, privatekey: full.privatekey })
  await pdnsApi('ns2', 'PUT', `zones/${enc(MAIN)}`, { nsec3param: '1 0 0 -', nsec3narrow: false })

  const acme = await admin.post('settings/acme/tokens', { name: L.acmeToken, allowed_zones: [MAIN] })
  const certbot = async (path) => {
    const ctx = await request.newContext({ baseURL: BASE_URL, extraHTTPHeaders: { Authorization: `Bearer ${acme.plaintext_token}` } })
    const res = await ctx.post(`/api/v1/acme/${path}`, { data: { domain: 'api.example.com', validation: 'gfj9Xq-Rg85nM_dNsChallengeExample2026aBcDeFgH' } })
    await ctx.dispose()
    if (!res.ok()) throw new Error(`acme/${path}: ${res.status()}`)
  }
  await at(workday(12, '03:17'), () => certbot('present'))
  await at(workday(12, '03:18'), () => certbot('cleanup'))
  await at(workday(8, '16:08'), () => change(ops, MAIN, '_dmarc', 'TXT', 3600,
    '"v=DMARC1; p=none; rua=mailto:dmarc@example.com"', '"v=DMARC1; p=quarantine; rua=mailto:dmarc@example.com"'))
  await at(workday(6, '09:55'), () => record(web, MAIN, 'docs', 'CNAME', 3600, ['www.example.com.']))
  await at(workday(4, '17:31'), () => remove(ops, MAIN, 'ftp', 'CNAME', 'example.com.'))
  await at(workday(3, '11:24'), () => change(web, MAIN, L.office, 'TXT', 3600, `"${L.officeText}"`, `"${L.officeTextNew}"`))
  await at(workday(2, '10:12'), () => change(web, MAIN, 'api', 'A', 3600, '192.0.2.71', '192.0.2.81'))
  const lastChange = workday(1, '14:42')
  await at(lastChange, () => change(ops, MAIN, '@', 'MX', 3600, '20 mx2.example.net.', '30 mx2.example.net.'))

  // ----- Serials passend zum letzten Aenderungstag, dann Secondary ----------------------------------
  await setSerial(MAIN, dateSerial(lastChange, 1))
  for (const [zone, days, n] of zones) await setSerial(zone, dateSerial(workday(days, '12:00'), n))
  for (const zone of [MAIN, ...zones.map(([z]) => z)]) await addSecondary(zone)
  await notified(MAIN)

  for (const api of [admin, ops, web]) await api.dispose()
  console.log(`[seed] ${LANG}: ${zones.length + 1} Zonen, 3 Server, 3 Konten`)
}

main().catch((err) => {
  console.error(err)
  process.exit(1)
})
