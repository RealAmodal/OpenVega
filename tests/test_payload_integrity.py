import hashlib
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from openvega.rootchain import (
    OTA_POLICY,
    OTA_POLICY_SHA256,
    PERSISTENCE_HASHES,
    PROTECTION_ACTION,
    PROTECTION_ACTION_SHA256,
    ROOT_HELPER_SHA256,
    SLOT_CHECK_SHA256,
)
from rootchain.install_persistence import EXPECTED_HASHES, usb_transport


ROOT = Path(__file__).resolve().parents[1]


def sha256(relative: str) -> str:
    return hashlib.sha256((ROOT / relative).read_bytes()).hexdigest()


class PayloadIntegrityTests(unittest.TestCase):
    @patch("rootchain.install_persistence.subprocess.run")
    def test_usb_transport_detection(self, run) -> None:
        run.return_value = subprocess.CompletedProcess(
            [], 0,
            "List of devices attached\n"
            "USB123 device usb:1-2 transport_id:4\n"
            "192.0.2.10:5555 device transport_id:5\n",
            "",
        )
        self.assertTrue(usb_transport("adb", "USB123"))
        self.assertFalse(usb_transport("adb", "192.0.2.10:5555"))

    def test_root_shell_protocol_relays_stdin_and_stdout(self) -> None:
        daemon = (
            ROOT / "rootchain/source/root-chain/control-shell-v1/openvega-rootd.c"
        ).read_text(encoding="utf-8")
        client = (
            ROOT / "rootchain/source/root-chain/control-shell-v1/openvega-roothelper.c"
        ).read_text(encoding="utf-8")
        self.assertIn('!strcmp(command, "SHELL")', daemon)
        self.assertIn('execl("/bin/sh", "sh", "-i"', daemon)
        self.assertIn("relay_shell(fd)", client)
        self.assertIn("STDIN_FILENO", client)

    def test_rootd_only_enables_network_after_boot_policies(self) -> None:
        daemon = (
            ROOT / "rootchain/source/root-chain/control-shell-v1/openvega-rootd.c"
        ).read_text(encoding="utf-8")
        self.assertIn('run_policy(OTA_POLICY, "boot")', daemon)
        self.assertIn('run_policy(PROTECTION_POLICY, "boot")', daemon)
        self.assertIn('run_policy(NETWORK_POLICY, "boot")', daemon)
        self.assertLess(
            daemon.index('run_policy(OTA_POLICY, "boot")'),
            daemon.index('run_policy(PROTECTION_POLICY, "boot")'),
        )
        self.assertLess(
            daemon.index('run_policy(PROTECTION_POLICY, "boot")'),
            daemon.index('run_policy(NETWORK_POLICY, "boot")'),
        )

    def test_protected_mode_requires_fallback_recovery(self) -> None:
        protection = (
            ROOT / "rootchain/actions/openvega-protection.sh"
        ).read_text(encoding="utf-8")
        self.assertIn("recovery_installed", protection)
        self.assertIn("fallback recovery is not installed", protection)
        self.assertIn("boot_network_protected", protection)
        self.assertIn("USB recovery and boot-network protection are not verified", protection)
        self.assertNotIn("amzn-vdad.service", protection)
        self.assertNotIn("5555", protection)

    def test_install_enables_built_in_service_protection_by_default(self) -> None:
        installer = (ROOT / "rootchain/install_persistence.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('PROTECTION_ACTION, "protected"', installer)
        self.assertIn('"built_in_service_protection": "protected"', installer)

    def test_installer_preserves_fos_flags_and_enables_vda_recovery(self) -> None:
        installer = (
            ROOT / "rootchain/persistence/install-persistence-device.sh"
        ).read_text(encoding="utf-8")
        self.assertIn("FOS_FLAGS_NEW=$((FOS_FLAGS | 1))", installer)
        self.assertIn("idme print fos_flags", installer)
        self.assertIn('test "$((FOS_FLAGS_VERIFY))" -eq "$FOS_FLAGS_NEW"', installer)
        self.assertIn('PRODUCT_MODEL="?AFTCR001"?$\' /etc/platform-info; then\n    FOS_REPORT=skipped', installer)

    def test_root_install_applies_visible_markers_without_menu_toggles(self) -> None:
        installer = (ROOT / "rootchain/install_persistence.py").read_text(encoding="utf-8")
        console = (ROOT / "openvega/console.py").read_text(encoding="utf-8")
        self.assertIn('BRAND_ACTION, "apply"', installer)
        self.assertIn('DEVELOPER_ACTION, "install"', installer)
        self.assertIn('DEVELOPER_ACTION, "status"', installer)
        self.assertIn('"developer_options=unlocked"', installer)
        self.assertIn('"home_logo": home_logo_state', installer)
        self.assertIn('"developer_options_patch": developer_state', installer)
        self.assertLess(
            installer.index('PROTECTION_ACTION, "protected"'),
            installer.index('BRAND_ACTION, "apply"'),
        )
        self.assertNotIn("[L] Install OpenVega home logo", console)
        self.assertNotIn("[L] Restore Fire TV home logo", console)

    def test_all_integrity_manifests_match_the_shipped_payloads(self):
        expected = {
            "libopenvega-boot.so": sha256(
                "rootchain/persistence/common/libopenvega-boot.so"
            ),
            "openvega-rootd": sha256("rootchain/runtime/openvega-rootd"),
            "openvega-roothelper": sha256("rootchain/runtime/openvega-roothelper"),
            "openvega-recoveryd": sha256("rootchain/runtime/openvega-recoveryd"),
            "openvega-networkctl": sha256("rootchain/runtime/openvega-networkctl"),
            "env.conf": sha256("rootchain/persistence/common/env.conf"),
            "openvega-ota.sh": sha256("rootchain/actions/openvega-ota.sh"),
            "openvega-brand.sh": sha256("rootchain/actions/openvega-brand.sh"),
            "openvega-logo.png": sha256("rootchain/actions/openvega-logo.png"),
            "openvega-developer-options.sh": sha256(
                "rootchain/actions/openvega-developer-options.sh"
            ),
            "openvega-protection.sh": sha256(
                "rootchain/actions/openvega-protection.sh"
            ),
            "openvega-network.sh": sha256(
                "rootchain/actions/openvega-network.sh"
            ),
            "openvega-recovery-usb.sh": sha256(
                "rootchain/actions/openvega-recovery-usb.sh"
            ),
        }
        self.assertEqual(EXPECTED_HASHES, expected)
        self.assertEqual(ROOT_HELPER_SHA256, expected["openvega-roothelper"])
        self.assertEqual(OTA_POLICY_SHA256, expected["openvega-ota.sh"])
        self.assertEqual(PERSISTENCE_HASHES[OTA_POLICY], expected["openvega-ota.sh"])
        self.assertEqual(PROTECTION_ACTION_SHA256, expected["openvega-protection.sh"])
        self.assertEqual(PERSISTENCE_HASHES[PROTECTION_ACTION], expected["openvega-protection.sh"])
        self.assertEqual(
            SLOT_CHECK_SHA256,
            sha256("rootchain/actions/openvega-slot-check.sh"),
        )

    def test_device_installer_embeds_current_payload_hashes(self):
        installer = (
            ROOT / "rootchain/persistence/install-persistence-device.sh"
        ).read_text(encoding="utf-8")
        for name, digest in EXPECTED_HASHES.items():
            with self.subTest(name=name):
                self.assertIn(digest, installer)


if __name__ == "__main__":
    unittest.main()
