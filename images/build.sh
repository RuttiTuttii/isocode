#!/usr/bin/env bash
# build one guest image, rootless: needs mmdebstrap, e2fsprogs, qemu-img, xz, unshare (user namespaces)
# usage: images/build.sh <x86_64|aarch64> [outdir]
# output: outdir/{vmlinuz,initrd.img,rootfs.qcow2.xz,manifest.part.json}
set -euo pipefail
cd "$(dirname "$0")/.."

ARCH="${1:?arch: x86_64 or aarch64}"
OUT="${2:-dist/images/$ARCH}"
SIZE="${ROOTFS_SIZE:-4G}"
case "$ARCH" in
  x86_64)  DEB_ARCH=amd64; KERNEL_PKG=linux-image-cloud-amd64 ;;
  aarch64) DEB_ARCH=arm64; KERNEL_PKG=linux-image-cloud-arm64 ;;
  *) echo "unknown arch $ARCH" >&2; exit 2 ;;
esac

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$OUT"

PKGS="$(grep -v '^#' images/packages.txt | paste -sd, -),initramfs-tools,$KERNEL_PKG"

# 1) rootfs as a tar, mmdebstrap runs in a user namespace so no root is needed
mmdebstrap --mode=unshare --variant=minbase --architectures="$DEB_ARCH" \
  --include="$PKGS" bookworm "$WORK/rootfs.tar" http://deb.debian.org/debian

# 2) unpack, add overlay + agent, extract kernel, make ext4 inside one userns so ownership stays root
# as real root the namespace is unnecessary (and --map-auto has no subuid range to use)
if [ "$(id -u)" = 0 ]; then NS=""; else NS="unshare --map-root-user --map-auto"; fi
$NS sh -ec '
  mkdir "$1/root"
  tar -xpf "$1/rootfs.tar" -C "$1/root"
  cp -a images/overlay/. "$1/root/"
  echo harness > "$1/root/etc/hostname"
  chroot "$1/root" systemctl enable systemd-networkd
  mkdir -p "$1/root/usr/local/lib/harness"
  cp src/harness/sandbox/guest_agent.py "$1/root/usr/local/lib/harness/guest_agent.py"
  cp -L "$1/root/vmlinuz" "$2/vmlinuz"
  cp -L "$1/root/initrd.img" "$2/initrd.img"
  mke2fs -q -t ext4 -L root -d "$1/root" "$1/rootfs.raw" "$3"
' sh "$WORK" "$OUT" "$SIZE"

# 3) raw -> qcow2 -> xz (stdlib lzma on the user side can unpack it)
qemu-img convert -f raw -O qcow2 "$WORK/rootfs.raw" "$WORK/rootfs.qcow2"
xz -T0 -9 -c "$WORK/rootfs.qcow2" > "$OUT/rootfs.qcow2.xz"

python3 images/make_manifest.py "$ARCH" "$OUT"
echo "built $OUT"
