# Source and rebuilding

All custom device-side binaries in this package have matching source here. Run
`./rebuild-and-compare.sh` on Debian/Ubuntu to rebuild into a temporary directory
and compare every output byte-for-byte with the shipped runtime.

Build dependencies:

```sh
sudo apt install gcc-arm-linux-gnueabihf binutils-arm-linux-gnueabihf
```

The proved build used GCC 13.3.0 and GNU binutils 2.42.

The default command performs the byte-for-byte comparison. CI uses
`--compile-only` because GitHub's hosted ARM cross-toolchain package revision
is not pinned to the proved build environment.

| Shipped runtime | Source |
| --- | --- |
| `runtime/openvega-rootd` | `source/root-chain/control-shell-v1/openvega-rootd.c` |
| `runtime/openvega-roothelper` | `source/root-chain/control-shell-v1/openvega-roothelper.c` |
| `runtime/openvega-recoveryd` | `source/recovery-channel/openvega-recoveryd.c` |
| `runtime/openvega-networkctl` | `source/network-control/openvega-networkctl.c` |
| `persistence/common/libopenvega-boot.so` | `source/persistence/autoroot-preload.c` |

The same static `openvega-rootd` and `openvega-roothelper` binaries are used for
the initial SystemGlass session and persistent boot activation. The release
contains no duplicate daemon or client builds.

`rebuild-and-compare.sh` never publishes rebuilt outputs into the active runtime
directories. That is deliberate: modifications should be reviewed and tested
before replacing the proved binaries or updating the integrity manifest.
