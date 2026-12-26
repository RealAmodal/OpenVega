#!/bin/sh
set -eu

CONTROL=/var/lib/developer/openvega-networkctl
OTA_POLICY=/var/lib/developer/openvega-ota.sh
STATE_DIR=/var/lib/developer/openvega-network
ORIGINAL=$STATE_DIR/original-net-intf-setting

read_setting()
{
    "$CONTROL" status 2>/dev/null |
        sed -n 's/^net_intf_setting=\(0x[0-9a-fA-F][0-9a-fA-F]*\) .*/\1/p' |
        head -n 1
}

valid_setting()
{
    case "$1" in
        0x[0-9a-fA-F]*) return 0 ;;
        *) return 1 ;;
    esac
}

status()
{
    current=$(read_setting)
    valid_setting "$current"
    if test -s "$ORIGINAL" && test "$((current & 0x0006))" -eq 6; then
        printf 'network_boot_policy=protected setting=%s original=%s\n' \
            "$current" "$(cat "$ORIGINAL")"
    elif test -s "$ORIGINAL"; then
        printf 'network_boot_policy=changed setting=%s original=%s\n' \
            "$current" "$(cat "$ORIGINAL")"
    else
        printf 'network_boot_policy=not-managed setting=%s\n' "$current"
    fi
}

install_policy()
{
    if test -s "$ORIGINAL"; then
        current=$(read_setting)
        valid_setting "$current"
        if test "$((current & 0x0006))" -ne 6; then
            "$CONTROL" boot-disable
            sync
        fi
        status
        return 0
    fi
    current=$(read_setting)
    valid_setting "$current"
    install -d -o root -g root -m 0700 "$STATE_DIR"
    printf '%s\n' "$current" > "$ORIGINAL.tmp"
    chmod 0600 "$ORIGINAL.tmp"
    mv -f "$ORIGINAL.tmp" "$ORIGINAL"
    if ! "$CONTROL" boot-disable; then
        rm -f "$ORIGINAL"
        rmdir "$STATE_DIR" 2>/dev/null || true
        return 1
    fi
    sync
    status
}

ota_is_blocked()
{
    ota_status=$($OTA_POLICY status)
    printf '%s\n' "$ota_status" | grep -qx 'ota_policy=blocked'
    printf '%s\n' "$ota_status" | grep -q '^ota_unit=' &&
        ! printf '%s\n' "$ota_status" | grep '^ota_unit=' | grep -qv ' enabled=masked[a-z-]* active=inactive$'
}

boot_policy()
{
    test -s "$ORIGINAL" || {
        printf 'network_boot_policy=not-managed current_network=unchanged\n'
        return 0
    }
    ota_is_blocked || {
        printf 'network_boot_policy=protected current_network=offline reason=ota-not-blocked\n' >&2
        return 1
    }
    "$CONTROL" enable-current all
    printf 'network_boot_policy=protected current_network=enabled\n'
}

restore_policy()
{
    test -s "$ORIGINAL" || {
        printf 'network_boot_policy=not-managed\n'
        return 0
    }
    original=$(cat "$ORIGINAL")
    valid_setting "$original"
    "$CONTROL" boot-restore "$original"
    rm -rf "$STATE_DIR"
    sync
    printf 'network_boot_policy=restored setting=%s\n' "$original"
}

test "$(id -u)" = 0
test -x "$CONTROL"
case "${1:-status}" in
    install) install_policy ;;
    boot) boot_policy ;;
    status) status ;;
    restore) restore_policy ;;
    *) printf 'usage: %s install|boot|status|restore\n' "$0" >&2; exit 64 ;;
esac
