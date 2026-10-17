#!/usr/bin/env python3
import shutil
import sys
from pathlib import Path

build, dest, expected = map(Path, sys.argv[1:])
links = (build / 'busybox.links').read_text().splitlines()
have = {Path(x).name for x in links}
want = set(expected.read_text().splitlines())
if have != want:
    sys.exit(f'BusyBox applet mismatch: missing={want-have}, extra={have-want}')
(dest / 'bin').mkdir(parents=True, exist_ok=True)
shutil.copy2(build / 'busybox', dest / 'bin/busybox')
for link in links:
    path = dest / link.lstrip('/')
    path.parent.mkdir(parents=True, exist_ok=True)
    # BusyBox sh is needed in initramfs; the rootfs finalizer selects bash later.
    if path.is_symlink():
        path.unlink()
    if not path.exists():
        path.symlink_to('/bin/busybox')
