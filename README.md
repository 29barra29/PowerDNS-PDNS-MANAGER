# PDNS Manager

**Deutsch** | [English](README.en.md)

Ein Web-Panel für **PowerDNS Authoritative Server** zum Self-Hosten. Entstanden aus dem Wunsch, PowerDNS-Admin durch etwas Aufgeräumteres mit aktuellem Stack zu ersetzen.

![License](https://img.shields.io/badge/license-MIT-blue.svg)
![Docker](https://img.shields.io/badge/docker-ready-brightgreen.svg)
![PowerDNS](https://img.shields.io/badge/PowerDNS-4.9%20%7C%205.0%20%7C%205.1-orange.svg)
![Version](https://img.shields.io/badge/version-v3.0.2-blue.svg)

---

## Demo

[![Übersicht: drei PowerDNS-Server mit Status, Version und Zahl der Zonen](docs/screenshots/dashboard.de.webp)](docs/screenshots/dashboard.de.webp)

*Übersicht mit drei PowerDNS-Servern. Ein Klick öffnet die Bilder in voller Größe.*

| Records einer Zone | Verlauf mit Vorher/Nachher |
|---|---|
| [![Records der Zone example.com nach Typ sortiert: CNAME, MX, TXT und SRV mit Wert, TTL und Knöpfen zum Bearbeiten](docs/screenshots/records.de.webp)](docs/screenshots/records.de.webp) | [![Tab „Verlauf“: geänderter A-Record mit altem und neuem Wert, Ergebnis je Server und Knopf zum Zurücksetzen](docs/screenshots/history.de.webp)](docs/screenshots/history.de.webp) |
| **DNSSEC** | **Propagations-Check** |
| [![DNSSEC-Bereich einer Zone: Algorithmus, Schlüssel, Rollover und DS-Assistent für den Registrar](docs/screenshots/dnssec.de.webp)](docs/screenshots/dnssec.de.webp) | [![Propagations-Check: Serial und Status auf den Panel-Servern, den autoritativen Nameservern und öffentlichen Resolvern](docs/screenshots/propagation.de.webp)](docs/screenshots/propagation.de.webp) |

Ein Video-Walkthrough (Installation, ersten Server anbinden, Zone + DNSSEC anlegen) folgt auf YouTube. Sobald es online ist, steht der Link hier. Wer zwischendurch Fragen hat: einfach ein Issue aufmachen.

## Dokumentation

Ausführliche Doku, Screenshots, Setup-Guides, Changelog & FAQ:
**[pdns-manager.gemtecgames.com](https://pdns-manager.gemtecgames.com)**

Dieses README gibt den Schnellüberblick (Installation, Stack, Troubleshooting, Changelog). Installation und Betrieb im Detail – Umgebungsvariablen, Reverse-Proxy, Schlüssel für die verschlüsselten Geheimnisse, Backup und das Upgrade auf 3.0 – stehen in [INSTALL.md](INSTALL.md), die API für Skripte in [docs/PANEL-API.md](docs/PANEL-API.md). Anleitungen zu einzelnen Funktionen werden auf der Doku-Seite gepflegt.

---

## Was es kann

**DNS**
- **Mehrere PowerDNS-Server parallel verwalten** (4.9, 5.0 und 5.1, auch gemischt) – mit Verbindungstest, Suche über alle Server (parallel, mit Hinweis bei nicht erreichbaren Servern) und „Speichern: Ja/Nein“ je Server. Änderungen gehen zuerst an den Server aus der Ansicht und danach an alle weiteren schreibbaren Server, die die Zone führen; die Antwort nennt das Ergebnis je Server.
- **Zonen + Records** – A, AAAA, CNAME, MX, TXT, NS, SRV, CAA, PTR, TLSA, SSHFP und LUA per Formular; ALIAS, DNAME, SVCB/HTTPS, LOC, NAPTR, SPF, OPENPGPKEY und die DNSSEC-Typen als RDATA-Text mit Hilfetexten. TTL 60 Sekunden bis 7 Tage, Filter in der Record-Tabelle, Records deaktivieren. Umlaute in Record-Werten sind lesbar, für Namen schlägt das Panel Punycode vor.
- **Bulk-Editor** – Mehrfachauswahl (löschen, TTL setzen, (de)aktivieren) und Text-Editor im BIND-Format mit drei Modi; vor jedem Speichern eine Vorschau je RRset, Schutz vor zwischenzeitlichen Änderungen.
- **Record-Historie & Rollback** – Tab „Verlauf“ je Zone mit Vorher/Nachher je RRset; Änderungen lassen sich mit Vorschau zurücksetzen.
- **Zonen-Import, Export und NOTIFY** – BIND-Zonendateien importieren (mit Vorschau) und exportieren, NOTIFY an die Secondaries per Knopf.
- **DNSSEC** – Aktivieren mit Optionen (CSK oder KSK + ZSK, ECDSA, Ed25519/Ed448, RSA, NSEC oder NSEC3), Schlüsselverwaltung mit Schutzregeln, Rollover-Assistent mit DNSKEY- und Elternzonen-Prüfung, DS-Assistent für den Registrar; bei Master-Zonen Serial-Erhöhung und NOTIFY.
- **Reverse-DNS automatisch** – PTR-Pflege bei A/AAAA-Änderungen in Reverse-Zonen, die das Panel verwaltet; fremde PTRs werden nie überschrieben.
- **LUA- & Geo-Records** – dynamische Records (Failover, gewichtete Verteilung, Antwort nach Land/Kontinent/nächstem Server) mit Vorlagen, Live-Prüfung und Statusanzeige der PowerDNS-Server; wer sie schreiben darf, legt ein Admin fest.
- **Propagations-Check** – vergleicht Serial und Inhalte zwischen den Panel-Servern und – nach Freischaltung – mit den autoritativen Nameservern und öffentlichen Resolvern.
- **Zonen-Vorlagen** – NS, SOA und Standard-Records, beim Anlegen einer Zone auswählbar.

**Benutzer und Sicherheit**
- **Benutzer, Rollen und Zonenrechte** – Admin und Benutzer, je Zone „Nur lesen“ oder „Voll“; Passwort-Reset (Zufallspasswort oder Link), 2FA/Passkeys zurücksetzen, „Alle Zugänge widerrufen“, erzwungener Passwortwechsel.
- **Single Sign-On** – OpenID Connect (z. B. Keycloak, Authentik, Microsoft Entra ID) und LDAP/Active Directory, Rollen optional aus Gruppen, automatische Kontoanlage nur mit Einschränkung; lokaler Notfallzugang für Admins.
- **2FA (TOTP) und Passkeys / WebAuthn** – passwortlose Anmeldung per Fingerabdruck, Gesicht oder Sicherheitsschlüssel; der private Schlüssel verlässt das Gerät nie. Für Produktion per `WEBAUTHN_RP_ID` an die Domain bindbar.
- **Verschlüsselte Geheimnisse** – PowerDNS-API-Keys, Webhook-Secrets und -URLs, 2FA-Geheimnisse, SMTP-Passwort, Captcha- und SSO-Secrets liegen verschlüsselt in der Datenbank; Statuskarte unter Einstellungen → Sicherheit.
- **Audit-Log** – jede relevante Änderung mit Zeitpunkt, Benutzer, Client-IP und Details; Filter, Detailansicht, CSV-Export und einstellbare Aufbewahrung.
- **Captcha** – optional auf Login, Registrierung und Passwort-Reset (Cloudflare Turnstile, hCaptcha, Google reCAPTCHA v2), Prüfung serverseitig.

**Integrationen**
- **API-Tokens für Skripte** – mit den Rechten des Benutzers, zusätzlich einschränkbar auf Zonen, Leserecht und eine Laufzeit; Admin-Funktionen nur mit ausdrücklicher Freigabe.
- **Webhooks** – Ereignisse zu Records, Zonen, DNSSEC und DynDNS mit HMAC-Signatur, Zustellung aus einer Warteschlange mit Wiederholungen, Zustellprotokoll und „Test senden“.
- **DynDNS** – Router (z. B. FRITZ!Box, ddclient, inadyn) aktualisieren freigegebene Hostnamen über `/nic/update` (dyndns2-kompatibel) mit eigenen, auf Hostnamen beschränkten Tokens.
- **ACME / Auto-TLS** – Tokens nur für `_acme-challenge`-TXT-Records in freigegebenen Zonen; fertiges certbot-Hook-Skript (`scripts/certbot-dns-dnsmanager.sh`).
- **Monitoring** – Prometheus-Endpunkt `/metrics` (mit Scrape-Token) und `/health` für Uptime-Checks.

**Oberfläche**
- **SMTP und Welcome-Mail** – Passwort-Reset und Benachrichtigungen; Welcome-Mail mit Platzhaltern (`{username}`, `{login_url}`, …), Live-Vorschau und Test-Senden.
- **Branding** – App-Name, Tagline und Logo; das Logo bleibt bei Updates im Volume `backend_uploads` erhalten.
- **Mehrsprachig** – Oberfläche, Meldungen des Servers und E-Mails auf Deutsch, Englisch, Serbisch, Kroatisch, Bosnisch und Ungarisch; Datumsangaben im Format der gewählten Sprache. Die Sprache wird im Profil gespeichert. Installation und Update sprechen Deutsch und Englisch.
- **Mobile-tauglich** – einklappbare Sidebar, Tabellen scrollen horizontal.

**Panel-API & Skripte:** Die Weboberfläche nutzt dieselbe REST-API unter `/api/v1`. Skripte authentifizieren sich mit einem **Panel-API-Token** im Header `Authorization: Bearer …` (Einstellungen → API & Sicherheit → „API-Tokens (Panel)“). Einstellungen sowie die Verwaltung von Tokens und Webhooks gehen nur mit einer Browser-Anmeldung. Endpunkte, Rechte, Fehlerformate, Webhooks, DynDNS und Metriken: [`docs/PANEL-API.md`](docs/PANEL-API.md). Optional: interaktive API unter `/docs`, wenn `DOCS_ENABLED=true` gesetzt ist.

## Was es bewusst nicht macht

- Kein DHCP, kein Recursor, kein Slave-DNS-Setup-Tool – das hier verwaltet **Authoritative Zones**.
- Keine Multi-Tenant-Mandantentrennung (keine getrennten „Kunden"). Wer das braucht, ist mit PowerDNS-Admin oder einer kommerziellen Lösung besser bedient.
- Kein eingebauter Reverse-Proxy / kein TLS – das macht Caddy / nginx / Traefik / Cloudflare Tunnel davor.
- Keine Pflege des PowerDNS-geoip-Backends (YAML-Zonen sind nicht über die HTTP-API erreichbar) – Geo-Antworten gibt es über LUA-Records.
- Kein automatischer Abgleich zwischen PowerDNS-Servern mit getrennten Datenbanken; Abweichungen zeigt der Propagations-Check.

---

## Installation

### Voraussetzungen

- Docker mit dem Compose-Plugin (`docker compose`), dazu `git`, `openssl` und `curl` oder `wget`.
- PowerDNS Authoritative **4.9, 5.0 oder 5.1** mit aktivierter HTTP-API. Empfohlen ist 5.1 ab 5.1.8. 4.9 bekommt nur noch kritische Korrekturen, der Support endet mit dem Erscheinen von PowerDNS 5.2 ([Termine](https://doc.powerdns.com/authoritative/appendices/EOL.html)).
- Port `5380` frei. Port und Adresse stehen als `HOST_PORT` und `BIND_ADDR` in der `.env` (die `compose.yaml` selbst nicht editieren, sonst scheitert `update.sh` am `git checkout`).

Mitgeliefert wird MariaDB 11; eine eigene Datenbank muss MariaDB ab 10.6 oder MySQL ab 8.0 sein. Details: [INSTALL.md](INSTALL.md#voraussetzungen).

### Variante A – One-Liner

Holt das neueste Release, fragt ein paar Sachen ab (auf Deutsch oder Englisch), erzeugt eine fertige `.env`, startet die Container und zeigt am Ende, wie du das Panel erreichst:

```bash
curl -sSLO https://raw.githubusercontent.com/29barra29/PowerDNS-PDNS-MANAGER/main/install.sh && bash install.sh
```

### Variante B – Klonen und Setup-Wizard

Selber Effekt, nur ohne den Download-Wrapper:

```bash
git clone https://github.com/29barra29/PowerDNS-PDNS-MANAGER.git
cd PowerDNS-PDNS-MANAGER
./setup.sh
docker compose up -d
./setup.sh --print-access      # zeigt, wie du das Panel erreichst
```

### Variante C – Manuell

Wer keinen Wizard mag und alle Variablen selbst setzen will:

```bash
git clone https://github.com/29barra29/PowerDNS-PDNS-MANAGER.git
cd PowerDNS-PDNS-MANAGER
cp .env.example .env
# PFLICHT: DB_ROOT_PASSWORD und DB_PASSWORD ausfüllen (z. B. openssl rand -base64 32),
# sonst bricht compose absichtlich mit einer Fehlermeldung ab.
# EMPFOHLEN: JWT_SECRET_KEY (openssl rand -hex 64) und SECRET_ENCRYPTION_KEY
# (openssl rand -base64 32 | tr '+/' '-_') setzen. Fehlen sie, erzeugt das Backend die
# Schlüssel einmalig im Volume backend_data.
# ERSTER ADMIN IM BROWSER: ENABLE_REGISTRATION=true
nano .env
chmod 600 .env
docker compose up -d
```

Alle Variablen erklärt [INSTALL.md](INSTALL.md#umgebungsvariablen).

### Panel erreichen

Neue Installationen sind nur auf dem Server selbst erreichbar (`BIND_ADDR=127.0.0.1`), nicht unter der IP des Servers. So kommst du heran:

- **Von deinem Rechner per SSH-Tunnel:** Fenster offen lassen und dort http://localhost:5380 öffnen.
  ```bash
  ssh -L 5380:127.0.0.1:5380 <user>@<server>
  ```
- **LAN oder VPN:** in der `.env` `BIND_ADDR` auf die Adresse des Servers in diesem Netz setzen, danach `docker compose up -d`.
- **Reverse-Proxy mit HTTPS** (für den Dauerbetrieb empfohlen): Ziel ist `http://127.0.0.1:5380`, bei einem Proxy im Docker-Container `http://dns-manager-api:8000` über ein gemeinsames Docker-Netz. Beispiele für Caddy, nginx, Traefik und Cloudflare Tunnel: [INSTALL.md](INSTALL.md#https-mit-reverse-proxy).

`./setup.sh --print-access` zeigt jederzeit, was bei dir gilt; alle Möglichkeiten im Detail: [INSTALL.md → Panel erreichen](INSTALL.md#panel-erreichen).

### Erster Login

1. Panel im Browser öffnen (siehe oben).
2. Ist `ENABLE_REGISTRATION=true` in der `.env` gesetzt (Vorschlag von `setup.sh`), erscheint der Einrichtungsassistent. Der erste angelegte Benutzer ist automatisch Admin, danach schaltet sich die Registrierung selbst ab.
3. Hat das Setup ein festes Admin-Passwort vergeben, ist der Benutzername `admin`. Wurde gar kein Passwort gesetzt, erzeugt das Backend beim ersten Start eines und legt es im Container unter `/app/.initial-admin-password` ab:
   ```bash
   docker compose exec backend cat /app/.initial-admin-password
   ```

### PowerDNS-Server eintragen

Geht direkt im Panel: **Einstellungen → DNS-Server → Server hinzufügen**, dort Name, URL (z. B. `http://192.0.2.53:8081`) und API-Key eintragen, **Verbindung testen** drücken, speichern. Mehrere Server gleichzeitig sind kein Problem.

Damit das funktioniert, muss PowerDNS die HTTP-API anbieten. Minimal-Konfiguration in `/etc/powerdns/pdns.conf`:

```ini
api=yes
api-key=dein-sicherer-api-key
webserver=yes
webserver-address=0.0.0.0
webserver-port=8081
webserver-allow-from=127.0.0.1,192.0.2.0/24   # Adresse(n), von denen das Panel zugreift
```

Dann `sudo systemctl restart pdns`. Drei Dinge, die oft Zeit kosten (Details in [INSTALL.md → PowerDNS anbinden](INSTALL.md#powerdns-anbinden)):

- **PowerDNS auf demselben Server:** Im Panel nicht `localhost` eintragen, sondern die Adresse des Servers, und das Docker-Netz in `webserver-allow-from` aufnehmen (meist `172.16.0.0/12`).
- **LUA- und Geo-Records:** `enable-lua-records=yes`, ab PowerDNS 5.1 zusätzlich `enable-lua-record-updates=yes`, auch auf den Secondaries. Die zweite Zeile **nur ab 5.1** eintragen, ältere Versionen starten damit nicht. Danach PowerDNS neu starten.
- **Vor dem Upgrade auf PowerDNS 5.1:** mit `sudo pdnsutil check-all-zones` nach Records suchen, die PowerDNS nicht lesen kann ([Checkliste](INSTALL.md#vor-dem-upgrade-auf-powerdns-51)).

---

## Updates

> **Von 2.x auf 3.0:** Vor dem Update den Abschnitt „Vor dem Update lesen“ im [Changelog](#v300--major) und
> [INSTALL.md → Upgrade von 2.x auf 3.0](INSTALL.md#upgrade-von-2x-auf-30) lesen. 3.0 verschlüsselt die gespeicherten
> Geheimnisse; den Schlüssel getrennt vom Datenbank-Backup sichern. Den Datenbank-Dump vorher
> [von Hand anlegen](INSTALL.md#vor-dem-update): Das alte Update-Skript kann das nicht.

Solange das Projekt mit `git clone` installiert wurde (also bei `install.sh` oder Variante B), genügt:

```bash
cd /pfad/zu/PowerDNS-PDNS-MANAGER
./update.sh
```

`update.sh` macht der Reihe nach:

1. `git fetch` mit Tags und Wechsel auf das neueste `v*`-Tag (oder `git pull`, falls `main` ausgecheckt ist). Bei einem Major-Sprung erscheint eine Warnbox mit Bestätigung.
2. Angebot eines DB-Dumps (`backup_<version>_<zeitstempel>.sql`, Rechte 0600). Scheitert er, macht das Skript nur nach Rückfrage weiter.
3. `docker compose build backend` (ohne Cache bei Versionswechsel), Rechte der Volumes korrigieren, `up -d`, bis zu 120 Sekunden auf das Backend warten – bei einem Startabbruch zeigt es die letzten Log-Zeilen.
4. Liegt der Schlüssel für die Geheimnisse nur im Docker-Volume, legt es eine Kopie in `~/.pdnsmgr-keys` (bzw. `PDNSMGR_KEY_BACKUP_DIR`) ab.

Datenbank, `.env` und Logo bleiben unangetastet. Schalter: `--rebuild`, `--no-backup`, `--skip-fetch`, `--no-key-backup`, `--backup-key-only` (nur Schlüssel sichern), `--lang de|en`, `--help`. Ohne `--lang` gilt `DEFAULT_LANGUAGE` aus der `.env`, sonst Deutsch.

Manuell auf eine bestimmte Version wechseln (vorher einen Dump anlegen, siehe [INSTALL.md](INSTALL.md#backup--restore)):

```bash
cd PowerDNS-PDNS-MANAGER
git fetch origin --tags --force --prune
git checkout v3.0.2              # oder: git checkout main && git pull
docker compose build --no-cache backend
docker compose up -d
```

---

## Sicherheit

Was automatisch passiert:

- Neue Installationen öffnen den Port nur auf `127.0.0.1`. Bestehende bleiben, wie sie sind.
- `setup.sh`/`install.sh` erzeugen DB-Passwörter, `JWT_SECRET_KEY` und `SECRET_ENCRYPTION_KEY`; die `.env` bekommt `chmod 600`. Fehlen die Schlüssel (etwa bei Variante C), erzeugt das Backend sie einmalig im Volume `backend_data`.
- Gespeicherte Geheimnisse liegen verschlüsselt in der Datenbank (Fernet, `enc:v1:`); Passwörter als bcrypt-Hash (`pwdlib`), API-, ACME- und DynDNS-Tokens nur als SHA-256-Hash.
- Login-Fehlversuche werden je IP und je Benutzername gezählt (5 Fehlversuche für einen Namen in 15 Minuten sperren ihn); 2FA-Codes und Passkey-Challenges sind nur einmal gültig.
- Zustandsändernde Browser-Anfragen müssen von der eigenen Seite kommen (CSRF-Schutz); eine Content-Security-Policy ist standardmäßig aktiv, die Schrift wird lokal ausgeliefert.
- Webhook-Ziele in privaten Netzen sind gesperrt (SSRF-Schutz), es wird an die geprüfte IP gesendet.
- `/docs` ist aus (`DOCS_ENABLED=false`), `/metrics` ohne Scrape-Token aus, `/health` zeigt Details nur aus dem Container selbst.
- Passwörter und Tokens in URL-Parametern werden im Access-Log maskiert.

Was du selbst noch machen solltest:

- Admin-Passwort nach dem ersten Login ändern.
- Den **Schlüssel für die Geheimnisse sichern** – getrennt vom Datenbank-Dump (siehe [INSTALL.md → Geheimnisse & Schlüssel](INSTALL.md#geheimnisse--schlüssel)).
- Reverse-Proxy mit TLS davorschalten. Sobald HTTPS läuft, in der `.env` `AUTH_COOKIE_SECURE=true` und `TRUST_PROXY_HEADERS=true` setzen und einmal `docker compose up -d`. Ohne `TRUST_PROXY_HEADERS` teilen sich alle Nutzer eine Login-Sperre und DynDNS erkennt die Router-IP nicht.
- **Bestehende Installationen:** Fehlt `BIND_ADDR` in der `.env`, ist Port `5380` auf allen Adressen offen, und eine Host-Firewall greift bei Docker-Ports nicht. `BIND_ADDR=127.0.0.1` setzen, wenn der Reverse-Proxy auf demselben Server läuft ([andere Fälle](INSTALL.md#bestehende-installationen)).
- Die Selbstregistrierung (**Einstellungen → Profil → Registrierung erlauben**, Standard aus) nur einschalten, wenn du sie brauchst. `ENABLE_REGISTRATION` in der `.env` betrifft nur den ersten Admin.
- API-Tokens auf Zonen, Leserecht und eine Laufzeit beschränken; `/metrics` im Proxy nur für Prometheus freigeben.
- Optional Fail2Ban auf die Reverse-Proxy-Logs.

Beispiele für nginx und Caddy (inklusive `/metrics` und DynDNS), Traefik und Cloudflare Tunnel stehen in [INSTALL.md](INSTALL.md#https-mit-reverse-proxy). Sicherheitslücken bitte nicht öffentlich melden, sondern wie in [SECURITY.md](SECURITY.md) beschrieben.

---

## Stack

| Komponente | Was läuft hier |
|---|---|
| Frontend | React 19 + Vite 8 (Rolldown) + Tailwind CSS 4 + i18next 26; Schrift Inter lokal (`@fontsource-variable/inter`) |
| Backend | Python 3.12 + FastAPI 0.141 + SQLAlchemy 2 (async) + Pydantic 2.13 |
| Datenbank | MariaDB 11 (Async-Treiber `aiomysql`); extern ab MariaDB 10.6 / MySQL 8.0 |
| Auth | JWT in HttpOnly-Cookie, Hashing über `pwdlib` + bcrypt, TOTP (`pyotp`), Passkeys (`webauthn`), SSO: OIDC (`authlib`, `joserfc`) und LDAP (`ldap3`) |
| Geheimnisse | Fernet-Verschlüsselung über `cryptography` |
| DNS | PowerDNS Authoritative 4.9, 5.0 und 5.1 (über die HTTP-API), DNS-Abfragen und -Parser über `dnspython` |
| Monitoring | `prometheus_client` |
| Container | Docker Compose, Multi-Stage Build, Backend läuft als Non-Root |

### Abhängigkeiten & Lizenzen

Der PDNS Manager steht unter der MIT-Lizenz. Die vollständige, gepinnte Liste der Python-Pakete steht in `backend/requirements.lock`, die der Frontend-Pakete in `frontend/package-lock.json`. Mit 3.0 neu dazugekommen (Stand 3.0.2):

| Paket | Version | Lizenz | Zweck |
|---|---|---|---|
| Authlib | 1.9.12 | BSD-3-Clause | OIDC-Anmeldung |
| joserfc | 1.8.0 | BSD-3-Clause | Prüfung der ID-Tokens (OIDC), Signatur der Panel-Tokens |
| ldap3 | 2.9.1 | LGPL-3.0 | LDAP/Active Directory |
| prometheus_client | 0.26.0 | Apache-2.0 AND BSD-2-Clause | Prometheus-Metriken |
| cryptography | 50.0.1 | Apache-2.0 OR BSD-3-Clause | Verschlüsselung der Geheimnisse |
| @fontsource-variable/inter | 5.3.0 | OFL-1.1 | lokal ausgelieferte Schrift (statt Google Fonts) |

**Hinweis zu ldap3 (LGPL-3.0):** `ldap3` wird unverändert als eigenständige Bibliothek genutzt und als Python-Paket in das Docker-Image installiert. Der Quellcode der Bibliothek ist öffentlich verfügbar (PyPI und Projekt-Repository); wer sie durch eine andere, schnittstellenkompatible Version ersetzen möchte, kann `backend/requirements.lock` anpassen und das Image neu bauen. Die LGPL gilt nur für `ldap3` selbst, nicht für den PDNS Manager.

---

## Projektstruktur (grob)

```
PowerDNS-PDNS-MANAGER/
├── VERSION                # einzige Stelle, an der die App-Version steht
├── compose.yaml           # Stack-Definition (nicht editieren – eigene Anpassungen in compose.override.yaml)
├── .env.example           # Vorlage – wird zu .env (nicht im Git)
├── install.sh / setup.sh / update.sh   # Deutsch und Englisch
├── docs/                  # PANEL-API (Deutsch und Englisch), Release-Notes, Screenshots
├── scripts/               # certbot-Hook, README-Versions-Sync, Locale-Werkzeuge, E2E- und UI-Tests (scripts/e2e)
├── backend/               # FastAPI-App, Tests, Dockerfile
└── frontend/              # React-App (wird im Backend-Image als Static ausgeliefert)
```

---

## Troubleshooting

Ausführlicher in [INSTALL.md → Troubleshooting](INSTALL.md#troubleshooting).

### Browser meldet „connection refused“ unter `http://<Server-IP>:5380`

Neue Installationen sind nur auf dem Server selbst erreichbar. `./setup.sh --print-access` zeigt den Weg, z. B. über einen SSH-Tunnel (siehe [Panel erreichen](#panel-erreichen)).

### Compose meldet „DB_PASSWORD fehlt in der .env / is missing in .env – ./setup.sh“

Ohne gesetzte Passwörter wird die DB nicht initialisiert. Lösung:

```bash
./setup.sh                          # legt eine vollständige .env an
# oder manuell: cp .env.example .env und Passwörter eintragen
docker compose up -d
```

### Backend startet nicht: „Start abgebrochen – …“ / „Start aborted – …“

Das Backend bricht den Start ab, wenn der Schlüssel für die Geheimnisse fehlt oder nicht passt (`KEY_MISSING`, `KEY_MISMATCH` …) oder das Datenbankschema nicht migriert werden konnte. Die Log-Zeilen (`docker compose logs backend`) nennen die Ursache und die Auswege; Tabelle der Codes in [INSTALL.md](INSTALL.md#start-abgebrochen).

### Roter Hinweis: gespeicherte Geheimnisse können nicht entschlüsselt werden

Einstellungen → Sicherheit listet die betroffenen Werte mit Sprung zum Neu-Eintragen. PowerDNS-Server mit nicht lesbarem API-Key sind „nicht geladen“ – nach dem Neu-Eintragen die Zonen abgleichen.

### LUA-Records lassen sich nicht ändern (PowerDNS 5.1)

In der `pdns.conf` fehlt `enable-lua-record-updates=yes` (nur ab PowerDNS 5.1 eintragen), oder PowerDNS wurde danach nicht neu gestartet. Siehe [INSTALL.md → LUA-Records](INSTALL.md#lua-records).

### Webhook kommt nicht an

Einstellungen → API & Sicherheit → Webhooks → **Zustellprotokoll** zeigt je Versuch Status, HTTP-Code und Fehlercode.

### Backend meldet im Log, dass JWT_SECRET_KEY nicht gesetzt ist

Schlüssel nachreichen, dann neu starten:

```bash
echo "JWT_SECRET_KEY=$(openssl rand -hex 64)" >> .env
docker compose up -d
```

Achtung: Wer den Wert später noch einmal ändert, loggt damit alle bestehenden Sessions aus.

### Container starten nicht / hängen

```bash
docker compose logs -f
docker compose down
docker compose up -d
```

MariaDB braucht beim allerersten Start ein paar Sekunden, bis sie healthy ist. Das Backend wartet automatisch (über `depends_on: condition: service_healthy`).

### Admin-Passwort vergessen

Normalfall: Ein anderer Admin setzt es unter **Benutzer → Passwort & Sicherheit** zurück. Gibt es keinen anderen Admin, hilft die Konsole (`neues-passwort` durch dein neues Passwort ersetzen):

```bash
docker compose exec backend python -c "
from app.core.database import async_session
from app.models.models import User
from app.core.auth import hash_password
import asyncio

async def reset():
    async with async_session() as db:
        admin = await db.get(User, 1)   # User-ID 1 = erster Admin
        admin.hashed_password = hash_password('neues-passwort')
        await db.commit()
        print('Passwort zurueckgesetzt.')

asyncio.run(reset())
"
```

---

## Was ist neu (Changelog)

Hier die letzten Releases. Komplette Historie: [GitHub Releases](https://github.com/29barra29/PowerDNS-PDNS-MANAGER/releases).

<!-- i18n-skip-start -->

### v3.0.2

*Dezember 2026.* PowerDNS 5.1 wird vollständig unterstützt, zwei Fehler mit Datenverlust sind behoben, und Meldungen, E-Mails, Skripte und Anleitung gibt es jetzt in deiner Sprache. **Kein Schema-Bruch, keine neue Pflicht-Einstellung** – `./update.sh` reicht. Anmeldungen, API-Tokens und verschlüsselte Geheimnisse bleiben gültig, [zurück auf 3.0.1](INSTALL.md#zurück-auf-301) geht ohne Vorbereitung.

**Vor dem Update**

- **Von 3.0.x aus ist nichts zu tun.** Die `.env` wird nicht geändert, das Panel bleibt unter derselben Adresse erreichbar. Der Datenbank-Container wird einmal neu angelegt; das dauert wenige Sekunden, die Daten bleiben. Beim ersten Update läuft noch das bisherige `update.sh`, also auf Deutsch und ohne die neuen Fragen. Scheitert dabei der Dump, macht es ohne ihn weiter: Vor „Baue backend neu“ muss „Backup ok“ stehen ([INSTALL.md → Updates](INSTALL.md#updates)).
- **Von 2.4.1 oder älter:** Das alte `update.sh` kann keinen Dump anlegen (`mysqldump` fehlt im Image `mariadb:11`) und macht trotzdem weiter. Den Dump deshalb **vorher von Hand** anlegen, im Projektordner und bei laufender Datenbank:
  ```bash
  ( umask 077; docker exec dns-manager-db sh -c 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" mariadb-dump --single-transaction -u root dns_manager' > backup_2.x.sql )
  tail -n 1 backup_2.x.sql     # muss "-- Dump completed on …" zeigen
  ```
  Alles Weitere: [INSTALL.md → Upgrade von 2.x auf 3.0](INSTALL.md#upgrade-von-2x-auf-30).
- **Eigene Skripte, die Zonen anlegen oder importieren:** `POST /api/v1/zones` und `POST /api/v1/zones/import` antworten jetzt mit einem Fehlerstatus, wenn es auf keinem Server geklappt hat (vorher 200). Details unter „API“.
- **Nur wer den Namen `mariadb` per Override auf eine andere Datenbank zeigen lässt:** Das Backend verbindet sich jetzt mit `dns-manager-db`. Dafür die vollständige `DATABASE_URL` setzen ([INSTALL.md → Eigene Datenbank](INSTALL.md#eigene-datenbank)).

**Nach dem Update prüfen**

- **PowerDNS 4.9 zusammen mit 3.0.0 oder 3.0.1:** Wer deaktivierte Records hat, sollte sie kontrollieren (siehe „Datenverlust“ unten).
- **LUA-Records auf PowerDNS 5.1:** **Einstellungen → DNS-Optionen → LUA-Records** zeigt je Server, ob Änderungen erlaubt sind. Falls nicht: `enable-lua-record-updates=yes` in die `pdns.conf`, auch auf den Secondaries, und PowerDNS neu starten. **Nur ab 5.1 eintragen**, ältere Versionen starten mit dieser Zeile nicht.
- **Erreichbarkeit:** Fehlt `BIND_ADDR` in der `.env`, ist Port 5380 weiter auf allen Adressen offen. Empfohlen ist, das einzuschränken ([INSTALL.md → Bestehende Installationen](INSTALL.md#bestehende-installationen)).
- **Öffentliche Basis-URL:** Wurde der erste Admin über `http://localhost:5380` angelegt, steht diese Adresse als Basis-URL im Panel, und Links in E-Mails zeigen dorthin. Das Log warnt jetzt beim Start; richtig eintragen unter **Einstellungen → Profil → Öffentliche Basis-URL**.
- Eine bereits gespeicherte Willkommens-Mail bleibt, wie sie ist. Für den überarbeiteten Standardtext Betreff und Text leeren und bei eingeschalteter Willkommens-Mail speichern.

**Datenverlust behoben**

- **Gleichzeitige Änderungen:** Haben zwei Personen, Skripte oder Tokens zur selben Zeit Werte mit demselben Namen und Typ geändert, konnte einer der Werte verloren gehen, obwohl das Panel beide Änderungen bestätigt hat. Das betraf alle PowerDNS-Versionen und auch Let's-Encrypt-Prüfungen für Domain und Wildcard zugleich. Änderungen an derselben Zone laufen jetzt je Server nacheinander, auch beim Zurücksetzen aus dem Verlauf, bei der PTR-Pflege und bei DynDNS.
- **Deaktivierte Werte bei PowerDNS 4.9:** In 3.0.0 und 3.0.1 gingen **deaktivierte Werte** eines Records verloren, wenn man über das Panel oder die API einen anderen Wert mit demselben Namen und Typ angelegt, geändert oder gelöscht hat – aber nur bei PowerDNS 4.9 (ältere Versionen sind nicht geprüft). Grund: 4.9 lässt deaktivierte Werte in der gefilterten Abfrage weg, die das Panel seit 3.0.0 nutzt. Ab 3.0.2 bleiben sie erhalten. PowerDNS 5.0 und 5.1 waren nicht betroffen.
- Diesen zweiten Verlust hat das Panel nicht bemerkt, er steht deshalb nicht als Löschung im Verlauf. Wurde der Wert im Panel angelegt oder deaktiviert, findest du im Tab **Verlauf** der Zone den Eintrag dazu und kannst ihn danach neu eintragen. War er schon beim Anlegen deaktiviert, steht er dort nur unter „Rohdaten (JSON)“. Zurücksetzen bringt ihn nicht zurück, und bei Einträgen aus 3.0.0 und 3.0.1 kann die Vorschau auf PowerDNS 4.9 einen Konflikt melden, obwohl niemand etwas geändert hat.

**Neu**

- **PowerDNS 5.1:** Unterstützt und getestet sind jetzt 4.9, 5.0 und 5.1, auch gemischt. Empfohlen ist 5.1 ab 5.1.8. PowerDNS 4.9 bekommt nur noch kritische Korrekturen, der Support endet mit dem Erscheinen von 5.2. Vor dem Umstieg: [Checkliste für das Upgrade auf 5.1](INSTALL.md#vor-dem-upgrade-auf-powerdns-51).
- **LUA-Sperre von PowerDNS 5.1 wird angezeigt:** Record-Dialog, Tabelle, Bulk- und Import-Vorschau nennen Server, die keine Änderungen an LUA-Records annehmen, und was in die `pdns.conf` gehört.
- **Umlaute in Record-Werten:** PowerDNS 5.1 lehnt rohe Umlaute ab. Das Panel schreibt sie in der verlangten Form (`ü` als `\195\188`, die DNS-Antwort bleibt gleich) und zeigt sie in Tabelle, Formular, Suche und Verlauf lesbar an. Für Umlaute in Namen und Zielen schlägt es die Punycode-Schreibweise vor.
- **Meldungen in deiner Sprache:** Auch die Meldungen des Servers erscheinen in der Sprache der Oberfläche, in allen sechs Sprachen. Bisher kamen viele davon nur auf Deutsch.
- **E-Mails in sechs Sprachen:** Passwort-Reset-, Test-, Willkommens- und Sicherheits-Mails kommen in der Sprache aus dem Profil, ohne Angabe in `DEFAULT_LANGUAGE`. Bisher gab es nur Deutsch und Englisch.
- **Installation und Update auf Deutsch und Englisch:** `install.sh`, `setup.sh` und `update.sh` fragen nach der Sprache bzw. nehmen sie aus der `.env` (`--lang de|en`). `./setup.sh --print-access` zeigt jederzeit, wie du das Panel erreichst. Bricht das Backend den Start ab, stehen Ursache und Auswege auf Deutsch und Englisch im Log.
- **Englische Anleitung:** [README.en.md](README.en.md), [INSTALL.en.md](INSTALL.en.md) und die API-Dokumentation auf Englisch, dazu neue Screenshots.

**Geändert bei neuen Installationen**

- Das Panel ist zuerst **nur auf dem Server selbst** erreichbar (`BIND_ADDR=127.0.0.1`) und nicht mehr ungefragt aus dem ganzen Netz. `setup.sh` fragt, wie du es erreichen willst: SSH-Tunnel, LAN- oder VPN-Adresse, Reverse-Proxy auf dem Server, im Container oder auf einem anderen Rechner. Bestehende Installationen ändern sich nicht.
- `setup.sh` lässt sich gefahrlos erneut ausführen: Passwörter, Schlüssel und eigene Zeilen in der `.env` bleiben. `install.sh` überschreibt und löscht keine Ordner mehr und meldet Erfolg erst, wenn das Backend antwortet.
- `update.sh` fragt nach, wenn der Datenbank-Dump scheitert (bisher ging es ohne Dump weiter), und wechselt bei einem Abbruch zurück auf das bisherige Release. Alle Antworten brauchen jetzt Enter.

**Behoben und verbessert**

- **Zonen-Import:** Scheitert der Import auf allen Servern, meldet das Panel den Fehler mit dem Grund je Server, statt „importiert“ anzuzeigen; der eingefügte Text bleibt stehen. Ein gescheiterter Import hinterlässt keine unlesbare Zone mehr auf dem PowerDNS-Server. Nameserver müssen nur noch angegeben werden, wenn die Datei keine enthält.
- **Lesbare Fehler von PowerDNS** statt JSON-Text, bei mehreren Ursachen mit allen wichtigen Gründen. Kann PowerDNS 5.1 eine Zone wegen eines einzelnen Records nicht ausgeben, nennt das Panel Server und Record ([Abhilfe](INSTALL.md#zone-lässt-sich-nicht-öffnen-record-nicht-lesbar)).
- **Nicht lesbarer Record:** Ab PowerDNS 5.1 lässt sich der genannte Record direkt in der Zonenansicht löschen, danach ist die Zone wieder lesbar.
- **Zone anlegen:** Scheitert es, bleiben die Eingaben im Dialog stehen, und der Grund steht je Server dabei.
- **Parallele Anfragen mit demselben Token** (API, ACME, DynDNS) endeten mit MariaDB ab 11.6.2 oft mit Fehler 500 bzw. `911`. Das passiert nicht mehr.
- **Große Zonen:** Bulk-Änderungen und der Inhaltsvergleich blockieren das Panel nicht mehr (1.000 Änderungen in einer Zone mit 20.000 Records: rund 2 statt 38 Sekunden).
- **Doppelt gespeicherte Werte** machten einen Record unveränderbar. Beim nächsten Speichern fasst das Panel sie zusammen.
- **DNSSEC:** Beim Deaktivieren eines nicht veröffentlichten Schlüssels hat das Panel ihn veröffentlicht. Das passiert nicht mehr. Nach jeder Änderung lädt die Zone neu.
- **Text-Editor:** HTTPS/SVCB mit Parametern, LOC und lange TLSA- und DNSKEY-Werte lassen sich speichern; die Import-Vorschau zeigt keine Schein-Unterschiede mehr.
- **TXT-Records:** Lange Werte werden nach Bytes statt nach Zeichen geteilt, der Dialog zeigt die Länge. Werte, die mit einem Anführungszeichen beginnen, lassen sich wieder speichern.
- **Vorlagen** folgen denselben Regeln wie der Record-Dialog (TXT ohne Anführungszeichen, `mail` wird zu `mail.<Zone>`, MX ohne Priorität bekommt 10). Einträge, die beim Anlegen einer Zone scheitern, werden mit Grund aufgelistet.
- **Mehrere Server:** Hat ein weiterer Server den bisherigen Wert nicht, erscheint eine Warnung; bisher wurde er still übersprungen.
- **NOTIFY** geht jetzt auch für Zonen vom Typ Native, und Domains mit Punycode-Endung (z. B. `.xn--p1ai`) werden angenommen.
- **Falscher API-Key eines PowerDNS-Servers:** Das Panel sprang dabei zur Anmeldung, als wäre die Sitzung abgelaufen. Jetzt nennt es den Server und die Ursache.
- **Verbindung testen:** Trennt PowerDNS die Verbindung, weil die Adresse des Panels in `webserver-allow-from` fehlt, steht das jetzt in der Meldung statt „Unbekannter Fehler“.
- **Interne Adressen:** Ist ein PowerDNS-Server nicht erreichbar, sehen nur noch Admins seine Adresse in der Fehlermeldung.
- **Oberfläche:** Alle Reiter der Einstellungen sind auch auf schmalen Bildschirmen erreichbar, abgeschnittene Felder in allen Sprachen sind behoben, Auswahlfelder und Datumsfelder passen zum dunklen Design, und der Tastaturfokus ist überall sichtbar.
- **Datenbank-Host:** Hing das Backend in einem gemeinsamen Proxy-Netz mit einem fremden Container namens `mariadb`, konnte es sich mit der falschen Datenbank verbinden.
- **E-Mails:** Absendernamen mit Umlauten funktionieren, und HTML-Vorlagen der Willkommens-Mail dürfen CSS mit geschweiften Klammern enthalten.
- Texte in allen sechs Sprachen überarbeitet, falsche Beispiele korrigiert (u. a. HTTPS/SVCB, SPF, CAA, SRV, LOC, NAPTR).
- **Anleitung:** falsche Befehle für Cloudflare Tunnel, Volume-Backup und Traefik korrigiert; neu sind ein Caddy-Beispiel, Reverse-Proxy im Container und PowerDNS auf demselben Server.

**Bekannte Grenzen**

- Namen mit maskiertem Punkt oder Leerzeichen in Record-Werten (z. B. `max\.muster.example.com.` als SOA-Hostmaster) würde PowerDNS 5.1 beim Speichern verändern. Das Panel lehnt solche Änderungen dort ab, statt den Namen zu beschädigen.
- Setzt jemand einen Record zurück, während ihn jemand anderes über einen **anderen** Server ändert, können die Server danach unterschiedliche Werte haben. Der Tab **Propagation** zeigt das.
- Mit PowerDNS 4.9 dauert das Speichern in sehr großen Zonen etwas länger (bei 20.000 Records rund 1 statt 0,3 Sekunden), weil nur die ganze Zone auch deaktivierte Werte zeigt.

**API**

- `POST /zones/import` liefert **4xx oder 502** mit `detail.code = zone_import_failed` und den Gründen je Server in `detail.results`, wenn kein Server die Zone importiert oder schon hatte. Teilerfolge bleiben 200. `nameservers` darf leer sein, wenn die Datei NS-Records enthält.
- `POST /zones` liefert ebenso **4xx oder 502** mit `detail.code = zone_create_failed`, wenn die Zone auf keinem Server angelegt wurde.
- Unbekannter Server beim Schreiben von Records: **404** (vorher 403). `DELETE` ohne `content` löscht auch einen Record, den PowerDNS nicht lesen kann.
- Lehnt ein PowerDNS-Server den API-Key ab, antwortet das Panel mit **502** statt 401. Ein 401 heißt damit immer: nicht am Panel angemeldet.
- Ist ein PowerDNS-Server nicht erreichbar, ist `detail` jetzt ein Objekt mit `message` und `code = pdns_unreachable` (vorher Text).
- Neuer optionaler Header `X-UI-Language` (`de`, `en`, `sr`, `hr`, `bs`, `hu`) für die Sprache der Meldungen. **Ohne ihn ändert sich für bestehende Skripte nichts.** Fehler bitte weiter über Statuscode und `code` auswerten, nicht über den Text.
- Neue Codes: `lua_updates_disabled` (409), `zone_record_unreadable`, `name_escape_unsupported`. Der LUA-Status je Server hat die Felder `version` und `record_updates`, die Import-Vorschau `lua_updates_blocked`.
- Inhalte mit Umlauten gibt die API so zurück, wie PowerDNS sie speichert (`\195\188`). Beim Schreiben, Ändern und Löschen gelten beide Schreibweisen als derselbe Wert.
- Details: [docs/PANEL-API.md](docs/PANEL-API.md).

**Betrieb und Projekt**

- Die wöchentlichen End-to-End-Tests laufen gegen PowerDNS 5.1, 5.0 und 4.9. Jeder Pull Request prüft zusätzlich die Installationsskripte in beiden Sprachen, die Übersetzung der Server-Meldungen und ob deutsche und englische Anleitung zusammenpassen.
- Formulare für Fehlerberichte und Anfragen auf GitHub sind zweisprachig.
- Die Abhängigkeiten sind unverändert gegenüber 3.0.1.

### v3.0.1

*Dezember 2026.* Wartungs- und Sicherheits-Release für 3.0. **Kein Schema-Bruch, keine neue Pflicht-Einstellung** – `./update.sh` reicht. Bestehende Anmeldungen, API-Tokens und Passwort-Reset-Links bleiben gültig; niemand muss sich neu anmelden. Beim ersten Start legt das Panel einen zusätzlichen Index im Audit-Log an (wenige Sekunden auch bei großen Tabellen). Zurück auf 3.0.0 geht ohne Vorbereitung.

**Nach dem Update prüfen**

- **Einstellungen → Monitoring → Systemstatus:** Die neue Zeile *Namensauflösung* muss grün sein. Ist sie rot, kann der Backend-Container die Hosts nicht auflösen, die das Panel braucht (Captcha, SMTP, OIDC, LDAP) – Abhilfe in [INSTALL.md → Troubleshooting](INSTALL.md#captchae-mailwebhooks-scheitern-nach-einem-neustart-dns-im-container).
- **Zonen, die mit 2.2.0 bis 2.4.1 angelegt wurden:** Bei mehreren Nameservern steht im SOA oft der zweite Nameserver als Hostmaster. **Einstellungen → DNS-Optionen → SOA-Hostmaster prüfen** listet die betroffenen Zonen, **Alle reparieren** korrigiert sie.
- **DNSSEC-Zonen mit NSEC3 und alten Parametern** (z. B. `1 0 1 ab`): Im DNSSEC-Bereich der Zone erscheint ein Hinweis mit dem Knopf **Auf empfohlene Werte umstellen**. Der DS-Eintrag beim Registrar bleibt gültig.
- Ist `JWT_SECRET_KEY` kürzer als 14 Zeichen, steht einmal eine Warnung im Log. Die Anmeldung funktioniert weiter; ein langer Zufallsschlüssel (`openssl rand -hex 64`) ist trotzdem empfohlen – danach müssen sich alle neu anmelden.

**Sicherheit**

- **Python-Abhängigkeiten:** dnspython 2.9.2 (CVE-2026-114605, CVE-2026-128089 – betrifft Propagations- und DNSSEC-Prüfung, die Antworten fremder Nameserver auswerten, und den Zonen-Import), Authlib 1.9.12 (u. a. Umgehung von JWS-Signaturen, HMAC mit leerem Schlüssel), joserfc 1.8.0 (CVE-2026-119284), certifi 2026.11.20 (kompromittierte emSign-Root entfernt), pyasn1 0.6.5 (vier CVEs mit quadratischer CPU-Last, über ldap3).
- **python-jose entfernt:** Das Paket wird nicht mehr gepflegt und hat eine offene Key-Confusion-Lücke; mit ihm entfallen `ecdsa` (Minerva, ohne Fix), `rsa` und `six`. Alle Panel-Tokens (Sitzung, 2FA, Passkey, Passwort-Reset, OIDC-Status) signiert jetzt joserfc. Tokens aus 3.0.0 bleiben gültig, Tokens aus 3.0.1 funktionieren auch nach einem Rückweg auf 3.0.0.
- **Frontend-Abhängigkeiten:** react-router 7.18.8, Vite 8.4.4 (kritische Lücke im Entwicklungsserver), ESLint 10.17 und die Entwickler-Werkzeuge (cross-spawn, minimatch, semver, zod).
- `pip-audit` und `npm audit` melden für 3.0.1 **keine bekannten Schwachstellen** (3.0.0: 20 bzw. 9).
- `JWT_ALGORITHM` akzeptiert nur noch `HS256`, `HS384` oder `HS512`; andere Werte haben auch vorher nicht funktioniert.

**Neu**

- **SOA-Hostmaster reparieren:** Betroffene Zonen zeigen in der Zonenansicht den Hinweis „SOA-Hostmaster zeigt auf einen Nameserver“ mit aktuellem Wert und Vorschlag `hostmaster.<Zone>.`. **Reparieren** (nur mit Schreibrecht) ändert ausschließlich den Hostmaster, schreibt auf alle schreibbaren Server der Zone (Server mit „Speichern: Nein“ bleiben unberührt), erhöht die Serial über SOA-EDIT-API, steht im Zonenverlauf und löst `record.updated` aus. Für Admins prüft eine Karte unter **Einstellungen → DNS-Optionen** alle Zonen (jeweils auf ihrem Primary) und repariert sie gesammelt in Blöcken zu 25 Zonen mit Fortschritt und Ergebnis je Zone; bricht die Verbindung ab, prüft die Karte neu, statt Zonen fälschlich als fehlgeschlagen zu markieren. Sekundärzonen werden nie angefasst.
- **NSEC3 nach RFC 9276:** Ein Klick stellt Zonen mit Iterationen > 0 oder Salt auf `1 0 0 -` um; Opt-out und Narrow bleiben erhalten. Neu aktiviertes NSEC3 nutzt wie bisher bereits `1 0 0 -`.
- **DNS-Selbsttest:** Der Systemstatus prüft, ob das Backend die konfigurierten externen Hosts auflösen kann (Captcha-Anbieter, SMTP-, OIDC-, LDAP-Server), zeigt betroffene Hosts, Ursache und die passende Abhilfe (Container neu starten nur bei gestörter Namensauflösung, sonst den eingetragenen Hostnamen prüfen). Dazu die Prometheus-Metrik `pdnsmgr_dns_resolution_ok{purpose}`. Hintergrund: Startet Docker beim Booten vor dem Netzwerk des Hosts, bleibt die Namensauflösung im Container kaputt – Captcha-Login, E-Mails, Webhooks und SSO scheitern, während `/health` gesund meldet.
- **Klare Captcha-Fehler:** Statt „Captcha konnte nicht geprüft werden“ nennt die Anmeldung die Ursache: Anbieter nicht erreichbar (Netzwerk/DNS des Servers), Zeitüberschreitung, Störung beim Anbieter oder unerwarteter Fehler – übersetzt auf Anmeldung, Registrierung und „Passwort vergessen“. Ein abgelaufenes oder abgelehntes Captcha meldet weiterhin der Server selbst. Die Prüfung bleibt fail-closed: Ein nicht erreichbarer Anbieter lässt nie eine Anmeldung durch. Der Captcha-Test in den Einstellungen zeigt Admins das technische Detail.

**Behoben und verbessert**

- **Zonenverlauf schneller:** Neuer Index `(zone_name, resource_type, action, id)` auf `audit_logs`; bei großen Audit-Logs lädt der Verlauf ein Vielfaches schneller (Messung: 0,9 s → 0,07 s).
- **Ungültige Zeichen:** Einzelne UTF-16-Surrogate in Eingaben lehnen alle Schreib-Endpunkte mit 400 und einer verständlichen Meldung ab (vorher teils 500). Nicht kodierbare Zeichen auf Serverseite (z. B. ein unsichtbares Zeichen in einem gespeicherten PowerDNS-API-Key) ergeben 500 mit Ursprung im Server-Log – ohne den Wert selbst.
- **Barrierefreiheit:** Die Erfolgsmeldung in der Zonenansicht wird vorgelesen; nach SOA-Reparatur und NSEC3-Umstellung bleibt der Tastaturfokus auf der Seite.
- **Barrierefreiheit:** Die letzten älteren Dialoge (Benutzer anlegen, Zonen zuweisen, ACME-Token, Vorlagen) haben dieselbe Tastaturführung wie alle anderen: Fokus im Dialog, Esc schließt, danach Fokus zurück auf den auslösenden Knopf.
- LDAP: Der Thread-Pool wird beim Herunterfahren sauber beendet.
- `.env.example` und `compose.yaml`: Der Hinweis zur Content-Security-Policy zeigt auf `compose.override.yaml` (ein Eintrag nur in der `.env` hatte keine Wirkung).

**API**

- Captcha-Störungen auf Serverseite beantworten Anmeldung, Registrierung und „Passwort vergessen“ jetzt mit **503** und `detail = {message, code}` (`captcha_unreachable`, `captcha_timeout`, `captcha_provider_error`, `captcha_invalid_response`, `captcha_error`). Ein abgelehntes oder abgelaufenes Captcha bleibt 400 mit Text.
- Neu: `GET /api/v1/zones/{server}/{zone}/soa-check` (Leserecht), `POST /api/v1/zones/{server}/{zone}/soa-repair` (Schreibrecht), für Admins `GET /api/v1/zones/maintenance/soa-check` und `POST /api/v1/zones/maintenance/soa-repair` (höchstens 25 Zonen je Aufruf).
- `GET /api/v1/settings/monitoring/status` hat das Feld `dns`; ein Fehler setzt `ok` auf `false`.
- Details: [docs/PANEL-API.md](docs/PANEL-API.md).

**Betrieb und Projekt**

- INSTALL.md: neuer Abschnitt „Captcha/E-Mail/Webhooks scheitern nach einem Neustart (DNS im Container)“ mit Prüfung, Sofortmaßnahme, systemd-Drop-in für `docker.service` und optionalem `dns:` per `compose.override.yaml`. Der Container nutzt weiterhin den Resolver des Hosts.
- GitHub: wöchentlicher Lauf (montags) mit End-to-End- und Browser-Tests sowie Sicherheitsprüfung der Abhängigkeiten; Dependabot für npm, GitHub Actions und Docker-Basis-Images; Upgrade-Test ab 3.0.0. Der End-to-End-Upgrade-Test ab 2.4.1 führt den Altstand jetzt in einem eigenen 2.4.1-Image aus, prüft den Rückweg und die SOA-Reparatur an echten 2.4.1-Zonen.

**Abhängigkeiten**

Backend: dnspython 2.9.2, Authlib 1.9.12, joserfc 1.8.0, certifi 2026.11.20, pyasn1 0.6.5; python-jose, ecdsa, rsa, six entfernt. Frontend: React 19.3.1, react-router 7.18.8, Vite 8.4.4, Tailwind CSS 4.3.5, i18next 26.7.2, react-i18next 17.1.13, lucide-react 1.94, ESLint 10.17. Das Hilfe- und das Senden-Symbol haben ein leicht überarbeitetes Design (lucide).

### v3.0.0 – Major

*Oktober 2026.* Major-Release für den Einsatz im Unternehmen: Änderungen an Records sind nachvollziehbar und lassen sich zurücksetzen, gespeicherte Geheimnisse liegen verschlüsselt in der Datenbank, API-Tokens lassen sich auf Zonen, Leserecht und eine Laufzeit beschränken, und die Anmeldung über OIDC oder LDAP/Active Directory ist möglich. **Die Datenbank wird beim ersten Start automatisch migriert; ein Downgrade auf 2.4.x geht danach nur mit dem Dump von vorher oder nach `prepare-downgrade`.** Schritt für Schritt: [INSTALL.md → Upgrade von 2.x auf 3.0](INSTALL.md#upgrade-von-2x-auf-30).

**Vor dem Update lesen (Breaking Changes)**

*Betrieb und Daten*

- **Gespeicherte Geheimnisse werden verschlüsselt** – PowerDNS-API-Keys, Webhook-Secrets **und Webhook-URLs**, 2FA-Geheimnisse, SMTP-Passwort, Captcha-Secret, SSO-Secrets und Metrik-Token. Der Schlüssel kommt aus `SECRET_ENCRYPTION_KEY` in der `.env` oder wird beim ersten Start als `/app/data/.secret_key` (Volume `backend_data`) erzeugt. Im zweiten Fall legt `./update.sh` eine Kopie in `${PDNSMGR_KEY_BACKUP_DIR:-$HOME/.pdnsmgr-keys}` ab – nie im Stack-Ordner, nie neben dem Dump. Dieses Verzeichnis bzw. die `.env` getrennt vom Datenbank-Backup sichern: Ohne Schlüssel sind die Geheimnisse aus einem Backup nicht lesbar.
- **Downgrade-Grenze:** Nach dem ersten 3.0-Start kann 2.4.x die Geheimnisse nicht lesen. Zurück nur mit dem Dump von vor dem Update oder nach `python -m app.cli.secrets prepare-downgrade --yes`. Der Dump von vor dem Update enthält die Geheimnisse noch im Klartext. Konten mit SSO-/LDAP-Anmeldung können sich unter 2.4.x nicht anmelden (kein nutzbares Panel-Passwort); der Trockenlauf von `prepare-downgrade` nennt ihre Zahl. Vorher einen lokalen Admin mit bekanntem Passwort sicherstellen und Konten bei Bedarf in lokale umwandeln (`convert-to-local`) – siehe [INSTALL.md → Downgrade auf 2.4.x](INSTALL.md#downgrade-auf-24x).
- **Start-Abbruch statt halbem Schema:** Fehlt dem Datenbank-Benutzer das `ALTER`-Recht oder fehlt bzw. passt der Schlüssel nicht, startet das Backend nicht und nennt die Ursache im Log.
- **Eigene Datenbank:** MariaDB ab 10.6 bzw. MySQL ab 8.0 (`SKIP LOCKED`). Nur **ein** Backend-Prozess darf die Webhook-Warteschlange abarbeiten; `BACKGROUND_WORKERS_ENABLED=false` sammelt Ereignisse nur.
- **`compose.yaml`:** Der feste DNS-Eintrag `8.8.8.8`/`8.8.4.4` entfällt – der Container nutzt die Resolver des Docker-Hosts, eigene per `compose.override.yaml`. Die Standard-Content-Security-Policy enthält keine Google-Fonts-Hosts mehr (eine selbst gesetzte `CONTENT_SECURITY_POLICY` bleibt).
- **Neue Umgebungsvariablen:** `SECRET_ENCRYPTION_KEY` (+ `SECRET_ENCRYPTION_KEY_PREVIOUS`, `SECRET_ENCRYPTION_KEY_FILE`), `BACKGROUND_WORKERS_ENABLED`, `METRICS_TOKEN`, `SSO_ALLOW_INSECURE` (nur für Tests) und für `update.sh` `PDNSMGR_KEY_BACKUP_DIR`. `TRUST_PROXY_HEADERS`/`TRUSTED_PROXY_HOPS` sind hinter einem Reverse-Proxy jetzt auch für DynDNS nötig.
- **`/health`** liefert von außen nur noch `status`, `database` und `servers`; Details nur bei Abfrage aus dem Container. **`/metrics`** ist neu und ohne Scrape-Token aus (404); mit `METRICS_TOKEN` ist die Panel-Einstellung gesperrt. `GET /api/v1/metrics` per Token nur mit `allow_admin`.
- **Externe DNS-Abfragen** (Propagations-Check, DNSKEY- und Elternzonen-Prüfung) erst nach Freischaltung durch einen Admin; der Container braucht dafür ausgehend UDP/TCP 53, die Resolver sehen die Zonennamen. Gemeinsames Limit: 10 Prüfungen pro Minute und Benutzer (429 mit `Retry-After`).

*Anmeldung, Tokens, Sitzungen*

- **Nur noch mit Browser-Anmeldung** (per API-Token 403): alle Endpunkte unter `/api/v1/settings/*` (Server, SMTP, Captcha, Branding, ACME-Tokens, API-Key-Anzeige, SSO, DynDNS, PTR, Monitoring, LUA), die Verwaltung von Panel-Tokens, DynDNS-Tokens und Webhooks (die Webhook-Liste bleibt per Token lesbar, ohne Ziel-URL) sowie die Anzeige von 2FA-Status und Passkeys.
- **Admin-Endpunkte per Token nur mit `allow_admin`.** Bestehende Tokens von Admins bekommen die Freigabe beim Update automatisch. Alle Bestandstokens gelten für alle Zonen ohne Ablauf („Weitreichend“).
- Panel-Tokens nur noch aus dem `Authorization`-Header (nicht aus dem Cookie). Pausierte, abgelaufene und widerrufene Tokens → 401; ein Widerruf ist endgültig, in 2.x gelöschte Tokens gelten als widerrufen.
- `GET /auth/me` enthält den neuen Block `auth`. Zonenlisten (Suche, Zonenzahl der Server) zeigen nur noch sichtbare Zonen, die Suche liefert `truncated`. Interne PowerDNS-URL und Server-Statistiken sehen nur Admins.
- **Erzwungener Passwortwechsel:** Bis zum Wechsel erlaubt die Browser-Sitzung nur das Abrufen des eigenen Kontos (`GET /auth/me`), den Passwortwechsel und das Abmelden, sonst 403 mit Header `X-Password-Change-Required`. `PUT /auth/users/{id}/reset-password` **ohne Body erzwingt jetzt den Wechsel** (`{"must_change_password": false}` schaltet das ab).
- **Login-Sperren je IP (IPv6 je /64) und je Benutzername:** 5 Fehlversuche für einen Namen in 15 Minuten sperren ihn von jeder Adresse. Gilt auch für 2FA, Passkey, LDAP-Verknüpfung, die Bestätigung kritischer Änderungen und den LDAP-Verbindungstest mit Testpasswort (`POST /settings/sso/test`, gesperrt → 429); ein nicht erreichbares oder falsch konfiguriertes LDAP zählt als Fehlversuch.
- **Anmeldung bei gestörtem LDAP:** Ist LDAP eingeschaltet, aber nicht erreichbar oder falsch konfiguriert, antwortet `POST /auth/login` bei falschem Passwort mit 503 – auch für lokale Konten (vorher 401). Lokale Konten mit richtigem Passwort melden sich weiter sofort an.
- **„Alle Zugänge widerrufen“ und der Admin-Passwort-Reset beenden bestehende Browser-Sitzungen** (danach 401 „Sitzung abgelaufen – bitte erneut anmelden“). DynDNS-Tokens werden dabei endgültig gesperrt, auch pausierte; aktivieren lassen sie sich erst nach „Neues Secret“. `revoked.dyndns_tokens` zählt die neu gesperrten Tokens.
- Benutzerverwaltung: Das eigene Konto lässt sich nicht deaktivieren, herabstufen oder per Admin-Werkzeug zurücksetzen; der letzte **aktive** Admin ist geschützt; eine doppelte E-Mail-Adresse ergibt 409 statt 500.
- Konten mit SSO-/LDAP-Anmeldung haben kein Panel-Passwort: kein Passwort-Login, kein „Passwort vergessen“, kein Passwortwechsel, keine Passkeys. Ist die lokale Anmeldung abgeschaltet, sind auch Registrierung und „Passwort vergessen“ für Nicht-Admins aus.
- **Single Sign-On ist nach dem Update aus.** Die automatische Kontoanlage ist standardmäßig aus und nur mit erlaubten Gruppen, Domains oder ausdrücklicher Bestätigung einschaltbar; LDAP-Gruppen werden nur als vollständiger DN verglichen. Änderungen an kritischen SSO-Einstellungen – auch an „2FA nach OIDC“ (`general.require_totp`) – verlangen in `PUT /settings/sso` eine Bestätigung (`step_up`, sonst 403 `stepup_required`).
- OIDC-Rücksprünge sind gedrosselt: nach 20 Fehlschlägen in 5 Minuten je IP `sso_error=rate_limited`. Ist OIDC aus, endet der Callback mit `disabled` ohne Audit-Eintrag. Eine OIDC-Verknüpfung, die vor „Alle Zugänge widerrufen“ oder einem Admin-Passwort-Reset gestartet wurde, endet mit `sso_error=link_failed`.

*Records, Zonen, DNSSEC*

- **Bulk** `POST /records/{server}/{zone}/bulk`: `create` mit leerer `records`-Liste → 422 (zum Löschen `delete`); leere Anfrage → 422 statt 400; `create` und `delete` ohne `content` für dasselbe RRset → 422; fehlt ein zu löschender Wert → 404 mit `detail.issues`; mit `expected` braucht jedes geänderte RRset einen Fingerprint, sonst 409 (`force` übergeht das).
- **Record-Endpunkte:** fehlt die Zone auf dem Server aus der URL → 404 statt 502; fehlt ein einzelner Wert auf einem weiteren Server → `skipped (no matching content)` statt Fehler; neuer Status `skipped (no changes needed)`; `details.zone` endet mit Punkt, Record-Einträge im Audit-Log haben `details.version = 2`.
- **Mehrere Server:** zuerst der Server aus der URL, danach die weiteren, je auf Basis ihres eigenen Stands (Werte, die nur dort existieren, bleiben erhalten); Bulk je Server atomar; ist der Ausgang am ersten Server unklar, meldet das Panel „unklar – bitte Zone neu laden“. Das Zurücksetzen bringt alle schreibbaren Server auf den Vorher-Stand des Servers aus der URL.
- Generische Typangaben wie `TYPE65402` → 422.
- **LUA-Records schreiben nach dem Update nur Admins** (Policy `admin`); API-Tokens brauchen dafür `allow_admin`. Bei Policy `disabled` → 403 beim Anlegen und Ändern (Löschen bleibt erlaubt) und beim Zonen-Import von Dateien mit LUA-Zeilen. Bestehende LUA-Records bleiben unverändert.
- **Zonen-Import bei Policy `disabled`:** Die Prüfung liest die Datei wie PowerDNS (auch `IN IN LUA`, `TYPE065402`, `$GENERATE`, `$INCLUDE`; im Zweifel wird gesperrt). Der 403-Text endet mit „Betroffene Zeilen: N, M.“; das Fehler-Audit `IMPORT` zählt in `details.lua_count` die betroffenen Zeilen (bisher Records) und nennt sie in `details.lines`.
- Die Import-Vorschau vergleicht Namen im Record-Inhalt absolut (NS-, SOA-, MX-, CNAME-Ziele ohne Schein-Unterschiede) und liefert neu `lua_count`, `lua_issues`, `lua_policy`, `lua_blocked`, `lua_blocked_lines`. Ein einzelnes UTF-16-Surrogat in der Zonendatei ergibt bei Vorschau und Import 400 mit Zeilenangabe (vorher 500).
- `content` in `DELETE /records/{server}/{zone}/delete` sowie in Bulk `delete[]` und `set_disabled[]`: höchstens 65535 Zeichen (darüber 422).
- **`POST /zones`:** ungültige `dnssec_options` → 422; DNSSEC nur auf dem **ersten** angelegten Server, neue Ergebniswerte `created; dnssec-skipped` und `created; dnssec-error: <Grund>`; SOA-Hostmaster `hostmaster.<zone>`; „Speichern: Nein“ gilt auch für ausdrücklich gewählte Server.
- **DNSSEC-API:** `enable` auf einer signierten Zone → 200 mit `already_enabled` (nur inaktive Schlüssel → 409); `activate`/`deactivate`/`DELETE` → 409 bei Schutzregeln (`detail.code`) bzw. 403 auf Servern mit „Speichern: Nein“ – das gilt für alle schreibenden DNSSEC-Endpunkte; vorsignierte Zonen → 409; DNSSEC-Änderungen an Master-/Producer-Zonen erhöhen den SOA-Serial; Fehler als `PowerDNS (<server>): <meldung>`.
- **`POST /dnssec/…/disable`:** neuer 409 `parent_ds_present` (`force_possible: true`), wenn die Prüfung freigeschaltet ist und die Elternzone noch einen DS veröffentlicht; `{"force": true}` erzwingt. Im Panel deaktiviert ein eigener Dialog mit Pflicht-Haken; das DS-Fenster hat keinen Abschalt-Knopf mehr.
- **Vorlagen:** TTL außerhalb 60–604800 → 422; Delegations-NS sind löschbar, geschützt bleiben SOA und Apex-NS. LUA-Zeilen in Vorlagen werden geprüft.

*Einstellungen*

- **SMTP:** `PUT /settings/smtp` ohne `password` (oder mit der Maske) **behält** das Passwort, `""` löscht es. Wer Host, Port, Benutzer oder Verschlüsselung ändert, muss das Passwort neu mitschicken (400 `secret_reentry_required`), auch bei `POST /settings/smtp/test`. Gleiches gilt für LDAP-Server, Bind-DN, OIDC-Issuer und Client-ID.
- **PowerDNS-Server:** `PUT /settings/servers/{id}` mit geänderter `url` ohne neuen `api_key` → 400 `secret_reentry_required` mit `fields: ["url"]`. `GET /settings/servers/{id}/api-key` → 409 bei nicht lesbarem Key, 503, wenn der Audit-Eintrag nicht geschrieben werden kann.
- `PUT /settings/app-info`: `app_base_url: ""` leert die Basis-URL, `app_logo_url: ""` entfernt das Logo samt Datei.
- **Nicht lesbare Geheimnisse** werden gemeldet statt still gelöscht: Server `api_key_status: "unreadable"` (nicht geladen, auch nicht nach Speichern ohne neuen Key), SMTP `password_unreadable`, Captcha `secret_key_unreadable` (Prüfung bis zur Neueingabe ausgesetzt), Webhook `url_unreadable` (nichts wird gesendet).
- Die Versionsprüfung bei GitHub läuft nur noch in Admin-Sitzungen, höchstens alle 6 Stunden.
- DynDNS-Reparaturen (ein veralteter Server wurde angeglichen) lassen sich im Zonenverlauf nicht zurücksetzen (Sperrgrund `dyndns_repair`).

*Webhooks*

- **Webhooks werden ab 3.0 wirklich verschickt** – in 2.3.7 bis 2.4.x lief die Zustellung wegen eines fehlenden `await` nie. Empfänger vor dem Update prüfen.
- Payload Version 2 (`event_id`, `delivery_id`, `actor`, `zone`, `server`, `audit_log_id`; die bisherigen Felder stehen in `data`), Signatur über die gespeicherten Bytes, neue Header `X-DNS-Manager-Event`, `X-DNS-Manager-Delivery`, `X-DNS-Manager-Attempt`. Neue Ereignisse `zone.created|updated|deleted`, `dnssec.*`, `record.rollback`, `record.ptr_synced`, `dyndns.updated`; `record.bulk` enthält höchstens 200 `changes`.
- Die Eingabezeile „Ereignisse (kommagetrennt)“ entfällt, das Ziel wird nur als Host angezeigt. Beim Widerruf aller Zugänge werden wartende **und** fehlgeschlagene Zustellungen `cancelled`.

*Oberfläche*

- Neue Protokoll-Seite (Filter in der Adresse, Blättern); die Liste „letzte 200 Einträge ohne Filter“ entfällt.
- Neue Token-Verwaltung: Die alte Eingabezeile und die einfache Liste entfallen; „Widerrufen“ ist endgültig, „Pausieren“ umkehrbar.
- Die Standardsprache des Servers überschreibt eine gespeicherte Browser- oder Profilwahl nicht mehr.
- `/users` und `/audit` zeigen Nicht-Admins eine „Kein Zugriff“-Karte; der Tab „Monitoring“ erscheint nur mit Admin-Browser-Anmeldung.

**Nach dem Update prüfen**

Die vollständige Prüfliste mit allen Schritten steht in [INSTALL.md → Direkt nach dem Update](INSTALL.md#direkt-nach-dem-update).

- **Einstellungen → Sicherheit:** Verschlüsselung aktiv, Schlüssel gesichert (Fingerprint vergleichen). Liegt der Schlüssel nur im Docker-Volume, `./update.sh --backup-key-only` und das Schlüssel-Backup-Verzeichnis getrennt vom DB-Dump sichern (bzw. die `.env`, wenn dort `SECRET_ENCRYPTION_KEY` steht). Den Klartext-Dump von vor dem Update sicher verwahren oder löschen.
- **Roter Hinweis „Einige gespeicherte Geheimnisse können nicht entschlüsselt werden …“:** die genannten Werte neu eintragen; PowerDNS-Server mit unlesbarem Key neu eintragen und danach ihre Zonen mit den anderen Servern abgleichen (Tab „Propagation“ mit Inhaltsvergleich).
- **Einstellungen → Monitoring → Systemstatus:** keine Migrationsfehler, keine nicht geladenen Server.
- **API-Tokens:** alle „Weitreichend“-Tokens auf die nötigen Zonen beschränken, Leserecht und Laufzeit setzen, `allow_admin` nur wo nötig. Admins prüfen in der Benutzerliste, welche Konten aktive Tokens haben, und widerrufen Unbenutztes.
- **Webhooks:** Empfänger bekommen jetzt wirklich Zustellungen – je Webhook „Test senden“ und das Zustellprotokoll ansehen; Webhooks mit „URL unlesbar“ oder „Secret nicht lesbar“ neu eintragen; ältere Ereignis-Filter durch die Ereignis-Auswahl ersetzen.
- **Reverse-Proxy:** `/metrics` nur für den Prometheus-Server, `/nic/update` durchreichen, `TRUST_PROXY_HEADERS=true` für DynDNS (sonst erscheint im Admin-Bereich ein gelber Hinweis), den `Authorization`-Header nicht loggen.
- **Audit-Log → „Aufbewahrung“** festlegen (Standard unbegrenzt). Gelöschte Einträge nehmen Verlauf und Rollback mit; Einträge aus Versionen vor 3.0 lassen sich nicht zurücksetzen.
- **SMTP** einmal testen; bei „Passwort kann nicht entschlüsselt werden“ neu eintragen. Für Reset-Links SMTP und die öffentliche Basis-URL einrichten. In der Benutzerliste die Badges (Passwortwechsel, 2FA, Passkeys) prüfen.
- **Skripte anpassen:** Bulk mit `"records": []` auf `delete` umstellen und bei `expected` jedes geänderte RRset angeben, 404 statt 502 bei fehlender Zone, neue Ergebniswerte von `POST /zones`, DNSSEC `already_enabled`, 409 mit `detail.code` und `parent_ds_present` behandeln, `reset-password` ohne Body erzwingt den Passwortwechsel, Server-URL-Wechsel nur mit `api_key`, LUA per Token nur mit `allow_admin`, `TYPEnnn` → 422, `general.require_totp` nur mit `step_up`.
- **DNSSEC-Zonen** öffnen: Bei mehreren Servern mit getrennten Datenbanken auf „andere Schlüssel“ bzw. „nicht signiert“ achten; nach Schlüsseländerungen prüfen, ob NOTIFY ankam (`notified`). Auf Servern mit „Speichern: Nein“ sind DNSSEC-Änderungen jetzt gesperrt (403).
- **Oberfläche:** Sprache im Profil und Datumsformate prüfen; mit eigener `CONTENT_SECURITY_POLICY` die Browser-Konsole auf CSP-Meldungen prüfen; Vorlagen mit sehr kurzer oder sehr langer TTL einmal öffnen und speichern. Bulk-Editor (nur mit Schreibrecht sichtbar): einmal per Mehrfachauswahl die TTL eines RRsets mit PowerDNS-Kommentar setzen – der Kommentar bleibt erhalten.
- **Nur bei Nutzung:** LUA-Records brauchen `enable-lua-records=yes` (oder `shared`) in jeder `pdns.conf`, die die Zone ausliefert. Externe DNS-Abfragen (Propagations-Check, DNSKEY-/Elternzonen-Prüfung) unter Einstellungen → Monitoring freischalten und ausgehend UDP/TCP 53 erlauben. Für SSO die Basis-URL setzen, die Redirect-URI `https://<host>/api/v1/auth/oidc/callback` beim Anbieter eintragen und `AUTH_COOKIE_MAX_AGE` auf 8–24 Stunden begrenzen.

**Geheimnisse verschlüsselt**

- Statuskarte unter **Einstellungen → Sicherheit**: Modus, Schlüsselquelle, Fingerprint (kein Geheimnis), Zusatzschlüssel, Zähler je Feld, Liste nicht lesbarer Einträge mit Sprung zum Neu-Eintragen. Ein roter Hinweis über jeder Seite meldet Probleme (für die Sitzung ausblendbar).
- Schlüsselwechsel über `SECRET_ENCRYPTION_KEY_PREVIOUS`; der nächste Start schlüsselt alles um.
- Kommandozeile `python -m app.cli.secrets` im Backend-Container: `status`, `generate-key`, `key-info`, `reset-unreadable`, `prepare-downgrade`, `decrypt-all` (schreibende Kommandos nur mit `--yes`).
- Wer die Zieladresse (SMTP-Host, LDAP-Server, OIDC-Issuer, PowerDNS-URL) ändert, muss das gespeicherte Passwort bzw. Secret neu eingeben – es wird nie an ein geändertes Ziel geschickt.
- Server-Liste mit „API-Key nicht lesbar“/„API-Key fehlt“; ein solcher Server wird nicht geladen und erscheint in Speicher-Ergebnissen als `skipped (not loaded: …)`.

**Scoped API-Tokens**

- Panel-Tokens lassen sich auf ausgewählte Zonen, „Nur lesen“ und eine Laufzeit (7–365 Tage oder ohne Ablauf; per API 1–3650 Tage) beschränken. Die Rechte eines Tokens sind immer die Schnittmenge aus Benutzerrechten und Token-Einschränkungen.
- „Admin-Funktionen erlauben“ (nur für Admins, nur ohne Zonen-Beschränkung): Zonen anlegen, importieren, löschen, Vorlagen verwalten, Benutzerliste und Audit-Log lesen. Einstellungen, Benutzerverwaltung und Zugangsdaten gehen nie per Token.
- Bearbeiten, Pausieren und Widerrufen je Token; Liste mit Zonen, Ablauf, „zuletzt benutzt“ (Zeit und IP) und Kennzeichen „Weitreichend“. Admins sehen die Tokens eines Benutzers und können sie widerrufen.

**Single Sign-On (OIDC & LDAP)**

- Anmeldung über OpenID Connect (Authorization Code Flow mit PKCE, strenge Prüfung des ID-Tokens) und LDAP/Active Directory (nur LDAPS oder StartTLS mit Zertifikatsprüfung, mehrere Server als Failover). Konten werden nur über eine stabile externe ID zugeordnet, nie über Benutzername oder E-Mail.
- Automatische Kontoanlage standardmäßig aus und nur mit erlaubten Gruppen, Domains oder ausdrücklicher Bestätigung; LDAP-Gruppen als vollständiger DN. Rollen optional aus Gruppen, ohne den letzten aktiven Admin herabzustufen.
- 2FA nach OIDC (abschaltbar), Selbst-Verknüpfung bestehender Konten, Umwandeln in ein lokales Konto, Notfallzugang `/login?local=1`. Kritische Änderungen verlangen eine erneute Bestätigung (Passwort und ggf. 2FA bzw. eine höchstens 10 Minuten alte SSO-Anmeldung); alle aktiven lokalen Admins bekommen danach eine E-Mail, sofern SMTP eingerichtet ist.
- Einstellungen unter **Einstellungen → Anmeldung / SSO** mit Vorlagen (Keycloak, Authentik, Entra ID, Active Directory, OpenLDAP, FreeIPA) und Verbindungstest. Ein LDAP-Test mit Testpasswort zählt wie eine Anmeldung (nach 5 Fehlversuchen ist der Testbenutzer 15 Minuten gesperrt).
- „Alle Zugänge widerrufen“ und ein Admin-Passwort-Reset machen noch nicht abgeschlossene OIDC-Verknüpfungen ungültig; bestehende Verknüpfungen bleiben. Admins prüfen sie in „Passwort & Sicherheit“ → „Externe Anmeldung“ und wandeln das Konto bei Bedarf in ein lokales um.

**Benutzerverwaltung, Passwort-Reset & Zugangs-Widerruf**

- Dialog „Passwort & Sicherheit“: Passwort setzen, Zufallspasswort (einmal angezeigt), Reset-Link per E-Mail (24 Stunden gültig, einmal verwendbar), 2FA und Passkeys zurücksetzen.
- Erzwungener Passwortwechsel beim Anlegen und Zurücksetzen; Badges für Passwortwechsel, 2FA, Passkeys, aktive Tokens und SSO/LDAP.
- „Alle Zugänge widerrufen“: API-Tokens endgültig, DynDNS-Tokens gesperrt, Webhooks deaktiviert (offene Zustellungen verworfen), Browser-Sitzungen beendet, optional 2FA und Passkeys zurückgesetzt. Aktivieren/Deaktivieren direkt in der Liste, Rollenwechsel mit Rückfrage.

**Record-Historie & Audit-Log**

- Jede Record-Änderung speichert den vollständigen Zustand der betroffenen RRsets vorher und nachher (Audit-Format Version 2). Tab **„Verlauf“** je Zone mit Vorher/Nachher-Ansicht, Filtern und Verlauf je Record (Uhr-Symbol in der Zeile).
- **Zurücksetzen** mit Vorschau und Konfliktprüfung (`force` nach Bestätigung); bereits zurückgesetzte Stände zählen nicht als Konflikt. SOA, DNSSEC-Records und `_acme-challenge` werden nie zurückgesetzt. Das Zurücksetzen pflegt PTRs wie jede andere Änderung, wenn der Admin-Standard „PTR-Pflege standardmäßig aktivieren“ eingeschaltet ist (ab Werk aus); die PTR-Änderungen stehen als eigene `PTR_SYNC`-Einträge im Verlauf der Reverse-Zone.
- Protokoll-Seite mit Filtern (Aktion, Typ, Status, Benutzer, Zone, Server, Zeitraum, Volltext), teilbarer Adresse, Detailansicht und CSV-Export der gefilterten Einträge (geschützt gegen Formel-Injection). Einträge speichern Zone, Benutzername und Client-IP zum Zeitpunkt der Aktion.
- **Aufbewahrung** einstellbar: 0 = unbegrenzt oder 7–3650 Tage, stündliche Bereinigung. Nicht-Admins sehen im Zonenverlauf keine Client-IPs, Token-Kennungen oder PowerDNS-Fehlertexte.

**Webhooks mit Warteschlange**

- Ereignisse landen in derselben Transaktion wie Änderung und Audit-Eintrag in einer Warteschlange: Was gespeichert ist, wird gemeldet, was zurückgerollt wird, nicht.
- Zustellung im Hintergrund mit Wiederholungen nach ca. 1, 2, 4, 8 und 16 Minuten (6 Versuche); `Retry-After` wird beachtet, HTTP 410 und gesperrte Ziele beenden sofort. Jeder Versuch sendet denselben Body mit derselben Delivery-ID (Zustellung mindestens einmal).
- Zustellprotokoll je Webhook (30 Tage), „Test senden“, „Erneut senden“, Bearbeiten, Aktivieren/Deaktivieren, neues Secret; Auslöser „nur eigene Änderungen“ oder „alle Änderungen in meinen Zonen“; Ereignisauswahl als Baum.

**Bulk-Editor**

- Mehrfachauswahl in der Record-Tabelle (löschen, TTL setzen, (de)aktivieren) und **Text-Editor** im BIND-Format mit den Modi „Ergänzen“, „Ersetzen“ und „Geladene RRsets bearbeiten“ (versteht `$ORIGIN`, `$TTL`, Kommentare, Klammern, LUA/ALIAS und deaktivierte Werte).
- Vorschau vor jedem Speichern mit Vorher/Nachher je RRset und blockierenden Problemen; Löschungen müssen bestätigt werden. Wurde die Zone zwischen Vorschau und Speichern geändert, wird nichts überschrieben.
- Neuer Endpunkt `…/bulk/preview`; `/bulk` kennt zusätzlich `merge`, `set_ttl`, `set_disabled`, `expected`, `force` und `manage_ptr`.

**DNSSEC**

- Aktivieren mit Optionen: CSK oder KSK + ZSK, ECDSA P-256 (Standard) oder P-384, Ed25519, Ed448, RSA-SHA256/512 mit 2048/3072/4096 Bit, NSEC oder NSEC3 (neuer Standard `1 0 0 -` nach RFC 9276; bestehende Zonen bleiben unverändert). Auch beim Anlegen einer Zone.
- DNSSEC-Karte mit tatsächlichem Zustand, Hinweisen und Vergleich mit anderen Servern; Schlüsseltabelle (aktivieren, veröffentlichen, löschen) mit Schutzregeln für den letzten aktiven Schlüssel; NSEC/NSEC3 nachträglich ändern; Schlüssel hinzufügen.
- **Rollover-Assistent** für KSK/CSK und ZSK mit Wartezeiten, DS zum Kopieren und den Prüfungen „DNSKEY auf allen NS prüfen“ (fragt jeden autoritativen Nameserver ab) und „Elternzone prüfen“ (DS bei öffentlichen Resolvern) – beide nach Freischaltung unter Einstellungen → Monitoring. Sind alter und neuer Schlüssel gleichzeitig aktiv, lässt sich der alte erst abschalten, wenn alle Nameserver den neuen DNSKEY liefern (Prüfung bzw. Bestätigung) und – bei KSK/CSK – der neue DS beim Registrar steht. Die DNSKEY-Prüfung fragt höchstens 12 Nameserver.
- Neuer DS-Assistent (SHA-256 je aktuellem Schlüssel, Status „aktuell/neu/veraltet“). Fehlgeschlagene Schlüssel-Aktionen werden protokolliert; neue Webhook-Ereignisse `dnssec.key_created|published|unpublished`, `dnssec.nsec3_changed`.

**DynDNS**

- `GET /nic/update` (dyndns2-kompatibel, Textantwort) und `GET|POST /api/v1/dyndns/update` (JSON) für Router und Skripte; Antworten `good`, `nochg`, `badauth`, `nohost`, `notfqdn`, `numhost`, `badip`, `dnserr`, `911`, `abuse`.
- Eigene DynDNS-Tokens (`dnsmgr_ddns_…`) je Benutzer, nur für die gelisteten Hostnamen (A/AAAA), mit TTL und optionaler PTR-Pflege; Anleitung für FRITZ!Box, andere Router, curl und ddclient in der Einmal-Anzeige.
- **Der Token gehört nie in die URL:** Steht er im Query-String, wird die Anfrage abgelehnt und der Token sofort gesperrt (`DYNDNS_TOKEN_REVOKED`); aktivieren lässt er sich erst nach „Neues Secret“ (409 bis dahin; das Panel zeigt „Secret gesperrt“ und bietet „Aktivieren“ nicht an). Basic-Auth-Passwort oder `Authorization: Bearer`.
- Missbrauchsschutz (über 30 Anfragen in 5 Minuten je Token → `911` mit `Retry-After`, ab 300 → `abuse`), Sperre der IP bei wiederholten ungültigen Tokens, Nachziehen veralteter Server, Admin-Schalter für den Endpunkt und private IP-Adressen.

**Reverse-DNS (PTR)**

- Option „PTR in Reverse-Zone mitpflegen“ für A/AAAA im Record-Dialog (mit Live-Prüfung je IP), im Bulk-Editor und für DynDNS; beim Löschen wird der passende PTR mit entfernt. Fremde PTRs werden nie überschrieben, Classless-Delegationen erkannt; jede Änderung steht als `PTR_SYNC` im Verlauf der Reverse-Zone, mit auslösender Aktion (Anlegen, Ändern, Löschen, Bulk, Zurücksetzen, DynDNS) und Forward-Zone.
- Admin-Standard unter **Einstellungen → DNS-Optionen** (ab Werk aus); API-Aufrufe ohne `manage_ptr` und das Zurücksetzen im Zonenverlauf folgen ihm. Das Panel sendet `manage_ptr` immer ausdrücklich.

**Propagations-Check**

- Tab **„Propagation“** je Zone: Serial, NOTIFY-Stand und Antwortzeit je Panel-Server, autoritativem Nameserver und öffentlichem Resolver (Standard 1.1.1.1, 8.8.8.8, 9.9.9.9), optional Vergleich eines Records und des kompletten Zoneninhalts zwischen den Panel-Servern. Getrennte Datenbanken werden erkannt.
- Höchstens 8 Sekunden je Prüfung, Ergebnisse 10 Sekunden zwischengespeichert; Leserecht auf die Zone genügt (auch Tokens mit Zonen-Scope).

**Prometheus-Metriken**

- `/metrics` mit Scrape-Token (im Panel erzeugt oder `METRICS_TOKEN`): HTTP, PowerDNS-API, Logins, Webhooks, DynDNS, Propagations-Checks, Migrationsfehler, Hintergrund-Aufgaben, nicht lesbare Geheimnisse; nicht geladene Server erscheinen mit `pdnsmgr_pdns_server_up 0`.
- Tab **„Monitoring“** (Admins): Systemstatus, Freischaltung der externen DNS-Abfragen, Token-Verwaltung mit Beispielen für `prometheus.yml` und Grafana.

**LUA- & Geo-Records**

- Neuer Typ „LUA – dynamischer Record (Skript)“ mit Ziel-Typ (A, AAAA, CNAME, TXT, MX, SRV, PTR, CAA, NAPTR, LOC, SPF, HTTPS, SVCB, SSHFP, TLSA) und Lua-Code (höchstens 4000 Zeichen, einzeilig, keine doppelten Anführungszeichen im Code).
- Vorlagen für Failover (Port-/HTTP-Check), gewichtete Verteilung, Netz des Clients sowie Geo-Funktionen (`pickclosest`, `country`, `continent`, `latlon`); Live-Prüfung, Syntax-Hilfe und Warnbox mit dem LUA-Status jedes beteiligten PowerDNS-Servers.
- Policy unter **Einstellungen → DNS-Optionen → LUA-Records**: „Nur Administratoren“ (Standard), „Alle mit Schreibrecht“ oder „Deaktiviert“. Voraussetzung auf PowerDNS-Seite: `enable-lua-records=yes` in jeder `pdns.conf`, die die Zone ausliefert.
- Filter in der Record-Tabelle für alle Typen; die Import-Vorschau versteht LUA- und ALIAS-Zeilen.

**Zonenansicht: Export & NOTIFY**

- Knopf „Export“ (BIND-Zonendatei `<zone>.txt`, auch mit Leserecht) und „NOTIFY senden“ (mit Schreibrecht, für Master-, Producer- und Slave-Zonen); beides steht im Audit-Log (`ZONE_EXPORT`, `ZONE_NOTIFY`).

**Oberfläche & Übersetzungen**

- Schnellerer Start: Seiten und Sprachen (außer Englisch) werden erst bei Bedarf geladen; offene Tabs laden nach einem Update einmal neu statt mit einem Fehler stehen zu bleiben. Einstellungen sind per `/settings?tab=<reiter>` verlinkbar.
- Records: TTL als Zahlenfeld mit Vorgaben (60 Sekunden bis 7 Tage), deaktivierte Records gekennzeichnet, CAA mit vorbelegtem Flag und Tag, unbekannte Typen als Rohtext bearbeitbar, Löschen mit Rückfrage je Wert, bessere Prüfung von Namen.
- Ungarisch, Serbisch, Bosnisch und Kroatisch vollständig, korrekte Pluralformen in allen sechs Sprachen, Datum und Uhrzeit im Format der gewählten Sprache. Die Schrift wird lokal ausgeliefert – keine Anfragen an Google Fonts.
- Tastaturbedienung (Fokus im Dialog, Tab bleibt im Dialog, ESC schließt, Fokus-Rückgabe) in allen neuen und überarbeiteten Dialogen, auch „Neue Zone“, „Zone importieren“ und der Seitenleiste auf schmalen Bildschirmen; bei übereinanderliegenden Dialogen reagiert nur der oberste (auch auf Strg/Cmd+Enter). Dialoge in den Einstellungen (z. B. Webhook-Formular, Token-Dialoge, Einmal-Anzeigen) liegen über der ganzen Seite.

**Behoben**

- Webhooks: Wegen eines fehlenden `await` wurde seit 2.3.7 kein Webhook zugestellt.
- Neue Zonen: Als SOA-Hostmaster stand bei zwei oder mehr Nameservern fälschlich der zweite; jetzt `hostmaster.<zone>`, der von PowerDNS vergebene Serial bleibt erhalten.
- Bulk-Änderungen auf mehreren Servern: Teilfehler und abweichende Stände weiterer Server führten zu Fehlern bzw. überschrieben dort vorhandene Werte.
- `POST /zones` beachtete „Speichern: Nein“ bei ausdrücklich gewählten Servern nicht.
- Die Suche kappte die Trefferliste vor der Zonenrechte-Prüfung (eigene Treffer wurden von fremden verdrängt).
- DNSSEC-Endpunkte prüften „Speichern: Nein“ nicht und protokollierten fehlgeschlagene Aktionen nicht.
- Eine bereits vergebene E-Mail-Adresse ergab beim Anlegen/Ändern eines Benutzers einen Serverfehler (jetzt 409).
- Der letzte Admin ließ sich deaktivieren (der Schutz galt nur beim Herabstufen und zählte deaktivierte Admins mit); das eigene Konto ließ sich deaktivieren und herabstufen.
- Die Login-Laufzeit verriet, ob ein Benutzername existiert.
- Die Login-Sperre zählte nur je IP; jetzt zusätzlich je Benutzername.
- Verbindungsabbrüche zu PowerDNS brachen den Fan-out ab bzw. führten zu einem Serverfehler (500); nach einem Abbruch am ersten Server prüft das Panel jetzt nach, ob die Änderung angekommen ist.
- Audit- und Webhook-Einträge konnten verloren gehen, wenn das Speichern erst nach der Antwort scheiterte; geschrieben wird jetzt vor der Antwort.
- Ein neuer Panel-Token verschwand beim Klick auf „Kopieren“, auch wenn das Kopieren fehlschlug.
- Beim Löschen eines Records blieb unbemerkt, wenn ein weiterer Server die Änderung nicht übernahm.
- Ein Record mit 7200 s TTL zeigte beim Bearbeiten „1 Min“; `contest.de` in der Zone `test.de` galt als fremder Name; Delegations-NS ließen sich nicht löschen.
- Profilfelder ließen sich nicht leeren; nach einem Ladefehler der App-Einstellungen wurden beim Speichern Standardwerte geschrieben; SMTP-Angaben aus dem Einrichtungsassistenten wurden nicht gespeichert.

**API** (Details: [docs/PANEL-API.md](docs/PANEL-API.md))

- Neu: Zonenverlauf und Rollback (`/zones/{server}/{zone}/history…`), Propagation (`…/propagation`), Bulk-Vorschau (`/records/{server}/{zone}/bulk/preview`), DNSSEC `status`, `keys` (POST/PUT), `nsec3`, `parent-ds`, `dnskey-check`, LUA (`/lua/policy`, `/lua/server-status`), DynDNS (`/nic/update`, `/dyndns/…`), PTR (`/ptr/config`, `/ptr/lookup`), Audit-Log `/{id}` und `/settings`, Webhook-Test und Zustellprotokoll, Token-Bearbeitung und Admin-Tokenverwaltung, Benutzer-Werkzeuge (`send-reset-link`, `reset-2fa`, Passkeys entfernen, `access-summary`, `revoke-access`, `convert-to-local`), SSO (`/auth/sso/providers`, `/auth/oidc/…`, Verknüpfung), Einstellungen für Geheimnis-Status, SSO, DynDNS, PTR, Propagation, Metriken, Monitoring und LUA, Prometheus `/metrics`.
- Geändert: Audit-Log mit Filtern und `total`, CSV mit den Spalten `zone_name;username;revert_of_id` am Ende; Fan-out-Status `skipped (no changes needed)`, `skipped (no matching content)`, `skipped (not loaded: …)`; Record- und Rollback-Antworten mit `details.ptr` bei PTR-Pflege (`ptr` auch im Audit `RECORD_ROLLBACK` und in `data` des Webhooks `record.rollback`); `PTR_SYNC` (Audit und `record.ptr_synced`) mit `source.action` (`CREATE`, `UPDATE`, `DELETE`, `BULK_UPDATE`, `ROLLBACK`, `DYNDNS_UPDATE`) und `source.zone`; Fehler-Audit `BULK_UPDATE` mit `details.applied = "unknown"`, wenn der Ausgang am ersten Server unklar ist; `dnskey-check` prüft höchstens 12 Nameserver-Namen (weitere als „nicht geprüft“, `truncated: true`); `GET /auth/users` mit `auth_source`, `panel_token_count` und Block `sso`; `POST /auth/login/2fa` mit optionalem `two_factor_token`; `POST /setup/register` liefert das vollständige Benutzerobjekt.

**Betrieb & Skripte**

- `update.sh`: Dump mit Rechten 0600, Schlüsselkopie außerhalb des Stack-Ordners, Rechte von `/app/data` vor dem Start korrigiert, Warten auf das Backend (bis 120 Sekunden) mit Log-Ausgabe bei Startabbruch, Major-Box beim Sprung auf 3.x, neue Schalter `--backup-key-only` und `--no-key-backup`.
- `setup.sh` erzeugt `SECRET_ENCRYPTION_KEY` (vorhandene Werte werden übernommen), `install.sh` setzt ihn auch ohne `setup.sh`.
- Passwörter und Tokens in URL-Parametern werden im Access-Log als `***` maskiert, auch bei URL-kodierten Parameternamen; Panel- und DynDNS-Tokens (`dnsmgr_…`) unter beliebigem Parameternamen und im Pfad.
- Neue End-to-End-Tests gegen MariaDB, zwei PowerDNS-Server und einen Webhook-Empfänger (Neuinstallation, Update einer 2.4.1-Datenbank, Downgrade-Weg) und automatische Browser-Tests der Oberfläche (`scripts/e2e/run-e2e.sh --ui`). Die Prüfungen bei jedem Pull Request umfassen die Vollständigkeit der Übersetzungen und Frontend-Tests.

**Abhängigkeiten & Lizenzen**

- Neu: Authlib 1.8.0 und joserfc 1.7.5 (BSD-3-Clause, OIDC), ldap3 2.9.1 (LGPL-3.0, unverändert als Bibliothek genutzt), prometheus_client 0.26.0 (Apache-2.0 AND BSD-2-Clause), `@fontsource-variable/inter` (OFL-1.1). `cryptography` ist jetzt direkt gepinnt (50.0.1, unverändert). Alle übrigen Python-Pakete wie in 2.4.1; alle Pakete liegen als Wheels für amd64 und arm64 vor.

### v2.4.1

Sicherheits- und Stabilitäts-Release nach einem vollständigen Code-Review. **Kein Schema-Bruch** – `./update.sh` reicht.

**Nach dem Update bitte prüfen**

- Alle Nutzer müssen sich einmal neu anmelden (Sessions sind jetzt an das Passwort gebunden).
- **Einstellungen → Profil → Öffentliche Basis-URL** (nur als Admin sichtbar) eintragen (z. B. `https://dns.example.com`), sonst werden keine Passwort-Reset-Mails mehr verschickt. Alternativ `WEBAUTHN_ORIGIN` in der `.env` setzen. Neuinstallationen setzen den Wert beim Setup automatisch.
- Ist `WEBAUTHN_RP_ID` auf eine übergeordnete Domain gesetzt (z. B. `example.com` bei Panel auf `dns.example.com`), muss jetzt `WEBAUTHN_ORIGIN=https://dns.example.com` gesetzt sein.
- Passkeys verlangen jetzt PIN oder Biometrie (User-Verification). Sicherheitsschlüssel ohne PIN funktionieren nicht mehr als Passkey; Passwort-Login (mit TOTP) bleibt für diese Nutzer möglich.
- Hinter einem Reverse-Proxy `TRUST_PROXY_HEADERS=true` setzen und den `Host`-Header durchreichen (`proxy_set_header Host $host`), sonst greift das Login-Rate-Limit für alle Nutzer gemeinsam bzw. der CSRF-Schutz lehnt Anfragen ab.

**Behoben (Sicherheit)**

- DNSSEC: Der Einzel-Key-Endpunkt lieferte den privaten Zonenschlüssel auch an Nutzer mit Nur-Lese-Recht aus. `privatekey` wird jetzt nie mehr ausgegeben, der Endpunkt verlangt Schreibrecht.
- Sessions und Passwort-Reset-Links sind an den aktuellen Passwort-Hash gebunden: Passwortwechsel oder Reset invalidiert alle bestehenden Sessions, ein Reset-Link funktioniert nur einmal.
- Reset-Links werden nicht mehr aus dem `Host`-Header der Anfrage gebaut, sondern nur aus der konfigurierten App-Basis-URL (Einstellungen → Profil → Öffentliche Basis-URL, beim Setup automatisch gesetzt) bzw. `WEBAUTHN_ORIGIN`.
- E-Mail-Adressen werden validiert (genau eine Adresse), der SMTP-Versand geht nur an diese Adresse, STARTTLS/SSL prüfen Zertifikate, Nutzerwerte in Mail-Templates werden HTML-escaped.
- TOTP-Codes und WebAuthn-Challenges sind nur einmal gültig (Replay-Schutz). Passkeys verlangen User-Verification (PIN/Biometrie), die Origin-Prüfung akzeptiert nur noch konfigurierte Origins bzw. den exakten RP-Host.
- Passwort, E-Mail, TOTP, Passkeys und Panel-Tokens lassen sich nur noch aus einer Browser-Session verwalten, nicht mit einem Panel-API-Token.
- Hinter Reverse-Proxy: `TRUST_PROXY_HEADERS` wertet jetzt den vom eigenen Proxy angehängten `X-Forwarded-For`-Eintrag aus (neu: `TRUSTED_PROXY_HOPS`), validiert IPs und verhindert das Umgehen des Login-Rate-Limits. Das Rate-Limit legt bei Lese-Checks keine Einträge mehr an.
- Abhängigkeiten: `python-multipart` 0.0.32 (vier CVEs), Frontend-Pakete per `npm audit` bereinigt (vite, react-router, postcss).

**Behoben (Funktion)**

- Der Papierkorb in der Record-Tabelle löscht nur noch den geklickten Wert, nicht mehr das komplette RRset (z. B. alle MX- oder TXT-Werte). Audit-Log und Webhook enthalten den gelöschten Inhalt.
- Der Bulk-Endpunkt `POST /records/{server}/{zone}/bulk` war durch die allgemeine Record-Route verdeckt und nie erreichbar.
- Fehlt `JWT_SECRET_KEY` in der `.env`, wird ein Schlüssel einmalig im internen Daten-Volume `backend_data` abgelegt und wiederverwendet (vorher: bei jedem Neustart neue Sessions). Dotfiles werden aus `/uploads` nie ausgeliefert.
- Content-Security-Policy (neu, standardmäßig aktiv) lässt Swagger/ReDoc, externe Logo-URLs und alle Captcha-Provider zu.
- CSRF-Schutz für Cookie-Sessions: zustandsändernde API-Aufrufe müssen von der eigenen Seite kommen (`Sec-Fetch-Site`/`Origin`), Bearer-Token-Aufrufe sind davon unberührt.
- Webhooks verbinden sich zur geprüften IP (kein DNS-Rebinding mehr), CGNAT-/NAT64-Bereiche werden geblockt.
- Audit-Log deckt jetzt auch Logins (Erfolg/Fehlschlag mit IP), Benutzer-, Rollen- und Zonenrechte-Änderungen, Passwort-/2FA-/Passkey-/Token-Aktionen sowie Server-, SMTP- und ACME-Token-Änderungen ab. Fehler-Einträge gehen nicht mehr durch das Rollback verloren.
- Zonenrechte werden beim Löschen einer Zone mit entfernt; `kind`, `masters` und `account` einer Zone dürfen nur Admins ändern.
- PowerDNS-Validierungsfehler (422) werden als Fehler gemeldet statt als „Zone fehlt“ übersprungen; Zonen-Import legt die Zone auf jedem schreibbaren Server an; Fan-out-Teilfehler werden in der Oberfläche angezeigt.
- Ein deaktivierter, aus `PDNS_SERVERS` importierter Server führt beim Neustart nicht mehr in eine Crash-Schleife.
- Zeitstempel kommen mit UTC-Offset, die Oberfläche zeigt Audit-Log, letzten Login und Token-Nutzung damit in korrekter Ortszeit.
- Mailversand und SMTP-Test blockieren den Server nicht mehr.
- Skripte: `install.sh` sichert eine vorhandene `.env`, bevor ein Ordner überschrieben wird; `update.sh` gibt dem Uploads-Volume den App-Benutzer.
- Abhängigkeiten aktualisiert (fastapi 0.141, uvicorn 0.53, sqlalchemy 2.0.52, pydantic 2.13.5, pydantic-settings 2.15, cryptography 50), `.dockerignore` ergänzt, tote Dateien (`test.py`, `Dockerfile.simple`) entfernt.
- Doku: korrekter Clone-Ordner, funktionierender Installations-One-Liner, Reverse-Proxy-Hinweise zu `TRUST_PROXY_HEADERS` und Port-Bindung, SECURITY.md aktualisiert, `docs/PANEL-API.md` an die tatsächliche API angepasst.
- Die Laufzeit des Session-Tokens folgt jetzt `AUTH_COOKIE_MAX_AGE` (vorher lief das Token nach 24 h ab, obwohl der Cookie 30 Tage galt).

**Betrieb, Skripte**

- Port-Bindung ohne Eingriff in die `compose.yaml`: `BIND_ADDR` (z. B. `127.0.0.1` hinter einem Reverse-Proxy) und `HOST_PORT` kommen aus der `.env`; `update.sh` warnt vor `git checkout`, wenn versionierte Dateien lokal geändert wurden. `.env.example` lässt die DB-Passwörter leer, damit der Compose-Schutz greift.
- `setup.sh` fragt kein SMTP mehr ab – die Werte landeten in der `.env`, wurden aber nie ausgewertet; SMTP wird im Panel unter Einstellungen → E-Mail (SMTP) konfiguriert. Der Wizard schreibt jetzt `TRUST_PROXY_HEADERS`/`TRUSTED_PROXY_HOPS` (Ja bei der HTTPS-Frage → `true`), akzeptiert `j`/`y`, hat einen Default für den Admin-Modus und nennt bei festem Passwort den Benutzernamen `admin`.
- `install.sh` nutzt `sudo` auch für `docker inspect`, fasst nach einem Tarball-Download kein übergeordnetes Fremd-Git-Repo mehr an und nennt am Ende den passenden Login-Weg; `update.sh` übergibt das DB-Passwort für den Dump per `MYSQL_PWD` statt als Argument.

### v2.4.0

Passwortlose Anmeldung mit **Passkeys / WebAuthn**. Kein Schema-Bruch – `./update.sh` reicht (eine neue Tabelle `webauthn_credentials` und eine Spalte werden automatisch angelegt, bestehende Logins bleiben unverändert).

**Passkeys (FIDO2 / WebAuthn)**

- **„Mit Passkey anmelden" auf der Login-Seite** – ein Klick, dann Fingerabdruck/Gesicht/PIN oder Sicherheitsschlüssel. Funktioniert usernameless (discoverable credentials), es muss also kein Benutzername getippt werden.
- **Verwaltung unter Einstellungen → API & Sicherheit** – beliebig viele Passkeys pro Konto anlegen, benennen (z. B. „iPhone", „YubiKey") und einzeln entfernen.
- **Sicher & standardkonform:** Server speichert nur den öffentlichen Schlüssel; der private Schlüssel verlässt das Gerät nie. Phishing-resistent, an die Domain gebunden. Backend `py_webauthn`, Frontend `@simplewebauthn/browser`.
- **Stateless-Challenges:** kurzlebige, signierte Challenge-Tokens (gleiches Muster wie der 2FA-Pending-Token) – kein zusätzlicher Server-State.
- **Rate-Limiting** greift auch beim Passkey-Login. Ein Passkey gilt als starke Multi-Faktor-Anmeldung (Besitz des Geräts + Biometrie/PIN), daher entfällt dabei die zusätzliche TOTP-Abfrage. Der klassische Passwort-Login inklusive TOTP-2FA bleibt unverändert.
- **Domain-Erkennung automatisch** (localhost wie Produktiv-Domain). Für Produktion per `WEBAUTHN_RP_ID` (ohne Schema/Port) fixierbar – siehe `.env.example`. Passkeys benötigen HTTPS (Ausnahme: `http://localhost` zum Testen).

### v2.3.8

Branding-Rename und Härtung der Installations-/Update-Skripte. **Kein Schema-Bruch, keine technischen Identifier geändert** – `./update.sh` reicht. Bestehende Installationen behalten Datenbank, Container, Tokens, Webhook-Header und Cookies unverändert.

**Branding**

- Anzeigename überall „**PDNS Manager**" (vorher „DNS Manager"). Repo umbenannt zu [`29barra29/PowerDNS-PDNS-MANAGER`](https://github.com/29barra29/PowerDNS-PDNS-MANAGER) – alle Skripte, Docs, Locales (en/de/sr/hr/bs/hu, je 770 Keys), README-Badges und E-Mail-Templates ziehen mit.
- Bewusst **nicht** umbenannt (würde existierende Installationen brechen): DB-Name `dns_manager`, Container `dns-manager-api`/`dns-manager-db`, Token-Prefixes `dnsmgr_*`, Webhook-Header `X-DNS-Manager-Signature`, Cookie-Namen.

**install.sh**

- **Tarball-Fallback pinnt jetzt das neueste Release-Tag** statt blind `main` zu ziehen (vorher landeten Tarball-User auf instabilem main). API-Lookup bei `api.github.com/repos/.../releases/latest`, Fallback mit klarer Warnung.
- **Port-Check mit Fallback-Kette** `lsof → ss → netstat` – funktioniert auch auf Minimal-Distros ohne `lsof`.
- **`openssl`-Verfügbarkeit wird geprüft**, bevor sichere Passwörter generiert werden – sonst klare Fehlermeldung statt kryptischem Compose-Abbruch.
- **Aktive Healthcheck-Polling-Schleife** auf `GET /health` (max. 120 s) statt blindem `sleep 10` und reinem `docker ps`. Backend ist erst als „healthy" markiert, wenn der Endpoint wirklich antwortet (DB-Init / Migrationen können dauern).
- **Generischere Container-Prüfung** via `compose ps -q <service>` + `docker inspect`, nicht mehr von festen Container-Namen abhängig.
- Default-Install-Pfad: `./pdns-manager` (vorher `./dns-manager`) – betrifft nur Neu-Installationen.

**setup.sh**

- **Zeitgestempeltes `.env`-Backup** (`.env.backup.<YYYYMMDD-HHMMSS>`), kein Überschreiben älterer Backups mehr.
- **Sprach-Prompt** im Standalone-Aufruf (vorher hartkodiert „de").
- **Atomisches Schreiben** in `.env.tmp` → `mv .env`, dazu `trap` für Cleanup bei Ctrl-C – keine halbfertigen `.env`-Dateien mehr.
- **`WEBHOOK_ALLOW_PRIVATE_URLS=false`** wird mit erklärendem Kommentar in die `.env` geschrieben.

**update.sh**

- **`--no-cache` nur noch bei tatsächlichem Versionswechsel** oder explizitem `--rebuild`-Flag. Spart 3-5 min bei Patch-Updates ohne Dependency-Änderung.
- **DB-Backup-Frage vor jedem Update** (überspringbar mit `--no-backup`). Schreibt `backup_<version>_<ts>.sql` via `mariadb-dump --single-transaction` (ältere Images: `mysqldump`) direkt in den Repo-Ordner.
- **Major-Version-Sprung wird gemeldet** mit roter Warn-Box und aktiver Bestätigung – verhindert versehentliche Migrationen ohne Changelog-Lektüre.
- **Generische Compose-Statusliste** statt hartkodiertem `name=dns-manager`-Filter.
- `git fetch` bewusst **ohne `--prune-tags`** – lokale Maintainer-Tags überleben.
- Neue Flags: `--rebuild`, `--no-backup`, `--skip-fetch`, `--help`.

**Dokumentation**

- `INSTALL.md`, `CONTRIBUTING.md`, `SECURITY.md`, `docs/PANEL-API.md`, `frontend/README.md` durchgehend auf neuen Namen / neue Repo-URL umgestellt.

<!-- i18n-skip-end -->

---

## Mitwirken

PRs sind willkommen, bei größeren Sachen vorher gerne ein Issue. Ablauf, Tests und PR-Checkliste stehen in [CONTRIBUTING.md](CONTRIBUTING.md), der Aufbau des Frontends in [frontend/README.md](frontend/README.md).

### Eine neue Sprache beisteuern

Aktuell drin: Deutsch, Englisch, Serbisch, Kroatisch, Bosnisch, Ungarisch. Weitere kommen gerne als PR – Ablauf:

1. `frontend/src/locales/en.json` als Vorlage kopieren, z. B. zu `it.json`, und alle Werte übersetzen (Keys nicht anfassen, Platzhalter wie `{{count}}` übernehmen, Pluralformen laut `Intl.PluralRules` der Sprache).
2. In `frontend/src/i18n.js` einen Eintrag in `LANGUAGES` (Code, Label, Flag-Emoji) ergänzen – die Datei wird automatisch nachgeladen.
3. Damit die Sprache im Profil gespeichert werden kann, den Code in `PROFILE_LANGUAGES` in `backend/app/routers/auth.py` ergänzen.
4. Für E-Mails den Code in `SUPPORTED_LANGS` in `backend/app/services/email_templates.py` aufnehmen und in jeder Texttabelle der Datei einen Eintrag ergänzen.
5. Für Meldungen des Servers den Code in `LANGUAGES` in `backend/app/i18n/core.py` aufnehmen und die Kataloge unter `backend/app/i18n/catalog/` ergänzen. Fehlt eine Übersetzung, erscheint der englische Text.
6. `cd frontend && npm run check:locales -- --strict` und im Ordner `backend` `pytest tests/test_i18n_messages.py` müssen ohne Fehler durchlaufen, dann PR aufmachen.

### Übersetzungen pflegen

`frontend/src/locales/en.json` ist die Referenz; alle sechs Sprachdateien haben dieselben Keys. Neue oder geänderte Texte kommen nicht direkt in die Sprachdateien, sondern als **Fragment** je Sprache nach `frontend/src/locales/fragments/<name>.<sprache>.json` (Format und Regeln: [frontend/src/locales/fragments/README.md](frontend/src/locales/fragments/README.md)). Deutsch und Englisch von Hand, die übrigen Sprachen übersetzt – nicht aus dem Englischen kopiert.

```bash
cd frontend
node scripts/merge-locale-fragments.mjs --check     # Fragmente auf Konflikte prüfen, schreibt nichts
node scripts/check-locales.mjs --with-fragments     # Regeln auf dem zusammengeführten Stand prüfen
```

Im Pull Request reichen die Fragmente. Vor dem Release übernimmt `npm run merge:locales` sie in die Sprachdateien und löscht sie; danach muss `npm run check:locales -- --strict` (wie in der CI) fehlerfrei sein.

Die Prüfung meldet fehlende Keys und Pluralformen, abweichende Platzhalter, leere Werte, unbekannte Keys im Code und Werte, die unverändert aus dem Englischen stammen (Ausnahmen mit Begründung in `frontend/scripts/locale-allowlist.d/`). Fehlt zur Laufzeit trotzdem ein Key, zeigt die Oberfläche den englischen Text.

### Versionspflege (für Maintainer)

Die App-Version steht **ausschließlich** in der Datei `VERSION` im Projektroot. Backend, API und UI lesen sie von dort. Vor einem Release:

```bash
echo "X.Y.Z" > VERSION                     # neue Version, z. B. 3.0.1
./scripts/update-readme-from-version.sh   # Badge und git-checkout-Beispiel in README und INSTALL (beide Sprachen)
```

Der Changelog steht nur in dieser Datei, eine Übersicht je Release mit englischer Zusammenfassung unter `docs/release-notes/<version>/INDEX.md` (zuletzt [3.0.2](docs/release-notes/3.0.2/INDEX.md)). Änderungen an README und INSTALL gehören in beide Sprachfassungen; `scripts/e2e/static-checks.sh` prüft, ob Gliederung, Befehle und Links zusammenpassen.

### Lokale Entwicklung ohne Docker

```bash
# Backend (braucht eine erreichbare MariaDB, DATABASE_URL setzen)
cd backend
pip install -r requirements.lock
DATABASE_URL='mysql+aiomysql://user:pass@localhost:3306/dns_manager' uvicorn app.main:app --reload --port 5380

# Frontend (in zweitem Terminal) – Vite auf http://localhost:3000, /api geht an localhost:5380
cd frontend
npm install
npm run dev
```

Tests und Prüfungen: siehe [CONTRIBUTING.md](CONTRIBUTING.md#tests-und-prüfungen).

---

## Lizenz

MIT – also nutzbar wie es passt, auch in Firmenkontext. Mitgelieferte Abhängigkeiten behalten ihre eigenen Lizenzen (siehe [Abhängigkeiten & Lizenzen](#abhängigkeiten--lizenzen)).

## Credits

Gebaut von [29barra29](https://github.com/29barra29). Teilweise mit KI-Unterstützung entwickelt – wer Bugs findet oder Verbesserungen sieht: Issue oder PR auf.
