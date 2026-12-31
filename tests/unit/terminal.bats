#!/usr/bin/env bats
# Ctrl+S is the way into the kiosk from its own keyboard: gnome-kiosk does not switch to a text
# console. So every way to install the kiosk has to bring a terminal that Ctrl+S looks for.

setup() { REPO="$BATS_TEST_DIRNAME/../.."; }

# The packages of the terminals that Ctrl+S looks for (the command kgx is in gnome-console).
terminals() {
    sed -n 's/^for candidate in \(.*\); do$/\1/p' "$REPO/kiosk/xibo-keyd-open-terminal.sh" \
        | sed 's/\bkgx\b/gnome-console/' | tr ' ' '\n'
}

# brings_a_terminal: is one of them among the words of the standard input, comments left out?
brings_a_terminal() {
    grep -v '^[[:space:]]*#' | tr -s ' \t,|\\' '\n' | grep -qxF -f <(terminals)
}

@test "Ctrl+S has a list of terminals to look for" {
    [ "$(terminals | wc -l)" -ge 2 ]
}

@test "the atomic image brings a terminal" { brings_a_terminal < "$REPO/atomic/Containerfile"; }

@test "the disk images bring a terminal" { brings_a_terminal < "$REPO/mkosi.conf"; }

@test "the installation by network brings a terminal" {
    brings_a_terminal < "$REPO/kickstart/xiboplayer-kiosk.ks"
}

@test "the RPM package asks for a terminal" {
    grep -E '^(Requires|Recommends):' "$REPO/rpm/xiboplayer-kiosk.spec" | brings_a_terminal
}

@test "the Debian package asks for a terminal" {
    sed -n '/^Recommends:/,/^[A-Z]/p' "$REPO/deb/build-deb.sh" | brings_a_terminal
}
