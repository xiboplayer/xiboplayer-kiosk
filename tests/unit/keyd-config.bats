#!/usr/bin/env bats
# The shortcuts of the kiosk, as keyd reads them from kiosk/keyd-xibo.conf.

setup() {
    REPO="$BATS_TEST_DIRNAME/../.."
    CONF="$REPO/kiosk/keyd-xibo.conf"
}

# binding LAYER KEY: what KEY does in LAYER, empty if the file does not say it
binding() {
    awk -v layer="$1" -v key="$2" '
        /^[[:space:]]*#/ { next }
        /^\[/ { split(substr($0, 2), name, /[]:]/); here = (name[1] == layer); next }
        here && $1 == key && $2 == "=" { sub(/^[^=]*=[[:space:]]*/, ""); print }' "$CONF"
}

@test "both Ctrl keys lead to the shortcuts of the kiosk" {
    [ "$(binding main leftcontrol)" = "layer(xibo_ctrl)" ]
    [ "$(binding main rightcontrol)" = "layer(xibo_ctrl)" ]
}

@test "Ctrl+T does not reach the browser" {
    [ "$(binding xibo_ctrl t)" = noop ]
}

@test "each shortcut of the kiosk starts a program that exists" {
    for key in i r n d s; do
        run binding xibo_ctrl "$key"
        [[ "$output" =~ ^command\(/usr/share/xiboplayer-kiosk/xibo-keyd-run.sh\ /usr/share/xiboplayer-kiosk/([^ ]+)\)$ ]]
        [ -f "$REPO/kiosk/${BASH_REMATCH[1]}" ]
    done
}

@test "keyd accepts the file" {
    command -v keyd >/dev/null || skip "keyd is not installed"
    keyd check "$CONF"
}
