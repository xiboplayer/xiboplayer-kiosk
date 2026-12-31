#!/bin/bash
# xibo-browser-certificates.sh — give the browser of this user the
# certificates that xibo-trust-certificate.sh installed in the system.
#
# Usage (as the user that runs the player, before the player starts):
#   xibo-browser-certificates.sh
#
# On Debian and Ubuntu the browser does not read the list of the system, only
# its own database in the home folder. On Fedora it reads the list of the
# system and there is nothing to do here.
#
# After: the entries "xiboplayer-*" of the database are exactly the
#        certificates xiboplayer-*.crt of the system. Other entries are not
#        touched. The exit code is not 0 when that could not be done; the
#        player starts anyway and shows the problem with the certificate.

set -euo pipefail
shopt -s nullglob

# Prefix of the system's folders; only the tests set it.
STORE="${XIBO_TRUST_ROOT:-}/usr/local/share/ca-certificates"
DB="$HOME/.pki/nssdb"

fail() {
    echo "xibo-browser-certificates: $*" >&2
    exit 1
}

names() { # the entries of ours in the database
    certutil -d "sql:$DB" -L 2>/dev/null | awk '$1 ~ /^xiboplayer-/ { print $1 }'
}

command -v update-ca-certificates >/dev/null 2>&1 || exit 0
files=("$STORE"/xiboplayer-*.crt)
[ "${#files[@]}" -gt 0 ] || [ -d "$DB" ] || exit 0
command -v certutil >/dev/null 2>&1 || fail "certutil is not installed (package libnss3-tools)"

[ -d "$DB" ] || install -d -m 700 "$HOME/.pki" "$DB"

for name in $(names); do
    [ -e "$STORE/$name.crt" ] || certutil -d "sql:$DB" -D -n "$name" \
        || fail "cannot remove $name"
done

for file in "${files[@]}"; do
    name=$(basename "$file" .crt)
    # C: an authority that signs servers. P: this server and no other.
    trust="P,,"
    if openssl x509 -in "$file" -noout -ext basicConstraints 2>/dev/null | grep -q 'CA:TRUE'; then
        trust="C,,"
    fi
    # Adding it again changes nothing, and repairs a wrong trust.
    certutil -d "sql:$DB" -A -t "$trust" -n "$name" -i "$file" || fail "cannot add $name"
done

have=$(names | sort)
want=$(for file in "${files[@]}"; do basename "$file" .crt; done | sort)
[ "$have" = "$want" ] || fail "the database does not hold the certificates of the system"
