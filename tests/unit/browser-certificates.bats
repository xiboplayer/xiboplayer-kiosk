#!/usr/bin/env bats
# Tests for kiosk/xibo-browser-certificates.sh with real certificates and a
# real database, inside a folder of the test.

REPO_ROOT="$(cd "${BATS_TEST_DIRNAME}/../.." && pwd)"
SCRIPT="$REPO_ROOT/kiosk/xibo-browser-certificates.sh"

setup() {
    command -v certutil >/dev/null || skip "certutil is not installed"
    W="$BATS_TEST_TMPDIR"
    export XIBO_TRUST_ROOT="$W/root" HOME="$W/home"
    STORE="$XIBO_TRUST_ROOT/usr/local/share/ca-certificates"
    mkdir -p "$STORE" "$HOME" "$W/bin"
    # Debian is recognised by its tool; it is never run.
    printf '#!/bin/bash\nexit 1\n' > "$W/bin/update-ca-certificates"
    chmod +x "$W/bin/update-ca-certificates"
    export PATH="$W/bin:$PATH"
}

make_cert() { # NAME CA:TRUE|CA:FALSE
    openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
        -keyout "$W/key" -out "$STORE/$1.crt" -subj "/CN=$1" \
        -addext "basicConstraints=critical,$2" 2>/dev/null
}

listed() { certutil -d "sql:$HOME/.pki/nssdb" -L | awk '/,/ && !/SSL/ { print $1, $NF }' | sort; }

@test "an authority and a plain server certificate get their own trust" {
    make_cert xiboplayer-aa CA:TRUE
    make_cert xiboplayer-bb CA:FALSE
    "$SCRIPT"
    [ "$(listed)" = $'xiboplayer-aa C,,\nxiboplayer-bb P,,' ]
    [ "$(stat -c %a "$HOME/.pki/nssdb")" = 700 ]
}

@test "running it again changes nothing" {
    make_cert xiboplayer-aa CA:TRUE
    "$SCRIPT"
    before=$(listed)
    "$SCRIPT"
    [ "$(listed)" = "$before" ]
}

@test "a certificate removed from the system leaves, one of somebody else stays" {
    make_cert xiboplayer-aa CA:TRUE
    make_cert xiboplayer-bb CA:TRUE
    make_cert company CA:TRUE
    "$SCRIPT"
    certutil -d "sql:$HOME/.pki/nssdb" -A -t "C,," -n company -i "$STORE/company.crt"
    rm "$STORE/xiboplayer-aa.crt"
    "$SCRIPT"
    [ "$(listed)" = $'company C,,\nxiboplayer-bb C,,' ]
}

@test "the last certificate removed leaves too" {
    make_cert xiboplayer-aa CA:TRUE
    "$SCRIPT"
    rm "$STORE/xiboplayer-aa.crt"
    "$SCRIPT"
    [ -z "$(listed)" ]
}

@test "without certificates of ours no database is made" {
    make_cert company CA:TRUE
    "$SCRIPT"
    [ ! -e "$HOME/.pki" ]
}

@test "a file that is not a certificate is reported" {
    echo hello > "$STORE/xiboplayer-aa.crt"
    run "$SCRIPT"
    [ "$status" -ne 0 ]
    [[ "$output" == *"cannot add xiboplayer-aa"* ]]
}

@test "where the browser reads the list of the system nothing is done" {
    make_cert xiboplayer-aa CA:TRUE
    rm "$W/bin/update-ca-certificates"
    command -v update-ca-certificates >/dev/null && skip "this system is Debian"
    "$SCRIPT"
    [ ! -e "$HOME/.pki" ]
}

@test "the session runs it before it starts the player" {
    session="$REPO_ROOT/kiosk/gnome-kiosk-script.xibo.sh"
    script_line=$(grep -n 'xibo-browser-certificates.sh' "$session" | head -1 | cut -d: -f1)
    start_line=$(grep -nE 'systemctl --user (re)?start' "$session" | head -1 | cut -d: -f1)
    [ -n "$script_line" ] && [ -n "$start_line" ]
    [ "$script_line" -lt "$start_line" ]
}
