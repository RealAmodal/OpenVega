#!/bin/sh
set -u

PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH

STATE_DIR=/var/lib/developer/openvega-protection
MODE_FILE=$STATE_DIR/mode
HOSTS_FILE=$STATE_DIR/hosts
HOSTS_TARGET=/etc/hosts
HOSTS_MOUNT_UNIT=etc-hosts.mount
HOSTS_MOUNT_FILE=/run/systemd/system/$HOSTS_MOUNT_UNIT
NETWORK_ACTION=/var/lib/developer/openvega-network.sh
RECOVERY_ACTION=/var/lib/developer/openvega-recovery-usb.sh
RECOVERY_DAEMON=/var/lib/servicergrd/openvega-recoveryd
RECOVERY_INSTALL_BOOT=/var/lib/developer/openvega-recovery/installed-boot-id
UNITS="appfwk-cfgsvc.service appfwk-cfgsvc-boot.timer appfwk-cfgsvc-daily.timer device-messaging.service loggingrc.service loggingrc.timer minerva.service usagestats.service ace_logmgr.service acrreport.service dev-monitor-report.service dev-monitor-report.timer"
IPV4_CHAIN=OPENVEGA_LOCKDOWN
IPV6_CHAIN=OPENVEGA_LOCKDOWN
ALLOWLIST=$STATE_DIR/lockdown-allowlist

write_file()
{
    printf '%s\n' "$2" > "$1.tmp"
    chmod 0600 "$1.tmp"
    mv -f "$1.tmp" "$1"
}

read_file()
{
    test -f "$1" && cat "$1"
}

unit_exists()
{
    systemctl cat "$1" >/dev/null 2>&1
}

recovery_installed()
{
    test -x "$RECOVERY_ACTION"
    test -x "$RECOVERY_DAEMON"
    test -s "$RECOVERY_INSTALL_BOOT"
}

boot_network_protected()
{
    test -x "$NETWORK_ACTION" || return 1
    "$NETWORK_ACTION" status 2>/dev/null |
        grep -q '^network_boot_policy=protected '
}

record_prestate()
{
    test -d "$STATE_DIR/prestate" && return 0
    install -d -o root -g root -m 0700 "$STATE_DIR/prestate"
    for unit in $UNITS; do
        unit_exists "$unit" || continue
        write_file "$STATE_DIR/prestate/active.$unit" \
            "$(systemctl is-active "$unit" 2>/dev/null || true)"
        write_file "$STATE_DIR/prestate/enabled.$unit" \
            "$(systemctl is-enabled "$unit" 2>/dev/null || true)"
    done
}

prepare_hosts()
{
    test -s "$HOSTS_FILE" && return 0
    temporary=$HOSTS_FILE.tmp
    cat "$HOSTS_TARGET" > "$temporary"
    printf '\n# OpenVega protected mode\n0.0.0.0 arcus-uswest.amazon.com\n:: arcus-uswest.amazon.com\n' \
        >> "$temporary"
    chmod 0600 "$temporary"
    mv -f "$temporary" "$HOSTS_FILE"
}

hosts_active()
{
    test -s "$HOSTS_FILE" &&
        test "$(systemctl is-active "$HOSTS_MOUNT_UNIT" 2>/dev/null || true)" = active &&
        cmp -s "$HOSTS_FILE" "$HOSTS_TARGET"
}

apply_hosts()
{
    prepare_hosts
    if ! hosts_active; then
        if test -e "$HOSTS_MOUNT_FILE" &&
           ! grep -q '^# OpenVega protected mode$' "$HOSTS_MOUNT_FILE"; then
            printf 'refusing to replace existing %s\n' "$HOSTS_MOUNT_FILE" >&2
            return 1
        fi
        temporary=$HOSTS_MOUNT_FILE.tmp
        cat > "$temporary" <<EOF
# OpenVega protected mode
[Unit]
Description=OpenVega protected hosts

[Mount]
What=$HOSTS_FILE
Where=$HOSTS_TARGET
Type=none
Options=bind,ro
EOF
        chmod 0644 "$temporary"
        mv -f "$temporary" "$HOSTS_MOUNT_FILE"
        systemctl daemon-reload
        systemctl start "$HOSTS_MOUNT_UNIT" || return 1
    fi
    hosts_active
}

remove_hosts()
{
    if test -e "$HOSTS_MOUNT_FILE" &&
       grep -q '^# OpenVega protected mode$' "$HOSTS_MOUNT_FILE"; then
        systemctl stop "$HOSTS_MOUNT_UNIT" >/dev/null 2>&1 || true
        rm -f "$HOSTS_MOUNT_FILE"
        systemctl daemon-reload
    fi
    test "$(systemctl is-active "$HOSTS_MOUNT_UNIT" 2>/dev/null || true)" != active
}

