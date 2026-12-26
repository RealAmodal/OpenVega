#!/bin/sh
set -u

PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH

SELF=/var/lib/developer/openvega-ota.sh
STATE_DIR=/var/lib/developer/openvega-ota
PENDING=${STATE_DIR}/pending
CONFIRMED=${STATE_DIR}/blocked
UNITS=
for unit in aceotad.service swupdate.service swupdate.socket rescueOTA.path rescueOTA.service; do  # older firmware has no rescueOTA
    for folder in /lib/systemd/system /usr/lib/systemd/system /etc/systemd/system; do
        if test -e "$folder/$unit"; then UNITS="$UNITS $unit"; break; fi
    done
done
ROLLBACK_SECONDS=600

ensure_state()
{
    install -d -o root -g root -m 0700 "$STATE_DIR"
}

read_file()
{
    test -f "$1" && cat "$1"
}

write_file()
{
    printf '%s\n' "$2" > "$1.tmp"
    chmod 0600 "$1.tmp"
    mv -f "$1.tmp" "$1"
}

remove_state_tree()
{
    case "$1" in
        "$STATE_DIR"/*) rm -rf "$1" ;;
        *) printf 'refusing unsafe state removal: %s\n' "$1" >&2; return 1 ;;
    esac
}

mode()
{
    if test -d "$PENDING"; then
        printf pending
    elif test -d "$CONFIRMED"; then
        printf blocked
    else
        printf not-managed
    fi
}

record_prestate()
{
    directory=$1
    for unit in $UNITS; do
        write_file "$directory/active.$unit" "$(systemctl is-active "$unit" 2>/dev/null || true)"
        write_file "$directory/enabled.$unit" "$(systemctl is-enabled "$unit" 2>/dev/null || true)"
    done
}

apply_block()
{
    systemctl stop $UNITS >/dev/null 2>&1 || true
    systemctl mask --runtime $UNITS >/dev/null 2>&1 || return 1
    for unit in $UNITS; do
        test "$(systemctl is-active "$unit" 2>/dev/null || true)" != active || return 1
        case "$(systemctl is-enabled "$unit" 2>/dev/null || true)" in
            masked | masked-runtime) ;;
            *) return 1 ;;
        esac
    done
}

restore_from()
{
    source=$1
    systemctl unmask --runtime $UNITS >/dev/null 2>&1 || true
    for unit in $UNITS; do
        case "$(read_file "$source/enabled.$unit" || true)" in
            masked-runtime) systemctl mask --runtime "$unit" >/dev/null 2>&1 || true ;;
        esac
        if test "$(read_file "$source/active.$unit" || true)" = active; then
            systemctl start "$unit" >/dev/null 2>&1 || true
        fi
    done
}

status()
{
    printf 'ota_policy=%s\n' "$(mode)"
    for unit in $UNITS; do
        printf 'ota_unit=%s enabled=%s active=%s\n' \
            "$unit" \
            "$(systemctl is-enabled "$unit" 2>/dev/null || true)" \
            "$(systemctl is-active "$unit" 2>/dev/null || true)"
    done
}

check_requirements()
{
    failed=0  # only an update installing right now stops it: every firmware has the services it blocks
    for unit in swupdate.service rescueOTA.service; do
        if test "$(systemctl is-active "$unit" 2>/dev/null || true)" = active; then
            printf 'OPENVEGA_OTA_PREFLIGHT state=unsafe active_unit=%s\n' "$unit"
            failed=1
        fi
    done
    test "$failed" -eq 0 || return 3
    printf 'OPENVEGA_OTA_PREFLIGHT state=supported\n'
}

stage()
{
    check_requirements >&2 || return 1
    ensure_state
    if test -d "$CONFIRMED"; then
        status
        return 0
    fi
    for unit in swupdate.service rescueOTA.service; do
        test "$(systemctl is-active "$unit" 2>/dev/null || true)" != active || {
            printf 'refusing to change OTA policy while %s is active\n' "$unit" >&2
            return 1
        }
    done
    temporary=${PENDING}.new
    remove_state_tree "$temporary"
    install -d -o root -g root -m 0700 "$temporary"
    transaction="$(cat /proc/sys/kernel/random/boot_id)-$(date +%s)-$$"
    write_file "$temporary/transaction" "$transaction"
    record_prestate "$temporary"
    mv "$temporary" "$PENDING"
    if ! apply_block; then
        restore_from "$PENDING" || true
        remove_state_tree "$PENDING"
        printf 'OTA block failed; original state restored\n' >&2
        return 1
    fi
    (
        trap '' HUP
        sleep "$ROLLBACK_SECONDS"
        "$SELF" rollback "$transaction"
    ) </dev/null >/dev/null 2>&1 &
    write_file "$PENDING/timer.pid" "$!"
    printf 'ota_policy=pending rollback_seconds=%s\n' "$ROLLBACK_SECONDS"
    status
}

confirm_block()
{
    test -d "$PENDING" || {
        test -d "$CONFIRMED" && { status; return 0; }
        printf 'no pending OTA block\n' >&2
        return 1
    }
    timer=$(read_file "$PENDING/timer.pid" || true)
    case "$timer" in
        '' | *[!0-9]*) ;;
        *) kill "$timer" >/dev/null 2>&1 || true ;;
    esac
    remove_state_tree "$CONFIRMED"
    mv "$PENDING" "$CONFIRMED"
    rm -f "$CONFIRMED/timer.pid"
    printf 'ota_policy=blocked confirmation=committed\n'
    status
}

restore()
{
    ensure_state
    if test -d "$PENDING"; then
        restore_from "$PENDING"
        remove_state_tree "$PENDING"
    elif test -d "$CONFIRMED"; then
        restore_from "$CONFIRMED"
        remove_state_tree "$CONFIRMED"
    fi
    printf 'ota_policy=not-managed restoration=complete\n'
    status
}

rollback()
{
    transaction=${1:-}
    test -d "$PENDING" || return 0
    test "$(read_file "$PENDING/transaction" || true)" = "$transaction" || return 0
    restore_from "$PENDING" || true
    remove_state_tree "$PENDING"
}

boot()
{
    ensure_state
    if test -d "$PENDING"; then
        restore_from "$PENDING" || true
        remove_state_tree "$PENDING"
    elif test -d "$CONFIRMED"; then
        apply_block
    fi
}

case "${1:-status}" in
    check) check_requirements ;;
    boot) boot ;;
    stage) stage ;;
    confirm) confirm_block ;;
    restore) restore ;;
    status) status ;;
    rollback) rollback "${2:-}" ;;
    *) printf 'usage: %s check|boot|stage|confirm|restore|status\n' "$0" >&2; exit 64 ;;
esac
