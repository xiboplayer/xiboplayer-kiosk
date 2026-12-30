#!/usr/bin/env bats
# Tests for kiosk/xibo-trust-certificate.sh with real certificates and a
# stand-in for update-ca-trust, inside a folder of the test.

REPO_ROOT="$(cd "${BATS_TEST_DIRNAME}/../.." && pwd)"
SCRIPT="$REPO_ROOT/kiosk/xibo-trust-certificate.sh"

setup() {
    W="$BATS_TEST_TMPDIR"
    export XIBO_TRUST_ROOT="$W/root"
    STORE="$XIBO_TRUST_ROOT/etc/pki/ca-trust/source/anchors"
    LIST="$XIBO_TRUST_ROOT/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem"
    mkdir -p "$STORE" "$(dirname "$LIST")" "$W/bin"
    echo "# the list of the system" > "$LIST"
    # Like the real tool: the list is made again from the files in the store.
    cat > "$W/bin/update-ca-trust" <<TOOL
#!/bin/bash
echo run >> "$W/runs"
{ echo "# the list of the system"; [ -e "$W/refuse" ] || cat "$STORE"/*.crt 2>/dev/null; } > "$LIST"
exit 0
TOOL
    chmod +x "$W/bin/update-ca-trust"
    export PATH="$W/bin:$PATH"
}

make_cert() { # NAME [openssl options]
    local name="$1"; shift
    openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
        -keyout "$W/$name.key" -out "$W/$name.crt" -subj "/CN=$name" "$@" 2>/dev/null
}

stored() { find "$STORE" -type f | wc -l; }

refused() { # FILE TEXT: refused with that text, and nothing changed
    run "$SCRIPT" "$1"
    [ "$status" -ne 0 ]
    [[ "$output" == *"$2"* ]]
    [ "$(stored)" -eq 0 ]
    [ "$(cat "$LIST")" = "# the list of the system" ]
}

@test "a PEM certificate is installed" {
    make_cert one
    run "$SCRIPT" "$W/one.crt"
    [ "$status" -eq 0 ]
    [[ "$output" == *"trusted: "*"one"* ]]
    [ "$(stored)" -eq 1 ]
    grep -q 'BEGIN CERTIFICATE' "$LIST"
}

@test "a DER certificate is installed as PEM" {
    make_cert one
    openssl x509 -in "$W/one.crt" -outform DER -out "$W/one.der"
    run "$SCRIPT" "$W/one.der"
    [ "$status" -eq 0 ]
    grep -q 'BEGIN CERTIFICATE' "$STORE"/xiboplayer-*.crt
}

@test "every certificate of a chain is installed" {
    make_cert one; make_cert two
    cat "$W/one.crt" "$W/two.crt" > "$W/chain.pem"
    run "$SCRIPT" "$W/chain.pem"
    [ "$status" -eq 0 ]
    [ "$(stored)" -eq 2 ]
}

@test "the same certificate twice leaves one file" {
    make_cert one
    "$SCRIPT" "$W/one.crt"
    run "$SCRIPT" "$W/one.crt"
    [ "$status" -eq 0 ]
    [ "$(stored)" -eq 1 ]
}

@test "text around the certificate is not copied" {
    make_cert one
    { echo 'some text $(id)'; cat "$W/one.crt"; echo "more text"; } > "$W/text.pem"
    run "$SCRIPT" "$W/text.pem"
    [ "$status" -eq 0 ]
    ! grep -q text "$STORE"/xiboplayer-*.crt
}

@test "a missing file, a folder and a link are refused" {
    make_cert one
    ln -s "$W/one.crt" "$W/link.crt"
    refused "$W/none.crt" "does not exist"
    refused "$W/bin" "does not exist"
    refused "$W/link.crt" "is a link"
}

@test "a file with a private key is refused" {
    make_cert one
    cat "$W/one.crt" "$W/one.key" > "$W/both.pem"
    refused "$W/both.pem" "private key"
}

@test "something else than a certificate is refused" {
    echo hello > "$W/hello.crt"
    : > "$W/empty.crt"
    refused "$W/hello.crt" "is not a certificate"
    refused "$W/empty.crt" "is not a certificate"
}

@test "a cut certificate in a chain refuses the whole file" {
    make_cert one
    { cat "$W/one.crt"; head -3 "$W/one.crt"; } > "$W/cut.pem"
    refused "$W/cut.pem" "is not a certificate"
}

@test "a file over 64 KB is refused" {
    head -c 70000 /dev/zero > "$W/large.crt"
    refused "$W/large.crt" "too large"
}

@test "an expired certificate is refused" {
    make_cert old -not_before 20200101000000Z -not_after 20200102000000Z \
        || skip "this openssl cannot make an expired certificate"
    refused "$W/old.crt" "expired"
}

@test "when the system does not accept it, everything is as before" {
    make_cert one
    touch "$W/refuse"
    refused "$W/one.crt" "did not accept"
}

@test "a certificate installed before stays when a later one is not accepted" {
    make_cert one; make_cert two
    "$SCRIPT" "$W/one.crt"
    touch "$W/refuse"
    run "$SCRIPT" "$W/two.crt"
    [ "$status" -ne 0 ]
    [ "$(stored)" -eq 1 ]
}

@test "without a file it tells how to use it" {
    run "$SCRIPT"
    [ "$status" -ne 0 ]
    [[ "$output" == *usage* ]]
}

@test "no doas rule lets the kiosk user run it" {
    grep -q 'permit' "$REPO_ROOT/kickstart/xiboplayer-kiosk.ks"
    run grep -rnE 'permit.*xibo-trust-certificate' "$REPO_ROOT/kickstart" "$REPO_ROOT/atomic" "$REPO_ROOT/kiosk" "$REPO_ROOT/rpm" "$REPO_ROOT/deb"
    [ "$status" -eq 1 ]
}
