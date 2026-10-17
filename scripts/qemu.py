#!/usr/bin/env python3
"""Boot a temporary RAM copy of the rootfs; this does not test D1 NAND or boot0."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import archive

r = Path(__file__).resolve().parents[1]
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--kernel', type=Path, default=r/'out/build/linux/arch/riscv/boot/Image')
p.add_argument('--ssh-port', type=int, help='forward a host localhost port to guest SSH')
a = p.parse_args()
if a.ssh_port is not None and not 1 <= a.ssh_port <= 65535:
    p.error('--ssh-port must be between 1 and 65535')
if not a.kernel.is_file():
    sys.exit('Build the kernel first, or pass --kernel /path/to/raw/Image')
subprocess.run([sys.executable, str(r/'scripts/check.py'), '--rootfs', str(r/'out/rootfs')], check=True)
work = r/'out/qemu'
work.mkdir(exist_ok=True)
root = work/'rootfs'
if root.exists():
    shutil.rmtree(root)
shutil.copytree(r/'out/rootfs', root, symlinks=True)
(root/'init').write_text('#!/bin/sh\n/bin/busybox mount -t proc proc /proc\n'
                        '/bin/busybox mount -t sysfs sysfs /sys\n'
                        '/bin/busybox mount -t devtmpfs devtmpfs /dev\nexec /sbin/init\n')
(root/'init').chmod(0o755)
archive.write_archive('initramfs', root, work/'rootfs.cpio.gz')
print('Temporary RAM rootfs; complete serial first setup. Ctrl-a x stops QEMU.', flush=True)
net = 'user,id=net0'
if a.ssh_port is not None:
    net += f',hostfwd=tcp:127.0.0.1:{a.ssh_port}-:22'
subprocess.run(['qemu-system-riscv64', '-M', 'virt', '-cpu', 'thead-c906', '-m', '1024', '-smp', '1',
    '-display', 'none', '-no-reboot',
    '-chardev', f'stdio,id=console,mux=on,signal=off,logfile={work}/serial.log',
    '-serial', 'chardev:console', '-mon', 'chardev=console,mode=readline',
    '-kernel', str(a.kernel.resolve()), '-initrd', str(work/'rootfs.cpio.gz'),
    '-append', 'console=ttyS0,115200 rdinit=/init',
    '-netdev', net, '-device', 'virtio-net-device,netdev=net0',
    '-device', 'virtio-rng-device'], check=True)
