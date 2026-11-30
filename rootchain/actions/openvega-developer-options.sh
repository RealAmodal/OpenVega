#!/bin/sh
set -eu

TARGET=${OPENVEGA_SETTINGS_BUNDLE:-/var/lib/pkgmgrd/packages/com.amazon.vegatvsettings/bundle/index.hermes.bundle}
STATE_DIR=${OPENVEGA_DEVELOPER_STATE:-/var/lib/developer/openvega-developer-options}
BACKUP=$STATE_DIR/index.hermes.bundle.before-openvega
INSTALLED_HASH=$STATE_DIR/installed.sha256
ALLOW_NON_ROOT=${OPENVEGA_ALLOW_NON_ROOT_TEST:-0}
SKIP_APP_CONTROL=${OPENVEGA_SKIP_APP_CONTROL:-0}

MENU_KEY=development_settings_title
MENU_LABEL='Developer (Unlocked)'
HEADING_KEY=dev_options_develop_apps_message
ALT_HEADING_KEY=dev_options_getting_started_message
HEADING='Unlocked offline with OpenVega.'
OLD_URL=https://developer.amazon.com/apps-and-games/vega
NEW_URL='https://xdaforums.com/m/amodal.13504091/?from=ov'

hash_file()
{
    sha256sum "$1" | awk '{print $1}'
}

read_hex()
{
    offset=$1
    length=$2
    dd if="$TARGET" bs=1 skip="$offset" count="$length" 2>/dev/null |
        od -An -v -tx1 | tr -d ' \n'
}

read_layout()
{
    access=$(read_hex "$ACCESS_OFFSET" 4)
    auth_value=$(read_hex "$AUTH_VALUE_OFFSET" 6)
    auth_model=$(read_hex "$AUTH_MODEL_OFFSET" 6)
}

find_unique_window_pattern()
{
    start=$1
    count=$2
    pattern=$3
    dd if="$TARGET" bs=1 skip="$start" count="$count" 2>/dev/null |
        od -An -v -tx1 |
        awk -v base="$start" -v pattern="$pattern" '
            BEGIN { pattern_count = split(pattern, wanted, " ") }
            {
                for (field = 1; field <= NF; field++) {
                    byte_count++
                    bytes[byte_count] = tolower($field)
                }
            }
            END {
                match_count = 0
                for (offset = 1; offset <= byte_count - pattern_count + 1; offset++) {
                    matched = 1
                    for (pattern_index = 1; pattern_index <= pattern_count; pattern_index++) {
                        if (wanted[pattern_index] != "??" && bytes[offset + pattern_index - 1] != wanted[pattern_index]) {
                            matched = 0
                            break
                        }
                    }
                    if (matched) {
                        match_count++
                        match_offset = base + offset - 1
                    }
                }
                if (match_count != 1) exit 44
                print match_offset
            }
        '
}