apply_services()
{
    existing=""
    for unit in $UNITS; do
        unit_exists "$unit" || continue
        existing="$existing $unit"
    done
    test -n "$existing" || return 1
    systemctl stop $existing >/dev/null 2>&1 || true
    systemctl mask --runtime --force $existing >/dev/null 2>&1 || return 1
    for unit in $existing; do
        case "$(systemctl is-enabled "$unit" 2>/dev/null || true)" in
            masked | masked-runtime) ;;
            *)
                runtime_unit=/run/systemd/system/$unit
                if test -e "$runtime_unit" || test -L "$runtime_unit"; then
                    test "$(readlink "$runtime_unit" 2>/dev/null || true)" = /dev/null || return 1
                else
                    ln -s /dev/null "$runtime_unit" || return 1
                fi
                ;;
        esac
    done
    systemctl daemon-reload || return 1
    for unit in $existing; do
        test "$(systemctl is-active "$unit" 2>/dev/null || true)" != active || return 1
        case "$(systemctl is-enabled "$unit" 2>/dev/null || true)" in
            masked | masked-runtime) ;;
            *) test "$(readlink "/run/systemd/system/$unit" 2>/dev/null || true)" = /dev/null || return 1 ;;
        esac
    done
    vlcm terminate-app --pkg-id com.amazon.nativeminerva --force >/dev/null 2>&1 || true
}

restore_services()
{
    prestate=$STATE_DIR/prestate
    systemctl unmask --runtime $UNITS >/dev/null 2>&1 || true
    test -d "$prestate" || return 0
    for unit in $UNITS; do
        unit_exists "$unit" || continue
        case "$(read_file "$prestate/enabled.$unit" || true)" in
            masked-runtime) systemctl mask --runtime "$unit" >/dev/null 2>&1 || true ;;
        esac
        if test "$(read_file "$prestate/active.$unit" || true)" = active; then
            systemctl start "$unit" >/dev/null 2>&1 || true
        fi
    done
}

mode()
{
    value=$(read_file "$MODE_FILE" || true)
    case "$value" in
        protected | lockdown) printf '%s' "$value" ;;
        *) printf off ;;
    esac
}

firewall_active()
{
    iptables -C OUTPUT -j "$IPV4_CHAIN" >/dev/null 2>&1 &&
        ip6tables -C OUTPUT -j "$IPV6_CHAIN" >/dev/null 2>&1
}

append_allowlist()
{
    test -s "$ALLOWLIST" || return 0
    while IFS= read -r destination; do
        case "$destination" in
            '' | \#*) continue ;;
            *:*) ip6tables -A "$IPV6_CHAIN" -d "$destination" -j ACCEPT ;;
            *) iptables -A "$IPV4_CHAIN" -d "$destination" -j ACCEPT ;;
        esac
    done < "$ALLOWLIST"
}

apply_lockdown()
{
    iptables -N "$IPV4_CHAIN" >/dev/null 2>&1 || true
    ip6tables -N "$IPV6_CHAIN" >/dev/null 2>&1 || true
    iptables -F "$IPV4_CHAIN"
    ip6tables -F "$IPV6_CHAIN"

    iptables -A "$IPV4_CHAIN" -o lo -j ACCEPT
    iptables -A "$IPV4_CHAIN" -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
    for destination in 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 169.254.0.0/16 224.0.0.0/24; do
        iptables -A "$IPV4_CHAIN" -d "$destination" -j ACCEPT
    done
    iptables -A "$IPV4_CHAIN" -p udp --dport 53 -j ACCEPT
    iptables -A "$IPV4_CHAIN" -p tcp --dport 53 -j ACCEPT
    iptables -A "$IPV4_CHAIN" -p udp --dport 123 -j ACCEPT
    iptables -A "$IPV4_CHAIN" -p udp --sport 68 --dport 67 -j ACCEPT

    ip6tables -A "$IPV6_CHAIN" -o lo -j ACCEPT
    ip6tables -A "$IPV6_CHAIN" -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
    for destination in fe80::/10 fc00::/7 ff00::/8; do
        ip6tables -A "$IPV6_CHAIN" -d "$destination" -j ACCEPT
    done
    ip6tables -A "$IPV6_CHAIN" -p udp --dport 53 -j ACCEPT
    ip6tables -A "$IPV6_CHAIN" -p tcp --dport 53 -j ACCEPT
    ip6tables -A "$IPV6_CHAIN" -p udp --dport 123 -j ACCEPT
    ip6tables -A "$IPV6_CHAIN" -p udp --sport 546 --dport 547 -j ACCEPT

    append_allowlist
    iptables -A "$IPV4_CHAIN" -j REJECT
    ip6tables -A "$IPV6_CHAIN" -j REJECT
    iptables -C OUTPUT -j "$IPV4_CHAIN" >/dev/null 2>&1 ||
        iptables -I OUTPUT 1 -j "$IPV4_CHAIN"
    ip6tables -C OUTPUT -j "$IPV6_CHAIN" >/dev/null 2>&1 ||
        ip6tables -I OUTPUT 1 -j "$IPV6_CHAIN"
    firewall_active
}

