#!/bin/sh
# Changes the Settings app. The computer works out what to change (settings_patch.py), this only does it, on a copy first.
# openvega-settings.sh apply FILE   lines of: position old-bytes new-bytes
# openvega-settings.sh status | restore
set -eu
TARGET=${OPENVEGA_SETTINGS_BUNDLE:-/var/lib/pkgmgrd/packages/com.amazon.vegatvsettings/bundle/index.hermes.bundle}
STATE=${OPENVEGA_STATE:-/var/lib/developer}/openvega-developer-options
BACKUP=$STATE/index.hermes.bundle.before-openvega
INSTALLED=$STATE/installed.sha256
PARTS=$STATE/parts

hash_of() { sha256sum "$1" | cut -d ' ' -f 1; }
hex_at() { dd if="$1" bs=1 skip="$2" count="$3" 2>/dev/null | od -An -v -tx1 | tr -d ' \n'; }
ours() { test -s "$INSTALLED" && test "$(hash_of "$TARGET")" = "$(cat "$INSTALLED")"; }

replace_with()  # keeps the owner, mode and SMACK label
{
    new=$TARGET.openvega.new
    trap 'rm -f "$new"' EXIT
    cp -p "$TARGET" "$new"
    cat "$1" > "$new"
    label=$(getfattr --only-values -n security.SMACK64 "$TARGET" 2>/dev/null || true)
    test -z "$label" || setfattr -n security.SMACK64 -v "$label" "$new"
    test "$(hash_of "$new")" = "$(hash_of "$1")"
    mv -f "$new" "$TARGET"
    sync
    trap - EXIT
    vlcm terminate-app --pkg-id com.amazon.vegatvsettings --force >/dev/null 2>&1 || true
}

status()
{
    if ours; then printf 'settings=%s\n' "$(cat "$PARTS" 2>/dev/null || printf 'offline wifi')"
    elif test -s "$BACKUP"; then printf 'settings=replaced\n'  # Amazon updated the app, so the patch is gone
    else printf 'settings=stock\n'; fi
}

apply()
{
    install -d -m 0700 "$STATE"
    if ours; then original=$BACKUP; else original=$TARGET; fi
    work=$STATE/work
    cp "$original" "$work"
    while read -r at old new; do
        case "$at" in '#'*) parts=${at#'#'}; parts="$parts${old:+ $old}${new:+ $new}"; continue ;; esac
        test "$(hex_at "$work" "$at" $((${#old} / 2)))" = "$old" || { printf 'Settings changed at %s\n' "$at" >&2; rm -f "$work"; return 1; }
        rest=$new; bytes=
        while test -n "$rest"; do bytes="$bytes\\0$(printf '%03o' "0x$(printf %.2s "$rest")")"; rest=${rest#??}; done
        printf '%b' "$bytes" | dd of="$work" bs=1 seek="$at" conv=notrunc 2>/dev/null
        test "$(hex_at "$work" "$at" $((${#new} / 2)))" = "$new"
    done < "$1"
    test "$original" = "$BACKUP" || cp "$TARGET" "$BACKUP"
    hash_of "$work" > "$INSTALLED.new"
    replace_with "$work"
    mv -f "$INSTALLED.new" "$INSTALLED"
    printf '%s\n' "$parts" > "$PARTS"
    rm -f "$work"
    status
}

restore()
{
    if ours; then replace_with "$BACKUP"; fi
    rm -rf "$STATE"
    status
}

case "${1:-status}" in
    apply) apply "$2" ;;
    restore) restore ;;
    status) status ;;
    original) if ours; then printf '%s\n' "$BACKUP"; else printf '%s\n' "$TARGET"; fi ;;
    *) exit 64 ;;
esac
