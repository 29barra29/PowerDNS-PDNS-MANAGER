# Security Policy / Sicherheitsrichtlinie

---

## English

### Supported Versions

Security fixes are provided for the current release line (v3.0.x). The previous line v2.4.x receives security
fixes only, until 31 January 2027; after that it is no longer supported. Older versions receive no fixes. Please
update to the latest version before reporting.

| Version | Supported                                         |
| ------- | ------------------------------------------------- |
| v3.0.x  | :white_check_mark:                                |
| v2.4.x  | :warning: security fixes only, until 2027-01-31   |
| v2.3.x  | :x:                                               |
| v2.2.x  | :x:                                               |
| v2.1.x  | :x:                                               |
| v2.0.x  | :x:                                               |
| < 2.0   | :x:                                               |

Upgrading from 2.x to 3.0 is a major upgrade (secrets are encrypted at rest, downgrade only with a prior dump or
`prepare-downgrade`): read [INSTALL.en.md → Upgrading from 2.x to 3.0](INSTALL.en.md#upgrading-from-2x-to-30) first.

### Reporting a Vulnerability

Please do **not** report security vulnerabilities through public GitHub issues.

**How to report:** Go to the **Security** tab of this repository → click **Report a vulnerability**. Your report will be sent to the maintainers privately. We will respond as soon as possible, usually within 48 hours.


Please include the following information in your report:
* The version of PDNS Manager you are using
* Steps to reproduce the vulnerability
* What you expected to happen
* What actually happened

We take security issues very seriously and will work with you to understand and resolve the issue as quickly as possible.

### Secrets at rest (since 3.0)

* Reversibly stored secrets are encrypted in the database (Fernet, prefix `enc:v1:`): PowerDNS API keys, webhook
  secrets **and webhook URLs**, TOTP secrets, the SMTP password, the captcha secret, OIDC/LDAP secrets and the
  Prometheus scrape token. A database dump without the key does not reveal them.
* The key comes from `SECRET_ENCRYPTION_KEY` in the `.env`, from `SECRET_ENCRYPTION_KEY_FILE`, or from
  `/app/data/.secret_key` in the `backend_data` volume (created on first start). **Back up the key separately from
  database dumps** – with the key, a dump reveals the secrets; without it, they cannot be recovered. If the
  key is only in this volume, `./update.sh` stores a copy outside the stack directory
  (`${PDNSMGR_KEY_BACKUP_DIR:-$HOME/.pdnsmgr-keys}`, mode 0600); a key in the `.env` is not copied, so back up the
  `.env` as well.
* Passwords are stored as bcrypt hashes; panel, ACME and DynDNS tokens only as SHA-256 hashes (shown once on creation).
* Database dumps taken **before** the upgrade to 3.0 still contain the secrets in plain text – store them securely or
  delete them.
* Status and recovery: *Settings → Security* in the panel and `python -m app.cli.secrets` in the backend container;
  details in [INSTALL.en.md](INSTALL.en.md#secrets--keys).

### Hardening checklist

Run the panel behind a TLS reverse proxy with `AUTH_COOKIE_SECURE=true` and `TRUST_PROXY_HEADERS=true`, restrict
`/metrics` to the Prometheus server, limit API tokens to the required zones, read-only access and an expiry date, and
keep the encryption key and the `.env` in a separate backup. The full checklist is in
[INSTALL.en.md](INSTALL.en.md#security-checklist).

Port 5380 should not be public. Since 3.0.2, new installations bind it to `127.0.0.1`, so the panel can only be reached on
the server itself, through an SSH tunnel or through a reverse proxy. **Existing installations are not changed:** without
`BIND_ADDR` in the `.env`, the port stays open on all addresses, and host firewalls such as ufw or firewalld do not filter
ports published by Docker. Please set `BIND_ADDR`
([INSTALL.en.md → Reaching the panel](INSTALL.en.md#reaching-the-panel)).

The PowerDNS API sends its key unencrypted. Restrict it with `webserver-allow-from` and a firewall, and use a private
network, a VPN or HTTPS between the panel and PowerDNS.

---

## Deutsch

### Unterstützte Versionen

Sicherheitsupdates gibt es für die aktuelle Release-Linie (v3.0.x). Die vorherige Linie v2.4.x erhält nur noch
Sicherheitskorrekturen, und zwar bis zum 31.01.2027; danach wird sie nicht mehr unterstützt. Ältere Versionen erhalten
keine Korrekturen. Bitte vor einer Meldung auf die neueste Version aktualisieren.

| Version | Unterstützt                                         |
| ------- | --------------------------------------------------- |
| v3.0.x  | :white_check_mark:                                  |
| v2.4.x  | :warning: nur Sicherheitskorrekturen, bis 31.01.2027 |
| v2.3.x  | :x:                                                 |
| v2.2.x  | :x:                                                 |
| v2.1.x  | :x:                                                 |
| v2.0.x  | :x:                                                 |
| < 2.0   | :x:                                                 |

Das Update von 2.x auf 3.0 ist ein Major-Update (Geheimnisse werden verschlüsselt, ein Downgrade geht nur mit dem
Dump von vorher oder nach `prepare-downgrade`): vorher [INSTALL.md → Upgrade von 2.x auf 3.0](INSTALL.md#upgrade-von-2x-auf-30)
lesen.

### Sicherheitslücke melden

Bitte melde Sicherheitslücken **nicht** in öffentlichen GitHub-Issues.

**So meldest du:** Geh zum **Security**-Tab dieses Repositorys → klick auf **Report a vulnerability** (Sicherheitslücke melden). Deine Meldung geht vertraulich an die Maintainer. Wir melden uns in der Regel innerhalb von 48 Stunden.


Bitte gib in deiner Meldung an:
* Welche Version des PDNS Manager du verwendest
* Schritte zur Reproduktion der Lücke
* Was du erwartet hast
* Was tatsächlich passiert ist

Wir nehmen Sicherheitsfragen sehr ernst und arbeiten mit dir daran, das Problem schnell zu verstehen und zu beheben.

### Gespeicherte Geheimnisse (ab 3.0)

* Umkehrbar gespeicherte Geheimnisse liegen verschlüsselt in der Datenbank (Fernet, Präfix `enc:v1:`):
  PowerDNS-API-Keys, Webhook-Secrets **und Webhook-URLs**, 2FA-Geheimnisse, SMTP-Passwort, Captcha-Secret,
  OIDC-/LDAP-Secrets und der Prometheus-Scrape-Token. Ein Datenbank-Dump ohne den Schlüssel verrät sie nicht.
* Der Schlüssel kommt aus `SECRET_ENCRYPTION_KEY` in der `.env`, aus `SECRET_ENCRYPTION_KEY_FILE` oder aus
  `/app/data/.secret_key` im Volume `backend_data` (beim ersten Start erzeugt). **Den Schlüssel getrennt vom
  Datenbank-Dump sichern** – mit dem Schlüssel verrät ein Dump die Geheimnisse, ohne ihn sind sie nicht
  wiederherstellbar. Liegt der Schlüssel nur in diesem Volume, legt `./update.sh` eine Kopie außerhalb des
  Stack-Ordners ab (`${PDNSMGR_KEY_BACKUP_DIR:-$HOME/.pdnsmgr-keys}`, Rechte 0600); einen Schlüssel in der `.env`
  kopiert es nicht, dann die `.env` mitsichern.
* Passwörter liegen als bcrypt-Hash vor, Panel-, ACME- und DynDNS-Tokens nur als SHA-256-Hash (Klartext nur einmal beim
  Anlegen).
* Datenbank-Dumps von **vor** dem Update auf 3.0 enthalten die Geheimnisse noch im Klartext – sicher verwahren oder
  löschen.
* Status und Wiederherstellung: **Einstellungen → Sicherheit** im Panel und `python -m app.cli.secrets` im
  Backend-Container; Details in [INSTALL.md](INSTALL.md#geheimnisse--schlüssel).

### Härtung

Panel hinter einem Reverse-Proxy mit TLS, `AUTH_COOKIE_SECURE=true` und `TRUST_PROXY_HEADERS=true` betreiben,
`/metrics` nur für den Prometheus-Server freigeben, API-Tokens auf die nötigen Zonen, Leserecht und eine Laufzeit
beschränken, Schlüssel und `.env` in einem getrennten Backup aufbewahren. Die vollständige Checkliste steht in
[INSTALL.md](INSTALL.md#sicherheits-checkliste).

Port 5380 sollte nicht öffentlich sein. Neue Installationen binden ihn seit 3.0.2 an `127.0.0.1`; das Panel ist dann nur
auf dem Server selbst, über einen SSH-Tunnel oder über einen Reverse-Proxy erreichbar. **Bestehende Installationen ändern
sich nicht:** Ohne `BIND_ADDR` in der `.env` bleibt der Port auf allen Adressen offen, und Firewalls auf dem Host wie ufw
oder firewalld filtern von Docker veröffentlichte Ports nicht. Bitte `BIND_ADDR` setzen
([INSTALL.md → Panel erreichen](INSTALL.md#panel-erreichen)).

Die API von PowerDNS überträgt ihren Schlüssel unverschlüsselt. Beschränke sie mit `webserver-allow-from` und einer
Firewall, und nutze zwischen Panel und PowerDNS ein eigenes Netz, ein VPN oder HTTPS.
