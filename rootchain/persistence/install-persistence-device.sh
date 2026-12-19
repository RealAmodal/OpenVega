#!/bin/sh
set -eu

SOURCE_LIBRARY=/tmp/openvega-install-boot.so
SOURCE_HELPER=/tmp/openvega-install-rootd
SOURCE_CLIENT=/tmp/openvega-install-roothelper
SOURCE_RECOVERYD=/tmp/openvega-install-recoveryd
SOURCE_NETWORKCTL=/tmp/openvega-install-networkctl
SOURCE_ENV=/tmp/openvega-install-env.conf
SOURCE_OTA=/tmp/openvega-install-ota.sh
SOURCE_BRAND=/tmp/openvega-install-brand.sh
SOURCE_LOGO=/tmp/openvega-install-logo.png
SOURCE_DEVELOPER=/tmp/openvega-install-developer-options.sh
SOURCE_PROTECTION=/tmp/openvega-install-protection.sh
SOURCE_NETWORK=/tmp/openvega-install-network.sh
SOURCE_RECOVERY_USB=/tmp/openvega-install-recovery-usb.sh
SOURCE_RECOVERY_MODE=/tmp/openvega-install-recovery.mode
SOURCE_RECOVERY_KEY=/tmp/openvega-install-recovery.key
SOURCE_RECOVERY_SALT=/tmp/openvega-install-recovery.salt
DEST_DIR=/proc/1/root/var/lib/servicergrd
DEST_LIBRARY=${DEST_DIR}/libopenvega-boot.so
DEST_HELPER=${DEST_DIR}/openvega-rootd
DEST_CLIENT=/var/lib/developer/openvega-roothelper
DEST_RECOVERYD=${DEST_DIR}/openvega-recoveryd
DEST_NETWORKCTL=/var/lib/developer/openvega-networkctl
DEST_OTA=/var/lib/developer/openvega-ota.sh
DEST_BRAND=/var/lib/developer/openvega-brand.sh
DEST_LOGO=/var/lib/developer/openvega-logo.png
DEST_DEVELOPER=/var/lib/developer/openvega-developer-options.sh
DEST_PROTECTION=/var/lib/developer/openvega-protection.sh
DEST_NETWORK=/var/lib/developer/openvega-network.sh
DEST_RECOVERY_USB=/var/lib/developer/openvega-recovery-usb.sh
DEST_RECOVERY_KEY=/var/lib/developer/openvega-recovery.key
DEST_RECOVERY_SALT=/var/lib/developer/openvega-recovery.salt
DEST_RECOVERY_STATE=/var/lib/developer/openvega-recovery
DEST_ENV=${DEST_DIR}/env.conf
DEST_ENV_BACKUP=${DEST_DIR}/env.conf.openvega-backup

test "$(id -u)" = 0
test -f "$SOURCE_LIBRARY"
test -f "$SOURCE_HELPER"
test -f "$SOURCE_CLIENT"
test -f "$SOURCE_RECOVERYD"
test -f "$SOURCE_NETWORKCTL"
test -f "$SOURCE_ENV"
test -f "$SOURCE_OTA"
test -f "$SOURCE_BRAND"
test -f "$SOURCE_LOGO"
test -f "$SOURCE_DEVELOPER"
test -f "$SOURCE_PROTECTION"
test -f "$SOURCE_NETWORK"
test -f "$SOURCE_RECOVERY_USB"
test -f "$SOURCE_RECOVERY_MODE"
RECOVERY_MODE=$(tr -d '[:space:]' < "$SOURCE_RECOVERY_MODE")
case "$RECOVERY_MODE" in
    open) ;;
    password)
        test -f "$SOURCE_RECOVERY_KEY"
        test -f "$SOURCE_RECOVERY_SALT"
        grep -Eq '^[0-9a-fA-F]{64}$' "$SOURCE_RECOVERY_KEY"
        grep -Eq '^[0-9a-fA-F]{32}$' "$SOURCE_RECOVERY_SALT"
        ;;
    *) printf 'Invalid recovery mode: %s\n' "$RECOVERY_MODE" >&2; exit 1 ;;
