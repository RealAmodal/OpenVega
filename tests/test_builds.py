import unittest

from openvega.builds import UnsupportedBuild, identify_build, parse_os_release


class BuildProfileTests(unittest.TestCase):
    def test_older_profiles_are_guarded_by_exact_binary_hash(self) -> None:
        profiles = (
            (
                "70N", "701010007020",
                "4.0.61113.0(3072cab629675a74)/70N:user/release-keys",
                "c0ad49a58e92ab535562e88b1eab74a9a2b378e440dfdb74089f2b1f3fe1bf5c",
            ),
            (
                "518N", "1001010051820",
                "4.0.194174.0(3072cab629675a74)/518N:user/release-keys",
                "ee9a7d8ff295c5e5723a4dd04fb6d47d863ebbfb1e3dfb410a64dbe0e5884e17",
            ),
            (
                "547N", "2101020054720",
                "4.0.378951.0(3072cab629675a74)/547N:user/release-keys",
                "84bbef35a2f7bb51de8e70c36ebdf371bd03d1643170c32168a9150bc8bd40b7",
            ),
            (
                "48N", "2301020004820",
                "4.0.476660.0(3072cab629675a74)/48N:user/release-keys",
                "19c61a84885fdeabac791b6f19dfdb276f843453a41743da444508a0ac165e8e",
            ),
            (
                "515N", "2602000051520",
                "4.0.512374.0(3072cab629675a74)/515N:user/release-keys",
                "0d47e98946e4256c7d609c190352836aa395f4ba0b474f55174740ccfffdc1c5",
            ),
            (
                "529N", "2602000052920",
                "4.0.539433.0(3072cab629675a74)/529N:user/release-keys",
                "0d47e98946e4256c7d609c190352836aa395f4ba0b474f55174740ccfffdc1c5",
            ),
        )
        for release, version, fingerprint, digest in profiles:
            with self.subTest(release=release):
                profile = identify_build(
                    {"BUILD_FINGERPRINT": fingerprint, "VERSION_NUMBER": version},
                    digest,
                )
                self.assertEqual(profile.release, release)

    def test_532n_is_identified_by_fingerprint_version_and_binary(self) -> None:
        profile = identify_build(
            {
                "BUILD_FINGERPRINT": "4.0.555992.0(3072cab629675a74)/532N:user/release-keys",
                "VERSION_NUMBER": "2602000053220",
            },
            "789ce0f60d47554eb37481ae19ee6740df4e2ee24a786c0e3b7db937144d8c16",
        )
        self.assertEqual(profile.release, "532N")

    def test_536n_is_live_validated(self) -> None:
        profile = identify_build(
            {
                "BUILD_FINGERPRINT": "4.0.588014.0(3072cab629675a74)/536N:user/release-keys",
                "VERSION_NUMBER": "2602000053620",
            },
            "a7e283872b15b787c3fce74e298f5fa03597fb9b181e89871603bc4c633e27f5",
        )
        self.assertEqual(profile.release, "536N")
        self.assertTrue(profile.live_validated)

    def test_534n_is_explicitly_blocked(self) -> None:
        with self.assertRaisesRegex(UnsupportedBuild, "not vulnerable"):
            identify_build(
                {
                    "BUILD_FINGERPRINT": "4.0.597891.0(3072cab629675a74)/534N:user/release-keys",
                    "VERSION_NUMBER": "2802010053420",
                },
                "eff5febf4b8c1e554b67591df879a777b08bf2366b60a4aea88c92c41291d3a2",
            )

    def test_changed_systemglass_is_unverified(self) -> None:
        profile = identify_build(
            {
                "BUILD_FINGERPRINT": "4.0.555992.0(3072cab629675a74)/532N:user/release-keys",
                "VERSION_NUMBER": "2602000053220",
            },
            "0" * 64,
        )
        self.assertFalse(profile.verified_compatible)
        self.assertIn("SystemGlass", profile.compatibility_note)

    def test_unknown_firmware_profile_contains_compatibility_evidence(self) -> None:
        fingerprint = "4.0.500000.0(3072cab629675a74)/500N:user/release-keys"
        digest = "1" * 64
        profile = identify_build(
            {
                "BUILD_FINGERPRINT": fingerprint,
                "VERSION_NUMBER": "2502000050020",
            },
            digest,
        )
        self.assertEqual(profile.release, "500N")
        self.assertEqual(profile.version_number, "2502000050020")
        self.assertEqual(profile.fingerprint, fingerprint)
        self.assertEqual(profile.systemglass_sha256, digest)
        self.assertFalse(profile.verified_compatible)

    def test_os_release_parser(self) -> None:
        value = parse_os_release('BUILD_FINGERPRINT="abc"\nVERSION_NUMBER=123\n')
        self.assertEqual(value, {"BUILD_FINGERPRINT": "abc", "VERSION_NUMBER": "123"})


if __name__ == "__main__":
    unittest.main()
