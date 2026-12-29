#!/usr/bin/env bash
# certbot-dns-dnsmanager.sh
#
# DE: certbot-Hook fuer DNS-01-Challenges ueber PDNS Manager (PowerDNS), als --manual-auth-hook und als
#     --manual-cleanup-hook. certbot setzt $CERTBOT_AUTH_OUTPUT nur beim Aufraeumen, daran erkennt das Skript die
#     Phase. Die Ausgabe ist Englisch, weil das Skript allein auf andere Server kopiert wird.
# EN: certbot hook for DNS-01 challenges through PDNS Manager (PowerDNS), used both as --manual-auth-hook and as
#     --manual-cleanup-hook. certbot only sets $CERTBOT_AUTH_OUTPUT during cleanup, which tells the script the phase.
#
# Einrichtung / setup:
#   1. DE: Im Panel unter Einstellungen -> ACME / Auto-TLS einen Token erstellen (wird genau EINMAL angezeigt).
#      EN: Create a token in the panel under Settings -> ACME / Auto-TLS (it is shown exactly ONCE).
#   2. DE: URL und Token in /etc/dnsmgr.env (chmod 600) oder als Umgebungsvariablen setzen:
#      EN: Put the URL and token into /etc/dnsmgr.env (chmod 600) or set them as environment variables:
#         DNSMGR_URL="https://dns.example.com"
#         DNSMGR_TOKEN="dnsmgr_acme_..."
#         DNSMGR_PROPAGATE_SECONDS=30     # optional
#   3. chmod +x /usr/local/bin/certbot-dns-dnsmanager.sh
#
# Aufruf durch certbot / used by certbot:
#   certbot certonly \
#     --manual --preferred-challenges=dns \
#     --manual-auth-hook    /usr/local/bin/certbot-dns-dnsmanager.sh \
#     --manual-cleanup-hook /usr/local/bin/certbot-dns-dnsmanager.sh \
#     -d smtp.example.com
#
# Variablen von certbot / variables set by certbot:
#   CERTBOT_DOMAIN       z. B. / e.g. "smtp.example.com" (ohne Wildcard-Stern / without the wildcard asterisk)
#   CERTBOT_VALIDATION   Inhalt des TXT-Records / content of the TXT record
#   CERTBOT_AUTH_OUTPUT  nur beim Aufraeumen / only during cleanup
#
# Exit-Codes: 0 = OK, !=0 = Fehler / error (certbot bricht den Lauf ab / certbot stops the run)

set -euo pipefail

# Optional: Defaults aus /etc/dnsmgr.env (root-only, chmod 600 empfohlen) lesen.
# So muss man die Vars nicht in der certbot-systemd-Unit pflegen.
if [[ -r /etc/dnsmgr.env ]]; then
    # shellcheck disable=SC1091
    . /etc/dnsmgr.env
fi

DNSMGR_URL="${DNSMGR_URL:-}"
DNSMGR_TOKEN="${DNSMGR_TOKEN:-}"
CURL_OPTS=("--silent" "--show-error" "--max-time" "30")

if [[ -z "$DNSMGR_URL" || -z "$DNSMGR_TOKEN" ]]; then
    echo "[dnsmgr-hook] DNSMGR_URL and DNSMGR_TOKEN must be set" >&2
    echo "[dnsmgr-hook] Tip: put them into /etc/dnsmgr.env (chmod 600)" >&2
    exit 2
fi

if [[ -z "${CERTBOT_DOMAIN:-}" || -z "${CERTBOT_VALIDATION:-}" ]]; then
    echo "[dnsmgr-hook] CERTBOT_DOMAIN/CERTBOT_VALIDATION missing - was this called by certbot?" >&2
    exit 2
fi

# Phase: Cleanup wird mit gesetztem CERTBOT_AUTH_OUTPUT aufgerufen.
if [[ -n "${CERTBOT_AUTH_OUTPUT:-}" ]]; then
    ENDPOINT="cleanup"
    PROPAGATE_WAIT=0
else
    ENDPOINT="present"
    # Wartezeit fuer DNS-Propagation: nach dem PUT muss der ACME-Server (Let's
    # Encrypt) den TXT global sehen koennen. Bei PowerDNS mit Slave/Notify
    # reichen 15-20s; bei externen Resolver-Caches ist mehr besser.
    PROPAGATE_WAIT="${DNSMGR_PROPAGATE_SECONDS:-30}"
fi

# JSON-Body bauen ohne externes jq - die beiden Werte sind base64url bzw. ein
# FQDN, also keine Quoting-Surprises zu erwarten.
JSON=$(printf '{"domain":"%s","validation":"%s"}' \
    "$CERTBOT_DOMAIN" "$CERTBOT_VALIDATION")

URL="${DNSMGR_URL%/}/api/v1/acme/${ENDPOINT}"

echo "[dnsmgr-hook] ${ENDPOINT}: ${CERTBOT_DOMAIN} -> ${URL}"

RESPONSE_FILE=$(mktemp)
trap 'rm -f "$RESPONSE_FILE"' EXIT

HTTP_CODE=$(curl "${CURL_OPTS[@]}" \
    -o "$RESPONSE_FILE" \
    -w "%{http_code}" \
    -X POST "$URL" \
    -H "Authorization: Bearer ${DNSMGR_TOKEN}" \
    -H "Content-Type: application/json" \
    -d "$JSON" || echo "000")

BODY="$(cat "$RESPONSE_FILE" 2>/dev/null || true)"

if [[ "$HTTP_CODE" != "200" && "$HTTP_CODE" != "204" ]]; then
    echo "[dnsmgr-hook] ERROR (HTTP $HTTP_CODE): $BODY" >&2
    exit 1
fi

echo "[dnsmgr-hook] OK ($HTTP_CODE)"

if [[ "$ENDPOINT" == "present" && "$PROPAGATE_WAIT" -gt 0 ]]; then
    echo "[dnsmgr-hook] Waiting ${PROPAGATE_WAIT}s for DNS propagation..."
    sleep "$PROPAGATE_WAIT"
fi

exit 0
