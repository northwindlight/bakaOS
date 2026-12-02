#!/bin/bash
# SPDX-License-Identifier: MIT
set -euo pipefail
R=$(cd "$(dirname "$0")/.." && pwd)
O=$R/out
S=$O/src
B=$O/build
SYS=$O/sysroot
FS=$O/rootfs
JOBS=${JOBS:-4}
CROSS_COMPILE=${CROSS_COMPILE:-riscv64-linux-gnu-}
export SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-1791676800}
export LC_ALL=C TZ=UTC
export KBUILD_BUILD_USER=bakaos KBUILD_BUILD_HOST=builder
export KBUILD_BUILD_TIMESTAMP="$(date -u -d "@$SOURCE_DATE_EPOCH" '+%a %b %d %T UTC %Y')"
export LOCALVERSION=
mkdir -p "$B" "$O/artifacts" "$SYS"
CC=$SYS/bin/musl-gcc
# Scalar baseline remains usable under qemu-user as well as on C906.
CFLAGS=${BAKA_CFLAGS:--Os -mtune=thead-c906}
case "$CFLAGS" in *-march=*|*-mcpu=*) echo 'Use the scalar baseline for the public rootfs; vector packages are a separate profile.' >&2; exit 1;; esac
export AR=${CROSS_COMPILE}ar RANLIB=${CROSS_COMPILE}ranlib
export STRIP=${CROSS_COMPILE}strip

configure_build() {
    local name=$1; shift
    mkdir -p "$B/$name"
    (cd "$B/$name"
     "$S/$name/configure" --host=riscv64-linux-gnu --build="$(gcc -dumpmachine)" \
         CC="$CC" AR="$AR" RANLIB="$RANLIB" CFLAGS="$CFLAGS" "$@"
     make -j"$JOBS"
     make DESTDIR="$FS" install)
}

busybox_build() {
    local variant=$1 dest=$2
    mkdir -p "$B/busybox-$variant"
    make -C "$S/busybox" O="$B/busybox-$variant" allnoconfig
    python3 "$R/tools/merge-config.py" "$B/busybox-$variant/.config" "$R/configs/busybox/bakaos-$variant.fragment"
    # Replace the original x86 toolchain choices with our freshly built musl wrapper.
    python3 "$R/scripts/configure.py" "$B/busybox-$variant/.config" \
        CONFIG_CROSS_COMPILER_PREFIX="\"$CROSS_COMPILE\"" \
        CONFIG_EXTRA_CFLAGS="\"$CFLAGS\""
    make -C "$S/busybox" O="$B/busybox-$variant" oldconfig </dev/null
    make -C "$S/busybox" O="$B/busybox-$variant" -j"$JOBS" CC="$CC" HOSTCC=gcc
    make -C "$S/busybox" O="$B/busybox-$variant" busybox.links
    python3 "$R/scripts/install-busybox.py" "$B/busybox-$variant" "$dest" "$R/configs/busybox/bakaos-$variant.fragment.applets"
}

case "${1:?stage required}" in
userspace)
    mkdir -p "$FS" "$B/musl"
    # Kernel UAPI headers are build inputs, never copied into the runtime image.
    make -C "$S/linux" O="$B/linux-headers" ARCH=riscv INSTALL_HDR_PATH="$SYS" headers_install
    (cd "$B/musl"
     "$S/musl/configure" --target=riscv64-linux-gnu CC="${CROSS_COMPILE}gcc" \
         --prefix="$SYS" --syslibdir=/lib CFLAGS="$CFLAGS"
     make -j"$JOBS"
     make install)
    mkdir -p "$FS/lib"
    cp "$SYS/lib/libc.so" "$FS/lib/libc.so"
    ln -sfn libc.so "$FS/lib/ld-musl-riscv64.so.1"
    busybox_build rootfs "$FS"
    configure_build bash --prefix=/usr --bindir=/bin --without-bash-malloc --disable-nls
    # libcap ships a native code generator; never run a target executable on the host.
    make -C "$S/libcap/libcap" -j"$JOBS" CC="$CC" BUILD_CC=gcc \
        CROSS_COMPILE="$CROSS_COMPILE" AR="$AR" RANLIB="$RANLIB" CFLAGS="$CFLAGS -fPIC" GOLANG=no prefix=/ lib=lib
    make -B -C "$S/libcap/libcap" CC="$CC" BUILD_CC=gcc CROSS_COMPILE="$CROSS_COMPILE" \
        GOLANG=no prefix=/ lib=lib pcs
    make -C "$S/libcap/libcap" CC="$CC" BUILD_CC=gcc CROSS_COMPILE="$CROSS_COMPILE" GOLANG=no \
        DESTDIR="$SYS" prefix=/ lib=lib install
    cp -a "$SYS/lib/"libcap.so* "$FS/lib/"
    cat > "$B/cross.ini" <<EOF
