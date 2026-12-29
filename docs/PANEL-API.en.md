# PDNS Manager – API for scripts

[Deutsch](PANEL-API.md) · **English**

The web interface uses the same **REST API** under the path prefix `/api/v1`. Scripts, Terraform, CI or monitoring
access it with a **panel API token** (`Authorization: Bearer dnsmgr_usr_…`). Routers have their own DynDNS tokens,
certbot has ACME tokens, and Prometheus has a scrape token.

This document describes version **3.0.2**: types of access and permissions, error formats, behavior with several
PowerDNS servers, the most important endpoints with examples, webhooks, DynDNS and metrics. The
[complete endpoint overview](#endpoint-overview) is at the end. For what changed compared with 2.x, see the
[changelog for 3.0.0](https://pdns-manager.gemtecgames.com/en/docs/changelog/v3.0.0/).

**New in 3.0.2** – existing scripts keep working, you only need to check the first point:

- If a **zone import** fails on every server, you now get an error status instead of 200
  ([Importing a zone file](#importing-a-zone-file)).
- PowerDNS errors arrive as readable text instead of raw JSON, and known causes come with a
  [machine-readable code](#machine-readable-codes).
- Messages are available in the [caller's language](#message-language) on request (`X-UI-Language`).
- [Umlauts in record values](#umlauts-and-other-special-characters) and [PowerDNS 5.x](#powerdns-versions) are
  supported; for LUA records, PowerDNS 5.1 needs a [setting of its own](#powerdns-51-allowing-lua-changes).

## Contents

- [Basics](#basics)
- [Authentication and permissions](#authentication-and-permissions)
- [Error formats and status codes](#error-formats-and-status-codes)
- [Several PowerDNS servers (fan-out)](#several-powerdns-servers-fan-out)
- [Records](#records)
- [Bulk changes](#bulk-changes)
- [Zones](#zones)
- [DNSSEC](#dnssec)
- [Zone history and rollback](#zone-history-and-rollback)
- [Audit log](#audit-log)
- [Propagation check](#propagation-check)
- [LUA records](#lua-records)
- [DynDNS](#dyndns)
- [PTR maintenance](#ptr-maintenance)
- [Webhooks](#webhooks)
- [Metrics](#metrics)
- [ACME / DNS-01](#acme--dns-01)
- [Endpoint overview](#endpoint-overview)
- [Practical tips](#practical-tips)

---

## Basics

- **Base URL:** `https://<your-host>` (without a reverse proxy often `http://localhost:5380`).
- **API prefix:** `/api/v1`. Without the prefix, scripts only have `GET /health`, `GET /metrics`, `GET /nic/update` and
  `GET /api` (name, version, prefix).
- **Format:** JSON (exceptions: `/nic/update` answers with text, `/metrics` in the Prometheus text format, the audit
  export as CSV). Timestamps are ISO 8601 with `+00:00`.
- **Language:** Unless you ask for something else, error texts and messages are in German. With the header
  `X-UI-Language` you get them in another language, see [Message language](#message-language).
- **Zone names** in paths end with a dot (`example.com.`); the backend normalizes them to lower case with a trailing
  dot. Record names are FQDNs (`www.example.com.`). Give names with umlauts in Punycode (`büro.example.com.` →
  `xn--bro-hoa.example.com.`), otherwise you get 422.
- **Interactive docs:** `/docs` (Swagger) and `/redoc`, only with `DOCS_ENABLED=true` (off by default). They do not
  include `/nic/update`, `/metrics`, the OIDC endpoints, `GET /api/v1/auth/sso/providers`,
  `GET /api/v1/settings/app-info` and `GET /api/v1/acme/whoami`; you find these in the
  [endpoint overview](#endpoint-overview).
- **Health:** `GET /health` → `{"status": "healthy"|"degraded"|"unhealthy", "database": "connected"|"disconnected",
  "servers": {"<name>": "healthy"|"unreachable"}}`. HTTP 503 only if the database is not reachable. More fields are
  returned only when you ask from inside the container itself (`127.0.0.1`, without proxy headers).

```bash
export DNSMGR='https://dns.example.com'
export TOKEN='dnsmgr_usr_…'                  # complete token from the panel
H_AUTH="Authorization: Bearer $TOKEN"
curl -sS -H "$H_AUTH" "$DNSMGR/api/v1/auth/me"
```

### PowerDNS versions

Tested with PowerDNS **4.9**, **5.0** and **5.1**, also mixed. With 5.1, please use 5.1.8 or newer: 5.1.0 to 5.1.7 have
bugs in the handling of backslashes. `GET /servers` shows the version of each server (`version`). For scripts, the
versions differ in these points:

| Topic | 4.9 | 5.0 | 5.1 |
|---|---|---|---|
| [Changing LUA records](#powerdns-51-allowing-lua-changes) | allowed | allowed | only with `enable-lua-record-updates=yes`, otherwise 409 `lua_updates_disabled` |
| [Umlauts in values](#umlauts-and-other-special-characters) | `\DDD` | `\DDD` | `\DDD`; PowerDNS rejects raw bytes, the panel converts them |
| Notation of stored values | mostly as sent | mostly as sent | PowerDNS rewrites some values (`\;` becomes `;`, double spaces become one); the panel recognizes both notations as the same value |
| Record that PowerDNS cannot parse | `zone_record_unreadable` without a name | `zone_record_unreadable` without a name | `zone_record_unreadable` with the name of the record |
| Serial after a DNSSEC key change | only the panel raises it (`bump_serial`) | PowerDNS raises it itself if `soa_edit_api` is set (`serial_auto`) | as with 5.0 |

---

## Authentication and permissions

### Types of access

| Access | Recognized by | Purpose |
|---|---|---|
| **Browser session** | HttpOnly cookie `dns_manager_token` (or the same JWT as a bearer token) | web interface; everything the user may do |
| **Panel API token** | `Authorization: Bearer dnsmgr_usr_…` | scripts; the user's permissions, can be restricted further |
| **ACME token** | `Authorization: Bearer dnsmgr_acme_…` | only `_acme-challenge` TXT records in the zones it is allowed for |
| **DynDNS token** | basic auth password or `Authorization: Bearer dnsmgr_ddns_…` | only A/AAAA of the hostnames it is allowed for |
| **Scrape token** | `Authorization: Bearer <token>` on `/metrics` | only Prometheus metrics |

Panel tokens are read **only** from the `Authorization` header, never from a cookie. Tokens are stored only as a hash;
you see the plain text exactly once, when you create the token.

### Access classes of the endpoints

Every route belongs to one of these classes (column "Access" in the [endpoint overview](#endpoint-overview)):

| Class | Meaning |
|---|---|
| **public** | no login needed |
| **logged in** | session or panel token; independent of a zone (lists show only visible zones) |
| **Zone: read / Zone: write** | session or panel token **and** permission for the zone in the path. "Read" only needs the zone permission `read`; "write" needs `manage`, a panel token with write permission and a server with "Save: Yes" (where something is written). Admins have every zone permission; a token with a zone scope restricts them as well |
| **Admin** | admin role; with a panel token only if `allow_admin` is set |
| **Session** | only with a browser login – **403** with an API token |
| **Session, admin** | only admins with a browser login |
| **ACME, DynDNS or scrape token** | the endpoint checks its own token; no cookies, no panel tokens |

In particular, these only work with a browser login: all `/api/v1/settings/*` endpoints (except
`GET /settings/app-info`), managing panel tokens, DynDNS tokens and webhooks (a token can read the webhook list, without
target URLs), 2FA, passkeys, profile and password, the retention of the audit log, and all changes to users.

### Restricted panel tokens

A panel token always acts on behalf of its owner. Its permissions are the **intersection** of the user's permissions and
the restrictions of the token:

| Field | Values | Effect |
|---|---|---|
| `scope_zones` | list of zone names or `null` | `null` = all zones of the owner (for admins: all zones); otherwise only these zones (at most 500). Other zones → 403 |
| `permission` | `manage` (default) or `read` | a read token gets 403 immediately for **every** request other than `GET`/`HEAD`/`OPTIONS` |
| `expires_in_days` | 1–3650 or `null` | lifetime from now; `null` = never expires. Expired → 401 |
| `allow_admin` | `true`/`false` | allows admin endpoints (class **Admin**) with this token; only for admins and only without `scope_zones` |
| `is_active` | `true`/`false` (only `PUT`) | `false` = paused → 401, can be undone |

- Without the new fields you get a token as in 2.x: all zones, read & write, never expires, no admin permission. After
  the update to 3.0, existing tokens of admins have `allow_admin = true`.
- Zone lists, the search and the zone count of the servers only show visible zones. Server statistics are not available
  with a token that is limited to zones (403); only admins get the `url` field of a server (internal PowerDNS address).
- Creating, deleting and importing zones also checks the zone scope. When a zone is deleted for good, it disappears from
  the scopes of the tokens.
- `DELETE /auth/me/panel-tokens/{id}` revokes a token for good; revoked tokens never appear in lists again and cannot be
  reactivated. Each user can have at most 50 open tokens.
- To see what a script may do right now, look at the block `auth` in `GET /api/v1/auth/me`:
  ```json
  "auth": {"via": "panel_token", "token": {"id": 7, "name": "ci-deploy", "token_prefix": "dnsmgr_usr_Ab3x9…",
           "scope_zones": ["example.com."], "permission": "manage", "allow_admin": false,
           "expires_at": "2027-01-04T09:12:00+00:00"}}
  ```
  For a browser session, `via` = `"session"` and `token` = `null`.

Creating a token (only with a browser session; answer 201 with `token`, `plaintext_token` – shown exactly once – and
`warning`):

```http
POST /api/v1/auth/me/panel-tokens
{"name": "ci-deploy", "scope_zones": ["example.com."], "permission": "manage", "expires_in_days": 90}
```

Answers of the token check (`detail`, German without `X-UI-Language`): `Ungültiger API-Token` (401, invalid token),
`API-Token ist deaktiviert` (401, paused), `API-Token ist abgelaufen` (401, expired),
`Dieser API-Token hat nur Leserechte` (403, read-only token),
`Dieser API-Token ist für die Zone „<zone>“ nicht freigegeben` (403, zone outside the scope),
`Dieser API-Token hat keine Admin-Rechte – …` (403, no admin permission),
`Diese Aktion ist mit einem API-Token nicht erlaubt – bitte im Browser anmelden` (403, browser login needed).

### Browser session specifics

- **CSRF protection:** `POST`/`PUT`/`PATCH`/`DELETE` under `/api/` without `Authorization: Bearer` must come from the
  panel's own site (`Sec-Fetch-Site`/`Origin`), otherwise 403 `Cross-Site-Anfrage abgelehnt (CSRF-Schutz)`. Requests
  without these headers (curl) and bearer requests are not affected.
- **Forced password change:** While `must_change_password` is set, only `GET /auth/me`, `PUT /auth/me/password` and
  `POST /auth/logout` are allowed; everything else → 403 with the header `X-Password-Change-Required: 1`. Panel tokens
  are not affected.
- **Session revocation:** After "Revoke all access", a password reset by an admin or a password change, older sessions
  get 401 `Sitzung abgelaufen – bitte erneut anmelden`.
- **Confirming critical changes (step-up):** Critical SSO settings (`PUT /settings/sso`, among others
  `general.local_login_enabled`, `general.require_totp`, activation, issuer/server, groups and roles) and converting an
  account (`POST /auth/users/{id}/convert-to-local`) need a fresh confirmation. If it is missing, you get 403 with
  `{"detail": {"message": "…", "code": "stepup_required"}}` and the header `X-Step-Up-Required`; repeat the same request
  with `"step_up": {"current_password": "…", "totp_code": "…"}` in the body. Wrong details → `stepup_failed`, too many
  failed attempts → 429. Accounts that log in with SSO or LDAP get `reauth_required` (login older than 10 minutes; log
  out and log in again).
- **Login with 2FA:** If `totp_code` is missing in `POST /auth/login`, you get 200 with
  `{"need_two_factor": true, "two_factor_token": "…"}` and no session yet. Then send the code together with the
  `two_factor_token`, which is valid for 5 minutes, to `POST /auth/login/2fa`.
- **Login with LDAP enabled:** `POST /auth/login` first checks for a local password, then asks the directory. If LDAP is
  not reachable or configured incorrectly, every attempt without a valid local password gets 503
  (`Der Anmeldedienst (LDAP) ist nicht erreichbar. …` or `Die LDAP-Anmeldung ist fehlerhaft konfiguriert – …`) – also
  for local accounts with a wrong password, so that nobody can find out which local accounts exist. Each of these
  attempts counts as a failed attempt. Local accounts with the correct password can still log in.
- **OIDC linking:** A link (`POST /auth/me/sso/oidc/link`) that was started before "Revoke all access" or a password
  reset by an admin ends with `sso_error=link_failed` on return. Existing links are kept when access is revoked.

### Rate limits

| What | Limit | Answer |
|---|---|---|
| login, 2FA, passkey, LDAP linking, step-up, LDAP connection test with a test password (`POST /settings/sso/test`) | 25 failed attempts per IP (IPv6 per /64) **or** 5 per username in 15 minutes | 429 |
| OIDC start/return | 20 failures per IP in 5 minutes | redirect with `sso_error=rate_limited` |
| propagation check, DNSKEY check and parent zone check | 10 uncached checks per user and minute (shared) | 429 with `Retry-After` |
| webhook "Send test" | one test per webhook in 10 seconds; at most one at a time per user and four in total | 429 |
| reset link sent by an admin (`POST /auth/users/{id}/send-reset-link`) | one per user in 60 seconds | 429 |
| DynDNS | see [DynDNS](#dyndns) | `911`/`abuse` |

Other requests with a panel token are not rate-limited.

---

## Error formats and status codes

Most errors come with `detail`, either as text or – if a script should be able to tell the cause – as an object with
`message` and `code`:

```json
{"detail": "Keine Berechtigung für diese Zone"}
```

```json
{"detail": {"message": "…", "code": "lua_updates_disabled", "server": "master-fra1"}}
```

All forms:

| Form | Where | Example |
|---|---|---|
| `detail` as text | most endpoints | `{"detail": "…"}` |
| `detail` as an object with `message` and `code`, with more fields depending on the cause | known PowerDNS causes (`server`, `record`, `type`), creating a zone and zone import (`results`), DNSSEC safety rules (`force_possible`), rollback (`conflicts`), SOA repair, step-up, captcha failure | `{"detail": {"message": "…", "code": "last_active_key", "force_possible": true}}` |
| `detail` as an object with `message` and `issues` or `conflicts` | bulk; the code of each entry is in `issues[].code` | `{"detail": {"message": "…", "issues": [{"code": "cname_conflict", …}]}}` |
| `detail` as a list | validation errors (422) | `{"detail": [{"loc": ["body", "ttl"], "msg": "…", "type": "…"}]}` |
| `code` next to `detail` | changed target without a new secret (400, with `fields`), changing your own password (400), `pdns_unreachable` in the next form | `{"detail": "…", "code": "secret_reentry_required", "fields": ["url"]}` |
| `error`, `server` and `detail` | PowerDNS error that an endpoint does not handle itself | `{"error": "PowerDNS API Error", "server": "master-fra1", "detail": "…"}` (no PowerDNS internals for 5xx) |
| only `error` | `GET` on unknown paths under `/api/`, `/metrics` while switched off, unexpected input errors | `{"error": "Not found"}` (404), `{"error": "…"}` (400) |
| `result` and `detail` | DynDNS (JSON) | `{"result": "badip", "detail": "…"}` |

This is how a script reads code and text from any of these answers:

```python
def read_error(body: dict) -> tuple[str | None, str]:
    detail = body.get("detail") or body.get("error") or ""
    if isinstance(detail, dict):  # {"message": …, "code": …}
        return detail.get("code"), detail.get("message", "")
    if isinstance(detail, list):  # validation (422)
        return None, "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in detail)
    return body.get("code"), detail
```

### Message language

Unless you ask for something else, the backend answers as before: German messages, validation texts (422) mostly in
English. With the optional header `X-UI-Language`, error texts and messages come in the language you want (from 3.0.2):

```bash
# endpoint for browser sessions only: answers with 403 and an English text
curl -sS -H "$H_AUTH" -H "X-UI-Language: en" "$DNSMGR/api/v1/auth/me/totp/status"
```

- **Values:** `de`, `en`, `sr`, `hr`, `bs`, `hu`. A region is ignored (`en-US` counts as `en`), an unknown value counts
  as not set. `Accept-Language` is not used. If a translation is missing, you get the English text, otherwise the German
  one.
- JSON answers then also carry `Content-Language` and `Vary: X-UI-Language`. Files, CSV, `/health` and the Prometheus
  output do not change.
- For 422, only `msg` is translated; `loc`, `type`, `input` and `ctx` stay the same.
- An unexpected server error (500) is JSON with `detail` if you send the header, and the text `Internal Server Error` if
  you do not.
- The audit log, the server log, stored webhook errors and webhook contents stay German.
- Your own origins (`ALLOWED_ORIGINS`) may send the header without any further setting.

**Evaluate the status code and `code`, not the text:** Texts can change with every version and language.

### Machine-readable codes

| `code` | Status | Meaning |
|---|---|---|
| `pdns_unreachable` | 503, 504, 502 | PowerDNS not reached (`server`): 503 = no connection, nothing was sent; 504 = no answer in time and 502 = connection lost, for changes the outcome is open (read the zone again). The address of the PowerDNS server is only in answers to admins |
| `lua_updates_disabled` | 409 | PowerDNS 5.1 or newer does not accept changes to LUA records (`server`), see [LUA records](#powerdns-51-allowing-lua-changes) |
| `zone_record_unreadable` | 422 | PowerDNS cannot parse a stored record, so the zone cannot be read (`server`, `reason` = the reason given by PowerDNS, in English; from PowerDNS 5.1 also `record` and, where it can be determined, `type`), see [Records](#records-powerdns-cannot-parse) |
| `name_escape_unsupported` | 422 | a name in the value contains an escaped dot or an escaped space (`\.`, `\032`); PowerDNS 5.1 or newer would change it, so nothing is written (`server`) |
| `zone_create_failed` | 4xx or 502 | the zone was not created on any server, reason per server in `results`, see [Zones](#zones) |
| `zone_import_failed` | 4xx or 502 | the import did not succeed on any server, reason per server in `results`, see [Importing a zone file](#importing-a-zone-file) |
| `last_active_key`, `last_active_sep`, `last_published_sep`, `parent_ds_present` | 409 | [DNSSEC](#dnssec) safety rule, can be overridden with `force` |
| `rollback_conflict` | 409 | zone changed since the history entry, can be overridden with `force` |
| `legacy_format`, `failed_action`, `not_record_change`, `incomplete`, `no_changes`, `only_excluded_records`, `zone_recreated`, `dyndns_repair` | 422 | history entry cannot be [rolled back](#zone-history-and-rollback) |
| `nothing_to_do`, `soa_changed` | 409 | SOA repair: hostmaster is already correct or has changed in the meantime |
| `server_unknown`, `zone_missing`, `server_not_loaded`, `read_only`, `secondary_zone`, `pdns_error` | 404, 404, 503, 403, 400, 4xx/502 | SOA repair: server or zone missing, server not loaded or "Save: No", secondary zone, error from PowerDNS |
| `stepup_required`, `stepup_failed`, `reauth_required` | 403 | confirmation missing or wrong, login too old (browser session only) |
| `secret_reentry_required` | 400 | target address changed, enter the secret again (fields in `fields`) |
| `current_password_wrong`, `password_unchanged` | 400 | changing your own password (`PUT /auth/me/password`) |
| `captcha_unreachable`, `captcha_timeout`, `captcha_provider_error`, `captcha_invalid_response`, `captcha_error` | 503 | captcha check failed for technical reasons (login, registration, forgotten password); a rejected or expired captcha is 400 with text |

The codes in `issues` are listed under [Bulk changes](#bulk-changes), those of deliveries under [Webhooks](#delivery).

### Status codes

| Status | Meaning |
|---|---|
| 200 / 201 | success; 201 when creating tokens, webhooks, servers and users. With several PowerDNS servers, also check `details` |
| 400 | invalid request, among others `secret_reentry_required`, nothing selected to revoke, no server with "Save: Yes", invalid character in a zone file (import), a lone UTF-16 surrogate (e.g. `\ud800` in the JSON) in a field |
| 401 | not logged in, token invalid, paused, expired or revoked, session expired |
| 403 | no permission: zone permission, read token, zone outside the token scope, admin endpoint without `allow_admin`, session required, server with "Save: No", LUA policy, CSRF, password change pending, step-up |
| 404 | server, zone, record, value, entry or token not found (webhooks and tokens of others behave as if they did not exist); unknown path with `GET` |
| 405 | method not allowed for this path; also every unknown path if the method is not `GET` |
| 409 | conflict: zone changed since the preview/entry (`expected`, rollback), DNSSEC safety rule, `parent_ds_present`, presigned zone, LUA changes blocked on the server, blocked DynDNS secret, unreadable API key, setting locked by an environment variable |
| 422 | validation (body, type `TYPEnnn`, TTL, LUA content), value rejected by PowerDNS (`detail` names the record and the reason), blocking bulk issues, record that cannot be parsed, history entry that cannot be rolled back |
| 429 | rate limit (see above) |
| 500 | unexpected error in the backend, details only in the server log |
| 502 | error in the connection to PowerDNS, unexpected error from PowerDNS, or none of the servers accepted the change |
| 503 | PowerDNS not reachable (connection refused) or server not loaded, database or encryption not available, LDAP not reachable or configured incorrectly (login), audit entry for showing a key cannot be written, captcha provider failing |
| 504 | PowerDNS does not answer in time (30 seconds) |

**Errors from PowerDNS** always arrive as readable text, never as raw JSON; if PowerDNS reports several reasons, up to
five of them are in the text. The status is the one from PowerDNS (usually 422), or 502 if the API key of a
server is wrong, for example with this text in `detail`:

```json
{"detail": "RRset x.example.org. IN A: Name is out of zone"}
```

---

## Several PowerDNS servers (fan-out)

If several servers have "Save: Yes" (`allow_writes`) and hold the same zone, the panel writes to all of them:

1. First to the **server in the URL** (the "primary"). If it is set to "Save: No" → 403, if it does not exist → 404 (up
   to 3.0.1: 403 for single records), if it is not loaded → 503. If it fails, the other servers are **not** touched and
   the request ends with the error (missing zone → 404).
2. Then to every other writable server, **each based on its own current state**: single-record endpoints read the RRset
   of the respective server and change only the value concerned; values that exist only there are kept. Bulk applies the
   plan as one atomic change per server.
3. If the connection to the primary breaks after sending, the panel reads the zone again to see whether the change
   arrived.

DNSSEC operations and NOTIFY only run against the server in the URL. `details` shows the result per server:

| Status | Meaning |
|---|---|
| `saved` / `deleted` | written or deleted |
| `skipped (zone not present)` | the server does not hold the zone |
| `skipped (read-only)` | the server is set to "Save: No" |
| `skipped (no matching content)` | the value to change or delete does not exist there |
| `skipped (no changes needed)` | the server already has the target state |
| `skipped (not loaded: api key unreadable)`, `skipped (not loaded: api key empty)` | the server is configured but not loaded (API key cannot be decrypted or is empty) – nothing was changed there |
| `error: <text>` | error on this server with a readable reason |
| `error: unklar – bitte Zone neu laden` | connection to the primary lost, outcome unknown ("unclear – please reload the zone") |

In a script, only check the beginning of the value (`saved`, `deleted`, `skipped (`, `error: `). It is the same in every
language; the text after it may change, and with `X-UI-Language` it comes in the language you asked for.

```json
{
  "message": "Record 'www.example.com.' (A) created/updated in zone 'example.com.'",
  "details": {"master-fra1": "saved", "master-ams1": "saved", "backup-1": "skipped (not loaded: api key unreadable)"}
}
```

**`primary_outcome`** is in the audit entry of every record change (`details.primary_outcome`) and in the answer of a
rollback: `ok`, `verified_after_timeout` (connection lost, change confirmed by reading again), `unknown` (outcome
unclear) or `failed`.

So an answer with 200 only means that the server in the URL has the change. Whether it arrived everywhere is shown only
in `details`.

---

## Records

| Action | Call | What it does |
|---|---|---|
| Read | `GET /records/{server}/{zone}` | `record_count`, `records` (one row per value: `name`, `type`, `ttl`, `content`, `disabled`) and `rrsets` (PowerDNS format) |
| Create | `POST /records/{server}/{zone}` | adds values to the existing RRset (on each server based on its state); the TTL applies to the whole RRset |
| Change | `PUT /records/{server}/{zone}` | replaces exactly one value `old_content` with `new_content` (+ `ttl`, `disabled`) |
| Delete | `DELETE /records/{server}/{zone}/delete` | with `content`: only this value; without: the whole RRset (200 even if it does not exist) |

- **Types:** A, AAAA, CNAME, MX, TXT, NS, SOA, SRV, CAA, PTR, ALIAS, DNAME, LOC, NAPTR, SSHFP, TLSA, DS, DNSKEY, NSEC,
  NSEC3, NSEC3PARAM, RRSIG, SPF, OPENPGPKEY, HTTPS, SVCB, LUA. Other types → 422 `Unknown record type: …`, generic forms
  such as `TYPE65402` → 422.
- **TTL:** 60–604800 seconds (default 3600).
- **Always send `ttl` and `disabled` with a change:** If the fields are missing in a `PUT`, the defaults 3600 and
  `false` apply, not the current state. The `ttl` applies to the whole RRset.
- **Values** use zone file notation: TXT, SPF and the values of CAA in quotes (`"v=spf1 -all"`, in the JSON
  `"\"v=spf1 -all\""`), targets as an FQDN with a trailing dot (`10 mail.example.com.`). Whatever PowerDNS rejects comes
  back as 422 with the record and the reason.
- **`manage_ptr`** (optional, only A/AAAA): also maintain the PTR in a reverse zone managed by the panel; if the field
  is missing, the admin default applies (off out of the box). If PTR maintenance ran, `details` also contains `ptr`
  (list of results per IP). See [PTR maintenance](#ptr-maintenance).
- **Deleting:** `content` can have at most 65535 characters (more → 422).
- **Errors:** zone missing on the server in the URL → 404; value not found → 404 (`Wert '…' nicht im RRset … vorhanden`
  or `Original record content not found in …`); unknown server → 404, server "Save: No" → 403; value rejected by
  PowerDNS, e.g. a CNAME next to other types → 422; not reachable → 503, timeout → 504 (both with `pdns_unreachable`).
- Every successful change writes an audit entry (`CREATE`, `UPDATE`, `DELETE`, format v2) and the webhook event
  `record.created|updated|deleted`.

```bash
# Add a value or create the RRset
curl -sS -H "$H_AUTH" -H "Content-Type: application/json" \
  -X POST "$DNSMGR/api/v1/records/master-fra1/example.com." \
  -d '{"name": "www.example.com.", "type": "A", "ttl": 300,
       "records": [{"content": "203.0.113.10", "disabled": false}]}'

# Replace a value
curl -sS -H "$H_AUTH" -H "Content-Type: application/json" \
  -X PUT "$DNSMGR/api/v1/records/master-fra1/example.com." \
  -d '{"name": "www.example.com.", "type": "A", "ttl": 300,
       "old_content": "203.0.113.10", "new_content": "203.0.113.11"}'

# Delete a single value (without "content": the whole RRset)
curl -sS -H "$H_AUTH" -H "Content-Type: application/json" \
  -X DELETE "$DNSMGR/api/v1/records/master-fra1/example.com./delete" \
  -d '{"name": "www.example.com.", "type": "A", "content": "203.0.113.11"}'
```

### Umlauts and other special characters

From 3.0.2, the panel writes characters outside ASCII as `\DDD` per UTF-8 byte, because PowerDNS 5.1 rejects them
otherwise (`ü` = `\195\188`). The DNS answer is the same. This applies to all types except LUA, inside the quotes:

```bash
curl -sS -H "$H_AUTH" -H "Content-Type: application/json" \
  -X POST "$DNSMGR/api/v1/records/master-fra1/example.com." \
  -d '{"name": "info.example.com.", "type": "TXT", "ttl": 300,
       "records": [{"content": "\"Café Zürich\""}]}'
```

- **Reading:** The API returns the content the way PowerDNS stores it, here `"Caf\195\169 Z\195\188rich"` (with doubled
  backslashes in the JSON). Values from before 3.0.2 and imported values can still contain plain umlauts; they are
  rewritten the next time the RRset is changed.
- **Both spellings are the same value:** `old_content` in `PUT`, `content` in `DELETE` and all bulk fields accept both,
  and adding a value never creates a duplicate.
- **Values stored twice:** An import or a direct change in the database can leave the same value in an RRset twice;
  PowerDNS then rejects every change to it as a duplicate. The panel merges such values the next time the RRset is
  changed. If one copy was active and one disabled, the value stays active. If you disable it with `PUT`, that applies
  to all copies. A `PUT` to a value that already exists in the RRset is still an error (422).
- **Long texts:** A string in the DNS can be at most 255 bytes long. If a long text contains umlauts, the panel splits
  it into several strings by itself; plain ASCII texts go to PowerDNS unchanged.
- **Names and targets** with umlauts must be given in Punycode (`xn--…`), otherwise you get 422.

If your script compares values, it helps to turn `\DDD` back into readable text:

```python
import re

def readable(content: str) -> str:
    def byte(m: re.Match) -> bytes:
        return bytes([int(m[1])]) if len(m[1]) == 3 else m[0]
    raw = re.sub(rb"\\(\d{3}|.)", byte, content.encode())
    return raw.decode("utf-8", "replace")
```

### Search

`GET /search/{server}` searches one server, `GET /search` searches all of them. Both only show what the caller may read.

| Parameter | Meaning |
|---|---|
| `q` | search text, 1–200 characters |
| `max_results` | 1–1000 (default 100) |
| `object_type` | `all` (default), `zone`, `record` or `comment` |

- **Without wildcards**, the search looks for parts of names and values: `Zürich` finds `"Café Zürich"`, no matter
  whether the value is stored with the umlaut or as `\DDD`. You can search in both spellings.
- **With `*` or `?`**, the pattern must match the whole name or value. Values of TXT records start with a quote, so
  `*Zürich*` finds the value but `Zürich*` does not.
- **Answer** per server: `count`, `truncated` (more hits than `max_results`) and `results` (`object_type`, `zone`,
  `name`, `type`, `ttl`, `content`, `disabled`). When you search all servers, you find this per server in `servers`; a
  server that does not answer gets an `error` there, and the request still returns 200.
- **A record that cannot be parsed** among the hits: PowerDNS aborts the search, and `GET /search/{server}` answers with
  422. Only answers to admins give the reason (`zone_record_unreadable`), because the record can be in someone else's
  zone.

```bash
curl -sS -G -H "$H_AUTH" "$DNSMGR/api/v1/search" --data-urlencode "q=Zürich" -d object_type=record
```

### Records PowerDNS cannot parse

If PowerDNS cannot parse a stored record (for example a NAPTR with `\1` instead of `\\1`, which older versions still
accepted), it no longer reads the whole zone. Reading records, zone details, export, bulk and the import preview then
answer with 422 and `zone_record_unreadable`. From PowerDNS 5.1, `record` contains the name. With 4.9 and 5.0, PowerDNS
only gives the reason (`reason`); `pdnsutil check-zone example.com` on the PowerDNS server then shows the record.

To fix it, delete the affected RRset **without** `content` (`DELETE …/delete` with `name` and `type`) and create it
again with a valid value. You cannot change or extend such an RRset. The typical trigger is an upgrade to PowerDNS 5.1:
check your zones afterwards with `pdnsutil check-zone`, or fetch each of them once with `GET /records/{server}/{zone}`.

---

## Bulk changes

`POST /records/{server}/{zone}/bulk` changes many RRsets in one step (one atomic change per server).
`POST /records/{server}/{zone}/bulk/preview` only calculates the same change. Both need write permission for the zone.

| Field | What it does |
|---|---|
| `create` | **replace the RRset completely** (`name`, `type`, `ttl`, `records`; `records` must not be empty) |
| `delete` | with `content`: remove one value; without: delete the whole RRset |
| `merge` | add values; `ttl: null` keeps the existing TTL (new RRset: `default_ttl`) |
| `set_ttl` | set the TTL of an RRset (`name`, `type`, `ttl`) |
| `set_disabled` | enable or disable one value (`name`, `type`, `content`, `disabled`) |
| `default_ttl` | TTL for new RRsets from `merge` (default 3600) |
| `expected` | list `{name, type, fingerprint}` from the preview; a difference → 409 |
| `force` | ignore differences from `expected` (shown in the audit log as `forced`) |
| `manage_ptr` | PTR maintenance for A/AAAA (applies to the whole request) |
| `source`, `mode` | only for the audit log and webhooks (`api`/`selection`/`text`; `merge`/`replace`/`sync_scope`) |

Rules and limits: at most 5000 entries and 1000 changed RRsets per request; `content` in `delete` and `set_disabled` can
have at most 65535 characters. An RRset may appear either once "absolutely" (`create` or `delete` without `content`) or
any number of times "relatively" (`delete` with `content`, `merge`, `set_ttl`, `set_disabled`), but not both. Empty
request → 422.

**Preview:** body `{"ops": {…as for /bulk…}}` or
`{"text": {"content": "<BIND lines>", "mode": "merge"|"replace"|"sync_scope", "scope": [{name, type}], "default_ttl": 3600}}`
(at most 1,000,000 characters and 20,000 lines; `sync_scope` needs `scope`). Answer: `changes` (before/after per RRset),
`issues`, `summary`, `blocking`, `peers` (other servers that would be written to), `skipped_servers` (server and reason)
and `ops` – the finished body for `/bulk` including `expected` (fingerprint per RRset involved). The preview answers
with 200 even if there are problems: then `blocking` is `true` and `ops` is `null`.

**`issues`** contains for each problem `code`, `severity` (`error` blocks, `warning` does not), `message`, `line` (for
text), `name`, `type` and `params`:

| `code` | Meaning |
|---|---|
| `empty_input`, `parse_error`, `scope_invalid` | nothing to do, line cannot be read, scope invalid |
| `value_missing`, `rrset_missing` | value or RRset to change does not exist |
| `cname_conflict`, `cname_multi`, `apex_cname`, `apex_ns_delete`, `soa_forbidden` | rules of the zone violated |
| `lua_forbidden` | the LUA policy of the panel forbids the change |
| `lua_updates_disabled` | a target server does not accept LUA changes (`params.server`), even if it is only one of the other servers |
| `name_escape_unsupported` | escaped dot or escaped space in a name (`params.server`, `params.value`) |
| `too_many_changes` | more than 1000 changed RRsets (`params.max`) |
| `ttl_range`, `dnskey_managed` | notes (`warning`) |

**Answer of `/bulk`:** `details` with `created`, `deleted`, `changed_rrsets`, `unchanged_rrsets`, `fanout` (status per
server), `peer_drift` (for every other server, the number of operations that already matched the target there),
`audit_id` and, with PTR maintenance, `ptr`. If nothing changed, `audit_id` is `null`.

| Error | Meaning |
|---|---|
| 404 `{"message", "issues"}` | value or RRset to delete is missing on the primary |
| 409 `{"message", "conflicts"}` | state differs from `expected`, or a changed RRset has no fingerprint |
| 409 `{"message", "code"}` | `lua_updates_disabled`: the server in the URL does not accept LUA changes |
| 422 `{"message", "issues"}` | empty request, invalid values (static check), blocking problems (CNAME conflict, apex NS, SOA, …) |
| 422 `{"message", "code"}` | `zone_record_unreadable` or `name_escape_unsupported` |
| 422 (validation list) | body errors such as `create` with an empty `records` list, duplicate or contradictory operations for an RRset, more than 5000 entries |
| 403 | the LUA policy forbids the LUA change |

If `/bulk` fails on the first server, the error audit entry `BULK_UPDATE` contains `details.applied = false` if nothing
was written for certain, and `details.applied = "unknown"` if the outcome is unclear (`primary_outcome: "unknown"`).

```bash
# Replace all www A values and delete one TXT value (if the TXT value is missing: 404, nothing is changed)
curl -sS -H "$H_AUTH" -H "Content-Type: application/json" \
  -X POST "$DNSMGR/api/v1/records/master-fra1/example.com./bulk" \
  -d '{"create": [{"name": "www.example.com.", "type": "A", "ttl": 300,
                   "records": [{"content": "203.0.113.20"}, {"content": "203.0.113.21"}]}],
       "delete": [{"name": "example.com.", "type": "TXT", "content": "\"old-verification\""}]}'
```

---

## Zones

- `GET /zones/{server}` – zones of the server (only visible ones), for each zone among others `name`, `kind`, `serial`,
  `edited_serial`, `notified_serial`, `dnssec`, `account`, `masters`; `GET /zones/{server}/{zone}/detail` – zone with
  RRsets.
- `POST /zones` (admin; with a token `allow_admin` and zone scope) – body `name`, `kind` (`Native`|`Master`|`Slave`),
  `nameservers`, `masters`, `soa_edit_api`, `servers` (empty = all writable ones), `enable_dnssec`, `dnssec_options`
  (like the body of DNSSEC `enable`, invalid → 422). `nameservers` may be empty, and the trailing dot does not matter;
  if you give any, the SOA gets `hostmaster.<zone>` as hostmaster. `details` per server: `created`, `synced` (zone
  already exists, e.g. shared database), `skipped (read-only)`, `error: …`, `created; dnssec-skipped` (DNSSEC only on
  the first server where the zone was created), `created; dnssec-error: <reason>`. If creating the zone fails on every
  server, you get an error with the `code` `zone_create_failed` and the reason per server in `results`: the 4xx status
  PowerDNS gave everywhere, otherwise 502 (up to 3.0.1: 200 with `error: …` in `details`). Partial successes still only
  show in `details`.
- `PUT /zones/{server}/{zone}` – `kind`, `masters`, `account` only for admins; event `zone.updated`.
- `DELETE /zones/{server}/{zone}` (admin) – deletes on this server; zone permissions and token scopes are removed once
  no other server holds the zone.
- `POST /zones/{server}/{zone}/notify` (write permission) – NOTIFY from the given server to the name servers of the zone
  and the recipients configured in PowerDNS (`also-notify`). 200 means that PowerDNS accepted the job, not that a
  secondary reacted. PowerDNS 4.9 to 5.1 accept it for every zone kind, including Native. If PowerDNS refuses → 422 with
  an explanation. Audit `ZONE_NOTIFY`.
- `GET /zones/{server}/{zone}/export` (read permission) – `{zone, server, format: "bind", content, filename}`; audit
  `ZONE_EXPORT`.
- `GET /zones/{server}/{zone}/soa-check` (read permission) and `POST /zones/{server}/{zone}/soa-repair` (write
  permission), from 3.0.1 – checks or corrects the SOA hostmaster of zones that were created with versions 2.2.0 to
  2.4.1 and at least two name servers (the hostmaster points to the second name server instead of `hostmaster.<zone>`).
  The repair changes only this field and writes to all writable servers of the zone (secondary zones are not touched).
  Admin: `GET /zones/maintenance/soa-check` lists affected zones (every zone is checked on a server that does not hold
  it as a secondary zone, writable servers first), `POST /zones/maintenance/soa-repair` repairs a list one after the
  other (at most 25 zones per call, more → 422; split larger numbers into several calls so that no call runs into the
  timeout of a reverse proxy; result per zone).
- `POST /zones/import/preview` and `POST /zones/import` (admin) – see [Importing a zone file](#importing-a-zone-file).

### Importing a zone file

`POST /zones/import` creates a **new** zone from a BIND zone file, on every writable server. A zone that already exists
is never changed. `POST /zones/import/preview` only calculates the same thing.

```bash
curl -sS -H "$H_AUTH" -H "Content-Type: application/json" \
  -X POST "$DNSMGR/api/v1/zones/import" --data-binary @- <<'EOF'
{"name": "example.net", "kind": "Native",
 "content": "$TTL 3600\n@ IN NS ns1.example.com.\n@ IN NS ns2.example.com.\nwww 300 IN A 192.0.2.10\n"}
EOF
```

- **`nameservers`** (list, optional) is only needed if the file itself contains no NS records for the zone. The trailing
  dot does not matter. If the file has its own NS records, those apply.
- **Preview:** comparison with the existing zone (`zone_exists`, `import_rrset_count`, `existing_rrset_count`,
  `unchanged_count`, `would_add`, `would_add_total`, `would_remove`, `would_remove_total`), `parse_error` (file cannot
  be read, e.g. `Zeile 7: …`, "line 7", with the line of your file; the answer stays 200) and the LUA fields
  `lua_count`, `lua_issues`, `lua_policy`, `lua_blocked`, `lua_blocked_lines` (at most 50) and `lua_updates_blocked` –
  names of the target servers that will refuse the file because of its LUA records, otherwise `[]`.
- **Result** per server in `details`: `imported`, `synced` (the zone already existed there and stays unchanged) or
  `error: <reason>`. The suffix ` (rectify fehlgeschlagen)` ("rectify failed") means that the zone is there, but
  PowerDNS could not prepare it for DNSSEC. A server on which the import fails does not keep half a zone.

| Status | Meaning |
|---|---|
| 200 | imported or already present on at least one server; individual servers can report `error: …` |
| 400 | no server with "Save: Yes", or the file contains a lone UTF-16 surrogate (e.g. `\ud800` in the JSON) |
| 403 | token without `allow_admin`, or LUA records in the file while the LUA policy is `disabled` |
| 4xx `zone_import_failed` | all servers refused for the same reason, usually 422 for an invalid value |
| 502 `zone_import_failed` | failed on all servers, for different reasons or because of the connection |

```json
{"detail": {"message": "…", "code": "zone_import_failed",
            "results": {"master-fra1": "error: …", "master-ams1": "error: …"}}}
```

Up to 3.0.1, this case returned 200 with `error: …` in `details`. If you only look at the status code, you now notice a
failed import; partial successes still only show in `details`.

With the LUA policy `disabled`, the error text names the affected lines (at most 10, then "…"). The check reads the file
the way PowerDNS does (including `IN IN LUA`, `TYPE065402`, `$GENERATE`, `$INCLUDE`); in case of doubt, it blocks.

---

## DNSSEC

All DNSSEC endpoints work only on the server in the URL. Reading endpoints need read permission; writing ones (and
`GET …/keys/{id}`) need write permission and a server with "Save: Yes" (otherwise 403); presigned zones → 409. Private
keys are never returned.

| Endpoint | Purpose |
|---|---|
| `GET /dnssec/{server}/{zone}/status` | state, `server_version`, keys with key tag and DS status, NSEC/NSEC3, rollover phase, comparison with other servers, hints, `capabilities` (among others `algorithms`, `max_keys`, `parent_ds_check`, `dnskey_check`), `can_write` |
| `POST …/enable` | enable; idempotent (`already_enabled`), only inactive keys → 409 |
| `POST …/disable` | disable (`force`, `bump_serial` in the body) |
| `GET …/keys`, `GET …/keys/{id}` | keys |
| `POST …/keys` | create a key: `keytype` (`csk`/`ksk`/`zsk`), `algorithm`, `bits`, `active` (default `false`), `published` (default `true`); at most 6 per zone, otherwise 409 |
| `PUT …/keys/{id}` | change `active` and/or `published` (`force`, `bump_serial` in the body) |
| `POST …/keys/{id}/activate`, `…/deactivate`, `DELETE …/keys/{id}` | as before, with safety rules; `force` and `bump_serial` as query parameters (`?force=true`) |
| `PUT …/nsec3` | change NSEC/NSEC3 |
| `GET …/ds` | DS records for the registrar |
| `GET …/parent-ds` | DS of the parent zone as seen by the resolvers, compared with each KSK/CSK |
| `GET …/dnskey-check?key_tag=…` | DNSKEY per authoritative name server (`all_ok`, `truncated`); at most 12 `key_tag` and 12 name server names |

**Body of `enable`** (empty body = defaults):

```json
{"key_model": "csk", "algorithm": "ECDSAP256SHA256", "bits": null,
 "nsec_mode": "nsec3", "nsec3_iterations": 0, "nsec3_salt": "-", "nsec3_optout": false, "nsec3narrow": false,
 "bump_serial": null}
```

- `key_model`: `csk` or `ksk_zsk`. `algorithm`: `ECDSAP256SHA256` (default), `ECDSAP384SHA384`, `ED25519`, `ED448`,
  `RSASHA256`, `RSASHA512` (RSA with `bits` 2048, 3072 or 4096). NSEC3 iterations 0–50.
- The 2.x field `nsec3param` (e.g. `"1 0 1 ab"`, `""` = NSEC) is still understood and overrides the NSEC fields.
- `bump_serial`: `null` = for zones of kind Master/Producer, raise the SOA serial and send NOTIFY after the change,
  `false` = do not. In `details`, answers contain `serial_bumped`, `serial_auto`, `serial`, `serial_error`, `notified`,
  `notify_error`.
- `serial_auto: true` means that PowerDNS (from 5.0, if `soa_edit_api` is set) raises the serial by itself after the
  change, even with `bump_serial: false`. `serial_bumped` only reports an increase made by the panel.

**Safety rules** (409, can be overridden with `force`, which is then shown in the audit log):

| `detail.code` | Meaning |
|---|---|
| `last_active_key` | last active key of the zone |
| `last_active_sep` | last active KSK/CSK |
| `last_published_sep` | last published active KSK/CSK |
| `parent_ds_present` | only for `disable`: according to the resolvers, the parent zone still publishes a DS (check allowed) |

Format: `{"detail": {"message": "…", "code": "…", "force_possible": true}}`. The audit entry `DNSSEC_DISABLE` contains
`parent_ds` = `not_checked`, `none` or `present_forced`.

**Checks via DNS** (`parent-ds`, `dnskey-check`, safety rule `parent_ds_present`): only after they are allowed under
Settings → Monitoring (external DNS queries; for `dnskey-check` also "Query the zone's authoritative nameservers").
Until then, the endpoints answer with `"enabled": false`. `dnskey-check` asks at most 12 name server names; further ones
appear with `error: "Nicht geprüft (zu viele Nameserver)"` ("not checked, too many name servers"), and then
`truncated: true` and `all_ok: false`. Panel tokens with a zone scope may run the checks. PowerDNS errors appear as
`PowerDNS (<server>): <message>`.

```bash
# Enable DNSSEC with the defaults
curl -sS -H "$H_AUTH" -H "Content-Type: application/json" -X POST \
  "$DNSMGR/api/v1/dnssec/master-fra1/example.com./enable" -d '{}'

# Disable, even if the parent zone still shows a DS (on purpose!)
curl -sS -H "$H_AUTH" -H "Content-Type: application/json" -X POST \
  "$DNSMGR/api/v1/dnssec/master-fra1/example.com./disable" -d '{"force": true}'
```

---

## Zone history and rollback

| Endpoint | Permission | Purpose |
|---|---|---|
| `GET /zones/{server}/{zone}/history` | read | history of the zone across all servers, newest first |
| `GET …/history/{id}` | read | one entry with all `changes` |
| `GET …/history/{id}/rollback-preview` | write | plan against the current state of the server in the URL |
| `POST …/history/{id}/rollback` | write | roll back, optional body `{"force": true}` |

Filters of the list: `limit` (1–200, default 50), `offset`, `action` (comma-separated), `resource_type`, `type`, `name`,
`user_id`, `status` (`success`/`error`), `date_from`, `date_to`, `q` (from 2 characters). The answer contains `total`,
`entries` (each with `version`, `changes` – at most 20 in lists, see `change_count` and `changes_truncated` –,
`can_rollback`, `rollback_blocked_reason`, `revert_of_id`, `reverted_by_id`) and `actors`.

- **Conflict:** If an affected RRset has changed since then → 409
  `{"detail": {"message", "code": "rollback_conflict", "conflicts", "already_reverted_by"}}` (`conflicts` per RRset with
  `expected` and `current`); with `force: true` it is done anyway. RRsets that already match the earlier state do not
  count as a conflict.
- **Nothing to do:** If everything already matches the earlier state → 200 with `details.noop = true`.
- **Success:** `details` with `revert_audit_id`, `rolled_back`, `skipped`, `forced`, `fanout`, `primary_outcome` and,
  with PTR maintenance, `ptr`; audit `RECORD_ROLLBACK` (`revert_of_id`, `ptr` if applicable), event `record.rollback`.
  The change is written to the server in the URL and all writable servers (earlier state of the server in the URL).
- **Cannot be rolled back** → 422 `{"detail": {"message", "code"}}` with `code`: `legacy_format` (entry from before
  3.0), `failed_action`, `not_record_change`, `incomplete`, `no_changes`, `only_excluded_records`, `zone_recreated`,
  `dyndns_repair`. The preview and the list also use `no_write_permission`, `server_read_only`.
- **Never rolled back:** SOA, DNSSEC records (including DS) and `_acme-challenge`. LUA targets are subject to the LUA
  policy and to the [setting on the PowerDNS server](#powerdns-51-allowing-lua-changes).
- **PTRs:** A rollback maintains PTRs like any other change to A/AAAA records if the admin default `auto_default`
  (`/settings/ptr`) is on (off out of the box); there is no separate `manage_ptr` for it. The PTR changes appear as
  entries of their own, `PTR_SYNC` (`source.action = "ROLLBACK"`), in the history of the reverse zone and can be rolled
  back there.
- **Privacy:** Users who are not admins do not see client IPs, token identifiers and PowerDNS error texts; entries from
  before a zone was deleted for good and created again are not visible to them (404).

---

## Audit log

`GET /audit-log` (admin): filters `limit` (1–500, default 50), `offset`, `action` (comma-separated), `resource_type`,
`server_name`, `zone`, `user_id`, `status`, `date_from`, `date_to`, `q` (from 2 characters), `full` (complete details,
then at most 100 entries). Answer `{count, total, offset, limit, entries}`; each entry has `id`, `timestamp`, `action`,
`resource_type`, `resource_name`, `server_name`, `zone_name`, `user_id`, `username`, `actor_username`, `client_ip`,
`details` (without `full`: `changes` cut to 20, `details_truncated`), `status`, `error_message`, `revert_of_id`,
`reverted_by_id`.

- `GET /audit-log/{id}` (admin) – one complete entry.
- `GET /audit-log/export` (admin) – CSV (semicolon, UTF-8 with BOM) with the same filters and `max_rows` (up to 50,000).
  Columns:
  `id;timestamp_utc;action;resource_type;resource_name;server_name;user_id;status;error_message;details_json;zone_name;username;revert_of_id`.
  Cells that start with `=`, `+`, `-`, `@`, tab or CR get a leading `'`.
- `GET|PUT /audit-log/settings` (admin, session only) – `retention_days`: 0 = unlimited, otherwise 7–3650. The clean-up
  runs every hour and is logged as `AUDIT_PURGE`.

**Details format version 2** (record changes, bulk, rollback, DynDNS, PTR):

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

`before`/`after` = `null` means "the RRset did not exist". The earlier fields (`type`, `old`, `new`, `content`,
`records`, `created`/`deleted`) are kept. If the action came through a token, `details.auth` contains
`{"via", "token_id", "token_name", "token_prefix"}` (`via` e.g. `panel_token`, `acme_token`, `dyndns_token`). Entries
from versions before 3.0 have no `details.version`; the zone history lists them as `version: 1` without `changes`
(cannot be rolled back).

**Actions:**

| Area | Actions |
|---|---|
| Records | `CREATE`, `UPDATE`, `DELETE`, `BULK_UPDATE`, `RECORD_ROLLBACK`, `DYNDNS_UPDATE`, `PTR_SYNC` |
| Zone | `CREATE`, `UPDATE`, `DELETE`, `IMPORT`, `ZONE_EXPORT`, `ZONE_NOTIFY` |
| DNSSEC | `DNSSEC_ENABLE`, `DNSSEC_DISABLE`, `DNSSEC_NSEC3_UPDATE`, `KEY_CREATE`, `KEY_ACTIVATE`, `KEY_DEACTIVATE`, `KEY_PUBLISH`, `KEY_UNPUBLISH`, `KEY_UPDATE`, `KEY_DELETE` |
| Login, tokens | `LOGIN`, `LOGIN_FAILED` (with `method`: `password`, `passkey`, `ldap`, `oidc`, with `+totp` if applicable, `setup`), `PANEL_TOKEN_CREATE`, `PANEL_TOKEN_UPDATE`, `PANEL_TOKEN_DELETE`, `DYNDNS_TOKEN_*`, `DYNDNS_AUTH_FAILED`, `ACME_TOKEN_CREATE`, `ACME_TOKEN_DELETE`, `ACME_PRESENT`, `ACME_CLEANUP` |
| Own account | `PASSWORD_CHANGE`, `PASSWORD_RESET`, `TOTP_ENABLE`, `TOTP_DISABLE`, `PASSKEY_ADD`, `PASSKEY_DELETE`, `USER_SSO_LINK` |
| Users | `USER_CREATE`, `USER_UPDATE`, `USER_DELETE`, `ZONE_ACCESS_UPDATE`, `USER_PASSWORD_RESET`, `USER_PASSWORD_RESET_LINK`, `USER_2FA_RESET`, `USER_PASSKEYS_RESET`, `USER_ACCESS_REVOKE`, `USER_CONVERT_LOCAL`, `USER_ROLE_SYNC`, `PANEL_TOKEN_ADMIN_REVOKE` |
| Servers | `SERVER_CREATE`, `SERVER_UPDATE`, `SERVER_DELETE`, `REVEAL_API_KEY` |
| Settings | `SMTP_UPDATE`, `SMTP_TEST`, `CAPTCHA_UPDATE`, `APP_INFO_UPDATE`, `APP_LOGO_UPLOAD`, `SSO_SETTINGS_UPDATE`, `SSO_SETTINGS_TEST`, `DYNDNS_SETTINGS_UPDATE`, `PTR_SETTINGS_UPDATE`, `PROPAGATION_SETTINGS_UPDATE`, `METRICS_SETTINGS_UPDATE`, `METRICS_TOKEN_CREATE`, `METRICS_TOKEN_DELETE`, `LUA_SETTINGS_UPDATE`, `WEBHOOK_CREATE`, `WEBHOOK_UPDATE`, `WEBHOOK_SECRET_ROTATE`, `WEBHOOK_DELETE`, `WEBHOOK_DELIVERY_RETRY` |
| System | `AUDIT_PURGE`, `AUDIT_SETTINGS_UPDATE`, `SECRETS_MIGRATE`, `SECRETS_ROTATE`, `SECRETS_KEY_GENERATED`, `SECRETS_RESET_UNREADABLE`, `SECRETS_DECRYPT_ALL`, `DOWNGRADE_PREPARED` |

`resource_type` values are in lower case (`record`, `zone`, `dnssec_key`, `user`, `settings`, …). Secrets, passwords,
tokens and codes never appear in the audit log.

---

## Propagation check

`GET /zones/{server}/{zone}/propagation?name=&type=&content=` (read permission; also panel tokens with a zone scope).

- Without parameters: compares the serials of the panel servers (serial, `notified_serial`), the authoritative name
  servers of the zone and the configured resolvers. `name` + `type` also compare one record, `content=true` compares the
  complete zone content between the panel servers.
- Name servers and resolvers are only asked after this is allowed under Settings → Monitoring (default resolvers
  1.1.1.1, 8.8.8.8, 9.9.9.9; at most 10, IP addresses only); until then only the panel servers.
- At most 8 seconds per check, results are cached for 10 seconds (`cached`), 10 checks per user and minute (429).
- Answer: `expected_serial`, `checked_at`, `duration_ms`, `timed_out`, `separate_backends` (zone on several writable
  servers with their own database – then equal content counts, not an equal serial), `nameservers`, `external`,
  `sources` (each with `kind`, `label`, `status`, `serial`, `match`, `record_match`, `latency_ms`, `error_code`, `notes`
  …) and `summary` (`total`, `ok`, `mismatch`, `failed`, `skipped`, `in_sync`).
- Errors: reference server unknown or zone missing → 404, not loaded or not reachable → 503, timeout → 504, reports an
  error itself → 502, `name` without `type` or a type that cannot be compared (e.g. LUA) → 422.

---

## LUA records

- **Format:** type `LUA`, content `<target type> "<Lua code>"`, e.g. `A "ifportup(443, {'192.0.2.1', '192.0.2.2'})"`.
  Target types: A, AAAA, CNAME, TXT, MX, SRV, PTR, CAA, NAPTR, LOC, SPF, HTTPS, SVCB, SSHFP, TLSA. At most 4000
  characters in total, on one line, no double quotes in the code (strings in `'…'`). If possible, put the code into a
  single `"…"` section: PowerDNS 4.9 joins several sections with a space, 5.x without.
- **Policy** (Settings → DNS options → LUA records): `admin` (default) – only admins, with a token only if `allow_admin`
  is set; `manage` – everyone with write permission for the zone; `disabled` – nobody. The panel always allows deleting
  (PowerDNS 5.1 or newer only with the [setting below](#powerdns-51-allowing-lua-changes)). Violations → 403
  `LUA-Records dürfen nur Administratoren anlegen oder ändern.` (only administrators may create or change LUA records)
  or `LUA-Records sind in diesem Panel deaktiviert (Einstellungen → DNS-Optionen).` (LUA records are disabled in this
  panel).
- `GET /lua/policy` (logged in, tokens too): `policy`, `can_write`, `reason`, `target_types`, `max_content_length`.
- `GET /lua/server-status[?refresh=true]`: per PowerDNS server `version`, `reachable`, `lua_records`
  (`yes`/`shared`/`no`), `record_updates`, `insert_whitespace`, `geoip_backend`, `edns_subnet_processing`, `exec_limit`,
  `health_checks_interval` and `error`, plus `checked_at` and `cached`; cached for 60 seconds, `refresh` only works for
  admins; only for admins or users with at least one zone permission.
- `GET|PUT /settings/lua` (admin, session only): `{"policy": "admin"|"manage"|"disabled"}`.

Because of the quotes, it is easiest to pass the JSON body as a heredoc:

```bash
curl -sS -H "$H_AUTH" -H "Content-Type: application/json" \
  -X POST "$DNSMGR/api/v1/records/master-fra1/example.com." --data-binary @- <<'EOF'
{"name": "app.example.com.", "type": "LUA", "ttl": 60,
 "records": [{"content": "A \"ifportup(443, {'192.0.2.1', '192.0.2.2'})\""}]}
EOF
```

PowerDNS only evaluates LUA records with `enable-lua-records=yes` (or `shared`) in `pdns.conf`.

### PowerDNS 5.1: allowing LUA changes

From PowerDNS 5.1, changes to LUA records through the API are blocked out of the box – creating, changing **and
deleting**. Add this line on every server the panel writes to, and restart PowerDNS:

```ini
enable-lua-record-updates=yes
```

**Only add it from 5.1 on:** PowerDNS 4.9 and 5.0 do not know the setting and fail to start if it is in `pdns.conf`. Secondaries
need it as well, otherwise they refuse zones with LUA records during the transfer.

- **Checking:** `record_updates` in `GET /lua/server-status` is `true` (allowed), `false` (blocked) or `null` (server
  older than 5.1 and therefore not restricted, or not reachable).
- **Server in the URL blocked** → 409, nothing is changed:
  ```json
  {"detail": {"message": "…", "code": "lua_updates_disabled", "server": "master-fra1"}}
  ```
- **Only another server blocked** → 200, this server reports `error: …` with the reason in `details`.
- The bulk preview (`issues` with `lua_updates_disabled`) and the import preview (`lua_updates_blocked`) show it in
  advance.

---

## DynDNS

### Update

| Endpoint | Answer |
|---|---|
| `GET /nic/update?hostname=<fqdn>[,<fqdn>…]&myip=<ip>` | text, one line per hostname (dyndns2-compatible) |
| `GET /api/v1/dyndns/update?…` | JSON |
| `POST /api/v1/dyndns/update` | JSON; optional body `{"hostname", "myip", "myipv4", "myipv6"}` overrides the query values |
| `GET /api/v1/dyndns/whoami` | checks the token without changing anything (`token_name`, `hostnames`, `allowed_types`, `ttl`, `update_ptr`, `client_ip`) |

- **Token** (`dnsmgr_ddns_…`) as the **basic auth password** (any username) or `Authorization: Bearer`. **Never put it
  in the URL:** If a token or a parameter such as `password`, `token`, `key`, `secret` is in the query string, the
  request is refused with `badauth` and a valid token is blocked immediately (`DYNDNS_TOKEN_REVOKED`); it then needs a
  new secret.
- **IP addresses:** `myip` (comma-separated, IPv4 and/or IPv6), `myipv4`, `myipv6`; placeholders such as `<ipaddr>` are
  ignored. If you give none, the client IP is used (behind a proxy only with `TRUST_PROXY_HEADERS=true`). Private
  addresses only if an admin allows them.
- Without `hostname`, the only hostname of the token is used. At most 20 hostnames.
- Unchanged values write nothing (`nochg`), do not raise the serial and create no audit entry. If the zone is on several
  writable servers, an outdated server is brought up to date (`nochg`, audit with `details.repair`).

| Code | Meaning | HTTP (text / JSON) |
|---|---|---|
| `good <ip>[,<ip>]` | changed | 200 |
| `nochg <ip>[,<ip>]` | unchanged | 200 |
| `badauth` | token missing, wrong, disabled or blocked; DynDNS switched off globally; token in the URL; browser request from another site | 401 or 403 |
| `nohost` | hostname not in the token, not a managed zone, or no write permission | 200 |
| `notfqdn` | not a valid hostname; `hostname` missing although the token has several | 200 / 200, without `hostname` 400 |
| `numhost` | more than 20 hostnames | 200 / 400 |
| `badrequest` | body of `POST` is not valid JSON | – / 400 |
| `badip` | IP invalid, not allowed (e.g. private) or type not allowed for the token | 200 / 400, 200 if the type is not allowed |
| `dnserr` | PowerDNS refused (e.g. CNAME at the name) | 200 |
| `911` | PowerDNS not reachable, internal error or too many requests – the client should try again later | 429 (rate limit) or 503 (all hostnames `911`), with `Retry-After` |
| `abuse` | the token exceeds the limit many times over | 429 |

Limits: A valid token may send 30 requests in 5 minutes, above that `911`, from 300 `abuse`. Requests without a valid
token: after 20 failed attempts in 15 minutes (or 120 requests in 5 minutes), the IP (IPv6 per /64) is rate-limited; a
valid token still works from this IP. The limits apply per backend process.

JSON answer (each hostname also has `detail`, `ptr` and `repair`, otherwise `null`; refused requests only have `result`
and `detail`):

```json
{"result": "good", "client_ip": "198.51.100.7", "ip_source": "param",
 "hosts": [{"hostname": "home.example.com.", "zone": "example.com.", "result": "good", "ips": ["198.51.100.7"],
            "changes": [{"type": "A", "status": "updated", "old": ["198.51.100.4"], "new": "198.51.100.7"}],
            "fanout": {"master-fra1": "saved"}}]}
```

```bash
# FRITZ!Box update URL (any username, password = token):
#   https://dns.example.com/nic/update?hostname=<domain>&myip=<ipaddr>,<ip6addr>
curl -sS -u "dyndns:dnsmgr_ddns_…" "https://dns.example.com/nic/update?hostname=home.example.com"
```

### Managing tokens (session only)

`GET|POST /api/v1/dyndns/tokens`, `PUT|DELETE /api/v1/dyndns/tokens/{id}`, `POST …/{id}/rotate` (new secret),
`GET /api/v1/dyndns/zones`; admins also have `GET /api/v1/dyndns/admin/tokens` (they can only enable, disable or delete
tokens of others). To create a token, send
`{"name", "hostnames": […], "allowed_types": ["A", "AAAA"], "ttl": 60, "update_ptr": false}` (TTL 60–86400, at most 50
tokens per user; 403 while DynDNS is switched off globally); the plain text appears once in `plaintext_token`. A token
whose secret is blocked (token in the URL or "Revoke all access") can only be enabled again after `rotate` (`PUT` with
`is_active: true` → 409). Global on/off and private IPs: `GET|PUT /api/v1/settings/dyndns` (admin, session).

---

## PTR maintenance

- `manage_ptr` on the record endpoints and `/bulk` (only A/AAAA): The PTR is set for new values and removed for removed
  or disabled ones – only in reverse zones that a writable panel server holds, and only with the user's write permission
  (including the token scope). A PTR that points to a different name is never overwritten or removed; classless
  delegations (RFC 2317) are detected and left out. PTR problems never abort the actual change.
- Every reverse zone written to gets its own audit entry `PTR_SYNC` (can be rolled back) and the event
  `record.ptr_synced`. In `source`, both name the change that triggered them: `action` (`CREATE`, `UPDATE`, `DELETE`,
  `BULK_UPDATE`, `ROLLBACK`, `DYNDNS_UPDATE`), `zone` (forward zone), `name` (if there is exactly one name) and
  `server`.
- Rolling back in the zone history (`…/history/{id}/rollback`) maintains PTRs according to the admin default; DynDNS
  tokens follow their setting `update_ptr`.
- `GET /ptr/config` – admin default `auto_default` and number of writable reverse zones;
  `GET /ptr/lookup?ip=&name=&server=` – what PTR maintenance would do for an IP (`status`: `ok`, `no_reverse_zone`,
  `classless`, `forbidden`, `error`; `would`: `set`, `unchanged`, `conflict`). Zone names and existing PTRs only with
  read permission for the reverse zone.
- Admin default: `GET|PUT /settings/ptr` (`{"auto_default": false}`, session).

---

## Webhooks

### Management

All paths are under `/api/v1/auth/me/webhooks`; everything except the list needs a browser session.

| Call | Purpose |
|---|---|
| `GET ""` | list with `url_display` (host only), `has_url`, `has_secret`, `scope`, counters, `stats` per status, `available_events`, `event_categories`, `worker_enabled`, `worker_running`, `max_attempts`, `retention_days`, `max_webhooks`. With a token without `url` |
| `POST ""` | create: `name`, `url`, `events` (default `["*"]`), `scope` (`own` or `zones`), `is_active`; answer 201 with `webhook`, the `secret` (shown once) and `warning`. At most 20 webhooks per user |
| `PUT /{id}` | changes only the fields you send; `rotate_secret: true` returns `new_secret` |
| `DELETE /{id}` | also deletes the delivery log |
| `POST /{id}/test` | sends `webhook.test` immediately, also to disabled webhooks; answer 200 with `{success, message, delivery}`, even if the receiver refuses |
| `GET /{id}/deliveries?limit=&offset=&status=&event=` | delivery log, newest first |
| `GET /{id}/deliveries/{delivery}` | with the `body` and `request_headers` that were sent |
| `POST /{id}/deliveries/{delivery}/retry` | send again; 409 if it is already scheduled, the webhook is disabled or the secret cannot be read |

- **`scope`:** `own` = only changes by the owner; `zones` = also changes by others in zones for which the owner has a
  zone permission (admins: all zones). What counts are the permissions at the time the event is queued.
- **`events`:** `*`, a category (`record`, `zone`, `dnssec`, `dyndns` or `record.*`) or individual events from the
  catalog; at most 30 entries. Unknown names → 400.
- Target URLs in private or internal networks are refused (checked at every attempt), unless
  `WEBHOOK_ALLOW_PRIVATE_URLS=true` is set. Redirects are not followed.

### Delivery

- Every event is written to a queue in the same transaction as the change and delivered in the background (`POST`,
  `Content-Type: application/json; charset=utf-8`).
- **Retries:** After a connection error, a timeout or an HTTP status other than 2xx, the next attempt follows after
  about 1, 2, 4, 8 and 16 minutes; after 6 attempts the delivery is `dead`. `Retry-After` with 429/503 is respected (at
  most 1 hour). HTTP 410 and blocked targets end the delivery immediately.
- **At least once, in no fixed order:** Every attempt sends exactly the same body with the same signature. Use the
  header `X-DNS-Manager-Delivery` (or `delivery_id`) to detect duplicate deliveries. One event sent to several webhooks
  has the same `event_id`.
- Status: `queued`, `in_progress`, `succeeded`, `failed` (waiting for a retry), `dead`, `canceled` (webhook disabled or
  deleted, or access revoked). The log is deleted after 30 days.
- Error codes: `http_status`, `redirect`, `gone`, `connect_error`, `timeout`, `total_timeout`, `dns_error`,
  `ssrf_blocked`, `invalid_url`, `internal_error`, `webhook_inactive`, `webhook_deleted`, `owner_inactive`,
  `interrupted`, `secret_unreadable`, `url_unreadable`.
- With `BACKGROUND_WORKERS_ENABLED=false`, events are only collected.

### Headers

| Header | Content |
|---|---|
| `X-DNS-Manager-Signature` | `sha256=<hex>` – HMAC-SHA256 over the raw body with the webhook secret |
| `X-DNS-Manager-Event` | event name |
| `X-DNS-Manager-Delivery` | delivery ID (UUID, stays the same across retries) |
| `X-DNS-Manager-Attempt` | number of the attempt (starting at 1) |
| `User-Agent` | `PDNS-Manager-Webhook/<version>` |

### Payload (version 2)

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

`timestamp` is the time of the event, not of the delivery. `actor_user_id` is kept from version 1, as are the earlier
fields in `data`. The body is ASCII JSON. If it is larger than 512 KiB, the `changes` are removed first
(`changes_truncated`, `changes_count`); if that is not enough, `data` is replaced with `{"truncated": true}`. `changes`
contains at most 200 entries (otherwise `changes_truncated`/`changes_count`).

### Events

| Event | `data` (in addition to `changes`/`fanout`, where present) |
|---|---|
| `record.created` | `server`, `zone`, `name`, `type`, `ttl`, `added`, `ptr` if applicable |
| `record.updated` | `server`, `zone`, `name`, `type`, `ttl`, `old_content`, `new_content`, `ptr` if applicable |
| `record.deleted` | `server`, `zone`, `name`, `type`, `content` (`null` = whole RRset), `ptr` if applicable |
| `record.bulk` | `server`, `zone`, `created`, `deleted`, `source`, `mode`, `changes_total`, `ptr` if applicable |
| `record.rollback` | `server`, `zone`, `reverted_audit_log_id`, `forced`, `ptr` if applicable |
| `record.ptr_synced` | `server`, `zone` (reverse zone), `source` (`action`, `zone` = forward zone, `name`, `server`) |
| `zone.created` | `zone`, `kind`, `nameservers`, `dnssec`, `results` |
| `zone.updated` | `zone`, `server`, `changed` |
| `zone.deleted` | `zone`, `server`, `zone_still_on_other_server` |
| `zone.imported` | `zone`, `kind`, `content_length`, `results` |
| `dnssec.enabled` | `zone`, `server`, `algorithm`, `key_model`, `nsec3param`, `keys` (without private parts, with `ds`) |
| `dnssec.disabled` | `zone`, `server`, `deleted_key_ids` |
| `dnssec.key_created` | `zone`, `server`, `key_id`, `keytype`, `algorithm`, `bits`, `active`, `published`, `key_tag`, `ds` |
| `dnssec.key_activated`, `…_deactivated`, `…_published`, `…_unpublished` | key details (`key_id`, `key_tag`, …) |
| `dnssec.key_deleted` | `zone`, `server`, `key_id`, `key_tag`, `keytype`, `algorithm`, `force` |
| `dnssec.nsec3_changed` | `zone`, `server`, `nsec3param`, `nsec3narrow`, `before` |
| `dyndns.updated` | `server`, `zone`, `hostname`, `type`, `ttl`, `old`, `new`, `token` (`id`, `prefix`, `name`), `ptr` if applicable – only for a real change |
| `webhook.test` | `webhook_id`, `webhook_name`, `message` – only through "Send test", cannot be subscribed to |

Events from the DNSSEC endpoints also contain `serial_bumped`. Logins and changes to users, tokens or settings do not
trigger webhooks.

### Verifying the signature

Always use the **raw** request body, not the parsed JSON.

```python
import hmac, hashlib

SECRET = b"your-webhook-secret"  # from the panel

def verify(raw_body: bytes, signature_header: str) -> bool:
    if not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(SECRET, raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.removeprefix("sha256="))
```

```js
import crypto from "node:crypto";

const SECRET = "your-webhook-secret";

export function verify(rawBody, signatureHeader) {
  if (!signatureHeader?.startsWith("sha256=")) return false;
  const expected = crypto.createHmac("sha256", SECRET).update(rawBody).digest("hex");
  const given = signatureHeader.slice(7);
  if (given.length !== expected.length) return false;
  return crypto.timingSafeEqual(Buffer.from(expected, "hex"), Buffer.from(given, "hex"));
}
```

---

## Metrics

### Prometheus `GET /metrics`

- Off as long as there is no scrape token: then 404. Create the token in the panel under Settings → Monitoring (it is
  shown once and stored encrypted) or set `METRICS_TOKEN` (at least 24 characters) – the panel setting is then locked
  (409).
- Call it with `Authorization: Bearer <token>`; wrong or missing token → 401. The answer is in the Prometheus text
  format.
- Labels use route templates, never actual zone names.

| Metric | Type | Labels |
|---|---|---|
| `pdnsmgr_info` | Gauge | `version` |
| `pdnsmgr_http_requests_total` | Counter | `method`, `route`, `status` |
| `pdnsmgr_http_request_duration_seconds` | Histogram | `method`, `route` |
| `pdnsmgr_pdns_api_requests_total` | Counter | `server`, `method`, `status` |
| `pdnsmgr_pdns_api_request_duration_seconds` | Histogram | `server` |
| `pdnsmgr_pdns_server_up` | Gauge | `server` (servers that are not loaded = 0) |
| `pdnsmgr_pdns_zones` | Gauge | `server` |
| `pdnsmgr_pdns_servers_configured` | Gauge | – |
| `pdnsmgr_database_up` | Gauge | – |
| `pdnsmgr_webhook_deliveries_total` | Counter | `status` (`success`, `retry`, `dead`, `canceled`) |
| `pdnsmgr_webhook_deliveries_pending` | Gauge | – |
| `pdnsmgr_dyndns_updates_total` | Counter | `result` (`good`, `nochg`, `badauth`, `nohost`, `notfqdn`, `numhost`, `badip`, `abuse`, `dnserr`, `911`, …) |
| `pdnsmgr_login_attempts_total` | Counter | `method`, `result` |
| `pdnsmgr_propagation_checks_total` | Counter | `result` (`in_sync`, `out_of_sync`, `failed`, `rate_limited`, `cached`) |
| `pdnsmgr_metrics_auth_failures_total` | Counter | – |
| `pdnsmgr_migration_errors` | Gauge | – |
| `pdnsmgr_background_task_running` | Gauge | `task` |
| `pdnsmgr_secrets_unreadable_reads` | Gauge | `field` |
| `pdnsmgr_dns_resolution_ok` | Gauge | `purpose` (`captcha`, `smtp`, `oidc`, `ldap`); 1 = all hosts can be resolved, 0 = error; only for configured services, checked at most every 60 s (from 3.0.1) |

In addition, there are the standard process metrics of `prometheus_client` (`process_*`, `python_*`).

### More

- `GET /api/v1/metrics` (admin; with a token only if `allow_admin` is set):
  `{app, version, uptime_seconds, api_request_count}`.
- `GET /api/v1/settings/monitoring/status` (admin, session): background tasks, migration errors, servers that are not
  loaded, state of the encryption and, from 3.0.1, `dns`, the DNS self-test of the backend. It only checks hosts from
  the stored configuration that the panel really uses (captcha provider with a site key, SMTP server if SMTP is enabled,
  OIDC issuer and LDAP server if that login is enabled; at most 8 hosts, no IP addresses; captcha and OIDC hosts are
  left out if an HTTPS proxy from the environment applies to them), at most 3 s per host, results are cached for 60 s.
  Fields:
  - `status`: `ok` (all hosts can be resolved), `error` (at least one cannot), `skipped` (no external host configured)
    or `unknown` (settings cannot be read, e.g. database not reachable).
  - `checked`: `[{host, purposes}]`, `purposes` from `captcha`, `smtp`, `oidc`, `ldap`.
  - `failed`: `[{host, purposes, code, error}]`, `code` `temporary`, `not_found`, `timeout` or `error`, `error` =
    message of the resolver.
  - `checked_at`: time (ISO 8601, UTC) of the oldest result used; `null` for `skipped` and `unknown`.
  - `resolv_conf_default_ns`: `true` only for errors if `/etc/resolv.conf` in the container carries the Docker note
    `# Used default nameservers.` (typical after a start before the host's network was up); not an error by itself.

  Only `status: "error"` sets `ok` to `false`; `skipped` and `unknown` do not.
- `GET /health` for uptime checks (see [Basics](#basics)).

---

## ACME / DNS-01

Admins create ACME tokens (`dnsmgr_acme_…`) under **Settings → ACME / Auto-TLS**, with a list of allowed zones. These
tokens can only create and remove `_acme-challenge.*` TXT records in these zones.

- `POST /api/v1/acme/present` and `POST /api/v1/acme/cleanup` with
  `{"domain": "smtp.example.com", "validation": "<value>"}`. Answer 200 with `zone`, `record` (e.g.
  `_acme-challenge.smtp.example.com.`) and `servers` (each with `ok`). `cleanup` may run several times.
- Errors: token missing or invalid → 401, domain not in an allowed zone → 403, no server accepted the record → 502.
- `GET /api/v1/acme/whoami` checks the token (`token_name`, `allowed_zones`, `last_used_at`).
- Ready-made certbot hook: `scripts/certbot-dns-dnsmanager.sh`.

---

## Endpoint overview

All 170 routes of the backend (without `HEAD` and the delivery of the web interface). Paths with `/api/v1`, placeholders
`{server}` = server name, `{zone}` = zone name with a dot. For the column "Access" see
[Access classes](#access-classes-of-the-endpoints).

#### Setup and login

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/api/v1/setup/status` | public | setup status |
| POST | `/api/v1/setup/register` | public | create the first admin (only during setup) |
| POST | `/api/v1/auth/login` | public | login (form: `username`, `password`, optional `totp_code`, `captcha_token`); sets the session cookie; 200 with `need_two_factor` if the 2FA code is missing; 503 if LDAP has a problem |
| POST | `/api/v1/auth/login/2fa` | public | 2FA step (`totp_code`, `two_factor_token` optional) |
| POST | `/api/v1/auth/logout` | public | log out (delete the cookie) |
| POST | `/api/v1/auth/register` | public | self-registration (if enabled) |
| POST | `/api/v1/auth/forgot-password` | public | request a reset link |
| POST | `/api/v1/auth/reset-password` | public | set the password with a reset link |
| POST | `/api/v1/auth/webauthn/login/begin` | public | passkey login (start) |
| POST | `/api/v1/auth/webauthn/login/complete` | public | passkey login (finish) |
| GET | `/api/v1/auth/sso/providers` | public | SSO providers for the login page (without secrets) |
| GET | `/api/v1/auth/oidc/start` | public | start an OIDC login (redirect) |
| GET | `/api/v1/auth/oidc/callback` | public | OIDC return (redirect URI at the provider) |

#### Own account

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/api/v1/auth/me` | logged in | your own account including the block `auth` (type of access, token scope) |
| PUT | `/api/v1/auth/me` | Session | change your profile |
| PUT | `/api/v1/auth/me/password` | Session | change your own password |
| GET | `/api/v1/auth/me/totp/status` | Session | 2FA status |
| POST | `/api/v1/auth/me/totp/begin` | Session | set up 2FA (start) |
| POST | `/api/v1/auth/me/totp/enable` | Session | enable 2FA |
| POST | `/api/v1/auth/me/totp/disable` | Session | disable 2FA |
| GET | `/api/v1/auth/me/webauthn/credentials` | Session | your own passkeys |
| POST | `/api/v1/auth/me/webauthn/register/begin` | Session | register a passkey (start) |
| POST | `/api/v1/auth/me/webauthn/register/complete` | Session | register a passkey (finish) |
| DELETE | `/api/v1/auth/me/webauthn/credentials/{cred_id}` | Session | delete a passkey |
| POST | `/api/v1/auth/me/sso/oidc/link` | Session | link your own account to OIDC |
| POST | `/api/v1/auth/me/sso/ldap/link` | Session | link your own account to LDAP |

#### Panel API tokens

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/api/v1/auth/me/panel-tokens` | Session | your own panel tokens |
| POST | `/api/v1/auth/me/panel-tokens` | Session | create a panel token (plain text once in the answer) |
| PUT | `/api/v1/auth/me/panel-tokens/{token_id}` | Session | change or pause a panel token, set its lifetime |
| DELETE | `/api/v1/auth/me/panel-tokens/{token_id}` | Session | revoke a panel token (for good) |
| GET | `/api/v1/auth/users/{user_id}/panel-tokens` | Session, admin | view the tokens of a user |
| DELETE | `/api/v1/auth/users/{user_id}/panel-tokens/{token_id}` | Session, admin | revoke one token of a user |
| DELETE | `/api/v1/auth/users/{user_id}/panel-tokens` | Session, admin | revoke all tokens of a user |

#### User management

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/api/v1/auth/users` | Admin | user list (with `auth_source`, `panel_token_count`, block `sso`) |
| POST | `/api/v1/auth/users` | Session, admin | create a user |
| PUT | `/api/v1/auth/users/{user_id}` | Session, admin | change a user (you cannot deactivate or demote your own account) |
| DELETE | `/api/v1/auth/users/{user_id}` | Session, admin | delete a user |
| PUT | `/api/v1/auth/users/{user_id}/reset-password` | Session, admin | random password; without a body the user must change it |
| POST | `/api/v1/auth/users/{user_id}/send-reset-link` | Session, admin | reset link by e-mail (valid for 24 h) |
| POST | `/api/v1/auth/users/{user_id}/reset-2fa` | Session, admin | reset the 2FA of a user |
| DELETE | `/api/v1/auth/users/{user_id}/webauthn-credentials` | Session, admin | remove all passkeys of a user |
| GET | `/api/v1/auth/users/{user_id}/access-summary` | Admin | counts of the user's access (tokens, DynDNS, webhooks, passkeys, 2FA) |
| POST | `/api/v1/auth/users/{user_id}/revoke-access` | Session, admin | "Revoke all access" |
| POST | `/api/v1/auth/users/{user_id}/convert-to-local` | Session, admin | convert an SSO/LDAP account to a local account (needs confirmation) |
| PUT | `/api/v1/auth/users/{user_id}/zones` | Session, admin | set zone permissions (`read`/`manage`) |
| GET | `/api/v1/auth/users/{user_id}/zones` | Admin | read zone permissions |

#### Webhooks

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/api/v1/auth/me/webhooks` | logged in | your own webhooks (with a token without target URL) |
| POST | `/api/v1/auth/me/webhooks` | Session | create a webhook (secret once in the answer) |
| PUT | `/api/v1/auth/me/webhooks/{webhook_id}` | Session | change a webhook, `rotate_secret` |
| DELETE | `/api/v1/auth/me/webhooks/{webhook_id}` | Session | delete a webhook (including its delivery log) |
| POST | `/api/v1/auth/me/webhooks/{webhook_id}/test` | Session | send `webhook.test` immediately (at most every 10 s) |
| GET | `/api/v1/auth/me/webhooks/{webhook_id}/deliveries` | Session | delivery log (`limit`, `offset`, `status`, `event`) |
| GET | `/api/v1/auth/me/webhooks/{webhook_id}/deliveries/{delivery_pk}` | Session | one delivery with body and headers |
| POST | `/api/v1/auth/me/webhooks/{webhook_id}/deliveries/{delivery_pk}/retry` | Session | send a delivery again |

#### Servers and search

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/api/v1/servers` | logged in | PowerDNS servers with `version`, `is_reachable`, `allow_writes`; `url` only for admins |
| GET | `/api/v1/servers/{server}` | logged in | server info; `url` only for admins |
| GET | `/api/v1/servers/{server}/statistics` | logged in | PowerDNS statistics (only admins, not with a zone token) |
| GET | `/api/v1/search/{server}` | logged in | search on one server (`q`, `max_results`, `object_type`) |
| GET | `/api/v1/search` | logged in | search across all servers |

#### Zones

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/api/v1/zones/{server}` | logged in | zones of a server (only visible ones) |
| GET | `/api/v1/zones/{server}/{zone}/detail` | Zone: read | zone with RRsets |
| POST | `/api/v1/zones` | Admin | create a zone (on all writable servers or the selected ones) |
| PUT | `/api/v1/zones/{server}/{zone}` | Zone: write | change a zone; `kind`, `masters`, `account` only for admins |
| DELETE | `/api/v1/zones/{server}/{zone}` | Admin | delete a zone on this server |
| POST | `/api/v1/zones/{server}/{zone}/notify` | Zone: write | send NOTIFY (only this server) |
| GET | `/api/v1/zones/{server}/{zone}/export` | Zone: read | export as a BIND zone file (`content`, `filename`) |
| GET | `/api/v1/zones/{server}/{zone}/soa-check` | Zone: read | check the SOA hostmaster (from 3.0.1) |
| POST | `/api/v1/zones/{server}/{zone}/soa-repair` | Zone: write | set the SOA hostmaster to `hostmaster.<zone>` (from 3.0.1) |
| GET | `/api/v1/zones/maintenance/soa-check` | Admin | list zones with a wrong SOA hostmaster (from 3.0.1) |
| POST | `/api/v1/zones/maintenance/soa-repair` | Admin | repair the SOA hostmaster of several zones (from 3.0.1) |
| POST | `/api/v1/zones/import/preview` | Admin | import preview (diff, LUA fields, blocked servers) |
| POST | `/api/v1/zones/import` | Admin | import a zone file as a new zone |

#### Records and bulk

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/api/v1/records/{server}/{zone}` | Zone: read | records of a zone |
| POST | `/api/v1/records/{server}/{zone}/bulk/preview` | Zone: write | bulk preview (writes nothing) |
| POST | `/api/v1/records/{server}/{zone}/bulk` | Zone: write | bulk change |
| POST | `/api/v1/records/{server}/{zone}` | Zone: write | add values to an RRset or create an RRset |
| DELETE | `/api/v1/records/{server}/{zone}/delete` | Zone: write | delete a value (with `content`) or the whole RRset |
| PUT | `/api/v1/records/{server}/{zone}` | Zone: write | replace one value (`old_content` → `new_content`) |

#### Zone history, rollback, propagation

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/api/v1/zones/{server}/{zone}/history` | Zone: read | zone history (filters, `total`) |
| GET | `/api/v1/zones/{server}/{zone}/history/{id}/rollback-preview` | Zone: write | rollback preview |
| POST | `/api/v1/zones/{server}/{zone}/history/{id}/rollback` | Zone: write | roll back a change (`force`) |
| GET | `/api/v1/zones/{server}/{zone}/history/{id}` | Zone: read | one history entry with all `changes` |
| GET | `/api/v1/zones/{server}/{zone}/propagation` | Zone: read | propagation check (`name`, `type`, `content`) |
| GET | `/api/v1/settings/propagation` | Session, admin | external DNS queries, resolvers |
| PUT | `/api/v1/settings/propagation` | Session, admin | allow external DNS queries, set resolvers |

#### DNSSEC

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/api/v1/dnssec/{server}/{zone}/status` | Zone: read | DNSSEC status, keys, rollover phase, hints |
| GET | `/api/v1/dnssec/{server}/{zone}/parent-ds` | Zone: read | DS of the parent zone as seen by the resolvers |
| GET | `/api/v1/dnssec/{server}/{zone}/dnskey-check` | Zone: read | DNSKEY per authoritative name server (`key_tag`, max. 12) |
| GET | `/api/v1/dnssec/{server}/{zone}/ds` | Zone: read | DS records for the registrar |
| GET | `/api/v1/dnssec/{server}/{zone}/keys` | Zone: read | keys (without private parts) |
| POST | `/api/v1/dnssec/{server}/{zone}/keys` | Zone: write | create a key |
| POST | `/api/v1/dnssec/{server}/{zone}/enable` | Zone: write | enable DNSSEC (idempotent) |
| POST | `/api/v1/dnssec/{server}/{zone}/disable` | Zone: write | disable DNSSEC (`force`) |
| PUT | `/api/v1/dnssec/{server}/{zone}/nsec3` | Zone: write | change NSEC/NSEC3 |
| POST | `/api/v1/dnssec/{server}/{zone}/keys/{key_id}/activate` | Zone: write | activate a key |
| POST | `/api/v1/dnssec/{server}/{zone}/keys/{key_id}/deactivate` | Zone: write | deactivate a key (`force`) |
| GET | `/api/v1/dnssec/{server}/{zone}/keys/{key_id}` | Zone: write | one key (without its private part) |
| PUT | `/api/v1/dnssec/{server}/{zone}/keys/{key_id}` | Zone: write | change `active`/`published` (`force`) |
| DELETE | `/api/v1/dnssec/{server}/{zone}/keys/{key_id}` | Zone: write | delete a key (`force`) |

#### LUA and PTR

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/api/v1/lua/policy` | logged in | LUA policy and `can_write` for the caller |
| GET | `/api/v1/lua/server-status` | logged in | LUA status and version per PowerDNS server (at least one zone permission; `refresh` only for admins) |
| GET | `/api/v1/ptr/config` | logged in | PTR default and number of writable reverse zones |
| GET | `/api/v1/ptr/lookup` | logged in | preview of PTR maintenance for an IP (`ip`, `name`, `server`) |

#### DynDNS

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/api/v1/dyndns/update` | DynDNS token | DynDNS update, JSON answer |
| POST | `/api/v1/dyndns/update` | DynDNS token | DynDNS update, optional JSON body |
| GET | `/api/v1/dyndns/whoami` | DynDNS token | check a DynDNS token without changing anything |
| GET | `/api/v1/dyndns/info` | logged in | limits and base URL for the DynDNS card |
| GET | `/api/v1/dyndns/zones` | Session | zones in which hostnames can be allowed |
| GET | `/api/v1/dyndns/tokens` | Session | your own DynDNS tokens |
| POST | `/api/v1/dyndns/tokens` | Session | create a DynDNS token (plain text once) |
| PUT | `/api/v1/dyndns/tokens/{token_id}` | Session | change a DynDNS token (admins only `is_active` for those of others) |
| POST | `/api/v1/dyndns/tokens/{token_id}/rotate` | Session | new secret |
| DELETE | `/api/v1/dyndns/tokens/{token_id}` | Session | delete a DynDNS token |
| GET | `/api/v1/dyndns/admin/tokens` | Session, admin | all DynDNS tokens with their owners |
| GET | `/nic/update` | DynDNS token | DynDNS update (dyndns2, text answer) |

#### ACME

| Method | Path | Access | Purpose |
|---|---|---|---|
| POST | `/api/v1/acme/present` | ACME token | create the `_acme-challenge` TXT record (`domain`, `validation`) |
| POST | `/api/v1/acme/cleanup` | ACME token | remove the `_acme-challenge` TXT record |
| GET | `/api/v1/acme/whoami` | ACME token | check an ACME token |

#### Templates

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/api/v1/templates` | logged in | zone templates |
| POST | `/api/v1/templates` | Admin | create a template (TTL 60–604800) |
| PUT | `/api/v1/templates/{template_id}` | Admin | change a template |
| DELETE | `/api/v1/templates/{template_id}` | Admin | delete a template |

#### Audit log

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/api/v1/audit-log` | Admin | audit log (filters, `total`, `full`) |
| GET | `/api/v1/audit-log/export` | Admin | audit log as CSV (same filters) |
| GET | `/api/v1/audit-log/settings` | Session, admin | read the retention |
| PUT | `/api/v1/audit-log/settings` | Session, admin | set the retention (`retention_days`) |
| GET | `/api/v1/audit-log/{id}` | Admin | one complete audit entry |

#### Settings

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/api/v1/settings/app-info` | public | public app details (name, logo, default language, registration) |
| GET | `/api/v1/settings/admin-info` | Session, admin | admin details (installation path, base URL) |
| PUT | `/api/v1/settings/app-info` | Session, admin | app details, base URL, registration |
| POST | `/api/v1/settings/app-logo` | Session, admin | upload a logo |
| GET | `/api/v1/settings/servers` | Session, admin | server configuration (`api_key_status`) |
| POST | `/api/v1/settings/servers` | Session, admin | create a server |
| PUT | `/api/v1/settings/servers/{server_id}` | Session, admin | change a server (`url` only with a new `api_key`) |
| DELETE | `/api/v1/settings/servers/{server_id}` | Session, admin | delete a server |
| GET | `/api/v1/settings/servers/{server_id}/api-key` | Session, admin | show the API key (audited) |
| POST | `/api/v1/settings/servers/test` | Session, admin | test the connection |
| GET | `/api/v1/settings/smtp` | Session, admin | SMTP settings (`password_unreadable`) |
| PUT | `/api/v1/settings/smtp` | Session, admin | save SMTP |
| POST | `/api/v1/settings/smtp/test` | Session, admin | test the SMTP connection (optionally with form values) |
| POST | `/api/v1/settings/smtp/test-email` | Session, admin | send a test e-mail |
| GET | `/api/v1/settings/captcha` | Session, admin | captcha settings (`secret_key_unreadable`) |
| PUT | `/api/v1/settings/captcha` | Session, admin | save captcha |
| POST | `/api/v1/settings/captcha/test` | Session, admin | check a captcha token |
| GET | `/api/v1/settings/welcome-email` | Session, admin | welcome e-mail |
| PUT | `/api/v1/settings/welcome-email` | Session, admin | save the welcome e-mail |
| POST | `/api/v1/settings/welcome-email/test` | Session, admin | test the welcome e-mail |
| GET | `/api/v1/settings/acme/tokens` | Session, admin | ACME tokens |
| POST | `/api/v1/settings/acme/tokens` | Session, admin | create an ACME token |
| DELETE | `/api/v1/settings/acme/tokens/{token_id}` | Session, admin | delete an ACME token |
| GET | `/api/v1/settings/secrets/status` | Session, admin | status of the encryption (never values) |
| GET | `/api/v1/settings/sso` | Session, admin | SSO settings |
| PUT | `/api/v1/settings/sso` | Session, admin | save SSO (critical fields with `step_up`) |
| POST | `/api/v1/settings/sso/test` | Session, admin | test the SSO connection (LDAP with `test_password` counts towards the login limit, blocked → 429) |
| GET | `/api/v1/settings/dyndns` | Session, admin | DynDNS on/off globally, private IPs |
| PUT | `/api/v1/settings/dyndns` | Session, admin | save the DynDNS settings |
| GET | `/api/v1/settings/ptr` | Session, admin | PTR default (`auto_default`) |
| PUT | `/api/v1/settings/ptr` | Session, admin | set the PTR default |
| GET | `/api/v1/settings/metrics` | Session, admin | Prometheus settings |
| PUT | `/api/v1/settings/metrics` | Session, admin | `/metrics` on/off (409 with `METRICS_TOKEN`) |
| POST | `/api/v1/settings/metrics/token` | Session, admin | create a scrape token (shown once) |
| DELETE | `/api/v1/settings/metrics/token` | Session, admin | delete the scrape token |
| GET | `/api/v1/settings/monitoring/status` | Session, admin | system status (background tasks, migrations, servers, encryption, name resolution) |
| GET | `/api/v1/settings/lua` | Session, admin | LUA policy |
| PUT | `/api/v1/settings/lua` | Session, admin | set the LUA policy (`admin`, `manage`, `disabled`) |

#### System

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/vite.svg` | public | icon of the web interface |
| GET | `/api/v1/metrics` | Admin | simple runtime values as JSON |
| GET | `/metrics` | Scrape token | Prometheus scrape |
| GET | `/api` | public | API info (name, version, prefix) |
| GET | `/health` | public | health check |

---

## Practical tips

- **Keep tokens minimal:** only the zones you need, read permission where possible, always with a lifetime;
  `allow_admin` only for scripts that create or delete zones or read the audit log. Do not put the token into Git, but
  for example into a file with mode 600 or an environment variable of the script.
- **Check what a token may do:** `GET /api/v1/auth/me` (block `auth`).
- **Evaluate the result per server:** With several servers, always check `details` – `error: …` or
  `skipped (not loaded: …)` shows where a change did not arrive.
- **Recognize errors by their code:** Evaluate the status code and [`code`](#machine-readable-codes), and only display
  or log the text. For English logs, send `X-UI-Language: en`.
- **Comparing values:** PowerDNS may write a value differently from what you sent
  ([umlauts](#umlauts-and-other-special-characters), short form of IPv6 addresses). Read the state again after writing
  instead of comparing with the text you sent.
- **Idempotence:** `POST /records` adds values; a value that already exists is not duplicated. If you want to set a
  target state, use `/bulk` with `create` (replaces the RRset). `POST …/dnssec/…/enable` is idempotent.
- **Concurrent changes:** Scripts that should not overwrite blindly first call `…/bulk/preview` and send the returned
  `ops` (with `expected`) unchanged to `/bulk`; a 409 means that someone else changed something in between.
- **Receiving webhooks:** Verify the signature over the raw body, detect duplicates by `X-DNS-Manager-Delivery`, answer
  quickly with 2xx and do longer work asynchronously.
- **Do not script with username and password:** Login endpoints are rate-limited and subject to 2FA and SSO; use a panel
  token for automation.