identify_layout()
{
    layout=
    layout_state=
    ACCESS_OFFSET=11021380
    AUTH_VALUE_OFFSET=11034678
    AUTH_MODEL_OFFSET=11036756
    AUTH_VALUE_STOCK=3703030419b2
    AUTH_VALUE_PATCHED=37030305949e
    AUTH_MODEL_STOCK=3700000219b2
    AUTH_MODEL_PATCHED=37000002949e
    read_layout
    if test "$access" = 78017801 && test "$auth_value" = "$AUTH_VALUE_PATCHED" && test "$auth_model" = "$AUTH_MODEL_PATCHED"; then
        layout=kcli-364981
        layout_state=patched
    elif test "$access" = 51010001 && test "$auth_value" = "$AUTH_VALUE_STOCK" && test "$auth_model" = "$AUTH_MODEL_STOCK"; then
        layout=kcli-364981
        layout_state=stock
    else
        ACCESS_OFFSET=10992078
        AUTH_VALUE_OFFSET=11005292
        AUTH_MODEL_OFFSET=11005318
        AUTH_VALUE_STOCK=370303041db0
        AUTH_VALUE_PATCHED=37030305059d
        AUTH_MODEL_STOCK=370506083fc8
        AUTH_MODEL_PATCHED=37050608a5a0
        read_layout
        if test "$access" = 78017801 && test "$auth_value" = "$AUTH_VALUE_PATCHED" && test "$auth_model" = "$AUTH_MODEL_PATCHED"; then
            layout=legacy
            layout_state=patched
        elif test "$access" = 51010001 && test "$auth_value" = "$AUTH_VALUE_STOCK" && test "$auth_model" = "$AUTH_MODEL_STOCK"; then
            layout=legacy
            layout_state=stock
        fi
    fi

    if test -z "$layout"; then
        access_signature=$(find_unique_window_pattern 10980000 800000 \
            '51 01 00 01 37 00 01 03 ?? 99 ?? ?? ?? ?? 2e 06 07 16 36 05 06 04 99 29' || true)
        auth_value_signature=$(find_unique_window_pattern 10980000 800000 \
            '37 05 03 07 ?? b8 2e 03 07 09 36 03 03 03 6f ?? ?? ?? ?? ?? ?? 54 03 06 08 05 03 96 04 5c 03 87 03 05 90 16 05 2e 06 04 00' || true)
        auth_model_signature=$(find_unique_window_pattern 10980000 800000 \
            '29 00 02 2e 00 00 09 36 00 00 01 6f ?? ?? ?? ?? ?? ?? 3b 01 00 01 ?? be 76 00 5c 00 32 01 6c 00 01 2a' || true)
        if test -n "$access_signature" && test -n "$auth_value_signature" && test -n "$auth_model_signature"; then
            ACCESS_OFFSET=$((access_signature + 10))
            AUTH_VALUE_OFFSET=$((auth_value_signature + 15))
            AUTH_MODEL_OFFSET=$((auth_model_signature + 12))
            read_layout
            case "$auth_value:$auth_model" in
                37030304??b2:37000002??b2)
                    auth_destination_signature=$(find_unique_window_pattern \
                        $((AUTH_VALUE_OFFSET - 256)) 512 '37 03 03 05 ?? 9e' || true)
                    if test -n "$auth_destination_signature"; then
                        AUTH_DESTINATION_OFFSET=$((auth_destination_signature + 4))
                        AUTH_DESTINATION=$(read_hex "$AUTH_DESTINATION_OFFSET" 2)
                        AUTH_VALUE_PATCHED="37030305$AUTH_DESTINATION"
                        AUTH_MODEL_PATCHED="37000002$AUTH_DESTINATION"
                        layout=auto-signature
                        layout_state=stock
                    fi
                    ;;
                37030305??9e:37000002??9e)
                    if test "${auth_value#37030305}" = "${auth_model#37000002}"; then
                        layout=auto-signature
                        layout_state=patched
                        AUTH_VALUE_PATCHED=$auth_value
                        AUTH_MODEL_PATCHED=$auth_model
                    fi
                    ;;
            esac
        fi
    fi
    test -n "$layout"
}

patch_offline_access()
{
    test "$layout_state" = stock || return 0
    printf '\170\001\170\001' | dd of="$TARGET" bs=1 seek="$ACCESS_OFFSET" conv=notrunc 2>/dev/null
    case "$layout" in
        kcli-364981)
            printf '\067\003\003\005\224\236' | dd of="$TARGET" bs=1 seek="$AUTH_VALUE_OFFSET" conv=notrunc 2>/dev/null
            printf '\067\000\000\002\224\236' | dd of="$TARGET" bs=1 seek="$AUTH_MODEL_OFFSET" conv=notrunc 2>/dev/null
            ;;
        legacy)
            printf '\067\003\003\005\005\235' | dd of="$TARGET" bs=1 seek="$AUTH_VALUE_OFFSET" conv=notrunc 2>/dev/null
            printf '\067\005\006\010\245\240' | dd of="$TARGET" bs=1 seek="$AUTH_MODEL_OFFSET" conv=notrunc 2>/dev/null
            ;;
        auto-signature)
            first=$(printf '%s' "$AUTH_DESTINATION" | cut -c 1-2)
            second=$(printf '%s' "$AUTH_DESTINATION" | cut -c 3-4)
            printf '\067\003\003\005' | dd of="$TARGET" bs=1 seek="$AUTH_VALUE_OFFSET" conv=notrunc 2>/dev/null
            printf "\\$(printf '%03o' "$((0x$first))")\\$(printf '%03o' "$((0x$second))")" |
                dd of="$TARGET" bs=1 seek=$((AUTH_VALUE_OFFSET + 4)) conv=notrunc 2>/dev/null
            printf '\067\000\000\002' | dd of="$TARGET" bs=1 seek="$AUTH_MODEL_OFFSET" conv=notrunc 2>/dev/null
            printf "\\$(printf '%03o' "$((0x$first))")\\$(printf '%03o' "$((0x$second))")" |
                dd of="$TARGET" bs=1 seek=$((AUTH_MODEL_OFFSET + 4)) conv=notrunc 2>/dev/null
            ;;
    esac
    test "$(read_hex "$ACCESS_OFFSET" 4)" = 78017801
    test "$(read_hex "$AUTH_VALUE_OFFSET" 6)" = "$AUTH_VALUE_PATCHED"
    test "$(read_hex "$AUTH_MODEL_OFFSET" 6)" = "$AUTH_MODEL_PATCHED"
}

