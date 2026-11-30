# Compatibility

## Device

| Model | Compatibility | Model number |
|---|---|---|
| 4K Select | Tested | `AFTCA002` |
| 4K 3rd Gen | Untested, expected to work | `AFTCR001` |
| HD | Untested, expected to work | `AFTCL001` |

## Device state

Initial setup and the mandatory initial update must already be complete.
Developer Mode must already be enabled. Root installation uses USB or TCP VDA.

## Firmware

- `48N`: supported.
- `518N`: supported.
- `547N`: supported.
- `70N`: supported.
- `515N`: supported.
- `529N`: supported.
- `532N`: supported.
- `536N`: supported.
- `534N`: blocked because the SystemGlass route is patched.
- Unknown or modified firmware: marked unverified and allowed only after an
  explicit warning and live persistence-contract checks.

OpenVega matches the full build fingerprint, `VERSION_NUMBER`, and shipped
SystemGlass SHA-256. A matching short build name alone is never sufficient.
