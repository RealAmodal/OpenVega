#!/usr/bin/env bash
set -euo pipefail

MODE=compare
case "${1:-}" in
    --compile-only) MODE=compile-only; shift ;;
    '') ;;
    *) printf 'Usage: %s [--compile-only]\n' "$0" >&2; exit 2 ;;
esac
test "$#" -eq 0 || { printf 'Usage: %s [--compile-only]\n' "$0" >&2; exit 2; }

HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PACKAGE="$(cd -- "${HERE}/.." && pwd -P)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/openvega-rebuild.XXXXXX")"
trap 'rm -rf -- "${WORK}"' EXIT HUP INT TERM

for tool in arm-linux-gnueabihf-gcc arm-linux-gnueabihf-strip \
    arm-linux-gnueabihf-readelf cmp; do
    command -v "${tool}" >/dev/null || {
        printf 'Missing build dependency: %s\n' "${tool}" >&2
        exit 1
    }
done

export SOURCE_DATE_EPOCH=0
mkdir -p "${WORK}/runtime" "${WORK}/persistence"

arm-linux-gnueabihf-gcc -std=c11 -O2 -Wall -Wextra -Werror -static \
    -Wl,--build-id=sha1 \
    -o "${WORK}/runtime/openvega-rootd" \
    "${HERE}/root-chain/control-shell-v1/openvega-rootd.c"
arm-linux-gnueabihf-gcc -std=c11 -O2 -Wall -Wextra -Werror -static \
    -Wl,--build-id=sha1 \
    -o "${WORK}/runtime/openvega-roothelper" \
    "${HERE}/root-chain/control-shell-v1/openvega-roothelper.c"
arm-linux-gnueabihf-gcc -std=c11 -O2 -Wall -Wextra -Werror -static \
    -Wl,--build-id=sha1 \
    -o "${WORK}/runtime/openvega-recoveryd" \
    "${HERE}/recovery-channel/openvega-recoveryd.c"
arm-linux-gnueabihf-gcc -std=c11 -O2 -Wall -Wextra -Werror \
    -Wl,--build-id=sha1 \
    -o "${WORK}/runtime/openvega-networkctl" \
    "${HERE}/network-control/openvega-networkctl.c" -ldl

arm-linux-gnueabihf-gcc -shared -fPIC -Os -std=c11 -Wall -Wextra -Werror \
    -Wl,-z,relro,-z,now -Wl,--build-id=sha1 \
    -Wl,-soname,libopenvega-boot.so \
    -o "${WORK}/persistence/libopenvega-boot.so" \
    "${HERE}/persistence/autoroot-preload.c"
arm-linux-gnueabihf-strip --strip-unneeded \
    "${WORK}/persistence/libopenvega-boot.so"

compare() {
    local rebuilt="$1"
    local shipped="$2"
    arm-linux-gnueabihf-readelf -h "${rebuilt}" \
        | grep -q 'Machine:.*ARM' || {
        printf 'INVALID ARM ELF: %s\n' "${rebuilt}" >&2
        exit 1
    }
    if test "${MODE}" = compile-only; then
        printf 'BUILT  %s\n' "${shipped#${PACKAGE}/}"
        return
    fi
    cmp "${rebuilt}" "${shipped}" || {
        printf 'MISMATCH: %s\n' "${shipped}" >&2
        exit 1
    }
    printf 'MATCH  %s\n' "${shipped#${PACKAGE}/}"
}

compare "${WORK}/runtime/openvega-rootd" \
    "${PACKAGE}/runtime/openvega-rootd"
compare "${WORK}/runtime/openvega-roothelper" \
    "${PACKAGE}/runtime/openvega-roothelper"
compare "${WORK}/runtime/openvega-recoveryd" \
    "${PACKAGE}/runtime/openvega-recoveryd"
compare "${WORK}/runtime/openvega-networkctl" \
    "${PACKAGE}/runtime/openvega-networkctl"
compare "${WORK}/persistence/libopenvega-boot.so" \
    "${PACKAGE}/persistence/common/libopenvega-boot.so"

if test "${MODE}" = compare; then
    printf '\nAll OpenVega runtime binaries reproduced byte-for-byte.\n'
else
    printf '\nAll OpenVega runtime binaries rebuilt successfully.\n'
fi