identify_wifi_persist_layout()
{
    WIFI_PERSIST_OFFSET=
    WIFI_PERSIST_STATE=

    # The Settings network wrapper calls:
    # enableNetworkInterface(WIFI_INTERFACE_ID, enabled, persist).
    # These are the shipped persist-boolean locations for the supported
    # Settings layouts. Branding and the offline Developer Options patch do
    # not move or alter this instruction.
    for candidate in 2318765 1161972 2317003 1988602 2346730 2346728; do
        test "$candidate" -lt "$(stat -c %s "$TARGET")" || continue
        case "$(read_hex "$((candidate - 6))" 15)" in
            37030203????780255020507030602|37010003????780055000203010500)
                WIFI_PERSIST_OFFSET=$candidate
                WIFI_PERSIST_STATE=stock
                return 0
                ;;
            37030203????790255020507030602|37010003????790055000203010500)
                WIFI_PERSIST_OFFSET=$candidate
                WIFI_PERSIST_STATE=patched
                return 0
                ;;
        esac
    done

    # Minor rebuilds can move the same wrapper. Accept only one structural
    # match and refuse ambiguous bundles.
    signature=$(find_unique_window_pattern 0 "$(stat -c %s "$TARGET")" \
        '37 03 02 03 ?? ?? ?? 02 55 02 05 07 03 06 02' || true)
    if test -n "$signature"; then
        WIFI_PERSIST_OFFSET=$((signature + 6))
    else
        signature=$(find_unique_window_pattern 0 "$(stat -c %s "$TARGET")" \
            '37 01 00 03 ?? ?? ?? 00 55 00 02 03 01 05 00' || true)
        test -n "$signature" || return 1
        WIFI_PERSIST_OFFSET=$((signature + 6))
    fi
    case "$(read_hex "$WIFI_PERSIST_OFFSET" 2)" in
        7800|7802) WIFI_PERSIST_STATE=stock ;;
        7900|7902) WIFI_PERSIST_STATE=patched ;;
        *) return 1 ;;
    esac
}

patch_wifi_nonpersistent()
{
    identify_wifi_persist_layout || return 1
    test "$WIFI_PERSIST_STATE" = stock || return 0
    register=$(read_hex "$((WIFI_PERSIST_OFFSET + 1))" 1)
    printf '\171' | dd of="$TARGET" bs=1 seek="$WIFI_PERSIST_OFFSET" conv=notrunc 2>/dev/null
    test "$(read_hex "$WIFI_PERSIST_OFFSET" 2)" = "79$register"
    WIFI_PERSIST_STATE=patched
}

