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

Dieses README gibt den Schnellüberblick (Installation, Stack, Troubleshooting, Neuerungen der aktuellen Version). Installation und Betrieb im Detail – Umgebungsvariablen, Reverse-Proxy, Schlüssel für die verschlüsselten Geheimnisse, Backup und das Upgrade auf 3.0 – stehen in [INSTALL.md](INSTALL.md), die API für Skripte in [docs/PANEL-API.md](docs/PANEL-API.md). Anleitungen zu einzelnen Funktionen werden auf der Doku-Seite gepflegt.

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

> **Von 2.x auf 3.0:** Vor dem Update [INSTALL.md → Upgrade von 2.x auf 3.0](INSTALL.md#upgrade-von-2x-auf-30) und
> „Vor dem Update lesen“ im [Changelog zu 3.0.0](https://pdns-manager.gemtecgames.com/docs/changelog/v3.0.0/) lesen.
> 3.0 verschlüsselt die gespeicherten Geheimnisse; den Schlüssel getrennt vom Datenbank-Backup sichern. Den Datenbank-Dump vorher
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

Hier steht nur die aktuelle Version. Alle früheren Versionen: [Changelog auf der Doku-Seite](https://pdns-manager.gemtecgames.com/docs/changelog/) und [GitHub Releases](https://github.com/29barra29/PowerDNS-PDNS-MANAGER/releases).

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

Der Changelog in dieser Datei enthält **nur die aktuelle Version**: Beim nächsten Release ersetzt der neue Eintrag den alten. Alle Versionen stehen im [Changelog auf der Doku-Seite](https://pdns-manager.gemtecgames.com/docs/changelog/) – dort zuerst eintragen, dann hier ersetzen, und Links auf den alten Eintrag (`docs/release-notes/<version>/INDEX.md`) dorthin umstellen. Eine Übersicht je Release mit englischer Zusammenfassung unter `docs/release-notes/<version>/INDEX.md` (zuletzt [3.0.2](docs/release-notes/3.0.2/INDEX.md)). Änderungen an README und INSTALL gehören in beide Sprachfassungen; `scripts/e2e/static-checks.sh` prüft, ob Gliederung, Befehle und Links zusammenpassen.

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
