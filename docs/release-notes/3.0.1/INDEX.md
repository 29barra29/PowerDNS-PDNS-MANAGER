# Release-Notes 3.0.1 – Übersicht

Wartungs- und Sicherheits-Release für 3.0. Die konsolidierte, für Betreiber geschriebene Fassung steht im
[Changelog auf der Doku-Seite](https://pdns-manager.gemtecgames.com/docs/changelog/v3.0.1/), ausführlich im
[README von 3.0.1](https://github.com/29barra29/PowerDNS-PDNS-MANAGER/blob/v3.0.1/README.md#v301); die API-Änderungen in
[docs/PANEL-API.md](../../PANEL-API.md).

Kein Schema-Bruch (nur ein zusätzlicher Index auf `audit_logs`, beim ersten Start automatisch angelegt), keine neue
Pflicht-Einstellung, Rückweg auf 3.0.0 ohne Vorbereitung möglich. Anmeldungen, API-Tokens und Reset-Links bleiben
gültig.

## Arbeitspakete

| Paket | Inhalt |
|---|---|
| WS301-A | Python-Sicherheitsupdates (dnspython, Authlib, joserfc, certifi, pyasn1); python-jose durch joserfc ersetzt, Tokens aus 3.0.0 bleiben gültig (Fixture `backend/tests/fixtures/jwt_python_jose_300.json`) |
| WS301-B | Frontend-Abhängigkeiten innerhalb der Major-Versionen (react-router, Vite, ESLint, Tailwind, i18next, lucide); `npm audit` 0 |
| WS301-C | Captcha-Fehler nach Ursache (503 mit `detail.code`), DNS-Selbsttest im Systemstatus und als Metrik, INSTALL.md-Troubleshooting zur Namensauflösung im Container |
| WS301-D | SOA-Hostmaster-Reparatur für Zonen aus 2.2.0 bis 2.4.1 (Zonenansicht, Wartungskarte, API); NSEC3-Umstellung nach RFC 9276 |
| WS301-E | Index für den Zonenverlauf, Upgrade-Test ab 3.0.0, globaler Handler für ungültige Zeichen, LDAP-Pool beim Beenden, Dependabot, wöchentlicher CI-Lauf mit E2E und Sicherheitsprüfung |
| WS301-F | Fokusführung für die letzten älteren Dialoge (Benutzer, ACME, Vorlagen) |
| Nacharbeit | Ergebnisse aus Review und Abnahme: SOA-Prüfung auf dem Primary, TTL 0 bleibt, 25 Zonen je Sammelanfrage, serverseitige Kodierfehler als 500 mit Log, DNS-Hinweise je Ursache, übersetzte SOA-Fehler, Fokus nach Aktionen, E2E-Altstand im eigenen 2.4.1-Image |

## Abnahme

- Backend-Tests inkl. Datenbank (MariaDB 11), Frontend-Tests, Locale-Prüfung, Build, `pip-audit` und `npm audit`.
- E2E: Neuinstallation (API-Checks und Browser-Tests) sowie Upgrade 2.4.1 → 3.0.1 mit Downgrade und Re-Upgrade.
- Upgrade 3.0.0 → 3.0.1 mit dem 3.0.0-Image, echten PowerDNS-Servern und bestehenden Sitzungen, Tokens und
  verschlüsselten Geheimnissen; Rückweg auf 3.0.0.