replace_unique()
{
    old=$1
    new=$2
    width=${#old}
    offsets=$(grep -abo "$old" "$TARGET" | cut -d: -f1 || true)
    test "$(printf '%s\n' "$offsets" | grep -c . || true)" -eq 1
    test "${#new}" -le "$width"
    printf "%-${width}s" "$new" | dd of="$TARGET" bs=1 seek="$offsets" conv=notrunc 2>/dev/null
}

patch_branding()
{
    replace_unique "$MENU_KEY" "$MENU_LABEL"
    heading_count=$(grep -abo "$HEADING_KEY" "$TARGET" | wc -l)
    alt_count=$(grep -abo "$ALT_HEADING_KEY" "$TARGET" | wc -l)
    url_count=$(grep -abo "$OLD_URL" "$TARGET" | wc -l)
    if test "$heading_count:$alt_count:$url_count" = 1:1:1; then
        replace_unique "$HEADING_KEY" "$HEADING"
        replace_unique "$ALT_HEADING_KEY" "$HEADING"
        replace_unique "$OLD_URL" "$NEW_URL"
    elif test "$heading_count:$alt_count:$url_count" != 0:0:0; then
        return 1
    fi
    test "$(grep -abo "$MENU_LABEL" "$TARGET" | wc -l)" -eq 1
}

check_branding_layout()
{
    menu_count=$(grep -abo "$MENU_KEY" "$TARGET" | wc -l)
    heading_count=$(grep -abo "$HEADING_KEY" "$TARGET" | wc -l)
    alt_count=$(grep -abo "$ALT_HEADING_KEY" "$TARGET" | wc -l)
    url_count=$(grep -abo "$OLD_URL" "$TARGET" | wc -l)
    test "$menu_count" -eq 1
    test "$heading_count:$alt_count:$url_count" = 1:1:1 ||
        test "$heading_count:$alt_count:$url_count" = 0:0:0
}

check_patch()
{
    test -s "$TARGET" || {
        printf 'OPENVEGA_SETTINGS_PREFLIGHT state=unsupported reason=missing-bundle\n'
        return 3
    }
    status_value=$(status)
    case "$status_value" in
        developer_options=unlocked)
            printf 'OPENVEGA_SETTINGS_PREFLIGHT state=supported layout=installed wifi_persist=patched\n'
            return 0
            ;;
        developer_options=upgrade-required)
            identify_wifi_persist_layout && {
                printf 'OPENVEGA_SETTINGS_PREFLIGHT state=supported layout=installed wifi_persist=%s\n' "$WIFI_PERSIST_STATE"
                return 0
            }
            ;;
        developer_options=changed)
            printf 'OPENVEGA_SETTINGS_PREFLIGHT state=conflict reason=changed-existing-patch\n'
            return 4
            ;;
        developer_options=not-managed) ;;
        *)
            printf 'OPENVEGA_SETTINGS_PREFLIGHT state=unsupported reason=unknown-state\n'
            return 3
            ;;
    esac
    identify_layout || {
        printf 'OPENVEGA_SETTINGS_PREFLIGHT state=unsupported reason=developer-options-layout\n'
        return 3
    }
    identify_wifi_persist_layout || {
        printf 'OPENVEGA_SETTINGS_PREFLIGHT state=unsupported reason=wifi-persistence-layout\n'
        return 3
    }
    check_branding_layout || {
        printf 'OPENVEGA_SETTINGS_PREFLIGHT state=unsupported reason=branding-layout\n'
        return 3
    }
    printf 'OPENVEGA_SETTINGS_PREFLIGHT state=supported layout=%s wifi_persist=%s\n' \
        "$layout" "$WIFI_PERSIST_STATE"
}

restart_settings()
{
    test "$SKIP_APP_CONTROL" = 1 || vlcm terminate-app --pkg-id com.amazon.vegatvsettings --force >/dev/null 2>&1 || true
}

status()
{
    if test -s "$INSTALLED_HASH" && test -s "$TARGET" && test "$(hash_file "$TARGET")" = "$(cat "$INSTALLED_HASH")"; then
        if identify_wifi_persist_layout && test "$WIFI_PERSIST_STATE" = patched; then
            printf 'developer_options=unlocked\n'
        else
            printf 'developer_options=upgrade-required\n'
        fi
    elif test -e "$STATE_DIR"; then
        printf 'developer_options=changed\n'
    else
        printf 'developer_options=not-managed\n'
    fi
}

