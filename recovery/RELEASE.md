# RC1-I recovery profile

2026-11-13. Source profile `rc1i-1`; full image build, review and hardware
qualification remain with the release maintainer. Base device source is R50
`4df631ac464cab063c1ac465a3e9bde866621425`, which includes Ink, self-contained
crypto and bootctl/dmctl. Its compiled crypto services and E Ink components
are retained. This is the device source selected by the release export, not
the older Ink-only branch.

## Build the release recovery

Use the public A9 recovery/manifest forks described in the root README. Select
the matching core revision in `core-patch.json` and this release device tree.
Before lunch/build, apply the exact source patch:

```sh
python3 device/hisense/HLTE556N/recovery/tools/prepare-core.py \
  --recovery bootable/recovery
```

The tool verifies four source file digests, refuses unknown/partially patched
input, and accepts an already matching patched checkout. The patch is supplied
under TWRP's GPL-3.0-or-later terms. It preserves the existing theme/E Ink code.

Build the static AArch64 `a9-owner-lp` from the toolkit's
`scripts/los24/owner-install/Android.bp`. Use the existing RC1-F build's actual
result.json, which records its source revision, helper hash and successful
native self-test. Stage that same helper for recovery and the install ZIP:

```sh
python3 device/hisense/HLTE556N/recovery/tools/stage-owner-helper.py \
  --helper helper-build/a9-owner-lp --receipt helper-build/result.json
. build/envsetup.sh
lunch twrp_HLTE556N-eng
mka recoveryimage
```

No private host path is compiled into the interface. The generated helper and
its SHA256 stamp are ignored by git and excluded from the source snapshot.
The build refuses to continue without both the applied core patch and staged
helper. Bootctl, its BootControl HAL, dmctl and Toybox flock remain in recovery;
there is no Android or fastboot slot-selector path in this profile.

Use `recovery/tools/verify-crypto.py --ramdisk UNPACKED` on the actual built
image, with the matching readelf. It checks the existing crypto closure, new
scripts/helper, capability markers, real Cache fstab and the compiled core
marker. Also perform the existing boot-header, embedded recovery-DTBO, 96 MiB
size and ABL checks. An R50 ramdisk repack cannot add the changed native reboot
and backup/restore behavior, and is rejected by both verifier and installer.

## Checkpoints and reboot paths

When f2fs is mounted with `checkpoint=disable` (including `disable:...`), a
normal sync does not make recovery writes survive reboot. This was measured
after a mainline restore with a slot that was never marked successful.

The new helper remounts **the existing Data superblock** with
`checkpoint=enable`, reads back the mounted type/options and syncs. It never
unmounts Data, formats it, reads key bytes, or marks an Android slot successful.
Unmounting decrypted Data loses the fscrypt keyring association; reboot
recovery and decrypt again instead of using that as a checkpoint repair.

The core patch commits after successful backup/restore before completion and
before all TWRP GUI/CLI reboot and power-off routes. A failed commit returns an
error and prevents the reboot request. The previous `rebootsystem.sh` hook's
exit status was ignored by native code, so changing only that shell hook could
not provide this behavior. RC1-F uses the same helper for its own handoffs.

A direct external `adb reboot`, kernel reset, forced power-off or power loss
bypasses TWRP's native reboot function. Finish backup/restore through the
patched TWRP path. If a maintainer must issue an external reboot after other
recovery writes, explicitly run `/system/bin/sh /system/bin/a9-checkpoint-commit.sh`
successfully first. No userspace change guarantees persistence during power
loss or a dead kernel. Do not mark the Android slot successful to hide a
checkpoint failure.

## ROM identity and crypto

R50's read-only, no-journal mounts read system/vendor from the **booted** slot.
Before keymaster/gatekeeper/keystore2 constructors, the preparation script
sets exactly that ROM's release, OS patch and vendor patch and verifies each
readback. It refuses missing/duplicate/conflicting fields or invalid dates.
SDK is now read from the selected system too and published separately; the
recovery's own global SDK remains its compiled ABI version.

Typed discovery properties are `twrp.a9.rom.slot`, `.release`, `.sdk`,
`.security_patch` and `.vendor_patch`. They are valid only with
`twrp.a9.crypto_rom_props=ready`. Reboot recovery after changing selected ROM
or slot; never reuse a previous boot's crypto configuration. There is no
invented future patch date fallback. The retained recovery's RAM-only key
upgrade behavior is unchanged; secure TA boot-patch interpretation still needs
hardware qualification. Do not claim every recovery boot is read-only merely
because discovery mounts are read-only.

RC1-F requires `ro.twrp.a9.release=rc1i-1`, self crypto, the ROM/checkpoint
capabilities and the **native** `twrp.a9.checkpoint_core=1`. It compares the
source ROM identity with its backup before installation/restore, and the
selected installed ROM with the ZIP's inspected target identity at finalize.
Both ZIP and recovery must use the same staged helper hash. Altering a marker
property or sidecar does not qualify an old core or a different helper.

## USB and retained behavior

The R48 early recovery VINTF bind and configfs teardown fixes remain. The
180-second USB timer and its service are removed: an owner can work in recovery
without an attached host indefinitely. `ro.twrp.a9.usb_deadline=off` is a
capability marker, not a running watchdog. Normal kernel watchdog behavior is
unchanged. Existing bounded RAM diagnostics remain; do not share raw crypto
logs, key directories or a tar of all `/tmp`.

Physical ext4 Cache holds RC1-F's consumed-step journal across Data/metadata
resets. Keep Cache mounted and do not wipe it during an installation or return.
It must not resolve to a Data-backed cache directory.

## Offline checks and phone qualification

```sh
python3 recovery/tools/test-release.py \
  --core recovery-source --cxx c++ --make make
```

The five groups cover native reboot refusal with mocked effects, pinned core
patching, actual checkpoint/ROM scripts, helper staging and build refusal when
integration is missing. Set `A9_RECOVERY_TEST_SHELL` to a JSON argv array to run
the shell cases under a retained Android shell. No test runs a TEE service or
mounts/formats a real block device. Follow the matching toolkit's
`docs/release/test-rc1i-recovery.md` for the coordinator-owned PIN/backup/restore,
slot-B installation and original-slot return plan.
