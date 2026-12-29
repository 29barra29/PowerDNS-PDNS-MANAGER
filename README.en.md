# PDNS Manager

[Deutsch](README.md) | **English**

A self-hosted web panel for the **PowerDNS Authoritative Server**. It grew out of the wish to replace PowerDNS-Admin with something tidier on a current stack.

![License](https://img.shields.io/badge/license-MIT-blue.svg)
![Docker](https://img.shields.io/badge/docker-ready-brightgreen.svg)
![PowerDNS](https://img.shields.io/badge/PowerDNS-4.9%20%7C%205.0%20%7C%205.1-orange.svg)
![Version](https://img.shields.io/badge/version-v3.0.2-blue.svg)

---

## Demo

[![Overview: three PowerDNS servers with status, version and number of zones](docs/screenshots/dashboard.en.webp)](docs/screenshots/dashboard.en.webp)

*Overview with three PowerDNS servers. Click an image to see it in full size.*

| Records of a zone | History with before and after |
|---|---|
| [![Records of the zone example.com grouped by type: CNAME, MX, TXT and SRV with value, TTL and edit buttons](docs/screenshots/records.en.webp)](docs/screenshots/records.en.webp) | [!["History" tab: a changed A record with the old and the new value, the result per server and a button to roll it back](docs/screenshots/history.en.webp)](docs/screenshots/history.en.webp) |
| **DNSSEC** | **Propagation check** |
| [![DNSSEC section of a zone: algorithm, keys, rollover and the DS assistant for the registrar](docs/screenshots/dnssec.en.webp)](docs/screenshots/dnssec.en.webp) | [![Propagation check: serial and status on the panel servers, the authoritative name servers and public resolvers](docs/screenshots/propagation.en.webp)](docs/screenshots/propagation.en.webp) |

A video walkthrough (installation, connecting the first server, creating a zone with DNSSEC) will follow on YouTube. The link will be added here as soon as it is online. If you have questions in the meantime, just open an issue.

## Documentation

Detailed documentation, screenshots, setup guides, changelog & FAQ:
**[pdns-manager.gemtecgames.com](https://pdns-manager.gemtecgames.com/en/)**

This README gives a quick overview (installation, stack, troubleshooting). Installation and operation in detail – environment variables, reverse proxy, the key for the encrypted secrets, backups and the upgrade to 3.0 – are covered in [INSTALL.en.md](INSTALL.en.md), the API for scripts in [docs/PANEL-API.en.md](docs/PANEL-API.en.md). Guides for individual features are maintained on the documentation site.

---

## What it does

**DNS**
- **Manage several PowerDNS servers in parallel** (4.9, 5.0 and 5.1, also combined) – with a connection test, search across all servers (in parallel, with a notice if a server cannot be reached) and "Save: Yes/No" per server. Changes go to the server of the current view first and then to all other writable servers that have the zone; the response lists the result per server.
- **Zones + records** – A, AAAA, CNAME, MX, TXT, NS, SRV, CAA, PTR, TLSA, SSHFP and LUA with a form; ALIAS, DNAME, SVCB/HTTPS, LOC, NAPTR, SPF, OPENPGPKEY and the DNSSEC types as RDATA text with help texts. TTL from 60 seconds to 7 days, filters in the record table, records can be disabled. Umlauts and other special characters in record values stay readable, for names the panel suggests Punycode.
- **Bulk editor** – multi-selection (delete, set TTL, enable/disable) and a text editor in BIND format with three modes; a preview per RRset before every save, protection against changes made in the meantime.
- **Record history & rollback** – "History" tab per zone with before and after for each RRset; changes can be rolled back with a preview.
- **Zone import, export and NOTIFY** – import (with a preview) and export BIND zone files, NOTIFY to the secondaries at the push of a button.
- **DNSSEC** – enable it with options (CSK or KSK + ZSK, ECDSA, Ed25519/Ed448, RSA, NSEC or NSEC3), key management with safety rules, rollover assistant with DNSKEY and parent zone checks, DS assistant for the registrar; serial increase and NOTIFY for master zones.
- **Automatic reverse DNS** – PTR records are maintained when A/AAAA records change, in reverse zones that the panel manages; PTRs that belong to others are never overwritten.
- **LUA & geo records** – dynamic records (failover, weighted distribution, answers by country/continent/nearest server) with templates, live validation and a status display of the PowerDNS servers; an admin decides who may write them.
- **Propagation check** – compares serial and content between the panel servers and – once enabled – with the authoritative name servers and public resolvers.
- **Zone templates** – NS, SOA and default records, selectable when creating a zone.

**Users and security**
- **Users, roles and zone permissions** – admin and user, read-only or full access per zone; password reset (random password or link), reset 2FA/passkeys, "Revoke all access", forced password change.
- **Single sign-on** – OpenID Connect (e.g. Keycloak, Authentik, Microsoft Entra ID) and LDAP/Active Directory, optional roles from groups, automatic account creation only with restrictions; local emergency access for admins.
- **2FA (TOTP) and passkeys / WebAuthn** – passwordless sign-in with fingerprint, face or security key; the private key never leaves the device. For production it can be bound to the domain with `WEBAUTHN_RP_ID`.
- **Encrypted secrets** – PowerDNS API keys, webhook secrets and URLs, 2FA secrets, SMTP password, captcha and SSO secrets are stored encrypted in the database; status card under Settings → Security.
- **Audit log** – every relevant change with time, user, client IP and details; filters, detail view, CSV export and configurable retention.
- **Captcha** – optional on login, registration and password reset (Cloudflare Turnstile, hCaptcha, Google reCAPTCHA v2), verified on the server.

**Integrations**
- **API tokens for scripts** – with the permissions of the user, can be limited to zones, read-only access and an expiry date; admin functions only with explicit permission.
- **Webhooks** – events for records, zones, DNSSEC and DynDNS with HMAC signature, delivered from a queue with retries, delivery log and "Send test".
- **DynDNS** – routers (e.g. FRITZ!Box, ddclient, inadyn) update approved host names through `/nic/update` (dyndns2 compatible) with their own tokens that are limited to host names.
- **ACME / auto TLS** – tokens only for `_acme-challenge` TXT records in approved zones; ready-made certbot hook script (`scripts/certbot-dns-dnsmanager.sh`).
- **Monitoring** – Prometheus endpoint `/metrics` (with a scrape token) and `/health` for uptime checks.

**Interface**
- **SMTP and welcome mail** – password reset and notifications; welcome mail with placeholders (`{username}`, `{login_url}`, …), live preview and test sending.
- **Branding** – app name, tagline and logo; the logo is kept in the volume `backend_uploads` during updates.
- **Multilingual** – interface, server messages and emails in German, English, Serbian, Croatian, Bosnian and Hungarian; dates in the format of the chosen language. The language is saved in the profile. Installation and update speak German and English.
- **Works on mobile** – collapsible sidebar, tables scroll horizontally.

**Panel API & scripts:** the web interface uses the same REST API under `/api/v1`. Scripts authenticate with a **panel API token** in the header `Authorization: Bearer …` (Settings → API & security → "API tokens (panel)"). Settings and the management of tokens and webhooks only work with a browser sign-in. Endpoints, permissions, error formats, webhooks, DynDNS and metrics: [`docs/PANEL-API.en.md`](docs/PANEL-API.en.md). Optional: interactive API at `/docs` if `DOCS_ENABLED=true` is set.

## What it deliberately does not do

- No DHCP, no recursor, no tool for setting up slave DNS servers – this manages **authoritative zones**.
- No multi-tenancy (no separate "customers"). If you need that, PowerDNS-Admin or a commercial solution is a better fit.
- No built-in reverse proxy / no TLS – Caddy / nginx / Traefik / Cloudflare Tunnel in front of it does that.
- No management of the PowerDNS geoip backend (YAML zones cannot be reached through the HTTP API) – geo answers are available through LUA records.
- No automatic synchronization between PowerDNS servers with separate databases; the propagation check shows differences.

---

## Installation

### Requirements

- Docker with the Compose plugin (`docker compose`), plus `git`, `openssl` and `curl` or `wget`.
- PowerDNS Authoritative **4.9, 5.0 or 5.1** with the HTTP API enabled. 5.1, from 5.1.8 on, is recommended. 4.9 only receives critical fixes, support ends with the release of PowerDNS 5.2 ([dates](https://doc.powerdns.com/authoritative/appendices/EOL.html)).
- Port `5380` free. Port and address are stored as `HOST_PORT` and `BIND_ADDR` in `.env` (do not edit `compose.yaml` itself, otherwise `update.sh` fails at `git checkout`).

MariaDB 11 is included; your own database has to be MariaDB 10.6 or newer, or MySQL 8.0 or newer. Details: [INSTALL.en.md](INSTALL.en.md#requirements).

### Option A – One-liner

Fetches the latest release, asks a few questions (in English or German), creates a complete `.env`, starts the containers and finally shows how to reach the panel:

```bash
curl -sSLO https://raw.githubusercontent.com/29barra29/PowerDNS-PDNS-MANAGER/main/install.sh && bash install.sh
```

### Option B – Clone and setup wizard

Same result, just without the download wrapper:

```bash
git clone https://github.com/29barra29/PowerDNS-PDNS-MANAGER.git
cd PowerDNS-PDNS-MANAGER
./setup.sh
docker compose up -d
./setup.sh --print-access      # shows how to reach the panel
```

### Option C – Manually

If you do not like wizards and want to set all variables yourself:

```bash
git clone https://github.com/29barra29/PowerDNS-PDNS-MANAGER.git
cd PowerDNS-PDNS-MANAGER
cp .env.example .env
# REQUIRED: fill in DB_ROOT_PASSWORD and DB_PASSWORD (e.g. openssl rand -base64 32),
# otherwise compose stops with an error message on purpose.
# RECOMMENDED: set JWT_SECRET_KEY (openssl rand -hex 64) and SECRET_ENCRYPTION_KEY
# (openssl rand -base64 32 | tr '+/' '-_'). If they are missing, the backend creates the
# keys once in the volume backend_data.
# FIRST ADMIN IN THE BROWSER: ENABLE_REGISTRATION=true
# LANGUAGE: DEFAULT_LANGUAGE=en
nano .env
chmod 600 .env
docker compose up -d
```

[INSTALL.en.md](INSTALL.en.md#environment-variables) explains all variables.

### Reaching the panel

New installations can only be reached on the server itself (`BIND_ADDR=127.0.0.1`), not at the IP address of the server. How to get there:

- **From your computer through an SSH tunnel:** keep the window open and open http://localhost:5380 there.
  ```bash
  ssh -L 5380:127.0.0.1:5380 <user>@<server>
  ```
- **LAN or VPN:** set `BIND_ADDR` in `.env` to the address of the server in that network, then run `docker compose up -d`.
- **Reverse proxy with HTTPS** (recommended for permanent operation): the target is `http://127.0.0.1:5380`, for a proxy in a Docker container `http://dns-manager-api:8000` through a shared Docker network. Examples for Caddy, nginx, Traefik and Cloudflare Tunnel: [INSTALL.en.md](INSTALL.en.md#https-with-a-reverse-proxy).

`./setup.sh --print-access` shows at any time what applies to your installation; all options in detail: [INSTALL.en.md → Reaching the panel](INSTALL.en.md#reaching-the-panel).

### First login

1. Open the panel in the browser (see above).
2. If `ENABLE_REGISTRATION=true` is set in `.env` (the suggestion of `setup.sh`), the setup wizard appears. The first user you create automatically becomes admin, after that registration switches itself off.
3. If the setup set a fixed admin password, the username is `admin`. If no password was set at all, the backend creates one on the first start and stores it in the container at `/app/.initial-admin-password`:
   ```bash
   docker compose exec backend cat /app/.initial-admin-password
   ```

### Adding a PowerDNS server

This is done directly in the panel: **Settings → DNS servers → Add server**, enter name, URL (e.g. `http://192.0.2.53:8081`) and API key, press **Test connection**, save. Several servers at the same time are no problem.

For this to work, PowerDNS has to provide the HTTP API. Minimum configuration in `/etc/powerdns/pdns.conf`:

```ini
api=yes
api-key=your-secure-api-key
webserver=yes
webserver-address=0.0.0.0
webserver-port=8081
webserver-allow-from=127.0.0.1,192.0.2.0/24   # address(es) the panel connects from
```

Then run `sudo systemctl restart pdns`. Three things that often cost time (details in [INSTALL.en.md → Connecting PowerDNS](INSTALL.en.md#connecting-powerdns)):

- **PowerDNS on the same server:** do not enter `localhost` in the panel but the address of the server, and add the Docker network to `webserver-allow-from` (usually `172.16.0.0/12`).
- **LUA and geo records:** `enable-lua-records=yes`, from PowerDNS 5.1 on also `enable-lua-record-updates=yes`, on the secondaries as well. Add the second line **only from 5.1 on**, older versions fail to start if it is set. Restart PowerDNS afterwards.
- **Before upgrading to PowerDNS 5.1:** use `sudo pdnsutil check-all-zones` to look for records that PowerDNS cannot read ([checklist](INSTALL.en.md#before-upgrading-powerdns-to-51)).

---

## Updates

> **From 2.x to 3.0:** before the update, read [INSTALL.en.md → Upgrading from 2.x to 3.0](INSTALL.en.md#upgrading-from-2x-to-30)
> and "Read before updating" in the [changelog for 3.0.0](https://pdns-manager.gemtecgames.com/en/docs/changelog/v3.0.0/).
> 3.0 encrypts the stored secrets; back up the key separately from the database. Create the database dump
> [by hand](INSTALL.en.md#before-the-update) beforehand: the old update script cannot do it.

If the project was installed with `git clone` (so with `install.sh` or option B), this is enough:

```bash
cd /path/to/PowerDNS-PDNS-MANAGER
./update.sh
```

`update.sh` does the following, in this order:

1. `git fetch` with tags and switch to the latest `v*` tag (or `git pull` if `main` is checked out). For a major version change, a warning box asks for confirmation.
2. Offer to create a database dump (`backup_<version>_<timestamp>.sql`, mode 0600). If it fails, the script only continues after asking.
3. `docker compose build backend` (without cache if the version changed), correct the permissions of the volumes, `up -d`, wait up to 120 seconds for the backend – if the start is aborted, it shows the last log lines.
4. If the key for the secrets is only in the Docker volume, it stores a copy in `~/.pdnsmgr-keys` (or `PDNSMGR_KEY_BACKUP_DIR`).

Database, `.env` and logo are not touched. Options: `--rebuild`, `--no-backup`, `--skip-fetch`, `--no-key-backup`, `--backup-key-only` (only back up the key), `--lang de|en`, `--help`. Without `--lang`, `DEFAULT_LANGUAGE` from `.env` applies, otherwise German.

Switching to a specific version manually (create a dump first, see [INSTALL.en.md](INSTALL.en.md#backup--restore)):

```bash
cd PowerDNS-PDNS-MANAGER
git fetch origin --tags --force --prune
git checkout v3.0.2              # or: git checkout main && git pull
docker compose build --no-cache backend
docker compose up -d
```

---

## Security

What happens automatically:

- New installations open the port only on `127.0.0.1`. Existing ones stay as they are.
- `setup.sh`/`install.sh` create the database passwords, `JWT_SECRET_KEY` and `SECRET_ENCRYPTION_KEY`; `.env` gets `chmod 600`. If the keys are missing (e.g. with option C), the backend creates them once in the volume `backend_data`.
- Stored secrets are encrypted in the database (Fernet, `enc:v1:`); passwords as bcrypt hashes (`pwdlib`), API, ACME and DynDNS tokens only as SHA-256 hashes.
- Failed logins are counted per IP and per username (5 failed attempts for a name within 15 minutes lock it); 2FA codes and passkey challenges are only valid once.
- Changes made in the browser have to come from the panel's own pages (CSRF protection); a Content Security Policy is active by default, the font is served locally.
- Webhook targets in private networks are blocked (SSRF protection), requests are sent to the verified IP.
- `/docs` is off (`DOCS_ENABLED=false`), `/metrics` is off without a scrape token, `/health` shows details only from within the container itself.
- Passwords and tokens in URL parameters are masked in the access log.

What you should still do yourself:

- Change the admin password after the first login.
- **Back up the key for the secrets** – separately from the database dump (see [INSTALL.en.md → Secrets & keys](INSTALL.en.md#secrets--keys)).
- Put a reverse proxy with TLS in front. As soon as HTTPS is running, set `AUTH_COOKIE_SECURE=true` and `TRUST_PROXY_HEADERS=true` in `.env` and run `docker compose up -d` once. Without `TRUST_PROXY_HEADERS`, all users share one login lock and DynDNS cannot detect the IP of the router.
- **Existing installations:** if `BIND_ADDR` is missing in `.env`, port `5380` is open on all addresses, and a host firewall does not apply to Docker ports. Set `BIND_ADDR=127.0.0.1` if the reverse proxy runs on the same server ([other cases](INSTALL.en.md#existing-installations)).
- Turn on self-registration (**Settings → Profile → Allow registration**, off by default) only if you need it. `ENABLE_REGISTRATION` in `.env` only concerns the first admin.
- Limit API tokens to zones, read-only access and an expiry date; allow `/metrics` in the proxy only for Prometheus.
- Optionally Fail2Ban on the reverse proxy logs.

Examples for nginx and Caddy (including `/metrics` and DynDNS), Traefik and Cloudflare Tunnel are in [INSTALL.en.md](INSTALL.en.md#https-with-a-reverse-proxy). Please do not report security issues publicly, but as described in [SECURITY.md](SECURITY.md).

---

## Stack

| Component | What runs here |
|---|---|
| Frontend | React 19 + Vite 8 (Rolldown) + Tailwind CSS 4 + i18next 26; font Inter served locally (`@fontsource-variable/inter`) |
| Backend | Python 3.12 + FastAPI 0.141 + SQLAlchemy 2 (async) + Pydantic 2.13 |
| Database | MariaDB 11 (async driver `aiomysql`); external from MariaDB 10.6 / MySQL 8.0 |
| Auth | JWT in an HttpOnly cookie, hashing with `pwdlib` + bcrypt, TOTP (`pyotp`), passkeys (`webauthn`), SSO: OIDC (`authlib`, `joserfc`) and LDAP (`ldap3`) |
| Secrets | Fernet encryption with `cryptography` |
| DNS | PowerDNS Authoritative 4.9, 5.0 and 5.1 (through the HTTP API), DNS queries and parsers with `dnspython` |
| Monitoring | `prometheus_client` |
| Container | Docker Compose, multi-stage build, the backend runs as non-root |

### Dependencies & licenses

PDNS Manager is released under the MIT license. The complete, pinned list of Python packages is in `backend/requirements.lock`, the one of the frontend packages in `frontend/package-lock.json`. Added with 3.0 (as of 3.0.2):

| Package | Version | License | Purpose |
|---|---|---|---|
| Authlib | 1.9.12 | BSD-3-Clause | OIDC sign-in |
| joserfc | 1.8.0 | BSD-3-Clause | verification of ID tokens (OIDC), signature of the panel tokens |
| ldap3 | 2.9.1 | LGPL-3.0 | LDAP/Active Directory |
| prometheus_client | 0.26.0 | Apache-2.0 AND BSD-2-Clause | Prometheus metrics |
| cryptography | 50.0.1 | Apache-2.0 OR BSD-3-Clause | encryption of the secrets |
| @fontsource-variable/inter | 5.3.0 | OFL-1.1 | locally served font (instead of Google Fonts) |

**Note on ldap3 (LGPL-3.0):** `ldap3` is used unmodified as a separate library and installed into the Docker image as a Python package. The source code of the library is publicly available (PyPI and project repository); if you want to replace it with another version that has a compatible interface, adjust `backend/requirements.lock` and rebuild the image. The LGPL only applies to `ldap3` itself, not to PDNS Manager.

---

## Project structure (rough)

```
PowerDNS-PDNS-MANAGER/
├── VERSION                # the only place that holds the app version
├── compose.yaml           # stack definition (do not edit – your own changes go into compose.override.yaml)
├── .env.example           # template – becomes .env (not in Git)
├── install.sh / setup.sh / update.sh   # German and English
├── docs/                  # PANEL-API (German and English), release notes, screenshots
├── scripts/               # certbot hook, README version sync, locale tools, E2E and UI tests (scripts/e2e)
├── backend/               # FastAPI app, tests, Dockerfile
└── frontend/              # React app (served as static files by the backend image)
```

---

## Troubleshooting

More detail in [INSTALL.en.md → Troubleshooting](INSTALL.en.md#troubleshooting).

### Browser reports "connection refused" at `http://<server-ip>:5380`

New installations can only be reached on the server itself. `./setup.sh --print-access` shows the way, e.g. through an SSH tunnel (see [Reaching the panel](#reaching-the-panel)).

### Compose reports "DB_PASSWORD fehlt in der .env / is missing in .env – ./setup.sh"

Without passwords the database is not initialized. Solution:

```bash
./setup.sh                          # creates a complete .env
# or manually: cp .env.example .env and enter the passwords
docker compose up -d
```

### Backend does not start: "Start abgebrochen – …" / "Start aborted – …"

The backend aborts the start if the key for the secrets is missing or does not match (`KEY_MISSING`, `KEY_MISMATCH` …) or if the database schema could not be migrated. The log lines (`docker compose logs backend`) name the cause and what you can do, in German and English; table of the codes in [INSTALL.en.md](INSTALL.en.md#start-aborted).

### Red notice: stored secrets cannot be decrypted

Settings → Security lists the affected values with a shortcut to enter them again. PowerDNS servers with an unreadable API key are not loaded – compare the zones after entering the key again.

### LUA records cannot be changed (PowerDNS 5.1)

`enable-lua-record-updates=yes` is missing in `pdns.conf` (only add it from PowerDNS 5.1 on), or PowerDNS was not restarted afterwards. See [INSTALL.en.md → LUA records](INSTALL.en.md#lua-records).

### Webhook does not arrive

Settings → API & security → Webhooks → **Delivery log** shows status, HTTP code and error code for each attempt.

### Backend log says that JWT_SECRET_KEY is not set

Add the key, then restart:

```bash
echo "JWT_SECRET_KEY=$(openssl rand -hex 64)" >> .env
docker compose up -d
```

Note: changing the value again later signs out all existing sessions.

### Containers do not start / hang

```bash
docker compose logs -f
docker compose down
docker compose up -d
```

On the very first start, MariaDB needs a few seconds until it is healthy. The backend waits automatically (through `depends_on: condition: service_healthy`).

### Admin password forgotten

Normal case: another admin resets it under **Users → Password & security**. If there is no other admin, use the console (replace `neues-passwort` with your new password):

```bash
docker compose exec backend python -c "
from app.core.database import async_session
from app.models.models import User
from app.core.auth import hash_password
import asyncio

async def reset():
    async with async_session() as db:
        admin = await db.get(User, 1)   # user ID 1 = first admin
        admin.hashed_password = hash_password('neues-passwort')
        await db.commit()
        print('Passwort zurueckgesetzt.')

asyncio.run(reset())
"
```

---

## What's new (changelog)

This section only covers the current version. All versions, in English: [changelog on the documentation site](https://pdns-manager.gemtecgames.com/en/docs/changelog/) and [GitHub Releases](https://github.com/29barra29/PowerDNS-PDNS-MANAGER/releases).

<!-- i18n-skip-start -->

The most important changes of 3.0.2, including what to do before the update: [release notes 3.0.2, English summary](docs/release-notes/3.0.2/INDEX.md#english-summary). The detailed changelog in [README.md](README.md) is in German.

<!-- i18n-skip-end -->

---

## Contributing

PRs are welcome, for bigger things please open an issue first. Workflow, tests and the PR checklist are in [CONTRIBUTING.md](CONTRIBUTING.md) (German with a short English summary), the structure of the frontend is described in [frontend/README.md](frontend/README.md) (German). Issues and PRs in English are fine.

### Contributing a new language

Currently included: German, English, Serbian, Croatian, Bosnian, Hungarian. More are welcome as a PR – here is how:

1. Copy `frontend/src/locales/en.json` as a template, e.g. to `it.json`, and translate all values (do not touch the keys, keep placeholders such as `{{count}}`, plural forms according to `Intl.PluralRules` of the language).
2. Add an entry to `LANGUAGES` in `frontend/src/i18n.js` (code, label, flag emoji) – the file is then loaded automatically.
3. Add the code to `PROFILE_LANGUAGES` in `backend/app/routers/auth.py` so that the language can be saved in the profile.
4. For emails, add the code to `SUPPORTED_LANGS` in `backend/app/services/email_templates.py` and an entry to every text table in that file.
5. For server messages, add the code to `LANGUAGES` in `backend/app/i18n/core.py` and extend the catalogs in `backend/app/i18n/catalog/`. If a translation is missing, the English text appears.
6. `cd frontend && npm run check:locales -- --strict` and, in the folder `backend`, `pytest tests/test_i18n_messages.py` have to pass without errors, then open the PR.

### Maintaining translations

`frontend/src/locales/en.json` is the reference; all six language files have the same keys. New or changed texts do not go directly into the language files but into one **fragment** per language at `frontend/src/locales/fragments/<name>.<language>.json` (format and rules: [frontend/src/locales/fragments/README.md](frontend/src/locales/fragments/README.md)). Write German and English by hand and translate the other languages – do not copy them from English.

```bash
cd frontend
node scripts/merge-locale-fragments.mjs --check     # check fragments for conflicts, writes nothing
node scripts/check-locales.mjs --with-fragments     # check the rules on the merged state
```

In a pull request the fragments are enough. Before the release, `npm run merge:locales` moves them into the language files and deletes them; after that `npm run check:locales -- --strict` (as in CI) has to pass without errors.

The check reports missing keys and plural forms, differing placeholders, empty values, unknown keys in the code and values that were taken over unchanged from English (exceptions with a reason in `frontend/scripts/locale-allowlist.d/`). If a key is still missing at runtime, the interface shows the English text.

### Version maintenance (for maintainers)

The app version is stored **only** in the file `VERSION` in the project root. Backend, API and UI read it from there. Before a release:

```bash
echo "X.Y.Z" > VERSION                     # new version, e.g. 3.0.1
./scripts/update-readme-from-version.sh   # badge and git checkout example in README and INSTALL (both languages)
```

The changelog in the German [README.md](README.md) contains **only the current version**: with the next release, the new entry replaces the old one. All versions are in the [changelog on the documentation site](https://pdns-manager.gemtecgames.com/en/docs/changelog/) – add the entry there first, then replace it here, and point links to the old entry (`docs/release-notes/<version>/INDEX.md`) to that site. An overview per release with an English summary is in `docs/release-notes/<version>/INDEX.md` (latest: [3.0.2](docs/release-notes/3.0.2/INDEX.md)). Changes to README and INSTALL belong in both language versions; `scripts/e2e/static-checks.sh` checks that structure, commands and links match.

### Local development without Docker

```bash
# Backend (needs a reachable MariaDB, set DATABASE_URL)
cd backend
pip install -r requirements.lock
DATABASE_URL='mysql+aiomysql://user:pass@localhost:3306/dns_manager' uvicorn app.main:app --reload --port 5380

# Frontend (in a second terminal) – Vite at http://localhost:3000, /api goes to localhost:5380
cd frontend
npm install
npm run dev
```

Tests and checks: see [CONTRIBUTING.md](CONTRIBUTING.md#tests-und-prüfungen).

---

## License

MIT – so use it however it suits you, also in a company. Included dependencies keep their own licenses (see [Dependencies & licenses](#dependencies--licenses)).

## Credits

Built by [29barra29](https://github.com/29barra29). Developed partly with AI assistance – if you find bugs or see room for improvement, open an issue or a PR.