install_patch()
{
    status_value=$(status)
    test "$status_value" != developer_options=unlocked || { printf 'OPENVEGA_DEVELOPER_OPTIONS state=already-installed\n'; return 0; }
    if test "$status_value" = developer_options=upgrade-required; then
        original=$TARGET
        owner_group=$(stat -c %u:%g "$original")
        mode=$(stat -c %a "$original")
        smack=$(getfattr --only-values -n security.SMACK64 "$original" 2>/dev/null || true)
        stage=$original.openvega.$$
        trap 'rm -f "$stage"' EXIT HUP INT TERM
        cp -p "$original" "$stage"
        TARGET=$stage
        patch_wifi_nonpersistent || { printf 'OPENVEGA_DEVELOPER_OPTIONS state=unsupported\n'; return 3; }
        installed=$(hash_file "$stage")
        chown "$owner_group" "$stage"
        chmod "$mode" "$stage"
        test -z "$smack" || setfattr -n security.SMACK64 -v "$smack" "$stage"
        mv -f "$stage" "$original"
        TARGET=$original
        trap - EXIT HUP INT TERM
        printf '%s\n' "$installed" > "$INSTALLED_HASH"
        chmod 0600 "$INSTALLED_HASH" "$BACKUP"
        sync
        test "$(hash_file "$TARGET")" = "$installed"
        restart_settings
        printf 'OPENVEGA_DEVELOPER_OPTIONS state=updated wifi_persist=false\n'
        return 0
    fi
    test "$status_value" = developer_options=not-managed || { printf '%s\n' "$status_value" >&2; return 1; }
    identify_layout || { printf 'OPENVEGA_DEVELOPER_OPTIONS state=unsupported\n'; return 3; }
    identify_wifi_persist_layout || { printf 'OPENVEGA_DEVELOPER_OPTIONS state=unsupported\n'; return 3; }

    original=$TARGET
    owner_group=$(stat -c %u:%g "$original")
    mode=$(stat -c %a "$original")
    smack=$(getfattr --only-values -n security.SMACK64 "$original" 2>/dev/null || true)
    install -d -m 0700 "$STATE_DIR"
    cp -p "$original" "$BACKUP"
    stage=$original.openvega.$$
    trap 'rm -f "$stage"' EXIT HUP INT TERM
    cp -p "$original" "$stage"
    TARGET=$stage
    patch_offline_access
    patch_branding
    patch_wifi_nonpersistent || { printf 'OPENVEGA_DEVELOPER_OPTIONS state=unsupported\n'; return 3; }
    installed=$(hash_file "$stage")
    chown "$owner_group" "$stage"
    chmod "$mode" "$stage"
    test -z "$smack" || setfattr -n security.SMACK64 -v "$smack" "$stage"
    mv -f "$stage" "$original"
    TARGET=$original
    trap - EXIT HUP INT TERM
    printf '%s\n' "$installed" > "$INSTALLED_HASH"
    chmod 0600 "$INSTALLED_HASH" "$BACKUP"
    sync
    test "$(hash_file "$TARGET")" = "$installed"
    restart_settings
    printf 'OPENVEGA_DEVELOPER_OPTIONS state=installed layout=%s\n' "$layout"
}

restore_patch()
{
    if ! test -s "$BACKUP" || ! test -s "$INSTALLED_HASH"; then
        printf 'OPENVEGA_DEVELOPER_OPTIONS state=not-managed\n'
        return 0
    fi
    test "$(hash_file "$TARGET")" = "$(cat "$INSTALLED_HASH")"
    owner_group=$(stat -c %u:%g "$TARGET")
    mode=$(stat -c %a "$TARGET")
    smack=$(getfattr --only-values -n security.SMACK64 "$TARGET" 2>/dev/null || true)
    stage=$TARGET.openvega-restore.$$
    trap 'rm -f "$stage"' EXIT HUP INT TERM
    cp -p "$TARGET" "$stage"
    cat "$BACKUP" > "$stage"
    chown "$owner_group" "$stage"
    chmod "$mode" "$stage"
    test -z "$smack" || setfattr -n security.SMACK64 -v "$smack" "$stage"
    mv -f "$stage" "$TARGET"
    trap - EXIT HUP INT TERM
    rm -rf "$STATE_DIR"
    sync
    restart_settings
    printf 'OPENVEGA_DEVELOPER_OPTIONS state=restored\n'
}

test "$ALLOW_NON_ROOT" = 1 || test "$(id -u)" = 0
test -s "$TARGET"
case "${1:-status}" in
    check) check_patch ;;
    install) install_patch ;;
    status) status ;;
    restore) restore_patch ;;
    *) printf 'Usage: %s {check|install|status|restore}\n' "$0" >&2; exit 2 ;;
esac
