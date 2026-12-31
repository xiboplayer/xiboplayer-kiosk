#!/usr/bin/env bats
# Who may enter the kiosk by ssh, asked to sshd itself.

setup() {
    REPO="$BATS_TEST_DIRNAME/../.."
    RULE=etc/ssh/sshd_config.d/10-xiboplayer-kiosk.conf
    T=$(mktemp -d)
    ssh-keygen -q -t ed25519 -N '' -f "$T/host"
}

teardown() { rm -rf "$T"; }

# rules ACCOUNT : what sshd applies to it, with our file read where Fedora and Debian read it.
# Newer versions write the names with capitals, older ones without.
rules() {
    printf '%s\n' "Include $REPO/mkosi-extra/$RULE" "HostKey $T/host" \
        'PasswordAuthentication yes' 'KbdInteractiveAuthentication yes' > "$T/sshd_config"
    "$(PATH=$PATH:/usr/sbin command -v sshd)" -T -f "$T/sshd_config" -C "user=$1,host=pc,addr=10.0.0.9"
}

@test "the account of the kiosk enters with a key and never with a password" {
    [ -f "$REPO/mkosi-extra/$RULE" ]
    run rules xibo
    [ "$status" -eq 0 ]
    [[ ${output,,} == *$'\npubkeyauthentication yes\n'* ]]
    [[ ${output,,} == *$'\npasswordauthentication no\n'* ]]
    [[ ${output,,} == *$'\nkbdinteractiveauthentication no\n'* ]]
}

@test "another account of the same computer keeps the rules of its owner" {
    [ -f "$REPO/mkosi-extra/$RULE" ]
    run rules operator
    [ "$status" -eq 0 ]
    [[ ${output,,} == *$'\npasswordauthentication yes\n'* ]]
}

@test "the image that updates itself has the rule" {
    grep -qx "COPY mkosi-extra/$RULE /$RULE" "$REPO/atomic/Containerfile"
}

@test "both packages bring the rule, and sshd reads it at once" {
    spec="$REPO/rpm/xiboplayer-kiosk.spec"
    grep -q "^install -Dm600 mkosi-extra/$RULE %{buildroot}%{_sysconfdir}/${RULE#etc/}\$" "$spec"
    grep -q "^%config(noreplace) .*%{_sysconfdir}/${RULE#etc/}\$" "$spec"
    sed -n '/^%post$/,/^%preun\|^%postun\|^%changelog/p' "$spec" | grep -q 'systemctl try-reload-or-restart sshd.service'

    deb="$REPO/deb/build-deb.sh"
    grep -q "^install -m600 mkosi-extra/$RULE \"\${DEB_DIR}/$RULE\"\$" "$deb"
    sed -n "/<< 'POSTINST'/,/^POSTINST/p" "$deb" | grep -q 'systemctl try-reload-or-restart ssh.service'
}

@test "the files of the Debian package belong to root, whoever builds it" {
    cp -r "$REPO/deb" "$REPO/kiosk" "$REPO/mkosi-extra" "$T/"
    for d in "$REPO"/*/; do [ -e "$T/$(basename "$d")" ] || ln -s "$d" "$T/"; done
    for f in "$REPO"/*; do [ -f "$f" ] && ln -s "$f" "$T/"; done
    rm -f "$T/dist"
    (cd "$T" && bash deb/build-deb.sh 9.9.9 >/dev/null)
    run dpkg-deb -c "$T/dist/xiboplayer-kiosk_9.9.9_all.deb"
    [ "$status" -eq 0 ]
    [[ $output == *"./$RULE"* ]]
    [ -z "$(printf '%s\n' "$output" | grep -v ' root/root ')" ]
}