esac
test "$(sha256sum "$SOURCE_LIBRARY" | awk '{print $1}')" = e015fd21e888a009dcc4e62ceae3b26d7f7a794177cbff8527c176859771ba63
test "$(sha256sum "$SOURCE_HELPER" | awk '{print $1}')" = 93c1704999082837153373be673389684b3e4bf75aaaad2e0c4ff65fa7ece0b1
test "$(sha256sum "$SOURCE_CLIENT" | awk '{print $1}')" = e46992543e70170e640bc69bf99a634985fcb9c5af4c2bc19a5afe02bd8eb59c
test "$(sha256sum "$SOURCE_RECOVERYD" | awk '{print $1}')" = 5173a8e56eaed5fd600a0aa242d2f23616102f15df01d208591e00bc6351f529
test "$(sha256sum "$SOURCE_NETWORKCTL" | awk '{print $1}')" = 263cf5e9dc0f69777ea6ed3cdd7c73ea7d59c8cb305ff577cdbe92df48b34452
test "$(sha256sum "$SOURCE_ENV" | awk '{print $1}')" = 81003233b858742bdf09e422794b4c0547c3d5fcacf31df8b7533398529ad809
test "$(sha256sum "$SOURCE_OTA" | awk '{print $1}')" = b95154acdfd4efffa11f6e90664f1ecdd12c00ce9dd2361376549747baeb8948
test "$(sha256sum "$SOURCE_BRAND" | awk '{print $1}')" = b95649264073cc3ce50f94d96bac456b54e959805026cfe42a5787d658e112ba
test "$(sha256sum "$SOURCE_LOGO" | awk '{print $1}')" = b86ba689f15d351a98c410337aa80d1ea23a8c0fc8c319588d2a4ff139cc1235
test "$(sha256sum "$SOURCE_DEVELOPER" | awk '{print $1}')" = da6a2383cdec881039e2b00053f64b2a193a114145fa91bea4cf802db47be64d
test "$(sha256sum "$SOURCE_PROTECTION" | awk '{print $1}')" = 614699ee39878f1a9b0e0adbe847c4354e6e7a29bfdc2c2e984025642c5b3422
test "$(sha256sum "$SOURCE_NETWORK" | awk '{print $1}')" = 2a0908f08d03bf31b5ce61b85f6b0a04ee6b328f138c5d0785afb437efa49337
test "$(sha256sum "$SOURCE_RECOVERY_USB" | awk '{print $1}')" = 95eef354ed05aa1b531c5fdc15678445040c24659d787b41d63597ed949c4132

if grep -Eq '^PRODUCT_MODEL="?AFTCR001"?$' /etc/platform-info; then
    FOS_REPORT=skipped
else
test -x /usr/bin/idme
FOS_FLAGS=$(/usr/bin/idme print fos_flags | tr -d '[:space:]')
case "$FOS_FLAGS" in
    0x[0-9a-fA-F]*|0X[0-9a-fA-F]*|[0-9]*) ;;
    *) printf 'Invalid persistent fos_flags value: %s\n' "$FOS_FLAGS" >&2; exit 1 ;;
esac
FOS_FLAGS_NEW=$((FOS_FLAGS | 1))
if test "$FOS_FLAGS_NEW" -ne "$((FOS_FLAGS))"; then
    /usr/bin/idme fos_flags "$(printf '0x%x' "$FOS_FLAGS_NEW")"
fi
FOS_FLAGS_VERIFY=$(/usr/bin/idme print fos_flags | tr -d '[:space:]')
test "$((FOS_FLAGS_VERIFY))" -eq "$FOS_FLAGS_NEW"
FOS_REPORT=$(printf '0x%x' "$FOS_FLAGS_NEW")
fi

install -d -o root -g root -m 0755 "$DEST_DIR" /var/lib/developer
setfattr -n security.SMACK64 -v _ "$DEST_DIR"
if test -e "$DEST_ENV" &&
   test "$(sha256sum "$DEST_ENV" | awk '{print $1}')" != 81003233b858742bdf09e422794b4c0547c3d5fcacf31df8b7533398529ad809; then
    test ! -e "$DEST_ENV_BACKUP"
    cp -p "$DEST_ENV" "$DEST_ENV_BACKUP"
