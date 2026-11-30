#!/bin/sh
set -u

value_from_release()
{
    file=$1
    key=$2
    sed -n "s/^${key}=//p" "$file" 2>/dev/null | head -n 1 | tr -d "\"'"
}

build_from_release()
{
    fingerprint=$(value_from_release "$1" BUILD_FINGERPRINT)
    printf '%s\n' "$fingerprint" | sed -n 's#^.*/\([0-9][0-9]*N\):.*#\1#p'
}

path_state()
{
    path=$1
    if test ! -e "$path"; then
        printf absent
    elif test -d "$path"; then
        if find "$path" -mindepth 1 -print -quit 2>/dev/null | grep -q .; then
            printf present
        else
            printf empty
        fi
    else
        printf present
    fi
}

active_slot=$(sed -n 's/.*orpheusboot\.slot_suffix=_\([ab]\).*/\1/p' /proc/cmdline)
case "$active_slot" in
    a) inactive_slot=b ;;
    b) inactive_slot=a ;;
    *) printf 'slot_check_error=active-slot-unavailable\n'; exit 1 ;;
esac

printf 'active_slot=%s\n' "$active_slot"
printf 'inactive_slot=%s\n' "$inactive_slot"
printf 'slot_%s_status=active\n' "$active_slot"
printf 'slot_%s_build=%s\n' "$active_slot" "$(build_from_release /etc/os-release)"
printf 'slot_%s_version_number=%s\n' "$active_slot" "$(value_from_release /etc/os-release VERSION_NUMBER)"
printf 'swupdate_state=%s\n' "$(systemctl is-active swupdate.service 2>/dev/null || true)"
printf 'ota_cache_state=%s\n' "$(path_state /cache/ota)"
printf 'ota_package_state=%s\n' "$(path_state /var/lib/data/ace/ota_package)"
printf 'rescue_request_state=%s\n' "$(path_state /var/lib/failure-manager/force-ota-check)"

selected_slot=$(boot_control_utility -s 2>/dev/null |
    awk '$1 ~ /^_[ab]$/ && $4 == "Yes" {sub(/^_/, "", $1); print $1; exit}')
case "$selected_slot" in
    a | b) printf 'selected_slot=%s\n' "$selected_slot" ;;
    *) printf 'selected_slot=unknown\n' ;;
esac

partition=/dev/block/platform/system_${inactive_slot}
if test ! -b "$partition"; then
    alternative=/dev/disk/by-partlabel/system_${inactive_slot}
    test -b "$alternative" && partition=$alternative
fi
if test ! -b "$partition"; then
    printf 'slot_%s_status=partition-missing\n' "$inactive_slot"
    exit 0
fi

mountpoint=/tmp/openvega-slot-check.$$
mounted=false
cleanup()
{
    if test "$mounted" = true; then
        umount "$mountpoint" >/dev/null 2>&1 || true
    fi
    rmdir "$mountpoint" >/dev/null 2>&1 || true
}
trap cleanup EXIT HUP INT TERM
mkdir -m 0700 "$mountpoint"
if ! mount -t squashfs -o ro,nosuid,nodev,noexec "$partition" "$mountpoint"; then
    printf 'slot_%s_status=mount-failed\n' "$inactive_slot"
    exit 0
fi
mounted=true

release=$mountpoint/etc/os-release
if test ! -r "$release"; then
    printf 'slot_%s_status=os-release-missing\n' "$inactive_slot"
    exit 0
fi
printf 'slot_%s_status=readable\n' "$inactive_slot"
printf 'slot_%s_build=%s\n' "$inactive_slot" "$(build_from_release "$release")"
printf 'slot_%s_version_number=%s\n' "$inactive_slot" "$(value_from_release "$release" VERSION_NUMBER)"
