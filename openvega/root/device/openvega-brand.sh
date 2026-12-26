#!/bin/sh
set -eu

TARGET=/var/lib/pkgmgrd/packages/com.amazon.smplighthouse.launcher/bundle/assets/node_modules/@amzn/ftv-jarvis-experience/dist/js/src/Assets/img_logo_ftv_2x.png
PAYLOAD=/var/lib/developer/openvega-logo.png
STATE_DIR=/var/lib/developer/openvega-brand
BACKUP=${STATE_DIR}/launcher-logo.stock.png
BACKUP_HASH=${STATE_DIR}/launcher-logo.stock.sha256
PAYLOAD_HASH=b86ba689f15d351a98c410337aa80d1ea23a8c0fc8c319588d2a4ff139cc1235

hash_file()
{
    sha256sum "$1" | awk '{print $1}'
}

launcher_pid()
{
    for process in /proc/[0-9]*; do
        test -r "$process/cmdline" || continue
        command=$(tr '\000' '\n' < "$process/cmdline" 2>/dev/null || true)
        test "$command" = "com.amazon.smplighthouse.launcher#anon_0" || continue
        printf '%s\n' "${process#/proc/}"
        return 0
    done
    return 1
}

restart_launcher()
{
    old=$(launcher_pid || true)
    test -n "$old" && kill -TERM "$old" 2>/dev/null || true
}

stage_content()
{
    source=$1
    temporary=${TARGET}.openvega.$$
    rm -f "$temporary"
    cp -p "$TARGET" "$temporary"
    owner=$(stat -c %u:%g "$TARGET")
    mode=$(stat -c %a "$TARGET")
    label=$(getfattr --only-values -n security.SMACK64 "$TARGET" 2>/dev/null || true)
    cat "$source" > "$temporary"
    chown "$owner" "$temporary"
    chmod "$mode" "$temporary"
    test -z "$label" || setfattr -n security.SMACK64 -v "$label" "$temporary"
    mv -f "$temporary" "$TARGET"
}

status()
{
    if test ! -f "$TARGET"; then
        printf 'state=unsupported\n'
        return 0
    fi
    current=$(hash_file "$TARGET")
    if test "$current" = "$PAYLOAD_HASH"; then
        printf 'state=installed\n'
    elif test -f "$BACKUP" && test -f "$BACKUP_HASH" &&
         test "$current" = "$(cat "$BACKUP_HASH")"; then
        printf 'state=stock\n'
    elif test -f "$BACKUP"; then
        printf 'state=changed\n'
    else
        printf 'state=stock\n'
    fi
}

check_logo()
{
    if test ! -f "$TARGET"; then
        printf 'OPENVEGA_LOGO_PREFLIGHT state=unsupported reason=missing-target\n'
        return 3
    fi
    if test -e "$BACKUP" || test -e "$BACKUP_HASH"; then
        test -f "$BACKUP" && test -f "$BACKUP_HASH" &&
            test "$(hash_file "$BACKUP")" = "$(cat "$BACKUP_HASH")" || {
                printf 'OPENVEGA_LOGO_PREFLIGHT state=conflict reason=invalid-backup\n'
                return 4
            }
    fi
    if test "$(hash_file "$TARGET")" = "$PAYLOAD_HASH" && test ! -f "$BACKUP"; then
        printf 'OPENVEGA_LOGO_PREFLIGHT state=conflict reason=payload-without-backup\n'
        return 4
    fi
    printf 'OPENVEGA_LOGO_PREFLIGHT state=supported\n'
}

apply_logo()
{
    test "$(id -u)" = 0
    if test ! -f "$TARGET"; then
        printf 'OPENVEGA_LOGO_UNSUPPORTED\n'
        return 3
    fi
    test "$(hash_file "$PAYLOAD")" = "$PAYLOAD_HASH"
    install -d -o root -g root -m 0700 "$STATE_DIR"
    if test ! -f "$BACKUP"; then
        test "$(hash_file "$TARGET")" != "$PAYLOAD_HASH" || {
            echo "OpenVega logo is present but its stock backup is missing" >&2
            exit 1
        }
        cp -p "$TARGET" "$BACKUP"
        hash_file "$BACKUP" > "$BACKUP_HASH"
        chmod 0600 "$BACKUP" "$BACKUP_HASH"
    fi
    test "$(hash_file "$BACKUP")" = "$(cat "$BACKUP_HASH")"
    stage_content "$PAYLOAD"
    test "$(hash_file "$TARGET")" = "$PAYLOAD_HASH"
    restart_launcher
    printf 'OPENVEGA_LOGO_INSTALLED\n'
}

restore_logo()
{
    test "$(id -u)" = 0
    test -f "$BACKUP"
    test "$(hash_file "$BACKUP")" = "$(cat "$BACKUP_HASH")"
    stage_content "$BACKUP"
    test "$(hash_file "$TARGET")" = "$(cat "$BACKUP_HASH")"
    restart_launcher
    printf 'OPENVEGA_LOGO_RESTORED\n'
}

case "${1:-status}" in
    check) check_logo ;;
    status) status ;;
    apply) apply_logo ;;
    restore) restore_logo ;;
    *) echo "usage: $0 check|status|apply|restore" >&2; exit 2 ;;
esac