fi
install -o root -g root -m 0644 "$SOURCE_LIBRARY" "${DEST_LIBRARY}.tmp"
install -o root -g root -m 0555 "$SOURCE_HELPER" "${DEST_HELPER}.tmp"
install -o root -g root -m 0555 "$SOURCE_CLIENT" "${DEST_CLIENT}.tmp"
install -o root -g root -m 0555 "$SOURCE_RECOVERYD" "${DEST_RECOVERYD}.tmp"
install -o root -g root -m 0555 "$SOURCE_NETWORKCTL" "${DEST_NETWORKCTL}.tmp"
install -o root -g root -m 0644 "$SOURCE_ENV" "${DEST_ENV}.tmp"
install -o root -g root -m 0555 "$SOURCE_OTA" "${DEST_OTA}.tmp"
install -o root -g root -m 0555 "$SOURCE_BRAND" "${DEST_BRAND}.tmp"
install -o root -g root -m 0644 "$SOURCE_LOGO" "${DEST_LOGO}.tmp"
install -o root -g root -m 0555 "$SOURCE_DEVELOPER" "${DEST_DEVELOPER}.tmp"
install -o root -g root -m 0555 "$SOURCE_PROTECTION" "${DEST_PROTECTION}.tmp"
install -o root -g root -m 0555 "$SOURCE_NETWORK" "${DEST_NETWORK}.tmp"
install -o root -g root -m 0555 "$SOURCE_RECOVERY_USB" "${DEST_RECOVERY_USB}.tmp"
if test "$RECOVERY_MODE" = password; then
    install -o root -g root -m 0600 "$SOURCE_RECOVERY_KEY" "${DEST_RECOVERY_KEY}.tmp"
    install -o root -g root -m 0600 "$SOURCE_RECOVERY_SALT" "${DEST_RECOVERY_SALT}.tmp"
fi
for path in "${DEST_LIBRARY}.tmp" "${DEST_HELPER}.tmp" "${DEST_CLIENT}.tmp" "${DEST_RECOVERYD}.tmp" "${DEST_NETWORKCTL}.tmp" "${DEST_ENV}.tmp" "${DEST_OTA}.tmp" "${DEST_BRAND}.tmp" "${DEST_LOGO}.tmp" "${DEST_DEVELOPER}.tmp" "${DEST_PROTECTION}.tmp" "${DEST_NETWORK}.tmp" "${DEST_RECOVERY_USB}.tmp"; do
    setfattr -n security.SMACK64 -v _ "$path"
done
if test "$RECOVERY_MODE" = password; then
    setfattr -n security.SMACK64 -v _ "${DEST_RECOVERY_KEY}.tmp"
    setfattr -n security.SMACK64 -v _ "${DEST_RECOVERY_SALT}.tmp"
fi
test "$(sha256sum "${DEST_LIBRARY}.tmp" | awk '{print $1}')" = e015fd21e888a009dcc4e62ceae3b26d7f7a794177cbff8527c176859771ba63
test "$(sha256sum "${DEST_HELPER}.tmp" | awk '{print $1}')" = 93c1704999082837153373be673389684b3e4bf75aaaad2e0c4ff65fa7ece0b1
test "$(sha256sum "${DEST_CLIENT}.tmp" | awk '{print $1}')" = e46992543e70170e640bc69bf99a634985fcb9c5af4c2bc19a5afe02bd8eb59c
test "$(sha256sum "${DEST_RECOVERYD}.tmp" | awk '{print $1}')" = 5173a8e56eaed5fd600a0aa242d2f23616102f15df01d208591e00bc6351f529
test "$(sha256sum "${DEST_NETWORKCTL}.tmp" | awk '{print $1}')" = 263cf5e9dc0f69777ea6ed3cdd7c73ea7d59c8cb305ff577cdbe92df48b34452
test "$(sha256sum "${DEST_ENV}.tmp" | awk '{print $1}')" = 81003233b858742bdf09e422794b4c0547c3d5fcacf31df8b7533398529ad809
test "$(sha256sum "${DEST_OTA}.tmp" | awk '{print $1}')" = b95154acdfd4efffa11f6e90664f1ecdd12c00ce9dd2361376549747baeb8948
test "$(sha256sum "${DEST_BRAND}.tmp" | awk '{print $1}')" = b95649264073cc3ce50f94d96bac456b54e959805026cfe42a5787d658e112ba
test "$(sha256sum "${DEST_LOGO}.tmp" | awk '{print $1}')" = b86ba689f15d351a98c410337aa80d1ea23a8c0fc8c319588d2a4ff139cc1235
test "$(sha256sum "${DEST_DEVELOPER}.tmp" | awk '{print $1}')" = da6a2383cdec881039e2b00053f64b2a193a114145fa91bea4cf802db47be64d
test "$(sha256sum "${DEST_PROTECTION}.tmp" | awk '{print $1}')" = 614699ee39878f1a9b0e0adbe847c4354e6e7a29bfdc2c2e984025642c5b3422
test "$(sha256sum "${DEST_NETWORK}.tmp" | awk '{print $1}')" = 2a0908f08d03bf31b5ce61b85f6b0a04ee6b328f138c5d0785afb437efa49337
test "$(sha256sum "${DEST_RECOVERY_USB}.tmp" | awk '{print $1}')" = 95eef354ed05aa1b531c5fdc15678445040c24659d787b41d63597ed949c4132

