#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Runs as root. Makes one adapter a hotspot for Fire Sticks, until OpenVega closes.
# Everything it changes is put back at the end.
# Prints "link off" and "link on" as it takes the link down and up, "ready", then "joined IP MAC NAME" and "left MAC" as sticks come and go.
set -euo pipefail
exec 3> >(sed -u 's/^/~ /' >&2)  # only for the log: every command, and what hostapd and dnsmasq say
BASH_XTRACEFD=3
set -x

usage="usage: network.sh ADAPTER GATEWAY MAC|- [WIFI-NAME WIFI-PASSWORD]"
interface=${1:?$usage}
gateway=${2:?$usage}  # each network has its own, such as 10.89.73.1
made_up=${3:?$usage}  # the hardware address sticks see. - is the adapter's own
made_up=${made_up#-}
ssid=${4:-}
password=${5:-}
[[ $gateway =~ ^10\.89\.[0-9]+\.1$ ]] || { echo "$usage" >&2; exit 2; }
[[ -z $made_up || $made_up =~ ^02(:[0-9a-f]{2}){5}$ ]] || { echo "$usage" >&2; exit 2; }
subnet=${gateway%.1}
table=openvega_${interface//[^A-Za-z0-9]/_}
if [[ $interface == esp32s3 ]]; then  # the board: board.py passes everything between this adapter and the board
  ip link del "$interface" 2>/dev/null || true
  ip tuntap add dev "$interface" mode tap user "${PKEXEC_UID:-$SUDO_UID}"
  ip link set "$interface" address 02:4f:56:45:53:33  # the same every time, like a real adapter
fi
[[ -e /sys/class/net/$interface ]] || { echo "Adapter not found: $interface" >&2; exit 2; }
if [[ -z $ssid ]] && ip -o route show default | grep -qw "dev $interface"; then
  echo "$interface is this PC's internet connection." >&2  # we would hand out addresses on someone's home network
  exit 2
fi

work=$(mktemp -d)
own=$(ip -o link show dev "$interface" | grep -o "permaddr [^ ]*" | cut -d" " -f2 || true)
own=${own:-$(cat "/sys/class/net/$interface/address")}
managed=$(nmcli -g GENERAL.NM-MANAGED device show "$interface" 2>/dev/null || true)

cleanup() {
  set +e
  [[ -z ${dnsmasq:-} ]] || kill "$dnsmasq" 2>/dev/null
  [[ -z ${hostapd:-} ]] || kill "$hostapd" 2>/dev/null
  nft delete table ip "${table}_nat" 2>/dev/null
  nft delete table inet "${table}_filter" 2>/dev/null
  ip address del "$gateway/24" dev "$interface" 2>/dev/null
  if [[ -n $made_up ]]; then
    ip link set "$interface" down
    ip link set "$interface" address "$own"
    ip link set "$interface" up
  fi
  [[ $managed != yes ]] || nmcli device set "$interface" managed yes >/dev/null 2>&1
  [[ $interface != esp32s3 ]] || ip link del "$interface"
  rm -rf "$work"
}
trap cleanup EXIT
trap 'exit 1' INT TERM

link_off() {  # SECONDS: long enough for the stick to see it go
  echo "link off"
  if [[ -n ${hostapd:-} ]]; then
    kill "$hostapd" 2>/dev/null || true
    wait "$hostapd" 2>/dev/null || true
  fi
  ip link set "$interface" down
  [[ -z $made_up ]] || ip link set "$interface" address "$made_up" || { echo "$interface can't change its hardware address." >&2; exit 1; }
  sleep "$1"
}

link_on() {
  ip link set "$interface" up
  [[ -z $ssid ]] || hotspot
  ip address replace "$gateway/24" dev "$interface"
  echo "link on"
}

hotspot() {
  : >"$work/hostapd.log"
  hostapd "$work/hostapd.conf" > >(tee "$work/hostapd.log" /dev/fd/3 | sed -nu 's/.*AP-STA-DISCONNECTED \([^ ]*\).*/left \1/p') 2>&1 &
  hostapd=$!
  for _ in {1..50}; do
    grep -q "AP-ENABLED" "$work/hostapd.log" && return
    kill -0 "$hostapd" 2>/dev/null || break
    sleep 0.1
  done
  echo "Wi-Fi hotspot did not start. $(grep -m1 "Could not" "$work/hostapd.log" | sed 's/^nl80211: //')" >&2
  exit 1
}

if [[ $managed == yes ]]; then
  nmcli device disconnect "$interface" >/dev/null 2>&1 || true
  nmcli device set "$interface" managed no >/dev/null
fi
if [[ -n $ssid ]]; then
  rfkill unblock wifi 2>/dev/null || true
  country=$(iw reg get 2>/dev/null | sed -n 's/^country \([A-Z][A-Z]\):.*/\1/p' | grep -v '^00$' | head -n 1 || true)  # this PC's own Wi-Fi rules, if it has any
  cat >"$work/hostapd.conf" <<CONF
interface=$interface
driver=nl80211
ssid=$ssid
$(test -z "$country" || printf 'country_code=%s\nieee80211d=1' "$country")
hw_mode=g
channel=6
ieee80211n=1
wmm_enabled=1
auth_algs=1
wpa=2
wpa_passphrase=$password
wpa_key_mgmt=WPA-PSK
rsn_pairwise=CCMP
CONF
  ip address flush dev "$interface"
fi
link_off "$([[ -n $ssid ]] && echo 0 || echo 3)"  # a stick already on the cable has to see it go
link_on

nft delete table ip "${table}_nat" 2>/dev/null || true
nft delete table inet "${table}_filter" 2>/dev/null || true
nft -f - <<NFT
table ip ${table}_nat {
  chain prerouting {
    type nat hook prerouting priority dstnat - 10; policy accept;
    iifname "$interface" udp dport 53 redirect to :1053
    iifname "$interface" udp dport 123 redirect to :18123
    iifname "$interface" tcp dport 80 redirect to :18080
    iifname "$interface" tcp dport 443 redirect to :18445
  }
}
table inet ${table}_filter {
  chain forward {
    type filter hook forward priority filter - 10; policy accept;
    iifname "$interface" counter drop
  }
}
NFT

addresses() {
  dnsmasq --keep-in-foreground --conf-file=/dev/null --port=0 --bind-dynamic \
    --interface="$interface" --except-interface=lo --dhcp-authoritative \
    --dhcp-range=$subnet.20,$subnet.199,255.255.255.0,1h \
    --dhcp-option="3,$gateway" --dhcp-option="6,$gateway" --dhcp-option="42,$gateway" \
    --dhcp-ignore-clid --leasefile-ro --pid-file= --log-facility=- \
    > >(tee "$work/dnsmasq.log" /dev/fd/3 | sed -nu 's/.*DHCPACK([^)]*) \([^ ]*\) \([^ ]*\) *\(.*\)/joined \1 \2 \3/p') 2>&1 &
  dnsmasq=$!
  sleep 0.3
  kill -0 "$dnsmasq" 2>/dev/null || { cat "$work/dnsmasq.log" >&2; exit 1; }
}

replug() {  # GATEWAY MAC|-: like pulling the cable. Another gateway and MAC make it a network the stick has not seen
  [[ $1 =~ ^10\.89\.[0-9]+\.1$ && $2 =~ ^(-|02(:[0-9a-f]{2}){5})$ ]] || return 0
  kill "$dnsmasq" 2>/dev/null || true
  wait "$dnsmasq" 2>/dev/null || true
  ip address del "$gateway/24" dev "$interface" 2>/dev/null || true
  gateway=$1
  subnet=${gateway%.1}
  made_up=${2#-}
  link_off 3
  link_on
  addresses
}

addresses
echo ready
while read -r line; do  # ends when OpenVega closes
  if [[ $line == "replug "* ]]; then
    read -r _ address mac <<<"$line"
    replug "$address" "$mac"
    echo ready
  elif [[ $line == reconnect ]]; then
    link_off 1
    link_on
  fi
done
