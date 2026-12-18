// API-Modul SOA-Hostmaster-Reparatur (3.0.1, Workstream WS301-D). Backend: routers/soa_repair.py, Prefix /zones.
// Wird von src/api.js per import.meta.glob in den API-Client gemischt (`this` = Client).
//
// Fehler der Reparatur kommen als detail = { message, code } (err.message lesbar, err.code maschinenlesbar):
//   409 nothing_to_do (Hostmaster ist bereits korrekt), 409 soa_changed (SOA zwischenzeitlich geaendert),
//   400 secondary_zone / soa_unreadable, 403 read_only bzw. fehlendes Schreibrecht, 404 zone_missing.

const seg = (v) => encodeURIComponent(String(v))

export default {
    // GET /zones/{server}/{zone}/soa-check -> { zone, server, ok, current_rname, suggested_rname, reason, mname }
    getSoaCheck(server, zone, { signal } = {}) {
        return this.request('GET', `/zones/${seg(server)}/${seg(zone)}/soa-check`, null, { signal })
    },

    // POST /zones/{server}/{zone}/soa-repair -> { zone, server, status, message, old_rname, new_rname, fanout }
    // expectedRname: das RNAME, das die Oberflaeche angezeigt hat (409 soa_changed, falls es inzwischen anders ist)
    repairSoa(server, zone, { expectedRname } = {}) {
        const body = expectedRname ? { expected_rname: String(expectedRname) } : {}
        return this.request('POST', `/zones/${seg(server)}/${seg(zone)}/soa-repair`, body)
    },

    // Admin: GET /zones/maintenance/soa-check -> { zones: [{ zone, server, current_rname, suggested_rname, reason,
    //   mname, writable }], checked, total, truncated, limit, errors: [{ server, zone, message }] }
    scanSoaHostmaster({ signal } = {}) {
        return this.request('GET', '/zones/maintenance/soa-check', null, { signal })
    },

    // Admin: POST /zones/maintenance/soa-repair, items = [{ server, zone, expected_rname? }] (max. 25 je Aufruf = Backend MAX_BULK_ZONES; die Karte sendet Bloecke zu SOA_BULK_CHUNK)
    // -> { results: [{ zone, server, status: 'repaired'|'unchanged'|'error', message, ... }], repaired, unchanged, failed }
    repairSoaBulk(items) {
        return this.request('POST', '/zones/maintenance/soa-repair', { zones: items || [] })
    },
}
