#!/system/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Commit recovery writes without unmounting Data or changing slot attributes.
set +x
set -eu
data_mount() {
    awk '$2=="/data" {n++; value=$3 " " $4}
         END {if(n>1) exit 1; if(n==1) print value}' /proc/mounts
}
disabled() {
    case ",$1," in *,checkpoint=disable,*|*,checkpoint=disable:*,*) return 0 ;; *) return 1 ;; esac
}
current=$(data_mount) || exit 1
if [ "${current%% *}" = f2fs ] && disabled "${current#* }"; then
    setprop twrp.a9.checkpoint_state committing
    if ! mount -o remount,checkpoint=enable /data; then
        setprop twrp.a9.checkpoint_state failed
        echo 'A9: Data checkpoint commit failed; stay in recovery' >&2
        exit 1
    fi
    current=$(data_mount) || exit 1
    if [ "${current%% *}" != f2fs ] || disabled "${current#* }"; then
        setprop twrp.a9.checkpoint_state failed
        echo 'A9: Data checkpoint readback failed; stay in recovery' >&2
        exit 1
    fi
fi
sync || exit 1
setprop twrp.a9.checkpoint_state committed
