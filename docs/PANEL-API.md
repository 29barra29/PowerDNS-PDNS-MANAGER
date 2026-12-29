# PDNS Manager – API für Skripte

**Deutsch** · [English](PANEL-API.en.md)

Die Weboberfläche nutzt dieselbe **REST-API** unter dem Pfad-Präfix `/api/v1`. Skripte, Terraform, CI oder Monitoring
sprechen sie mit einem **Panel-API-Token** an (`Authorization: Bearer dnsmgr_usr_…`). Für Router gibt es eigene
DynDNS-Tokens, für certbot ACME-Tokens und für Prometheus einen Scrape-Token.

Dieses Dokument beschreibt den Stand **3.0.2**: Zugangsarten und Rechte, Fehlerformate, das Verhalten bei mehreren
PowerDNS-Servern, die wichtigsten Endpunkte mit Beispielen, Webhooks, DynDNS und Metriken. Am Ende steht die
[vollständige Endpunkt-Übersicht](#endpunkt-übersicht). Was sich gegenüber 2.x geändert hat, fasst der
[Changelog zu 3.0.0](https://pdns-manager.gemtecgames.com/docs/changelog/v3.0.0/) zusammen.

**Neu in 3.0.2** – bestehende Skripte laufen weiter, prüfe nur den ersten Punkt:

- Scheitert ein **Zonen-Import** auf allen Servern, kommt jetzt ein Fehlerstatus statt 200
  ([Zonendatei importieren](#zonendatei-importieren)).
- Fehler von PowerDNS kommen als lesbarer Text statt als rohes JSON, bekannte Ursachen mit
  [maschinenlesbarem Code](#maschinenlesbare-codes).
- Meldungen gibt es auf Wunsch in der [Sprache des Aufrufers](#sprache-der-meldungen) (`X-UI-Language`).
- [Umlaute in Record-Werten](#umlaute-und-andere-sonderzeichen) und [PowerDNS 5.x](#powerdns-versionen) werden
  unterstützt; für LUA-Records braucht PowerDNS 5.1 eine [eigene Einstellung](#powerdns-51-lua-änderungen-freischalten).

## Inhalt

- [Grundlagen](#grundlagen)
- [Authentifizierung und Rechte](#authentifizierung-und-rechte)
- [Fehlerformate und Statuscodes](#fehlerformate-und-statuscodes)
- [Mehrere PowerDNS-Server (Fan-out)](#mehrere-powerdns-server-fan-out)
- [Records](#records)
- [Bulk-Änderungen](#bulk-änderungen)
- [Zonen](#zonen)
- [DNSSEC](#dnssec)
- [Zonenverlauf und Rollback](#zonenverlauf-und-rollback)
- [Audit-Log](#audit-log)
- [Propagations-Check](#propagations-check)
- [LUA-Records](#lua-records)
- [DynDNS](#dyndns)
- [PTR-Pflege](#ptr-pflege)
- [Webhooks](#webhooks)
- [Metriken](#metriken)
- [ACME / DNS-01](#acme--dns-01)
- [Endpunkt-Übersicht](#endpunkt-übersicht)
- [Praxis-Tipps](#praxis-tipps)

---

## Grundlagen

- **Basis-URL:** `https://<dein-host>` (ohne Reverse-Proxy oft `http://localhost:5380`).
- **API-Präfix:** `/api/v1`. Ohne Präfix gibt es für Skripte nur `GET /health`, `GET /metrics`, `GET /nic/update` und
  `GET /api` (Name, Version, Präfix).
- **Format:** JSON (Ausnahmen: `/nic/update` antwortet mit Text, `/metrics` im Prometheus-Textformat, der Audit-Export
  als CSV). Zeitstempel sind ISO 8601 mit `+00:00`.
- **Sprache:** Fehlertexte und Meldungen sind ohne weitere Angabe deutsch. Mit dem Header `X-UI-Language` kommen sie in
  einer anderen Sprache, siehe [Sprache der Meldungen](#sprache-der-meldungen).
- **Zonennamen** in Pfaden mit Punkt am Ende (`example.com.`); das Backend normalisiert auf Kleinschreibung mit Punkt.
  Record-Namen als FQDN (`www.example.com.`). Namen mit Umlauten in Punycode angeben (`büro.example.com.` →
  `xn--bro-hoa.example.com.`), sonst 422.
- **Interaktive Doku:** `/docs` (Swagger) und `/redoc`, nur mit `DOCS_ENABLED=true` (Standard aus). Nicht darin
  enthalten sind `/nic/update`, `/metrics`, die OIDC-Endpunkte, `GET /api/v1/auth/sso/providers`,
  `GET /api/v1/settings/app-info` und `GET /api/v1/acme/whoami`; diese stehen in der
  [Endpunkt-Übersicht](#endpunkt-übersicht).
- **Health:** `GET /health` → `{"status": "healthy"|"degraded"|"unhealthy", "database": "connected"|"disconnected",
  "servers": {"<name>": "healthy"|"unreachable"}}`. HTTP 503 nur, wenn die Datenbank nicht erreichbar ist. Weitere
  Felder nur bei Abfrage aus dem Container selbst (`127.0.0.1`, ohne Proxy-Header).

```bash
export DNSMGR='https://dns.example.com'
export TOKEN='dnsmgr_usr_…'                  # vollständiger Token aus dem Panel
H_AUTH="Authorization: Bearer $TOKEN"
curl -sS -H "$H_AUTH" "$DNSMGR/api/v1/auth/me"
```

### PowerDNS-Versionen

Getestet mit PowerDNS **4.9**, **5.0** und **5.1**, auch gemischt. Bei 5.1 bitte 5.1.8 oder neuer verwenden: 5.1.0 bis
5.1.7 haben Fehler bei der Behandlung von Backslashes. Die Version je Server steht in `GET /servers` (`version`). Für
Skripte unterscheiden sich die Versionen in diesen Punkten:

| Thema | 4.9 | 5.0 | 5.1 |
|---|---|---|---|
| [LUA-Records ändern](#powerdns-51-lua-änderungen-freischalten) | erlaubt | erlaubt | nur mit `enable-lua-record-updates=yes`, sonst 409 `lua_updates_disabled` |
| [Umlaute in Werten](#umlaute-und-andere-sonderzeichen) | `\DDD` | `\DDD` | `\DDD`; Rohbytes lehnt PowerDNS ab, das Panel wandelt sie um |
| Schreibweise gespeicherter Werte | meist wie gesendet | meist wie gesendet | PowerDNS schreibt manches um (`\;` wird `;`, doppelte Leerzeichen werden eins); das Panel erkennt beide Schreibweisen als denselben Wert |
| Record, den PowerDNS nicht auswerten kann | `zone_record_unreadable` ohne Namen | `zone_record_unreadable` ohne Namen | `zone_record_unreadable` mit Namen des Records |
| Serial nach DNSSEC-Schlüsseländerung | erhöht nur das Panel (`bump_serial`) | erhöht PowerDNS selbst, wenn `soa_edit_api` gesetzt ist (`serial_auto`) | wie 5.0 |

---

## Authentifizierung und Rechte

### Zugangsarten

| Zugang | Erkennbar an | Wofür |
|---|---|---|
| **Browser-Session** | HttpOnly-Cookie `dns_manager_token` (oder dasselbe JWT als Bearer) | Weboberfläche; alles, was der Benutzer darf |
| **Panel-API-Token** | `Authorization: Bearer dnsmgr_usr_…` | Skripte; Rechte des Benutzers, zusätzlich einschränkbar |
| **ACME-Token** | `Authorization: Bearer dnsmgr_acme_…` | nur `_acme-challenge`-TXT in freigegebenen Zonen |
| **DynDNS-Token** | Basic-Auth-Passwort oder `Authorization: Bearer dnsmgr_ddns_…` | nur A/AAAA der freigegebenen Hostnamen |
| **Scrape-Token** | `Authorization: Bearer <token>` an `/metrics` | nur Prometheus-Metriken |

Panel-Tokens werden **nur** aus dem `Authorization`-Header gelesen, nie aus einem Cookie. Tokens werden nur als Hash
gespeichert; der Klartext erscheint genau einmal beim Anlegen.

### Zugangsklassen der Endpunkte

Jede Route ist einer dieser Klassen zugeordnet (Spalte „Zugang“ in der [Endpunkt-Übersicht](#endpunkt-übersicht)):

| Klasse | Bedeutung |
|---|---|
| **öffentlich** | ohne Anmeldung |
| **angemeldet** | Session oder Panel-Token; zonenunabhängig (Listen zeigen nur sichtbare Zonen) |
| **Zone: Lesen / Zone: Schreiben** | Session oder Panel-Token **und** Recht auf die Zone aus dem Pfad. Für „Lesen“ genügt das Zonenrecht `read`, „Schreiben“ verlangt `manage`, ein Panel-Token mit Schreibrecht und einen Server mit „Speichern: Ja“ (wo geschrieben wird). Admins haben jedes Zonenrecht; ein Token mit Zonen-Scope schränkt auch sie ein |
| **Admin** | Rolle Admin; per Panel-Token nur mit der Freigabe `allow_admin` |
| **Session** | nur mit Browser-Anmeldung – per API-Token **403** |
| **Session, Admin** | nur Admins mit Browser-Anmeldung |
| **ACME-/DynDNS-/Scrape-Token** | eigene Token-Prüfung im Endpunkt, keine Cookies, keine Panel-Tokens |

Nur mit Browser-Anmeldung gehen insbesondere: alle `/api/v1/settings/*`-Endpunkte (außer `GET /settings/app-info`),
die Verwaltung von Panel-Tokens, DynDNS-Tokens und Webhooks (die Webhook-Liste ist per Token lesbar, ohne Ziel-URL),
2FA, Passkeys, Profil und Passwort, die Aufbewahrung des Audit-Logs sowie die schreibende Benutzerverwaltung.

### Eingeschränkte Panel-Tokens

Ein Panel-Token handelt immer im Namen seines Besitzers. Seine Rechte sind die **Schnittmenge** aus den Rechten des
Benutzers und den Einschränkungen des Tokens:

| Feld | Werte | Wirkung |
|---|---|---|
| `scope_zones` | Liste von Zonennamen oder `null` | `null` = alle Zonen des Besitzers (bei Admins alle Zonen); sonst nur diese Zonen (höchstens 500). Andere Zonen → 403 |
| `permission` | `manage` (Standard) oder `read` | Ein Lese-Token bekommt bei **jeder** Anfrage außer `GET`/`HEAD`/`OPTIONS` sofort 403 |
| `expires_in_days` | 1–3650 oder `null` | Laufzeit ab jetzt; `null` = kein Ablauf. Abgelaufen → 401 |
| `allow_admin` | `true`/`false` | Admin-Endpunkte (Klasse **Admin**) per Token; nur für Admins und nur ohne `scope_zones` |
| `is_active` | `true`/`false` (nur `PUT`) | `false` = pausiert → 401, umkehrbar |

- Ohne die neuen Felder entsteht ein Token wie in 2.x: alle Zonen, Lesen & Schreiben, kein Ablauf, keine
  Admin-Freigabe. Nach dem Update auf 3.0 haben Bestandstokens von Admins `allow_admin = true`.
- Zonenlisten, Suche und die Zonenzahl der Server zeigen nur sichtbare Zonen. Server-Statistiken sind mit einem auf
  Zonen beschränkten Token nicht abrufbar (403); das Feld `url` eines Servers (interne PowerDNS-Adresse) bekommen nur
  Admins.
- Zonen anlegen, löschen und importieren prüft zusätzlich den Zonen-Scope. Wird eine Zone endgültig gelöscht,
  verschwindet sie aus den Scopes der Tokens.
- `DELETE /auth/me/panel-tokens/{id}` widerruft endgültig; widerrufene Tokens erscheinen nie mehr in Listen und lassen
  sich nicht reaktivieren. Höchstens 50 offene Tokens je Benutzer.
- Was ein Skript gerade darf, zeigt `GET /api/v1/auth/me` im Block `auth`:
  ```json
  "auth": {"via": "panel_token", "token": {"id": 7, "name": "ci-deploy", "token_prefix": "dnsmgr_usr_Ab3x9…",
           "scope_zones": ["example.com."], "permission": "manage", "allow_admin": false,
           "expires_at": "2027-01-04T09:12:00+00:00"}}
  ```
  Bei einer Browser-Session ist `via` = `"session"` und `token` = `null`.

Token anlegen (nur mit Browser-Session; Antwort 201 mit `token`, `plaintext_token` – genau einmal – und `warning`):

```http
POST /api/v1/auth/me/panel-tokens
{"name": "ci-deploy", "scope_zones": ["example.com."], "permission": "manage", "expires_in_days": 90}
```

Antworten der Token-Prüfung (`detail`): `Ungültiger API-Token` (401), `API-Token ist deaktiviert` (401),
`API-Token ist abgelaufen` (401), `Dieser API-Token hat nur Leserechte` (403),
`Dieser API-Token ist für die Zone „<zone>“ nicht freigegeben` (403), `Dieser API-Token hat keine Admin-Rechte – …`
(403), `Diese Aktion ist mit einem API-Token nicht erlaubt – bitte im Browser anmelden` (403).

### Besonderheiten der Browser-Session

- **CSRF-Schutz:** `POST`/`PUT`/`PATCH`/`DELETE` unter `/api/` ohne `Authorization: Bearer` müssen von der eigenen Seite
  kommen (`Sec-Fetch-Site`/`Origin`), sonst 403 `Cross-Site-Anfrage abgelehnt (CSRF-Schutz)`. Anfragen ohne diese
  Header (curl) und Bearer-Anfragen sind nicht betroffen.
- **Erzwungener Passwortwechsel:** Solange `must_change_password` gesetzt ist, sind nur `GET /auth/me`,
  `PUT /auth/me/password` und `POST /auth/logout` erlaubt; alles andere → 403 mit Header
  `X-Password-Change-Required: 1`. Panel-Tokens sind nicht betroffen.
- **Sitzungs-Widerruf:** Nach „Alle Zugänge widerrufen“, einem Admin-Passwort-Reset oder einer Passwortänderung
  bekommen ältere Sitzungen 401 `Sitzung abgelaufen – bitte erneut anmelden`.
- **Bestätigung kritischer Änderungen (Step-up):** Kritische SSO-Einstellungen (`PUT /settings/sso`, u. a.
  `general.local_login_enabled`, `general.require_totp`, Aktivierung, Issuer/Server, Gruppen und Rollen) und das
  Umwandeln eines Kontos (`POST /auth/users/{id}/convert-to-local`) verlangen eine erneute Bestätigung. Fehlt sie, kommt
  403 mit `{"detail": {"message": "…", "code": "stepup_required"}}` und Header `X-Step-Up-Required`; dieselbe Anfrage
  mit `"step_up": {"current_password": "…", "totp_code": "…"}` im Body wiederholen. Falsche Angaben → `stepup_failed`,
  zu viele Fehlversuche → 429. Konten mit SSO-/LDAP-Anmeldung bekommen `reauth_required` (Anmeldung älter als 10
  Minuten; abmelden und neu anmelden).
- **Anmeldung mit 2FA:** Fehlt bei `POST /auth/login` der `totp_code`, kommt 200 mit
  `{"need_two_factor": true, "two_factor_token": "…"}` und noch keine Sitzung. Den Code danach mit dem 5 Minuten
  gültigen `two_factor_token` an `POST /auth/login/2fa` schicken.
- **Anmeldung bei aktivem LDAP:** `POST /auth/login` prüft zuerst ein lokales Passwort, sonst das Verzeichnis. Ist LDAP
  nicht erreichbar oder falsch konfiguriert, antwortet jeder Versuch ohne gültiges lokales Passwort mit 503
  (`Der Anmeldedienst (LDAP) ist nicht erreichbar. …` bzw. `Die LDAP-Anmeldung ist fehlerhaft konfiguriert – …`) –
  auch für lokale Konten mit falschem Passwort, damit sich nicht ermitteln lässt, welche lokalen Konten existieren.
  Jeder dieser Versuche zählt als Fehlversuch. Lokale Konten mit richtigem Passwort melden sich weiter an.
- **OIDC-Verknüpfung:** Eine Verknüpfung (`POST /auth/me/sso/oidc/link`), die vor „Alle Zugänge widerrufen“ oder einem
  Admin-Passwort-Reset gestartet wurde, endet beim Rücksprung mit `sso_error=link_failed`. Bestehende Verknüpfungen
  bleiben beim Widerruf erhalten.

### Drosselung

| Was | Grenze | Antwort |
|---|---|---|
| Login, 2FA, Passkey, LDAP-Verknüpfung, Step-up, LDAP-Verbindungstest mit Testpasswort (`POST /settings/sso/test`) | 25 Fehlversuche je IP (IPv6 je /64) **oder** 5 je Benutzername in 15 Minuten | 429 |
| OIDC-Start/-Rücksprung | 20 Fehlschläge je IP in 5 Minuten | Weiterleitung mit `sso_error=rate_limited` |
| Propagations-Check, DNSKEY- und Elternzonen-Prüfung | 10 nicht zwischengespeicherte Prüfungen je Benutzer und Minute (gemeinsam) | 429 mit `Retry-After` |
| Webhook „Test senden“ | ein Test je Webhook in 10 Sekunden; gleichzeitig höchstens einer je Benutzer und vier insgesamt | 429 |
| Reset-Link durch einen Admin (`POST /auth/users/{id}/send-reset-link`) | einer je Benutzer in 60 Sekunden | 429 |
| DynDNS | siehe [DynDNS](#dyndns) | `911`/`abuse` |

Anfragen mit Panel-Token sind sonst nicht gedrosselt.

---

## Fehlerformate und Statuscodes

Die meisten Fehler kommen mit `detail`, entweder als Text oder – wenn ein Skript die Ursache unterscheiden können soll –
als Objekt mit `message` und `code`:

```json
{"detail": "Keine Berechtigung für diese Zone"}
```

```json
{"detail": {"message": "…", "code": "lua_updates_disabled", "server": "master-fra1"}}
```

Alle Formen:

| Form | Wo | Beispiel |
|---|---|---|
| `detail` als Text | die meisten Endpunkte | `{"detail": "…"}` |
| `detail` als Objekt mit `message` und `code`, je nach Ursache mit weiteren Feldern | bekannte PowerDNS-Ursachen (`server`, `record`, `type`), Zone anlegen und Zonen-Import (`results`), DNSSEC-Schutzregeln (`force_possible`), Rollback (`conflicts`), SOA-Reparatur, Step-up, Captcha-Störung | `{"detail": {"message": "…", "code": "last_active_key", "force_possible": true}}` |
| `detail` als Objekt mit `message` und `issues` bzw. `conflicts` | Bulk; der Code steht je Eintrag in `issues[].code` | `{"detail": {"message": "…", "issues": [{"code": "cname_conflict", …}]}}` |
| `detail` als Liste | Validierungsfehler (422) | `{"detail": [{"loc": ["body", "ttl"], "msg": "…", "type": "…"}]}` |
| `code` neben `detail` | geändertes Ziel ohne neues Geheimnis (400, mit `fields`), eigenes Passwort ändern (400), `pdns_unreachable` in der nächsten Form | `{"detail": "…", "code": "secret_reentry_required", "fields": ["url"]}` |
| `error`, `server` und `detail` | PowerDNS-Fehler, den ein Endpunkt nicht selbst behandelt | `{"error": "PowerDNS API Error", "server": "master-fra1", "detail": "…"}` (bei 5xx ohne PowerDNS-Interna) |
| nur `error` | `GET` auf unbekannte Pfade unter `/api/`, ausgeschaltetes `/metrics`, unerwartete Eingabefehler | `{"error": "Not found"}` (404), `{"error": "…"}` (400) |
| `result` und `detail` | DynDNS (JSON) | `{"result": "badip", "detail": "…"}` |

So liest ein Skript Code und Text aus jeder dieser Antworten:

```python
def read_error(body: dict) -> tuple[str | None, str]:
    detail = body.get("detail") or body.get("error") or ""
    if isinstance(detail, dict):  # {"message": …, "code": …}
        return detail.get("code"), detail.get("message", "")
    if isinstance(detail, list):  # Validierung (422)
        return None, "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in detail)
    return body.get("code"), detail
```

### Sprache der Meldungen

Ohne weitere Angabe antwortet das Backend wie bisher: deutsche Meldungen, Validierungstexte (422) meist englisch. Mit
dem optionalen Header `X-UI-Language` kommen Fehlertexte und Meldungen in der gewünschten Sprache (ab 3.0.2):

```bash
# Endpunkt nur für Browser-Sitzungen: antwortet mit 403 und englischem Text
curl -sS -H "$H_AUTH" -H "X-UI-Language: en" "$DNSMGR/api/v1/auth/me/totp/status"
```

- **Werte:** `de`, `en`, `sr`, `hr`, `bs`, `hu`. Eine Region wird ignoriert (`en-US` gilt als `en`), ein unbekannter
  Wert gilt als nicht gesetzt. `Accept-Language` wird nicht ausgewertet. Fehlt eine Übersetzung, kommt der englische,
  sonst der deutsche Text.
- JSON-Antworten tragen dann zusätzlich `Content-Language` und `Vary: X-UI-Language`. Dateien, CSV, `/health` und die
  Prometheus-Ausgabe ändern sich nicht.
- Bei 422 wird nur `msg` übersetzt; `loc`, `type`, `input` und `ctx` bleiben gleich.
- Ein unerwarteter Serverfehler (500) ist mit Header JSON mit `detail`, ohne Header der Text `Internal Server Error`.
- Audit-Log, Server-Log, gespeicherte Webhook-Fehler und Webhook-Inhalte bleiben deutsch.
- Eigene Origins (`ALLOWED_ORIGINS`) dürfen den Header ohne weitere Einstellung senden.

**Werte Statuscode und `code` aus, nicht den Text:** Texte können sich mit jeder Version und Sprache ändern.

### Maschinenlesbare Codes

| `code` | Status | Bedeutung |
|---|---|---|
| `pdns_unreachable` | 503, 504, 502 | PowerDNS nicht erreicht (`server`): 503 = keine Verbindung, es wurde nichts gesendet; 504 = keine Antwort in der Zeit und 502 = Verbindung abgebrochen, bei Änderungen ist der Ausgang offen (Zone neu lesen). Die Adresse des PowerDNS-Servers steht nur in Antworten an Admins |
| `lua_updates_disabled` | 409 | PowerDNS ab 5.1 nimmt keine Änderungen an LUA-Records an (`server`), siehe [LUA-Records](#powerdns-51-lua-änderungen-freischalten) |
| `zone_record_unreadable` | 422 | PowerDNS kann einen gespeicherten Record nicht auswerten, die Zone ist deshalb nicht lesbar (`server`, `reason` = Grund von PowerDNS auf Englisch; ab PowerDNS 5.1 auch `record`, soweit feststellbar `type`), siehe [Records](#nicht-auswertbare-records) |
| `name_escape_unsupported` | 422 | Ein Name im Wert enthält einen maskierten Punkt oder ein maskiertes Leerzeichen (`\.`, `\032`); PowerDNS ab 5.1 würde ihn verändern, deshalb wird nichts geschrieben (`server`) |
| `zone_create_failed` | 4xx oder 502 | Zone auf keinem Server angelegt, Grund je Server in `results`, siehe [Zonen](#zonen) |
| `zone_import_failed` | 4xx oder 502 | Import auf keinem Server gelungen, Grund je Server in `results`, siehe [Zonendatei importieren](#zonendatei-importieren) |
| `last_active_key`, `last_active_sep`, `last_published_sep`, `parent_ds_present` | 409 | [DNSSEC](#dnssec)-Schutzregel, mit `force` übersteuerbar |
| `rollback_conflict` | 409 | Zone seit dem Verlaufseintrag geändert, mit `force` übersteuerbar |
| `legacy_format`, `failed_action`, `not_record_change`, `incomplete`, `no_changes`, `only_excluded_records`, `zone_recreated`, `dyndns_repair` | 422 | Verlaufseintrag nicht [rücksetzbar](#zonenverlauf-und-rollback) |
| `nothing_to_do`, `soa_changed` | 409 | SOA-Reparatur: Hostmaster schon richtig bzw. inzwischen geändert |
| `server_unknown`, `zone_missing`, `server_not_loaded`, `read_only`, `secondary_zone`, `pdns_error` | 404, 404, 503, 403, 400, 4xx/502 | SOA-Reparatur: Server oder Zone fehlt, Server nicht geladen oder „Speichern: Nein“, Sekundärzone, Fehler von PowerDNS |
| `stepup_required`, `stepup_failed`, `reauth_required` | 403 | Bestätigung fehlt oder ist falsch, Anmeldung zu alt (nur Browser-Session) |
| `secret_reentry_required` | 400 | Zieladresse geändert, Geheimnis erneut angeben (Felder in `fields`) |
| `current_password_wrong`, `password_unchanged` | 400 | eigenes Passwort ändern (`PUT /auth/me/password`) |
| `captcha_unreachable`, `captcha_timeout`, `captcha_provider_error`, `captcha_invalid_response`, `captcha_error` | 503 | Captcha-Prüfung gestört (Login, Registrierung, Passwort vergessen); ein abgelehntes oder abgelaufenes Captcha ist 400 mit Text |

Die Codes aus `issues` stehen unter [Bulk-Änderungen](#bulk-änderungen), die der Zustellungen unter
[Webhooks](#zustellung).

### Statuscodes

| Status | Bedeutung |
|---|---|
| 200 / 201 | Erfolg; 201 beim Anlegen von Tokens, Webhooks, Servern und Benutzern. Bei mehreren PowerDNS-Servern zusätzlich `details` prüfen |
| 400 | Ungültige Anfrage, u. a. `secret_reentry_required`, „Nichts zum Widerrufen ausgewählt“, kein Server mit „Speichern: Ja“, ungültiges Zeichen in einer Zonendatei (Import), ein einzelnes UTF-16-Surrogat (z. B. `\ud800` im JSON) in einem Feld |
| 401 | Nicht angemeldet, Token ungültig, pausiert, abgelaufen oder widerrufen, Sitzung abgelaufen |
| 403 | Keine Berechtigung: Zonenrecht, Lese-Token, Zone außerhalb des Token-Scopes, Admin-Endpunkt ohne `allow_admin`, Session-Pflicht, Server mit „Speichern: Nein“, LUA-Policy, CSRF, Passwortwechsel ausstehend, Step-up |
| 404 | Server, Zone, Record, Wert, Eintrag oder Token nicht gefunden (fremde Webhooks und Tokens verhalten sich wie nicht vorhandene); unbekannter Pfad bei `GET` |
| 405 | Methode für diesen Pfad nicht erlaubt; auch jeder unbekannte Pfad, wenn die Methode nicht `GET` ist |
| 409 | Konflikt: Zone geändert seit Vorschau/Eintrag (`expected`, Rollback), DNSSEC-Schutzregel, `parent_ds_present`, vorsignierte Zone, LUA-Änderungen auf dem Server gesperrt, gesperrtes DynDNS-Secret, nicht lesbarer API-Key, Einstellung durch Umgebungsvariable gesperrt |
| 422 | Validierung (Body, Typ `TYPEnnn`, TTL, LUA-Inhalt), von PowerDNS abgelehnter Wert (`detail` nennt Record und Grund), blockierende Bulk-Probleme, nicht auswertbarer Record, nicht rücksetzbarer Verlaufseintrag |
| 429 | Drosselung (siehe oben) |
| 500 | Unerwarteter Fehler im Backend, Einzelheiten nur im Server-Log |
| 502 | Fehler bei der Verbindung zu PowerDNS, unerwarteter Fehler von PowerDNS oder keiner der Server hat die Änderung angenommen |
| 503 | PowerDNS nicht erreichbar (Verbindung abgelehnt) oder Server nicht geladen, Datenbank oder Verschlüsselung nicht verfügbar, LDAP nicht erreichbar oder falsch konfiguriert (Login), Audit-Eintrag für eine Key-Anzeige nicht schreibbar, Captcha-Anbieter gestört |
| 504 | PowerDNS antwortet nicht rechtzeitig (30 Sekunden) |

**Fehler von PowerDNS** kommen immer als lesbarer Text, nie als rohes JSON; meldet PowerDNS mehrere Gründe, stehen bis
zu fünf davon im Text. Der Status ist der von PowerDNS (meist 422), beim falschen API-Key eines Servers 502, z. B. mit
diesem Text in `detail`:

```json
{"detail": "RRset x.example.org. IN A: Name is out of zone"}
```

---

## Mehrere PowerDNS-Server (Fan-out)

Haben mehrere Server „Speichern: Ja“ (`allow_writes`) und führen dieselbe Zone, schreibt das Panel auf alle:

1. Zuerst auf den **Server aus der URL** („Primary“). Ist er auf „Speichern: Nein“ gesetzt → 403, gibt es ihn nicht →
   404 (bis 3.0.1 bei Einzel-Records 403), ist er nicht geladen → 503. Scheitert er, werden die übrigen Server **nicht**
   angefasst und die Anfrage endet mit dem Fehler (fehlende Zone → 404).
2. Danach auf jeden weiteren schreibbaren Server, **je auf Basis seines eigenen Stands**: Einzel-Endpunkte lesen das
   RRset des jeweiligen Servers und ändern nur den betroffenen Wert; Werte, die nur dort existieren, bleiben erhalten.
   Bulk wendet den Plan je Server als eine atomare Änderung an.
3. Bricht die Verbindung zum Primary nach dem Senden ab, liest das Panel nach, ob die Änderung angekommen ist.

DNSSEC-Operationen und NOTIFY laufen nur gegen den Server aus der URL. Das Ergebnis je Server steht in `details`:

| Status | Bedeutung |
|---|---|
| `saved` / `deleted` | geschrieben bzw. gelöscht |
| `skipped (zone not present)` | Server führt die Zone nicht |
| `skipped (read-only)` | Server steht auf „Speichern: Nein“ |
| `skipped (no matching content)` | der zu ändernde bzw. zu löschende Wert existiert dort nicht |
| `skipped (no changes needed)` | Server hat bereits den Zielstand |
| `skipped (not loaded: api key unreadable)`, `skipped (not loaded: api key empty)` | Server ist konfiguriert, aber nicht geladen (API-Key nicht entschlüsselbar bzw. leer) – dort wurde nichts geändert |
| `error: <Text>` | Fehler auf diesem Server mit lesbarem Grund |
| `error: unklar – bitte Zone neu laden` | Verbindungsabbruch am Primary, Ausgang nicht feststellbar |

Prüfe im Skript nur den Anfang des Werts (`saved`, `deleted`, `skipped (`, `error: `). Er ist in jeder Sprache gleich;
der Text dahinter kann sich ändern und kommt mit `X-UI-Language` in der gewünschten Sprache.

```json
{
  "message": "Record 'www.example.com.' (A) created/updated in zone 'example.com.'",
  "details": {"master-fra1": "saved", "master-ams1": "saved", "backup-1": "skipped (not loaded: api key unreadable)"}
}
```

**`primary_outcome`** steht im Audit-Eintrag jeder Record-Änderung (`details.primary_outcome`) und in der Antwort eines
Rollbacks: `ok`, `verified_after_timeout` (Verbindungsabbruch, Änderung per Nachlesen bestätigt), `unknown` (Ausgang
unklar) oder `failed`.

Eine Antwort mit 200 heißt also nur, dass der Server aus der URL die Änderung hat. Ob sie überall angekommen ist, zeigt
nur `details`.

---

## Records

| Aktion | Aufruf | Semantik |
|---|---|---|
| Lesen | `GET /records/{server}/{zone}` | `record_count`, `records` (je Wert eine Zeile: `name`, `type`, `ttl`, `content`, `disabled`) und `rrsets` (PowerDNS-Format) |
| Anlegen | `POST /records/{server}/{zone}` | Werte werden zum bestehenden RRset hinzugefügt (je Server auf dessen Stand); die TTL gilt für das ganze RRset |
| Ändern | `PUT /records/{server}/{zone}` | ersetzt genau einen Wert `old_content` durch `new_content` (+ `ttl`, `disabled`) |
| Löschen | `DELETE /records/{server}/{zone}/delete` | mit `content`: nur dieser Wert; ohne: ganzes RRset (200 auch, wenn es nicht existiert) |

- **Typen:** A, AAAA, CNAME, MX, TXT, NS, SOA, SRV, CAA, PTR, ALIAS, DNAME, LOC, NAPTR, SSHFP, TLSA, DS, DNSKEY, NSEC,
  NSEC3, NSEC3PARAM, RRSIG, SPF, OPENPGPKEY, HTTPS, SVCB, LUA. Andere Typen → 422 `Unknown record type: …`, generische
  Angaben wie `TYPE65402` → 422.
- **TTL:** 60–604800 Sekunden (Standard 3600).
- **Ändern immer mit `ttl` und `disabled`:** Fehlen die Felder bei `PUT`, gelten die Standardwerte 3600 und `false`,
  nicht der bisherige Stand. Die `ttl` gilt für das ganze RRset.
- **Werte** in Zonendatei-Schreibweise: TXT, SPF und die Werte von CAA in Anführungszeichen (`"v=spf1 -all"`, im JSON
  `"\"v=spf1 -all\""`), Ziele als FQDN mit Punkt am Ende (`10 mail.example.com.`). Was PowerDNS ablehnt, kommt als 422
  mit Record und Grund.
- **`manage_ptr`** (optional, nur A/AAAA): PTR in einer vom Panel verwalteten Reverse-Zone mitpflegen; fehlt das Feld,
  gilt der Admin-Standard (ab Werk aus). Lief die PTR-Pflege, enthält `details` zusätzlich `ptr` (Liste der Ergebnisse
  je IP). Siehe [PTR-Pflege](#ptr-pflege).
- **Löschen:** `content` höchstens 65535 Zeichen (darüber 422).
- **Fehler:** Zone fehlt auf dem Server aus der URL → 404; Wert nicht vorhanden → 404
  (`Wert '…' nicht im RRset … vorhanden` bzw. `Original record content not found in …`); unbekannter Server → 404, Server
  „Speichern: Nein“ → 403; von PowerDNS abgelehnter Wert, z. B. ein CNAME neben anderen Typen → 422; nicht erreichbar →
  503, Zeitüberschreitung → 504 (beide mit `pdns_unreachable`).
- Jede erfolgreiche Änderung schreibt einen Audit-Eintrag (`CREATE`, `UPDATE`, `DELETE`, Format v2) und das
  Webhook-Ereignis `record.created|updated|deleted`.

```bash
# Wert hinzufügen bzw. RRset anlegen
curl -sS -H "$H_AUTH" -H "Content-Type: application/json" \
  -X POST "$DNSMGR/api/v1/records/master-fra1/example.com." \
  -d '{"name": "www.example.com.", "type": "A", "ttl": 300,
       "records": [{"content": "203.0.113.10", "disabled": false}]}'

# Einen Wert ersetzen
curl -sS -H "$H_AUTH" -H "Content-Type: application/json" \
  -X PUT "$DNSMGR/api/v1/records/master-fra1/example.com." \
  -d '{"name": "www.example.com.", "type": "A", "ttl": 300,
       "old_content": "203.0.113.10", "new_content": "203.0.113.11"}'

# Einzelnen Wert löschen (ohne "content": ganzes RRset)
curl -sS -H "$H_AUTH" -H "Content-Type: application/json" \
  -X DELETE "$DNSMGR/api/v1/records/master-fra1/example.com./delete" \
  -d '{"name": "www.example.com.", "type": "A", "content": "203.0.113.11"}'
```

### Umlaute und andere Sonderzeichen

Ab 3.0.2 schreibt das Panel Zeichen außerhalb von ASCII als `\DDD` je UTF-8-Byte, weil PowerDNS 5.1 sie sonst ablehnt
(ü = `\195\188`). Die DNS-Antwort ist dieselbe. Das gilt für alle Typen außer LUA, innerhalb der Anführungszeichen:

```bash
curl -sS -H "$H_AUTH" -H "Content-Type: application/json" \
  -X POST "$DNSMGR/api/v1/records/master-fra1/example.com." \
  -d '{"name": "info.example.com.", "type": "TXT", "ttl": 300,
       "records": [{"content": "\"Café Zürich\""}]}'
```

- **Lesen:** Die API gibt den Inhalt so zurück, wie PowerDNS ihn speichert, hier `"Caf\195\169 Z\195\188rich"` (im JSON
  mit doppelten Backslashes). Werte aus der Zeit vor 3.0.2 und importierte Werte können noch normale Umlaute enthalten;
  sie werden bei der nächsten Änderung des RRsets umgeschrieben.
- **Beide Schreibweisen sind derselbe Wert:** `old_content` bei `PUT`, `content` bei `DELETE` und alle Bulk-Felder
  verstehen beide, und beim Hinzufügen entsteht kein doppelter Wert.
- **Doppelt gespeicherte Werte:** Durch einen Import oder direkt in der Datenbank kann ein RRset denselben Wert zweimal
  enthalten; PowerDNS lehnt dann jede Änderung daran als Duplikat ab. Das Panel fasst solche Werte bei der nächsten
  Änderung des RRsets zusammen. War ein Exemplar aktiv und eines deaktiviert, bleibt der Wert aktiv. Deaktivierst du ihn
  per `PUT`, gilt das für alle Exemplare. `PUT` auf einen Wert, den es im RRset schon gibt, bleibt ein Fehler (422).
- **Lange Texte:** Eine Zeichenkette darf im DNS höchstens 255 Bytes lang sein. Enthält ein langer Text Umlaute, teilt
  das Panel ihn selbst in mehrere Zeichenketten; reine ASCII-Texte gehen unverändert an PowerDNS.
- **Namen und Ziele** mit Umlauten gehören in Punycode (`xn--…`), sonst 422.

Beim Vergleichen im Skript hilft es, `\DDD` in lesbaren Text zurückzuwandeln:

```python
import re

def readable(content: str) -> str:
    def byte(m: re.Match) -> bytes:
        return bytes([int(m[1])]) if len(m[1]) == 3 else m[0]
    raw = re.sub(rb"\\(\d{3}|.)", byte, content.encode())
    return raw.decode("utf-8", "replace")
```

### Suche

`GET /search/{server}` durchsucht einen Server, `GET /search` alle. Beide zeigen nur, was der Aufrufer lesen darf.

| Parameter | Bedeutung |
|---|---|
| `q` | Suchtext, 1–200 Zeichen |
| `max_results` | 1–1000 (Standard 100) |
| `object_type` | `all` (Standard), `zone`, `record` oder `comment` |

- **Ohne Platzhalter** wird nach Teilen von Namen und Werten gesucht: `Zürich` findet `"Café Zürich"`, egal ob der Wert
  mit Umlaut oder als `\DDD` gespeichert ist. Suchen kannst du in beiden Schreibweisen.
- **Mit `*` oder `?`** muss das Muster den ganzen Namen oder Wert treffen. Werte von TXT-Records beginnen mit einem
  Anführungszeichen, deshalb findet `*Zürich*` den Wert, `Zürich*` aber nicht.
- **Antwort** je Server: `count`, `truncated` (mehr Treffer als `max_results`) und `results` (`object_type`, `zone`,
  `name`, `type`, `ttl`, `content`, `disabled`). Bei der Suche über alle Server steht das je Server in `servers`; ein
  Server, der nicht antwortet, bekommt dort `error`, die Anfrage bleibt 200.
- **Nicht auswertbarer Record** unter den Treffern: PowerDNS bricht die Suche ab, `GET /search/{server}` antwortet mit
  422. Den Grund nennen nur Antworten an Admins (`zone_record_unreadable`), der Record kann in einer fremden Zone
  liegen.

```bash
curl -sS -G -H "$H_AUTH" "$DNSMGR/api/v1/search" --data-urlencode "q=Zürich" -d object_type=record
```

### Nicht auswertbare Records

Kann PowerDNS einen gespeicherten Record nicht auswerten (z. B. einen NAPTR mit `\1` statt `\\1`, wie ihn ältere
Versionen noch angenommen haben), liest es die ganze Zone nicht mehr. Records lesen, Zonendetails, Export, Bulk und
Import-Vorschau antworten dann mit 422 und `zone_record_unreadable`. Ab PowerDNS 5.1 steht der Name in `record`. Bei 4.9
und 5.0 nennt PowerDNS nur den Grund (`reason`); den Record zeigt dann `pdnsutil check-zone example.com` auf dem
PowerDNS-Server.

Abhilfe: das betroffene RRset **ohne** `content` löschen (`DELETE …/delete` mit `name` und `type`) und danach mit einem
gültigen Wert neu anlegen. Ändern oder ergänzen lässt sich ein solches RRset nicht. Typischer Auslöser ist ein Upgrade
auf PowerDNS 5.1: Prüfe deine Zonen danach mit `pdnsutil check-zone` oder rufe jede einmal mit
`GET /records/{server}/{zone}` ab.

---

## Bulk-Änderungen

`POST /records/{server}/{zone}/bulk` ändert viele RRsets in einem Schritt (je Server eine atomare Änderung).
`POST /records/{server}/{zone}/bulk/preview` rechnet dieselbe Änderung nur durch. Beide verlangen Schreibrecht auf
die Zone.

| Feld | Semantik |
|---|---|
| `create` | RRset **komplett ersetzen** (`name`, `type`, `ttl`, `records`; `records` darf nicht leer sein) |
| `delete` | mit `content`: einen Wert entfernen; ohne: ganzes RRset löschen |
| `merge` | Werte anhängen; `ttl: null` behält die bestehende TTL (neues RRset: `default_ttl`) |
| `set_ttl` | TTL eines RRsets setzen (`name`, `type`, `ttl`) |
| `set_disabled` | einen Wert (de)aktivieren (`name`, `type`, `content`, `disabled`) |
| `default_ttl` | TTL für neue RRsets aus `merge` (Standard 3600) |
| `expected` | Liste `{name, type, fingerprint}` aus der Vorschau; Abweichung → 409 |
| `force` | `expected`-Abweichungen übergehen (steht im Audit als `forced`) |
| `manage_ptr` | PTR-Pflege für A/AAAA (gilt für die ganze Anfrage) |
| `source`, `mode` | nur für Audit und Webhook (`api`/`selection`/`text`; `merge`/`replace`/`sync_scope`) |

Regeln und Grenzen: höchstens 5000 Einträge und 1000 geänderte RRsets je Anfrage; `content` in `delete` und
`set_disabled` höchstens 65535 Zeichen. Ein RRset darf entweder einmal „absolut“ (`create` bzw. `delete` ohne `content`)
oder beliebig oft „relativ“ (`delete` mit `content`, `merge`, `set_ttl`, `set_disabled`) vorkommen, nicht beides. Leere
Anfrage → 422.

**Vorschau:** Body `{"ops": {…wie /bulk…}}` oder
`{"text": {"content": "<BIND-Zeilen>", "mode": "merge"|"replace"|"sync_scope", "scope": [{name, type}], "default_ttl": 3600}}`
(höchstens 1 000 000 Zeichen bzw. 20 000 Zeilen; `sync_scope` verlangt `scope`). Antwort: `changes` (vorher/nachher je
RRset), `issues`, `summary`, `blocking`, `peers` (weitere Server, auf die geschrieben würde), `skipped_servers` (Server
und Grund) und `ops` – der fertige Body für `/bulk` inklusive `expected` (Fingerprint je berührtem RRset). Die Vorschau
antwortet auch bei Problemen mit 200: Dann ist `blocking` `true` und `ops` `null`.

**`issues`** enthält je Problem `code`, `severity` (`error` blockiert, `warning` nicht), `message`, `line` (bei Text),
`name`, `type` und `params`:

| `code` | Bedeutung |
|---|---|
| `empty_input`, `parse_error`, `scope_invalid` | nichts zu tun, Zeile nicht lesbar, Bereich ungültig |
| `value_missing`, `rrset_missing` | zu ändernder Wert bzw. RRset fehlt |
| `cname_conflict`, `cname_multi`, `apex_cname`, `apex_ns_delete`, `soa_forbidden` | Regeln der Zone verletzt |
| `lua_forbidden` | LUA-Policy des Panels verbietet die Änderung |
| `lua_updates_disabled` | ein Zielserver nimmt keine LUA-Änderungen an (`params.server`), auch wenn es nur ein weiterer Server ist |
| `name_escape_unsupported` | maskierter Punkt oder maskiertes Leerzeichen in einem Namen (`params.server`, `params.value`) |
| `too_many_changes` | mehr als 1000 geänderte RRsets (`params.max`) |
| `ttl_range`, `dnskey_managed` | Hinweise (`warning`) |

**Antwort von `/bulk`:** `details` mit `created`, `deleted`, `changed_rrsets`, `unchanged_rrsets`, `fanout` (Status je
Server), `peer_drift` (je weiterem Server die Zahl der Operationen, die dort schon dem Ziel entsprachen), `audit_id`
und bei PTR-Pflege `ptr`. Hat sich nichts geändert, ist `audit_id` `null`.

| Fehler | Bedeutung |
|---|---|
| 404 `{"message", "issues"}` | zu löschender Wert bzw. RRset fehlt auf dem Primary |
| 409 `{"message", "conflicts"}` | Stand weicht von `expected` ab, oder ein geändertes RRset hat keinen Fingerprint |
| 409 `{"message", "code"}` | `lua_updates_disabled`: Der Server aus der URL nimmt keine LUA-Änderungen an |
| 422 `{"message", "issues"}` | leere Anfrage, ungültige Werte (statische Prüfung), blockierende Probleme (CNAME-Konflikt, Apex-NS, SOA, …) |
| 422 `{"message", "code"}` | `zone_record_unreadable` oder `name_escape_unsupported` |
| 422 (Validierungsliste) | Body-Fehler wie `create` mit leerer `records`-Liste, doppelte oder widersprüchliche Operationen für ein RRset, mehr als 5000 Einträge |
| 403 | LUA-Policy verbietet die LUA-Änderung |

Scheitert `/bulk` am ersten Server, enthält das Fehler-Audit `BULK_UPDATE` `details.applied = false`, wenn sicher
nichts geschrieben wurde, und `details.applied = "unknown"`, wenn der Ausgang unklar ist (`primary_outcome: "unknown"`).

```bash
# Alle www-A-Werte ersetzen und einen TXT-Wert löschen (fehlt der TXT-Wert: 404, nichts wird geändert)
curl -sS -H "$H_AUTH" -H "Content-Type: application/json" \
  -X POST "$DNSMGR/api/v1/records/master-fra1/example.com./bulk" \
  -d '{"create": [{"name": "www.example.com.", "type": "A", "ttl": 300,
                   "records": [{"content": "203.0.113.20"}, {"content": "203.0.113.21"}]}],
       "delete": [{"name": "example.com.", "type": "TXT", "content": "\"old-verification\""}]}'
```

---

## Zonen

- `GET /zones/{server}` – Zonen des Servers (nur sichtbare), je Zone u. a. `name`, `kind`, `serial`, `edited_serial`,
  `notified_serial`, `dnssec`, `account`, `masters`; `GET /zones/{server}/{zone}/detail` – Zone mit RRsets.
- `POST /zones` (Admin; per Token `allow_admin` und Zonen-Scope) – Body `name`, `kind` (`Native`|`Master`|`Slave`),
  `nameservers`, `masters`, `soa_edit_api`, `servers` (leer = alle schreibbaren), `enable_dnssec`, `dnssec_options` (wie
  der Body von DNSSEC `enable`, ungültig → 422). `nameservers` darf leer sein, der Punkt am Ende ist egal; sind welche
  angegeben, bekommt der SOA `hostmaster.<zone>` als Hostmaster. `details` je Server: `created`, `synced` (Zone
  existiert bereits, z. B. gemeinsame Datenbank), `skipped (read-only)`, `error: …`, `created; dnssec-skipped` (DNSSEC
  nur auf dem ersten angelegten Server), `created; dnssec-error: <Grund>`. Scheitert das Anlegen auf allen Servern,
  kommt ein Fehler mit `code` `zone_create_failed` und den Gründen je Server in `results`: der gemeinsame 4xx-Status von
  PowerDNS, sonst 502 (bis 3.0.1: 200 mit `error: …` in `details`). Teilerfolge zeigen sich weiter nur in `details`.
- `PUT /zones/{server}/{zone}` – `kind`, `masters`, `account` nur Admins; Ereignis `zone.updated`.
- `DELETE /zones/{server}/{zone}` (Admin) – löscht auf diesem Server; Zonenrechte und Token-Scopes werden entfernt,
  wenn kein anderer Server die Zone noch führt.
- `POST /zones/{server}/{zone}/notify` (Schreibrecht) – NOTIFY vom angegebenen Server an die Nameserver der Zone und die
  in PowerDNS eingetragenen Empfänger (`also-notify`). 200 heißt, dass PowerDNS den Auftrag angenommen hat, nicht dass
  ein Secondary reagiert hat. PowerDNS 4.9 bis 5.1 nehmen ihn für jeden Zonentyp an, auch für Native. Lehnt PowerDNS ab
  → 422 mit Erklärung. Audit `ZONE_NOTIFY`.
- `GET /zones/{server}/{zone}/export` (Leserecht) – `{zone, server, format: "bind", content, filename}`; Audit
  `ZONE_EXPORT`.
- `GET /zones/{server}/{zone}/soa-check` (Leserecht) und `POST /zones/{server}/{zone}/soa-repair` (Schreibrecht), ab
  3.0.1 – prüft bzw. korrigiert den SOA-Hostmaster von Zonen, die mit den Versionen 2.2.0 bis 2.4.1 und mindestens
  zwei Nameservern angelegt wurden (Hostmaster zeigt auf den zweiten Nameserver statt auf `hostmaster.<zone>`).
  Die Reparatur ändert nur dieses Feld und schreibt auf alle schreibbaren Server der Zone (Sekundärzonen werden nicht
  angefasst). Admin: `GET /zones/maintenance/soa-check` listet betroffene Zonen (geprüft wird jede Zone auf einem
  Server, der sie nicht als Sekundärzone führt, schreibbare Server zuerst), `POST /zones/maintenance/soa-repair`
  repariert eine Liste nacheinander (höchstens 25 Zonen je Aufruf, mehr → 422; größere Mengen in mehreren Aufrufen,
  damit kein Aufruf in den Timeout eines Reverse-Proxys läuft; Ergebnis je Zone).
- `POST /zones/import/preview` und `POST /zones/import` (Admin) – siehe
  [Zonendatei importieren](#zonendatei-importieren).

### Zonendatei importieren

`POST /zones/import` legt eine **neue** Zone aus einer BIND-Zonendatei an, auf jedem schreibbaren Server. Eine Zone, die
es schon gibt, wird nie geändert. `POST /zones/import/preview` rechnet dasselbe nur durch.

```bash
curl -sS -H "$H_AUTH" -H "Content-Type: application/json" \
  -X POST "$DNSMGR/api/v1/zones/import" --data-binary @- <<'EOF'
{"name": "example.net", "kind": "Native",
 "content": "$TTL 3600\n@ IN NS ns1.example.com.\n@ IN NS ns2.example.com.\nwww 300 IN A 192.0.2.10\n"}
EOF
```

- **`nameservers`** (Liste, optional) braucht es nur, wenn die Datei selbst keine NS-Records für die Zone enthält. Der
  Punkt am Ende ist egal. Hat die Datei eigene NS-Records, gelten diese.
- **Vorschau:** Vergleich mit der bestehenden Zone (`zone_exists`, `import_rrset_count`, `existing_rrset_count`,
  `unchanged_count`, `would_add`, `would_add_total`, `would_remove`, `would_remove_total`), `parse_error` (Datei nicht
  lesbar, z. B. `Zeile 7: …` mit der Zeile deiner Datei; die Antwort bleibt 200) und die LUA-Felder `lua_count`,
  `lua_issues`, `lua_policy`, `lua_blocked`, `lua_blocked_lines` (höchstens 50) und `lua_updates_blocked` – Namen der
  Zielserver, die die Datei wegen ihrer LUA-Records ablehnen werden, sonst `[]`.
- **Ergebnis** je Server in `details`: `imported`, `synced` (Zone gab es dort schon, sie bleibt unverändert) oder
  `error: <Grund>`. Der Zusatz ` (rectify fehlgeschlagen)` heißt, dass die Zone da ist, PowerDNS sie aber nicht für
  DNSSEC aufbereiten konnte. Ein Server, auf dem der Import scheitert, behält keine halbe Zone.

| Status | Bedeutung |
|---|---|
| 200 | auf mindestens einem Server importiert oder schon vorhanden; einzelne Server können `error: …` melden |
| 400 | kein Server mit „Speichern: Ja“, oder die Datei enthält ein einzelnes UTF-16-Surrogat (z. B. `\ud800` im JSON) |
| 403 | Token ohne `allow_admin`, oder LUA-Records in der Datei bei LUA-Policy `disabled` |
| 4xx `zone_import_failed` | alle Server haben aus demselben Grund abgelehnt, meist 422 für einen ungültigen Wert |
| 502 `zone_import_failed` | auf allen Servern gescheitert, aus unterschiedlichen Gründen oder wegen der Verbindung |

```json
{"detail": {"message": "…", "code": "zone_import_failed",
            "results": {"master-fra1": "error: …", "master-ams1": "error: …"}}}
```

Bis 3.0.1 kam in diesem Fall 200 mit `error: …` in `details`. Wer nur auf den Statuscode achtet, erkennt einen
gescheiterten Import jetzt; Teilerfolge zeigen sich weiter nur in `details`.

Bei LUA-Policy `disabled` nennt der Fehlertext die betroffenen Zeilen (höchstens 10, dann „…“). Geprüft wird so, wie
PowerDNS die Datei liest (auch `IN IN LUA`, `TYPE065402`, `$GENERATE`, `$INCLUDE`); im Zweifel wird gesperrt.

---

## DNSSEC

Alle DNSSEC-Endpunkte arbeiten nur auf dem Server aus der URL. Lesende Endpunkte brauchen Leserecht, schreibende
(und `GET …/keys/{id}`) Schreibrecht und einen Server mit „Speichern: Ja“ (sonst 403); vorsignierte Zonen → 409.
Private Schlüssel werden nie ausgegeben.

| Endpunkt | Zweck |
|---|---|
| `GET /dnssec/{server}/{zone}/status` | Zustand, `server_version`, Schlüssel mit Key-Tag und DS-Status, NSEC/NSEC3, Rollover-Phase, Vergleich mit anderen Servern, Hinweise, `capabilities` (u. a. `algorithms`, `max_keys`, `parent_ds_check`, `dnskey_check`), `can_write` |
| `POST …/enable` | aktivieren; idempotent (`already_enabled`), nur inaktive Schlüssel → 409 |
| `POST …/disable` | deaktivieren (`force`, `bump_serial` im Body) |
| `GET …/keys`, `GET …/keys/{id}` | Schlüssel |
| `POST …/keys` | Schlüssel anlegen: `keytype` (`csk`/`ksk`/`zsk`), `algorithm`, `bits`, `active` (Standard `false`), `published` (Standard `true`); höchstens 6 je Zone, sonst 409 |
| `PUT …/keys/{id}` | `active` und/oder `published` ändern (`force`, `bump_serial` im Body) |
| `POST …/keys/{id}/activate`, `…/deactivate`, `DELETE …/keys/{id}` | wie bisher, mit Schutzregeln; `force` und `bump_serial` als Query-Parameter (`?force=true`) |
| `PUT …/nsec3` | NSEC/NSEC3 ändern |
| `GET …/ds` | DS-Records für den Registrar |
| `GET …/parent-ds` | DS der Elternzone bei den Resolvern, Abgleich je KSK/CSK |
| `GET …/dnskey-check?key_tag=…` | DNSKEY je autoritativem Nameserver (`all_ok`, `truncated`); höchstens 12 `key_tag` und 12 Nameserver-Namen |

**Body von `enable`** (leerer Body = Standardwerte):

```json
{"key_model": "csk", "algorithm": "ECDSAP256SHA256", "bits": null,
 "nsec_mode": "nsec3", "nsec3_iterations": 0, "nsec3_salt": "-", "nsec3_optout": false, "nsec3narrow": false,
 "bump_serial": null}
```

- `key_model`: `csk` oder `ksk_zsk`. `algorithm`: `ECDSAP256SHA256` (Standard), `ECDSAP384SHA384`, `ED25519`,
  `ED448`, `RSASHA256`, `RSASHA512` (RSA mit `bits` 2048, 3072 oder 4096). NSEC3-Iterationen 0–50.
- Das 2.x-Feld `nsec3param` (z. B. `"1 0 1 ab"`, `""` = NSEC) wird weiter verstanden und überschreibt die NSEC-Felder.
- `bump_serial`: `null` = bei Zonen vom Typ Master/Producer nach der Änderung SOA-Serial erhöhen und NOTIFY senden,
  `false` = nicht. Antworten enthalten in `details` `serial_bumped`, `serial_auto`, `serial`, `serial_error`,
  `notified`, `notify_error`.
- `serial_auto: true` heißt, dass PowerDNS (ab 5.0, wenn `soa_edit_api` gesetzt ist) die Serial nach der Änderung selbst
  erhöht, auch mit `bump_serial: false`. `serial_bumped` meldet nur die Erhöhung durch das Panel.

**Schutzregeln** (409, mit `force` übersteuerbar, steht dann im Audit):

| `detail.code` | Bedeutung |
|---|---|
| `last_active_key` | letzter aktiver Schlüssel der Zone |
| `last_active_sep` | letzter aktiver KSK/CSK |
| `last_published_sep` | letzter veröffentlichter aktiver KSK/CSK |
| `parent_ds_present` | nur bei `disable`: Die Elternzone veröffentlicht laut Resolvern noch einen DS (Prüfung freigeschaltet) |

Format: `{"detail": {"message": "…", "code": "…", "force_possible": true}}`. Das Audit `DNSSEC_DISABLE` enthält
`parent_ds` = `not_checked`, `none` oder `present_forced`.

**Prüfungen per DNS** (`parent-ds`, `dnskey-check`, Schutzregel `parent_ds_present`): nur nach Freischaltung unter
Einstellungen → Monitoring (externe DNS-Abfragen; für `dnskey-check` zusätzlich „Autoritative Nameserver der Zone
abfragen“). Ohne Freischaltung antworten die Endpunkte mit `"enabled": false`. `dnskey-check` fragt höchstens 12
Nameserver-Namen; weitere erscheinen mit `error: "Nicht geprüft (zu viele Nameserver)"`, dann sind `truncated: true` und
`all_ok: false`. Panel-Tokens mit Zonen-Scope dürfen prüfen. PowerDNS-Fehler erscheinen als
`PowerDNS (<server>): <meldung>`.

```bash
# DNSSEC mit Standardwerten aktivieren
curl -sS -H "$H_AUTH" -H "Content-Type: application/json" -X POST \
  "$DNSMGR/api/v1/dnssec/master-fra1/example.com./enable" -d '{}'

# Deaktivieren, auch wenn die Elternzone noch einen DS zeigt (bewusst!)
curl -sS -H "$H_AUTH" -H "Content-Type: application/json" -X POST \
  "$DNSMGR/api/v1/dnssec/master-fra1/example.com./disable" -d '{"force": true}'
```

---

## Zonenverlauf und Rollback

| Endpunkt | Recht | Zweck |
|---|---|---|
| `GET /zones/{server}/{zone}/history` | Lesen | Verlauf der Zone über alle Server, neueste zuerst |
| `GET …/history/{id}` | Lesen | ein Eintrag mit allen `changes` |
| `GET …/history/{id}/rollback-preview` | Schreiben | Plan gegen den aktuellen Stand des Servers aus der URL |
| `POST …/history/{id}/rollback` | Schreiben | zurücksetzen, Body optional `{"force": true}` |

Filter der Liste: `limit` (1–200, Standard 50), `offset`, `action` (Komma-Liste), `resource_type`, `type`, `name`,
`user_id`, `status` (`success`/`error`), `date_from`, `date_to`, `q` (ab 2 Zeichen). Die Antwort enthält `total`,
`entries` (je Eintrag `version`, `changes` – in Listen höchstens 20, siehe `change_count` und `changes_truncated` –,
`can_rollback`, `rollback_blocked_reason`, `revert_of_id`, `reverted_by_id`) und `actors`.

- **Konflikt:** Wurde ein betroffenes RRset seitdem geändert → 409
  `{"detail": {"message", "code": "rollback_conflict", "conflicts", "already_reverted_by"}}` (`conflicts` je RRset mit
  `expected` und `current`); mit `force: true` trotzdem. RRsets, die schon dem Vorher-Stand entsprechen, zählen nicht
  als Konflikt.
- **Nichts zu tun:** Entspricht alles schon dem Vorher-Stand → 200 mit `details.noop = true`.
- **Erfolg:** `details` mit `revert_audit_id`, `rolled_back`, `skipped`, `forced`, `fanout`, `primary_outcome` und bei
  PTR-Pflege `ptr`; Audit `RECORD_ROLLBACK` (`revert_of_id`, ggf. `ptr`), Ereignis `record.rollback`. Geschrieben wird
  auf den Server aus der URL und alle schreibbaren Server (Vorher-Stand des Servers aus der URL).
- **Nicht rücksetzbar** → 422 `{"detail": {"message", "code"}}` mit `code`: `legacy_format` (Eintrag vor 3.0),
  `failed_action`, `not_record_change`, `incomplete`, `no_changes`, `only_excluded_records`, `zone_recreated`,
  `dyndns_repair`. In Vorschau und Liste zusätzlich `no_write_permission`, `server_read_only`.
- **Nie zurückgesetzt:** SOA, DNSSEC-Records (inkl. DS) und `_acme-challenge`. LUA-Ziele unterliegen der LUA-Policy und
  der [Freigabe auf dem PowerDNS-Server](#powerdns-51-lua-änderungen-freischalten).
- **PTRs:** Ein Rollback pflegt PTRs wie jede andere Änderung an A/AAAA-Records, wenn der Admin-Standard
  `auto_default` (`/settings/ptr`) eingeschaltet ist (ab Werk aus); ein eigenes `manage_ptr` gibt es dafür nicht. Die
  PTR-Änderungen stehen als eigene Einträge `PTR_SYNC` (`source.action = "ROLLBACK"`) im Verlauf der Reverse-Zone
  und lassen sich dort zurücksetzen.
- **Datenschutz:** Nicht-Admins sehen keine Client-IPs, Token-Kennungen und PowerDNS-Fehlertexte; Einträge aus der
  Zeit vor einer endgültigen Löschung und Neuanlage der Zone sind für sie nicht sichtbar (404).

---

## Audit-Log

`GET /audit-log` (Admin): Filter `limit` (1–500, Standard 50), `offset`, `action` (Komma-Liste), `resource_type`,
`server_name`, `zone`, `user_id`, `status`, `date_from`, `date_to`, `q` (ab 2 Zeichen), `full` (ungekürzte Details,
dann höchstens 100 Einträge). Antwort `{count, total, offset, limit, entries}`; je Eintrag `id`, `timestamp`,
`action`, `resource_type`, `resource_name`, `server_name`, `zone_name`, `user_id`, `username`, `actor_username`,
`client_ip`, `details` (ohne `full`: `changes` auf 20 gekürzt, `details_truncated`), `status`, `error_message`,
`revert_of_id`, `reverted_by_id`.

- `GET /audit-log/{id}` (Admin) – ein Eintrag ungekürzt.
- `GET /audit-log/export` (Admin) – CSV (Semikolon, UTF-8 mit BOM) mit denselben Filtern und `max_rows` (bis 50 000).
  Spalten:
  `id;timestamp_utc;action;resource_type;resource_name;server_name;user_id;status;error_message;details_json;zone_name;username;revert_of_id`.
  Zellen, die mit `=`, `+`, `-`, `@`, Tab oder CR beginnen, bekommen ein `'` vorangestellt.
- `GET|PUT /audit-log/settings` (Admin, nur Session) – `retention_days`: 0 = unbegrenzt, sonst 7–3650. Die Bereinigung
  läuft stündlich und wird als `AUDIT_PURGE` protokolliert.

**Details-Format Version 2** (Record-Änderungen, Bulk, Rollback, DynDNS, PTR):

```json
{
  "version": 2,
  "zone": "example.com.",
  "changes": [
    {"name": "www.example.com.", "type": "A",
     "before": {"ttl": 300, "records": [{"content": "203.0.113.10", "disabled": false}], "comments": []},
     "after":  {"ttl": 300, "records": [{"content": "203.0.113.11", "disabled": false}], "comments": []}}
  ],
  "after_source": "reread",
  "fanout": {"master-fra1": "saved", "master-ams1": "saved"},
  "primary_outcome": "ok",
  "type": "A", "old": "203.0.113.10", "new": "203.0.113.11"
}
```

`before`/`after` = `null` heißt „RRset existierte nicht“. Die bisherigen Felder (`type`, `old`, `new`, `content`,
`records`, `created`/`deleted`) bleiben erhalten. Lief die Aktion über einen Token, steht in `details.auth`
`{"via", "token_id", "token_name", "token_prefix"}` (`via` z. B. `panel_token`, `acme_token`, `dyndns_token`).
Einträge aus Versionen vor 3.0 haben kein `details.version`; der Zonenverlauf führt sie als `version: 1` ohne `changes`
(nicht rücksetzbar).

**Aktionen:**

| Bereich | Aktionen |
|---|---|
| Records | `CREATE`, `UPDATE`, `DELETE`, `BULK_UPDATE`, `RECORD_ROLLBACK`, `DYNDNS_UPDATE`, `PTR_SYNC` |
| Zone | `CREATE`, `UPDATE`, `DELETE`, `IMPORT`, `ZONE_EXPORT`, `ZONE_NOTIFY` |
| DNSSEC | `DNSSEC_ENABLE`, `DNSSEC_DISABLE`, `DNSSEC_NSEC3_UPDATE`, `KEY_CREATE`, `KEY_ACTIVATE`, `KEY_DEACTIVATE`, `KEY_PUBLISH`, `KEY_UNPUBLISH`, `KEY_UPDATE`, `KEY_DELETE` |
| Anmeldung, Tokens | `LOGIN`, `LOGIN_FAILED` (mit `method`: `password`, `passkey`, `ldap`, `oidc`, ggf. `+totp`, `setup`), `PANEL_TOKEN_CREATE`, `PANEL_TOKEN_UPDATE`, `PANEL_TOKEN_DELETE`, `DYNDNS_TOKEN_*`, `DYNDNS_AUTH_FAILED`, `ACME_TOKEN_CREATE`, `ACME_TOKEN_DELETE`, `ACME_PRESENT`, `ACME_CLEANUP` |
| Eigenes Konto | `PASSWORD_CHANGE`, `PASSWORD_RESET`, `TOTP_ENABLE`, `TOTP_DISABLE`, `PASSKEY_ADD`, `PASSKEY_DELETE`, `USER_SSO_LINK` |
| Benutzer | `USER_CREATE`, `USER_UPDATE`, `USER_DELETE`, `ZONE_ACCESS_UPDATE`, `USER_PASSWORD_RESET`, `USER_PASSWORD_RESET_LINK`, `USER_2FA_RESET`, `USER_PASSKEYS_RESET`, `USER_ACCESS_REVOKE`, `USER_CONVERT_LOCAL`, `USER_ROLE_SYNC`, `PANEL_TOKEN_ADMIN_REVOKE` |
| Server | `SERVER_CREATE`, `SERVER_UPDATE`, `SERVER_DELETE`, `REVEAL_API_KEY` |
| Einstellungen | `SMTP_UPDATE`, `SMTP_TEST`, `CAPTCHA_UPDATE`, `APP_INFO_UPDATE`, `APP_LOGO_UPLOAD`, `SSO_SETTINGS_UPDATE`, `SSO_SETTINGS_TEST`, `DYNDNS_SETTINGS_UPDATE`, `PTR_SETTINGS_UPDATE`, `PROPAGATION_SETTINGS_UPDATE`, `METRICS_SETTINGS_UPDATE`, `METRICS_TOKEN_CREATE`, `METRICS_TOKEN_DELETE`, `LUA_SETTINGS_UPDATE`, `WEBHOOK_CREATE`, `WEBHOOK_UPDATE`, `WEBHOOK_SECRET_ROTATE`, `WEBHOOK_DELETE`, `WEBHOOK_DELIVERY_RETRY` |
| System | `AUDIT_PURGE`, `AUDIT_SETTINGS_UPDATE`, `SECRETS_MIGRATE`, `SECRETS_ROTATE`, `SECRETS_KEY_GENERATED`, `SECRETS_RESET_UNREADABLE`, `SECRETS_DECRYPT_ALL`, `DOWNGRADE_PREPARED` |

`resource_type`-Werte sind klein geschrieben (`record`, `zone`, `dnssec_key`, `user`, `settings`, …).
Geheimnisse, Passwörter, Tokens und Codes stehen nie im Audit-Log.

---

## Propagations-Check

`GET /zones/{server}/{zone}/propagation?name=&type=&content=` (Leserecht; auch Panel-Tokens mit Zonen-Scope).

- Ohne Parameter: Serial-Vergleich der Panel-Server (Serial, `notified_serial`), der autoritativen Nameserver der Zone
  und der eingestellten Resolver. `name` + `type` vergleichen zusätzlich einen Record, `content=true` den kompletten
  Zoneninhalt zwischen den Panel-Servern.
- Nameserver und Resolver werden erst nach Freischaltung unter Einstellungen → Monitoring gefragt (Standard-Resolver
  1.1.1.1, 8.8.8.8, 9.9.9.9; höchstens 10, nur IP-Adressen); bis dahin nur die Panel-Server.
- Höchstens 8 Sekunden je Prüfung, Ergebnisse 10 Sekunden zwischengespeichert (`cached`), 10 Prüfungen je Benutzer
  und Minute (429).
- Antwort: `expected_serial`, `checked_at`, `duration_ms`, `timed_out`, `separate_backends` (Zone auf mehreren
  schreibbaren Servern mit eigener Datenbank – dann zählt der gleiche Inhalt, nicht die gleiche Serial), `nameservers`,
  `external`, `sources` (je Quelle `kind`, `label`, `status`, `serial`, `match`, `record_match`, `latency_ms`,
  `error_code`, `notes` …) und `summary` (`total`, `ok`, `mismatch`, `failed`, `skipped`, `in_sync`).
- Fehler: Referenz-Server unbekannt oder Zone fehlt → 404, nicht geladen oder nicht erreichbar → 503, Zeitüberschreitung
  → 504, meldet selbst einen Fehler → 502, `name` ohne `type` oder nicht vergleichbarer Typ (z. B. LUA) → 422.

---

## LUA-Records

- **Format:** Typ `LUA`, Inhalt `<Ziel-Typ> "<Lua-Code>"`, z. B. `A "ifportup(443, {'192.0.2.1', '192.0.2.2'})"`.
  Ziel-Typen: A, AAAA, CNAME, TXT, MX, SRV, PTR, CAA, NAPTR, LOC, SPF, HTTPS, SVCB, SSHFP, TLSA. Höchstens 4000 Zeichen
  insgesamt, einzeilig, keine doppelten Anführungszeichen im Code (Strings in `'…'`). Den Code möglichst in einem
  einzigen `"…"`-Abschnitt angeben: Mehrere Abschnitte verbindet PowerDNS 4.9 mit Leerzeichen, 5.x ohne.
- **Policy** (Einstellungen → DNS-Optionen → LUA-Records): `admin` (Standard) – nur Admins, per Token nur mit
  `allow_admin`; `manage` – alle mit Schreibrecht auf die Zone; `disabled` – niemand. Löschen lässt das Panel immer zu
  (PowerDNS ab 5.1 nur mit [Freigabe](#powerdns-51-lua-änderungen-freischalten)). Verstöße → 403
  `LUA-Records dürfen nur Administratoren anlegen oder ändern.` bzw.
  `LUA-Records sind in diesem Panel deaktiviert (Einstellungen → DNS-Optionen).`
- `GET /lua/policy` (angemeldet, auch Tokens): `policy`, `can_write`, `reason`, `target_types`, `max_content_length`.
- `GET /lua/server-status[?refresh=true]`: je PowerDNS-Server `version`, `reachable`, `lua_records`
  (`yes`/`shared`/`no`), `record_updates`, `insert_whitespace`, `geoip_backend`, `edns_subnet_processing`, `exec_limit`,
  `health_checks_interval` und `error`, dazu `checked_at` und `cached`; 60 Sekunden Cache, `refresh` wirkt nur für
  Admins; nur für Admins oder Benutzer mit mindestens einem Zonenrecht.
- `GET|PUT /settings/lua` (Admin, nur Session): `{"policy": "admin"|"manage"|"disabled"}`.

Wegen der Anführungszeichen den JSON-Body am besten per Heredoc übergeben:

```bash
curl -sS -H "$H_AUTH" -H "Content-Type: application/json" \
  -X POST "$DNSMGR/api/v1/records/master-fra1/example.com." --data-binary @- <<'EOF'
{"name": "app.example.com.", "type": "LUA", "ttl": 60,
 "records": [{"content": "A \"ifportup(443, {'192.0.2.1', '192.0.2.2'})\""}]}
EOF
```

PowerDNS wertet LUA-Records nur mit `enable-lua-records=yes` (oder `shared`) in der `pdns.conf` aus.

### PowerDNS 5.1: LUA-Änderungen freischalten

Ab PowerDNS 5.1 sind Änderungen an LUA-Records über die API im Auslieferungszustand gesperrt – anlegen, ändern **und
löschen**. Trage auf jedem Server, auf den das Panel schreibt, diese Zeile ein und starte PowerDNS neu:

```ini
enable-lua-record-updates=yes
```

**Nur ab 5.1 eintragen:** PowerDNS 4.9 und 5.0 kennen die Einstellung nicht und starten mit dieser Zeile nicht. Auch
Secondaries brauchen sie, sonst lehnen sie Zonen mit LUA-Records beim Transfer ab.

- **Prüfen:** `record_updates` in `GET /lua/server-status` ist `true` (erlaubt), `false` (gesperrt) oder `null` (Server
  älter als 5.1 und damit nicht eingeschränkt, oder nicht erreichbar).
- **Server aus der URL gesperrt** → 409, nichts wird geändert:
  ```json
  {"detail": {"message": "…", "code": "lua_updates_disabled", "server": "master-fra1"}}
  ```
- **Nur ein weiterer Server gesperrt** → 200, dieser Server meldet in `details` `error: …` mit dem Grund.
- Vorab zeigen es die Bulk-Vorschau (`issues` mit `lua_updates_disabled`) und die Import-Vorschau
  (`lua_updates_blocked`).

---

## DynDNS

### Update

| Endpunkt | Antwort |
|---|---|
| `GET /nic/update?hostname=<fqdn>[,<fqdn>…]&myip=<ip>` | Text, eine Zeile je Hostname (dyndns2-kompatibel) |
| `GET /api/v1/dyndns/update?…` | JSON |
| `POST /api/v1/dyndns/update` | JSON; optionaler Body `{"hostname", "myip", "myipv4", "myipv6"}` überschreibt die Query-Werte |
| `GET /api/v1/dyndns/whoami` | prüft den Token ohne Änderung (`token_name`, `hostnames`, `allowed_types`, `ttl`, `update_ptr`, `client_ip`) |

- **Token** (`dnsmgr_ddns_…`) als **Basic-Auth-Passwort** (Benutzername beliebig) oder `Authorization: Bearer`.
  **Nie in die URL:** Steht ein Token oder ein Parameter wie `password`, `token`, `key`, `secret` im Query-String, wird
  die Anfrage mit `badauth` abgelehnt und ein gültiger Token sofort gesperrt (`DYNDNS_TOKEN_REVOKED`); er braucht dann
  ein neues Secret.
- **IP-Adressen:** `myip` (Komma-Liste, IPv4 und/oder IPv6), `myipv4`, `myipv6`; Platzhalter wie `<ipaddr>` werden
  ignoriert. Ohne Angabe gilt die Client-IP (hinter einem Proxy nur mit `TRUST_PROXY_HEADERS=true`). Private Adressen
  nur, wenn ein Admin sie erlaubt.
- Ohne `hostname` gilt der einzige Hostname des Tokens. Höchstens 20 Hostnamen.
- Unveränderte Werte schreiben nichts (`nochg`), erhöhen keinen Serial und erzeugen kein Audit. Führt die Zone auf
  mehreren schreibbaren Servern, wird ein veralteter Server nachgezogen (`nochg`, Audit mit `details.repair`).

| Code | Bedeutung | HTTP (Text / JSON) |
|---|---|---|
| `good <ip>[,<ip>]` | geändert | 200 |
| `nochg <ip>[,<ip>]` | unverändert | 200 |
| `badauth` | Token fehlt, falsch, deaktiviert, gesperrt; DynDNS global aus; Token in der URL; Browser-Anfrage von fremder Seite | 401 bzw. 403 |
| `nohost` | Hostname nicht im Token, keine verwaltete Zone oder kein Schreibrecht | 200 |
| `notfqdn` | kein gültiger Hostname; `hostname` fehlt, obwohl der Token mehrere hat | 200 / 200, ohne `hostname` 400 |
| `numhost` | mehr als 20 Hostnamen | 200 / 400 |
| `badrequest` | Body von `POST` ist kein gültiges JSON | – / 400 |
| `badip` | IP ungültig, nicht erlaubt (z. B. privat) oder Typ für den Token nicht freigegeben | 200 / 400, bei nicht freigegebenem Typ 200 |
| `dnserr` | PowerDNS hat abgelehnt (z. B. CNAME am Namen) | 200 |
| `911` | PowerDNS nicht erreichbar, interner Fehler oder zu viele Anfragen – der Client soll später wiederholen | 429 (Drosselung) bzw. 503 (alle Hostnamen `911`), mit `Retry-After` |
| `abuse` | Token überschreitet das Limit um ein Vielfaches | 429 |

Grenzen: Ein gültiger Token darf 30 Anfragen in 5 Minuten stellen, darüber `911`, ab 300 `abuse`. Anfragen ohne
gültigen Token: nach 20 Fehlversuchen in 15 Minuten (bzw. 120 Anfragen in 5 Minuten) wird die IP (IPv6 je /64)
gedrosselt; ein gültiger Token funktioniert von dieser IP weiter. Die Grenzen gelten je Backend-Prozess.

JSON-Antwort (je Hostname zusätzlich `detail`, `ptr` und `repair`, sonst `null`; bei abgelehnten Anfragen nur `result`
und `detail`):

```json
{"result": "good", "client_ip": "198.51.100.7", "ip_source": "param",
 "hosts": [{"hostname": "home.example.com.", "zone": "example.com.", "result": "good", "ips": ["198.51.100.7"],
            "changes": [{"type": "A", "status": "updated", "old": ["198.51.100.4"], "new": "198.51.100.7"}],
            "fanout": {"master-fra1": "saved"}}]}
```

```bash
# FRITZ!Box-Update-URL (Benutzername beliebig, Kennwort = Token):
#   https://dns.example.com/nic/update?hostname=<domain>&myip=<ipaddr>,<ip6addr>
curl -sS -u "dyndns:dnsmgr_ddns_…" "https://dns.example.com/nic/update?hostname=home.example.com"
```

### Tokens verwalten (nur Session)

`GET|POST /api/v1/dyndns/tokens`, `PUT|DELETE /api/v1/dyndns/tokens/{id}`, `POST …/{id}/rotate` (neues Secret),
`GET /api/v1/dyndns/zones`; Admins zusätzlich `GET /api/v1/dyndns/admin/tokens` (fremde Tokens nur
aktivieren/deaktivieren/löschen). Anlegen:
`{"name", "hostnames": […], "allowed_types": ["A", "AAAA"], "ttl": 60, "update_ptr": false}` (TTL 60–86400, höchstens 50
Tokens je Benutzer; 403, solange DynDNS global aus ist); der Klartext steht einmal in `plaintext_token`. Ein Token,
dessen Secret gesperrt ist (Token in der URL oder „Alle Zugänge widerrufen“), lässt sich erst nach `rotate` wieder
aktivieren (`PUT` mit `is_active: true` → 409). Global an/aus und private IPs: `GET|PUT /api/v1/settings/dyndns` (Admin,
Session).

---

## PTR-Pflege

- `manage_ptr` an den Record-Endpunkten und `/bulk` (nur A/AAAA): Für neue Werte wird der PTR gesetzt, für entfernte
  bzw. deaktivierte Werte entfernt – nur in Reverse-Zonen, die ein schreibbarer Panel-Server führt, und nur mit
  Schreibrecht des Benutzers (inkl. Token-Scope). Ein PTR, der auf einen anderen Namen zeigt, wird nie überschrieben
  oder entfernt; Classless-Delegationen (RFC 2317) werden erkannt und ausgelassen. PTR-Probleme brechen die
  eigentliche Änderung nie ab.
- Jede geschriebene Reverse-Zone bekommt einen eigenen Audit-Eintrag `PTR_SYNC` (rücksetzbar) und das Ereignis
  `record.ptr_synced`. Beide nennen in `source` die auslösende Änderung: `action` (`CREATE`, `UPDATE`, `DELETE`,
  `BULK_UPDATE`, `ROLLBACK`, `DYNDNS_UPDATE`), `zone` (Forward-Zone), `name` (bei genau einem Namen) und `server`.
- Das Zurücksetzen im Zonenverlauf (`…/history/{id}/rollback`) pflegt PTRs nach dem Admin-Standard; DynDNS-Tokens
  nach ihrer Einstellung `update_ptr`.
- `GET /ptr/config` – Admin-Standard `auto_default` und Zahl der beschreibbaren Reverse-Zonen;
  `GET /ptr/lookup?ip=&name=&server=` – was die PTR-Pflege für eine IP täte (`status`: `ok`, `no_reverse_zone`,
  `classless`, `forbidden`, `error`; `would`: `set`, `unchanged`, `conflict`). Zonennamen und vorhandene PTRs nur mit
  Leserecht auf die Reverse-Zone.
- Admin-Standard: `GET|PUT /settings/ptr` (`{"auto_default": false}`, Session).

---

## Webhooks

### Verwaltung

Alle Pfade unter `/api/v1/auth/me/webhooks`; außer der Liste nur mit Browser-Session.

| Aufruf | Zweck |
|---|---|
| `GET ""` | Liste mit `url_display` (nur Host), `has_url`, `has_secret`, `scope`, Zählern, `stats` je Status, `available_events`, `event_categories`, `worker_enabled`, `worker_running`, `max_attempts`, `retention_days`, `max_webhooks`. Per Token ohne `url` |
| `POST ""` | anlegen: `name`, `url`, `events` (Standard `["*"]`), `scope` (`own` oder `zones`), `is_active`; Antwort 201 mit `webhook`, einmaligem `secret` und `warning`. Höchstens 20 Webhooks je Benutzer |
| `PUT /{id}` | nur gesendete Felder ändern; `rotate_secret: true` liefert `new_secret` |
| `DELETE /{id}` | löscht auch das Zustellprotokoll |
| `POST /{id}/test` | `webhook.test` sofort senden, auch an deaktivierte Webhooks; Antwort 200 mit `{success, message, delivery}`, auch wenn der Empfänger ablehnt |
| `GET /{id}/deliveries?limit=&offset=&status=&event=` | Zustellprotokoll, neueste zuerst |
| `GET /{id}/deliveries/{delivery}` | mit gesendetem `body` und `request_headers` |
| `POST /{id}/deliveries/{delivery}/retry` | erneut senden; 409, wenn bereits eingeplant, der Webhook deaktiviert oder das Secret nicht lesbar ist |

- **`scope`:** `own` = nur Änderungen des Besitzers; `zones` = zusätzlich Änderungen anderer in Zonen, auf die der
  Besitzer ein Zonenrecht hat (Admins: alle Zonen). Maßgeblich sind die Rechte beim Einreihen des Ereignisses.
- **`events`:** `*`, eine Kategorie (`record`, `zone`, `dnssec`, `dyndns` bzw. `record.*`) oder einzelne Ereignisse aus
  dem Katalog; höchstens 30 Einträge. Unbekannte Namen → 400.
- Ziel-URLs in privaten oder internen Netzen werden abgelehnt (bei jedem Versuch geprüft), außer mit
  `WEBHOOK_ALLOW_PRIVATE_URLS=true`. Keine Weiterleitungen.

### Zustellung

- Jedes Ereignis wird in derselben Transaktion wie die Änderung in eine Warteschlange geschrieben und im Hintergrund
  zugestellt (`POST`, `Content-Type: application/json; charset=utf-8`).
- **Wiederholungen:** Bei Verbindungsfehler, Zeitüberschreitung oder einem HTTP-Status außer 2xx folgt der nächste
  Versuch nach ca. 1, 2, 4, 8 und 16 Minuten; nach 6 Versuchen ist die Zustellung `dead`. `Retry-After` bei 429/503 wird
  beachtet (höchstens 1 Stunde). HTTP 410 und gesperrte Ziele beenden sofort.
- **Mindestens einmal, ohne feste Reihenfolge:** Jeder Versuch sendet exakt denselben Body mit derselben Signatur.
  Doppelte Zustellungen am Header `X-DNS-Manager-Delivery` (bzw. `delivery_id`) erkennen. Ein Ereignis an mehrere
  Webhooks hat dieselbe `event_id`.
- Status: `queued`, `in_progress`, `succeeded`, `failed` (wartet auf Wiederholung), `dead`, `cancelled` (Webhook
  deaktiviert/gelöscht oder Zugänge widerrufen). Das Protokoll wird nach 30 Tagen gelöscht.
- Fehlercodes: `http_status`, `redirect`, `gone`, `connect_error`, `timeout`, `total_timeout`, `dns_error`,
  `ssrf_blocked`, `invalid_url`, `internal_error`, `webhook_inactive`, `webhook_deleted`, `owner_inactive`,
  `interrupted`, `secret_unreadable`, `url_unreadable`.
- Mit `BACKGROUND_WORKERS_ENABLED=false` werden Ereignisse nur gesammelt.

### Header

| Header | Inhalt |
|---|---|
| `X-DNS-Manager-Signature` | `sha256=<hex>` – HMAC-SHA256 über den rohen Body mit dem Webhook-Secret |
| `X-DNS-Manager-Event` | Ereignisname |
| `X-DNS-Manager-Delivery` | Zustell-ID (UUID, bleibt über Wiederholungen gleich) |
| `X-DNS-Manager-Attempt` | Nummer des Versuchs (ab 1) |
| `User-Agent` | `PDNS-Manager-Webhook/<version>` |

### Payload (Version 2)

```json
{
  "v": 2,
  "event": "record.created",
  "event_id": "1b0c6c9e-6d0f-4f7e-9a51-0b7a6f3d2e11",
  "delivery_id": "8f3e2a41-2c55-4a0b-8d0e-5b6f9e7c1a22",
  "timestamp": "2026-10-01T09:30:12.123456+00:00",
  "app": "PDNS Manager",
  "app_version": "3.0.2",
  "actor_user_id": 3,
  "actor": {"user_id": 3, "username": "jdoe", "via": "panel_token"},
  "zone": "example.com.",
  "server": "master-fra1",
  "audit_log_id": 1234,
  "data": {
    "server": "master-fra1", "zone": "example.com.", "name": "www.example.com.", "type": "A", "ttl": 300,
    "added": ["203.0.113.10"],
    "changes": [{"name": "www.example.com.", "type": "A", "before": null,
                 "after": {"ttl": 300, "records": [{"content": "203.0.113.10", "disabled": false}]}}],
    "fanout": {"master-fra1": "saved", "master-ams1": "saved"}
  }
}
```

`timestamp` ist der Zeitpunkt des Ereignisses, nicht des Versands. `actor_user_id` bleibt aus Version 1 erhalten,
ebenso die bisherigen Felder in `data`. Der Body ist ASCII-JSON. Ist er größer als 512 KiB, werden zuerst die
`changes` entfernt (`changes_truncated`, `changes_count`), notfalls `data` durch `{"truncated": true}` ersetzt.
`changes` enthält höchstens 200 Einträge (sonst `changes_truncated`/`changes_count`).

### Ereignisse

| Ereignis | `data` (zusätzlich zu `changes`/`fanout`, wo vorhanden) |
|---|---|
| `record.created` | `server`, `zone`, `name`, `type`, `ttl`, `added`, ggf. `ptr` |
| `record.updated` | `server`, `zone`, `name`, `type`, `ttl`, `old_content`, `new_content`, ggf. `ptr` |
| `record.deleted` | `server`, `zone`, `name`, `type`, `content` (`null` = ganzes RRset), ggf. `ptr` |
| `record.bulk` | `server`, `zone`, `created`, `deleted`, `source`, `mode`, `changes_total`, ggf. `ptr` |
| `record.rollback` | `server`, `zone`, `reverted_audit_log_id`, `forced`, ggf. `ptr` |
| `record.ptr_synced` | `server`, `zone` (Reverse-Zone), `source` (`action`, `zone` = Forward-Zone, `name`, `server`) |
| `zone.created` | `zone`, `kind`, `nameservers`, `dnssec`, `results` |
| `zone.updated` | `zone`, `server`, `changed` |
| `zone.deleted` | `zone`, `server`, `zone_still_on_other_server` |
| `zone.imported` | `zone`, `kind`, `content_length`, `results` |
| `dnssec.enabled` | `zone`, `server`, `algorithm`, `key_model`, `nsec3param`, `keys` (ohne private Teile, mit `ds`) |
| `dnssec.disabled` | `zone`, `server`, `deleted_key_ids` |
| `dnssec.key_created` | `zone`, `server`, `key_id`, `keytype`, `algorithm`, `bits`, `active`, `published`, `key_tag`, `ds` |
| `dnssec.key_activated`, `…_deactivated`, `…_published`, `…_unpublished` | Schlüsselangaben (`key_id`, `key_tag`, …) |
| `dnssec.key_deleted` | `zone`, `server`, `key_id`, `key_tag`, `keytype`, `algorithm`, `force` |
| `dnssec.nsec3_changed` | `zone`, `server`, `nsec3param`, `nsec3narrow`, `before` |
| `dyndns.updated` | `server`, `zone`, `hostname`, `type`, `ttl`, `old`, `new`, `token` (`id`, `prefix`, `name`), ggf. `ptr` – nur bei echter Änderung |
| `webhook.test` | `webhook_id`, `webhook_name`, `message` – nur über „Test senden“, nicht abonnierbar |

Ereignisse aus den DNSSEC-Endpunkten enthalten zusätzlich `serial_bumped`. Login-, Benutzer-, Token- und
Einstellungsänderungen lösen keine Webhooks aus.

### Signatur prüfen

Immer den **rohen** Request-Body verwenden, nicht das geparste JSON.

```python
import hmac, hashlib

SECRET = b"dein-webhook-secret"  # aus dem Panel

def verify(raw_body: bytes, signature_header: str) -> bool:
    if not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(SECRET, raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.removeprefix("sha256="))
```

```js
import crypto from "node:crypto";

const SECRET = "dein-webhook-secret";

export function verify(rawBody, signatureHeader) {
  if (!signatureHeader?.startsWith("sha256=")) return false;
  const expected = crypto.createHmac("sha256", SECRET).update(rawBody).digest("hex");
  const given = signatureHeader.slice(7);
  if (given.length !== expected.length) return false;
  return crypto.timingSafeEqual(Buffer.from(expected, "hex"), Buffer.from(given, "hex"));
}
```

---

## Metriken

### Prometheus `GET /metrics`

- Aus, solange kein Scrape-Token besteht: dann 404. Token im Panel unter Einstellungen → Monitoring erzeugen (wird
  einmal angezeigt und verschlüsselt gespeichert) oder `METRICS_TOKEN` (mindestens 24 Zeichen) setzen – dann ist die
  Panel-Einstellung gesperrt (409).
- Aufruf mit `Authorization: Bearer <token>`; falscher oder fehlender Token → 401. Antwort im Prometheus-Textformat.
- Labels verwenden Routen-Vorlagen, nie konkrete Zonennamen.

| Metrik | Typ | Labels |
|---|---|---|
| `pdnsmgr_info` | Gauge | `version` |
| `pdnsmgr_http_requests_total` | Counter | `method`, `route`, `status` |
| `pdnsmgr_http_request_duration_seconds` | Histogram | `method`, `route` |
| `pdnsmgr_pdns_api_requests_total` | Counter | `server`, `method`, `status` |
| `pdnsmgr_pdns_api_request_duration_seconds` | Histogram | `server` |
| `pdnsmgr_pdns_server_up` | Gauge | `server` (nicht geladene Server = 0) |
| `pdnsmgr_pdns_zones` | Gauge | `server` |
| `pdnsmgr_pdns_servers_configured` | Gauge | – |
| `pdnsmgr_database_up` | Gauge | – |
| `pdnsmgr_webhook_deliveries_total` | Counter | `status` (`success`, `retry`, `dead`, `cancelled`) |
| `pdnsmgr_webhook_deliveries_pending` | Gauge | – |
| `pdnsmgr_dyndns_updates_total` | Counter | `result` (`good`, `nochg`, `badauth`, `nohost`, `notfqdn`, `numhost`, `badip`, `abuse`, `dnserr`, `911`, …) |
| `pdnsmgr_login_attempts_total` | Counter | `method`, `result` |
| `pdnsmgr_propagation_checks_total` | Counter | `result` (`in_sync`, `out_of_sync`, `failed`, `rate_limited`, `cached`) |
| `pdnsmgr_metrics_auth_failures_total` | Counter | – |
| `pdnsmgr_migration_errors` | Gauge | – |
| `pdnsmgr_background_task_running` | Gauge | `task` |
| `pdnsmgr_secrets_unreadable_reads` | Gauge | `field` |
| `pdnsmgr_dns_resolution_ok` | Gauge | `purpose` (`captcha`, `smtp`, `oidc`, `ldap`); 1 = alle Hosts auflösbar, 0 = Fehler; nur für konfigurierte Dienste, höchstens alle 60 s geprüft (ab 3.0.1) |

Dazu die Standard-Prozessmetriken von `prometheus_client` (`process_*`, `python_*`).

### Weitere

- `GET /api/v1/metrics` (Admin; per Token nur mit `allow_admin`): `{app, version, uptime_seconds, api_request_count}`.
- `GET /api/v1/settings/monitoring/status` (Admin, Session): Hintergrund-Aufgaben, Migrationsfehler, nicht geladene
  Server, Zustand der Verschlüsselung und ab 3.0.1 `dns`, der DNS-Selbsttest des Backends. Geprüft werden nur Hosts
  aus der gespeicherten Konfiguration, die das Panel tatsächlich nutzt (Captcha-Anbieter mit Site-Key, SMTP-Server
  bei aktivem SMTP, OIDC-Issuer und LDAP-Server bei aktiver Anmeldung; höchstens 8 Hosts, keine IP-Adressen;
  Captcha- und OIDC-Hosts nicht, wenn für sie ein HTTPS-Proxy aus der Umgebung greift), höchstens 3 s je Host,
  Ergebnisse 60 s zwischengespeichert. Felder:
  - `status`: `ok` (alle Hosts auflösbar), `error` (mindestens einer nicht), `skipped` (kein externer Host
    konfiguriert) oder `unknown` (Einstellungen nicht lesbar, z. B. Datenbank nicht erreichbar).
  - `checked`: `[{host, purposes}]`, `purposes` aus `captcha`, `smtp`, `oidc`, `ldap`.
  - `failed`: `[{host, purposes, code, error}]`, `code` `temporary`, `not_found`, `timeout` oder `error`, `error` =
    Meldung des Resolvers.
  - `checked_at`: Zeitpunkt (ISO 8601, UTC) des ältesten verwendeten Ergebnisses; `null` bei `skipped` und `unknown`.
  - `resolv_conf_default_ns`: `true` nur bei Fehlern, wenn `/etc/resolv.conf` im Container den Docker-Vermerk
    `# Used default nameservers.` trägt (typisch nach einem Start vor dem Netz des Hosts); allein kein Fehler.

  Nur `status: "error"` setzt `ok` auf `false`; `skipped` und `unknown` nicht.
- `GET /health` für Uptime-Checks (siehe [Grundlagen](#grundlagen)).

---

## ACME / DNS-01

ACME-Tokens (`dnsmgr_acme_…`) legen Admins unter **Einstellungen → ACME / Auto-TLS** an, mit einer Liste erlaubter
Zonen. Sie dürfen ausschließlich `_acme-challenge.*`-TXT-Records in diesen Zonen anlegen und entfernen.

- `POST /api/v1/acme/present` und `POST /api/v1/acme/cleanup` mit
  `{"domain": "smtp.example.com", "validation": "<Wert>"}`. Antwort 200 mit `zone`, `record` (z. B.
  `_acme-challenge.smtp.example.com.`) und `servers` (je Server `ok`). `cleanup` darf mehrfach laufen.
- Fehler: Token fehlt oder ungültig → 401, Domain in keiner erlaubten Zone → 403, kein Server hat den Record angenommen
  → 502.
- `GET /api/v1/acme/whoami` prüft den Token (`token_name`, `allowed_zones`, `last_used_at`).
- Fertiger certbot-Hook: `scripts/certbot-dns-dnsmanager.sh`.

---

## Endpunkt-Übersicht

Alle 170 Routen des Backends (ohne `HEAD` und die Auslieferung der Oberfläche). Pfade mit `/api/v1`, Platzhalter
`{server}` = Servername, `{zone}` = Zonenname mit Punkt. Spalte „Zugang“ siehe
[Zugangsklassen](#zugangsklassen-der-endpunkte).

#### Einrichtung und Anmeldung

| Methode | Pfad | Zugang | Zweck |
|---|---|---|---|
| GET | `/api/v1/setup/status` | öffentlich | Einrichtungsstatus |
| POST | `/api/v1/setup/register` | öffentlich | ersten Admin anlegen (nur während der Einrichtung) |
| POST | `/api/v1/auth/login` | öffentlich | Anmeldung (Formular: `username`, `password`, optional `totp_code`, `captcha_token`); setzt das Session-Cookie; 200 mit `need_two_factor`, wenn der 2FA-Code fehlt; 503 bei gestörtem LDAP |
| POST | `/api/v1/auth/login/2fa` | öffentlich | 2FA-Schritt (`totp_code`, `two_factor_token` optional) |
| POST | `/api/v1/auth/logout` | öffentlich | Abmelden (Cookie löschen) |
| POST | `/api/v1/auth/register` | öffentlich | Selbst-Registrierung (wenn freigeschaltet) |
| POST | `/api/v1/auth/forgot-password` | öffentlich | Reset-Link anfordern |
| POST | `/api/v1/auth/reset-password` | öffentlich | Passwort per Reset-Link setzen |
| POST | `/api/v1/auth/webauthn/login/begin` | öffentlich | Passkey-Anmeldung (Start) |
| POST | `/api/v1/auth/webauthn/login/complete` | öffentlich | Passkey-Anmeldung (Abschluss) |
| GET | `/api/v1/auth/sso/providers` | öffentlich | SSO-Anbieter für die Login-Seite (ohne Secrets) |
| GET | `/api/v1/auth/oidc/start` | öffentlich | OIDC-Anmeldung starten (Weiterleitung) |
| GET | `/api/v1/auth/oidc/callback` | öffentlich | OIDC-Rücksprung (Redirect-URI beim Anbieter) |

#### Eigenes Konto

| Methode | Pfad | Zugang | Zweck |
|---|---|---|---|
| GET | `/api/v1/auth/me` | angemeldet | eigenes Konto inkl. Block `auth` (Zugangsart, Token-Scope) |
| PUT | `/api/v1/auth/me` | Session | Profil ändern |
| PUT | `/api/v1/auth/me/password` | Session | eigenes Passwort ändern |
| GET | `/api/v1/auth/me/totp/status` | Session | 2FA-Status |
| POST | `/api/v1/auth/me/totp/begin` | Session | 2FA einrichten (Start) |
| POST | `/api/v1/auth/me/totp/enable` | Session | 2FA aktivieren |
| POST | `/api/v1/auth/me/totp/disable` | Session | 2FA abschalten |
| GET | `/api/v1/auth/me/webauthn/credentials` | Session | eigene Passkeys |
| POST | `/api/v1/auth/me/webauthn/register/begin` | Session | Passkey registrieren (Start) |
| POST | `/api/v1/auth/me/webauthn/register/complete` | Session | Passkey registrieren (Abschluss) |
| DELETE | `/api/v1/auth/me/webauthn/credentials/{cred_id}` | Session | Passkey löschen |
| POST | `/api/v1/auth/me/sso/oidc/link` | Session | eigenes Konto mit OIDC verknüpfen |
| POST | `/api/v1/auth/me/sso/ldap/link` | Session | eigenes Konto mit LDAP verknüpfen |

#### Panel-API-Tokens

| Methode | Pfad | Zugang | Zweck |
|---|---|---|---|
| GET | `/api/v1/auth/me/panel-tokens` | Session | eigene Panel-Tokens |
| POST | `/api/v1/auth/me/panel-tokens` | Session | Panel-Token anlegen (Klartext einmal in der Antwort) |
| PUT | `/api/v1/auth/me/panel-tokens/{token_id}` | Session | Panel-Token ändern, pausieren, Laufzeit setzen |
| DELETE | `/api/v1/auth/me/panel-tokens/{token_id}` | Session | Panel-Token widerrufen (endgültig) |
| GET | `/api/v1/auth/users/{user_id}/panel-tokens` | Session, Admin | Tokens eines Benutzers ansehen |
| DELETE | `/api/v1/auth/users/{user_id}/panel-tokens/{token_id}` | Session, Admin | einen Token eines Benutzers widerrufen |
| DELETE | `/api/v1/auth/users/{user_id}/panel-tokens` | Session, Admin | alle Tokens eines Benutzers widerrufen |

#### Benutzerverwaltung

| Methode | Pfad | Zugang | Zweck |
|---|---|---|---|
| GET | `/api/v1/auth/users` | Admin | Benutzerliste (mit `auth_source`, `panel_token_count`, Block `sso`) |
| POST | `/api/v1/auth/users` | Session, Admin | Benutzer anlegen |
| PUT | `/api/v1/auth/users/{user_id}` | Session, Admin | Benutzer ändern (nicht das eigene Konto deaktivieren/herabstufen) |
| DELETE | `/api/v1/auth/users/{user_id}` | Session, Admin | Benutzer löschen |
| PUT | `/api/v1/auth/users/{user_id}/reset-password` | Session, Admin | Zufallspasswort; ohne Body mit erzwungenem Wechsel |
| POST | `/api/v1/auth/users/{user_id}/send-reset-link` | Session, Admin | Reset-Link per E-Mail (24 h gültig) |
| POST | `/api/v1/auth/users/{user_id}/reset-2fa` | Session, Admin | 2FA eines Benutzers zurücksetzen |
| DELETE | `/api/v1/auth/users/{user_id}/webauthn-credentials` | Session, Admin | alle Passkeys eines Benutzers entfernen |
| GET | `/api/v1/auth/users/{user_id}/access-summary` | Admin | Zähler der Zugänge (Tokens, DynDNS, Webhooks, Passkeys, 2FA) |
| POST | `/api/v1/auth/users/{user_id}/revoke-access` | Session, Admin | „Alle Zugänge widerrufen“ |
| POST | `/api/v1/auth/users/{user_id}/convert-to-local` | Session, Admin | SSO-/LDAP-Konto in lokales Konto umwandeln (Bestätigung nötig) |
| PUT | `/api/v1/auth/users/{user_id}/zones` | Session, Admin | Zonenrechte setzen (`read`/`manage`) |
| GET | `/api/v1/auth/users/{user_id}/zones` | Admin | Zonenrechte lesen |

#### Webhooks

| Methode | Pfad | Zugang | Zweck |
|---|---|---|---|
| GET | `/api/v1/auth/me/webhooks` | angemeldet | eigene Webhooks (per Token ohne Ziel-URL) |
| POST | `/api/v1/auth/me/webhooks` | Session | Webhook anlegen (Secret einmal in der Antwort) |
| PUT | `/api/v1/auth/me/webhooks/{webhook_id}` | Session | Webhook ändern, `rotate_secret` |
| DELETE | `/api/v1/auth/me/webhooks/{webhook_id}` | Session | Webhook löschen (inkl. Zustellprotokoll) |
| POST | `/api/v1/auth/me/webhooks/{webhook_id}/test` | Session | `webhook.test` sofort senden (höchstens alle 10 s) |
| GET | `/api/v1/auth/me/webhooks/{webhook_id}/deliveries` | Session | Zustellprotokoll (`limit`, `offset`, `status`, `event`) |
| GET | `/api/v1/auth/me/webhooks/{webhook_id}/deliveries/{delivery_pk}` | Session | eine Zustellung mit Body und Headern |
| POST | `/api/v1/auth/me/webhooks/{webhook_id}/deliveries/{delivery_pk}/retry` | Session | Zustellung erneut senden |

#### Server und Suche

| Methode | Pfad | Zugang | Zweck |
|---|---|---|---|
| GET | `/api/v1/servers` | angemeldet | PowerDNS-Server mit `version`, `is_reachable`, `allow_writes`; `url` nur für Admins |
| GET | `/api/v1/servers/{server}` | angemeldet | Server-Info; `url` nur für Admins |
| GET | `/api/v1/servers/{server}/statistics` | angemeldet | PowerDNS-Statistik (nur Admins, nicht mit Zonen-Token) |
| GET | `/api/v1/search/{server}` | angemeldet | Suche auf einem Server (`q`, `max_results`, `object_type`) |
| GET | `/api/v1/search` | angemeldet | Suche über alle Server |

#### Zonen

| Methode | Pfad | Zugang | Zweck |
|---|---|---|---|
| GET | `/api/v1/zones/{server}` | angemeldet | Zonen eines Servers (nur sichtbare) |
| GET | `/api/v1/zones/{server}/{zone}/detail` | Zone: Lesen | Zone mit RRsets |
| POST | `/api/v1/zones` | Admin | Zone anlegen (auf allen schreibbaren bzw. gewählten Servern) |
| PUT | `/api/v1/zones/{server}/{zone}` | Zone: Schreiben | Zone ändern; `kind`, `masters`, `account` nur Admins |
| DELETE | `/api/v1/zones/{server}/{zone}` | Admin | Zone auf diesem Server löschen |
| POST | `/api/v1/zones/{server}/{zone}/notify` | Zone: Schreiben | NOTIFY senden (nur dieser Server) |
| GET | `/api/v1/zones/{server}/{zone}/export` | Zone: Lesen | Export als BIND-Zonendatei (`content`, `filename`) |
| GET | `/api/v1/zones/{server}/{zone}/soa-check` | Zone: Lesen | SOA-Hostmaster prüfen (ab 3.0.1) |
| POST | `/api/v1/zones/{server}/{zone}/soa-repair` | Zone: Schreiben | SOA-Hostmaster auf `hostmaster.<zone>` setzen (ab 3.0.1) |
| GET | `/api/v1/zones/maintenance/soa-check` | Admin | Zonen mit falschem SOA-Hostmaster auflisten (ab 3.0.1) |
| POST | `/api/v1/zones/maintenance/soa-repair` | Admin | SOA-Hostmaster mehrerer Zonen reparieren (ab 3.0.1) |
| POST | `/api/v1/zones/import/preview` | Admin | Import-Vorschau (Diff, LUA-Felder, gesperrte Server) |
| POST | `/api/v1/zones/import` | Admin | Zonendatei als neue Zone importieren |

#### Records und Bulk

| Methode | Pfad | Zugang | Zweck |
|---|---|---|---|
| GET | `/api/v1/records/{server}/{zone}` | Zone: Lesen | Records einer Zone |
| POST | `/api/v1/records/{server}/{zone}/bulk/preview` | Zone: Schreiben | Bulk-Vorschau (schreibt nichts) |
| POST | `/api/v1/records/{server}/{zone}/bulk` | Zone: Schreiben | Bulk-Änderung |
| POST | `/api/v1/records/{server}/{zone}` | Zone: Schreiben | Werte zu einem RRset hinzufügen bzw. RRset anlegen |
| DELETE | `/api/v1/records/{server}/{zone}/delete` | Zone: Schreiben | Wert (mit `content`) oder ganzes RRset löschen |
| PUT | `/api/v1/records/{server}/{zone}` | Zone: Schreiben | einen Wert ersetzen (`old_content` → `new_content`) |

#### Zonenverlauf, Rollback, Propagation

| Methode | Pfad | Zugang | Zweck |
|---|---|---|---|
| GET | `/api/v1/zones/{server}/{zone}/history` | Zone: Lesen | Zonenverlauf (Filter, `total`) |
| GET | `/api/v1/zones/{server}/{zone}/history/{id}/rollback-preview` | Zone: Schreiben | Rollback-Vorschau |
| POST | `/api/v1/zones/{server}/{zone}/history/{id}/rollback` | Zone: Schreiben | Änderung zurücksetzen (`force`) |
| GET | `/api/v1/zones/{server}/{zone}/history/{id}` | Zone: Lesen | ein Verlaufseintrag mit allen `changes` |
| GET | `/api/v1/zones/{server}/{zone}/propagation` | Zone: Lesen | Propagations-Check (`name`, `type`, `content`) |
| GET | `/api/v1/settings/propagation` | Session, Admin | externe DNS-Abfragen, Resolver |
| PUT | `/api/v1/settings/propagation` | Session, Admin | externe DNS-Abfragen freischalten, Resolver setzen |

#### DNSSEC

| Methode | Pfad | Zugang | Zweck |
|---|---|---|---|
| GET | `/api/v1/dnssec/{server}/{zone}/status` | Zone: Lesen | DNSSEC-Status, Schlüssel, Rollover-Phase, Hinweise |
| GET | `/api/v1/dnssec/{server}/{zone}/parent-ds` | Zone: Lesen | DS der Elternzone bei den Resolvern |
| GET | `/api/v1/dnssec/{server}/{zone}/dnskey-check` | Zone: Lesen | DNSKEY je autoritativem Nameserver (`key_tag`, max. 12) |
| GET | `/api/v1/dnssec/{server}/{zone}/ds` | Zone: Lesen | DS-Records für den Registrar |
| GET | `/api/v1/dnssec/{server}/{zone}/keys` | Zone: Lesen | Schlüssel (ohne private Teile) |
| POST | `/api/v1/dnssec/{server}/{zone}/keys` | Zone: Schreiben | Schlüssel anlegen |
| POST | `/api/v1/dnssec/{server}/{zone}/enable` | Zone: Schreiben | DNSSEC aktivieren (idempotent) |
| POST | `/api/v1/dnssec/{server}/{zone}/disable` | Zone: Schreiben | DNSSEC deaktivieren (`force`) |
| PUT | `/api/v1/dnssec/{server}/{zone}/nsec3` | Zone: Schreiben | NSEC/NSEC3 ändern |
| POST | `/api/v1/dnssec/{server}/{zone}/keys/{key_id}/activate` | Zone: Schreiben | Schlüssel aktivieren |
| POST | `/api/v1/dnssec/{server}/{zone}/keys/{key_id}/deactivate` | Zone: Schreiben | Schlüssel deaktivieren (`force`) |
| GET | `/api/v1/dnssec/{server}/{zone}/keys/{key_id}` | Zone: Schreiben | ein Schlüssel (ohne privaten Teil) |
| PUT | `/api/v1/dnssec/{server}/{zone}/keys/{key_id}` | Zone: Schreiben | `active`/`published` ändern (`force`) |
| DELETE | `/api/v1/dnssec/{server}/{zone}/keys/{key_id}` | Zone: Schreiben | Schlüssel löschen (`force`) |

#### LUA und PTR

| Methode | Pfad | Zugang | Zweck |
|---|---|---|---|
| GET | `/api/v1/lua/policy` | angemeldet | LUA-Policy und `can_write` für den Aufrufer |
| GET | `/api/v1/lua/server-status` | angemeldet | LUA-Status und Version je PowerDNS-Server (mind. ein Zonenrecht; `refresh` nur Admins) |
| GET | `/api/v1/ptr/config` | angemeldet | PTR-Standard und Zahl beschreibbarer Reverse-Zonen |
| GET | `/api/v1/ptr/lookup` | angemeldet | Vorschau der PTR-Pflege für eine IP (`ip`, `name`, `server`) |

#### DynDNS

| Methode | Pfad | Zugang | Zweck |
|---|---|---|---|
| GET | `/api/v1/dyndns/update` | DynDNS-Token | DynDNS-Update, JSON-Antwort |
| POST | `/api/v1/dyndns/update` | DynDNS-Token | DynDNS-Update, optional JSON-Body |
| GET | `/api/v1/dyndns/whoami` | DynDNS-Token | DynDNS-Token prüfen, ohne Änderung |
| GET | `/api/v1/dyndns/info` | angemeldet | Grenzen und Basis-URL für die DynDNS-Karte |
| GET | `/api/v1/dyndns/zones` | Session | Zonen, in denen Hostnamen freigegeben werden können |
| GET | `/api/v1/dyndns/tokens` | Session | eigene DynDNS-Tokens |
| POST | `/api/v1/dyndns/tokens` | Session | DynDNS-Token anlegen (Klartext einmal) |
| PUT | `/api/v1/dyndns/tokens/{token_id}` | Session | DynDNS-Token ändern (Admins bei fremden nur `is_active`) |
| POST | `/api/v1/dyndns/tokens/{token_id}/rotate` | Session | neues Secret |
| DELETE | `/api/v1/dyndns/tokens/{token_id}` | Session | DynDNS-Token löschen |
| GET | `/api/v1/dyndns/admin/tokens` | Session, Admin | alle DynDNS-Tokens mit Besitzer |
| GET | `/nic/update` | DynDNS-Token | DynDNS-Update (dyndns2, Textantwort) |

#### ACME

| Methode | Pfad | Zugang | Zweck |
|---|---|---|---|
| POST | `/api/v1/acme/present` | ACME-Token | `_acme-challenge`-TXT anlegen (`domain`, `validation`) |
| POST | `/api/v1/acme/cleanup` | ACME-Token | `_acme-challenge`-TXT entfernen |
| GET | `/api/v1/acme/whoami` | ACME-Token | ACME-Token prüfen |

#### Vorlagen

| Methode | Pfad | Zugang | Zweck |
|---|---|---|---|
| GET | `/api/v1/templates` | angemeldet | Zonen-Vorlagen |
| POST | `/api/v1/templates` | Admin | Vorlage anlegen (TTL 60–604800) |
| PUT | `/api/v1/templates/{template_id}` | Admin | Vorlage ändern |
| DELETE | `/api/v1/templates/{template_id}` | Admin | Vorlage löschen |

#### Audit-Log

| Methode | Pfad | Zugang | Zweck |
|---|---|---|---|
| GET | `/api/v1/audit-log` | Admin | Audit-Log (Filter, `total`, `full`) |
| GET | `/api/v1/audit-log/export` | Admin | Audit-Log als CSV (gleiche Filter) |
| GET | `/api/v1/audit-log/settings` | Session, Admin | Aufbewahrung lesen |
| PUT | `/api/v1/audit-log/settings` | Session, Admin | Aufbewahrung setzen (`retention_days`) |
| GET | `/api/v1/audit-log/{id}` | Admin | ein Audit-Eintrag ungekürzt |

#### Einstellungen

| Methode | Pfad | Zugang | Zweck |
|---|---|---|---|
| GET | `/api/v1/settings/app-info` | öffentlich | öffentliche App-Angaben (Name, Logo, Standardsprache, Registrierung) |
| GET | `/api/v1/settings/admin-info` | Session, Admin | Admin-Angaben (Installationspfad, Basis-URL) |
| PUT | `/api/v1/settings/app-info` | Session, Admin | App-Angaben, Basis-URL, Registrierung |
| POST | `/api/v1/settings/app-logo` | Session, Admin | Logo hochladen |
| GET | `/api/v1/settings/servers` | Session, Admin | Server-Konfiguration (`api_key_status`) |
| POST | `/api/v1/settings/servers` | Session, Admin | Server anlegen |
| PUT | `/api/v1/settings/servers/{server_id}` | Session, Admin | Server ändern (`url` nur mit neuem `api_key`) |
| DELETE | `/api/v1/settings/servers/{server_id}` | Session, Admin | Server löschen |
| GET | `/api/v1/settings/servers/{server_id}/api-key` | Session, Admin | API-Key anzeigen (auditiert) |
| POST | `/api/v1/settings/servers/test` | Session, Admin | Verbindung testen |
| GET | `/api/v1/settings/smtp` | Session, Admin | SMTP-Einstellungen (`password_unreadable`) |
| PUT | `/api/v1/settings/smtp` | Session, Admin | SMTP speichern |
| POST | `/api/v1/settings/smtp/test` | Session, Admin | SMTP-Verbindung testen (optional mit Formularwerten) |
| POST | `/api/v1/settings/smtp/test-email` | Session, Admin | Test-Mail senden |
| GET | `/api/v1/settings/captcha` | Session, Admin | Captcha-Einstellungen (`secret_key_unreadable`) |
| PUT | `/api/v1/settings/captcha` | Session, Admin | Captcha speichern |
| POST | `/api/v1/settings/captcha/test` | Session, Admin | Captcha-Token prüfen |
| GET | `/api/v1/settings/welcome-email` | Session, Admin | Welcome-Mail |
| PUT | `/api/v1/settings/welcome-email` | Session, Admin | Welcome-Mail speichern |
| POST | `/api/v1/settings/welcome-email/test` | Session, Admin | Welcome-Mail testen |
| GET | `/api/v1/settings/acme/tokens` | Session, Admin | ACME-Tokens |
| POST | `/api/v1/settings/acme/tokens` | Session, Admin | ACME-Token anlegen |
| DELETE | `/api/v1/settings/acme/tokens/{token_id}` | Session, Admin | ACME-Token löschen |
| GET | `/api/v1/settings/secrets/status` | Session, Admin | Status der Verschlüsselung (nie Werte) |
| GET | `/api/v1/settings/sso` | Session, Admin | SSO-Einstellungen |
| PUT | `/api/v1/settings/sso` | Session, Admin | SSO speichern (kritische Felder mit `step_up`) |
| POST | `/api/v1/settings/sso/test` | Session, Admin | SSO-Verbindung testen (LDAP mit `test_password` zählt im Login-Limit, gesperrt → 429) |
| GET | `/api/v1/settings/dyndns` | Session, Admin | DynDNS global an/aus, private IPs |
| PUT | `/api/v1/settings/dyndns` | Session, Admin | DynDNS-Einstellungen speichern |
| GET | `/api/v1/settings/ptr` | Session, Admin | PTR-Standard (`auto_default`) |
| PUT | `/api/v1/settings/ptr` | Session, Admin | PTR-Standard setzen |
| GET | `/api/v1/settings/metrics` | Session, Admin | Prometheus-Einstellungen |
| PUT | `/api/v1/settings/metrics` | Session, Admin | `/metrics` ein/aus (409 mit `METRICS_TOKEN`) |
| POST | `/api/v1/settings/metrics/token` | Session, Admin | Scrape-Token erzeugen (einmal angezeigt) |
| DELETE | `/api/v1/settings/metrics/token` | Session, Admin | Scrape-Token löschen |
| GET | `/api/v1/settings/monitoring/status` | Session, Admin | Systemstatus (Hintergrund-Aufgaben, Migrationen, Server, Verschlüsselung, Namensauflösung) |
| GET | `/api/v1/settings/lua` | Session, Admin | LUA-Policy |
| PUT | `/api/v1/settings/lua` | Session, Admin | LUA-Policy setzen (`admin`, `manage`, `disabled`) |

#### System

| Methode | Pfad | Zugang | Zweck |
|---|---|---|---|
| GET | `/vite.svg` | öffentlich | Icon der Oberfläche |
| GET | `/api/v1/metrics` | Admin | einfache Laufzeitwerte als JSON |
| GET | `/metrics` | Scrape-Token | Prometheus-Scrape |
| GET | `/api` | öffentlich | API-Info (Name, Version, Präfix) |
| GET | `/health` | öffentlich | Health-Check |

---

## Praxis-Tipps

- **Token sparsam anlegen:** nur die nötigen Zonen, Leserecht wo möglich, immer mit Laufzeit; `allow_admin` nur für
  Skripte, die Zonen anlegen/löschen oder das Audit-Log lesen. Den Token nicht ins Git, sondern z. B. in eine Datei mit
  Rechten 600 oder eine Umgebungsvariable des Skripts.
- **Prüfen, was ein Token darf:** `GET /api/v1/auth/me` (Block `auth`).
- **Ergebnis je Server auswerten:** Bei mehreren Servern immer `details` prüfen – `error: …` oder
  `skipped (not loaded: …)` zeigt, wo eine Änderung nicht angekommen ist.
- **Fehler am Code erkennen:** Statuscode und [`code`](#maschinenlesbare-codes) auswerten, den Text nur anzeigen oder
  protokollieren. Für englische Logs `X-UI-Language: en` mitsenden.
- **Werte vergleichen:** PowerDNS kann einen Wert anders schreiben, als du ihn gesendet hast
  ([Umlaute](#umlaute-und-andere-sonderzeichen), Kurzform von IPv6-Adressen). Lies den Stand nach dem Schreiben neu,
  statt mit dem gesendeten Text zu vergleichen.
- **Idempotenz:** `POST /records` fügt Werte hinzu, ein bereits vorhandener Wert wird nicht verdoppelt. Wer einen
  Zielzustand setzen will, nimmt `/bulk` mit `create` (ersetzt das RRset). `POST …/dnssec/…/enable` ist idempotent.
- **Gleichzeitige Änderungen:** Für Skripte, die nicht blind überschreiben sollen, erst `…/bulk/preview` aufrufen und
  die zurückgegebenen `ops` (mit `expected`) unverändert an `/bulk` senden; ein 409 heißt, dass jemand dazwischen
  geändert hat.
- **Webhooks entgegennehmen:** Signatur über den rohen Body prüfen, Duplikate über `X-DNS-Manager-Delivery` erkennen,
  schnell mit 2xx antworten und längere Arbeit asynchron erledigen.
- **Nicht mit Benutzername/Passwort skripten:** Login-Endpunkte sind gedrosselt und unterliegen 2FA und SSO; für
  Automatisierung einen Panel-Token verwenden.