remove_lockdown()
{
    while iptables -C OUTPUT -j "$IPV4_CHAIN" >/dev/null 2>&1; do
        iptables -D OUTPUT -j "$IPV4_CHAIN" || break
    done
    while ip6tables -C OUTPUT -j "$IPV6_CHAIN" >/dev/null 2>&1; do
        ip6tables -D OUTPUT -j "$IPV6_CHAIN" || break
    done
    iptables -F "$IPV4_CHAIN" >/dev/null 2>&1 || true
    ip6tables -F "$IPV6_CHAIN" >/dev/null 2>&1 || true
    iptables -X "$IPV4_CHAIN" >/dev/null 2>&1 || true
    ip6tables -X "$IPV6_CHAIN" >/dev/null 2>&1 || true
}

status()
{
    current=$(mode)
    printf 'protection_mode=%s control_hosts=%s lockdown=%s\n' "$current" \
        "$(hosts_active && printf blocked || printf stock)" \
        "$(firewall_active && printf active || printf inactive)"
    for unit in $UNITS; do
        unit_exists "$unit" || continue
        printf 'protection_unit=%s enabled=%s active=%s\n' \
            "$unit" \
            "$(systemctl is-enabled "$unit" 2>/dev/null || true)" \
            "$(systemctl is-active "$unit" 2>/dev/null || true)"
    done
}

check_requirements()
{
    existing=0
    for unit in $UNITS; do
        if unit_exists "$unit"; then
            existing=$((existing + 1))
        else
            printf 'OPENVEGA_TELEMETRY_PREFLIGHT warning=missing-unit unit=%s\n' "$unit"
        fi
    done
    test "$existing" -gt 0 || {
        printf 'OPENVEGA_TELEMETRY_PREFLIGHT state=unsupported reason=no-known-units\n'
        return 3
    }
    test -r "$HOSTS_TARGET" || {
        printf 'OPENVEGA_TELEMETRY_PREFLIGHT state=unsupported reason=hosts-unreadable\n'
        return 3
    }
    test -d /run/systemd/system || {
        printf 'OPENVEGA_TELEMETRY_PREFLIGHT state=unsupported reason=no-runtime-systemd\n'
        return 3
    }
    printf 'OPENVEGA_TELEMETRY_PREFLIGHT state=supported known_units=%s\n' "$existing"
}

enable_protected()
{
    recovery_installed || {
        printf 'refusing protected mode: fallback recovery is not installed\n' >&2
        return 1
    }
    boot_network_protected || {
        printf 'refusing protected mode: USB recovery and boot-network protection are not verified\n' >&2
        return 1
    }
    install -d -o root -g root -m 0700 "$STATE_DIR"
    remove_lockdown
    record_prestate
    prepare_hosts
    write_file "$MODE_FILE" protected
    if ! apply_services || ! apply_hosts; then
        remove_hosts || true
        restore_services || true
        rm -rf "$STATE_DIR"
        printf 'protected mode failed; original state restored\n' >&2
        return 1
    fi
    status
}

enable_lockdown()
{
    enable_protected >/dev/null || return 1
    if ! apply_lockdown; then
        remove_lockdown
        printf 'lockdown failed; normal protection remains active\n' >&2
        return 1
    fi
    write_file "$MODE_FILE" lockdown
    status
}

boot()
{
    current=$(mode)
    test "$current" = protected || test "$current" = lockdown || return 0
    recovery_installed || {
        printf 'protected mode held network offline: fallback recovery is not installed\n' >&2
        return 1
    }
    boot_network_protected || {
        printf 'protected mode held network offline: boot-network protection is not verified\n' >&2
        return 1
    }
    apply_services
    apply_hosts
    if test "$current" = lockdown; then
        apply_lockdown
    else
        remove_lockdown
    fi
}

restore()
{
    remove_lockdown
    remove_hosts || true
    restore_services
    rm -rf "$STATE_DIR"
    printf 'protection_mode=off restoration=complete\n'
}

test "$(id -u)" = 0
case "${1:-status}" in
    check) check_requirements ;;
    protected) enable_protected ;;
    lockdown) enable_lockdown ;;
    boot) boot ;;
    restore) restore ;;
    status) status ;;
    *) printf 'usage: %s check|protected|lockdown|boot|restore|status\n' "$0" >&2; exit 64 ;;
esac
