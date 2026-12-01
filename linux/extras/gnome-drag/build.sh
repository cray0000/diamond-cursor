#!/bin/bash
# Build Ubuntu's matching libinput for the signed-in GNOME Shell only.
set -euo pipefail
export LC_ALL=C
output=$(realpath -- "$1")
here=$(dirname -- "$(realpath -- "$0")")
work=$(mktemp -d)
trap 'rm -r -- "$work"' EXIT
cd "$work"
stock=/usr/lib/x86_64-linux-gnu/libinput.so.10
sha256sum "$stock" > "$output/ubuntu.sha256"
# A standalone replay build can run on a machine without a desktop.
if [[ -f /usr/bin/gnome-shell ]]; then sha256sum /usr/bin/gnome-shell >> "$output/ubuntu.sha256"; fi
mkdir -p debs/partial sysroot/usr src
base=https://archive.ubuntu.com/ubuntu/pool/main/libi/libinput
for archive in libinput_1.31.3.orig.tar.gz libinput_1.31.3-1ubuntu1.debian.tar.xz; do
    curl --fail --location --silent --show-error --retry 2 --proto '=https' "$base/$archive" -o "$archive"
done
sha256sum --check --status <<'SUMS'
1c37348cf34cc1ac85c94f41a978ec6a81613f7146bf994c9457137c4a85a249  libinput_1.31.3.orig.tar.gz
141322719084002e52e1f453bdeaa8c052a870f7cae08dcbfdd5b4e399d74757  libinput_1.31.3-1ubuntu1.debian.tar.xz
SUMS
tar -xf libinput_1.31.3.orig.tar.gz -C src --strip-components=1
tar -xf libinput_1.31.3-1ubuntu1.debian.tar.xz
cp "$here/libinput.patch" drag.patch
cp "$here/compile.sh" compile.sh
has_toolchain() {
    local tool
    for tool in cc meson ninja pkg-config patch strip nm; do command -v "$tool" >/dev/null || return 1; done
    pkg-config --exists libudev libevdev mtdev libwacom
}
if has_toolchain; then
    bash compile.sh
else
    apt-get -y --download-only --no-install-recommends -o Debug::NoLocking=1 \
        -o "Dir::Cache::archives=$work/debs" install build-essential meson ninja-build pkgconf patch \
        libudev-dev libevdev-dev libmtdev-dev libwacom-dev
    shopt -s nullglob
    for deb in debs/*.deb; do dpkg-deb -x "$deb" sysroot; done
    bwrap --unshare-all --die-with-parent --ro-bind /etc /etc --symlink usr/bin /bin \
        --symlink usr/lib /lib --symlink usr/lib64 /lib64 --overlay-src /usr \
        --overlay-src "$work/sysroot/usr" --ro-overlay /usr --dev /dev --proc /proc \
        --tmpfs /tmp --bind "$work" /work --chdir /work --clearenv \
        --setenv PATH /usr/bin:/bin --setenv HOME /tmp --setenv LANG C.UTF-8 -- /bin/bash -eu /work/compile.sh
fi
ldd -r ./libinput.so.10 > link-report 2>&1
if grep -E 'not found|undefined symbol' link-report; then exit 1; fi
install -D -m 0644 libinput.so.10 "$output/lib/libinput.so.10"
