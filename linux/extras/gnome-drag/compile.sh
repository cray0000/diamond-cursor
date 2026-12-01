#!/bin/bash
# Work in the unpacked Ubuntu source tree prepared by build.sh.
set -euo pipefail
while read -r name _; do
    [[ -z $name || $name == '#'* ]] && continue
    patch --batch --fuzz=0 -d src -p1 < "debian/patches/$name"
done < debian/patches/series
patch --batch --fuzz=0 -d src -p1 < drag.patch
meson setup build src --prefix=/usr --buildtype=release -Db_ndebug=false \
    -Dudev-dir=/usr/lib/udev -Dtests=false -Ddebug-gui=false -Dlua-plugins=disabled
ninja -j4 -C build libinput.so.10.13.0
strip --strip-unneeded -o libinput.so.10 build/libinput.so.10.13.0
symbols() { nm -D --defined-only "$1" | awk '{print $3}' | sort; }
diff <(symbols /usr/lib/x86_64-linux-gnu/libinput.so.10) <(symbols ./libinput.so.10)
