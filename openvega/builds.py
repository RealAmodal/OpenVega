from __future__ import annotations

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class BuildProfile:
    release: str
    version_number: str
    fingerprint: str
    systemglass_sha256: str
    validation: str
    compatibility_note: str = ""

    @property
    def live_validated(self) -> bool:
        return self.validation == "validated"

    @property
    def verified_compatible(self) -> bool:
        return self.validation != "unverified"


PROFILES = (
    BuildProfile(
        "70N",
        "701010007020",
        "4.0.61113.0(3072cab629675a74)/70N:user/release-keys",
        "c0ad49a58e92ab535562e88b1eab74a9a2b378e440dfdb74089f2b1f3fe1bf5c",
        "test-candidate",
    ),
    BuildProfile(
        "518N",
        "1001010051820",
        "4.0.194174.0(3072cab629675a74)/518N:user/release-keys",
        "ee9a7d8ff295c5e5723a4dd04fb6d47d863ebbfb1e3dfb410a64dbe0e5884e17",
        "static-equivalent",
    ),
    BuildProfile(
        "547N",
        "2101020054720",
        "4.0.378951.0(3072cab629675a74)/547N:user/release-keys",
        "84bbef35a2f7bb51de8e70c36ebdf371bd03d1643170c32168a9150bc8bd40b7",
        "static-equivalent",
    ),
    BuildProfile(
        "48N",
        "2301020004820",
        "4.0.476660.0(3072cab629675a74)/48N:user/release-keys",
        "19c61a84885fdeabac791b6f19dfdb276f843453a41743da444508a0ac165e8e",
        "validated",
    ),
    BuildProfile(
        "515N",
        "2602000051520",
        "4.0.512374.0(3072cab629675a74)/515N:user/release-keys",
        "0d47e98946e4256c7d609c190352836aa395f4ba0b474f55174740ccfffdc1c5",
        "static-equivalent",
    ),
    BuildProfile(
        "529N",
        "2602000052920",
        "4.0.539433.0(3072cab629675a74)/529N:user/release-keys",
        "0d47e98946e4256c7d609c190352836aa395f4ba0b474f55174740ccfffdc1c5",
        "validated",
    ),
    BuildProfile(
        "532N",
        "2602000053220",
        "4.0.555992.0(3072cab629675a74)/532N:user/release-keys",
        "789ce0f60d47554eb37481ae19ee6740df4e2ee24a786c0e3b7db937144d8c16",
        "test-candidate",
    ),
    BuildProfile(
        "536N",
        "2602000053620",
        "4.0.588014.0(3072cab629675a74)/536N:user/release-keys",
        "a7e283872b15b787c3fce74e298f5fa03597fb9b181e89871603bc4c633e27f5",
        "validated",
    ),
)

BLOCKED_FINGERPRINTS = {
    "4.0.597891.0(3072cab629675a74)/534N:user/release-keys": "534N is not vulnerable",
}


class UnsupportedBuild(ValueError):
    pass


def identify_build(os_release: dict[str, str], systemglass_sha256: str) -> BuildProfile:
    fingerprint = os_release.get("BUILD_FINGERPRINT", "").strip()
    version_number = os_release.get("VERSION_NUMBER", "").strip()
    if fingerprint in BLOCKED_FINGERPRINTS:
        raise UnsupportedBuild(BLOCKED_FINGERPRINTS[fingerprint])
    for profile in PROFILES:
        if fingerprint != profile.fingerprint or version_number != profile.version_number:
            continue
        if systemglass_sha256.lower() != profile.systemglass_sha256:
            return BuildProfile(
                profile.release,
                version_number,
                fingerprint,
                systemglass_sha256.lower(),
                "unverified",
                "SystemGlass does not match the verified image",
            )
        return profile
    match = re.search(r"/([0-9]+N):", fingerprint)
    return BuildProfile(
        match.group(1) if match else "Unknown",
        version_number or "unknown",
        fingerprint or "unknown",
        systemglass_sha256.lower(),
        "unverified",
        "Firmware and SystemGlass combination has not been verified",
    )


def parse_os_release(text: str) -> dict[str, str]:
    output: dict[str, str] = {}
    for line in text.splitlines():
        if "=" not in line or line.lstrip().startswith("#"):
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        output[key.strip()] = value
    return output