mv -f "${DEST_LIBRARY}.tmp" "$DEST_LIBRARY"
mv -f "${DEST_HELPER}.tmp" "$DEST_HELPER"
mv -f "${DEST_CLIENT}.tmp" "$DEST_CLIENT"
mv -f "${DEST_RECOVERYD}.tmp" "$DEST_RECOVERYD"
mv -f "${DEST_NETWORKCTL}.tmp" "$DEST_NETWORKCTL"
mv -f "${DEST_OTA}.tmp" "$DEST_OTA"
mv -f "${DEST_BRAND}.tmp" "$DEST_BRAND"
mv -f "${DEST_LOGO}.tmp" "$DEST_LOGO"
mv -f "${DEST_DEVELOPER}.tmp" "$DEST_DEVELOPER"
mv -f "${DEST_PROTECTION}.tmp" "$DEST_PROTECTION"
mv -f "${DEST_NETWORK}.tmp" "$DEST_NETWORK"
mv -f "${DEST_RECOVERY_USB}.tmp" "$DEST_RECOVERY_USB"
install -d -o root -g root -m 0700 "$DEST_RECOVERY_STATE"
cat /proc/sys/kernel/random/boot_id > "${DEST_RECOVERY_STATE}/installed-boot-id.tmp"
chmod 0600 "${DEST_RECOVERY_STATE}/installed-boot-id.tmp"
mv -f "${DEST_RECOVERY_STATE}/installed-boot-id.tmp" "${DEST_RECOVERY_STATE}/installed-boot-id"
if test "$RECOVERY_MODE" = password; then
    mv -f "${DEST_RECOVERY_KEY}.tmp" "$DEST_RECOVERY_KEY"
    mv -f "${DEST_RECOVERY_SALT}.tmp" "$DEST_RECOVERY_SALT"
else
    rm -f "$DEST_RECOVERY_KEY" "$DEST_RECOVERY_SALT"
fi
sync
mv -f "${DEST_ENV}.tmp" "$DEST_ENV"
sync

test "$(sha256sum "$DEST_LIBRARY" | awk '{print $1}')" = e015fd21e888a009dcc4e62ceae3b26d7f7a794177cbff8527c176859771ba63
test "$(sha256sum "$DEST_HELPER" | awk '{print $1}')" = 93c1704999082837153373be673389684b3e4bf75aaaad2e0c4ff65fa7ece0b1
test "$(sha256sum "$DEST_CLIENT" | awk '{print $1}')" = e46992543e70170e640bc69bf99a634985fcb9c5af4c2bc19a5afe02bd8eb59c
test "$(sha256sum "$DEST_RECOVERYD" | awk '{print $1}')" = 5173a8e56eaed5fd600a0aa242d2f23616102f15df01d208591e00bc6351f529
test "$(sha256sum "$DEST_NETWORKCTL" | awk '{print $1}')" = 263cf5e9dc0f69777ea6ed3cdd7c73ea7d59c8cb305ff577cdbe92df48b34452
test "$(sha256sum "$DEST_ENV" | awk '{print $1}')" = 81003233b858742bdf09e422794b4c0547c3d5fcacf31df8b7533398529ad809
test "$(sha256sum "$DEST_OTA" | awk '{print $1}')" = b95154acdfd4efffa11f6e90664f1ecdd12c00ce9dd2361376549747baeb8948
test "$(sha256sum "$DEST_BRAND" | awk '{print $1}')" = b95649264073cc3ce50f94d96bac456b54e959805026cfe42a5787d658e112ba
test "$(sha256sum "$DEST_LOGO" | awk '{print $1}')" = b86ba689f15d351a98c410337aa80d1ea23a8c0fc8c319588d2a4ff139cc1235
test "$(sha256sum "$DEST_DEVELOPER" | awk '{print $1}')" = da6a2383cdec881039e2b00053f64b2a193a114145fa91bea4cf802db47be64d
test "$(sha256sum "$DEST_PROTECTION" | awk '{print $1}')" = 614699ee39878f1a9b0e0adbe847c4354e6e7a29bfdc2c2e984025642c5b3422
test "$(sha256sum "$DEST_NETWORK" | awk '{print $1}')" = 2a0908f08d03bf31b5ce61b85f6b0a04ee6b328f138c5d0785afb437efa49337
test "$(sha256sum "$DEST_RECOVERY_USB" | awk '{print $1}')" = 95eef354ed05aa1b531c5fdc15678445040c24659d787b41d63597ed949c4132
printf 'OPENVEGA_PERSISTENCE_INSTALLED action=no-reboot hashes=verified fos_flags=%s recovery=%s\n' "$FOS_REPORT" "$RECOVERY_MODE"