[binaries]
c = '$CC'
ar = '$AR'
strip = '$STRIP'
pkg-config = 'pkg-config'
[built-in options]
c_args = ['-Os', '-mtune=thead-c906', '-I$SYS/include']
c_link_args = ['-L$SYS/lib']
[host_machine]
system = 'linux'
cpu_family = 'riscv64'
cpu = 'riscv64'
endian = 'little'
EOF
    export PKG_CONFIG_LIBDIR=$SYS/lib/pkgconfig
    export PKG_CONFIG_SYSROOT_DIR=$SYS
    unset PKG_CONFIG_PATH
    if [ ! -f "$B/openrc/build.ninja" ]; then
        meson setup "$B/openrc" "$S/openrc" --cross-file "$B/cross.ini" \
            --prefix=/usr --sysconfdir=/etc --sbindir=/sbin --bindir=/bin --libdir=/lib --libexecdir=/lib \
            -Dpam=false -Daudit=disabled -Dselinux=disabled -Dnewnet=false '-Dbranding="bakaOS"' --buildtype=release
    else
        meson configure "$B/openrc" '-Dbranding="bakaOS"' --buildtype=release --sbindir=/sbin --bindir=/bin --libexecdir=/lib
    fi
    meson compile -C "$B/openrc" -j "$JOBS"
    DESTDIR="$FS" meson install -C "$B/openrc"
    configure_build dropbear --prefix=/usr --sysconfdir=/etc/dropbear --disable-zlib --disable-lastlog --disable-utmp --disable-utmpx --disable-wtmp --disable-wtmpx
    mkdir -p "$B/dhcpcd"
    cp -a "$S/dhcpcd/." "$B/dhcpcd/"
    (cd "$B/dhcpcd"
     ./configure --host=riscv64-linux-gnu --prefix=/usr \
         --sysconfdir=/etc --libexecdir=/usr/libexec --rundir=/run/dhcpcd --privsepuser=dhcpcd \
         CC="$CC" CFLAGS="$CFLAGS"
     # Its makefiles do not rebuild every object when config.h changes.
     make clean
     make -j"$JOBS"
     make DESTDIR="$FS" install)
    python3 "$R/scripts/finalize-rootfs.py"
    python3 "$R/scripts/collect-licenses.py"
    ;;
initramfs)
    [ -x "$CC" ] || { echo 'Run make userspace first'; exit 1; }
    busybox_build initramfs "$O/initramfs"
    cp "$R/initramfs/init" "$O/initramfs/init"
    chmod 755 "$O/initramfs/init"
    python3 "$R/scripts/archive.py" initramfs "$O/initramfs" "$O/artifacts/initramfs.cpio.gz"
    ;;
kernel)
    [ -f "$O/artifacts/initramfs.cpio.gz" ] || { echo 'Run make initramfs first'; exit 1; }
    cp "$R/boards/nezha/linux_defconfig" "$S/linux/arch/riscv/configs/bakaos_defconfig"
    KV=(ARCH=riscv LLVM=1 O="$B/linux")
    make -C "$S/linux" "${KV[@]}" bakaos_defconfig
    python3 "$R/scripts/configure.py" "$B/linux/.config" \
        CONFIG_INITRAMFS_SOURCE="\"$O/artifacts/initramfs.cpio.gz\"" \
        CONFIG_DMA_SUN6I=y CONFIG_PHY_SUN4I_USB=y CONFIG_DWMAC_SUN8I=m \
        CONFIG_LOCALVERSION='"-bakaos"' CONFIG_LOCALVERSION_AUTO=n
    make -C "$S/linux" "${KV[@]}" olddefconfig
    python3 "$R/scripts/check.py" --kernel-config "$B/linux/.config"
    make -C "$S/linux" "${KV[@]}" -j"$JOBS" Image.gz modules dtbs
    make -C "$S/linux" "${KV[@]}" INSTALL_MOD_PATH="$FS" INSTALL_MOD_STRIP=1 modules_install
    python3 - <<'PY' "$FS"
from pathlib import Path
import sys
for version in (Path(sys.argv[1])/'lib/modules').iterdir():
    for name in ['build','source']:
        p=version/name
        if p.is_symlink():p.unlink()
