#!/usr/bin/env python3
"""Root-owned deterministic archives without privileged staging or mknod."""
import gzip
import io
import os
from pathlib import Path
import stat
import sys
import tarfile

EPOCH = int(os.environ.get('SOURCE_DATE_EPOCH', '1791676800'))


def cpio(root):
    data = bytearray()
    def entry(name, mode, payload=b'', rmajor=0, rminor=0):
        encoded = name.encode() + b'\0'
        fields = [0, mode, 0, 0, 1, EPOCH, len(payload), 0, 0, rmajor, rminor, len(encoded), 0]
        data.extend(b'070701' + ''.join(f'{x:08x}' for x in fields).encode() + encoded)
        data.extend(b'\0' * (-len(data) % 4))
        data.extend(payload)
        data.extend(b'\0' * (-len(data) % 4))
    for d in ['dev', 'proc', 'sys', 'mnt', 'mnt/root']:
        (root / d).mkdir(parents=True, exist_ok=True)
    for p in sorted(root.rglob('*')):
        st = p.lstat()
        name = str(p.relative_to(root))
        if p.is_symlink():
            payload = os.readlink(p).encode()
        elif p.is_file():
            payload = p.read_bytes()
        else:
            payload = b''
        entry(name, st.st_mode, payload)
    # Linux needs /dev/console before devtmpfs is mounted by /init.
    entry('dev/console', stat.S_IFCHR | 0o600, rmajor=5, rminor=1)
    entry('TRAILER!!!', 0)
    return bytes(data)


def write_archive(kind, root, dest):
    with dest.open('wb') as raw, gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=EPOCH) as gz:
        if kind == 'initramfs':
            gz.write(cpio(root))
        else:
            with tarfile.open(fileobj=gz, mode='w|', format=tarfile.PAX_FORMAT) as tf:
                for p in sorted(root.rglob('*')):
                    info = tf.gettarinfo(str(p), str(p.relative_to(root)))
                    info.uid = info.gid = 0
                    info.uname = info.gname = 'root'
                    info.mtime = EPOCH
                    # DHCP privilege separation must own its writable state directories.
                    if info.name in ['var/db/dhcpcd', 'var/lib/dhcpcd']:
                        info.uid = info.gid = 101
                    if info.isfile():
                        with p.open('rb') as f:
                            tf.addfile(info, f)
                    else:
                        tf.addfile(info)


if __name__ == '__main__':
    write_archive(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]))
