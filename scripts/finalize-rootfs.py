#!/usr/bin/env python3
import os
from pathlib import Path
import shutil

r = Path(__file__).resolve().parents[1]
fs = r / 'out/rootfs'
shutil.copytree(r / 'rootfs', fs, dirs_exist_ok=True, symlinks=True)
# Development-only graph helpers require Perl/gawk, neither is a runtime input.
support = fs / 'usr/share/openrc/support'
if support.is_dir():
    shutil.rmtree(support)
for name in ['proc', 'sys', 'dev', 'run', 'tmp', 'mnt', 'root', 'var/empty',
             'var/db/dhcpcd', 'var/lib/dhcpcd', 'var/log', 'var/cache/rc', 'etc/dropbear',
             'etc/bakaos', 'etc/runlevels/sysinit', 'etc/runlevels/boot',
             'etc/runlevels/default', 'etc/runlevels/shutdown', 'usr/libexec']:
    (fs / name).mkdir(parents=True, exist_ok=True)
(fs / 'tmp').chmod(0o1777)
(fs / 'root').chmod(0o700)
def link(name, target):
    p = fs / name
    if p.is_symlink():
        p.unlink()
    if not p.exists():
        p.symlink_to(target)
link('bin/sh', 'bash')
link('var/run', '/run')
link('var/lock', '/run/lock')
link('etc/mtab', '/proc/mounts')
(fs / 'etc/passwd').write_text('root:x:0:0:root:/root:/bin/bash\n'
                              'nobody:x:65534:65534:nobody:/:/sbin/nologin\n'
                              'sshd:x:100:100:SSH privilege separation:/var/empty:/sbin/nologin\n'
                              'dhcpcd:x:101:101:DHCP client:/var/empty:/sbin/nologin\n')
(fs / 'etc/group').write_text('root:x:0:\ntty:x:5:\nuucp:x:14:\nutmp:x:43:\nnogroup:x:65534:\nsshd:x:100:\ndhcpcd:x:101:\n')
(fs / 'etc/shadow').write_text('root:!:0:0:99999:7:::\nnobody:!:0:0:99999:7:::\nsshd:!:0:0:99999:7:::\ndhcpcd:!:0:0:99999:7:::\n')
(fs / 'etc/shadow').chmod(0o600)
(fs / 'etc/hostname').write_text('bakaos\n')
(fs / 'etc/hosts').write_text('127.0.0.1 localhost bakaos\n::1 localhost\n')
(fs / 'etc/fstab').write_text('tmpfs /tmp tmpfs rw,nosuid,nodev,mode=1777 0 0\n')
# The generic OpenRC installer may enable savecache. It is unsuitable without a
# reliable RTC: cached dependency timestamps can suppress new services forever.
for p in (fs / 'etc/runlevels').rglob('*'):
    if p.is_symlink():
        p.unlink()
for level, services in {
    'sysinit': ['devfs', 'dmesg', 'procfs', 'sysfs'],
    'boot': ['root', 'mtab', 'hostname', 'bootmisc', 'modules', 'sysctl', 'localmount', 'loopback'],
    'default': ['dhcpcd', 'dropbear', 'ntpd'],
    'shutdown': ['killprocs', 'mount-ro'],
}.items():
    for svc in services:
        if not (fs / 'etc/init.d' / svc).exists():
            raise RuntimeError(f'Missing OpenRC service: {svc}')
        link(f'etc/runlevels/{level}/{svc}', f'/etc/init.d/{svc}')
for d in ['etc/init.d', 'usr/sbin']:
    for p in (r / 'rootfs' / d).iterdir():
        if p.is_file():
            (fs / d / p.name).chmod(0o755)
from strip_elf import strip_tree
strip_tree(fs)
