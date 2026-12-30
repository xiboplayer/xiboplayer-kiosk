#!/bin/bash
# xibo-trust-certificate.sh — make this computer trust a certificate.
#
# Usage (as root):
#   xibo-trust-certificate.sh FILE
#
# FILE holds the certificate of the CMS, or of the private authority that
# signed it, as PEM (one or more certificates) or DER (one). The players
# and the browser use the certificates that the system trusts, so nothing
# has to be set in the players.
#
# Before: FILE is a plain file of at most 64 KB, not a link, without a
#         private key, and every certificate in it can be read and has not
#         expired.
# After:  every certificate of FILE is in the system's list, or the list is
#         as it was before and the exit code is not 0.
#
# There is no doas rule for this script on purpose: whoever can add an
# authority can read the traffic between the player and its CMS. It runs
# during the installation (xibo-usb-preseed.sh --trust) or by hand, by an
# administrator.

set -euo pipefail

# Prefix of the system's folders; only the tests set it.
ROOT="${XIBO_TRUST_ROOT:-}"
MAX_BYTES=65536

fail() {
    echo "xibo-trust-certificate: $*" >&2
    exit 1
}

[ "$#" -eq 1 ] || fail "usage: xibo-trust-certificate.sh FILE"
FILE="$1"

command -v openssl >/dev/null 2>&1 || fail "openssl is not installed"
if command -v update-ca-trust >/dev/null 2>&1; then
    UPDATE=update-ca-trust
    STORE="$ROOT/etc/pki/ca-trust/source/anchors"
    LIST="$ROOT/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem"
elif command -v update-ca-certificates >/dev/null 2>&1; then
    UPDATE=update-ca-certificates
    STORE="$ROOT/usr/local/share/ca-certificates"
    LIST="$ROOT/etc/ssl/certs/ca-certificates.crt"
else
    fail "no tool to update the certificates of the system"
fi

# --- Before: check the file ----------------------------------------------
[ ! -L "$FILE" ] || fail "$FILE is a link"
[ -f "$FILE" ] || fail "$FILE does not exist"
[ "$(stat -c %s "$FILE")" -le "$MAX_BYTES" ] || fail "$FILE is too large for a certificate"
if grep -aq 'PRIVATE KEY' "$FILE"; then
    fail "$FILE holds a private key; export only the certificate"
fi

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

if grep -aq -- '-----BEGIN CERTIFICATE-----' "$FILE"; then
    awk -v dir="$WORK" '
        /-----BEGIN CERTIFICATE-----/ { n++; keep = 1 }
        keep { print > (dir "/" n ".in") }
        /-----END CERTIFICATE-----/ { keep = 0 }
    ' "$FILE"
else
    cp -- "$FILE" "$WORK/1.in"
fi

for part in "$WORK"/*.in; do
    cert="${part%.in}.pem"
    # Written again by openssl, so that only the certificate goes on.
    openssl x509 -in "$part" -outform PEM -out "$cert" 2>/dev/null \
        || openssl x509 -inform DER -in "$part" -outform PEM -out "$cert" 2>/dev/null \
        || fail "$FILE is not a certificate"
    openssl x509 -in "$cert" -noout -checkend 0 >/dev/null \
        || fail "the certificate has expired ($(openssl x509 -in "$cert" -noout -enddate))"
done

# --- Install, one certificate per file -----------------------------------
ADDED=()
undo() {
    [ "${#ADDED[@]}" -eq 0 ] || rm -f -- "${ADDED[@]}"
    "$UPDATE" >/dev/null 2>&1 || true
}

install -d -m 755 "$STORE"
for cert in "$WORK"/*.pem; do
    id=$(openssl x509 -in "$cert" -noout -fingerprint -sha256 | sed 's/.*=//; s/://g' | cut -c1-16)
    target="$STORE/xiboplayer-$id.crt"
    [ -e "$target" ] && continue
    ADDED+=("$target")
    install -m 644 "$cert" "$target" || { undo; fail "cannot write in $STORE"; }
done
"$UPDATE" >/dev/null || { undo; fail "$UPDATE did not work"; }
[ -r "$LIST" ] || { undo; fail "$LIST cannot be read"; }

# --- After: the system's list has every certificate ----------------------
# Compared as one line each, because the width of the lines may differ.
listed=$(tr -d '\n' < "$LIST")
for cert in "$WORK"/*.pem; do
    body=$(grep -v -- '-----' "$cert" | tr -d '\n')
    if [[ "$listed" != *"$body"* ]]; then
        undo
        fail "the system did not accept the certificate; install the one of the authority that signed it"
    fi
    echo "xibo-trust-certificate: trusted: $(openssl x509 -in "$cert" -noout -subject)"
done
