#!/usr/bin/env bash
# Put the extra OVH disk (50 GB) under DATA_ROOT (DEP-02 step 7).
#
#   sudo scripts/setup_extra_disk.sh /dev/sdX
#
# 1. Formats the disk in ext4 (label noam-extra), only after the device name is typed again;
#    a disk that already holds the noam-extra file system is kept as it is (no formatting).
# 2. Mounts it by UUID on /mnt/noam_extra, with nofail (the VPS still boots without it).
# 3. Mounts features/, runs/ and dataset/ of the disk in bind at their place under
#    /srv/noam_data. db/, base/ and the rest stay on the local NVMe.
#
# Idempotent: run it again after a change, it only adds what is missing. The empty mount points
# on the NVMe belong to root with mode 000: if the disk is missing, a write fails at once
# instead of filling the NVMe, and the services do not start (RequiresMountsFor).
set -euo pipefail

DATA=${NOAM_DATA_DIR:-/srv/noam_data}
MOUNT=${NOAM_EXTRA_MOUNT:-/mnt/noam_extra}
OWNER=${NOAM_USER:-noam}
LABEL=noam-extra
FOLDERS=(features runs dataset)

die() {
	echo "error: $*" >&2
	exit 1
}

[[ $EUID -eq 0 ]] || die "run with sudo"
[[ $# -eq 1 ]] || die "usage: sudo $0 /dev/sdX   (see lsblk)"
DEVICE=$1
[[ -b $DEVICE ]] || die "$DEVICE is not a block device"
kind=$(lsblk -dno TYPE "$DEVICE")
[[ $kind == disk ]] || die "$DEVICE is not a whole disk"
id "$OWNER" >/dev/null 2>&1 || die "user $OWNER does not exist (DEP-02 step 2)"

root_disk=$(lsblk -no PKNAME "$(findmnt -no SOURCE /)" 2>/dev/null || true)
name=$(basename "$DEVICE")
[[ $name != "$root_disk" ]] || die "$DEVICE holds the system: refused"
mounted=$(lsblk -no MOUNTPOINTS "$DEVICE")
if [[ -n ${mounted//[[:space:]]/} ]]; then
	die "$DEVICE or one of its partitions is mounted"
fi

echo "== disk"
lsblk -o NAME,SIZE,TYPE,FSTYPE,LABEL,MOUNTPOINTS "$DEVICE"

fstype=$(blkid -o value -s TYPE "$DEVICE" || true)
label=$(blkid -o value -s LABEL "$DEVICE" || true)
if [[ $fstype == ext4 && $label == "$LABEL" ]]; then
	echo "$DEVICE already holds the $LABEL file system: kept, not formatted"
else
	parts=$(lsblk -no NAME "$DEVICE")
	if [[ -n $fstype || $parts == *$'\n'* ]]; then
		echo "WARNING: $DEVICE is not empty (file system: ${fstype:-none}, partitions: see above)."
	fi
	echo "Formatting erases everything on $DEVICE."
	read -r -p "Type the device name again ($DEVICE) to format it, anything else to stop: " typed
	[[ $typed == "$DEVICE" ]] || die "stopped, nothing changed"
	wipefs -a "$DEVICE"
	mkfs.ext4 -L "$LABEL" -m 1 "$DEVICE"
fi
uuid=$(blkid -o value -s UUID "$DEVICE")
[[ -n $uuid ]] || die "no UUID on $DEVICE"

# Mount points on the NVMe: root, mode 000, empty.
mkdir -p "$MOUNT" "$DATA"
chown "$OWNER:$OWNER" "$DATA"
chmod 750 "$DATA"
for f in "${FOLDERS[@]}"; do
	target=$DATA/$f
	if mountpoint -q "$target"; then
		continue
	fi
	content=$( [[ -d $target ]] && ls -A "$target" || true)
	if [[ -n $content ]]; then
		die "$target is not empty on the NVMe: move its content to the disk first ($MOUNT/$f)"
	fi
	mkdir -p "$target"
	chown root:root "$target"
	chmod 000 "$target"
done

add_fstab() {
	local mount_point=$1 line=$2
	if awk -v m="$mount_point" '$1 !~ /^#/ && $2 == m { found = 1 } END { exit !found }' /etc/fstab; then
		echo "fstab: $mount_point already there"
	else
		echo "$line" >>/etc/fstab
		echo "fstab: $mount_point added"
	fi
}

[[ -e /etc/fstab.before-noam-extra ]] || cp /etc/fstab /etc/fstab.before-noam-extra
add_fstab "$MOUNT" "UUID=$uuid $MOUNT ext4 defaults,noatime,nofail,x-systemd.device-timeout=10s 0 2"
for f in "${FOLDERS[@]}"; do
	add_fstab "$DATA/$f" "$MOUNT/$f $DATA/$f none bind,nofail,x-systemd.requires-mounts-for=$MOUNT 0 0"
done
systemctl daemon-reload

mountpoint -q "$MOUNT" || mount "$MOUNT"
for f in "${FOLDERS[@]}"; do
	mkdir -p "$MOUNT/$f"
	chown "$OWNER:$OWNER" "$MOUNT/$f"
	chmod 750 "$MOUNT/$f"
	mountpoint -q "$DATA/$f" || mount "$DATA/$f"
done

echo "== mounts"
findmnt -o TARGET,SOURCE,FSTYPE,OPTIONS "$MOUNT"
for f in "${FOLDERS[@]}"; do
	findmnt -o TARGET,SOURCE,FSTYPE "$DATA/$f"
done
df -h "$MOUNT" "$DATA"
echo "done. Check after a reboot: findmnt $DATA/features"
