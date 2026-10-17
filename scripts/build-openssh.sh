#!/bin/bash
# SPDX-License-Identifier: MIT
set -euo pipefail
R=$(cd "$(dirname "$0")/.." && pwd)
O=$R/out
S=$O/src
B=$O/build
SYS=$O/sysroot
FS=$O/rootfs
CC=$SYS/bin/musl-gcc
[ -x "$CC" ] && [ -f "$FS/etc/passwd" ] || { echo 'Run make userspace first'; exit 1; }
CROSS_COMPILE=${CROSS_COMPILE:-riscv64-linux-gnu-}
export AR=${CROSS_COMPILE}ar RANLIB=${CROSS_COMPILE}ranlib NM=${CROSS_COMPILE}nm
export SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-1791676800}
export LC_ALL=C TZ=UTC
JOBS=${JOBS:-4}
FLAGS='-Os -mtune=thead-c906'
mkdir -p "$B/zlib" "$B/openssl" "$B/openssh" "$SYS/usr"
(cd "$B/zlib"
 CC="$CC" AR="$AR" RANLIB="$RANLIB" CFLAGS="$FLAGS" CHOST=riscv64-linux-gnu \
     "$S/zlib/configure" --prefix=/usr
 make -j"$JOBS"
 make DESTDIR="$SYS" install
 make DESTDIR="$FS" install)
(cd "$B/openssl"
 perl "$S/openssl/Configure" linux64-riscv64 CC="$CC" AR="$AR" RANLIB="$RANLIB" NM="$NM" \
     --prefix=/usr --libdir=lib --openssldir=/etc/ssl no-asm no-tests shared $FLAGS
 make -j"$JOBS"
 make DESTDIR="$SYS" install_sw
 make DESTDIR="$FS" install_sw)
(cd "$B/openssh"
 "$S/openssh/configure" --host=riscv64-linux-gnu --build="$(gcc -dumpmachine)" \
     CC="$CC" AR="$AR" RANLIB="$RANLIB" \
     --prefix=/usr --sysconfdir=/etc/ssh --libexecdir=/usr/libexec \
     --with-ssl-dir="$SYS/usr" --with-zlib="$SYS/usr" \
     --without-pam --without-selinux --with-sandbox=no --disable-strip \
     --with-privsep-user=sshd --with-privsep-path=/var/empty \
     --with-cflags="$FLAGS" --disable-etc-default-login
 make -j"$JOBS"
 make DESTDIR="$FS" install-nokeys)
# Build headers and static archives belong to sysroot, not to the NAND image.
python3 - <<'PY' "$R"
from pathlib import Path
import shutil,subprocess,sys
r=Path(sys.argv[1]);fs=r/'out/rootfs'
for rel in ['usr/include','usr/lib/pkgconfig','usr/lib/cmake','usr/share/man','usr/share/doc']:
    p=fs/rel
    if p.is_dir() and not p.is_symlink():shutil.rmtree(p)
for p in (fs/'usr/lib').glob('*.a'):p.unlink()
for p in (fs/'usr/lib').glob('*.la'):p.unlink()
p=fs/'usr/bin/c_rehash'
if p.exists():p.unlink()  # The runtime image has openssl rehash, not Perl.
p=fs/'etc/runlevels/default/dropbear'
if p.is_symlink():p.unlink()
p=fs/'etc/runlevels/default/sshd'
if not p.is_symlink():p.symlink_to('/etc/init.d/sshd')
shutil.copy2(r/'rootfs/etc/ssh/sshd_config',fs/'etc/ssh/sshd_config')
PY
python3 "$R/scripts/strip_elf.py" "$FS"
python3 "$R/scripts/check.py" --rootfs "$FS"
python3 "$R/scripts/collect-licenses.py"