PY
    base_dtb="$B/linux/arch/riscv/boot/dts/allwinner/sun20i-d1-nezha.dtb"
    profile=${BAKA_PROFILE:-stock}
    case "$profile" in
    stock)
        cp "$base_dtb" "$O/artifacts/dtb"
        ;;
    overclock-1152)
        dtc -I dts -O dtb -o "$B/linux/$profile.dtbo" "$R/boards/nezha/$profile.dts"
        fdtoverlay -i "$base_dtb" -o "$O/artifacts/dtb" "$B/linux/$profile.dtbo"
        test "$(fdtget -t u "$O/artifacts/dtb" /opp-table-cpu/opp-1152000000 opp-hz)" = "0 1152000000"
        test "$(fdtget -t u "$O/artifacts/dtb" /opp-table-cpu/opp-1152000000 opp-microvolt)" = "1100000"
        ;;
    *)
        echo "Unsupported board profile: $profile" >&2
        exit 2
        ;;
    esac
    # Add the boot0/OpenSBI reservation and RAM declaration used by the running board.
    fdtput -t s "$O/artifacts/dtb" /memory@40000000 device_type memory || {
        fdtput -cp "$O/artifacts/dtb" /memory@40000000
        fdtput -t s "$O/artifacts/dtb" /memory@40000000 device_type memory
    }
    fdtput -t x "$O/artifacts/dtb" /memory@40000000 reg 40000000 40000000
    fdtput -cp "$O/artifacts/dtb" /reserved-memory
    fdtput -t x "$O/artifacts/dtb" /reserved-memory '#address-cells' 1
    fdtput -t x "$O/artifacts/dtb" /reserved-memory '#size-cells' 1
    fdtput "$O/artifacts/dtb" /reserved-memory ranges
    fdtput -cp "$O/artifacts/dtb" /reserved-memory/opensbi@40000000
    fdtput -t x "$O/artifacts/dtb" /reserved-memory/opensbi@40000000 reg 40000000 100000
    fdtput "$O/artifacts/dtb" /reserved-memory/opensbi@40000000 no-map
    mkimage -A riscv -O linux -T kernel -C gzip -a 0x40200000 -e 0x40200000 \
        -n 'bakaOS D1' -d "$B/linux/arch/riscv/boot/Image.gz" "$O/artifacts/kernel.uImage"
    mkdir -p "$FS/boot"
    cp "$O/artifacts/kernel.uImage" "$O/artifacts/dtb" "$FS/boot/"
    cmp "$B/linux/usr/initramfs_inc_data" "$O/artifacts/initramfs.cpio.gz"
    python3 "$R/scripts/check.py" --kernel-build "$B/linux"
    printf "%s\n" "$profile" > "$B/linux/.baka-profile"
    ;;
firmware)
    [ -s "$B/linux/.baka-profile" ] && [ -s "$O/artifacts/dtb" ] || {
        echo 'Run make kernel successfully first' >&2
        exit 1
    }
    python3 "$R/scripts/set-board-mac.py" "$S/uboot/include/configs/sunxi-common.h"
    make -C "$S/opensbi" O="$B/opensbi" CROSS_COMPILE="$CROSS_COMPILE" \
        PLATFORM=generic PLATFORM_RISCV_XLEN=64 FW_JUMP=y FW_JUMP_ADDR=0x42000000 \
        FW_JUMP_FDT_ADDR=0x41001000 FW_FDT_PATH="$O/artifacts/dtb" -j"$JOBS"
    cp "$B/opensbi/platform/generic/firmware/fw_jump.bin" "$O/artifacts/opensbi.bin"
    cp "$R/boards/nezha/uboot_defconfig" "$S/uboot/configs/bakaos_defconfig"
    make -C "$S/uboot" O="$B/uboot" CROSS_COMPILE="$CROSS_COMPILE" bakaos_defconfig
    make -C "$S/uboot" O="$B/uboot" CROSS_COMPILE="$CROSS_COMPILE" NO_PYTHON=1 -j"$JOBS" u-boot.bin
    cp "$B/uboot/u-boot.bin" "$O/artifacts/u-boot.bin"
    python3 "$R/scripts/check.py" --firmware
    ;;
image)
    [ -s "$B/linux/.baka-profile" ] && [ -s "$FS/boot/kernel.uImage" ] || {
        echo 'Run make kernel successfully first' >&2
        exit 1
    }
    cmp "$O/artifacts/dtb" "$FS/boot/dtb"
    cmp "$O/artifacts/kernel.uImage" "$FS/boot/kernel.uImage"
    python3 "$R/scripts/collect-licenses.py"
    python3 "$R/scripts/manifest.py" --prepare-rootfs
    python3 "$R/scripts/check.py" --rootfs "$FS"
    mkfs.ubifs -r "$FS" -m 2048 -e 126976 -c 2008 -x lzo -o "$O/artifacts/rootfs.ubifs" -U
    cat > "$O/artifacts/ubinize.cfg" <<EOF
[rootfs]
mode=ubi
image=$O/artifacts/rootfs.ubifs
vol_id=0
vol_type=dynamic
vol_name=rootfs
vol_flags=autoresize
EOF
    ubinize -o "$O/artifacts/rootfs.ubi" -m 2048 -p 131072 -s 2048 "$O/artifacts/ubinize.cfg"
    python3 "$R/scripts/check.py" --image
    python3 "$R/scripts/archive.py" rootfs "$FS" "$O/artifacts/rootfs.tar.gz"
    python3 "$R/scripts/manifest.py"
    ;;
*) exit 2;;
esac
