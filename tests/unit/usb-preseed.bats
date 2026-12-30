#!/usr/bin/env bats
# Tests for kiosk/xibo-usb-preseed.sh — USB /setup.json auto-detect.

REPO_ROOT="$(cd "${BATS_TEST_DIRNAME}/../.." && pwd)"
SCRIPT="$REPO_ROOT/kiosk/xibo-usb-preseed.sh"

@test "xibo-usb-preseed.sh exists and is executable" {
    [ -x "$SCRIPT" ]
}

@test "xibo-usb-preseed.sh supports --trust flag" {
    grep -q -- '--trust' "$SCRIPT"
}

@test "xibo-usb-preseed.sh uses lsblk TRAN=usb filter" {
    grep -qE 'TRAN|lsblk.*usb|tran.*usb' "$SCRIPT"
}

@test "xibo-usb-preseed.sh parses install target from /tmp/disk-config" {
    grep -qE '/tmp/disk-config|disk-config' "$SCRIPT"
    grep -qE 'drives=|TARGET_DISK' "$SCRIPT"
}

@test "xibo-usb-preseed.sh mounts read-only" {
    grep -qE 'mount.*-o.*ro|mount.*ro' "$SCRIPT"
}

@test "xibo-usb-preseed.sh uses jq allowlist regex" {
    grep -qE 'test\("\^' "$SCRIPT"
}

@test "jq allowlist regex rejects dollar sign in value" {
    run bash -c "echo '{\"cms_key\":\"bad\$value\"}' | jq -r '
        to_entries[]
        | select(.value | type == \"string\")
        | select(.value | test(\"^[A-Za-z0-9._/@:+=\\\\- ]+\$\"))
        | \"xibo.\\(.key)=\\(.value)\"
    '"
    [ "$status" -eq 0 ]
    [ -z "$output" ]
}

@test "jq allowlist regex rejects semicolon in value" {
    run bash -c "echo '{\"cms_key\":\"evil;rm -rf /\"}' | jq -r '
        to_entries[]
        | select(.value | type == \"string\")
        | select(.value | test(\"^[A-Za-z0-9._/@:+=\\\\- ]+\$\"))
        | \"xibo.\\(.key)=\\(.value)\"
    '"
    [ "$status" -eq 0 ]
    [ -z "$output" ]
}

@test "jq allowlist regex rejects backtick in value" {
    run bash -c "echo '{\"cms_key\":\"bad\`whoami\`\"}' | jq -r '
        to_entries[]
        | select(.value | type == \"string\")
        | select(.value | test(\"^[A-Za-z0-9._/@:+=\\\\- ]+\$\"))
        | \"xibo.\\(.key)=\\(.value)\"
    '"
    [ "$status" -eq 0 ]
    [ -z "$output" ]
}

@test "jq allowlist regex accepts https URL" {
    run bash -c "echo '{\"cms_url\":\"https://cms.example.com\"}' | jq -r '
        to_entries[]
        | select(.value | type == \"string\")
        | select(.value | test(\"^[A-Za-z0-9._/@:+=\\\\- ]+\$\"))
        | \"xibo.\\(.key)=\\(.value)\"
    '"
    [ "$status" -eq 0 ]
    [ "$output" = "xibo.cms_url=https://cms.example.com" ]
}

@test "jq allowlist regex accepts hyphenated display name" {
    run bash -c "echo '{\"display_name\":\"Reception-3\"}' | jq -r '
        to_entries[]
        | select(.value | type == \"string\")
        | select(.value | test(\"^[A-Za-z0-9._/@:+=\\\\- ]+\$\"))
        | \"xibo.\\(.key)=\\(.value)\"
    '"
    [ "$status" -eq 0 ]
    [ "$output" = "xibo.display_name=Reception-3" ]
}

@test "xibo-usb-preseed.sh is invoked from kickstart with --trust" {
    grep -qE 'xibo-usb-preseed\.sh.*--trust' "$REPO_ROOT/kickstart/xiboplayer-kiosk.ks"
}

# --- The certificate of the CMS -------------------------------------------
# A copy of the script runs with a folder as the stick, stand-ins for the
# tools that need root, and a stand-in for xibo-trust-certificate.sh.

stick() { # SETUP_JSON
    W="$BATS_TEST_TMPDIR"
    mkdir -p "$W/bin" "$W/stick" "$W/etc" "$W/share"
    printf '%s' "$1" > "$W/stick/setup.json"
    echo "certificate" > "$W/stick/cms.crt"
    printf '#!/bin/bash\necho "/dev/sdz1 usb vfat"\n' > "$W/bin/lsblk"
    printf '#!/bin/bash\ncp -r "%s/." "${@: -1}"\n' "$W/stick" > "$W/bin/mount"
    printf '#!/bin/bash\nrm -rf "${1:?}"/*\n' > "$W/bin/umount"
    printf '#!/bin/bash\nexit 0\n' > "$W/bin/zenity"
    printf '#!/bin/bash\ncat "$1" > "%s/installed"\nexit "${TRUST_EXIT:-0}"\n' "$W" > "$W/share/xibo-trust-certificate.sh"
    sed "s#/etc/xiboplayer-preseed.env#$W/etc/preseed.env#g; s#install -d /etc#install -d $W/etc#" "$SCRIPT" > "$W/share/xibo-usb-preseed.sh"
    chmod +x "$W"/bin/* "$W"/share/*
    export PATH="$W/bin:$PATH"
}

@test "with --trust the certificate named in setup.json is installed" {
    stick '{"cms_url":"https://cms.test","cms_certificate":"cms.crt"}'
    run "$W/share/xibo-usb-preseed.sh" --trust
    [ "$status" -eq 0 ]
    [ "$(cat "$W/installed")" = "certificate" ]
    grep -qx 'xibo.cms_url=https://cms.test' "$W/etc/preseed.env"
}

@test "without --trust the certificate is not installed, only explained" {
    stick '{"cms_url":"https://cms.test","cms_certificate":"cms.crt"}'
    run "$W/share/xibo-usb-preseed.sh"
    [ "$status" -eq 0 ]
    [ ! -e "$W/installed" ]
    [[ "$output" == *"an administrator runs"* ]]
}

@test "a path or a hidden file is not accepted as certificate" {
    for name in '../cms.crt' '/etc/passwd' '.cms.crt' 'a/b.crt' '$(id)'; do
        stick "{\"cms_certificate\":\"$name\"}"
        run "$W/share/xibo-usb-preseed.sh" --trust
        [ "$status" -eq 0 ]
        [ ! -e "$W/installed" ]
        [[ "$output" == *"must be the name of a file"* ]]
    done
}

@test "a refused certificate does not stop the installation" {
    stick '{"cms_url":"https://cms.test","cms_certificate":"cms.crt"}'
    export TRUST_EXIT=1
    run "$W/share/xibo-usb-preseed.sh" --trust
    [ "$status" -eq 0 ]
    [[ "$output" == *"was not installed"* ]]
    grep -q 'cms_url' "$W/etc/preseed.env"
}

@test "without cms_certificate nothing is installed" {
    stick '{"cms_url":"https://cms.test","cms_certificate":7}'
    run "$W/share/xibo-usb-preseed.sh" --trust
    [ "$status" -eq 0 ]
    [ ! -e "$W/installed" ]
}
