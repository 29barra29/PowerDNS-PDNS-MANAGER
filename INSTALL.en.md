# PDNS Manager – Installation and operation

[Deutsch](INSTALL.md) | **English**

This guide covers installation, configuration, updates, backups and troubleshooting for **PDNS Manager 3.0**.
The [README](README.en.md) gives a quick overview, detailed feature guides are on the documentation site
[pdns-manager.gemtecgames.com](https://pdns-manager.gemtecgames.com/en/).

> **Updating from 2.x to 3.0?** Please read the section [Upgrading from 2.x to 3.0](#upgrading-from-2x-to-30) first.
> On its first start 3.0 encrypts all stored secrets, it changes some API behavior, and it only allows a downgrade to
> 2.4.x with a dump taken beforehand or after `prepare-downgrade`.

## Contents

- [Quick start](#quick-start)
- [Requirements](#requirements)
- [Manual installation](#manual-installation)
- [Reaching the panel](#reaching-the-panel)
- [Environment variables](#environment-variables)
- [Secrets & keys](#secrets--keys)
- [Security checklist](#security-checklist)
- [HTTPS with a reverse proxy](#https-with-a-reverse-proxy)
- [Connecting PowerDNS](#connecting-powerdns)
- [Customizing Docker Compose](#customizing-docker-compose)
- [Monitoring](#monitoring)
- [Updates](#updates)
- [Upgrading from 2.x to 3.0](#upgrading-from-2x-to-30)
- [Backup & restore](#backup--restore)
- [Troubleshooting](#troubleshooting)
- [Tips for production](#tips-for-production)

---

## Quick start

### Option 1: Setup wizard (recommended)

```bash
git clone https://github.com/29barra29/PowerDNS-PDNS-MANAGER.git
cd PowerDNS-PDNS-MANAGER
./setup.sh                     # asks a few questions and creates .env (chmod 600)
docker compose up -d
./setup.sh --print-access      # shows how to reach the panel
```

`setup.sh` asks for the language (German or English), the name of the panel, the first admin account and then how you
want to reach the panel. Enter accepts the suggestion in square brackets. Unless you choose otherwise, the panel can
only be reached on the server itself (`127.0.0.1`), see [Reaching the panel](#reaching-the-panel).

The script creates `JWT_SECRET_KEY`, both database passwords and `SECRET_ENCRYPTION_KEY` (the key for the encrypted
secrets). You can run it again at any time: an existing `.env` is saved as `.env.backup.<timestamp>` first, and only the
name, the language and the access settings change. Passwords, keys and your own lines stay as they are.

| Option | Effect |
|---|---|
| `--lang de`, `--lang en` | set the language, skips the question |
| `--print-access` | only show how the panel can be reached |
| `--help` | short help |

### Option 2: One-liner

```bash
curl -sSLO https://raw.githubusercontent.com/29barra29/PowerDNS-PDNS-MANAGER/main/install.sh && bash install.sh
```

`install.sh` fetches the latest release (suggested folder: `./pdns-manager`), runs `setup.sh`, builds the image and
starts the containers. It only reports success once the backend responds, and then shows how to reach the panel. The
script also knows `--lang de`, `--lang en` and `--help`. It never overwrites or deletes existing folders. Running it
through a pipe (`curl … | bash`) does not work because the script asks questions.

---

## Requirements

- Linux, macOS or Windows with WSL2, at least 1 GB of RAM.
- **Docker with the Compose plugin** (`docker compose version` has to work; the old `docker-compose` v1 is not enough).
  Docker 28 or newer is recommended: older versions can expose ports that are only bound to `127.0.0.1` to machines in
  the same local network.
- `git`, `openssl` and `curl` or `wget`.
- Port `5380` has to be free. If it is in use, `setup.sh` suggests the next free one (`HOST_PORT` in `.env`).
- One or more **PowerDNS Authoritative 4.9, 5.0 or 5.1** servers with the HTTP API enabled (see
  [Connecting PowerDNS](#connecting-powerdns)).
- Database: the stack ships with **MariaDB 11** (container `dns-manager-db`). If you use
  [your own database](#your-own-database), you need **MariaDB 10.6 or newer, or MySQL 8.0 or newer** (the webhook queue
  uses `SELECT … FOR UPDATE SKIP LOCKED`). The database user has to be allowed to create and alter tables (`CREATE`,
  `ALTER`): the backend migrates the schema on every start and does not start if a required column is still missing
  afterwards.
- Outgoing connections of the backend container: to the PowerDNS API; depending on what you use, to the SMTP server, to
  webhook targets, to the OIDC provider or LDAP server and – only after you enable it under
  **Settings → Monitoring** – DNS (UDP/TCP 53) to public resolvers and to the name servers of the zones
  (propagation check, DNSKEY and parent zone checks).

---

## Manual installation

```bash
git clone https://github.com/29barra29/PowerDNS-PDNS-MANAGER.git
cd PowerDNS-PDNS-MANAGER
cp .env.example .env
nano .env
chmod 600 .env
docker compose up -d
```

Set at least these values:

```env
# REQUIRED: both database passwords (e.g. openssl rand -base64 32). If they are empty,
# docker compose stops with an error message on purpose.
# @ and % are not allowed, they break the connection to the database.
DB_ROOT_PASSWORD=...
DB_PASSWORD=...

# Only reachable on this server. Without this line the port is open on all addresses.
# Other options: see "Reaching the panel".
BIND_ADDR=127.0.0.1

# Default language of the panel and the emails (de, en, sr, hr, bs, hu)
DEFAULT_LANGUAGE=en

# Recommended: fixed key for the session tokens (openssl rand -hex 64).
# Empty = the backend creates /app/data/.jwt_secret once in the volume backend_data.
JWT_SECRET_KEY=...

# Recommended: key for the encrypted secrets (44 characters):
#   openssl rand -base64 32 | tr '+/' '-_'
# Empty = the backend creates /app/data/.secret_key in the volume backend_data on the first start.
# Back it up separately from the database, see "Secrets & keys".
SECRET_ENCRYPTION_KEY=...

# First admin: either set up in the browser ...
ENABLE_REGISTRATION=true
# ... or a fixed password for the user "admin"
# ENABLE_REGISTRATION=false
# INITIAL_ADMIN_PASSWORD=your-secure-password

# Set both to true once HTTPS runs through a reverse proxy
AUTH_COOKIE_SECURE=false
TRUST_PROXY_HEADERS=false
```

Put values with `$`, `#` or spaces in single quotes: `APP_NAME='Company #1'`.

### First login

Open the panel. With the local binding that means http://localhost:5380 on the server itself or through an
[SSH tunnel](#from-your-computer-through-an-ssh-tunnel).

- **With `ENABLE_REGISTRATION=true`:** the setup wizard creates the first user as admin. After that, registration
  switches itself off.
- **With `INITIAL_ADMIN_PASSWORD`:** user `admin` with this password. Remove the value from `.env` after the first
  login.
- **With neither of them:** the backend creates a random password for `admin` and stores it in
  `/app/.initial-admin-password` in the container:
  ```bash
  docker compose exec backend cat /app/.initial-admin-password
  ```
  Delete the file after the first login. If it cannot be written, the password appears once in the container log
  (`docker compose logs backend | grep -i "initial admin"`).

---

## Reaching the panel

New installations open the port only on `127.0.0.1`: the panel can then be reached on the server itself, but not from
the network. This is intentional: without a reverse proxy it runs without HTTPS, and with the setup in the browser,
whoever opens the page first becomes admin. `./setup.sh --print-access` shows at any time how your panel can be reached.
The address is stored as `BIND_ADDR` in `.env`. If you create the stack without `setup.sh` and `.env.example` (e.g. in
Dockge or Portainer), you have to set it yourself, otherwise the port is open on all addresses.

| Goal | `BIND_ADDR` in `.env` |
|---|---|
| this server only, SSH tunnel, reverse proxy on the same server or as a container | `127.0.0.1` |
| LAN or VPN, reverse proxy on another machine | the address of the server in that network, e.g. `192.0.2.20` |
| all addresses, also from the internet | `0.0.0.0` (not recommended) |

Run `docker compose up -d` after every change. A firewall on the server (ufw, firewalld) does not protect the port:
Docker opens published ports past it.

### From your computer through an SSH tunnel

```bash
ssh -L 5380:127.0.0.1:5380 <user>@<server>
```

Keep the window open and open http://localhost:5380 on your own computer.

After an initial setup through the tunnel, the public base URL is still empty. As soon as the panel runs at a permanent
address, enter that address under **Settings → Profile → Public base URL** (e.g. `https://dns.example.com`). Without it,
the panel sends no password reset emails, and SSO through OIDC cannot be switched on. Up to 3.0.1,
`http://localhost:5380` was stored here; in that case the log shows a warning at startup, and the address needs to be
corrected as well.

### Through a LAN or VPN address

```env
BIND_ADDR=192.0.2.20
```

The panel is then available at `http://192.0.2.20:5380`, but unencrypted. In a LAN, a reverse proxy with HTTPS is the
better choice; a VPN encrypts the connection itself.

If the address belongs to a VPN, it has to exist before Docker starts the container. Otherwise Docker reports
`cannot assign requested address`, and the panel stays down after a reboot of the server. With systemd, a drop-in makes
Docker wait for the address, created e.g. with `sudo systemctl edit docker.service`:

```ini
# /etc/systemd/system/docker.service.d/wait-for-vpn.conf
[Service]
# Wait up to 60 s for the address; the "-" makes sure that Docker starts afterwards in any case.
ExecStartPre=-/usr/bin/timeout 60 /bin/sh -c 'until ip -4 addr | grep -qF "192.0.2.20/"; do sleep 1; done'
```

### Through a reverse proxy with HTTPS

Recommended for permanent operation. Which `BIND_ADDR` you need and which target the proxy gets depends on where the
proxy runs: see [HTTPS with a reverse proxy](#https-with-a-reverse-proxy).

### Existing installations

Nothing changes with the update: without `BIND_ADDR` in `.env` the port stays open on all addresses as before,
`./update.sh` only points it out. Setting `BIND_ADDR` is still recommended: `127.0.0.1` for a reverse proxy on the same
server or as a container with a shared Docker network, otherwise the LAN or VPN address. `./setup.sh` asks for it and
leaves everything else in `.env` untouched. If your proxy container currently reaches port 5380 through the address of
the server, set up the [shared network](#where-does-the-proxy-run) first.

---

## Environment variables

You set the variables of the first tables in `.env`; `compose.yaml` passes exactly these on to the containers. Please do
not edit `compose.yaml` itself – local changes to versioned files make `./update.sh` fail at `git checkout`. Variables
that `compose.yaml` does not pass on can be set in a `compose.override.yaml` (see
[Customizing Docker Compose](#customizing-docker-compose)). After a change to `.env`, `docker compose up -d` is enough.

**Database and ports**

| Variable | Default | Meaning |
|---|---|---|
| `DB_ROOT_PASSWORD` | – (required) | Root password of the bundled MariaDB; also used by `./update.sh` (dump) |
| `DB_PASSWORD` | – (required) | Password of the app user |
| `DB_NAME` | `dns_manager` | Database name |
| `DB_USER` | `dns_admin` | Database user |
| `BIND_ADDR` | `0.0.0.0` | Host address of the port. `setup.sh` and `.env.example` set `127.0.0.1`; the default `0.0.0.0` (all addresses) only applies if the line is missing. See [Reaching the panel](#reaching-the-panel) |
| `HOST_PORT` | `5380` | Host port of the panel |

**App**

| Variable | Default | Meaning |
|---|---|---|
| `APP_NAME` | `PDNS Manager` | Display name |
| `LOG_LEVEL` | `info` | Log level of the backend |
| `DEFAULT_LANGUAGE` | `de` | Default language of the interface (only applies until a language has been chosen in the browser) and of the emails if no language is set in the profile: `de`, `en`, `sr`, `hr`, `bs` or `hu`. `./update.sh` also follows it (German or English) |
| `INSTALL_PATH` | empty | Project path on the host (shown under Settings → Updates); set by `install.sh`/`setup.sh` |
| `PDNS_SERVERS` | empty | `name\|url\|api_key[,name\|url\|api_key]` – only imported as long as there is no server in the database; manage servers in the panel afterwards |

**Sign-in and session**

| Variable | Default | Meaning |
|---|---|---|
| `ENABLE_REGISTRATION` | `false` | Setup wizard for the first admin; has no effect once a user exists. Whether further users may register themselves is set in the panel (Settings → Profile → "Allow registration", off by default) |
| `INITIAL_ADMIN_PASSWORD` | empty | Password for the automatically created user `admin` |
| `JWT_SECRET_KEY` | empty | Key of the session tokens; empty = `/app/data/.jwt_secret`. Changing it signs out all users |
| `AUTH_COOKIE_SECURE` | `false` | `true` as soon as HTTPS is running (cookie only over HTTPS; also sets HSTS) |
| `AUTH_COOKIE_SAMESITE` | `lax` | SameSite of the session cookie; the short-lived sign-in cookies (OIDC, 2FA step) are always `lax` |
| `AUTH_COOKIE_MAX_AGE` | `2592000` (30 days) | Session length in seconds; the token lifetime follows this value. With SSO, 8–24 h (28800–86400) is recommended |
| `WEBAUTHN_RP_ID` | empty | Domain that passkeys are bound to (without scheme/port); empty = taken from the browser address |
| `WEBAUTHN_RP_NAME` | empty | Display name in the passkey dialog (empty = `APP_NAME`) |
| `WEBAUTHN_ORIGIN` | empty | Allowed origins with scheme (comma-separated); required if `WEBAUTHN_RP_ID` is not the host of the panel. Replaces the public base URL as long as none is set in the panel |

**Secrets** (details: [Secrets & keys](#secrets--keys))

| Variable | Default | Meaning |
|---|---|---|
| `SECRET_ENCRYPTION_KEY` | empty | Fernet key (44 characters). Empty = key file `/app/data/.secret_key` |
| `SECRET_ENCRYPTION_KEY_PREVIOUS` | empty | Previous keys (comma-separated), only for decrypting during a key change |
| `SECRET_ENCRYPTION_KEY_FILE` | empty | Read the key from a file (e.g. a Docker secret); the file has to exist, a key is never created in this case |

**Network and reverse proxy**

| Variable | Default | Meaning |
|---|---|---|
| `TRUST_PROXY_HEADERS` | `false` | Take the real client IP from `X-Forwarded-For`/`X-Real-IP` (login locks, audit log, DynDNS). Only set this if the backend can be reached exclusively through the proxy |
| `TRUSTED_PROXY_HOPS` | `1` | Number of trusted proxies in front of the backend (e.g. `2` for Cloudflare in front of nginx) |
| `ALLOWED_ORIGINS` | empty | Additional origins for CORS and the CSRF protection (comma-separated, with scheme) |
| `WEBHOOK_ALLOW_PRIVATE_URLS` | `false` | Allow webhook targets in private/internal networks (turns off the SSRF protection) |

**Operation**

| Variable | Default | Meaning |
|---|---|---|
| `BACKGROUND_WORKERS_ENABLED` | `true` | Background tasks: webhook delivery and hourly clean-up of the audit log. `false` = webhook events are only collected, not sent. Only **one** backend process may work on the queue |
| `METRICS_TOKEN` | empty | Fixed scrape token for `/metrics` (at least 24 characters). If set, `/metrics` is active and the metrics setting in the panel is locked |
| `DOCS_ENABLED` | `false` | Interactive API documentation at `/docs`, `/redoc`, `/openapi.json` |
| `SSO_ALLOW_INSECURE` | `false` | Unencrypted connections to the sign-in service (`http://` issuer, LDAP without TLS or without certificate verification). **For test environments only** |

**Only through `compose.override.yaml`** (not passed on by `compose.yaml`)

| Variable | Default | Meaning |
|---|---|---|
| `CONTENT_SECURITY_POLICY` | set in the code | Your own CSP header; an empty value turns the header off. The default allows the captcha providers and the GitHub version check, but no Google Fonts hosts any more (the panel serves the font itself) |
| `LOG_FORMAT` | `text` | `json` for structured log lines |
| `JWT_EXPIRE_MINUTES` | follows `AUTH_COOKIE_MAX_AGE` | Token lifetime that differs from the cookie |
| `DB_POOL_SIZE` | `10` | Size of the database pool |
| `JWT_SECRET_FILE` | `/app/data/.jwt_secret` | Location of the automatically created JWT key |

**For `./update.sh`** (shell variable when calling it, not in `.env`)

| Variable | Default | Meaning |
|---|---|---|
| `PDNSMGR_KEY_BACKUP_DIR` | `$HOME/.pdnsmgr-keys` | Location of the key copy, e.g. `PDNSMGR_KEY_BACKUP_DIR=/srv/pdns-keys ./update.sh`. Has to be outside the stack folder |

Settings such as SMTP, captcha, SSO, DynDNS, the PTR default, LUA records, the propagation check, the Prometheus token,
audit log retention and the public base URL are managed in the panel, not in `.env`.

---

## Secrets & keys

### What is stored encrypted

Since 3.0 all secrets that have to be stored reversibly are only kept encrypted (`enc:v1:`, Fernet) in the database:

| Field | Content |
|---|---|
| `server_configs.api_key` | PowerDNS API keys |
| `webhooks.secret`, `webhooks.url` | Webhook secrets and target URLs (for Slack, Teams or Discord the URL itself is the secret) |
| `users.totp_secret`, `users.totp_pending_secret` | 2FA secrets |
| `system_settings.smtp_password` | SMTP password |
| `system_settings.captcha_secret_key` | Captcha secret |
| `system_settings.oidc_client_secret`, `system_settings.ldap_bind_password` | SSO secrets |
| `system_settings.metrics_token` | Prometheus scrape token from the panel |

Passwords are still stored only as bcrypt hashes, and panel, ACME and DynDNS tokens only as SHA-256 hashes.
So a database dump without the key no longer contains the secrets in plain text – **with** the key it does. This is why
the dump and the key belong in separate backups.

### Where the key comes from

On startup the backend looks in this order:

1. `SECRET_ENCRYPTION_KEY` from `.env` (recommended; `setup.sh` and `install.sh` set it for new installations).
2. Otherwise a key file: the path from `SECRET_ENCRYPTION_KEY_FILE` (the file has to exist, a key is never created) or –
   without this variable – `/app/data/.secret_key` in the volume `backend_data`. The backend creates this file on the
   first start (mode 0600) as long as there are no encrypted values yet. Existing installations without
   `SECRET_ENCRYPTION_KEY` end up here after the update to 3.0.

If the key is missing although the database contains encrypted values, the backend does **not** create a new one but
aborts the start (see [Start aborted](#start-aborted)).

### Backing up the key

- **Key in `.env`:** back up `.env` separately from the database dump (e.g. in a password manager).
- **Key only in the Docker volume:** `./update.sh` creates a copy after the start – on the first run and whenever the
  key (fingerprint) has changed. By hand at any time (the backend has to be running):
  ```bash
  ./update.sh --backup-key-only
  ```
  The target is `${PDNSMGR_KEY_BACKUP_DIR:-$HOME/.pdnsmgr-keys}/<stack>-<fingerprint>.key` (folder 0700, file 0600).
  The script never puts the copy into the stack folder and never next to the dump. This **key backup directory** belongs
  in its own backup, separate from the stack folder and the database dump.
- **Key from `SECRET_ENCRYPTION_KEY_FILE`:** back up that file yourself.

The fingerprint (12 hex characters, not a secret) is shown under **Settings → Security**; it is also part of the file
name of the copy, so you can compare them.

### Checking the status

- **Settings → Security** (admin): status card with mode, key source, fingerprint, additional keys, counters per field
  and the list of entries that cannot be decrypted, with a shortcut to enter them again.
- A **red notice above every page** (admins) reports secrets that cannot be decrypted or a start without encryption.
- Command line in the running container:
  ```bash
  docker compose exec backend python -m app.cli.secrets status
  ```

### Changing the key

1. Create a new key: `openssl rand -base64 32 | tr '+/' '-_'`
   (or `docker compose exec backend python -m app.cli.secrets generate-key`).
2. In `.env`, enter the new value as `SECRET_ENCRYPTION_KEY` and the previous one as `SECRET_ENCRYPTION_KEY_PREVIOUS`.
   If the previous key was only in `/app/data/.secret_key`, the new `SECRET_ENCRYPTION_KEY` is enough – the existing
   file automatically serves as an additional key on the next start.
3. `docker compose up -d`: on startup everything is re-encrypted with the new key.
4. When **Settings → Security** reports that the additional key is no longer needed, remove
   `SECRET_ENCRYPTION_KEY_PREVIOUS`. Back up the new `.env`.

### Key lost

Without the key the encrypted values are lost; the rest of the database remains usable. To reset the values that cannot
be read:

```bash
docker compose stop backend
docker compose run --rm --name pdnsmgr-secrets-cli backend python -m app.cli.secrets reset-unreadable        # dry run
docker compose run --rm --name pdnsmgr-secrets-cli backend python -m app.cli.secrets reset-unreadable --yes
docker compose up -d
```

Afterwards: enter the PowerDNS API keys again under **Settings → DNS servers** and compare the zones of these servers
with the others (the "Propagation" tab of a zone shows differences; there is no automatic synchronization), set the SMTP
password and the captcha secret again, enter the webhooks again and enable them (they get disabled), set the SSO secrets
and the Prometheus token again. Affected users set up 2FA again.

### Command line `python -m app.cli.secrets`

Run commands that write only with the backend stopped and through
`docker compose run --rm --name pdnsmgr-secrets-cli backend …`. Without `--yes` they are a dry run. The command line
never prints values, ciphertexts or existing keys.

| Command | Purpose | Exit codes |
|---|---|---|
| `status [--json]` | like the status card | 0; 1 on a database error |
| `generate-key` | print a new key | 0 |
| `key-info` | key source, path and fingerprint without the database (used by `update.sh`) | 0; 1 if `SECRET_ENCRYPTION_KEY` is invalid |
| `reset-unreadable [--yes]` | reset values that cannot be read (see above) | 0; 3 = nothing to do; 1 on errors |
| `prepare-downgrade [--yes] [--force]` | prepare a downgrade to 2.4.x (see [Downgrading](#downgrading-to-24x)) | 0; 1 without a key; 2 with unreadable values and no `--force` |
| `decrypt-all [--yes] [--force]` | turn all readable secrets back into plain text (special case; use `prepare-downgrade` for a downgrade) | like `prepare-downgrade` |

---

## Security checklist

**Required**
- [ ] `.env` readable only by your own user (`chmod 600 .env`).
- [ ] Admin password changed after the first login, `INITIAL_ADMIN_PASSWORD` removed from `.env`.
- [ ] `JWT_SECRET_KEY` and `SECRET_ENCRYPTION_KEY` set (or a key copy created with `./update.sh --backup-key-only`) and
      backed up **separately** from the database.
- [ ] Port 5380 not public: `BIND_ADDR=127.0.0.1` in `.env` (default for new installations; a host firewall does not
      apply to Docker ports).

**Recommended**
- [ ] HTTPS through a reverse proxy, then `AUTH_COOKIE_SECURE=true` and `TRUST_PROXY_HEADERS=true`.
- [ ] Self-registration only if you need it: **Settings → Profile → Allow registration** (off by default).
- [ ] Limit API tokens to the zones they need, read-only where possible, always with an expiry date.
- [ ] Allow `/metrics` in the proxy only for the Prometheus server (if you use it).
- [ ] Set the retention of the audit log (Audit log → "Retention", unlimited by default).
- [ ] Regular backups (see [Backup & restore](#backup--restore)), Fail2Ban on the proxy logs.

---

## HTTPS with a reverse proxy

The panel does not come with TLS. Put a reverse proxy in front of it (Caddy, nginx, Traefik, Cloudflare Tunnel). Then
add to `.env`:

```env
AUTH_COOKIE_SECURE=true
TRUST_PROXY_HEADERS=true
```

Run `docker compose up -d` afterwards. With `AUTH_COOKIE_SECURE=true` you can only sign in through the HTTPS address, no
longer through `http://<address>:5380`. Also enter the HTTPS address under
**Settings → Profile → Public base URL**.

### Where does the proxy run?

| Proxy runs | `BIND_ADDR` | Target in the proxy |
|---|---|---|
| directly on this server | `127.0.0.1` | `http://127.0.0.1:5380` |
| as a Docker container on this server | `127.0.0.1` | `http://dns-manager-api:8000` through a shared Docker network |
| on another machine | LAN or VPN address of this server, e.g. `192.0.2.20` | `http://192.0.2.20:5380` |

**Proxy as a container** (Nginx Proxy Manager, Traefik, Caddy in a container …): for the proxy, `127.0.0.1` is its own
container, not the server. It therefore reaches the panel through a Docker network that both containers are attached to.
`docker network ls` shows the name of the proxy network. `setup.sh` asks for it and creates this file for you; by hand:

```yaml
# compose.override.yaml
services:
  backend:
    networks:
      - dns-manager-net
      - proxy

networks:
  proxy:
    name: my-network
    external: true
```

Then run `docker compose up -d` and enter `http://dns-manager-api:8000` as the target in the proxy (port 8000, not 5380).

**Proxy on another machine:** the connection between the proxy and the panel is unencrypted and belongs in a separate
network or a VPN. Only the proxy should be able to reach port 5380, otherwise the proxy headers can be forged. Because
Docker ports bypass ufw and firewalld, restrict the access in a firewall in front of the server or in the iptables chain
`DOCKER-USER`.

### nginx

```nginx
server {
    listen 443 ssl http2;    # from nginx 1.25.1 on better: listen 443 ssl; and http2 on;
    server_name dns.example.com;

    ssl_certificate     /path/to/cert.pem;
    ssl_certificate_key /path/to/key.pem;

    # Prometheus: /metrics only for the Prometheus server
    location = /metrics {
        allow 192.0.2.10;    # IP of the Prometheus server
        deny  all;
        proxy_pass http://127.0.0.1:5380;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    # Everything else, including /nic/update (DynDNS) and /api/v1/auth/oidc/callback (SSO)
    location / {
        proxy_pass http://127.0.0.1:5380;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

### Caddy

```
dns.example.com {
    # Prometheus: /metrics only for the Prometheus server
    @metrics {
        path /metrics
        not remote_ip 192.0.2.10    # IP of the Prometheus server
    }
    respond @metrics 403

    # Everything else, including /nic/update (DynDNS) and /api/v1/auth/oidc/callback (SSO)
    reverse_proxy 127.0.0.1:5380
}
```

Caddy gets the certificate itself and sets the required headers on its own. If Caddy runs as a container, the target is
`dns-manager-api:8000`.

### Traefik

Traefik in a container needs the shared network and the labels. Both belong in `compose.override.yaml`, not in
`compose.yaml`:

```yaml
# compose.override.yaml
services:
  backend:
    networks:
      - dns-manager-net
      - proxy
    labels:
      - "traefik.enable=true"
      - "traefik.docker.network=my-network"    # network that Traefik is attached to
      - "traefik.http.routers.dns-manager.rule=Host(`dns.example.com`)"
      - "traefik.http.routers.dns-manager.entrypoints=websecure"
      - "traefik.http.routers.dns-manager.tls.certresolver=letsencrypt"
      - "traefik.http.services.dns-manager.loadbalancer.server.port=8000"

networks:
  proxy:
    name: my-network
    external: true
```

`websecure` and `letsencrypt` are the names from your Traefik configuration. Without `traefik.docker.network`, Traefik
may pick the address from the internal network `dns-manager-net` and then cannot reach the panel.

### Cloudflare Tunnel

```bash
cloudflared tunnel login
cloudflared tunnel create dns-manager
cloudflared tunnel route dns dns-manager dns.example.com
cloudflared tunnel run --url http://localhost:5380 dns-manager
```

If `cloudflared` runs as a container, it belongs in the shared network and the target is `http://dns-manager-api:8000`.
If Cloudflare is a proxy in front of your own nginx: `TRUSTED_PROXY_HOPS=2`.

### What every proxy has to do

- **`TRUST_PROXY_HEADERS=true`** in `.env` (with another proxy in front, e.g. Cloudflare in front of nginx, also
  `TRUSTED_PROXY_HOPS=2`). Otherwise the backend only sees the proxy IP for all requests: login locks hit all users
  together (25 failed attempts per IP in 15 minutes), the audit log shows the proxy IP, and DynDNS cannot detect the IP
  of the router. If the panel is obviously behind a proxy without this setting, it shows admins a yellow notice.
- **Port 5380 not public** (`BIND_ADDR`, see [above](#where-does-the-proxy-run)), so that nobody can bypass the proxy
  and forge the proxy headers.
- **Pass on the `Host` header** (`proxy_set_header Host $host`; default with Traefik and Caddy). Otherwise the CSRF
  protection rejects changes made in the browser. If the panel is reached through a port other than 443 (e.g.
  `https://dns.example.com:8443`), use `$http_host` instead of `$host` in nginx: `$host` does not contain the port, and
  even signing in fails. Set `ALLOWED_ORIGINS` for differing host names.
- **Do not log the `Authorization` header.** With DynDNS (basic auth) and API calls it contains the token.

### DynDNS behind the proxy

- `/nic/update` and `/api/v1/dyndns/…` have to be passed through. If your proxy only allows certain paths, add these.
- A login in the proxy (basic auth in front of the panel) must not cover these paths: routers send the DynDNS token
  itself in the `Authorization` header.
- Without `TRUST_PROXY_HEADERS` the automatic IP detection only sees the (mostly private) proxy address; the update then
  fails with `badip` as long as the router does not send the IP with `myip`.
- The DynDNS instructions in the panel use the public base URL (**Settings → Profile**, admins only) in their examples.

### Prometheus

Without a Prometheus configuration `/metrics` is off (404). If you turn it on, allow it in the proxy only for the
Prometheus server (example above). The scrape token belongs in a file with mode 600.

### Single sign-on (OIDC)

- First set the public base URL (**Settings → Profile**, e.g. `https://dns.example.com`).
- Register this redirect URI with the provider: `https://<host>/api/v1/auth/oidc/callback`. The tab
  **Settings → Sign-in / SSO** shows the exact URI to copy.
- The proxy has to pass this path through (in the example above via `location /`).
- For LDAP, have the CA of the directory server at hand (only LDAPS or StartTLS with certificate verification).
- Emergency access if local sign-in is turned off: `https://<host>/login?local=1` (admins only).

---

## Connecting PowerDNS

### Supported versions

| PowerDNS Authoritative | Status | Note |
|---|---|---|
| **5.1** | recommended, 5.1.8 or newer | tested with 5.1.8; 5.1.0 to 5.1.7 have bugs in the handling of backslashes in records |
| **5.0** | supported | tested with 5.0.11; only receives critical fixes |
| **4.9** | supported | tested with 4.9.21; only receives critical fixes, support ends with the release of 5.2 |

You can combine several servers with different versions. Versions older than 4.9 are no longer tested. If you run 4.9,
plan the upgrade; the [PowerDNS EOL page](https://doc.powerdns.com/authoritative/appendices/EOL.html) has the current
dates. Before you move to 5.1, please [check these points](#before-upgrading-powerdns-to-51).

### Preparing PowerDNS

```ini
# /etc/powerdns/pdns.conf
api=yes
api-key=your-secure-api-key
webserver=yes
webserver-address=0.0.0.0
webserver-port=8081
webserver-allow-from=127.0.0.1,192.0.2.0/24   # address(es) the panel connects from
```

Then run `sudo systemctl restart pdns`. The API transmits the key unencrypted: use a separate network, a VPN or a reverse
proxy with HTTPS between the panel and PowerDNS.

### PowerDNS on the same server

The panel runs in a container. There, `localhost` and `127.0.0.1` point to the container itself, not to the server. For a
PowerDNS that runs directly on the same server this means:

- **URL in the panel:** the address of the server, e.g. `http://192.0.2.20:8081`.
- **`webserver-address`:** this address or `0.0.0.0`, not `127.0.0.1`.
- **`webserver-allow-from`:** PowerDNS sees the address of the container in the Docker network as the sender, not the
  address of the server. So the Docker network has to be included:

```ini
webserver-allow-from=127.0.0.1,172.16.0.0/12   # 172.16.0.0/12 contains the usual Docker networks
```

This shows which address the container really has:

```bash
docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' dns-manager-api
```

If it is outside `172.16.0.0/12` (Docker also uses `192.168.0.0/16`), enter that range. If a firewall runs on the server,
it has to allow port 8081 from the Docker network, with ufw e.g.
`sudo ufw allow from 172.16.0.0/12 to any port 8081 proto tcp`.

If PowerDNS runs as a container itself, attach both containers to a shared network (see
[More variables and your own network](#more-variables-and-your-own-network)); the URL is then
`http://<container name>:8081`.

### LUA records

LUA records (dynamic answers, failover, geo functions) need this on **every** server that serves the zone, including
secondaries:

```ini
enable-lua-records=yes
enable-lua-record-updates=yes   # ONLY from PowerDNS 5.1 on, older versions fail to start if it is set
```

Then restart PowerDNS (`sudo systemctl restart pdns`).

- **`enable-lua-record-updates` only exists from PowerDNS 5.1 on**, where the default is `no`. Without this setting, 5.1
  refuses every change to LUA records: through the API (and therefore from the panel), by DNS update and in zone
  transfers. Secondaries then do not accept a zone with LUA records. The line does not belong into the configuration of
  4.9 and 5.0; there, changes are allowed without it.
- **Settings → DNS options → LUA records** shows the version of each server and whether it accepts changes. There you
  also decide who may create LUA records (default: administrators only).
- It is best to store Lua code as one text part. If it consists of several `"…"` parts, PowerDNS 4.9 inserts a space
  between them, from 5.0 on it no longer does (`lua-records-insert-whitespace`).
- Geo functions also need the geoip backend with a GeoIP database and `edns-subnet-processing=yes`. Guide:
  [LUA & geo records](https://pdns-manager.gemtecgames.com/en/docs/features/lua-geo/).

### Before upgrading PowerDNS to 5.1

PowerDNS 5.1 checks records more strictly than earlier versions. Beforehand:

1. Back up the PowerDNS database and read the
   [upgrade notes of PowerDNS](https://doc.powerdns.com/authoritative/upgrading.html).
2. **Look for records that PowerDNS cannot read**, still with the old version, on the PowerDNS server:
   ```bash
   sudo pdnsutil check-all-zones
   ```
   The command names every affected record ("Following record had a problem"). A typical case is a single backslash in
   front of a digit, e.g. `\1` instead of `\\1` in the regular expression of a NAPTR record. One such record is enough,
   and 5.1 no longer returns the whole zone through the API; the zone then cannot be opened in the panel. Correct or
   delete these records beforehand. How to do it afterwards is described under
   [Troubleshooting](#zone-cannot-be-opened-record-not-readable).
3. **Look for names with an escaped dot or space** in record values (`\.` or `\032`); `check-all-zones` does not report
   them. The typical case is the hostmaster in the SOA if the mailbox name contains a dot: `jane\.doe.example.com.` for
   `jane.doe@example.com`. 5.1 removes the backslash when a record is saved through the API and would change the name.
   This is why the panel refuses such changes. Switch the hostmaster to a mailbox without a dot beforehand, e.g.
   `hostmaster.example.com.`
4. **Umlauts and other special characters in record values** (e.g. in TXT) need no preparation. 5.1 keeps serving old
   values, and the panel writes them in the form 5.1 requires on the next change (`ü` becomes `\195\188`, the DNS answer
   stays the same). Your own scripts that talk to the PowerDNS API directly have to do this themselves.

After the upgrade (to 5.1.8 or newer):

1. If you use LUA records, now add `enable-lua-record-updates=yes` on all servers, including the secondaries (see
   [LUA records](#lua-records)), and restart PowerDNS. Not earlier: the old version fails to start if it is set.
2. In the panel, run **Settings → DNS servers → Test connection** and open a few zones.

### Adding a server in the panel

1. Sign in as admin, **Settings → DNS servers → Add server**.
2. Enter name (e.g. `server1`), URL (e.g. `http://192.0.2.53:8081`, not `localhost`) and API key.
3. **Test connection**, then save.

You can add several servers. **"Save: Yes/No"** per server determines whether the panel writes to it. Writes go to the
server of the current view first and then to all other writable servers that have the zone. If the URL of a server
changes, the API key has to be entered again.

---

## Customizing Docker Compose

Your own changes belong in a `compose.override.yaml` in the project folder. Docker Compose reads it automatically in
addition to `compose.yaml`; `./update.sh` leaves it untouched.

### Your own DNS resolvers

The backend container uses the DNS resolution of the Docker host (up to 2.4.x, `8.8.8.8`/`8.8.4.4` were hard-coded). If
you need other resolvers:

```yaml
# compose.override.yaml
services:
  backend:
    dns:
      - 192.0.2.53
      - 192.0.2.54
```

Internal names (PowerDNS, SMTP and LDAP servers) have to be resolvable through these resolvers.

### More variables and your own network

```yaml
# compose.override.yaml
services:
  backend:
    environment:
      LOG_FORMAT: json
      CONTENT_SECURITY_POLICY: "default-src 'self'; ..."
    networks:
      - dns-manager-net
      - my-network

networks:
  my-network:
    external: true
```

Then run `docker compose up -d`.

### Your own database

The backend connects to the bundled MariaDB under the name `dns-manager-db`. For your own database, set the complete
`DATABASE_URL`:

```yaml
# compose.override.yaml
services:
  backend:
    environment:
      DATABASE_URL: mysql+aiomysql://dns_admin:<password>@db.example.com:3306/dns_manager
```

URL-encode special characters in the password (`@` as `%40`, `%` as `%25`). The bundled container `dns-manager-db` still
starts, so both passwords in `.env` remain required. `./update.sh` only backs up the bundled database, you have to back
up your own one yourself.

Up to 3.0.1 the database host was called `mariadb`. If you point this name to another database with an override or
`extra_hosts`, you need the `DATABASE_URL` as shown above from 3.0.2 on.

---

## Monitoring

- **`GET /health`** (without signing in): `status` (`healthy`, `degraded` or `unhealthy`), `database` and
  `healthy`/`unreachable` per PowerDNS server. HTTP 503 only if the database cannot be reached; `degraded` (HTTP 200) if
  a PowerDNS server does not respond or the encryption is not active. Further details (encryption, migration errors,
  servers that are not loaded, background tasks) are only returned for requests from the container itself (`127.0.0.1`),
  e.g. for `update.sh`. Suitable for uptime checks.
- **Prometheus `GET /metrics`:** off until there is a scrape token. Either turn it on under **Settings → Monitoring →
  Prometheus metrics** and create a token (shown once and stored encrypted) or set `METRICS_TOKEN` in `.env` (the setting
  in the panel is then locked). Example:
  ```yaml
  # prometheus.yml
  scrape_configs:
    - job_name: pdns-manager
      scheme: https
      metrics_path: /metrics
      authorization:
        type: Bearer
        credentials_file: /etc/prometheus/pdns-manager.token   # mode 600
      static_configs:
        - targets: ["dns.example.com"]
  ```
  The metrics are described in [docs/PANEL-API.en.md](docs/PANEL-API.en.md#metrics).
- **System status:** **Settings → Monitoring** shows background tasks, failed migrations, PowerDNS servers that are not
  loaded, the state of the encryption and whether the container can resolve the hosts the panel needs (captcha, SMTP,
  OIDC, LDAP; admins signed in with the browser).

---

## Updates

### Automatically with `update.sh`

Requirement: a project folder with Git (after `install.sh` or `git clone`).

```bash
cd /path/to/PowerDNS-PDNS-MANAGER
./update.sh
```

Steps:

1. Warning about locally changed versioned files (e.g. an edited `compose.yaml`), then `git fetch` with tags and switch
   to the latest release tag `v*` (or `git pull` if `main` is checked out).
2. For a major version change (e.g. 2.x → 3.x), a box with the most important changes and the question "Continue
   anyway?" (default: no). If you cancel here or later before the build, the script switches back to the previous
   release (not if `main` is checked out).
3. Offer to create a database dump `backup_<version>_<timestamp>.sql` in the project folder (mode 0600, default: yes).
   If the dump fails, the script asks "Continue without a backup?" (default: no).
4. Build the image (`--no-cache` only if the version changed or with `--rebuild`), correct the permissions of
   `/app/data` and the uploads for the app user, `docker compose up -d`.
5. Wait up to 120 seconds for the backend. If it does not start, the script shows the last log lines and ends with exit
   code 1.
6. Notes about inactive encryption, unreadable secrets, migration errors, servers that are not loaded and a port that is
   open on all addresses; then the key copy (see [Backing up the key](#backing-up-the-key)).

The script does not change `.env`. It runs from any folder (`/path/to/PowerDNS-PDNS-MANAGER/update.sh`) and speaks the
language from `DEFAULT_LANGUAGE`, German without this entry. Confirm every answer with Enter; Enter alone takes the
default.

| Option | Effect |
|---|---|
| `--rebuild` | always build the image without cache |
| `--no-backup` | do not ask for the database dump |
| `--skip-fetch` | no `git fetch`/switch (only rebuild and start) |
| `--no-key-backup` | do not create a key copy |
| `--backup-key-only` | only back up the key of the running backend, no update |
| `--lang de`, `--lang en` | language of the output |
| `--help` | short help |

The first update to 3.0.2 still runs the previous script, so it is in German and without the new questions. If the dump
fails, that script continues without one: "Backup ok" has to appear before "Baue backend neu", otherwise stop with Ctrl+C
and run `./update.sh --skip-fetch --rebuild`. The database container is recreated once (a few seconds, the data stays).

### Manually

```bash
( umask 077; docker exec dns-manager-db sh -c 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" mariadb-dump --single-transaction -u root dns_manager' > backup_$(date +%Y%m%d).sql )   # older images: mysqldump instead of mariadb-dump
git fetch origin --tags --force --prune
git checkout v3.0.2                 # the release tag you want, or: git checkout main && git pull
docker compose build --no-cache backend
docker compose up -d
```

### Back to 3.0.1

Works without preparation and without a dump; all data since the update stays:

```bash
git checkout v3.0.1
docker compose build --no-cache backend
docker compose up -d
```

This also brings back the bugs fixed in 3.0.2: values can be lost with simultaneous changes and with disabled values on
PowerDNS 4.9. Forward again: `./update.sh`. If `main` was checked out before: `git checkout main && ./update.sh --rebuild`.

---

## Upgrading from 2.x to 3.0

3.0 is a major release. The database is migrated automatically on the first start; some changes affect scripts, the
reverse proxy and backups. The complete list is in the
[changelog for 3.0.0](https://pdns-manager.gemtecgames.com/en/docs/changelog/v3.0.0/), the API changes are in
[docs/PANEL-API.en.md](docs/PANEL-API.en.md).

### Before the update

- **Create a dump by hand before you start `./update.sh`.** The `update.sh` of 2.3.8 to 2.4.1 cannot create a dump with
  the image `mariadb:11` (it calls `mysqldump`, which is missing there) and carries on without a backup after a short
  message. In the project folder, with the database running:
  ```bash
  ( umask 077; docker exec dns-manager-db sh -c 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" mariadb-dump --single-transaction -u root dns_manager' > backup_2.x.sql )
  tail -n 1 backup_2.x.sql     # has to show "-- Dump completed on …"
  ```
  If `.env` contains a different `DB_NAME`, use it instead of `dns_manager`. Then answer the question of the old script
  about a dump ("DB-Dump anlegen?") with `n`. The dump still contains the secrets **in plain text** – keep it safe and
  delete it as soon as 3.0 is running and there is a new dump.
- **Your own database:** MariaDB 10.6 or newer, or MySQL 8.0 or newer; the database user needs `ALTER TABLE`.
- **PowerDNS:** 3.0 is tested with PowerDNS 4.9, 5.0 and 5.1 (see [Supported versions](#supported-versions)).
- **Check webhook receivers:** from 2.3.7 to 2.4.x webhooks were never sent because of a bug. From 3.0 on they are
  really delivered – with payload version 2 and the new headers `X-DNS-Manager-Event`, `X-DNS-Manager-Delivery` and
  `X-DNS-Manager-Attempt`.
- **Check scripts:** `/api/v1/settings/*`, token management and webhook management only work with a browser sign-in, no
  longer with an API token (403). More changes: section "Breaking" in the changelog.

### What happens automatically on the first start

- Schema migration (new tables and columns, among others `users.sessions_revoked_at`); repeatable, further starts change
  nothing. If a column is still missing afterwards (e.g. without the `ALTER` privilege), the start is aborted with a
  clear message.
- All plain-text secrets are encrypted. Without `SECRET_ENCRYPTION_KEY` the backend creates `/app/data/.secret_key` once
  in the volume `backend_data`.
- Old audit entries get their zone added.
- Existing API tokens of admins get the permission "Admin functions" (`allow_admin`) and work as before; all existing
  tokens then apply to all zones without expiry (marked "Broad access"). Tokens deleted under 2.x count as revoked.
- All accounts stay local accounts; OIDC, LDAP and automatic account creation are off.
- New settings are missing in the database and apply with their default value, e.g. LUA records "Administrators only".

### Right after the update

1. **Back up the key:** open Settings → Security. If it says that the key is only in the Docker volume:
   `./update.sh --backup-key-only` and back up the key backup directory separately; if the key is in `.env`, back up
   `.env` separately.
2. **Red notice "Some stored secrets cannot be decrypted":** enter the listed values again; for PowerDNS servers compare
   the zones afterwards.
3. **Settings → Monitoring → System status:** no migration errors, no servers that are not loaded.
4. **SMTP:** run "Test connection" once; if it says that the password cannot be decrypted, enter the password again.
5. **Webhooks:** run "Send test" for each webhook and look at the delivery log; enter webhooks with "URL unreadable" or
   an unreadable secret again; replace older event filters that are no longer known with the selection.
6. **API tokens:** limit all "Broad access" tokens to the zones they need, set read-only where writing is not necessary,
   set an expiry date; `allow_admin` only where scripts really need admin functions. Admins check in the user list which
   accounts have active tokens and revoke unused ones.
7. **Audit log → "Retention"** (unlimited by default). Deleting old entries also removes their history and the option to
   roll back; entries from versions before 3.0 cannot be rolled back.
8. **Adapt scripts** (see "Breaking" in the changelog): among others `/bulk` with an empty `records` list → `delete`,
   with `expected` a fingerprint for every changed RRset; 404 instead of 502 for a missing zone; new result values of
   `POST /zones`; DNSSEC responses `already_enabled`, 409 with `detail.code` and 409 `parent_ds_present`;
   `reset-password` without a body forces a password change; changing a server URL only with a new `api_key`; LUA by
   token only with `allow_admin`; `TYPEnnn` → 422; a change of `general.require_totp` through `PUT /settings/sso` only
   with `step_up`.
9. **Servers with "Save: No":** DNSSEC changes are now blocked there (403).
10. **Open DNSSEC zones:** with several servers that have separate databases, watch for "different keys" or "not
    signed". After key changes, check that the NOTIFY was sent (`notified` in the response or the "Propagation" tab).
11. **Templates** with a very short or long TTL: open and save them once (60–604800 seconds are allowed).
12. **Bulk editor:** the selection checkboxes and the text editor only appear with write access to the zone. Set the TTL
    once by multi-selection on an RRset with a PowerDNS comment and check that the comment is kept.
13. **User list:** check the badges for pending password changes, 2FA and passkeys. Reset links by email need SMTP and
    the public base URL (Settings → Profile; alternatively `WEBAUTHN_ORIGIN`). If both are missing, the panel does not
    send reset emails and writes a warning to the log on startup.
14. **Language and date formats:** check them in the profile; if you set your own `CONTENT_SECURITY_POLICY`, check the
    browser console for CSP messages.

### Only if you use certain features

- **Reverse proxy and DynDNS:** `TRUST_PROXY_HEADERS=true` (and `TRUSTED_PROXY_HOPS` if needed), pass `/nic/update`
  through, do not log `Authorization`, check the public base URL (see
  [DynDNS behind the proxy](#dyndns-behind-the-proxy)).
- **Prometheus:** allow `/metrics` in the proxy only for the Prometheus server, token as a file with mode 600.
- **Propagation check, DNSKEY and parent zone checks:** turn on the external DNS queries under Settings → Monitoring
  (for the DNSKEY check also "Query the zone's authoritative nameservers") and allow outgoing UDP/TCP 53. The resolvers
  see the names of the zones that are queried.
- **SSO:** public base URL, redirect URI `https://<host>/api/v1/auth/oidc/callback`, LDAP CA, `AUTH_COOKIE_MAX_AGE` set
  to 8–24 hours (see [Single sign-on](#single-sign-on-oidc)).
- **LUA/geo records:** `enable-lua-records` in every `pdns.conf` of the zone, from PowerDNS 5.1 on also
  `enable-lua-record-updates` (see [LUA records](#lua-records)); choose the setting "Everyone with write access to the
  zone" only deliberately (health checks open connections from the DNS network).
- **Your own resolvers** instead of the host DNS: [compose.override.yaml](#your-own-dns-resolvers).

### Downgrading to 2.4.x

After the first start of 3.0, 2.4.x cannot read the encrypted secrets. There are two ways:

- **Restore the dump from before the update** (see [Before the update](#before-the-update)), then switch to the old
  version.
- **`prepare-downgrade`:** writes the secrets back as plain text, disables panel tokens with restrictions that 2.4.x does
  not know (zones, read-only, expiry date, admin tokens without permission) and deletes the migration markers:
  ```bash
  docker compose stop backend
  docker compose run --rm --name pdnsmgr-secrets-cli backend python -m app.cli.secrets prepare-downgrade        # dry run
  docker compose run --rm --name pdnsmgr-secrets-cli backend python -m app.cli.secrets prepare-downgrade --yes
  git checkout <old release tag>
  docker compose build --no-cache backend
  docker compose up -d
  ```
  When you upgrade again, the token migration and the audit update run again; tokens deleted under 2.4.x stay revoked.
  2.4.x ignores the new 3.0 columns.

**Accounts with SSO/LDAP sign-in** (when using `prepare-downgrade`): they have no usable panel password and cannot sign
in under 2.4.x – 2.4.x knows neither OIDC nor LDAP. The dry run of `prepare-downgrade` shows how many there are. While
still on 3.0, make sure that there is at least one local admin with a known password, and convert accounts that should
keep working under 2.4.x into local accounts: Users → "Password & security" → "External sign-in" → "Convert to local
account" (with password confirmation; API `POST /api/v1/auth/users/{id}/convert-to-local`).

---

## Backup & restore

### What has to be backed up

| What | Where | Note |
|---|---|---|
| Database | volume `mariadb_data` or dump | zone permissions, users, audit log, encrypted secrets |
| `.env` | project folder | database passwords, `JWT_SECRET_KEY`, `SECRET_ENCRYPTION_KEY` if set |
| Key for the secrets | `.env`, `SECRET_ENCRYPTION_KEY_FILE` or `/app/data/.secret_key` (volume `backend_data`) | back it up **separately from the dump**; copy with `./update.sh --backup-key-only` |
| Key backup directory | `${PDNSMGR_KEY_BACKUP_DIR:-$HOME/.pdnsmgr-keys}` | its own backup, not together with the stack folder and the dump |
| Internal data | volume `backend_data` (`/app/data`) | automatically created JWT and secrets key |
| Logo/uploads | volume `backend_uploads` | your own logo |

The panel does not back up the PowerDNS data itself – it is stored in the backends of the PowerDNS servers.

### Creating a backup

```bash
# Database (root password from the container environment through MYSQL_PWD, so that it does not appear in the
# process list). The MariaDB 11 image only has mariadb-dump. ./update.sh offers the dump as well.
( umask 077; docker exec dns-manager-db sh -c 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" mariadb-dump --single-transaction -u root dns_manager' > backup.sql )   # older images: mysqldump instead of mariadb-dump

# Key (if it is not in .env)
./update.sh --backup-key-only

# Volumes (stop the containers first, otherwise the copy of the database files is not consistent).
# The real volume name starts with the Compose project, usually the folder name. So find it out first:
docker compose stop
PROJECT=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' dns-manager-db)
for v in mariadb_data backend_data backend_uploads; do
  VOL=$(docker volume ls -q -f label=com.docker.compose.project=$PROJECT -f label=com.docker.compose.volume=$v)
  docker run --rm -v "$VOL":/data -v "$(pwd)":/backup alpine sh -c "umask 077; tar czf /backup/$v.tar.gz -C /data ."
done
docker compose up -d
```

`backend_data.tar.gz` contains the key – do not keep it in the same backup as `backup.sql` or `mariadb_data.tar.gz`.
The archives belong to `root` and only `root` can read them.

### Restore

1. Check out the same or a newer 3.x version, restore `.env`.
2. Provide the key: if it is in the saved `.env`, there is nothing to do. Otherwise add the content of the key copy as
   `SECRET_ENCRYPTION_KEY=...` to `.env` (or restore `backend_data`).
3. Start only the database and import the dump:
   ```bash
   docker compose up -d --wait mariadb   # waits until the database is ready
   docker compose stop backend        # if it is already running
   docker exec -i dns-manager-db sh -c 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" mariadb -u root dns_manager' < backup.sql
   docker compose up -d
   ```
4. Check Settings → Security: same fingerprint as before, no unreadable entries.

If the key does not match the dump, the backend does not start (`KEY_MISMATCH` or `KEY_MISSING`, see below).

Instead of the dump you can also restore the `tar` archives of the volumes, but only into **empty** volumes, e.g. on a
new server before the first start. In a volume that is already in use, old and new files would get mixed up; use the dump
there.

```bash
docker compose create        # creates containers and volumes but starts nothing
PROJECT=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' dns-manager-db)
for v in mariadb_data backend_data backend_uploads; do
  VOL=$(docker volume ls -q -f label=com.docker.compose.project=$PROJECT -f label=com.docker.compose.volume=$v)
  docker run --rm -v "$VOL":/data -v "$(pwd)":/backup alpine tar xzf "/backup/$v.tar.gz" -C /data
done
docker compose up -d
```

---

## Troubleshooting

### Container does not start

```bash
docker compose logs -f
docker compose ps
```

- **`DB_PASSWORD fehlt in der .env / is missing in .env – ./setup.sh`** (same for `DB_ROOT_PASSWORD`): `.env` is missing
  or incomplete. Run `./setup.sh` or enter the passwords.
- **`port is already allocated`** or **`address already in use`**: the port is in use, enter another `HOST_PORT` in
  `.env`.
- **`cannot assign requested address`**: the address from `BIND_ADDR` does not exist on this server (yet), e.g. because
  the VPN is not running yet. See [LAN or VPN address](#through-a-lan-or-vpn-address).
- MariaDB needs a few seconds on the first start, the backend waits for it.

### Panel cannot be reached ("connection refused") after the installation

New installations can only be reached on the server itself (`BIND_ADDR=127.0.0.1`), so `http://<server-ip>:5380` does not
work. To find out how to reach it:

```bash
./setup.sh --print-access
docker compose ps            # column PORTS: 127.0.0.1:5380->8000/tcp = local only
curl -sS http://127.0.0.1:5380/health
```

If the last command gets an answer on the server, the panel is running. [Reaching the panel](#reaching-the-panel)
describes the access from outside.

### Start aborted

The backend log contains `==== PDNS Manager: Start abgebrochen – <Grund> (<CODE>) ====` in German and below it the same
text in English (`==== PDNS Manager: Start aborted – <reason> (<CODE>) ====`), including what you can do.

| Code | Cause | Solution |
|---|---|---|
| `KEY_MISSING` | encrypted values in the database, but no key | add the saved key as `SECRET_ENCRYPTION_KEY` to `.env`; without a backup: `reset-unreadable` (see [Key lost](#key-lost)) |
| `KEY_MISMATCH` | no value can be decrypted with the configured keys | enter the original key as `SECRET_ENCRYPTION_KEY` or `SECRET_ENCRYPTION_KEY_PREVIOUS` |
| `KEY_INVALID` | `SECRET_ENCRYPTION_KEY` is not a valid key (44 characters of URL-safe Base64) | check the value (typo, quotation marks, cut off) |
| `KEY_CONFIG` | only `SECRET_ENCRYPTION_KEY_PREVIOUS` is set | enter a new key as `SECRET_ENCRYPTION_KEY` |
| `KEY_FILE_MISSING`, `KEY_FILE_INVALID`, `KEY_FILE_UNREADABLE` | key file is missing, damaged or not readable | correct the file or its permissions, or enter the saved key as `SECRET_ENCRYPTION_KEY` |
| `SCHEMA_INCOMPLETE`, `SCHEMA_TOO_NARROW` | schema migration incomplete (e.g. missing `ALTER` privilege) | check the privileges of the database user, read the migration messages further up in the log |
| `MIGRATION_FAILED` | database error during encryption | nothing was changed; fix the cause shown in the log, start again |

`./update.sh` shows these lines after a failed start. Back to the previous version: from 3.0.2
[to 3.0.1](#back-to-301) without a dump; to 2.4.x restore the dump and check out the old release tag (see
[Downgrading to 2.4.x](#downgrading-to-24x)).

### Secrets are not encrypted

`/health` reports `degraded`, `update.sh` reports that secrets are NOT encrypted: the backend could not create
`/app/data/.secret_key` (a volume from an old installation belongs to `root`). To fix it:

```bash
docker compose exec -u root backend chown -R 1001:1001 /app/data && docker compose restart backend
```

### Red notice: stored secrets cannot be decrypted

Some values do not match the key. **Settings → Security** lists them with a shortcut to enter them again. A PowerDNS
server with an unreadable API key is not loaded; changes report it as `skipped (not loaded: api key unreadable)`. After
entering the key again, compare the zones of this server.

### Captcha/email/webhooks fail after a restart (DNS in the container)

**Symptoms:** after a reboot of the server every sign-in fails with "Captcha service unreachable …" (up to 3.0.0 with a
general captcha error), although the captcha was solved. Emails, webhooks to host names and the OIDC sign-in fail as
well, while `/health` and the Docker health check stay `healthy`. The backend log contains
`Temporary failure in name resolution`, **Settings → Monitoring → System status** reports "Name resolution is failing
inside the backend container".

**Cause:** during boot, Docker started the containers before the DHCP client of the host had written `/etc/resolv.conf`.
The container then gets fallback name servers where nothing responds, and keeps them until the container is restarted.

**Check** (in the project folder; without Compose `docker exec dns-manager-api …`):

```bash
docker compose exec backend cat /etc/resolv.conf
docker compose exec backend python -c "import socket; print(socket.getaddrinfo('example.com', 443)[0][4])"
```

If the first output contains `# Used default nameservers.` or the line `# ExtServers:` only lists addresses where no DNS
service runs on the host (e.g. `127.0.0.1`), and the second one reports `Temporary failure in name resolution`, this is
the cause.

**Immediate fix:** restart the backend container – it then takes over the current `/etc/resolv.conf` of the host.

```bash
docker compose restart backend      # or docker restart dns-manager-api
```

**Permanent fix (hosts with systemd):** start Docker only once `/etc/resolv.conf` contains a name server. Create a
drop-in, e.g. with `sudo systemctl edit docker.service`:

```ini
# /etc/systemd/system/docker.service.d/wait-for-resolv-conf.conf
[Service]
# Wait up to 60 s for a name server; the "-" makes sure that Docker starts afterwards in any case.
ExecStartPre=-/usr/bin/timeout 60 /bin/sh -c 'until grep -qs "^nameserver" /etc/resolv.conf; do sleep 1; done'
```

Then run `sudo systemctl daemon-reload`; the waiting time applies from the next start of Docker (e.g. a reboot of the
host). With `systemd-resolved` the name server `127.0.0.53` is in the file right away – the problem normally does not
occur there.

**Alternative:** fixed resolvers through `compose.override.yaml` (see
[Your own DNS resolvers](#your-own-dns-resolvers)). The container then no longer depends on the state of
`/etc/resolv.conf` at startup; internal names (PowerDNS, SMTP and LDAP servers) have to be resolvable through these
resolvers, the database container stays reachable through Docker's internal DNS. Then run `docker compose up -d`.

```yaml
# compose.override.yaml
services:
  backend:
    dns:
      - 192.0.2.53
```

**Monitoring it:** the system status checks the name resolution of the hosts the panel needs (captcha provider, SMTP,
OIDC and LDAP servers, 60 s cache; captcha and OIDC hosts not if `HTTPS_PROXY` applies to them). With Prometheus:
`pdnsmgr_dns_resolution_ok` per purpose (`captcha`, `smtp`, `oidc`, `ldap`; 0 = failing), e.g. an alert on
`min(pdnsmgr_dns_resolution_ok) == 0`.

### Zone cannot be opened: record not readable

The panel reports that a server cannot return the zone because a record contains a value that PowerDNS cannot read. This
mostly happens after an upgrade to PowerDNS 5.1. The message names the record if PowerDNS names it. Check and correct it
on the PowerDNS server (syntax from 5.0 on; in 4.9 the first command is `pdnsutil check-zone`, the second one
`pdnsutil delete-rrset`):

```bash
sudo pdnsutil zone check example.com                               # names the record
sudo pdnsutil rrset delete example.com sip.example.com. NAPTR      # deletes all values of this name and type
```

After that the zone can be opened in the panel again, and you create the record there with the correct value.

### LUA records cannot be changed

If the panel reports that a server does not accept changes to LUA records, `enable-lua-record-updates=yes` is missing
there (PowerDNS 5.1 or newer) or PowerDNS was not restarted afterwards. See [LUA records](#lua-records).

### PowerDNS on the same server cannot be reached

If **Test connection** fails although PowerDNS is running: the URL in the panel is `localhost` or `127.0.0.1`, or the
Docker network is missing in `webserver-allow-from`. PowerDNS closes such connections without an answer. See
[PowerDNS on the same server](#powerdns-on-the-same-server).

### Webhook does not arrive

First open **Settings → API & security → Webhooks → Delivery log**: status, HTTP code and error code (e.g.
`ssrf_blocked`, `timeout`, `url_unreadable`) for each attempt. With `BACKGROUND_WORKERS_ENABLED=false` events are only
collected; the card shows a notice. Targets in private networks need `WEBHOOK_ALLOW_PRIVATE_URLS=true`.

### DynDNS: `badauth` or `badip`

- `badauth`: token wrong, disabled or locked. A token that appeared in the query string of the URL is locked immediately
  and needs a new secret. Send the token only as the basic auth password or as `Authorization: Bearer`.
- `badip` behind a proxy: set `TRUST_PROXY_HEADERS=true` or send the IP with `myip`.

### Propagation check only shows the panel servers

External DNS queries are off by default. Turn them on under **Settings → Monitoring → Propagation check** and allow
outgoing UDP/TCP 53. PowerDNS keeps answers in the packet cache (20 seconds by default) – fresh changes can be hidden for
a short time.

### `/metrics` returns 404

The endpoint is off until there is a scrape token (panel or `METRICS_TOKEN`). 401 = wrong or missing token.

### SSO sign-in fails

The login page shows the reason (`/login?sso_error=<code>`), the audit log contains the entry `LOGIN_FAILED`. Common
causes: wrong redirect URI at the provider, missing public base URL, account not allowed (groups/domains, automatic
account creation off), provider not reachable. If local sign-in is turned off, admins can still sign in locally through
`/login?local=1`.

If LDAP is turned on but cannot be reached or is configured incorrectly, every sign-in with a wrong or unknown password
gets a 503 (LDAP sign-in service unreachable or configured incorrectly) – also for local accounts, so that nobody can
find out during an outage which local accounts exist. Local accounts with the correct password still sign in
immediately. Each of these attempts counts as a failed attempt (login lock). The cause is in the audit log:
`LOGIN_FAILED` with `reason` `ldap_unavailable` or `ldap_config` (for local accounts `bad_credentials` with
`ldap_error`). "Test connection" under Settings → Sign-in / SSO checks the connection.

### Admin password forgotten

Normal case: another admin resets the password under **Users → Password & security** (random password or reset link by
email). Emergency way on the console if there is no other admin (replace `neues-passwort` with your new password):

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

This ends all existing sessions of the account. The panel password does not apply to accounts with SSO/LDAP sign-in.

---

## Tips for production

1. No default credentials, `.env` with mode 600.
2. Always use HTTPS, bind port 5380 locally only.
3. Install updates regularly, read the changelog first.
4. Monitoring: `/health` for uptime checks, `/metrics` for Prometheus.
5. Automate backups – database dump and key separately.

## More resources

- [README](README.en.md) – overview, what is new in the current version
- [Changelog](https://pdns-manager.gemtecgames.com/en/docs/changelog/) – all versions
- [docs/PANEL-API.en.md](docs/PANEL-API.en.md) – API for scripts, webhooks, DynDNS, metrics
- [SECURITY.md](SECURITY.md) – reporting security issues
- [Documentation](https://pdns-manager.gemtecgames.com/en/) – detailed guides
- [Issue tracker](https://github.com/29barra29/PowerDNS-PDNS-MANAGER/issues)
