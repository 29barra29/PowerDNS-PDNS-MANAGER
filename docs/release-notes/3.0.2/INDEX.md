# Release-Notes 3.0.2 – Übersicht

PowerDNS 5.1, Meldungen und Anleitung in der Sprache des Benutzers und eine sichere Erstinstallation. Die konsolidierte,
für Betreiber geschriebene Fassung steht im [README → v3.0.2](../../../README.md#v302); die API-Änderungen in
[docs/PANEL-API.md](../../PANEL-API.md).

Kein Schema-Bruch, keine neue Pflicht-Einstellung, Rückweg auf 3.0.1 ohne Vorbereitung möglich. Anmeldungen, API-Tokens
und verschlüsselte Geheimnisse bleiben gültig, die `.env` wird nicht geändert. Der Datenbank-Container wird beim Update
einmal neu angelegt (wenige Sekunden, die Daten bleiben).

## English summary

- **Update:** nothing to prepare when coming from 3.0.x, run `./update.sh`. Your `.env` is not changed and the panel
  stays reachable at the same address. The database container is recreated once (a few seconds, the data stays). The
  first update still runs the previous script, so its output is in German; make sure that "Backup ok" appears before
  "Baue backend neu". [Going back to 3.0.1](../../../INSTALL.en.md#back-to-301) needs no preparation.
- **Coming from 2.4.1 or older:** the old update script cannot create a database dump with the image `mariadb:11` and
  continues without one. Create the dump by hand first, in the project folder with the database running:
  ```bash
  ( umask 077; docker exec dns-manager-db sh -c 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" mariadb-dump --single-transaction -u root dns_manager' > backup_2.x.sql )
  tail -n 1 backup_2.x.sql     # has to show "-- Dump completed on …"
  ```
  Then follow [Upgrading from 2.x to 3.0](../../../INSTALL.en.md#upgrading-from-2x-to-30).
- **Data loss with simultaneous changes fixed:** if two people, scripts or tokens changed values with the same name and
  type at the same time, one of the values could be lost although the panel had confirmed both changes. This affected
  all PowerDNS versions, and also Let's Encrypt challenges for a domain and its wildcard. Changes to the same zone now
  run one after another on each server.
- **Data loss with PowerDNS 4.9 fixed:** in 3.0.0 and 3.0.1, disabled values of a record were lost when another value
  with the same name and type was added, changed or deleted through the panel or the API. PowerDNS 5.0 and 5.1 were not
  affected. If you use 4.9 and have disabled records, please check them; if a value was created or disabled in the
  panel, the "History" tab of the zone still shows that entry (for values that were created disabled only under "Raw data
  (JSON)"); add the value again by hand, a rollback does not restore it.
- **PowerDNS 4.9, 5.0 and 5.1 are supported and tested,** also combined. 5.1.8 or newer is recommended. PowerDNS 5.1
  refuses changes to LUA records unless `enable-lua-record-updates=yes` is set in `pdns.conf`, on secondaries as well.
  Add this line only from 5.1 on, older versions fail to start if it is set, and restart PowerDNS afterwards. Before moving to
  5.1, see the [checklist](../../../INSTALL.en.md#before-upgrading-powerdns-to-51).
- **Your language:** server messages and emails now come in all six languages of the interface. `install.sh`,
  `setup.sh` and `update.sh` speak English and German (`--lang en`). There is an English [README](../../../README.en.md)
  and [installation guide](../../../INSTALL.en.md).
- **New installations** can only be reached on the server itself (`127.0.0.1`) until you choose something else;
  `./setup.sh --print-access` shows how to reach the panel. Existing installations stay as they are, but setting
  `BIND_ADDR` is [recommended](../../../INSTALL.en.md#existing-installations).
- **Public base URL:** if the first administrator was created through `http://localhost:5380`, that address is stored as
  the base URL and links in emails point to it. The log now warns at startup; correct it under Settings → Profile.
- **Parallel requests** with the same API, ACME or DynDNS token no longer end in error 500 or `911` with MariaDB 11.6.2
  or newer, and large bulk changes no longer freeze the panel.
- **API:** `POST /api/v1/zones` and `POST /api/v1/zones/import` now return an error status (4xx or 502, codes
  `zone_create_failed` and `zone_import_failed`) if it did not work on any server; they used to return 200. An unknown
  server when writing records gives 404 instead of 403. If a PowerDNS server rejects its API key, the panel answers 502
  instead of 401. If a PowerDNS server cannot be reached, `detail` is now an
  object with `message` and `code` (`pdns_unreachable`) instead of a text. The new optional header `X-UI-Language`
  selects the language of messages; without it nothing else changes for existing scripts.

## Arbeitspakete

| Paket | Inhalt |
|---|---|
| WS302-PDNS5 | PowerDNS 4.9, 5.0 und 5.1: deaktivierte Werte bleiben auf 4.9 erhalten, Umlaute als `\DDD`, LUA-Sperre von 5.1, lesbare Fehler, Import mit Fehlerstatus, unlesbare Zonen, DNSSEC-Schlüssel beim Deaktivieren nicht veröffentlichen |
| WS302-UI | Record-Werte lesbar anzeigen und eingeben, Punycode-Vorschlag, TXT nach Bytes geteilt, Import-Dialog mit Grund je Server, Vorlagen nach den Regeln des Record-Dialogs, Hinweise zur LUA-Sperre |
| WS302-I18N-CORE, WP1–WP4 | Meldungen des Backends in sechs Sprachen (`X-UI-Language`), Prüfung auf nicht übersetzte Meldungen |
| WS302-LOCALES | Texte aller sechs Sprachen überarbeitet, E-Mails in sechs Sprachen, Startabbruch auf Deutsch und Englisch |
| WS302-INSTALLER | `install.sh`, `setup.sh` und `update.sh` zweisprachig, lokale Bindung bei neuen Installationen, Datenbank-Host `dns-manager-db`, Installer-Test und statische Prüfungen in der CI |
| WS302-DOCS, API-DOCS | README, INSTALL und PANEL-API auf dem Stand von 3.0.2 und auf Englisch; Befehle nachgeprüft |
| WS302-SHOTS | Screenshots auf Deutsch und Englisch aus einer Testumgebung mit Beispieldaten |
| WS302-FIX, REVIEW | Abnahme: gleichzeitige Änderungen, parallele Token-Anfragen, große Zonen, Fehlerantworten, Darstellung in sechs Sprachen, Anleitung im Durchlauf geprüft |
| WS302-E2E | PowerDNS-Version der End-to-End-Tests wählbar, wöchentlicher Lauf gegen 5.1, 5.0 und 4.9 |

## Umfang der Abnahme

- Backend-Tests inkl. Datenbank (MariaDB 11), Frontend-Tests, Locale-Prüfung, Build, wie in der CI aus einem frischen Klon.
- Statische Prüfungen (u. a. zweisprachige Skripte und Anleitungen) und Installer-Test auf Deutsch und Englisch.
- E2E gegen PowerDNS 5.1 (mit und ohne `enable-lua-record-updates`), 5.0, 4.9 und gemischt sowie Browser-Tests.
- Upgrade 2.4.1 → 3.0.2 mit Downgrade und erneutem Upgrade; 3.0.1 → 3.0.2 → 3.0.1 → 3.0.2 mit einer unter 3.0.1
  gefüllten Datenbank, offenen Sitzungen und vorhandenen Tokens.
- Gleichzeitige Änderungen gegen echte PowerDNS-Server 4.9, 5.0 und 5.1.
