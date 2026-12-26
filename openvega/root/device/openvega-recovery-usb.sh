#!/bin/sh
set -eu

GADGET_ROOT=/sys/kernel/config/usb_gadget
STOCK_GADGET=$GADGET_ROOT/g1
FALLBACK_GADGET=$GADGET_ROOT/openvega
STATE_DIR=/var/lib/developer/openvega-recovery
OWNED_GADGET=$STATE_DIR/owns-usb-gadget
PID_FILE=/run/openvega-recoveryd.pid

select_gadget()
{
    GADGET=$1
    CONFIG=$GADGET/configs/c.1
    FUNCTION=$GADGET/functions/acm.usb0
    LINK=$CONFIG/acm.usb0
}

select_present_gadget()
{
    if test -d "$STOCK_GADGET/configs/c.1"; then
        select_gadget "$STOCK_GADGET"
    elif test -d "$FALLBACK_GADGET/configs/c.1"; then
        select_gadget "$FALLBACK_GADGET"
    else
        return 1
    fi
}

udc_name()
{
    current=$(cat "$GADGET/UDC" 2>/dev/null || true)
    if test -n "$current"; then
        printf '%s\n' "$current"
        return 0
    fi
    for candidate in /sys/class/udc/*; do
        test -e "$candidate" || continue
        basename "$candidate"
        return 0
    done
    return 1
}

unbind()
{
    printf '\n' > "$GADGET/UDC"
}

bind()
{
    printf '%s' "$1" > "$GADGET/UDC"
}

status()
{
    if ! select_present_gadget; then
        printf 'recovery_usb=not-installed\n'
        return 0
    fi
    if test -L "$LINK" && test -c /dev/ttyGS0; then
        printf 'recovery_usb=ready device=/dev/ttyGS0\n'
    elif test -e "$LINK" || test -e "$FUNCTION"; then
        printf 'recovery_usb=changed\n'
    else
        printf 'recovery_usb=not-installed\n'
    fi
}

check_channel()
{
    test -d "$GADGET_ROOT" || {
        printf 'OPENVEGA_USB_PREFLIGHT state=unsupported reason=no-configfs-gadget\n'
        return 3
    }
    if select_present_gadget; then
        if test -e "$LINK" && ! test -L "$LINK"; then
            printf 'OPENVEGA_USB_PREFLIGHT state=conflict reason=non-symlink-acm-entry\n'
            return 4
        fi
    fi
    udc=$(udc_name || true)
    test -n "$udc" || {
        printf 'OPENVEGA_USB_PREFLIGHT state=unsupported reason=no-udc\n'
        return 3
    }
    printf 'OPENVEGA_USB_PREFLIGHT state=supported udc=%s\n' "$udc"
}

create_fallback_gadget()
{
    select_gadget "$FALLBACK_GADGET"
    install -d -o root -g root -m 0700 "$STATE_DIR"
    mkdir "$GADGET"
    printf '0x0200' > "$GADGET/bcdUSB"
    printf '0x0100' > "$GADGET/bcdDevice"
    printf '0x1949' > "$GADGET/idVendor"
    printf '0x2138' > "$GADGET/idProduct"
    printf '0x02' > "$GADGET/bDeviceClass"
    mkdir "$GADGET/strings/0x409"
    serial=$(tr -d '\000\r\n' < /proc/device-tree/serial-number 2>/dev/null || true)
    test -n "$serial" || serial=OpenVega
    printf '%s' "$serial" > "$GADGET/strings/0x409/serialnumber"
    printf 'Vega' > "$GADGET/strings/0x409/manufacturer"
    printf 'Recovery' > "$GADGET/strings/0x409/product"
    mkdir "$CONFIG"
    mkdir "$CONFIG/strings/0x409"
    printf 'Recovery' > "$CONFIG/strings/0x409/configuration"
    printf '0xc0' > "$CONFIG/bmAttributes"
    printf '250' > "$CONFIG/MaxPower"
    mkdir "$FUNCTION"
    ln -s "$FUNCTION" "$LINK"
    printf '%s\n' "$GADGET" > "$OWNED_GADGET"
    chmod 0600 "$OWNED_GADGET"
    bind "$(udc_name)"
}

install_channel()
{
    if ! select_present_gadget; then
        create_fallback_gadget
        wait_for_serial
        status
        return 0
    fi
    if test -L "$LINK" && test -c /dev/ttyGS0; then
        status
        return 0
    fi
    udc=$(udc_name)
    unbind
    if test -e "$LINK" && ! test -L "$LINK"; then
        bind "$udc" || true
        printf 'refusing non-symlink USB recovery entry\n' >&2
        return 1
    fi
    rm -f "$LINK"
    rmdir "$FUNCTION" 2>/dev/null || true
    mkdir "$FUNCTION"
    if ! ln -s "$FUNCTION" "$LINK"; then
        rmdir "$FUNCTION" 2>/dev/null || true
        bind "$udc" || true
        return 1
    fi
    if ! bind "$udc"; then
        rm -f "$LINK"
        rmdir "$FUNCTION" 2>/dev/null || true
        bind "$udc" || true
        return 1
    fi
    wait_for_serial
    status
}

wait_for_serial()
{
    for _attempt in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 43 44 45 46 47 48 49 50; do
        test -c /dev/ttyGS0 && break
        sleep 0.1
    done
    test -c /dev/ttyGS0
}

remove_owned_gadget()
{
    select_gadget "$FALLBACK_GADGET"
    test -d "$GADGET" || { rm -f "$OWNED_GADGET"; return 0; }
    unbind
    rm -f "$LINK"
    rmdir "$FUNCTION" 2>/dev/null || true
    rmdir "$CONFIG/strings/0x409"
    rmdir "$CONFIG"
    rmdir "$GADGET/configs"
    rmdir "$GADGET/functions"
    rmdir "$GADGET/strings/0x409"
    rmdir "$GADGET/strings"
    rmdir "$GADGET"
    rm -f "$OWNED_GADGET"
}

restore_channel()
{
    if test -s "$OWNED_GADGET"; then
        remove_owned_gadget
        printf 'recovery_usb=restored cleanup=complete\n'
        return 0
    fi
    if ! select_present_gadget; then
        printf 'recovery_usb=not-installed\n'
        return 0
    fi
    if ! test -e "$LINK" && ! test -e "$FUNCTION"; then
        printf 'recovery_usb=not-installed\n'
        return 0
    fi
    udc=$(udc_name)
    unbind
    rm -f "$LINK"
    cleanup=complete
    if ! rmdir "$FUNCTION" 2>/dev/null; then
        cleanup=pending
    fi
    bind "$udc"
    printf 'recovery_usb=restored cleanup=%s\n' "$cleanup"
}

quiesce_channel()
{
    rm -f "$STATE_DIR/installed-boot-id"
    if test -s "$PID_FILE"; then
        pid=$(cat "$PID_FILE")
        case "$pid" in
            *[!0-9]*|'') ;;
            *)
                kill "$pid" 2>/dev/null || true
                for _attempt in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
                    kill -0 "$pid" 2>/dev/null || break
                    sleep 0.1
                done
                ;;
        esac
    fi
    printf 'recovery_channel=quiesced\n'
}

test "$(id -u)" = 0
case "${1:-status}" in
    check) check_channel ;;
    install | boot) install_channel ;;
    quiesce) quiesce_channel ;;
    disable) quiesce_channel; restore_channel ;;
    restore) restore_channel ;;
    status) status ;;
    *) printf 'usage: %s check|install|boot|quiesce|disable|restore|status\n' "$0" >&2; exit 64 ;;
esac
