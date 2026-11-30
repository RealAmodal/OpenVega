#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
VERSION="${1:-0.1.0}"
PACKAGE="OpenVega-${VERSION}"
OUTPUT="${2:-${ROOT}/dist/${PACKAGE}.zip}"
case "${VERSION}" in
    *[!A-Za-z0-9._-]*|'') printf 'Invalid version: %s\n' "${VERSION}" >&2; exit 2 ;;
esac
test ! -e "${OUTPUT}" || { printf 'Refusing to overwrite %s\n' "${OUTPUT}" >&2; exit 3; }

STAGING="$(mktemp -d)"
trap 'find "${STAGING}" -depth -mindepth 1 -delete; rmdir "${STAGING}"' EXIT
RELEASE="${STAGING}/${PACKAGE}"
mkdir -p "${RELEASE}" "$(dirname -- "${OUTPUT}")"

cp -a \
    "${ROOT}/LICENSE" \
    "${ROOT}/README.md" \
    "${ROOT}/COMPATIBILITY.md" \
    "${ROOT}/Root.cmd" \
    "${ROOT}/Recovery.cmd" \
    "${ROOT}/STOP ADB SERVER.cmd" \
    "${RELEASE}/"
mkdir -p "${RELEASE}/bin/openvega" "${RELEASE}/bin/rootchain"
cp -a "${ROOT}/openvega.ps1" "${RELEASE}/bin/"
cp -a \
    "${ROOT}/openvega/__init__.py" \
    "${ROOT}/openvega/__main__.py" \
    "${ROOT}/openvega/builds.py" \
    "${ROOT}/openvega/console.py" \
    "${ROOT}/openvega/recovery.py" \
    "${ROOT}/openvega/rootchain.py" \
    "${RELEASE}/bin/openvega/"
cp -a \
    "${ROOT}/rootchain/install_persistence.py" \
    "${RELEASE}/bin/rootchain/"
cp -a \
    "${ROOT}/rootchain/actions" \
    "${ROOT}/rootchain/persistence" \
    "${ROOT}/rootchain/runtime" \
    "${RELEASE}/bin/rootchain/"

find "${RELEASE}" -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete
find "${RELEASE}" -depth -type d -name '__pycache__' -delete
find "${RELEASE}" -depth -mindepth 1 -type d -empty -delete

if rg -n --hidden -I -P \
    '(/home/[A-Za-z0-9._-]+|C:\\Users\\[A-Za-z0-9._-]+|id_(rsa|ed25519)|hackerone\.com/reports/|192\.168\.(?!0\.0\b)[0-9]+\.[0-9]+|BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY)' \
    "${RELEASE}"; then
    printf 'Private development material found in release tree\n' >&2
    exit 4
fi

(
    cd "${RELEASE}"
    find . -type f ! -path './bin/checksums.txt' -print0 \
        | sort -z \
        | xargs -0 sha256sum \
        | sed 's#  \./#  #'
) > "${RELEASE}/bin/checksums.txt"
(
    cd "${RELEASE}"
    sha256sum -c bin/checksums.txt >/dev/null
)
(
    python3 "${ROOT}/tools/deterministic_zip.py" "${RELEASE}" "${OUTPUT}"
)
(
    cd "$(dirname -- "${OUTPUT}")"
    sha256sum "$(basename -- "${OUTPUT}")" > "$(basename -- "${OUTPUT}").sha256"
)
cat "${OUTPUT}.sha256"
